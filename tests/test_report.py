"""T-13 Markdown 报告测试：六段结构、推荐、BadCase、下载头、数值一致与错误路径。"""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from urllib.parse import unquote

from fastapi.testclient import TestClient

from conftest import is_judge_messages, judge_json_for_messages
from backend import db, metrics, report
from backend.app import (
    MSG_METRICS_UNAVAILABLE,
    MSG_REPORT_NOT_FINISHED,
    MSG_RUN_NOT_FOUND,
    create_app,
)


class ReportLLM:
    def chat(self, provider, config, messages, timeout_seconds=60):
        if is_judge_messages(messages):
            text = "\n".join(str(message.get("content", "")) for message in messages)
            score = 2 if "低分样本" in text else 4
            return judge_json_for_messages(messages, score=score)
        generations = {
            "低分样本": '{"ok": true}',
            "格式样本": "不是 JSON",
            "正常样本": '{"ok": true}',
        }
        return generations.get(messages[-1]["content"], "默认回答")


class BlockingLLM:
    def __init__(self, gate: threading.Event):
        self.gate = gate

    def chat(self, provider, config, messages, timeout_seconds=60):
        if is_judge_messages(messages):
            return judge_json_for_messages(messages)
        self.gate.wait(timeout=10)
        return "回答"


