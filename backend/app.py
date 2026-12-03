"""FastAPI 应用工厂（T-04…T-08）。

职责：应用工厂、统一响应、异常处理、健康检查、设置、数据集/样本、Rubric、
评测目标（版本）与 LLM 双链路适配；静态托管占位。
其余资源（运行 / Judge / 指标 / BadCase / 对比 / 报告 / seed）在 T-09 起追加。
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib import parse as urlparse

from fastapi import Body, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend import db, llm, metrics, report, runner, scoring, seed

logger = logging.getLogger("eval_platform")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"

# ---- 框架级兜底文案（非业务错误，不占用 requirements §6 业务 E-xx 编号）----
MSG_OK = "ok"
MSG_ROUTE_NOT_FOUND = "接口不存在"
MSG_INTERNAL_ERROR = "服务器内部错误"
MSG_VALIDATION_FALLBACK = "请求体必须为 JSON 对象"

# ---- requirements.md §6 业务文案（HTTP 层校验使用）----
MSG_DATASET_NAME_EMPTY = "数据集名称不能为空"
MSG_DATASET_NAME_LENGTH = "数据集名称长度需在 1 到 50 字之间"
MSG_DATASET_NAME_EXISTS = "数据集名称已存在"
MSG_DATASET_NOT_FOUND = "数据集不存在"
MSG_DATASET_REFERENCED = "该数据集已被评测运行引用，不能删除"
MSG_SAMPLE_NOT_FOUND = "样本不存在"
MSG_SAMPLE_INPUT_EMPTY = "样本 input 不能为空"
MSG_SAMPLE_INPUT_LENGTH = "样本 input 长度需在 1 到 10000 字之间"
MSG_REFERENCE_LENGTH = "参考答案长度不能超过 10000 字"
MSG_METADATA_OBJECT = "metadata 必须是 JSON 对象"
MSG_IMPORT_NOT_ARRAY = "导入内容必须是 JSON 数组"
MSG_IMPORT_LIMIT = "单次最多导入 2000 条样本"
MSG_DATASET_SAMPLE_LIMIT = "单数据集最多 5000 条样本"
MSG_PAGINATION_INVALID = "分页参数不合法"
MSG_BASE_URL_EMPTY = "base_url 不能为空"
MSG_BASE_URL_INVALID = "base_url 必须是合法的 http(s) URL"
MSG_MODEL_EMPTY = "模型名称不能为空"
MSG_PROVIDER_INVALID = "provider 必须为 ollama 或 openai_compatible"
MSG_MAX_TOKENS_INVALID = "max_tokens 必须为正整数"
MSG_SYSTEM_PROMPT_EMPTY = "System Prompt 不能为空"
MSG_TEMPERATURE_INVALID = "温度需在 0 到 2 之间"
MSG_TARGET_NOT_FOUND = "评测目标不存在"
MSG_TARGET_REFERENCED = "该评测目标已被运行引用，不能删除"
MSG_RUBRIC_NAME_EMPTY = "Rubric 名称不能为空"
MSG_RUBRIC_NAME_LENGTH = "Rubric 名称长度需在 1 到 50 字之间"
MSG_RUBRIC_NAME_EXISTS = "Rubric 名称已存在"
MSG_RUBRIC_NOT_FOUND = "Rubric 不存在"
MSG_RUBRIC_REFERENCED = "该 Rubric 已被评测运行引用，不能删除"
MSG_DIMENSION_NAME_EMPTY = "维度名称不能为空"
MSG_DIMENSION_NAME_LENGTH = "维度名称长度需在 1 到 30 字之间"
MSG_DIMENSION_NAME_EXISTS = "同一 Rubric 内维度名称已存在"
MSG_WEIGHT_INVALID = "权重必须为大于 0 的数值"
MSG_ANCHOR_INVALID = "维度锚点必须覆盖 1 到 5 分"
MSG_RUBRIC_NO_ENABLED = "Rubric 至少需要 1 个启用维度"
MSG_RUN_NOT_FOUND = "评测运行不存在"
MSG_RUN_OVER = "运行已结束，无法取消"
MSG_RUN_CANNOT_RERUN = "仅已中断的运行可以重跑"
MSG_RUN_DATASET_EMPTY = "数据集为空，无法发起评测"
MSG_TARGETS_REQUIRED = "请至少选择 1 个评测版本"
MSG_TARGETS_LIMIT = "单次最多选择 5 个评测版本"
MSG_RULE_CONFIG_INVALID = "规则检查配置不合法"
MSG_CONCURRENCY_INVALID = "并发数需在 1 到 3 之间"
MSG_TIMEOUT_INVALID = "超时时间必须为正整数"
MSG_RETRY_INVALID = "重试次数需在 0 到 3 之间"
MSG_BADCASE_NOT_FOUND = "BadCase 不存在"
MSG_BADCASE_TAG_INVALID = "标签不在合法标签集合内"
MSG_EXPORT_FORMAT_INVALID = "导出格式必须为 json 或 csv"
MSG_COMPARE_INCOMPLETE = "仅 1 个版本，无法对比"
MSG_COMPARE_RUNS_LIMIT = "单次对比最多选择 5 个运行"
MSG_COMPARE_INCOMPATIBLE = "所选运行的 Rubric 或数据集不一致，无法对比"
MSG_REPORT_NOT_FINISHED = "运行未完成，无法生成报告"
MSG_METRICS_UNAVAILABLE = "运行指标聚合失败，请稍后重试"
MSG_SEED_IMPORTED = "示例数据已导入成功"
MSG_SEED_ALREADY = "示例数据已导入"

SETTINGS_KEY_TO_FIELD = {
    "ollama_base_url": ("ollama", "base_url"),
    "ollama_model": ("ollama", "model"),
    "openai_base_url": ("openai", "base_url"),
    "openai_model": ("openai", "model"),
    "openai_api_key": ("openai", "api_key"),
}


class ApiError(Exception):
    """业务异常：携带 HTTP 状态码与 requirements.md §6 原句。"""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def success(data: Any, *, status_code: int = 200, message: str = MSG_OK) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"code": 0, "message": message, "data": data},
    )


def failure(status_code: int, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"code": status_code, "message": message, "data": None},
    )


# ---------------------------------------------------------------------------
# 通用校验工具
# ---------------------------------------------------------------------------

def _require_dict(payload: Any) -> dict:
    if not isinstance(payload, dict):
        raise ApiError(422, MSG_VALIDATION_FALLBACK)
    return payload


def _pagination(page: int, page_size: int) -> tuple[int, int]:
    if page < 1 or page_size < 1 or page_size > 100:
        raise ApiError(422, MSG_PAGINATION_INVALID)
    return page, page_size


def _is_http_url(value: str) -> bool:
    try:
        parsed = urlparse.urlparse(value)
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def _mask_api_key(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 4:
        return "****"
    return "****" + value[-4:]


def _validate_base_url(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ApiError(422, MSG_BASE_URL_EMPTY)
    value = value.strip()
    if not _is_http_url(value):
        raise ApiError(422, MSG_BASE_URL_INVALID)
    return value


def _validate_model(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ApiError(422, MSG_MODEL_EMPTY)
    return value.strip()


def _normalize_test_result(result: Any) -> dict[str, Any]:
    if not isinstance(result, dict):
        return {"ok": False, "elapsed_ms": 0, "error": "连通性测试返回格式异常"}
    ok = bool(result.get("ok", False))
    try:
        elapsed_ms = int(result.get("elapsed_ms", 0))
    except (TypeError, ValueError):
        elapsed_ms = 0
    error = result.get("error")
    if error is not None and not isinstance(error, str):
        error = str(error)
    return {"ok": ok, "elapsed_ms": max(0, elapsed_ms), "error": error}


def _settings_view(raw: dict[str, str]) -> dict[str, Any]:
    return {
        "ollama": {
            "base_url": raw["ollama_base_url"],
            "model": raw["ollama_model"],
        },
        "openai": {
            "base_url": raw["openai_base_url"],
            "model": raw["openai_model"],
            "api_key_masked": _mask_api_key(raw["openai_api_key"]),
        },
    }


def _settings_updates(payload: dict) -> dict[str, str]:
    """嵌套结构 → settings KV 更新集；字段缺省 = 不更新。"""
    updates: dict[str, str] = {}
    ollama = payload.get("ollama")
    if ollama is not None:
        if not isinstance(ollama, dict):
            raise ApiError(422, MSG_VALIDATION_FALLBACK)
        if "base_url" in ollama:
            updates["ollama_base_url"] = _validate_base_url(ollama["base_url"])
        if "model" in ollama:
            updates["ollama_model"] = _validate_model(ollama["model"])
    openai_cfg = payload.get("openai")
    if openai_cfg is not None:
        if not isinstance(openai_cfg, dict):
            raise ApiError(422, MSG_VALIDATION_FALLBACK)
        if "base_url" in openai_cfg:
            updates["openai_base_url"] = _validate_base_url(openai_cfg["base_url"])
        if "model" in openai_cfg:
            updates["openai_model"] = _validate_model(openai_cfg["model"])
        if "api_key" in openai_cfg:
            api_key = openai_cfg["api_key"]
            if not isinstance(api_key, str):
                raise ApiError(422, MSG_VALIDATION_FALLBACK)
            updates["openai_api_key"] = api_key.strip()
    return updates


def _probe_settings(provider: str, raw: dict[str, str], llm_client: Any) -> dict[str, Any]:
    if provider == "ollama":
        config = {"base_url": raw["ollama_base_url"], "model": raw["ollama_model"]}
        if not config["base_url"] or not config["model"]:
            return {"ok": False, "elapsed_ms": 0, "error": "未配置 Ollama base_url 或模型"}
    elif provider == "openai_compatible":
        config = {
            "base_url": raw["openai_base_url"],
            "model": raw["openai_model"],
            "api_key": raw["openai_api_key"],
        }
        if not config["base_url"] or not config["model"]:
            return {"ok": False, "elapsed_ms": 0, "error": "未配置 OpenAI 兼容 base_url 或模型"}
        if not config["api_key"]:
            return {"ok": False, "elapsed_ms": 0, "error": "未配置 API key"}
    else:
        raise ApiError(422, MSG_PROVIDER_INVALID)

    if llm_client is not None and hasattr(llm_client, "test_connection"):
        result = _normalize_test_result(llm_client.test_connection(provider, dict(config)))
        if result["error"] and config.get("api_key"):
            result["error"] = result["error"].replace(config["api_key"], "****")
        return result
    return _normalize_test_result(llm.test_connection(provider, dict(config)))


# ---------------------------------------------------------------------------
# 数据集 / 样本 序列化与校验
# ---------------------------------------------------------------------------

def _dataset_view(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "sample_count": row["sample_count"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _sample_view(row: sqlite3.Row) -> dict[str, Any]:
    try:
        metadata = json.loads(row["metadata"]) if row["metadata"] else {}
    except (TypeError, ValueError):
        metadata = {}
    return {
        "id": row["id"],
        "dataset_id": row["dataset_id"],
        "position": row["position"],
        "input": row["input"],
        "reference": row["reference"],
        "metadata": metadata,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _validate_dataset_name(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ApiError(422, MSG_DATASET_NAME_EMPTY)
    name = value.strip()
    if len(name) > 50:
        raise ApiError(422, MSG_DATASET_NAME_LENGTH)
    return name


def _metadata_json(value: Any) -> str:
    if not isinstance(value, dict):
        raise ApiError(422, MSG_METADATA_OBJECT)
    try:
        text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    except (TypeError, ValueError):
        raise ApiError(422, MSG_METADATA_OBJECT) from None
    if len(text) > 10000:
        raise ApiError(422, MSG_METADATA_OBJECT)
    return text


def _validate_sample_payload(payload: dict, *, require_input: bool) -> dict[str, str]:
    fields: dict[str, str] = {}
    if require_input or "input" in payload:
        raw_input = payload.get("input")
        if not isinstance(raw_input, str) or not raw_input.strip():
            raise ApiError(422, MSG_SAMPLE_INPUT_EMPTY)
        input_text = raw_input.strip()
        if len(input_text) > 10000:
            raise ApiError(422, MSG_SAMPLE_INPUT_LENGTH)
        fields["input"] = input_text
    if "reference" in payload:
        reference = payload.get("reference")
        if reference is None:
            reference = ""
        if not isinstance(reference, str):
            raise ApiError(422, MSG_REFERENCE_LENGTH)
        if len(reference) > 10000:
            raise ApiError(422, MSG_REFERENCE_LENGTH)
        fields["reference"] = reference
    if "metadata" in payload:
        fields["metadata"] = _metadata_json(payload.get("metadata"))
    return fields


def _integrity_to_api_error(exc: sqlite3.IntegrityError) -> ApiError:
    status, message = db.map_integrity_error(exc)
    return ApiError(status, message)


# ---------------------------------------------------------------------------
# Rubric 序列化与校验（T-07）
# ---------------------------------------------------------------------------

def _rubric_summary(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "judge_prompt": row["judge_prompt"],
        "is_builtin": bool(row["is_builtin"]),
        "dimension_count": row["dimension_count"],
        "enabled_dimension_count": row["enabled_dimension_count"],
        "updated_at": row["updated_at"],
    }


def _dimension_view(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"],
        "weight": float(row["weight"]),
        "anchors": {
            "1": row["anchor_1"],
            "2": row["anchor_2"],
            "3": row["anchor_3"],
            "4": row["anchor_4"],
            "5": row["anchor_5"],
        },
        "enabled": bool(row["enabled"]),
        "position": row["position"],
    }


def _rubric_detail(row: sqlite3.Row, dims: list[sqlite3.Row]) -> dict[str, Any]:
    data = _rubric_summary(row)
    data["dimensions"] = [_dimension_view(dim) for dim in dims]
    return data


def _validate_rubric_name(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ApiError(422, MSG_RUBRIC_NAME_EMPTY)
    name = value.strip()
    if len(name) > 50:
        raise ApiError(422, MSG_RUBRIC_NAME_LENGTH)
    return name


def _validate_dimension_payload(raw: Any, *, index: int) -> dict:
    if not isinstance(raw, dict):
        raise ApiError(422, MSG_VALIDATION_FALLBACK)
    name_value = raw.get("name")
    if not isinstance(name_value, str) or not name_value.strip():
        raise ApiError(422, MSG_DIMENSION_NAME_EMPTY)
    name = name_value.strip()
    if len(name) > 30:
        raise ApiError(422, MSG_DIMENSION_NAME_LENGTH)

    weight = raw.get("weight")
    if isinstance(weight, bool) or not isinstance(weight, (int, float)) or float(weight) <= 0:
        raise ApiError(422, MSG_WEIGHT_INVALID)

    anchors_raw = raw.get("anchors")
    if not isinstance(anchors_raw, dict):
        raise ApiError(422, MSG_ANCHOR_INVALID)
    anchors: dict[str, str] = {}
    for key in ("1", "2", "3", "4", "5"):
        text = anchors_raw.get(key)
        if not isinstance(text, str) or not text.strip():
            raise ApiError(422, MSG_ANCHOR_INVALID)
        anchors[key] = text.strip()

    description = raw.get("description", "")
    if description is None:
        description = ""
    if not isinstance(description, str):
        raise ApiError(422, MSG_VALIDATION_FALLBACK)

    enabled = raw.get("enabled", True)
    if not isinstance(enabled, bool):
        enabled = bool(enabled)

    return {
        "name": name,
        "description": description.strip(),
        "weight": float(weight),
        "anchors": anchors,
        "enabled": enabled,
        "index": index,
    }


def _validate_rubric_payload(payload: dict) -> tuple[str, str, list[dict]]:
    name = _validate_rubric_name(payload.get("name"))
    judge_prompt = payload.get("judge_prompt", "")
    if judge_prompt is None:
        judge_prompt = ""
    if not isinstance(judge_prompt, str):
        raise ApiError(422, MSG_VALIDATION_FALLBACK)
    raw_dimensions = payload.get("dimensions")
    if not isinstance(raw_dimensions, list):
        raise ApiError(422, MSG_VALIDATION_FALLBACK)

    dimensions: list[dict] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_dimensions):
        dim = _validate_dimension_payload(raw, index=index)
        if dim["name"] in seen:
            raise ApiError(409, MSG_DIMENSION_NAME_EXISTS)
        seen.add(dim["name"])
        dimensions.append(dim)
    if not any(dim["enabled"] for dim in dimensions):
        raise ApiError(422, MSG_RUBRIC_NO_ENABLED)
    return name, judge_prompt, dimensions


# ---------------------------------------------------------------------------
# 评测目标（版本）序列化与校验（T-08）
# ---------------------------------------------------------------------------

TARGET_FIELDS = ("provider", "base_url", "model", "system_prompt", "temperature", "max_tokens")


def _target_view(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "label": row["label"],
        "provider": row["provider"],
        "base_url": row["base_url"],
        "model": row["model"],
        "system_prompt": row["system_prompt"],
        "temperature": float(row["temperature"]),
        "max_tokens": row["max_tokens"],
        "status": row["status"],
        "last_test_at": row["last_test_at"],
        "last_test_error": row["last_test_error"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _validate_system_prompt(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ApiError(422, MSG_SYSTEM_PROMPT_EMPTY)
    return value.strip()


def _validate_temperature(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ApiError(422, MSG_TEMPERATURE_INVALID)
    temperature = float(value)
    if temperature < 0 or temperature > 2:
        raise ApiError(422, MSG_TEMPERATURE_INVALID)
    return temperature


def _validate_max_tokens(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ApiError(422, MSG_MAX_TOKENS_INVALID)
    return value


def _validate_target_payload(payload: dict, *, partial: bool) -> dict[str, Any]:
    fields: dict[str, Any] = {}

    provider = payload.get("provider")
    if provider is not None or not partial:
        if provider not in ("ollama", "openai_compatible"):
            raise ApiError(422, MSG_PROVIDER_INVALID)
        fields["provider"] = provider

    base_url = payload.get("base_url")
    if base_url is not None or not partial:
        fields["base_url"] = _validate_base_url(base_url)

    model = payload.get("model")
    if model is not None or not partial:
        fields["model"] = _validate_model(model)

    system_prompt = payload.get("system_prompt")
    if system_prompt is not None or not partial:
        fields["system_prompt"] = _validate_system_prompt(system_prompt)

    if "temperature" in payload:
        fields["temperature"] = _validate_temperature(payload["temperature"])
    elif not partial:
        fields["temperature"] = 0.7

    if "max_tokens" in payload:
        fields["max_tokens"] = _validate_max_tokens(payload["max_tokens"])
    elif not partial:
        fields["max_tokens"] = None

    return fields


def _target_test_config(target: sqlite3.Row, raw_settings: dict[str, str]) -> dict[str, Any]:
    config: dict[str, Any] = {
        "base_url": target["base_url"],
        "model": target["model"],
    }
    if target["provider"] == "openai_compatible":
        config["api_key"] = raw_settings["openai_api_key"]
    return config


# ---------------------------------------------------------------------------
# 运行（T-09）：规则参数校验与序列化
# ---------------------------------------------------------------------------

RULE_CONFIG_DEFAULT = {
    "non_empty": True,
    "max_length": None,
    "require_json": False,
    "must_include": [],
    "forbidden_words": [],
    "reference_match": "none",
}


def _normalize_rule_config(raw: Any) -> dict:
    if raw is None:
        return dict(RULE_CONFIG_DEFAULT)
    if not isinstance(raw, dict):
        raise ApiError(422, MSG_RULE_CONFIG_INVALID)

    config = dict(RULE_CONFIG_DEFAULT)
    if "non_empty" in raw:
        if not isinstance(raw["non_empty"], bool):
            raise ApiError(422, MSG_RULE_CONFIG_INVALID)
        config["non_empty"] = raw["non_empty"]
    if "max_length" in raw:
        value = raw["max_length"]
        if value is not None:
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ApiError(422, MSG_RULE_CONFIG_INVALID)
        config["max_length"] = value
    if "require_json" in raw:
        if not isinstance(raw["require_json"], bool):
            raise ApiError(422, MSG_RULE_CONFIG_INVALID)
        config["require_json"] = raw["require_json"]
    if "must_include" in raw:
        items = raw["must_include"]
        if not isinstance(items, list):
            raise ApiError(422, MSG_RULE_CONFIG_INVALID)
        normalized: list[dict[str, str]] = []
        for item in items:
            if not isinstance(item, dict):
                raise ApiError(422, MSG_RULE_CONFIG_INVALID)
            mode = item.get("mode")
            value = item.get("value")
            if mode not in ("keyword", "regex") or not isinstance(value, str) or not value:
                raise ApiError(422, MSG_RULE_CONFIG_INVALID)
            if mode == "regex":
                try:
                    re.compile(value)
                except re.error:
                    raise ApiError(422, MSG_RULE_CONFIG_INVALID) from None
            normalized.append({"mode": mode, "value": value})
        config["must_include"] = normalized
    if "forbidden_words" in raw:
        words = raw["forbidden_words"]
        if not isinstance(words, list) or any(
            not isinstance(word, str) or not word for word in words
        ):
            raise ApiError(422, MSG_RULE_CONFIG_INVALID)
        config["forbidden_words"] = list(words)
    if "reference_match" in raw:
        value = raw["reference_match"]
        if value not in ("none", "exact", "contains"):
            raise ApiError(422, MSG_RULE_CONFIG_INVALID)
        config["reference_match"] = value
    return config


def _optional_int(
    payload: dict, key: str, default: int, minimum: int, maximum: int, message: str
) -> int:
    if key not in payload or payload[key] is None:
        return default
    value = payload[key]
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum or value > maximum:
        raise ApiError(422, message)
    return value


def _run_summary(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "dataset_id": row["dataset_id"],
        "dataset_name": row["dataset_name"],
        "rubric_id": row["rubric_id"],
        "rubric_name": row["rubric_name"],
        "parent_run_id": row["parent_run_id"],
        "status": row["status"],
        "concurrency": row["concurrency"],
        "timeout_seconds": row["timeout_seconds"],
        "retry_count": row["retry_count"],
        "total": row["total"],
        "completed": row["completed"],
        "failed": row["failed"],
        "created_at": row["created_at"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
    }


def _run_target_summary(row: sqlite3.Row) -> dict[str, Any]:
    snapshot = json.loads(row["snapshot"])
    return {
        "id": row["id"],
        "target_id": row["target_id"],
        "label": row["label"],
        "provider": snapshot.get("provider"),
        "model": snapshot.get("model"),
        "system_prompt": snapshot.get("system_prompt", ""),
        "temperature": snapshot.get("temperature"),
        "max_tokens": snapshot.get("max_tokens"),
        "metrics": json.loads(row["metrics"]) if row["metrics"] else None,
    }


def _snapshot_summary(run: sqlite3.Row, target_count: int) -> dict[str, Any]:
    snapshot = json.loads(run["snapshot"])
    return {
        "dataset_name": snapshot["dataset"]["name"],
        "rubric_name": snapshot["rubric"]["name"],
        "sample_count": len(snapshot["dataset"]["samples"]),
        "target_count": target_count,
    }


def _run_sample_view(row: sqlite3.Row, snapshot: dict) -> dict[str, Any]:
    samples = snapshot["dataset"]["samples"]
    sample_index = int(row["sample_index"])
    input_text = samples[sample_index]["input"] if 0 <= sample_index < len(samples) else ""
    try:
        judge_tags = json.loads(row["judge_tags"]) if row["judge_tags"] else []
    except (TypeError, ValueError):
        judge_tags = []
    return {
        "id": row["id"],
        "run_id": row["run_id"],
        "run_target_id": row["run_target_id"],
        "target_label": row["target_label"],
        "sample_index": sample_index,
        "input": input_text,
        "output": row["output"],
        "status": row["status"],
        "rule_passed": bool(row["rule_passed"]) if row["rule_passed"] is not None else None,
        "weighted_score": row["weighted_score"],
        "judge_tags": judge_tags,
        "judge_error": row["judge_error"],
        "failure_reason": row["failure_reason"],
        "attempt": row["attempt"],
        "elapsed_ms": row["elapsed_ms"],
    }


# ---------------------------------------------------------------------------
# BadCase / 对比 / 报告（T-12 / T-13）
# ---------------------------------------------------------------------------

def _badcase_view(row: sqlite3.Row) -> dict[str, Any]:
    try:
        tags = json.loads(row["tags"]) if row["tags"] else []
    except (TypeError, ValueError):
        tags = []
    return {
        "id": row["id"],
        "run_id": row["run_id"],
        "run_sample_id": row["run_sample_id"],
        "dataset_id": row["dataset_id"],
        "dataset_name": row["dataset_name"],
        "target_label": row["target_label"],
        "input": row["input"],
        "output": row["output"],
        "reference": row["reference"],
        "tags": tags,
        "note": row["note"],
        "weighted_score": row["weighted_score"],
        "source": row["source"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _badcase_export_item(row: sqlite3.Row) -> dict[str, Any]:
    view = _badcase_view(row)
    return {
        "id": view["id"],
        "dataset": view["dataset_name"],
        "version": view["target_label"],
        "input": view["input"],
        "output": view["output"],
        "reference": view["reference"],
        "tags": view["tags"],
        "note": view["note"],
        "score": view["weighted_score"],
        "run_id": view["run_id"],
    }


def _csv_escape(value: Any) -> str:
    text = "" if value is None else str(value)
    if any(char in text for char in [",", '"', "\n", "\r"]):
        return '"' + text.replace('"', '""') + '"'
    return text


def _badcases_csv(rows: list[sqlite3.Row]) -> str:
    header = ["id", "dataset", "version", "input", "output", "reference", "tags", "note", "score", "run_id"]
    lines = [",".join(header)]
    for row in rows:
        item = _badcase_export_item(row)
        values = [
            item["id"],
            item["dataset"],
            item["version"],
            item["input"],
            item["output"],
            item["reference"],
            "|".join(item["tags"]),
            item["note"],
            item["score"],
            item["run_id"],
        ]
        lines.append(",".join(_csv_escape(value) for value in values))
    return "\ufeff" + "\n".join(lines) + "\n"


def _resolve_badcase_label(
    db_path: Path, target_id: int | None, target_label: str | None
) -> str | None:
    if target_id is None:
        return target_label
    target = db.get_target(db_path, target_id)
    if target is None:
        raise ApiError(404, MSG_TARGET_NOT_FOUND)
    return target["label"]


def _parse_run_ids(raw: str) -> list[int]:
    ids: list[int] = []
    for part in (raw or "").split(","):
        part = part.strip()
        if not part:
            continue
        if not part.isdigit():
            raise ApiError(422, MSG_PAGINATION_INVALID)
        value = int(part)
        if value not in ids:
            ids.append(value)
    return ids


def _compare_rank(item: dict[str, Any]) -> tuple:
    metrics = item["metrics"]
    composite = metrics.get("composite_score")
    completion = metrics.get("task_completion_rate")
    quality = metrics.get("quality_score")
    return (
        -(composite if composite is not None else -1),
        -(completion if completion is not None else -1),
        -(quality if quality is not None else -1),
        item["target"]["label"],
        item["run"]["id"],
    )


def _radar_axes(metrics: dict[str, Any]) -> dict[str, float | None]:
    hallucination = metrics.get("hallucination_rate")
    quality = metrics.get("quality_score")
    return {
        "instruction_following": metrics.get("instruction_following_rate"),
        "task_completion": metrics.get("task_completion_rate"),
        "compliance": metrics.get("compliance_rate"),
        "hallucination_suppression": (round(100 - float(hallucination), 2) if hallucination is not None else None),
        "quality": (round(float(quality) / 5 * 100, 2) if quality is not None else None),
    }


# ---------------------------------------------------------------------------
# 应用工厂
# ---------------------------------------------------------------------------

def create_app(
    db_path: str | Path,
    *,
    llm_client: Any | None = None,
    judge_client: Any | None = None,
) -> FastAPI:
    """应用工厂（R-15）：测试注入临时 db_path 与替身客户端；不在模块层创建全局应用。"""
    db_path = Path(db_path)
    db.init_db(db_path)
    db.reconcile_interrupted(db_path)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        runner_instance = getattr(_app.state, "runner", None)
        if runner_instance is not None:
            runner_instance.shutdown()

    app = FastAPI(
        title="轻量化评测中台",
        version="0.1.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.db_path = db_path
    app.state.llm_client = llm_client
    app.state.judge_client = judge_client
    app.state.runner = runner.Runner(
        db_path, chat_client=llm_client, judge_client=judge_client
    )

    # ---- 统一响应异常处理 ----
    @app.exception_handler(ApiError)
    async def handle_api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return failure(exc.status_code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, _exc: RequestValidationError) -> JSONResponse:
        return failure(422, MSG_VALIDATION_FALLBACK)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 404:
            return failure(404, MSG_ROUTE_NOT_FOUND)
        return failure(exc.status_code, str(exc.detail))

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error: %s", type(exc).__name__)
        return failure(500, MSG_INTERNAL_ERROR)

    # ---- 健康检查 ----
    @app.get("/api/health")
    async def health() -> JSONResponse:
        return success(
            {
                "status": "ok",
                "schema_version": db.get_schema_version(db_path),
                "db_path": db_path.name,
            }
        )

    # ---- 设置（T-05）----
    @app.get("/api/settings")
    async def get_settings() -> JSONResponse:
        return success(_settings_view(db.read_settings(db_path)))

    @app.put("/api/settings")
    async def put_settings(body: dict = Body(...)) -> JSONResponse:
        payload = _require_dict(body)
        updates = _settings_updates(payload)
        db.write_settings(db_path, updates)
        if updates:
            logger.info("settings updated: keys=%s", ",".join(sorted(updates)))
        return success(_settings_view(db.read_settings(db_path)))

    @app.post("/api/settings/test")
    async def test_settings(body: dict = Body(...)) -> JSONResponse:
        payload = _require_dict(body)
        provider = payload.get("provider")
        if provider not in ("ollama", "openai_compatible"):
            raise ApiError(422, MSG_PROVIDER_INVALID)
        result = _probe_settings(provider, db.read_settings(db_path), app.state.llm_client)
        return success(result)

    # ---- 示例资产导入（T-15）----
    @app.post("/api/seed")
    async def import_seed() -> JSONResponse:
        try:
            result = seed.seed_examples(db_path)
        except seed.SeedError as exc:
            raise ApiError(422, str(exc)) from None
        if result["already"]:
            return success(result, status_code=200, message=MSG_SEED_ALREADY)
        return success(result, status_code=201, message=MSG_SEED_IMPORTED)

    # ---- 数据集（T-06）----
    @app.get("/api/datasets")
    async def list_datasets(
        keyword: str | None = None, page: int = 1, page_size: int = 20
    ) -> JSONResponse:
        page, page_size = _pagination(page, page_size)
        rows, total = db.list_datasets(db_path, keyword.strip() if keyword else None, page, page_size)
        return success(
            {
                "items": [_dataset_view(row) for row in rows],
                "total": total,
                "page": page,
                "page_size": page_size,
            }
        )

    @app.post("/api/datasets")
    async def create_dataset(body: dict = Body(...)) -> JSONResponse:
        payload = _require_dict(body)
        name = _validate_dataset_name(payload.get("name"))
        if db.dataset_name_exists(db_path, name):
            raise ApiError(409, MSG_DATASET_NAME_EXISTS)
        try:
            row = db.create_dataset(db_path, name)
        except sqlite3.IntegrityError as exc:
            raise _integrity_to_api_error(exc) from exc
        return success(_dataset_view(row), status_code=201)

    @app.get("/api/datasets/{dataset_id}")
    async def get_dataset(dataset_id: int) -> JSONResponse:
        row = db.get_dataset(db_path, dataset_id)
        if row is None:
            raise ApiError(404, MSG_DATASET_NOT_FOUND)
        return success(_dataset_view(row))

    @app.patch("/api/datasets/{dataset_id}")
    async def rename_dataset(dataset_id: int, body: dict = Body(...)) -> JSONResponse:
        if db.get_dataset(db_path, dataset_id) is None:
            raise ApiError(404, MSG_DATASET_NOT_FOUND)
        payload = _require_dict(body)
        name = _validate_dataset_name(payload.get("name"))
        if db.dataset_name_exists(db_path, name, exclude_id=dataset_id):
            raise ApiError(409, MSG_DATASET_NAME_EXISTS)
        try:
            row = db.rename_dataset(db_path, dataset_id, name)
        except sqlite3.IntegrityError as exc:
            raise _integrity_to_api_error(exc) from exc
        return success(_dataset_view(row))

    @app.delete("/api/datasets/{dataset_id}")
    async def delete_dataset(dataset_id: int) -> JSONResponse:
        if db.get_dataset(db_path, dataset_id) is None:
            raise ApiError(404, MSG_DATASET_NOT_FOUND)
        if db.dataset_referenced_by_runs(db_path, dataset_id):
            raise ApiError(409, MSG_DATASET_REFERENCED)
        try:
            db.delete_dataset(db_path, dataset_id)
        except sqlite3.IntegrityError as exc:
            raise _integrity_to_api_error(exc) from exc
        return success(None)

    # ---- 样本（T-06）----
    @app.get("/api/datasets/{dataset_id}/samples")
    async def list_samples(
        dataset_id: int, page: int = 1, page_size: int = 20
    ) -> JSONResponse:
        page, page_size = _pagination(page, page_size)
        if db.get_dataset(db_path, dataset_id) is None:
            raise ApiError(404, MSG_DATASET_NOT_FOUND)
        rows, total = db.list_samples(db_path, dataset_id, page, page_size)
        return success(
            {
                "items": [_sample_view(row) for row in rows],
                "total": total,
                "page": page,
                "page_size": page_size,
            }
        )

    @app.post("/api/datasets/{dataset_id}/samples")
    async def create_sample(dataset_id: int, body: dict = Body(...)) -> JSONResponse:
        if db.get_dataset(db_path, dataset_id) is None:
            raise ApiError(404, MSG_DATASET_NOT_FOUND)
        payload = _require_dict(body)
        fields = _validate_sample_payload(payload, require_input=True)
        try:
            row = db.create_sample(
                db_path,
                dataset_id,
                fields["input"],
                fields.get("reference", ""),
                fields.get("metadata", "{}"),
            )
        except sqlite3.IntegrityError as exc:
            raise _integrity_to_api_error(exc) from exc
        return success(_sample_view(row), status_code=201)

    @app.patch("/api/samples/{sample_id}")
    async def update_sample(sample_id: int, body: dict = Body(...)) -> JSONResponse:
        if db.get_sample(db_path, sample_id) is None:
            raise ApiError(404, MSG_SAMPLE_NOT_FOUND)
        payload = _require_dict(body)
        fields = _validate_sample_payload(payload, require_input=False)
        try:
            row = db.update_sample(db_path, sample_id, fields)
        except sqlite3.IntegrityError as exc:
            raise _integrity_to_api_error(exc) from exc
        if row is None:
            raise ApiError(404, MSG_SAMPLE_NOT_FOUND)
        return success(_sample_view(row))

    @app.delete("/api/samples/{sample_id}")
    async def delete_sample(sample_id: int) -> JSONResponse:
        if db.get_sample(db_path, sample_id) is None:
            raise ApiError(404, MSG_SAMPLE_NOT_FOUND)
        db.delete_sample(db_path, sample_id)
        return success(None)

    @app.post("/api/datasets/{dataset_id}/samples/import")
    async def import_samples(dataset_id: int, body: dict = Body(...)) -> JSONResponse:
        if db.get_dataset(db_path, dataset_id) is None:
            raise ApiError(404, MSG_DATASET_NOT_FOUND)
        payload = _require_dict(body)
        samples = payload.get("samples")
        if not isinstance(samples, list):
            raise ApiError(422, MSG_IMPORT_NOT_ARRAY)
        if len(samples) > 2000:
            raise ApiError(422, MSG_IMPORT_LIMIT)
        items: list[tuple[str, str, str]] = []
        for item in samples:
            if not isinstance(item, dict):
                raise ApiError(422, MSG_IMPORT_NOT_ARRAY)
            fields = _validate_sample_payload(item, require_input=True)
            items.append((fields["input"], fields.get("reference", ""), fields.get("metadata", "{}")))
        current = db.count_samples(db_path, dataset_id)
        if current + len(items) > 5000:
            raise ApiError(422, MSG_DATASET_SAMPLE_LIMIT)
        try:
            imported = db.import_samples(db_path, dataset_id, items)
        except sqlite3.IntegrityError as exc:
            raise _integrity_to_api_error(exc) from exc
        return success(
            {"imported": imported, "sample_count": db.count_samples(db_path, dataset_id)},
            status_code=201,
        )

    # ---- Rubric（T-07）----
    @app.get("/api/rubrics")
    async def list_rubrics() -> JSONResponse:
        rows = db.list_rubrics(db_path)
        return success({"items": [_rubric_summary(row) for row in rows], "total": len(rows)})

    @app.post("/api/rubrics")
    async def create_rubric(body: dict = Body(...)) -> JSONResponse:
        payload = _require_dict(body)
        name, judge_prompt, dimensions = _validate_rubric_payload(payload)
        if db.rubric_name_exists(db_path, name):
            raise ApiError(409, MSG_RUBRIC_NAME_EXISTS)
        try:
            rubric_id = db.create_rubric(db_path, name, judge_prompt, dimensions)
        except sqlite3.IntegrityError as exc:
            raise _integrity_to_api_error(exc) from exc
        detail = db.get_rubric(db_path, rubric_id)
        assert detail is not None
        return success(_rubric_detail(*detail), status_code=201)

    @app.get("/api/rubrics/{rubric_id}")
    async def get_rubric(rubric_id: int) -> JSONResponse:
        detail = db.get_rubric(db_path, rubric_id)
        if detail is None:
            raise ApiError(404, MSG_RUBRIC_NOT_FOUND)
        return success(_rubric_detail(*detail))

    @app.put("/api/rubrics/{rubric_id}")
    async def save_rubric(rubric_id: int, body: dict = Body(...)) -> JSONResponse:
        if db.get_rubric(db_path, rubric_id) is None:
            raise ApiError(404, MSG_RUBRIC_NOT_FOUND)
        payload = _require_dict(body)
        name, judge_prompt, dimensions = _validate_rubric_payload(payload)
        if db.rubric_name_exists(db_path, name, exclude_id=rubric_id):
            raise ApiError(409, MSG_RUBRIC_NAME_EXISTS)
        try:
            db.replace_rubric(db_path, rubric_id, name, judge_prompt, dimensions)
        except sqlite3.IntegrityError as exc:
            raise _integrity_to_api_error(exc) from exc
        detail = db.get_rubric(db_path, rubric_id)
        assert detail is not None
        return success(_rubric_detail(*detail))

    @app.delete("/api/rubrics/{rubric_id}")
    async def delete_rubric(rubric_id: int) -> JSONResponse:
        if db.get_rubric(db_path, rubric_id) is None:
            raise ApiError(404, MSG_RUBRIC_NOT_FOUND)
        if db.rubric_referenced_by_runs(db_path, rubric_id):
            raise ApiError(409, MSG_RUBRIC_REFERENCED)
        try:
            db.delete_rubric(db_path, rubric_id)
        except sqlite3.IntegrityError as exc:
            raise _integrity_to_api_error(exc) from exc
        return success(None)

    # ---- 评测目标 / 版本（T-08）----
    @app.get("/api/targets")
    async def list_targets() -> JSONResponse:
        rows = db.list_targets(db_path)
        return success({"items": [_target_view(row) for row in rows], "total": len(rows)})

    @app.post("/api/targets")
    async def create_target(body: dict = Body(...)) -> JSONResponse:
        payload = _require_dict(body)
        fields = _validate_target_payload(payload, partial=False)
        try:
            row = db.create_target(db_path, fields)
        except sqlite3.IntegrityError as exc:
            raise _integrity_to_api_error(exc) from exc
        return success(_target_view(row), status_code=201)

    @app.get("/api/targets/{target_id}")
    async def get_target(target_id: int) -> JSONResponse:
        row = db.get_target(db_path, target_id)
        if row is None:
            raise ApiError(404, MSG_TARGET_NOT_FOUND)
        return success(_target_view(row))

    @app.put("/api/targets/{target_id}")
    async def update_target(target_id: int, body: dict = Body(...)) -> JSONResponse:
        if db.get_target(db_path, target_id) is None:
            raise ApiError(404, MSG_TARGET_NOT_FOUND)
        payload = _require_dict(body)
        fields = _validate_target_payload(payload, partial=True)
        try:
            row = db.update_target(db_path, target_id, fields)
        except sqlite3.IntegrityError as exc:
            raise _integrity_to_api_error(exc) from exc
        if row is None:
            raise ApiError(404, MSG_TARGET_NOT_FOUND)
        return success(_target_view(row))

    @app.delete("/api/targets/{target_id}")
    async def delete_target(target_id: int) -> JSONResponse:
        if db.get_target(db_path, target_id) is None:
            raise ApiError(404, MSG_TARGET_NOT_FOUND)
        if db.target_referenced_by_runs(db_path, target_id):
            raise ApiError(409, MSG_TARGET_REFERENCED)
        try:
            db.delete_target(db_path, target_id)
        except sqlite3.IntegrityError as exc:
            raise _integrity_to_api_error(exc) from exc
        return success(None)

    @app.post("/api/targets/{target_id}/copy")
    async def copy_target(target_id: int) -> JSONResponse:
        if db.get_target(db_path, target_id) is None:
            raise ApiError(404, MSG_TARGET_NOT_FOUND)
        try:
            row = db.copy_target(db_path, target_id)
        except sqlite3.IntegrityError as exc:
            raise _integrity_to_api_error(exc) from exc
        if row is None:
            raise ApiError(404, MSG_TARGET_NOT_FOUND)
        return success(_target_view(row), status_code=201)

    @app.post("/api/targets/{target_id}/test")
    async def test_target(target_id: int) -> JSONResponse:
        row = db.get_target(db_path, target_id)
        if row is None:
            raise ApiError(404, MSG_TARGET_NOT_FOUND)
        config = _target_test_config(row, db.read_settings(db_path))
        if app.state.llm_client is not None and hasattr(app.state.llm_client, "test_connection"):
            result = _normalize_test_result(app.state.llm_client.test_connection(row["provider"], dict(config)))
        else:
            result = _normalize_test_result(llm.test_connection(row["provider"], dict(config)))
        status = "available" if result["ok"] else "unreachable"
        db.set_target_test_result(db_path, target_id, status, result["error"] or "")
        return success(result)

    # ---- 评测运行（T-09）----
    @app.post("/api/runs")
    async def create_run(body: dict = Body(...)) -> JSONResponse:
        payload = _require_dict(body)
        dataset_id = payload.get("dataset_id")
        rubric_id = payload.get("rubric_id")
        if isinstance(dataset_id, bool) or not isinstance(dataset_id, int):
            raise ApiError(422, MSG_VALIDATION_FALLBACK)
        if isinstance(rubric_id, bool) or not isinstance(rubric_id, int):
            raise ApiError(422, MSG_VALIDATION_FALLBACK)

        dataset = db.get_dataset(db_path, dataset_id)
        if dataset is None:
            raise ApiError(404, MSG_DATASET_NOT_FOUND)
        if int(dataset["sample_count"]) == 0:
            raise ApiError(422, MSG_RUN_DATASET_EMPTY)

        rubric_detail = db.get_rubric(db_path, rubric_id)
        if rubric_detail is None:
            raise ApiError(404, MSG_RUBRIC_NOT_FOUND)
        _, dimensions = rubric_detail
        if not any(bool(dim["enabled"]) for dim in dimensions):
            raise ApiError(422, MSG_RUBRIC_NO_ENABLED)

        raw_target_ids = payload.get("target_ids")
        if not isinstance(raw_target_ids, list) or not raw_target_ids:
            raise ApiError(422, MSG_TARGETS_REQUIRED)
        target_ids: list[int] = []
        for target_id in raw_target_ids:
            if isinstance(target_id, bool) or not isinstance(target_id, int):
                raise ApiError(422, MSG_TARGETS_REQUIRED)
            if target_id not in target_ids:
                target_ids.append(target_id)
        if len(target_ids) > 5:
            raise ApiError(422, MSG_TARGETS_LIMIT)
        targets: list[dict] = []
        for target_id in target_ids:
            target = db.get_target(db_path, target_id)
            if target is None:
                raise ApiError(404, MSG_TARGET_NOT_FOUND)
            snapshot = db.load_target_snapshot(db_path, target_id)
            assert snapshot is not None
            targets.append({"target_id": target_id, "label": target["label"], "snapshot": snapshot})

        concurrency = _optional_int(payload, "concurrency", 2, 1, 3, MSG_CONCURRENCY_INVALID)
        timeout_seconds = _optional_int(payload, "timeout_seconds", 60, 1, 600, MSG_TIMEOUT_INVALID)
        retry_count = _optional_int(payload, "retry_count", 1, 0, 3, MSG_RETRY_INVALID)
        rule_config = _normalize_rule_config(payload.get("rule_config"))

        dataset_snapshot = db.load_dataset_snapshot(db_path, dataset_id)
        rubric_snapshot = db.load_rubric_snapshot(db_path, rubric_id)
        assert dataset_snapshot is not None and rubric_snapshot is not None
        run_id = db.create_run(
            db_path,
            dataset_snapshot=dataset_snapshot,
            rubric_snapshot=rubric_snapshot,
            targets=targets,
            rule_config=rule_config,
            concurrency=concurrency,
            timeout_seconds=timeout_seconds,
            retry_count=retry_count,
        )
        app.state.runner.enqueue_run(run_id)
        run = db.get_run(db_path, run_id)
        assert run is not None
        return success(
            {"run": _run_summary(run), "progress": db.run_progress(db_path, run_id)},
            status_code=201,
        )

    @app.get("/api/runs")
    async def list_runs(
        dataset_id: int | None = None,
        status: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> JSONResponse:
        page, page_size = _pagination(page, page_size)
        rows, total = db.list_runs(
            db_path, dataset_id=dataset_id, status=status, page=page, page_size=page_size
        )
        return success(
            {
                "items": [_run_summary(row) for row in rows],
                "total": total,
                "page": page,
                "page_size": page_size,
            }
        )

    @app.get("/api/runs/{run_id}")
    async def get_run(run_id: int) -> JSONResponse:
        run = db.get_run(db_path, run_id)
        if run is None:
            raise ApiError(404, MSG_RUN_NOT_FOUND)
        targets = db.get_run_targets(db_path, run_id)
        return success(
            {
                "run": _run_summary(run),
                "targets": [_run_target_summary(target) for target in targets],
                "rule_config": json.loads(run["rule_config"]),
                "snapshot_summary": _snapshot_summary(run, len(targets)),
                "progress": db.run_progress(db_path, run_id),
            }
        )

    @app.get("/api/runs/{run_id}/progress")
    async def get_run_progress(run_id: int) -> JSONResponse:
        progress = db.run_progress(db_path, run_id)
        if progress is None:
            raise ApiError(404, MSG_RUN_NOT_FOUND)
        return success(progress)

    @app.post("/api/runs/{run_id}/cancel")
    async def cancel_run(run_id: int) -> JSONResponse:
        run = db.get_run(db_path, run_id)
        if run is None:
            raise ApiError(404, MSG_RUN_NOT_FOUND)
        if not db.cancel_run(db_path, run_id):
            raise ApiError(409, MSG_RUN_OVER)
        refreshed = db.get_run(db_path, run_id)
        assert refreshed is not None
        return success(_run_summary(refreshed))

    @app.post("/api/runs/{run_id}/rerun")
    async def rerun_run(run_id: int) -> JSONResponse:
        run = db.get_run(db_path, run_id)
        if run is None:
            raise ApiError(404, MSG_RUN_NOT_FOUND)
        if run["status"] != "interrupted":
            raise ApiError(409, MSG_RUN_CANNOT_RERUN)
        new_run_id = db.rerun_run(db_path, run_id)
        if new_run_id is None:
            raise ApiError(404, MSG_RUN_NOT_FOUND)
        app.state.runner.enqueue_run(new_run_id)
        new_run = db.get_run(db_path, new_run_id)
        assert new_run is not None
        return success(
            {"run": _run_summary(new_run), "progress": db.run_progress(db_path, new_run_id)},
            status_code=201,
        )

    @app.get("/api/runs/{run_id}/samples")
    async def list_run_samples(
        run_id: int,
        target_label: str | None = None,
        status: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> JSONResponse:
        page, page_size = _pagination(page, page_size)
        run = db.get_run(db_path, run_id)
        if run is None:
            raise ApiError(404, MSG_RUN_NOT_FOUND)
        rows, total = db.list_run_samples(
            db_path,
            run_id,
            target_label=target_label,
            status=status,
            page=page,
            page_size=page_size,
        )
        snapshot = json.loads(run["snapshot"])
        return success(
            {
                "items": [_run_sample_view(row, snapshot) for row in rows],
                "total": total,
                "page": page,
                "page_size": page_size,
            }
        )

    # ---- BadCase（T-12）----
    @app.get("/api/badcases")
    async def list_badcases(
        dataset_id: int | None = None,
        run_id: int | None = None,
        target_id: int | None = None,
        target_label: str | None = None,
        tag: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> JSONResponse:
        page, page_size = _pagination(page, page_size)
        label = _resolve_badcase_label(db_path, target_id, target_label)
        if tag is not None and tag not in scoring.LEGAL_TAGS:
            raise ApiError(422, MSG_BADCASE_TAG_INVALID)
        rows, total = db.list_badcases(
            db_path,
            dataset_id=dataset_id,
            run_id=run_id,
            target_label=label,
            tag=tag,
            page=page,
            page_size=page_size,
        )
        return success(
            {
                "items": [_badcase_view(row) for row in rows],
                "total": total,
                "page": page,
                "page_size": page_size,
            }
        )

    @app.patch("/api/badcases/{badcase_id}")
    async def update_badcase(badcase_id: int, body: dict = Body(...)) -> JSONResponse:
        payload = _require_dict(body)
        current = db.get_badcase(db_path, badcase_id)
        if current is None:
            raise ApiError(404, MSG_BADCASE_NOT_FOUND)
        tags: list[str] | None = None
        if "tags" in payload:
            raw_tags = payload["tags"]
            if not isinstance(raw_tags, list) or any(
                not isinstance(tag, str) or tag not in scoring.LEGAL_TAGS for tag in raw_tags
            ):
                raise ApiError(422, MSG_BADCASE_TAG_INVALID)
            tags = list(dict.fromkeys(raw_tags))
        note: str | None = None
        if "note" in payload:
            if not isinstance(payload["note"], str):
                raise ApiError(422, MSG_VALIDATION_FALLBACK)
            note = payload["note"]
        row = db.update_badcase(db_path, badcase_id, tags=tags, note=note)
        assert row is not None
        return success(_badcase_view(row))

    @app.get("/api/badcases/export")
    async def export_badcases(
        format: str = "json",
        dataset_id: int | None = None,
        run_id: int | None = None,
        target_id: int | None = None,
        target_label: str | None = None,
        tag: str | None = None,
    ) -> Response:
        if format not in ("json", "csv"):
            raise ApiError(422, MSG_EXPORT_FORMAT_INVALID)
        label = _resolve_badcase_label(db_path, target_id, target_label)
        if tag is not None and tag not in scoring.LEGAL_TAGS:
            raise ApiError(422, MSG_BADCASE_TAG_INVALID)
        rows = db.list_badcases_all(
            db_path, dataset_id=dataset_id, run_id=run_id, target_label=label, tag=tag
        )
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        if format == "json":
            content = json.dumps(
                [_badcase_export_item(row) for row in rows], ensure_ascii=False, indent=2
            )
            media_type = "application/json; charset=utf-8"
            filename = "badcases-%s.json" % stamp
        else:
            content = _badcases_csv(rows)
            media_type = "text/csv; charset=utf-8"
            filename = "badcases-%s.csv" % stamp
        return Response(
            content=content,
            media_type=media_type,
            headers={"Content-Disposition": 'attachment; filename="%s"' % filename},
        )

    # ---- 多版本对比（T-13 / R-08）----
    @app.get("/api/compare")
    async def compare_runs(run_ids: str, page: int = 1, page_size: int = 20) -> JSONResponse:
        page, page_size = _pagination(page, page_size)
        ids = _parse_run_ids(run_ids)
        if len(ids) > 5:
            raise ApiError(422, MSG_COMPARE_RUNS_LIMIT)
        runs = []
        for run_id in ids:
            run = db.get_run(db_path, run_id)
            if run is None:
                raise ApiError(404, MSG_RUN_NOT_FOUND)
            runs.append(run)
        valid = [run for run in runs if run["status"] == "succeeded"]
        empty = {
            "comparable": False,
            "hint": MSG_COMPARE_INCOMPLETE,
            "runs": [],
            "recommended_run_id": None,
            "recommended_target_id": None,
            "recommended_label": None,
            "radar": [],
            "samples": {"items": [], "total": 0, "page": page, "page_size": page_size},
        }
        if len(valid) < 2:
            return success(empty)
        if len({run["dataset_id"] for run in valid}) > 1 or len(
            {run["rubric_id"] for run in valid}
        ) > 1:
            raise ApiError(422, MSG_COMPARE_INCOMPATIBLE)

        # 自愈：succeeded 运行若指标尚未落库（worker 聚合窗口），对比入口同步聚合。
        for run in valid:
            try:
                metrics.ensure_run_metrics(db_path, int(run["id"]))
            except Exception:  # noqa: BLE001
                raise ApiError(500, MSG_METRICS_UNAVAILABLE) from None

        items: list[dict[str, Any]] = []
        for run in valid:
            for target in db.get_run_targets(db_path, run["id"]):
                if not target["metrics"]:
                    raise ApiError(500, MSG_METRICS_UNAVAILABLE)
                items.append(
                    {"run": run, "target": target, "metrics": json.loads(target["metrics"])}
                )
        if len(items) < 2:
            return success(empty)

        recommended = min(items, key=_compare_rank)
        first_run = valid[0]
        snapshot = json.loads(first_run["snapshot"])
        canonical_samples = snapshot["dataset"]["samples"]
        version_samples: dict[tuple[int, int], dict[int, sqlite3.Row]] = {}
        for item in items:
            key = (int(item["run"]["id"]), int(item["target"]["id"]))
            version_samples[key] = {
                int(row["sample_index"]): row
                for row in db.list_samples_for_run_target(db_path, int(item["target"]["id"]))
            }

        total = len(canonical_samples)
        start = (page - 1) * page_size
        sample_items = []
        for index in range(start, min(start + page_size, total)):
            versions = []
            for item in items:
                row = version_samples.get(
                    (int(item["run"]["id"]), int(item["target"]["id"])), {}
                ).get(index)
                try:
                    tags = json.loads(row["judge_tags"]) if row and row["judge_tags"] else []
                except (TypeError, ValueError):
                    tags = []
                versions.append(
                    {
                        "run_id": int(item["run"]["id"]),
                        "target_label": item["target"]["label"],
                        "status": row["status"] if row else "pending",
                        "output": row["output"] if row else "",
                        "weighted_score": row["weighted_score"] if row else None,
                        "judge_tags": tags,
                    }
                )
            sample_items.append(
                {
                    "sample_index": index,
                    "input": canonical_samples[index].get("input", ""),
                    "versions": versions,
                }
            )

        return success(
            {
                "comparable": True,
                "hint": None,
                "runs": [
                    {
                        "run_id": int(item["run"]["id"]),
                        "target_id": int(item["target"]["target_id"]),
                        "target_label": item["target"]["label"],
                        "created_at": item["run"]["created_at"],
                        "metrics": item["metrics"],
                    }
                    for item in items
                ],
                "recommended_run_id": int(recommended["run"]["id"]),
                "recommended_target_id": int(recommended["target"]["target_id"]),
                "recommended_label": recommended["target"]["label"],
                "radar": [
                    {
                        "run_id": int(item["run"]["id"]),
                        "target_label": item["target"]["label"],
                        "axes": _radar_axes(item["metrics"]),
                    }
                    for item in items
                ],
                "samples": {
                    "items": sample_items,
                    "total": total,
                    "page": page,
                    "page_size": page_size,
                },
            }
        )

    # ---- Markdown 报告（T-13 / R-09）----
    @app.post("/api/runs/{run_id}/report")
    async def create_run_report(run_id: int) -> JSONResponse:
        if db.get_run(db_path, run_id) is None:
            raise ApiError(404, MSG_RUN_NOT_FOUND)
        try:
            filename, markdown = report.build_report(db_path, run_id)
        except report.ReportError as exc:
            if str(exc) == "metrics_unavailable":
                raise ApiError(500, MSG_METRICS_UNAVAILABLE) from None
            raise ApiError(422, MSG_REPORT_NOT_FINISHED) from None
        return success({"filename": filename, "markdown": markdown}, status_code=201)

    @app.get("/api/runs/{run_id}/report")
    async def download_run_report(run_id: int) -> Response:
        if db.get_run(db_path, run_id) is None:
            raise ApiError(404, MSG_RUN_NOT_FOUND)
        try:
            filename, markdown = report.build_report(db_path, run_id)
        except report.ReportError as exc:
            if str(exc) == "metrics_unavailable":
                raise ApiError(500, MSG_METRICS_UNAVAILABLE) from None
            raise ApiError(422, MSG_REPORT_NOT_FINISHED) from None
        return Response(
            content=markdown,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": report.content_disposition(filename)},
        )

    # ---- 静态托管占位 ----
    index_file = FRONTEND_DIST / "index.html"
    if index_file.is_file():
        app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")
    else:

        @app.get("/")
        async def root() -> JSONResponse:
            return success({"status": "backend-only", "hint": "frontend not built"})

    return app
