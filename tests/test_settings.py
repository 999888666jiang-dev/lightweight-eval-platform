"""T-05 测试：设置 KV、key 掩码/语义、连通性测试注入、日志脱敏、重启读回。"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi.testclient import TestClient

from backend import db
from backend.app import (
    MSG_BASE_URL_EMPTY,
    MSG_BASE_URL_INVALID,
    MSG_MODEL_EMPTY,
    MSG_PROVIDER_INVALID,
    create_app,
)

FAKE_KEY = "test-key-abcd1234"
OLLAMA_PAYLOAD = {
    "ollama": {"base_url": "http://127.0.0.1:11434", "model": "qwen2.5:7b"},
    "openai": {
        "base_url": "https://api.example.com/v1",
        "model": "deepseek-chat",
        "api_key": FAKE_KEY,
    },
}


class FakeLLM:
    """注入用替身：记录调用并返回预置结果（不访问网络）。"""

    def __init__(self, result: dict):
        self.result = result
        self.calls: list[tuple[str, dict]] = []

    def test_connection(self, provider: str, config: dict) -> dict:
        self.calls.append((provider, dict(config)))
        return dict(self.result)


def test_get_settings_defaults(client):
    resp = client.get("/api/settings")
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 0
    assert body["data"] == {
        "ollama": {"base_url": "", "model": ""},
        "openai": {"base_url": "", "model": "", "api_key_masked": ""},
    }


def test_put_settings_masks_key(client):
    resp = client.put("/api/settings", json=OLLAMA_PAYLOAD)
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 0
    data = body["data"]
    assert data["ollama"] == {"base_url": "http://127.0.0.1:11434", "model": "qwen2.5:7b"}
    assert data["openai"]["api_key_masked"] == "****1234"
    # 响应不得包含 key 原文
    assert FAKE_KEY not in resp.text

    got = client.get("/api/settings").json()["data"]
    assert got == data
    assert FAKE_KEY not in client.get("/api/settings").text


def test_key_semantics_omit_keep_empty_clear(client):
    client.put("/api/settings", json=OLLAMA_PAYLOAD)
    # 缺省 api_key：保持不变
    client.put("/api/settings", json={"openai": {"model": "deepseek-chat"}})
    assert client.get("/api/settings").json()["data"]["openai"]["api_key_masked"] == "****1234"
    # 空串：清空
    client.put("/api/settings", json={"openai": {"api_key": ""}})
    assert client.get("/api/settings").json()["data"]["openai"]["api_key_masked"] == ""
    # 非空：更新（只露后 4 位）
    client.put("/api/settings", json={"openai": {"api_key": "new-key-wxyz5678"}})
    masked = client.get("/api/settings").json()["data"]["openai"]["api_key_masked"]
    assert masked == "****5678"


def test_settings_validation_422(client):
    resp = client.put("/api/settings", json={"ollama": {"base_url": "not-a-url"}})
    assert resp.status_code == 422
    assert resp.json()["code"] == 422
    assert resp.json()["message"] == MSG_BASE_URL_INVALID
    assert resp.json()["data"] is None

    resp = client.put("/api/settings", json={"ollama": {"base_url": ""}})
    assert resp.status_code == 422
    assert resp.json()["message"] == MSG_BASE_URL_EMPTY

    resp = client.put("/api/settings", json={"openai": {"model": "  "}})
    assert resp.status_code == 422
    assert resp.json()["message"] == MSG_MODEL_EMPTY


def test_settings_empty_update_is_noop(client):
    resp = client.put("/api/settings", json={})
    assert resp.status_code == 200
    assert resp.json()["data"]["ollama"] == {"base_url": "", "model": ""}


def test_restart_readback(tmp_db: Path):
    app1 = create_app(db_path=tmp_db)
    with TestClient(app1) as client:
        assert client.put("/api/settings", json=OLLAMA_PAYLOAD).status_code == 200
    app2 = create_app(db_path=tmp_db)
    with TestClient(app2) as client:
        data = client.get("/api/settings").json()["data"]
        assert data["ollama"]["model"] == "qwen2.5:7b"
        assert data["openai"]["api_key_masked"] == "****1234"
        assert FAKE_KEY not in client.get("/api/settings").text


def test_log_does_not_contain_key(client, caplog):
    caplog.set_level(logging.INFO, logger="eval_platform")
    client.put("/api/settings", json=OLLAMA_PAYLOAD)
    assert FAKE_KEY not in caplog.text


def test_connectivity_ok_with_injected_client(tmp_db: Path):
    fake = FakeLLM({"ok": True, "elapsed_ms": 12, "error": None})
    app = create_app(db_path=tmp_db, llm_client=fake)
    with TestClient(app) as client:
        client.put("/api/settings", json=OLLAMA_PAYLOAD)
        resp = client.post("/api/settings/test", json={"provider": "ollama"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["data"] == {"ok": True, "elapsed_ms": 12, "error": None}
    assert len(fake.calls) == 1
    provider, config = fake.calls[0]
    assert provider == "ollama"
    assert config == {"base_url": "http://127.0.0.1:11434", "model": "qwen2.5:7b"}


def test_connectivity_failure_with_injected_client(tmp_db: Path):
    fake = FakeLLM({"ok": False, "elapsed_ms": 3000, "error": "连接失败：timeout"})
    app = create_app(db_path=tmp_db, llm_client=fake)
    with TestClient(app) as client:
        client.put("/api/settings", json=OLLAMA_PAYLOAD)
        resp = client.post("/api/settings/test", json={"provider": "ollama"})
        assert resp.status_code == 200
        data = resp.json()["data"]
        assert data["ok"] is False
        assert "timeout" in data["error"]


def test_connectivity_openai_without_key(client):
    client.put(
        "/api/settings",
        json={"openai": {"base_url": "https://api.example.com/v1", "model": "deepseek-chat"}},
    )
    resp = client.post("/api/settings/test", json={"provider": "openai_compatible"})
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["ok"] is False
    assert "API key" in data["error"]


def test_connectivity_unknown_provider(client):
    resp = client.post("/api/settings/test", json={"provider": "foo"})
    assert resp.status_code == 422
    assert resp.json()["message"] == MSG_PROVIDER_INVALID


def test_connectivity_response_never_leaks_key(tmp_db: Path):
    fake = FakeLLM({"ok": True, "elapsed_ms": 5, "error": None})
    app = create_app(db_path=tmp_db, llm_client=fake)
    with TestClient(app) as client:
        client.put("/api/settings", json=OLLAMA_PAYLOAD)
        resp = client.post("/api/settings/test", json={"provider": "openai_compatible"})
        assert resp.status_code == 200
        assert FAKE_KEY not in resp.text
        configured = fake.calls[0][1]
        assert configured["api_key"] == FAKE_KEY  # 传给适配器的内部配置（不进入响应）


def test_settings_rows_persisted_in_sqlite(tmp_db: Path):
    app = create_app(db_path=tmp_db)
    with TestClient(app) as client:
        client.put("/api/settings", json=OLLAMA_PAYLOAD)
    conn = db.connect(tmp_db)
    try:
        rows = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")}
    finally:
        conn.close()
    assert rows["ollama_base_url"] == "http://127.0.0.1:11434"
    assert rows["openai_api_key"] == FAKE_KEY  # 只存本地 SQLite；接口不返回原文
