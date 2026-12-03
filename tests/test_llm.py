"""T-08 LLM 适配器测试：探活/对话/重试/错误脱敏（注入假 HTTP，不联网）。"""

from __future__ import annotations

import json
from urllib import error as urlerror

import pytest

from backend import llm


class FakeResponse:
    def __init__(self, payload: dict | None = None, status: int = 200):
        self._raw = json.dumps(payload if payload is not None else {}).encode("utf-8")
        self.status = status

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _fake_urlopen(captured: dict, response: FakeResponse):
    def fake(request, timeout):
        captured["url"] = request.full_url
        captured["method"] = request.get_method()
        captured["headers"] = dict(request.header_items())
        captured["timeout"] = timeout
        captured["body"] = json.loads(request.data.decode("utf-8")) if request.data else None
        return response

    return fake


def test_probe_ollama_success(monkeypatch):
    captured: dict = {}
    response = FakeResponse({"models": [{"name": "qwen2.5:7b"}, {"name": "qwen3-vl:8b"}]})
    monkeypatch.setattr(llm, "_urlopen", _fake_urlopen(captured, response))

    result = llm.probe_ollama("http://127.0.0.1:11434", "qwen2.5:7b")
    assert result["ok"] is True
    assert result["error"] is None
    assert result["elapsed_ms"] >= 0
    assert captured["url"] == "http://127.0.0.1:11434/api/tags"
    assert captured["method"] == "GET"
    assert captured["timeout"] == llm.OLLAMA_PROBE_TIMEOUT


def test_probe_ollama_model_missing(monkeypatch):
    captured: dict = {}
    monkeypatch.setattr(llm, "_urlopen", _fake_urlopen(captured, FakeResponse({"models": []})))
    result = llm.probe_ollama("http://127.0.0.1:11434", "qwen2.5:7b")
    assert result["ok"] is False
    assert "模型不存在" in result["error"]


def test_probe_ollama_connection_error(monkeypatch):
    def fake(request, timeout):
        raise urlerror.URLError("refused")

    monkeypatch.setattr(llm, "_urlopen", fake)
    result = llm.probe_ollama("http://127.0.0.1:11434", "qwen2.5:7b")
    assert result["ok"] is False
    assert result["error"].startswith("连接失败")


def test_probe_openai_requires_key():
    result = llm.probe_openai("https://api.example.com/v1", "deepseek-chat", "")
    assert result["ok"] is False
    assert result["error"] == "未配置 API key"


def test_probe_openai_success_and_header(monkeypatch):
    captured: dict = {}
    monkeypatch.setattr(llm, "_urlopen", _fake_urlopen(captured, FakeResponse({"choices": [{"message": {"content": "pong"}}]})))
    result = llm.probe_openai("https://api.example.com/v1", "deepseek-chat", "sk-test-key-1234")
    assert result["ok"] is True
    assert captured["url"] == "https://api.example.com/v1/chat/completions"
    assert captured["headers"].get("Authorization") == "Bearer sk-test-key-1234"
    assert captured["body"]["max_tokens"] == 1


def test_probe_openai_http_500(monkeypatch):
    def fake(request, timeout):
        raise urlerror.HTTPError(request.full_url, 500, "Server Error", None, None)

    monkeypatch.setattr(llm, "_urlopen", fake)
    result = llm.probe_openai("https://api.example.com/v1", "deepseek-chat", "sk-test-key-1234")
    assert result["ok"] is False
    assert "HTTP 500" in result["error"]
    assert "sk-test-key-1234" not in result["error"]


def test_chat_ollama_returns_content(monkeypatch):
    captured: dict = {}
    response = FakeResponse({"message": {"content": "你好，世界"}})
    monkeypatch.setattr(llm, "_urlopen", _fake_urlopen(captured, response))

    content = llm.chat("ollama", {"base_url": "http://127.0.0.1:11434", "model": "qwen2.5:7b"}, [{"role": "user", "content": "hi"}])
    assert content == "你好，世界"
    assert captured["url"] == "http://127.0.0.1:11434/api/chat"
    assert captured["body"]["stream"] is False
    assert captured["body"]["model"] == "qwen2.5:7b"


def test_chat_openai_returns_content(monkeypatch):
    captured: dict = {}
    response = FakeResponse({"choices": [{"message": {"content": "answer"}}]})
    monkeypatch.setattr(llm, "_urlopen", _fake_urlopen(captured, response))

    content = llm.chat(
        "openai_compatible",
        {"base_url": "https://api.example.com/v1", "model": "deepseek-chat", "api_key": "sk-test-key-1234"},
        [{"role": "user", "content": "hi"}],
    )
    assert content == "answer"
    assert captured["headers"].get("Authorization") == "Bearer sk-test-key-1234"


def test_chat_retries_timeout_once(monkeypatch):
    calls = {"count": 0}

    def fake(request, timeout):
        calls["count"] += 1
        if calls["count"] == 1:
            raise TimeoutError("timed out")
        return FakeResponse({"message": {"content": "ok"}})

    monkeypatch.setattr(llm, "_urlopen", fake)
    content = llm.chat("ollama", {"base_url": "http://127.0.0.1:11434", "model": "qwen2.5:7b"}, [{"role": "user", "content": "hi"}])
    assert content == "ok"
    assert calls["count"] == 2


def test_chat_does_not_retry_http_400(monkeypatch):
    calls = {"count": 0}

    def fake(request, timeout):
        calls["count"] += 1
        raise urlerror.HTTPError(request.full_url, 400, "Bad Request", None, None)

    monkeypatch.setattr(llm, "_urlopen", fake)
    with pytest.raises(llm.LLMError):
        llm.chat("ollama", {"base_url": "http://127.0.0.1:11434", "model": "qwen2.5:7b"}, [{"role": "user", "content": "hi"}])
    assert calls["count"] == 1


def test_chat_error_never_contains_key(monkeypatch):
    secret = "sk-test-secret-123456"

    def fake(request, timeout):
        raise OSError("boom " + secret)

    monkeypatch.setattr(llm, "_urlopen", fake)
    with pytest.raises(llm.LLMError) as excinfo:
        llm.chat(
            "openai_compatible",
            {"base_url": "https://api.example.com/v1", "model": "deepseek-chat", "api_key": secret},
            [{"role": "user", "content": "hi"}],
        )
    assert secret not in str(excinfo.value)


def test_test_connection_dispatch(monkeypatch):
    captured: dict = {}
    monkeypatch.setattr(llm, "_urlopen", _fake_urlopen(captured, FakeResponse({"models": [{"name": "qwen2.5:7b"}]})))
    assert llm.test_connection("ollama", {"base_url": "http://127.0.0.1:11434", "model": "qwen2.5:7b"})["ok"] is True
    assert llm.test_connection("ollama", {"base_url": "", "model": "m"})["ok"] is False
    invalid = llm.test_connection("bad", {"base_url": "http://x", "model": "m"})
    assert invalid["ok"] is False
    assert "provider" in invalid["error"]
