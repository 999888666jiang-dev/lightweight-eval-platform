"""T-09 运行 API 测试：创建/进度/校验/列表/快照冻结/取消与重跑状态约束/样本分页。"""

from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from conftest import is_judge_messages, judge_json_for_messages
from backend import llm
from backend.app import (
    MSG_CONCURRENCY_INVALID,
    MSG_DATASET_NOT_FOUND,
    MSG_PAGINATION_INVALID,
    MSG_RETRY_INVALID,
    MSG_RUBRIC_NOT_FOUND,
    MSG_RULE_CONFIG_INVALID,
    MSG_RUN_CANNOT_RERUN,
    MSG_RUN_DATASET_EMPTY,
    MSG_RUN_NOT_FOUND,
    MSG_RUN_OVER,
    MSG_TARGETS_LIMIT,
    MSG_TARGETS_REQUIRED,
    MSG_TARGET_NOT_FOUND,
    MSG_TIMEOUT_INVALID,
    create_app,
)


class FastLLM:
    def __init__(self, fail_on: str | None = None):
        self.calls: list[dict] = []
        self.fail_on = fail_on

    def chat(self, provider, config, messages, timeout_seconds=60):
        if is_judge_messages(messages):
            return judge_json_for_messages(messages)
        self.calls.append({"provider": provider, "config": dict(config), "messages": list(messages)})
        content = messages[-1]["content"]
        if self.fail_on and self.fail_on in content:
            raise llm.LLMError("连接失败：模拟失败")
        return "回答：" + content


def _prepare(client, *, samples: int = 2, targets: int = 1):
    dataset = client.post("/api/datasets", json={"name": "运行数据集"}).json()["data"]
    for index in range(samples):
        client.post(f"/api/datasets/{dataset['id']}/samples", json={"input": "问题 %d" % index})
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
    raise AssertionError("run did not finish in time: %s" % run_id)


def test_create_run_to_completion(tmp_db: Path):
    fake = FastLLM()
    app = create_app(db_path=tmp_db, llm_client=fake)
    with TestClient(app) as client:
        dataset_id, rubric_id, target_ids = _prepare(client, samples=2, targets=2)
        resp = _create_run(client, dataset_id, rubric_id, target_ids)
        assert resp.status_code == 201
        data = resp.json()["data"]
        run = data["run"]
        assert run["total"] == 4
        assert run["status"] in ("pending", "running", "succeeded")
        assert data["progress"]["total"] == 4

        finished = _wait_run(client, run["id"])
        assert finished["status"] == "succeeded"
        assert finished["completed"] == 4
        assert finished["failed"] == 0

        progress = client.get(f"/api/runs/{run['id']}/progress").json()["data"]
        assert progress["percent"] == 100.0
        assert progress["status"] == "succeeded"

        detail = client.get(f"/api/runs/{run['id']}").json()["data"]
        assert len(detail["targets"]) == 2
        assert detail["snapshot_summary"] == {
            "dataset_name": "运行数据集",
            "rubric_name": "默认五维",
            "sample_count": 2,
            "target_count": 2,
        }
        assert detail["rule_config"]["non_empty"] is True

        samples = client.get(f"/api/runs/{run['id']}/samples").json()["data"]
        assert samples["total"] == 4
        assert all(item["status"] == "succeeded" for item in samples["items"])
        assert all(item["output"].startswith("回答：") for item in samples["items"])
        assert all(item["rule_passed"] is True for item in samples["items"])
    assert len(fake.calls) == 4
    assert fake.calls[0]["messages"][0]["role"] == "system"


def test_run_creation_validation(tmp_db: Path):
    fake = FastLLM()
    app = create_app(db_path=tmp_db, llm_client=fake)
    with TestClient(app) as client:
        dataset_id, rubric_id, target_ids = _prepare(client)
        empty_dataset = client.post("/api/datasets", json={"name": "空数据集"}).json()["data"]
        six_targets = [target_ids[0]] + [
            client.post(
                "/api/targets",
                json={
                    "provider": "ollama",
                    "base_url": "http://127.0.0.1:11434",
                    "model": "qwen2.5:7b",
                    "system_prompt": "你是助手。",
                },
            ).json()["data"]["id"]
            for _ in range(5)
        ]

        assert _create_run(client, empty_dataset["id"], rubric_id, target_ids).json()["message"] == MSG_RUN_DATASET_EMPTY
        assert _create_run(client, dataset_id, rubric_id, []).json()["message"] == MSG_TARGETS_REQUIRED
        assert _create_run(client, dataset_id, rubric_id, six_targets).json()["message"] == MSG_TARGETS_LIMIT
        assert _create_run(client, dataset_id, rubric_id, target_ids, concurrency=0).json()["message"] == MSG_CONCURRENCY_INVALID
        assert _create_run(client, dataset_id, rubric_id, target_ids, timeout_seconds=0).json()["message"] == MSG_TIMEOUT_INVALID
        assert _create_run(client, dataset_id, rubric_id, target_ids, timeout_seconds=601).json()["message"] == MSG_TIMEOUT_INVALID
        assert _create_run(client, dataset_id, rubric_id, target_ids, retry_count=4).json()["message"] == MSG_RETRY_INVALID
        assert _create_run(client, dataset_id, rubric_id, target_ids, rule_config={"max_length": -1}).json()["message"] == MSG_RULE_CONFIG_INVALID
        assert _create_run(
            client,
            dataset_id,
            rubric_id,
            target_ids,
            rule_config={"must_include": [{"mode": "regex", "value": "["}]},
        ).json()["message"] == MSG_RULE_CONFIG_INVALID

        assert _create_run(client, 999999, rubric_id, target_ids).status_code == 404
        assert _create_run(client, 999999, rubric_id, target_ids).json()["message"] == MSG_DATASET_NOT_FOUND
        assert _create_run(client, dataset_id, 999999, target_ids).json()["message"] == MSG_RUBRIC_NOT_FOUND
        assert _create_run(client, dataset_id, rubric_id, [999999]).json()["message"] == MSG_TARGET_NOT_FOUND


