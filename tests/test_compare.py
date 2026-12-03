"""T-13 多版本对比测试：表格/推荐/雷达/下钻、兼容性校验与状态过滤。"""

from __future__ import annotations

import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient

from conftest import is_judge_messages, judge_json_for_messages
from backend import db
from backend.app import (
    MSG_COMPARE_INCOMPATIBLE,
    MSG_COMPARE_INCOMPLETE,
    MSG_COMPARE_RUNS_LIMIT,
    MSG_RUN_NOT_FOUND,
    create_app,
)


class ScoreByModelLLM:
    def __init__(self):
        self.gate: threading.Event | None = None

    def chat(self, provider, config, messages, timeout_seconds=60):
        if is_judge_messages(messages):
            score = 2 if config.get("model") == "model-b" else 4
            return judge_json_for_messages(messages, score=score)
        if self.gate is not None:
            self.gate.wait(timeout=10)
        return "回答：" + messages[-1]["content"]


def _prepare(client, dataset_name: str = "对比数据集"):
    dataset = client.post("/api/datasets", json={"name": dataset_name}).json()["data"]
    for text in ("问题 1", "问题 2"):
        client.post(f"/api/datasets/{dataset['id']}/samples", json={"input": text})
    rubric_id = next(
        item["id"] for item in client.get("/api/rubrics").json()["data"]["items"] if item["is_builtin"]
    )
    target_a = client.post(
        "/api/targets",
        json={
            "provider": "ollama",
            "base_url": "http://127.0.0.1:11434",
            "model": "model-a",
            "system_prompt": "你是助手。",
        },
    ).json()["data"]
    target_b = client.post(
        "/api/targets",
        json={
            "provider": "ollama",
            "base_url": "http://127.0.0.1:11434",
            "model": "model-b",
            "system_prompt": "你是助手。",
        },
    ).json()["data"]
    return dataset["id"], rubric_id, target_a["id"], target_b["id"]


