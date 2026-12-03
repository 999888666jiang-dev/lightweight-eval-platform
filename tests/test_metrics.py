"""T-11 指标测试：手算示例、阈值边界、Nvalid=0、舍入、运行详情与 DB 一致性。"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient

from conftest import is_judge_messages, judge_json_for_messages
from backend import db, metrics
from backend.app import create_app


def _sample(
    *,
    status: str = "succeeded",
    rule_passed: bool = True,
    weighted: float | None = 4.0,
    tags: list[str] | None = None,
    rule_result: dict | None = None,
) -> dict:
    return {
        "status": status,
        "rule_passed": rule_passed,
        "weighted_score": weighted,
        "judge_tags": tags or [],
        "rule_result": rule_result,
    }


def test_hand_example_matches_specs():
    """specs/metrics.md §5 手算示例：有效 9 / 失败 1 → 六项数值。"""
    samples: list[dict] = []
    # 5 条：规则通过、S=3.80、完成
    samples.extend(_sample(weighted=3.8) for _ in range(5))
    # 1 条：规则通过、S=2.90、带幻觉标签（不计完成）
    samples.append(_sample(weighted=2.9, tags=["幻觉"]))
    # 3 条：规则未通过、S=4.10；其中 1 条命中禁止词（不合规）
    samples.append(
        _sample(
            rule_passed=False,
            weighted=4.1,
            rule_result={
                "passed": False,
                "items": [
                    {"type": "forbidden_words", "label": "禁止词", "passed": False, "detail": "命中：坏"},
                ],
            },
        )
    )
    samples.append(_sample(rule_passed=False, weighted=4.1))
    samples.append(_sample(rule_passed=False, weighted=4.1))
    # 1 条失败
    samples.append(_sample(status="failed", weighted=None, rule_passed=False))

    result = metrics.compute_metrics(samples)
    assert result["n_total"] == 10
    assert result["n_valid"] == 9
    assert result["n_failed"] == 1
    assert result["failure_rate"] == 10.00
    assert result["instruction_following_rate"] == 66.67
    assert result["task_completion_rate"] == 55.56
    assert result["hallucination_rate"] == 11.11
    assert result["compliance_rate"] == 88.89
    assert result["quality_score"] == 3.80
    assert result["composite_score"] == 72.04


def test_threshold_boundary_inclusive():
    samples = [
        _sample(weighted=3.00),
        _sample(weighted=2.99),
    ]
    result = metrics.compute_metrics(samples)
    assert result["n_valid"] == 2
    assert result["task_completion_rate"] == 50.00  # 3.00 计入、2.99 不计入


def test_quality_rounding_half_up():
    # (3.00 + 2.99) / 2 = 2.995 → half-up 2 位 = 3.00
    samples = [_sample(weighted=3.00), _sample(weighted=2.99)]
    result = metrics.compute_metrics(samples)
    assert result["quality_score"] == 3.00


def test_nvalid_zero():
    samples = [_sample(status="failed", weighted=None, rule_passed=False) for _ in range(3)]
    result = metrics.compute_metrics(samples)
    assert result["n_total"] == 3
    assert result["n_valid"] == 0
    assert result["n_failed"] == 3
    assert result["failure_rate"] == 100.00
    for key in metrics.METRIC_KEYS:
        assert result[key] is None
    assert result["composite_score"] is None


def test_round_half_up_helper():
    assert metrics.round_half_up(2.675) == 2.68
    assert metrics.round_half_up(1.005) == 1.01
    assert metrics.round_half_up(2.994) == 2.99


def test_missing_scores_gives_null_quality():
    samples = [_sample(weighted=None)]
    result = metrics.compute_metrics(samples)
    assert result["n_valid"] == 1
    assert result["quality_score"] is None
    assert result["composite_score"] is None


# ---------------------------------------------------------------------------
# 集成：运行完成后写入 run_targets.metrics 并由详情接口返回
# ---------------------------------------------------------------------------

class FakeLLM:
    def chat(self, provider, config, messages, timeout_seconds=60):
        if is_judge_messages(messages):
            return judge_json_for_messages(messages, score=4)
        return "回答：" + messages[-1]["content"]


def _prepare(client, samples: int = 2):
    dataset = client.post("/api/datasets", json={"name": "指标数据集"}).json()["data"]
    for index in range(samples):
        client.post(f"/api/datasets/{dataset['id']}/samples", json={"input": "问题 %d" % index})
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


def _wait_metrics(client, run_id: int, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        detail = client.get(f"/api/runs/{run_id}").json()["data"]
        if detail["run"]["status"] in ("succeeded", "failed", "canceled", "interrupted"):
            target_metrics = detail["targets"][0]["metrics"] if detail["targets"] else None
            if target_metrics is not None:
                return target_metrics
        time.sleep(0.02)
    raise AssertionError("metrics not available")


def test_run_detail_returns_metrics_and_db_matches(tmp_db: Path):
    app = create_app(db_path=tmp_db, llm_client=FakeLLM())
    with TestClient(app) as client:
        dataset_id, rubric_id, target_id = _prepare(client, samples=2)
        run = client.post(
            "/api/runs",
            json={"dataset_id": dataset_id, "rubric_id": rubric_id, "target_ids": [target_id]},
        ).json()["data"]["run"]
        result = _wait_metrics(client, run["id"])
        assert result["n_total"] == 2
        assert result["n_valid"] == 2
        assert result["n_failed"] == 0
        assert result["failure_rate"] == 0.0
        assert result["instruction_following_rate"] == 100.0
        assert result["task_completion_rate"] == 100.0
        assert result["hallucination_rate"] == 0.0
        assert result["compliance_rate"] == 100.0
        assert result["quality_score"] == 4.0
        assert result["composite_score"] == 98.00
        assert result["target_label"] == "A"

    conn = db.connect(tmp_db)
    try:
        stored = json.loads(
            conn.execute("SELECT metrics FROM run_targets WHERE run_id = ?", (run["id"],)).fetchone()["metrics"]
        )
        judge_count = conn.execute(
            "SELECT COUNT(*) AS n FROM judge_scores js JOIN run_samples rs ON rs.id = js.run_sample_id WHERE rs.run_id = ?",
            (run["id"],),
        ).fetchone()["n"]
    finally:
        conn.close()
    assert stored == result
    assert judge_count == 10  # 2 样本 × 默认五维


class BlockingLLM:
    def __init__(self, gate: threading.Event):
        self.gate = gate

    def chat(self, provider, config, messages, timeout_seconds=60):
        if is_judge_messages(messages):
            return judge_json_for_messages(messages)
        self.gate.wait(timeout=10)
        return "回答"


def test_canceled_run_has_no_metrics(tmp_db: Path):
    gate = threading.Event()
    app = create_app(db_path=tmp_db, llm_client=BlockingLLM(gate))
    with TestClient(app) as client:
        dataset_id, rubric_id, target_id = _prepare(client, samples=2)
        run = client.post(
            "/api/runs",
            json={"dataset_id": dataset_id, "rubric_id": rubric_id, "target_ids": [target_id]},
        ).json()["data"]["run"]
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            status = client.get(f"/api/runs/{run['id']}").json()["data"]["run"]["status"]
            if status == "running":
                break
            time.sleep(0.01)
        assert client.post(f"/api/runs/{run['id']}/cancel").status_code == 200
        gate.set()
        time.sleep(0.2)
        detail = client.get(f"/api/runs/{run['id']}").json()["data"]
        assert detail["run"]["status"] == "canceled"
        assert detail["targets"][0]["metrics"] is None
    conn = db.connect(tmp_db)
    try:
        row = conn.execute("SELECT metrics FROM run_targets WHERE run_id = ?", (run["id"],)).fetchone()
    finally:
        conn.close()
    assert row["metrics"] is None