def test_list_runs_filter_and_pagination(tmp_db: Path):
    fake = FastLLM()
    app = create_app(db_path=tmp_db, llm_client=fake)
    with TestClient(app) as client:
        dataset_id, rubric_id, target_ids = _prepare(client, samples=1)
        run = _create_run(client, dataset_id, rubric_id, target_ids).json()["data"]["run"]
        _wait_run(client, run["id"])

        listed = client.get("/api/runs?status=succeeded").json()["data"]
        assert listed["total"] == 1
        assert listed["items"][0]["id"] == run["id"]

        filtered = client.get(f"/api/runs?dataset_id={dataset_id}").json()["data"]
        assert filtered["total"] == 1

        assert client.get("/api/runs?page=0").json()["message"] == MSG_PAGINATION_INVALID


def test_snapshot_frozen_after_edits(tmp_db: Path):
    fake = FastLLM()
    app = create_app(db_path=tmp_db, llm_client=fake)
    with TestClient(app) as client:
        dataset_id, rubric_id, target_ids = _prepare(client, samples=1)
        run = _create_run(client, dataset_id, rubric_id, target_ids).json()["data"]["run"]
        _wait_run(client, run["id"])

        # 修改 Rubric 名称与版本 model
        rubric = client.get(f"/api/rubrics/{rubric_id}").json()["data"]
        payload = {
            "name": "改名后的 Rubric",
            "judge_prompt": rubric["judge_prompt"],
            "dimensions": [
                {
                    "name": dim["name"],
                    "description": dim["description"],
                    "weight": dim["weight"],
                    "anchors": dim["anchors"],
                    "enabled": dim["enabled"],
                }
                for dim in rubric["dimensions"]
            ],
        }
        assert client.put(f"/api/rubrics/{rubric_id}", json=payload).status_code == 200
        assert client.put(f"/api/targets/{target_ids[0]}", json={"model": "changed-model"}).status_code == 200

        detail = client.get(f"/api/runs/{run['id']}").json()["data"]
        assert detail["snapshot_summary"]["rubric_name"] == "默认五维"
        assert detail["targets"][0]["model"] == "qwen2.5:7b"
        # 运行本身已经完成，结果不受后续编辑影响
        samples = client.get(f"/api/runs/{run['id']}/samples").json()["data"]
        assert samples["total"] == 1


def test_cancel_and_rerun_status_constraints(tmp_db: Path):
    fake = FastLLM()
    app = create_app(db_path=tmp_db, llm_client=fake)
    with TestClient(app) as client:
        dataset_id, rubric_id, target_ids = _prepare(client, samples=1)
        run = _create_run(client, dataset_id, rubric_id, target_ids).json()["data"]["run"]
        _wait_run(client, run["id"])

        cancel = client.post(f"/api/runs/{run['id']}/cancel")
        assert cancel.status_code == 409
        assert cancel.json()["message"] == MSG_RUN_OVER

        rerun = client.post(f"/api/runs/{run['id']}/rerun")
        assert rerun.status_code == 409
        assert rerun.json()["message"] == MSG_RUN_CANNOT_RERUN


def test_missing_run_404(tmp_db: Path):
    fake = FastLLM()
    app = create_app(db_path=tmp_db, llm_client=fake)
    with TestClient(app) as client:
        for method, path in (
            ("get", "/api/runs/999999"),
            ("get", "/api/runs/999999/progress"),
            ("get", "/api/runs/999999/samples"),
            ("post", "/api/runs/999999/cancel"),
            ("post", "/api/runs/999999/rerun"),
        ):
            resp = getattr(client, method)(path)
            assert resp.status_code == 404, path
            assert resp.json()["message"] == MSG_RUN_NOT_FOUND


def test_run_samples_filter_and_pagination(tmp_db: Path):
    fake = FastLLM()
    app = create_app(db_path=tmp_db, llm_client=fake)
    with TestClient(app) as client:
        dataset_id, rubric_id, target_ids = _prepare(client, samples=2, targets=2)
        run = _create_run(client, dataset_id, rubric_id, target_ids).json()["data"]["run"]
        _wait_run(client, run["id"])

        page1 = client.get(f"/api/runs/{run['id']}/samples?page=1&page_size=2").json()["data"]
        assert page1["total"] == 4
        assert len(page1["items"]) == 2

        only_a = client.get(f"/api/runs/{run['id']}/samples?target_label=A").json()["data"]
        assert only_a["total"] == 2
        assert all(item["target_label"] == "A" for item in only_a["items"])