def _wait(client, run_id, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        data = client.get(f"/api/runs/{run_id}").json()["data"]["run"]
        if data["status"] in ("succeeded", "failed", "canceled", "interrupted"):
            return data
        time.sleep(0.02)
    raise AssertionError("run did not finish")


def _stop_runner(app) -> None:
    """运行完成后停止 worker，确保后续清空指标不会被重复 finalize 写回（测试确定性）。"""
    app.state.runner.shutdown()


def _metrics_ready(tmp_db: Path, run_id: int) -> bool:
    conn = db.connect(tmp_db)
    try:
        rows = conn.execute(
            "SELECT metrics FROM run_targets WHERE run_id = ?", (run_id,)
        ).fetchall()
    finally:
        conn.close()
    return bool(rows) and all(row["metrics"] for row in rows)


def _wait_db_metrics(tmp_db: Path, run_id: int, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _metrics_ready(tmp_db, run_id):
            return
        time.sleep(0.02)
    raise AssertionError("metrics not persisted by worker")


def _clear_metrics(tmp_db: Path, run_id: int) -> None:
    conn = db.connect(tmp_db)
    try:
        conn.execute("UPDATE run_targets SET metrics = NULL WHERE run_id = ?", (run_id,))
        conn.commit()
    finally:
        conn.close()


def _prepare(client, dataset_name: str = "报告数据集"):
    dataset = client.post("/api/datasets", json={"name": dataset_name}).json()["data"]
    for text in ("低分样本", "格式样本", "正常样本"):
        client.post(f"/api/datasets/{dataset['id']}/samples", json={"input": text})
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


def test_report_content_and_download(tmp_db: Path):
    app = create_app(db_path=tmp_db, llm_client=ReportLLM())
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
        _wait_db_metrics(tmp_db, run["id"])
        metrics = client.get(f"/api/runs/{run['id']}").json()["data"]["targets"][0]["metrics"]
        assert metrics["composite_score"] == 63.33
        assert metrics["quality_score"] == 3.33

        resp = client.post(f"/api/runs/{run['id']}/report")
        assert resp.status_code == 201
        data = resp.json()["data"]
        filename = data["filename"]
        assert re.match(r"^report-报告数据集-run-\d+-\d{8}-\d{6}\.md$", filename)
        markdown = data["markdown"]
        for section in report.FIXED_SECTIONS:
            assert section in markdown
        assert "报告数据集" in markdown
        assert "版本 A" in markdown
        assert "63.33" in markdown
        assert "3.33" in markdown
        assert "推荐版本：**A**" in markdown
        assert "curl -X POST http://127.0.0.1:<port>/api/runs" in markdown
        assert '"require_json":true' in markdown
        assert "低分样本" in markdown  # Top 5 BadCase
        assert "sk-" not in markdown

        download = client.get(f"/api/runs/{run['id']}/report")
        assert download.status_code == 200
        assert "text/markdown" in download.headers["content-type"]
        disposition = download.headers["content-disposition"]
        assert "attachment" in disposition and "filename*=UTF-8''" in disposition
        downloaded_name = unquote(disposition.split("UTF-8''")[1])
        # 文件名含生成时间：POST/GET 各自生成，格式一致但不要求秒级相同
        assert re.match(r"^report-报告数据集-run-\d+-\d{8}-\d{6}\.md$", downloaded_name)
        assert "报告数据集" in downloaded_name and f"run-{run['id']}" in downloaded_name
        assert download.text == markdown

    conn = db.connect(tmp_db)
    try:
        stored = conn.execute(
            "SELECT metrics FROM run_targets WHERE run_id = ?", (run["id"],)
        ).fetchone()["metrics"]
    finally:
        conn.close()
    assert stored is not None


def test_report_requires_succeeded_run(tmp_db: Path):
    gate = threading.Event()
    app = create_app(db_path=tmp_db, llm_client=BlockingLLM(gate))
    with TestClient(app) as client:
        dataset_id, rubric_id, target_id = _prepare(client)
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
        resp = client.post(f"/api/runs/{run['id']}/report")
        assert resp.status_code == 422
        assert resp.json()["message"] == MSG_REPORT_NOT_FINISHED
        assert client.get(f"/api/runs/{run['id']}/report").status_code == 422
        assert client.post("/api/runs/999999/report").json()["message"] == MSG_RUN_NOT_FOUND


def test_report_filename_sanitizes_dataset_name(tmp_db: Path):
    app = create_app(db_path=tmp_db, llm_client=ReportLLM())
    with TestClient(app) as client:
        dataset_id, rubric_id, target_id = _prepare(client, dataset_name="报告 数据集/测试")
        run = client.post(
            "/api/runs",
            json={"dataset_id": dataset_id, "rubric_id": rubric_id, "target_ids": [target_id]},
        ).json()["data"]["run"]
        _wait(client, run["id"])
        resp = client.post(f"/api/runs/{run['id']}/report")
        assert resp.status_code == 201
        filename = resp.json()["data"]["filename"]
        assert "/" not in filename and "\\" not in filename and " " not in filename
        assert "报告_数据集_测试" in filename


def test_report_immediately_after_succeeded_and_self_heal(tmp_db: Path):
    """D-0010：status=succeeded 后立即出报告；指标缺失时入口同步自愈。"""
    app = create_app(db_path=tmp_db, llm_client=ReportLLM())
    with TestClient(app) as client:
        dataset_id, rubric_id, target_id = _prepare(client)
        run = client.post(
            "/api/runs",
            json={"dataset_id": dataset_id, "rubric_id": rubric_id, "target_ids": [target_id]},
        ).json()["data"]["run"]
        _wait(client, run["id"])  # 只等状态，不等指标
        resp = client.post(f"/api/runs/{run['id']}/report")
        assert resp.status_code == 201
        assert _metrics_ready(tmp_db, run["id"])

        # 等 worker 聚合完成后停止 worker，清空指标模拟聚合未落库/失败窗口，再生成应自愈写回
        _wait_db_metrics(tmp_db, run["id"])
        _stop_runner(app)
        _clear_metrics(tmp_db, run["id"])
        assert not _metrics_ready(tmp_db, run["id"])
        resp2 = client.post(f"/api/runs/{run['id']}/report")
        assert resp2.status_code == 201
        assert _metrics_ready(tmp_db, run["id"])
        assert client.get(f"/api/runs/{run['id']}").json()["data"]["targets"][0]["metrics"] is not None


def test_report_metrics_failure_returns_readable_error(tmp_db: Path, monkeypatch):
    app = create_app(db_path=tmp_db, llm_client=ReportLLM())
    with TestClient(app) as client:
        dataset_id, rubric_id, target_id = _prepare(client)
        run = client.post(
            "/api/runs",
            json={"dataset_id": dataset_id, "rubric_id": rubric_id, "target_ids": [target_id]},
        ).json()["data"]["run"]
        _wait(client, run["id"])
        _wait_db_metrics(tmp_db, run["id"])
        _stop_runner(app)

        def boom(*args, **kwargs):
            raise RuntimeError("模拟指标聚合失败")

        monkeypatch.setattr(metrics, "store_run_metrics", boom)
        _clear_metrics(tmp_db, run["id"])
        resp = client.post(f"/api/runs/{run['id']}/report")
        assert resp.status_code == 500
        body = resp.json()
        assert body["code"] == 500
        assert body["message"] == MSG_METRICS_UNAVAILABLE
        assert body["data"] is None
        assert client.get(f"/api/runs/{run['id']}/report").status_code == 500
