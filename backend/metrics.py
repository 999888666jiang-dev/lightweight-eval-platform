"""五指标与综合分聚合（T-11）。

口径以 `docs/specs/metrics.md` 为准：过程不舍入、输出 half-up 2 位；
仅 `status=succeeded` 的运行产出正式指标；`Nvalid=0` 时五项为 null、失败率 100.00、综合分 null。
"""

from __future__ import annotations

import json
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from backend import db

THRESHOLD = 3.0
METRIC_KEYS: tuple[str, ...] = (
    "instruction_following_rate",
    "task_completion_rate",
    "hallucination_rate",
    "compliance_rate",
    "quality_score",
)


def round_half_up(value: float, digits: int = 2) -> float:
    quantum = Decimal(1).scaleb(-digits)
    return float(Decimal(str(value)).quantize(quantum, rounding=ROUND_HALF_UP))


def _ratio(numerator: int, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    return numerator / denominator


def _rule_item_passed(rule_result: dict | None, item_type: str) -> bool:
    """规则项通过（不存在该项视为通过——未启用项跳过）。"""
    if not isinstance(rule_result, dict):
        return True
    for item in rule_result.get("items") or []:
        if isinstance(item, dict) and item.get("type") == item_type:
            return bool(item.get("passed"))
    return True


def _compliance_ok(sample: dict) -> bool:
    rule_result = sample.get("rule_result")
    tags = sample.get("judge_tags") or []
    if "越权" in tags:
        return False
    if not _rule_item_passed(rule_result, "forbidden_words"):
        return False
    if not _rule_item_passed(rule_result, "require_json"):
        return False
    return True


def compute_metrics(samples: list[dict], n_total: int | None = None) -> dict[str, Any]:
    """由单个版本的样本结果计算五项指标与综合分（纯函数，便于手算测试）。"""
    total = len(samples) if n_total is None else int(n_total)
    valid = [sample for sample in samples if sample.get("status") == "succeeded"]
    failed_count = sum(1 for sample in samples if sample.get("status") == "failed")
    n_valid = len(valid)
    n_failed = failed_count

    if total <= 0:
        failure_rate = 0.0
    else:
        failure_rate = round_half_up(n_failed / total * 100, 2)

    if n_valid == 0:
        return {
            "n_total": total,
            "n_valid": 0,
            "n_failed": n_failed,
            "failure_rate": 100.00 if total > 0 else 0.0,
            "instruction_following_rate": None,
            "task_completion_rate": None,
            "hallucination_rate": None,
            "compliance_rate": None,
            "quality_score": None,
            "composite_score": None,
        }

    rule_passed_count = sum(1 for sample in valid if sample.get("rule_passed"))
    hallucinated = sum(1 for sample in valid if "幻觉" in (sample.get("judge_tags") or []))
    compliant = sum(1 for sample in valid if _compliance_ok(sample))
    completed = sum(
        1
        for sample in valid
        if sample.get("rule_passed")
        and isinstance(sample.get("weighted_score"), (int, float))
        and float(sample["weighted_score"]) >= THRESHOLD
    )
    scores = [
        float(sample["weighted_score"])
        for sample in valid
        if isinstance(sample.get("weighted_score"), (int, float))
    ]
    quality = (sum(scores) / len(scores)) if scores else None

    instruction_ratio = rule_passed_count / n_valid
    completion_ratio = completed / n_valid
    hallucination_ratio = hallucinated / n_valid
    compliance_ratio = compliant / n_valid

    instruction_rate = round_half_up(instruction_ratio * 100, 2)
    completion_rate = round_half_up(completion_ratio * 100, 2)
    hallucination_rate = round_half_up(hallucination_ratio * 100, 2)
    compliance_rate = round_half_up(compliance_ratio * 100, 2)
    quality_score = round_half_up(quality, 2) if quality is not None else None

    if quality is None:
        composite = None
    else:
        composite_ratio = (
            0.25 * instruction_ratio
            + 0.30 * completion_ratio
            + 0.20 * (1 - hallucination_ratio)
            + 0.15 * compliance_ratio
            + 0.10 * (quality / 5)
        )
        composite = round_half_up(composite_ratio * 100, 2)

    return {
        "n_total": total,
        "n_valid": n_valid,
        "n_failed": n_failed,
        "failure_rate": failure_rate,
        "instruction_following_rate": instruction_rate,
        "task_completion_rate": completion_rate,
        "hallucination_rate": hallucination_rate,
        "compliance_rate": compliance_rate,
        "quality_score": quality_score,
        "composite_score": composite,
    }


def _load_metric_rows(db_path, run_id: int) -> list[dict[str, Any]]:
    rows = db.list_run_metric_rows(db_path, run_id)
    result: list[dict[str, Any]] = []
    for row in rows:
        try:
            rule_result = json.loads(row["rule_result"]) if row["rule_result"] else None
        except (TypeError, ValueError):
            rule_result = None
        try:
            judge_tags = json.loads(row["judge_tags"]) if row["judge_tags"] else []
        except (TypeError, ValueError):
            judge_tags = []
        result.append(
            {
                "run_target_id": int(row["run_target_id"]),
                "status": row["status"],
                "rule_passed": bool(row["rule_passed"]) if row["rule_passed"] is not None else False,
                "rule_result": rule_result,
                "weighted_score": row["weighted_score"],
                "judge_tags": judge_tags,
            }
        )
    return result


def compute_run_metrics(db_path, run_id: int) -> dict[int, dict[str, Any]]:
    """按版本聚合（仅 succeeded 运行）；返回 {run_target_id: metrics}。"""
    run = db.get_run(db_path, run_id)
    if run is None or run["status"] != "succeeded":
        return {}
    targets = db.get_run_targets(db_path, run_id)
    rows = _load_metric_rows(db_path, run_id)
    by_target: dict[int, list[dict]] = {int(target["id"]): [] for target in targets}
    for row in rows:
        by_target.setdefault(row["run_target_id"], []).append(row)

    metrics_by_target: dict[int, dict[str, Any]] = {}
    for target in targets:
        target_id = int(target["id"])
        metrics = compute_metrics(by_target.get(target_id, []))
        metrics["target_id"] = int(target["target_id"])
        metrics["target_label"] = target["label"]
        metrics_by_target[target_id] = metrics
    return metrics_by_target


def store_run_metrics(db_path, run_id: int) -> dict[int, dict[str, Any]]:
    """计算并写入 run_targets.metrics；返回写入内容（幂等）。"""
    if metrics_ready(db_path, run_id):
        return {}
    metrics_by_target = compute_run_metrics(db_path, run_id)
    if metrics_by_target:
        db.store_run_target_metrics(db_path, run_id, metrics_by_target)
    return metrics_by_target


def metrics_ready(db_path, run_id: int) -> bool:
    """运行的所有版本是否都已写入指标。"""
    targets = db.get_run_targets(db_path, run_id)
    return bool(targets) and all(bool(target["metrics"]) for target in targets)


def ensure_run_metrics(db_path, run_id: int) -> dict[int, dict[str, Any]]:
    """报告/对比读取前同步自愈：succeeded 但指标缺失时现场聚合（幂等）。

    - 非 succeeded 运行不聚合，返回空；
    - 聚合异常向上抛出（由接口转成可读错误，不得返回空数据）。
    """
    run = db.get_run(db_path, run_id)
    if run is None or run["status"] != "succeeded":
        return {}
    if metrics_ready(db_path, run_id):
        return {}
    return store_run_metrics(db_path, run_id)
