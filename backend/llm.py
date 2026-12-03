"""LLM 双链路适配器（T-08）。

统一接口（与测试替身协议一致）：
- test_connection(provider, config) -> {"ok": bool, "elapsed_ms": int, "error": str|None}
- chat(provider, config, messages, timeout_seconds=60) -> str（失败抛 LLMError）

链路：
- ollama：探活 GET {base}/api/tags（3 秒，模型存在）；对话 POST {base}/api/chat（stream=false）
- openai_compatible：探活/对话 POST {base}/chat/completions（Bearer key，10 秒/会话超时）

安全：key 只出现在 Authorization 头；异常/错误摘要经过脱敏，不含 key 原文；本模块不写日志。
只用标准库 urllib，不新增依赖。
"""

from __future__ import annotations

import json
import time
from typing import Any, Callable
from urllib import error as urlerror
from urllib import request as urlrequest

OLLAMA_PROBE_TIMEOUT = 3.0
OPENAI_PROBE_TIMEOUT = 10.0
DEFAULT_CHAT_TIMEOUT = 60.0


class LLMError(Exception):
    """适配器错误：message 已脱敏，可直接用于可读提示。"""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def _sanitize(text: str, secret: str = "") -> str:
    value = str(text)[:300]
    if secret:
        value = value.replace(secret, "****")
    return value


# 便于测试 monkeypatch 的单一出口
def _urlopen(request: urlrequest.Request, timeout: float) -> Any:
    return urlrequest.urlopen(request, timeout=timeout)


def _request_json(
    method: str,
    url: str,
    payload: dict | None,
    *,
    headers: dict[str, str] | None = None,
    timeout: float,
    secret: str = "",
) -> dict:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    merged_headers = {"Content-Type": "application/json"}
    if headers:
        merged_headers.update(headers)
    req = urlrequest.Request(url, data=data, method=method, headers=merged_headers)
    try:
        with _urlopen(req, timeout) as response:
            status = int(getattr(response, "status", 200))
            raw = response.read()
    except urlerror.HTTPError as exc:
        raise LLMError("HTTP %s" % exc.code, status=exc.code) from None
    except (urlerror.URLError, TimeoutError, OSError) as exc:
        raise LLMError("连接失败：" + _sanitize(reason_of(exc), secret)) from None
    if status >= 400:
        raise LLMError("HTTP %s" % status, status=status)
    if not raw:
        return {}
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise LLMError("响应不是合法 JSON") from None


def reason_of(exc: BaseException) -> str:
    """把网络异常转成简短原因（不含敏感信息）。"""
    if isinstance(exc, urlerror.HTTPError):
        return "HTTP %s" % exc.code
    if isinstance(exc, urlerror.URLError) and getattr(exc, "reason", None) is not None:
        return str(exc.reason)
    return str(exc) or type(exc).__name__


def _result(ok: bool, start: float, error: str | None) -> dict[str, Any]:
    return {"ok": ok, "elapsed_ms": int((time.monotonic() - start) * 1000), "error": error}


# ---------------------------------------------------------------------------
# 探活
# ---------------------------------------------------------------------------

def probe_ollama(base_url: str, model: str, timeout: float = OLLAMA_PROBE_TIMEOUT) -> dict[str, Any]:
    start = time.monotonic()
    try:
        payload = _request_json("GET", base_url.rstrip("/") + "/api/tags", None, timeout=timeout)
        names = [
            item.get("name", "")
            for item in payload.get("models", [])
            if isinstance(item, dict)
        ]
        ok = any(name == model or name.startswith(model + ":") for name in names)
        return _result(ok, start, None if ok else "模型不存在：%s" % model)
    except LLMError as exc:
        return _result(False, start, "连接失败：" + _sanitize(str(exc)))
    except Exception as exc:  # noqa: BLE001 - 探活统一转可读结果
        return _result(False, start, "连接失败：" + _sanitize(reason_of(exc)))


