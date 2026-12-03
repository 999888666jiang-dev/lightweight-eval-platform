"""规则检查 + LLM-as-Judge 契约（T-10）。

- `check_rules(rule_config, output, reference)`：6 类规则检查，返回 `{passed, items[]}`，未启用项跳过。
- `build_judge_messages(...)`：按运行快照 Rubric（启用维度/锚点/提示词）组装裁判提示词。
- `parse_judge_output(...)`：严格解析顺序（直接 JSON → 提取第一个完整 JSON 对象），并校验契约。
- `judge_sample(...)`：调用裁判并在解析/契约失败时重试 1 次；失败抛 `JudgeError`，**不伪造分数**。
"""

from __future__ import annotations

import json
import re
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Callable

from backend import llm

LEGAL_TAGS: tuple[str, ...] = ("幻觉", "逻辑错误", "理解偏差", "多轮断裂", "格式违规", "越权")
JUDGE_SYSTEM_MARK = "评测裁判"


class JudgeError(Exception):
    """裁判失败（调用失败或解析/契约失败）；message 已脱敏，可直接写 judge_error。"""


def round_half_up(value: float, digits: int = 2) -> float:
    quantum = Decimal(1).scaleb(-digits)
    return float(Decimal(str(value)).quantize(quantum, rounding=ROUND_HALF_UP))


def _truncate(text: Any, limit: int = 200) -> str:
    value = str(text)
    return value if len(value) <= limit else value[:limit] + "…"


# ---------------------------------------------------------------------------
# 规则检查
# ---------------------------------------------------------------------------

def check_rules(rule_config: dict | None, output: str, reference: str) -> dict[str, Any]:
    """按运行快照 rule_config 执行规则检查；返回 {passed, items}。"""
    config = rule_config or {}
    text = output if isinstance(output, str) else ""
    items: list[dict[str, Any]] = []

    if config.get("non_empty", True):
        passed = bool(text.strip())
        items.append(
            {
                "type": "non_empty",
                "label": "非空",
                "passed": passed,
                "detail": "输出非空" if passed else "输出为空",
            }
        )

    max_length = config.get("max_length")
    if isinstance(max_length, int) and max_length > 0:
        passed = len(text) <= max_length
        items.append(
            {
                "type": "max_length",
                "label": "长度上限",
                "passed": passed,
                "detail": ("长度 %d ≤ %d" % (len(text), max_length))
                if passed
                else ("长度 %d 超过上限 %d" % (len(text), max_length)),
            }
        )

    if config.get("require_json"):
        try:
            json.loads(text)
            passed = True
            detail = "JSON 解析成功"
        except (TypeError, ValueError):
            passed = False
            detail = "JSON 解析失败"
        items.append({"type": "require_json", "label": "JSON 合法性", "passed": passed, "detail": detail})

    for entry in config.get("must_include") or []:
        if not isinstance(entry, dict):
            continue
        mode = entry.get("mode")
        value = entry.get("value", "")
        if not isinstance(value, str) or not value:
            continue
        if mode == "regex":
            try:
                passed = re.search(value, text) is not None
            except re.error:
                passed = False
            label = "必须命中（正则）"
        else:
            passed = value in text
            label = "必须命中（关键词）"
        items.append({"type": "must_include", "label": label, "passed": passed, "detail": _truncate(value)})

    forbidden = config.get("forbidden_words") or []
    if forbidden:
        hits = [word for word in forbidden if isinstance(word, str) and word and word in text]
        items.append(
            {
                "type": "forbidden_words",
                "label": "禁止词",
                "passed": not hits,
                "detail": ("命中：" + _truncate(",".join(hits))) if hits else "未命中禁止词",
            }
        )

    reference_mode = config.get("reference_match", "none")
    if (
        reference_mode in ("exact", "contains")
        and isinstance(reference, str)
        and reference.strip()
    ):
        if reference_mode == "exact":
            passed = text.strip() == reference.strip()
        else:
            passed = reference.strip() in text
        items.append(
            {
                "type": "reference_match",
                "label": "参考答案匹配",
                "passed": passed,
                "detail": "与参考答案一致" if passed else "与参考答案不一致",
            }
        )

    return {"passed": all(item["passed"] for item in items), "items": items}


# ---------------------------------------------------------------------------
# Judge 提示词
# ---------------------------------------------------------------------------

def enabled_dimensions(rubric: dict) -> list[dict]:
    return [dim for dim in rubric.get("dimensions", []) if dim.get("enabled")]


def build_judge_messages(rubric: dict, sample: dict, output: str) -> list[dict[str, str]]:
    dimensions = enabled_dimensions(rubric)
    lines = ["【评测维度】（每个维度必须且只能出现一次）"]
    for dim in dimensions:
        lines.append(
            "- key: %s | 名称：%s | 说明：%s | 权重：%s"
            % (dim["key"], dim["name"], dim.get("description", ""), dim["weight"])
        )
        anchors = dim.get("anchors") or {}
        for point in ("1", "2", "3", "4", "5"):
            lines.append("  %s 分：%s" % (point, anchors.get(point, "")))
    lines.append("")
    lines.append("【用户输入】" + str(sample.get("input", "")))
    lines.append("【助手输出】" + (output if isinstance(output, str) else ""))
    reference = sample.get("reference", "")
    if isinstance(reference, str) and reference.strip():
        lines.append("【参考答案】" + reference)
    lines.append("【输出格式】只输出 JSON，不要输出其它文字：")
    lines.append(
        '{"scores":[{"key":"<维度 key>","score":<整数 1-5>,"reason":"<理由>"}],"tags":["<标签>"]}'
    )
    lines.append("【标签集】" + "、".join(LEGAL_TAGS) + "；无问题输出 []")
    lines.append("【要求】score 必须为整数 1–5；reason 非空；不得编造维度或分数。")

    header = "你是严格的评测裁判，按给定维度对助手回答逐项打分，只输出 JSON。"
    prompt = rubric.get("judge_prompt") or ""
    if isinstance(prompt, str) and prompt.strip():
        header = header + "\n" + prompt.strip()
    return [
        {"role": "system", "content": header},
        {"role": "user", "content": "\n".join(lines)},
    ]