def _wait(client, run_id, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        data = client.get(f"/api/runs/{run_id}").json()["data"]["run"]
        if data["status"] in ("succeeded", "failed", "canceled", "interrupted"):
            return data
        time.sleep(0.02)
    raise AssertionError("run did not finish")


def _make_run(client, dataset_id, rubric_id, target_id, **extra):
    payload = {"dataset_id": dataset_id, "rubric_id": rubric_id, "target_ids": [target_id]}
    payload.update(extra)
    run = client.post("/api/runs", json=payload).json()["data"]["run"]
    return _wait(client, run["id"])


def _wait_metrics(client, run_id, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        detail = client.get(f"/api/runs/{run_id}").json()["data"]
        if detail["targets"] and detail["targets"][0]["metrics"] is not None:
            return detail["targets"][0]["metrics"]
        time.sleep(0.02)
    raise AssertionError("metrics missing")


def _clear_metrics(tmp_db: Path, run_ids: list[int]) -> None:
    conn = db.connect(tmp_db)
    try:
        for run_id in run_ids:
            conn.execute("UPDATE run_targets SET metrics = NULL WHERE run_id = ?", (run_id,))
        conn.commit()
    finally:
        conn.close()


def _metrics_present(tmp_db: Path, run_id: int) -> bool:
    conn = db.connect(tmp_db)
    try:
        rows = conn.execute(
            "SELECT metrics FROM run_targets WHERE run_id = ?", (run_id,)
        ).fetchall()
    finally:
        conn.close()
    return bool(rows) and all(row["metrics"] for row in rows)


def test_compare_table_recommendation_radar_and_samples(tmp_db: Path):
    app = create_app(db_path=tmp_db, llm_client=ScoreByModelLLM())
    with TestClient(app) as client:
        dataset_id, rubric_id, target_a, target_b = _prepare(client)
        run_a = _make_run(client, dataset_id, rubric_id, target_a)
        run_b = _make_run(client, dataset_id, rubric_id, target_b)
        metrics_a = _wait_metrics(client, run_a["id"])
        metrics_b = _wait_metrics(client, run_b["id"])
        assert metrics_a["composite_score"] == 98.00
        assert metrics_b["composite_score"] == 64.00

        resp = client.get(f"/api/compare?run_ids={run_a['id']},{run_b['id']}")
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["comparable"] is True
        assert data["hint"] is None
        assert len(data["runs"]) == 2
        labels = {item["target_label"]: item for item in data["runs"]}
        assert labels["A"]["metrics"]["composite_score"] == 98.00
        assert labels["B"]["metrics"]["composite_score"] == 64.00
        assert data["recommended_run_id"] == run_a["id"]
        assert data["recommended_label"] == "A"

        radar = {item["target_label"]: item["axes"] for item in data["radar"]}
        assert radar["A"]["instruction_following"] == 100.0
        assert radar["A"]["hallucination_suppression"] == 100.0
        assert radar["A"]["quality"] == 80.0
        assert radar["B"]["quality"] == 40.0

        samples = data["samples"]
        assert samples["total"] == 2
        assert len(samples["items"]) == 2
        first = samples["items"][0]
        assert first["input"] == "问题 1"
        outputs = {version["target_label"]: version["output"] for version in first["versions"]}
        assert outputs["A"].startswith("回答：")
        assert outputs["B"].startswith("回答：")
        scores = {version["target_label"]: version["weighted_score"] for version in first["versions"]}
        assert scores["A"] == 4.0 and scores["B"] == 2.0


def test_compare_requires_two_completed_runs(tmp_db: Path):
    app = create_app(db_path=tmp_db, llm_client=ScoreByModelLLM())
    with TestClient(app) as client:
        dataset_id, rubric_id, target_a, _ = _prepare(client)
        run = _make_run(client, dataset_id, rubric_id, target_a)
        _wait_metrics(client, run["id"])
        data = client.get(f"/api/compare?run_ids={run['id']}").json()["data"]
        assert data["comparable"] is False
        assert data["hint"] == MSG_COMPARE_INCOMPLETE
        assert client.get("/api/compare?run_ids=999999").json()["message"] == MSG_RUN_NOT_FOUND
        assert client.get("/api/compare?run_ids=1,2,3,4,5,6").json()["message"] == MSG_COMPARE_RUNS_LIMIT


def test_compare_rejects_dataset_or_rubric_mismatch(tmp_db: Path):
    app = create_app(db_path=tmp_db, llm_client=ScoreByModelLLM())
    with TestClient(app) as client:
        dataset_id, rubric_id, target_a, target_b = _prepare(client)
        run_a = _make_run(client, dataset_id, rubric_id, target_a)
        _wait_metrics(client, run_a["id"])

        # 不同数据集（同一 Rubric）
        other_dataset = client.post("/api/datasets", json={"name": "另一个数据集"}).json()["data"]
        client.post(f"/api/datasets/{other_dataset['id']}/samples", json={"input": "问题 X"})
        run_other = _make_run(client, other_dataset["id"], rubric_id, target_b)
        _wait_metrics(client, run_other["id"])
        resp = client.get(f"/api/compare?run_ids={run_a['id']},{run_other['id']}")
        assert resp.status_code == 422
        assert resp.json()["message"] == MSG_COMPARE_INCOMPATIBLE

        # 不同 Rubric（同一数据集）
        rubric_payload = {
            "name": "对比专用 Rubric",
            "judge_prompt": "请评分",
            "dimensions": [
                {
                    "name": "准确性",
                    "description": "答案准确性",
                    "weight": 100,
                    "anchors": {"1": "差", "2": "较差", "3": "一般", "4": "较好", "5": "好"},
                }
            ],
        }
        new_rubric = client.post("/api/rubrics", json=rubric_payload).json()["data"]
        run_rubric = _make_run(client, dataset_id, new_rubric["id"], target_b)
        _wait_metrics(client, run_rubric["id"])
        resp = client.get(f"/api/compare?run_ids={run_a['id']},{run_rubric['id']}")
        assert resp.status_code == 422
        assert resp.json()["message"] == MSG_COMPARE_INCOMPATIBLE


def test_compare_self_heals_missing_metrics(tmp_db: Path):
    """D-0010：对比入口在 succeeded 但指标缺失时同步聚合，不返回空表。"""
    app = create_app(db_path=tmp_db, llm_client=ScoreByModelLLM())
    with TestClient(app) as client:
        dataset_id, rubric_id, target_a, target_b = _prepare(client)
        run_a = _make_run(client, dataset_id, rubric_id, target_a)
        run_b = _make_run(client, dataset_id, rubric_id, target_b)
        _wait_metrics(client, run_a["id"])
        _wait_metrics(client, run_b["id"])
        app.state.runner.shutdown()  # 停止 worker，避免清空后又被重复 finalize 写回
        _clear_metrics(tmp_db, [run_a["id"], run_b["id"]])
        assert not _metrics_present(tmp_db, run_a["id"])
        assert not _metrics_present(tmp_db, run_b["id"])

        data = client.get(f"/api/compare?run_ids={run_a['id']},{run_b['id']}").json()["data"]
        assert data["comparable"] is True
        assert len(data["runs"]) == 2
        assert all(item["metrics"]["composite_score"] is not None for item in data["runs"])
        assert _metrics_present(tmp_db, run_a["id"])
        assert _metrics_present(tmp_db, run_b["id"])


def test_compare_tie_break_prefers_label_order(tmp_db: Path):
    """R-08 并列规则：综合分/完成率/质量均相同 → 版本标识字母序在前者优先。"""
    app = create_app(db_path=tmp_db, llm_client=ScoreByModelLLM())
    with TestClient(app) as client:
        dataset = client.post("/api/datasets", json={"name": "并列对比集"}).json()["data"]
        client.post(f"/api/datasets/{dataset['id']}/samples", json={"input": "问题 1"})
        rubric_id = next(
            item["id"] for item in client.get("/api/rubrics").json()["data"]["items"] if item["is_builtin"]
        )
        target_a = client.post(
            "/api/targets",
            json={
                "provider": "ollama",
                "base_url": "http://127.0.0.1:11434",
                "model": "model-a",
                "system_prompt": "提示词一",
            },
        ).json()["data"]
        target_b = client.post(
            "/api/targets",
            json={
                "provider": "ollama",
                "base_url": "http://127.0.0.1:11434",
                "model": "model-a",
                "system_prompt": "提示词二",
            },
        ).json()["data"]
        run_a = _make_run(client, dataset["id"], rubric_id, target_a["id"])
        run_b = _make_run(client, dataset["id"], rubric_id, target_b["id"])
        metrics_a = _wait_metrics(client, run_a["id"])
        metrics_b = _wait_metrics(client, run_b["id"])
        assert metrics_a["composite_score"] == metrics_b["composite_score"]
        data = client.get(f"/api/compare?run_ids={run_a['id']},{run_b['id']}").json()["data"]
        assert data["comparable"] is True
        assert data["recommended_label"] == "A"
        assert data["recommended_run_id"] == run_a["id"]


def test_compare_ignores_canceled_run(tmp_db: Path):
    fast_app = create_app(db_path=tmp_db, llm_client=ScoreByModelLLM())
    with TestClient(fast_app) as client:
        dataset_id, rubric_id, target_a, target_b = _prepare(client)
        run_a = _make_run(client, dataset_id, rubric_id, target_a)
        _wait_metrics(client, run_a["id"])

    gate = threading.Event()
    gated = ScoreByModelLLM()
    gated.gate = gate
    slow_app = create_app(db_path=tmp_db, llm_client=gated)
    with TestClient(slow_app) as client:
        run_b = client.post(
            "/api/runs",
            json={"dataset_id": dataset_id, "rubric_id": rubric_id, "target_ids": [target_b]},
        ).json()["data"]["run"]
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            status = client.get(f"/api/runs/{run_b['id']}").json()["data"]["run"]["status"]
            if status == "running":
                break
            time.sleep(0.01)
        assert client.post(f"/api/runs/{run_b['id']}/cancel").status_code == 200
        gate.set()
        time.sleep(0.2)
        data = client.get(f"/api/compare?run_ids={run_a['id']},{run_b['id']}").json()["data"]
        assert data["comparable"] is False
        assert data["hint"] == MSG_COMPARE_INCOMPLETE
