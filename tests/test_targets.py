"""T-08 评测目标（版本）测试：CRUD、复制、校验、连通性注入、被引用删除 409。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend import db
from backend.app import (
    MSG_BASE_URL_EMPTY,
    MSG_BASE_URL_INVALID,
    MSG_MAX_TOKENS_INVALID,
    MSG_MODEL_EMPTY,
    MSG_PROVIDER_INVALID,
    MSG_SYSTEM_PROMPT_EMPTY,
    MSG_TARGET_NOT_FOUND,
    MSG_TARGET_REFERENCED,
    MSG_TEMPERATURE_INVALID,
    create_app,
)


class FakeLLM:
    def __init__(self, result: dict):
        self.result = result
        self.calls: list[tuple[str, dict]] = []

    def test_connection(self, provider: str, config: dict) -> dict:
        self.calls.append((provider, dict(config)))
        return dict(self.result)


def _payload(**overrides) -> dict:
    payload = {
        "provider": "ollama",
        "base_url": "http://127.0.0.1:11434",
        "model": "qwen2.5:7b",
        "system_prompt": "你是严谨的评测助手。",
    }
    payload.update(overrides)
    return payload


def test_list_targets_empty(client):
    resp = client.get("/api/targets")
    assert resp.status_code == 200
    assert resp.json()["data"] == {"items": [], "total": 0}


def test_create_targets_auto_labels(client):
    first = client.post("/api/targets", json=_payload())
    second = client.post("/api/targets", json=_payload(model="qwen3:8b"))
    third = client.post(
        "/api/targets",
        json=_payload(provider="openai_compatible", base_url="https://api.example.com/v1", model="deepseek-chat"),
    )
    assert [first.status_code, second.status_code, third.status_code] == [201, 201, 201]
    labels = [resp.json()["data"]["label"] for resp in (first, second, third)]
    assert labels == ["A", "B", "C"]

    target = first.json()["data"]
    assert target["status"] == "untested"
    assert target["temperature"] == 0.7
    assert target["max_tokens"] is None
    assert target["last_test_at"] is None

    listed = client.get("/api/targets").json()["data"]
    assert listed["total"] == 3
    assert [item["label"] for item in listed["items"]] == ["A", "B", "C"]


def test_target_validation_messages(client):
    cases = [
        (_payload(provider="bad-provider"), MSG_PROVIDER_INVALID),
        (_payload(base_url=""), MSG_BASE_URL_EMPTY),
        (_payload(base_url="not-a-url"), MSG_BASE_URL_INVALID),
        (_payload(model="  "), MSG_MODEL_EMPTY),
        (_payload(temperature=2.5), MSG_TEMPERATURE_INVALID),
        (_payload(max_tokens=0), MSG_MAX_TOKENS_INVALID),
        (_payload(system_prompt="   "), MSG_SYSTEM_PROMPT_EMPTY),
    ]
    for payload, expected in cases:
        resp = client.post("/api/targets", json=payload)
        assert resp.status_code == 422, payload
        assert resp.json()["message"] == expected, payload


def test_update_target_partial_and_missing(client):
    created = client.post("/api/targets", json=_payload()).json()["data"]
    resp = client.put(
        f"/api/targets/{created['id']}",
        json={"model": "qwen2.5:14b", "temperature": 0.2, "system_prompt": "新提示词"},
    )
    assert resp.status_code == 200
    updated = resp.json()["data"]
    assert updated["model"] == "qwen2.5:14b"
    assert updated["temperature"] == 0.2
    assert updated["system_prompt"] == "新提示词"
    assert updated["label"] == created["label"]  # label 不可改

    assert client.get("/api/targets/999999").status_code == 404
    assert client.put("/api/targets/999999", json={"model": "x"}).status_code == 404
    assert client.delete("/api/targets/999999").status_code == 404
    assert client.get("/api/targets/999999").json()["message"] == MSG_TARGET_NOT_FOUND


def test_copy_target_keeps_config_with_new_label(client):
    created = client.post("/api/targets", json=_payload()).json()["data"]
    copied = client.post(f"/api/targets/{created['id']}/copy")
    assert copied.status_code == 201
    copy_data = copied.json()["data"]
    assert copy_data["id"] != created["id"]
    assert copy_data["label"] == "B"
    for key in ("provider", "base_url", "model", "system_prompt", "temperature"):
        assert copy_data[key] == created[key]
    assert copy_data["status"] == "untested"


def test_delete_target_and_referenced_409(client, tmp_db: Path):
    target = client.post("/api/targets", json=_payload()).json()["data"]

    conn = db.connect(tmp_db)
    try:
        stamp = db.now_iso()
        dataset_id = int(
            conn.execute(
                "INSERT INTO datasets (name, created_at, updated_at) VALUES ('目标引用集', ?, ?)",
                (stamp, stamp),
            ).lastrowid
        )
        rubric_id = int(conn.execute("SELECT id FROM rubrics LIMIT 1").fetchone()["id"])
        run_id = int(
            conn.execute(
                """INSERT INTO runs
                   (dataset_id, rubric_id, status, concurrency, timeout_seconds, retry_count,
                    total, completed, failed, rule_config, snapshot, created_at)
                   VALUES (?, ?, 'pending', 2, 60, 1, 1, 0, 0, '{}', '{}', ?)""",
                (dataset_id, rubric_id, stamp),
            ).lastrowid
        )
        conn.execute(
            """INSERT INTO run_targets (run_id, target_id, label, snapshot, created_at, updated_at)
               VALUES (?, ?, ?, '{}', ?, ?)""",
            (run_id, target["id"], target["label"], stamp, stamp),
        )
        conn.commit()
    finally:
        conn.close()

    resp = client.delete(f"/api/targets/{target['id']}")
    assert resp.status_code == 409
    assert resp.json()["message"] == MSG_TARGET_REFERENCED
    assert client.get(f"/api/targets/{target['id']}").status_code == 200


def test_target_test_connection_injected_ok(tmp_db: Path):
    fake = FakeLLM({"ok": True, "elapsed_ms": 21, "error": None})
    app = create_app(db_path=tmp_db, llm_client=fake)
    with TestClient(app) as client:
        created = client.post("/api/targets", json=_payload()).json()["data"]
        resp = client.post(f"/api/targets/{created['id']}/test")
        assert resp.status_code == 200
        assert resp.json()["data"] == {"ok": True, "elapsed_ms": 21, "error": None}
        after = client.get(f"/api/targets/{created['id']}").json()["data"]
        assert after["status"] == "available"
        assert after["last_test_at"]
        assert after["last_test_error"] == ""
    assert fake.calls[0][0] == "ollama"
    assert fake.calls[0][1] == {"base_url": "http://127.0.0.1:11434", "model": "qwen2.5:7b"}


def test_target_test_connection_injected_failure(tmp_db: Path):
    fake = FakeLLM({"ok": False, "elapsed_ms": 3000, "error": "连接失败：timeout"})
    app = create_app(db_path=tmp_db, llm_client=fake)
    with TestClient(app) as client:
        created = client.post("/api/targets", json=_payload()).json()["data"]
        resp = client.post(f"/api/targets/{created['id']}/test")
        assert resp.status_code == 200
        assert resp.json()["data"]["ok"] is False
        after = client.get(f"/api/targets/{created['id']}").json()["data"]
        assert after["status"] == "unreachable"
        assert "timeout" in after["last_test_error"]


def test_openai_target_test_without_key_returns_ok_false(client):
    created = client.post(
        "/api/targets",
        json=_payload(provider="openai_compatible", base_url="https://api.example.com/v1", model="deepseek-chat"),
    ).json()["data"]
    resp = client.post(f"/api/targets/{created['id']}/test")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["ok"] is False
    assert "API key" in data["error"]
    after = client.get(f"/api/targets/{created['id']}").json()["data"]
    assert after["status"] == "unreachable"


def test_target_test_missing_404(client):
    assert client.post("/api/targets/999999/test").status_code == 404
