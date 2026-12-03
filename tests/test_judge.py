"""T-10 Judge 契约测试：解析/校验/重试/提示词，以及通过 API 的集成路径。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import is_judge_messages, judge_json_for_messages
from backend import db, llm, scoring
from backend.app import create_app

DIMENSIONS = [
    {"key": "dim-1", "name": "指令跟随", "weight": 20, "enabled": True,
     "anchors": {"1": "1 分", "2": "2 分", "3": "3 分", "4": "4 分", "5": "5 分"}},
    {"key": "dim-2", "name": "逻辑性", "weight": 30, "enabled": True,
     "anchors": {"1": "1 分", "2": "2 分", "3": "3 分", "4": "4 分", "5": "5 分"}},
    {"key": "dim-3", "name": "已停用维度", "weight": 50, "enabled": False,
     "anchors": {"1": "1 分", "2": "2 分", "3": "3 分", "4": "4 分", "5": "5 分"}},
]


def _valid_payload() -> str:
    return json.dumps(
        {
            "scores": [
                {"key": "dim-1", "score": 4, "reason": "符合指令"},
                {"key": "dim-2", "score": 3, "reason": "基本连贯"},
            ],
            "tags": ["理解偏差"],
        },
        ensure_ascii=False,
    )


def test_parse_direct_json():
    parsed = scoring.parse_judge_output(_valid_payload(), DIMENSIONS)
    assert len(parsed["scores"]) == 2
    assert parsed["tags"] == ["理解偏差"]


def test_parse_extracts_json_from_prose():
    raw = "我的评分如下：\n" + _valid_payload() + "\n以上。"
    parsed = scoring.parse_judge_output(raw, DIMENSIONS)
    assert parsed["scores"][0]["score"] == 4


def test_parse_invalid_json_raises():
    with pytest.raises(scoring.JudgeError, match="裁判解析失败"):
        scoring.parse_judge_output("这不是 JSON", DIMENSIONS)


def test_parse_missing_dimension_raises():
    raw = json.dumps({"scores": [{"key": "dim-1", "score": 4, "reason": "ok"}], "tags": []}, ensure_ascii=False)
    with pytest.raises(scoring.JudgeError, match="缺少维度 dim-2"):
        scoring.parse_judge_output(raw, DIMENSIONS)


def test_parse_score_must_be_integer():
    payload = json.loads(_valid_payload())
    payload["scores"][0]["score"] = 2.5
    with pytest.raises(scoring.JudgeError, match="1–5 整数"):
        scoring.parse_judge_output(json.dumps(payload, ensure_ascii=False), DIMENSIONS)


def test_parse_unknown_tag_raises():
    payload = json.loads(_valid_payload())
    payload["tags"] = ["乱标签"]
    with pytest.raises(scoring.JudgeError, match="非法标签"):
        scoring.parse_judge_output(json.dumps(payload, ensure_ascii=False), DIMENSIONS)


def test_parse_tags_dedup_and_reason_truncated():
    payload = json.loads(_valid_payload())
    payload["tags"] = ["幻觉", "幻觉"]
    payload["scores"][0]["reason"] = "长" * 600
    parsed = scoring.parse_judge_output(json.dumps(payload, ensure_ascii=False), DIMENSIONS)
    assert parsed["tags"] == ["幻觉"]
    assert len(parsed["scores"][0]["reason"]) == 500


def test_weighted_score():
    parsed = scoring.parse_judge_output(_valid_payload(), DIMENSIONS)
    # (4*20 + 3*30) / (20+30) = 3.4
    assert scoring.weighted_score(parsed["scores"], DIMENSIONS) == 3.4


def test_prompt_contains_dimensions_anchors_and_content():
    messages = scoring.build_judge_messages(
        {"judge_prompt": "请严格执行", "dimensions": DIMENSIONS},
        {"input": "用户问题", "reference": "参考"},
        "助手输出",
    )
    system_text = messages[0]["content"]
    user_text = messages[1]["content"]
    assert "评测裁判" in system_text
    assert "请严格执行" in system_text
    assert "dim-1" in user_text and "dim-2" in user_text
    assert "dim-3" not in user_text  # 停用维度不进入提示词
    assert "1 分" in user_text
    assert "用户问题" in user_text and "助手输出" in user_text and "参考" in user_text
    assert "sk-" not in user_text


def test_judge_sample_success_first_attempt():
    calls = {"count": 0}

    def caller(messages, timeout):
        calls["count"] += 1
        return _valid_payload()

    result = scoring.judge_sample(caller, {"dimensions": DIMENSIONS}, {"input": "q"}, "out", 30)
    assert result["attempts"] == 1
    assert result["weighted_score"] == 3.4
    assert calls["count"] == 1


def test_judge_sample_retries_then_success():
    responses = ["不是JSON", _valid_payload()]

    def caller(messages, timeout):
        return responses.pop(0)

    result = scoring.judge_sample(caller, {"dimensions": DIMENSIONS}, {"input": "q"}, "out", 30)
    assert result["attempts"] == 2
    assert result["weighted_score"] == 3.4


def test_judge_sample_two_failures_raises():
    def caller(messages, timeout):
        return "不是JSON"

    with pytest.raises(scoring.JudgeError):
        scoring.judge_sample(caller, {"dimensions": DIMENSIONS}, {"input": "q"}, "out", 30)


def test_judge_sample_network_error_then_success():
    responses = [llm.LLMError("连接失败：timeout"), _valid_payload()]

    def caller(messages, timeout):
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    result = scoring.judge_sample(caller, {"dimensions": DIMENSIONS}, {"input": "q"}, "out", 30)
    assert result["attempts"] == 2


# ---------------------------------------------------------------------------
# 通过 API 的集成路径
# ---------------------------------------------------------------------------

class FakeLLM:
    def __init__(self, generation: str = "回答：ok", judge_factory=None):
        self.generation = generation
        self.judge_factory = judge_factory or (lambda messages: judge_json_for_messages(messages))
        self.judge_calls = 0

    def chat(self, provider, config, messages, timeout_seconds=60):
        if is_judge_messages(messages):
            self.judge_calls += 1
            return self.judge_factory(messages)
        return self.generation


def _prepare(client):
    dataset = client.post("/api/datasets", json={"name": "裁判集成集"}).json()["data"]
    client.post(f"/api/datasets/{dataset['id']}/samples", json={"input": "问题"})
    rubric_id = next(
        item["id"] for item in client.get("/api/rubrics").json()["data"]["items"] if item["is_builtin"]
    )
    target = client.post(
        "/api/targets",
        json={
            "provider": "ollama",
            "base_url": "http://127.0.0.1:11434",
            "model": "qwen2.5:7b",
            "system_prompt": "你是助手。",
        },
    ).json()["data"]
    return dataset["id"], rubric_id, target["id"]


def _wait(client, run_id):
    import time

    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        data = client.get(f"/api/runs/{run_id}").json()["data"]["run"]
        if data["status"] in ("succeeded", "failed", "canceled", "interrupted"):
            return data
        time.sleep(0.02)
    raise AssertionError("run did not finish")


def test_rule_failure_does_not_block_judge(tmp_db: Path):
    fake = FakeLLM(generation="好的，答案 1")  # 非法 JSON
    app = create_app(db_path=tmp_db, llm_client=fake)
    with TestClient(app) as client:
        dataset_id, rubric_id, target_id = _prepare(client)
        run = client.post(
            "/api/runs",
            json={
                "dataset_id": dataset_id,
                "rubric_id": rubric_id,
                "target_ids": [target_id],
                "rule_config": {"require_json": True},
            },
        ).json()["data"]["run"]
        _wait(client, run["id"])

        samples = client.get(f"/api/runs/{run['id']}/samples").json()["data"]["items"]
        sample = samples[0]
        assert sample["status"] == "succeeded"
        assert sample["rule_passed"] is False  # 规则失败
        assert sample["weighted_score"] == 4.0  # 裁判照常打分
        assert fake.judge_calls == 1

    conn = db.connect(tmp_db)
    try:
        count = conn.execute(
            "SELECT COUNT(*) AS n FROM judge_scores js JOIN run_samples rs ON rs.id = js.run_sample_id WHERE rs.run_id = ?",
            (run["id"],),
        ).fetchone()["n"]
    finally:
        conn.close()
    assert count == 5  # 默认五维


def test_judge_parse_failure_marks_sample_failed(tmp_db: Path):
    fake = FakeLLM(judge_factory=lambda messages: "不是 JSON，也不是片段")
    app = create_app(db_path=tmp_db, llm_client=fake)
    with TestClient(app) as client:
        dataset_id, rubric_id, target_id = _prepare(client)
        run = client.post(
            "/api/runs",
            json={"dataset_id": dataset_id, "rubric_id": rubric_id, "target_ids": [target_id]},
        ).json()["data"]["run"]
        finished = _wait(client, run["id"])
        assert finished["status"] == "succeeded"
        assert finished["failed"] == 1

        sample = client.get(f"/api/runs/{run['id']}/samples").json()["data"]["items"][0]
        assert sample["status"] == "failed"
        assert sample["judge_error"]
        assert "裁判解析失败" in sample["judge_error"]
        assert sample["weighted_score"] is None
        assert fake.judge_calls == 2  # 重试 1 次
    conn = db.connect(tmp_db)
    try:
        count = conn.execute("SELECT COUNT(*) AS n FROM judge_scores").fetchone()["n"]
    finally:
        conn.close()
    assert count == 0


def test_judge_contract_violation_fails_sample(tmp_db: Path):
    def bad_judge(messages):
        payload = json.loads(judge_json_for_messages(messages))
        for item in payload["scores"]:
            item["score"] = 2.5
        return json.dumps(payload, ensure_ascii=False)

    fake = FakeLLM(judge_factory=bad_judge)
    app = create_app(db_path=tmp_db, llm_client=fake)
    with TestClient(app) as client:
        dataset_id, rubric_id, target_id = _prepare(client)
        run = client.post(
            "/api/runs",
            json={"dataset_id": dataset_id, "rubric_id": rubric_id, "target_ids": [target_id]},
        ).json()["data"]["run"]
        _wait(client, run["id"])
        sample = client.get(f"/api/runs/{run['id']}/samples").json()["data"]["items"][0]
        assert sample["status"] == "failed"
        assert sample["judge_error"]
