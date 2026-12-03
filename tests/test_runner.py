"""T-09 执行器测试：取消、重启对账、重跑、无重复执行、单样本失败、线程回收。"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient

from conftest import is_judge_messages, judge_json_for_messages
from backend import db, llm
from backend.app import create_app


class FastLLM:
    def __init__(self, fail_on: str | None = None):
        self.calls = 0
        self.fail_on = fail_on

    def chat(self, provider, config, messages, timeout_seconds=60):
        if is_judge_messages(messages):
            return judge_json_for_messages(messages)
        self.calls += 1
        content = messages[-1]["content"]
        if self.fail_on and self.fail_on in content:
            raise llm.LLMError("连接失败：模拟失败")
        return "回答：" + content


class GateLLM:
    """第一次生成调用阻塞在 gate 上，用于稳定测试取消；裁判调用不阻塞。"""

    def __init__(self, gate: threading.Event):
        self.gate = gate
        self.calls = 0
        self._lock = threading.Lock()

    def chat(self, provider, config, messages, timeout_seconds=60):
        if is_judge_messages(messages):
            return judge_json_for_messages(messages)
        with self._lock:
            self.calls += 1
        self.gate.wait(timeout=10)
        return "回答：" + messages[-1]["content"]


class TrackingLLM:
    """记录同一运行内的最大并发生成调用数（验证 concurrency 语义）；裁判调用不计入。"""

    def __init__(self, delay: float = 0.05):
        self.delay = delay
        self.active = 0
        self.max_active = 0
        self._lock = threading.Lock()

    def chat(self, provider, config, messages, timeout_seconds=60):
        if is_judge_messages(messages):
            return judge_json_for_messages(messages)
        with self._lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        time.sleep(self.delay)
        with self._lock:
            self.active -= 1
        return "回答：" + messages[-1]["content"]


def _prepare(client, inputs: list[str], *, targets: int = 1):
    dataset = client.post("/api/datasets", json={"name": "执行器数据集"}).json()["data"]
    for text in inputs:
        client.post(f"/api/datasets/{dataset['id']}/samples", json={"input": text})
    rubrics = client.get("/api/rubrics").json()["data"]["items"]
    rubric_id = next(item["id"] for item in rubrics if item["is_builtin"])
    target_ids = []
    for _ in range(targets):
        target = client.post(
            "/api/targets",
            json={
                "provider": "ollama",
                "base_url": "http://127.0.0.1:11434",
                "model": "qwen2.5:7b",
                "system_prompt": "你是评测助手。",
            },
        ).json()["data"]
        target_ids.append(target["id"])
    return dataset["id"], rubric_id, target_ids


def _create_run(client, dataset_id, rubric_id, target_ids, **extra):
    payload = {"dataset_id": dataset_id, "rubric_id": rubric_id, "target_ids": target_ids}
    payload.update(extra)
    return client.post("/api/runs", json=payload)


def _wait_run(client, run_id: int, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        data = client.get(f"/api/runs/{run_id}").json()["data"]["run"]
        if data["status"] in ("succeeded", "failed", "canceled", "interrupted"):
            return data
        time.sleep(0.02)
    raise AssertionError("run did not finish in time")


def _insert_interrupted_candidate(tmp_db: Path) -> int:
    """手工构造一个 running 运行（1 完成 + 1 pending 样本），用于重启对账测试。"""
    conn = db.connect(tmp_db)
    try:
        stamp = db.now_iso()
        dataset_id = int(
            conn.execute(
                "INSERT INTO datasets (name, created_at, updated_at) VALUES ('对账数据集', ?, ?)",
                (stamp, stamp),
            ).lastrowid
        )
        sample_ids = []
        for index, text in enumerate(("问题 0", "问题 1")):
            sample_ids.append(
                int(
                    conn.execute(
                        """INSERT INTO samples (dataset_id, position, input, reference, metadata, created_at, updated_at)
                           VALUES (?, ?, ?, '', '{}', ?, ?)""",
                        (dataset_id, index, text, stamp, stamp),
                    ).lastrowid
                )
            )
        target_id = int(
            conn.execute(
                """INSERT INTO targets
                   (label, provider, base_url, model, system_prompt, temperature, status, created_at, updated_at)
                   VALUES ('A', 'ollama', 'http://127.0.0.1:11434', 'qwen2.5:7b', '你是助手。', 0.7, 'untested', ?, ?)""",
                (stamp, stamp),
            ).lastrowid
        )
        rubric_id = int(conn.execute("SELECT id FROM rubrics ORDER BY id ASC LIMIT 1").fetchone()["id"])
        snapshot = {
            "schema": 2,
            "dataset": {
                "id": dataset_id,
                "name": "对账数据集",
                "samples": [
                    {"index": index, "sample_id": sample_ids[index], "input": "问题 %d" % index, "reference": "", "metadata": {}}
                    for index in range(2)
                ],
            },
            "rubric": {"id": rubric_id, "name": "默认五维", "judge_prompt": "", "dimensions": []},
            "rule_config": {
                "non_empty": True,
                "max_length": None,
                "require_json": False,
                "must_include": [],
                "forbidden_words": [],
                "reference_match": "none",
            },
            "threshold": 3.0,
        }
        target_snapshot = {
            "target_id": target_id,
            "label": "A",
            "provider": "ollama",
            "base_url": "http://127.0.0.1:11434",
            "model": "qwen2.5:7b",
            "system_prompt": "你是助手。",
            "temperature": 0.7,
            "max_tokens": None,
        }
        run_id = int(
            conn.execute(
                """INSERT INTO runs
                   (dataset_id, rubric_id, status, concurrency, timeout_seconds, retry_count,
                    total, completed, failed, rule_config, snapshot, created_at, started_at)
                   VALUES (?, ?, 'running', 2, 60, 1, 2, 1, 0, ?, ?, ?, ?)""",
                (
                    dataset_id,
                    rubric_id,
                    json.dumps(snapshot["rule_config"], ensure_ascii=False),
                    json.dumps(snapshot, ensure_ascii=False),
                    stamp,
                    stamp,
                ),
            ).lastrowid
        )
        run_target_id = int(
            conn.execute(
                """INSERT INTO run_targets (run_id, target_id, label, snapshot, metrics, created_at, updated_at)
                   VALUES (?, ?, 'A', ?, NULL, ?, ?)""",
                (run_id, target_id, json.dumps(target_snapshot, ensure_ascii=False), stamp, stamp),
            ).lastrowid
        )
        conn.execute(
            """INSERT INTO run_samples
               (run_id, run_target_id, sample_index, output, status, judge_tags, attempt, created_at, updated_at)
               VALUES (?, ?, 0, '已完成输出', 'succeeded', '[]', 1, ?, ?)""",
            (run_id, run_target_id, stamp, stamp),
        )
        conn.execute(
            """INSERT INTO run_samples
               (run_id, run_target_id, sample_index, output, status, judge_tags, attempt, created_at, updated_at)
               VALUES (?, ?, 1, '', 'pending', '[]', 0, ?, ?)""",
            (run_id, run_target_id, stamp, stamp),
        )
        conn.commit()
        return run_id
    finally:
        conn.close()


def test_cancel_stops_new_results(tmp_db: Path):
    gate = threading.Event()
    fake = GateLLM(gate)
    app = create_app(db_path=tmp_db, llm_client=fake)
    with TestClient(app) as client:
        dataset_id, rubric_id, target_ids = _prepare(client, ["问题 1", "问题 2", "问题 3"])
        run = _create_run(client, dataset_id, rubric_id, target_ids).json()["data"]["run"]

        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            progress = client.get(f"/api/runs/{run['id']}/progress").json()["data"]
            if fake.calls >= 1 and progress["status"] == "running":
                break
            time.sleep(0.01)
        else:
            raise AssertionError("worker did not start")
        completed_before = progress["completed"]

        resp = client.post(f"/api/runs/{run['id']}/cancel")
        assert resp.status_code == 200
        assert resp.json()["data"]["status"] == "canceled"

        gate.set()  # 放行被阻塞的调用；结果应被丢弃
        time.sleep(0.4)

        progress_after = client.get(f"/api/runs/{run['id']}/progress").json()["data"]
        assert progress_after["status"] == "canceled"
        assert progress_after["completed"] == completed_before
        samples = client.get(f"/api/runs/{run['id']}/samples").json()["data"]["items"]
        assert all(item["status"] == "canceled" for item in samples)
        assert not any(item["status"] == "running" for item in samples)


def test_restart_reconciliation_and_rerun(tmp_db: Path):
    create_app(db_path=tmp_db)  # 先初始化库
    old_run_id = _insert_interrupted_candidate(tmp_db)

    app = create_app(db_path=tmp_db, llm_client=FastLLM())
    reconciled = db.get_run(tmp_db, old_run_id)
    assert reconciled is not None
    assert reconciled["status"] == "interrupted"

    conn = db.connect(tmp_db)
    try:
        statuses = [
            row["status"]
            for row in conn.execute(
                "SELECT status FROM run_samples WHERE run_id = ? ORDER BY sample_index", (old_run_id,)
            )
        ]
    finally:
        conn.close()
    assert statuses == ["succeeded", "canceled"]

    with TestClient(app) as client:
        rerun = client.post(f"/api/runs/{old_run_id}/rerun")
        assert rerun.status_code == 201
        new_run = rerun.json()["data"]["run"]
        assert new_run["id"] != old_run_id
        assert new_run["parent_run_id"] == old_run_id
        finished = _wait_run(client, new_run["id"])
        assert finished["status"] == "succeeded"
        assert finished["completed"] == 2

        original = client.get(f"/api/runs/{old_run_id}").json()["data"]["run"]
        assert original["status"] == "interrupted"
        assert original["completed"] == 1


def test_rerun_completed_run_is_rejected(tmp_db: Path):
    fake = FastLLM()
    app = create_app(db_path=tmp_db, llm_client=fake)
    with TestClient(app) as client:
        dataset_id, rubric_id, target_ids = _prepare(client, ["问题 1"])
        run = _create_run(client, dataset_id, rubric_id, target_ids).json()["data"]["run"]
        _wait_run(client, run["id"])
        resp = client.post(f"/api/runs/{run['id']}/rerun")
        assert resp.status_code == 409


def test_no_duplicate_sample_rows(tmp_db: Path):
    fake = FastLLM()
    app = create_app(db_path=tmp_db, llm_client=fake)
    with TestClient(app) as client:
        dataset_id, rubric_id, target_ids = _prepare(client, ["问题 1", "问题 2"], targets=2)
        run = _create_run(client, dataset_id, rubric_id, target_ids).json()["data"]["run"]
        _wait_run(client, run["id"])

        conn = db.connect(tmp_db)
        try:
            total = conn.execute(
                "SELECT COUNT(*) AS n FROM run_samples WHERE run_id = ?", (run["id"],)
            ).fetchone()["n"]
            distinct = conn.execute(
                "SELECT COUNT(*) AS n FROM (SELECT run_target_id, sample_index FROM run_samples WHERE run_id = ? GROUP BY run_target_id, sample_index)",
                (run["id"],),
            ).fetchone()["n"]
        finally:
            conn.close()
        assert total == 4
        assert distinct == 4


def test_single_sample_failure_does_not_stop_batch(tmp_db: Path):
    fake = FastLLM(fail_on="坏")
    app = create_app(db_path=tmp_db, llm_client=fake)
    with TestClient(app) as client:
        dataset_id, rubric_id, target_ids = _prepare(client, ["好问题", "坏问题"])
        run = _create_run(client, dataset_id, rubric_id, target_ids).json()["data"]["run"]
        finished = _wait_run(client, run["id"])
        assert finished["status"] == "succeeded"
        assert finished["completed"] == 2
        assert finished["failed"] == 1

        items = client.get(f"/api/runs/{run['id']}/samples").json()["data"]["items"]
        by_input = {item["input"]: item for item in items}
        assert by_input["好问题"]["status"] == "succeeded"
        assert by_input["坏问题"]["status"] == "failed"
        assert by_input["坏问题"]["failure_reason"]
        assert "模拟失败" in by_input["坏问题"]["failure_reason"]


def test_runner_threads_shutdown(tmp_db: Path):
    fake = FastLLM()
    app = create_app(db_path=tmp_db, llm_client=fake)
    with TestClient(app) as client:
        dataset_id, rubric_id, target_ids = _prepare(client, ["问题 1"])
        run = _create_run(client, dataset_id, rubric_id, target_ids).json()["data"]["run"]
        _wait_run(client, run["id"])
    # TestClient 退出触发 lifespan shutdown
    assert app.state.runner.active_thread_count() == 0


def test_run_concurrency_is_respected(tmp_db: Path):
    fake = TrackingLLM()
    app = create_app(db_path=tmp_db, llm_client=fake)
    with TestClient(app) as client:
        dataset_id, rubric_id, target_ids = _prepare(client, ["问题 1", "问题 2", "问题 3"])
        run = _create_run(
            client, dataset_id, rubric_id, target_ids, concurrency=1
        ).json()["data"]["run"]
        _wait_run(client, run["id"])
    assert fake.max_active == 1


def test_three_queued_runs_complete_independently(tmp_db: Path):
    fake = FastLLM()
    app = create_app(db_path=tmp_db, llm_client=fake)
    with TestClient(app) as client:
        dataset_id, rubric_id, target_ids = _prepare(client, ["问题 1", "问题 2"])
        runs = [
            _create_run(client, dataset_id, rubric_id, target_ids).json()["data"]["run"]
            for _ in range(3)
        ]
        for run in runs:
            finished = _wait_run(client, run["id"])
            assert finished["status"] == "succeeded"
            assert finished["completed"] == finished["total"] == 2
    conn = db.connect(tmp_db)
    try:
        for run in runs:
            count = conn.execute(
                "SELECT COUNT(*) AS n FROM run_samples WHERE run_id = ?", (run["id"],)
            ).fetchone()["n"]
            assert count == 2
    finally:
        conn.close()


def test_worker_count_env_clamped(monkeypatch):
    from backend import runner

    monkeypatch.setenv("EVAL_WORKER_THREADS", "9")
    assert runner.resolve_worker_count() == 3
    monkeypatch.setenv("EVAL_WORKER_THREADS", "0")
    assert runner.resolve_worker_count() == 1
    monkeypatch.setenv("EVAL_WORKER_THREADS", "bad")
    assert runner.resolve_worker_count() == 2
