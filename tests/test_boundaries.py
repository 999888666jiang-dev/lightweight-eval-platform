"""T-16 边界测试：温度端点、样本长度端点、Rubric 名称端点、运行参数端点。"""

from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from conftest import is_judge_messages, judge_json_for_messages
from backend import db
from backend.app import (
    MSG_RUBRIC_NAME_LENGTH,
    MSG_SAMPLE_INPUT_LENGTH,
    create_app,
)


class FastLLM:
    def chat(self, provider, config, messages, timeout_seconds=60):
        if is_judge_messages(messages):
            return judge_json_for_messages(messages)
        return "回答：" + messages[-1]["content"]


def _target_payload(**overrides):
    payload = {
        "provider": "ollama",
        "base_url": "http://127.0.0.1:11434",
        "model": "qwen2.5:7b",
        "system_prompt": "你是助手。",
        "temperature": 0.7,
    }
    payload.update(overrides)
    return payload


def _rubric_payload(name):
    return {
        "name": name,
        "judge_prompt": "请评分",
        "dimensions": [
            {
                "name": "准确性",
                "description": "是否准确",
                "weight": 100,
                "anchors": {"1": "差", "2": "较差", "3": "一般", "4": "较好", "5": "好"},
                "enabled": True,
            }
        ],
    }


def test_target_temperature_boundaries(client):
    zero = client.post("/api/targets", json=_target_payload(temperature=0))
    assert zero.status_code == 201
    assert zero.json()["data"]["temperature"] == 0.0

    upper = client.post("/api/targets", json=_target_payload(temperature=2))
    assert upper.status_code == 201
    assert upper.json()["data"]["temperature"] == 2.0


def test_sample_input_length_boundary(client):
    dataset = client.post("/api/datasets", json={"name": "长度边界集"}).json()["data"]
    exact = client.post(
        f"/api/datasets/{dataset['id']}/samples", json={"input": "字" * 10000}
    )
    assert exact.status_code == 201
    too_long = client.post(
        f"/api/datasets/{dataset['id']}/samples", json={"input": "字" * 10001}
    )
    assert too_long.status_code == 422
    assert too_long.json()["message"] == MSG_SAMPLE_INPUT_LENGTH


def test_rubric_name_length_boundary(client):
    exact = client.post("/api/rubrics", json=_rubric_payload("名" * 50))
    assert exact.status_code == 201
    too_long = client.post("/api/rubrics", json=_rubric_payload("名" * 51))
    assert too_long.status_code == 422
    assert too_long.json()["message"] == MSG_RUBRIC_NAME_LENGTH


def test_run_parameter_upper_boundaries(tmp_db: Path):
    app = create_app(db_path=tmp_db, llm_client=FastLLM())
    with TestClient(app) as client:
        dataset = client.post("/api/datasets", json={"name": "运行边界集"}).json()["data"]
        client.post(f"/api/datasets/{dataset['id']}/samples", json={"input": "问题"})
        rubric_id = next(
            item["id"] for item in client.get("/api/rubrics").json()["data"]["items"] if item["is_builtin"]
        )
        target = client.post("/api/targets", json=_target_payload()).json()["data"]
        resp = client.post(
            "/api/runs",
            json={
                "dataset_id": dataset["id"],
                "rubric_id": rubric_id,
                "target_ids": [target["id"]],
                "concurrency": 3,
                "timeout_seconds": 600,
                "retry_count": 0,
            },
        )
        assert resp.status_code == 201
        run = resp.json()["data"]["run"]
        assert run["concurrency"] == 3
        assert run["timeout_seconds"] == 600
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            detail = client.get(f"/api/runs/{run['id']}").json()["data"]
            if detail["run"]["status"] in ("succeeded", "failed"):
                break
            time.sleep(0.02)
        assert detail["run"]["status"] == "succeeded"
