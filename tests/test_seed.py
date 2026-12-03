"""T-15 示例资产 / seed 测试：首次 201、重复 200 原句、幂等、缺文件 422、导入后可跑。"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from conftest import is_judge_messages, judge_json_for_messages
from backend import db, seed
from backend.app import (
    MSG_SEED_ALREADY,
    MSG_SEED_IMPORTED,
    create_app,
)

EXAMPLES_DIR = Path(__file__).resolve().parents[1] / "docs" / "examples"


class FastLLM:
    def chat(self, provider, config, messages, timeout_seconds=60):
        if is_judge_messages(messages):
            return judge_json_for_messages(messages)
        return "回答：" + messages[-1]["content"]


def _counts(client) -> dict:
    datasets = client.get("/api/datasets?page_size=100").json()["data"]
    rubrics = client.get("/api/rubrics").json()["data"]
    targets = client.get("/api/targets").json()["data"]
    samples = 0
    for dataset in datasets["items"]:
        if dataset["name"] == seed.DATASET_NAME:
            samples = dataset["sample_count"]
    return {
        "datasets": datasets["total"],
        "rubrics": rubrics["total"],
        "targets": targets["total"],
        "samples": samples,
    }


def test_example_files_parse_and_counts():
    dataset = json.loads((EXAMPLES_DIR / "demo_dataset.json").read_text(encoding="utf-8"))
    rubric = json.loads((EXAMPLES_DIR / "demo_rubric.json").read_text(encoding="utf-8"))
    targets = json.loads((EXAMPLES_DIR / "demo_targets.json").read_text(encoding="utf-8"))
    badcase = json.loads((EXAMPLES_DIR / "badcase_sample.json").read_text(encoding="utf-8"))
    assert len(dataset["samples"]) >= 20
    assert len(rubric["dimensions"]) == 5
    assert sum(float(item["weight"]) for item in rubric["dimensions"]) == 100
    assert len(targets) == 2
    assert isinstance(badcase, list) and badcase and badcase[0]["tags"]
    assert (EXAMPLES_DIR / "demo_report.md").is_file()
    assert (EXAMPLES_DIR / "README.md").is_file()


def test_seed_first_then_repeat(client, tmp_db):
    first = client.post("/api/seed")
    assert first.status_code == 201
    first_data = first.json()
    assert first_data["message"] == MSG_SEED_IMPORTED
    data = first_data["data"]
    assert data["already"] is False
    assert data["dataset"]["name"] == seed.DATASET_NAME
    assert data["dataset"]["sample_count"] >= 20
    assert len(data["targets"]) == 2
    assert all(item["created"] for item in data["targets"])
    assert data["rubric"]["name"] == seed.RUBRIC_NAME

    counts_after_first = _counts(client)
    assert counts_after_first["samples"] >= 20
    assert counts_after_first["targets"] == 2
    assert counts_after_first["rubrics"] == 1

    second = client.post("/api/seed")
    assert second.status_code == 200
    second_data = second.json()
    assert second_data["message"] == MSG_SEED_ALREADY
    assert second_data["data"]["already"] is True
    assert second_data["data"]["created"] == {"datasets": 0, "samples": 0, "rubrics": 0, "targets": 0}
    assert _counts(client) == counts_after_first

    # DB 直查也一致
    conn = db.connect(tmp_db)
    try:
        dataset_count = conn.execute(
            "SELECT COUNT(*) AS n FROM datasets WHERE name = ?", (seed.DATASET_NAME,)
        ).fetchone()["n"]
        target_count = conn.execute("SELECT COUNT(*) AS n FROM targets").fetchone()["n"]
    finally:
        conn.close()
    assert dataset_count == 1
    assert target_count == 2


def test_seed_partial_supplement_targets(client):
    assert client.post("/api/seed").status_code == 201
    targets = client.get("/api/targets").json()["data"]["items"]
    for target in targets:
        assert client.delete("/api/targets/%d" % target["id"]).status_code == 200
    assert client.get("/api/targets").json()["data"]["total"] == 0

    resp = client.post("/api/seed")
    assert resp.status_code == 201
    assert resp.json()["data"]["created"]["targets"] == 2
    assert client.get("/api/targets").json()["data"]["total"] == 2
    assert _counts(client)["samples"] >= 20
    assert _counts(client)["datasets"] == 1


def test_seed_missing_or_corrupt_file(tmp_path, monkeypatch):
    app = create_app(db_path=tmp_path / "missing.db")
    with TestClient(app) as client:
        empty_dir = tmp_path / "examples-empty"
        empty_dir.mkdir()
        monkeypatch.setattr(seed, "EXAMPLES_DIR", empty_dir)
        resp = client.post("/api/seed")
        assert resp.status_code == 422
        assert resp.json()["data"] is None
        assert "示例数据文件缺失" in resp.json()["message"]

        corrupt_dir = tmp_path / "examples-corrupt"
        corrupt_dir.mkdir()
        (corrupt_dir / "demo_dataset.json").write_text("不是 JSON", encoding="utf-8")
        monkeypatch.setattr(seed, "EXAMPLES_DIR", corrupt_dir)
        resp = client.post("/api/seed")
        assert resp.status_code == 422
        assert "示例数据文件格式错误" in resp.json()["message"]


def test_seed_then_create_run(tmp_db: Path):
    app = create_app(db_path=tmp_db, llm_client=FastLLM())
    with TestClient(app) as client:
        assert client.post("/api/seed").status_code == 201
        seed_data = client.post("/api/seed").json()["data"]
        dataset_id = seed_data["dataset"]["id"]
        rubric_id = seed_data["rubric"]["id"]
        target_id = seed_data["targets"][0]["id"]
        resp = client.post(
            "/api/runs",
            json={
                "dataset_id": dataset_id,
                "rubric_id": rubric_id,
                "target_ids": [target_id],
                "concurrency": 2,
                "timeout_seconds": 60,
                "retry_count": 0,
            },
        )
        assert resp.status_code == 201
        run = resp.json()["data"]["run"]
        assert run["total"] >= 20
        import time

        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            detail = client.get("/api/runs/%d" % run["id"]).json()["data"]
            metrics = detail["targets"][0]["metrics"] if detail["targets"] else None
            if detail["run"]["status"] in ("succeeded", "failed") and metrics is not None:
                break
            time.sleep(0.02)
        assert detail["run"]["status"] == "succeeded"
        assert detail["targets"][0]["metrics"] is not None