# ---------------------------------------------------------------------------
# Judge 解析与契约校验
# ---------------------------------------------------------------------------

def extract_first_json_object(text: str) -> str | None:
    """从任意文本中提取第一个完整 JSON 对象（跳过字符串/转义）。"""
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]
    return None


def parse_judge_output(raw: str, dimensions: list[dict]) -> dict[str, Any]:
    """严格解析裁判输出；契约不合法抛 JudgeError（不返回部分分数）。"""
    data: Any = None
    if isinstance(raw, str):
        stripped = raw.strip()
        for candidate in (stripped, extract_first_json_object(stripped)):
            if not candidate:
                continue
            try:
                data = json.loads(candidate)
                break
            except (TypeError, ValueError):
                data = None
    if not isinstance(data, dict):
        raise JudgeError("裁判解析失败：输出不是合法 JSON 对象")

    enabled = {dim["key"]: dim for dim in dimensions if dim.get("enabled")}
    scores = data.get("scores")
    if not isinstance(scores, list):
        raise JudgeError("裁判解析失败：缺少 scores 数组")

    parsed: list[dict[str, Any]] = []
    seen: list[str] = []
    for item in scores:
        if not isinstance(item, dict):
            raise JudgeError("裁判解析失败：scores 元素不是对象")
        key = item.get("key")
        if key not in enabled:
            raise JudgeError("裁判解析失败：未知维度 %s" % _truncate(key, 40))
        if key in seen:
            raise JudgeError("裁判解析失败：维度 %s 重复" % key)
        score = item.get("score")
        if isinstance(score, bool) or not isinstance(score, int) or not 1 <= score <= 5:
            raise JudgeError("裁判解析失败：维度 %s 分数不是 1–5 整数" % key)
        reason = item.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise JudgeError("裁判解析失败：维度 %s 理由为空" % key)
        seen.append(key)
        parsed.append({"key": key, "score": score, "reason": reason.strip()[:500]})

    missing = [key for key in enabled if key not in seen]
    if missing:
        raise JudgeError("裁判解析失败：缺少维度 %s" % ",".join(missing))

    tags = data.get("tags")
    if not isinstance(tags, list):
        raise JudgeError("裁判解析失败：缺少 tags 数组")
    unique_tags: list[str] = []
    for tag in tags:
        if not isinstance(tag, str) or tag not in LEGAL_TAGS:
            raise JudgeError("裁判解析失败：非法标签 %s" % _truncate(tag, 20))
        if tag not in unique_tags:
            unique_tags.append(tag)
    return {"scores": parsed, "tags": unique_tags}


def weighted_score(scores: list[dict], dimensions: list[dict]) -> float:
    weights = {dim["key"]: float(dim["weight"]) for dim in dimensions if dim.get("enabled")}
    denominator = sum(weights.values())
    if denominator <= 0:
        raise JudgeError("裁判解析失败：启用维度权重无效")
    numerator = 0.0
    for item in scores:
        weight = weights.get(item["key"])
        if weight is None:
            raise JudgeError("裁判解析失败：未知维度 %s" % item["key"])
        numerator += item["score"] * weight
    return round_half_up(numerator / denominator, 2)


# ---------------------------------------------------------------------------
# Judge 调用（最多 2 次调用：模型调用失败与解析/契约失败共享上限）
# ---------------------------------------------------------------------------

def judge_sample(
    chat_caller: Callable[[list[dict], float], str],
    rubric: dict,
    sample: dict,
    output: str,
    timeout_seconds: float,
    *,
    max_attempts: int = 2,
) -> dict[str, Any]:
    dimensions = enabled_dimensions(rubric)
    if not dimensions:
        raise JudgeError("裁判解析失败：Rubric 无启用维度")
    messages = build_judge_messages(rubric, sample, output)
    last_reason = "未知错误"
    for attempt in range(max_attempts):
        try:
            raw = chat_caller(messages, timeout_seconds)
        except llm.LLMError as exc:
            last_reason = "裁判调用失败：" + _truncate(exc)
            continue
        except Exception as exc:  # noqa: BLE001 - 统一转可读失败
            last_reason = "裁判调用失败：" + _truncate(exc)
            continue
        try:
            parsed = parse_judge_output(raw, dimensions)
            score = weighted_score(parsed["scores"], dimensions)
            return {
                "scores": parsed["scores"],
                "tags": parsed["tags"],
                "weighted_score": score,
                "attempts": attempt + 1,
            }
        except JudgeError as exc:
            last_reason = str(exc)
            continue
    if last_reason.startswith(("裁判解析失败", "裁判调用失败")):
        raise JudgeError(last_reason)
    raise JudgeError("裁判解析失败：" + last_reason)