def probe_openai(
    base_url: str, model: str, api_key: str, timeout: float = OPENAI_PROBE_TIMEOUT
) -> dict[str, Any]:
    if not api_key:
        return {"ok": False, "elapsed_ms": 0, "error": "未配置 API key"}
    start = time.monotonic()
    try:
        payload = _request_json(
            "POST",
            base_url.rstrip("/") + "/chat/completions",
            {
                "model": model,
                "messages": [{"role": "user", "content": "ping"}],
                "max_tokens": 1,
            },
            headers={"Authorization": "Bearer " + api_key},
            timeout=timeout,
            secret=api_key,
        )
        if not isinstance(payload, dict):
            return _result(False, start, "响应不是合法 JSON 对象")
        return _result(True, start, None)
    except LLMError as exc:
        return _result(False, start, "连接失败：" + _sanitize(str(exc), api_key))
    except Exception as exc:  # noqa: BLE001
        return _result(False, start, "连接失败：" + _sanitize(reason_of(exc), api_key))


def test_connection(provider: str, config: dict) -> dict[str, Any]:
    """统一探活入口；config 需含 base_url/model，openai 还需 api_key。"""
    base_url = str(config.get("base_url") or "")
    model = str(config.get("model") or "")
    if not base_url or not model:
        return {"ok": False, "elapsed_ms": 0, "error": "未配置 base_url 或模型"}
    if provider == "ollama":
        return probe_ollama(base_url, model)
    if provider == "openai_compatible":
        return probe_openai(base_url, model, str(config.get("api_key") or ""))
    return {"ok": False, "elapsed_ms": 0, "error": "provider 必须为 ollama 或 openai_compatible"}


# ---------------------------------------------------------------------------
# 对话
# ---------------------------------------------------------------------------

def _chat_ollama(base_url: str, model: str, messages: list[dict], timeout: float) -> str:
    payload = _request_json(
        "POST",
        base_url.rstrip("/") + "/api/chat",
        {"model": model, "messages": messages, "stream": False},
        timeout=timeout,
    )
    content = payload.get("message", {}).get("content") if isinstance(payload, dict) else None
    if not isinstance(content, str):
        raise LLMError("Ollama 返回格式异常（缺少 message.content）")
    return content


def _chat_openai(
    base_url: str, model: str, api_key: str, messages: list[dict], timeout: float
) -> str:
    if not api_key:
        raise LLMError("未配置 API key")
    payload = _request_json(
        "POST",
        base_url.rstrip("/") + "/chat/completions",
        {"model": model, "messages": messages},
        headers={"Authorization": "Bearer " + api_key},
        timeout=timeout,
        secret=api_key,
    )
    choices = payload.get("choices") if isinstance(payload, dict) else None
    content = None
    if isinstance(choices, list) and choices:
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        if isinstance(message, dict):
            content = message.get("content")
    if not isinstance(content, str):
        raise LLMError("OpenAI 兼容返回格式异常（缺少 choices[0].message.content）")
    return content


def chat_once(
    provider: str,
    config: dict,
    messages: list[dict],
    timeout_seconds: float = DEFAULT_CHAT_TIMEOUT,
) -> str:
    base_url = str(config.get("base_url") or "")
    model = str(config.get("model") or "")
    if not base_url or not model:
        raise LLMError("未配置 base_url 或模型")
    if provider == "ollama":
        return _chat_ollama(base_url, model, messages, timeout_seconds)
    if provider == "openai_compatible":
        return _chat_openai(base_url, model, str(config.get("api_key") or ""), messages, timeout_seconds)
    raise LLMError("provider 必须为 ollama 或 openai_compatible")


def chat(
    provider: str,
    config: dict,
    messages: list[dict],
    timeout_seconds: float = DEFAULT_CHAT_TIMEOUT,
    *,
    retries: int = 1,
) -> str:
    """对话统一入口；失败重试 `retries` 次（默认 1），仅对超时/连接/5xx 重试。"""
    attempts = 1 + max(0, int(retries))
    secret = str(config.get("api_key") or "")
    last_message = "调用失败"
    for attempt in range(attempts):
        try:
            return chat_once(provider, config, messages, timeout_seconds)
        except LLMError as exc:
            last_message = _sanitize(str(exc), secret)
            transient = exc.status is None or exc.status >= 500
            if attempt + 1 >= attempts or not transient:
                break
        except Exception as exc:  # noqa: BLE001
            last_message = _sanitize(reason_of(exc), secret)
            if attempt + 1 >= attempts:
                break
    raise LLMError("调用失败：" + last_message)
