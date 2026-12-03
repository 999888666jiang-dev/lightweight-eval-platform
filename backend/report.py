"""Markdown 评测报告（T-13 / R-09）。

六段固定结构：概览、运行参数、五项指标、对比与推荐、Top 5 BadCase、复现命令；
数值与运行详情/对比一致（2 位小数），报告只在内存生成、不落盘长期文件。
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from urllib.parse import quote
from typing import Any

from backend import db, metrics


class ReportError(Exception):
    """报告生成失败（app 层映射为 422 E-46）。"""


FIXED_SECTIONS = (
    "## 1. 概览",
    "## 2. 运行参数",
    "## 3. 五项指标",
    "## 4. 版本对比与推荐",
    "## 5. Top 5 BadCase",
    "## 6. 复现命令",
)


def _fmt(value: Any) -> str:
    if isinstance(value, bool) or value is None:
        return "—"
    if isinstance(value, (int, float)):
        return "%.2f" % float(value)
    return str(value)


def _cell(value: Any) -> str:
    text = str(value).replace("\r", " ").replace("\n", " ").replace("|", "\\|")
    return text


def _truncate(value: Any, limit: int = 120) -> str:
    text = "" if value is None else str(value)
    text = text.replace("\r", " ").replace("\n", " ")
    return text if len(text) <= limit else text[:limit] + "…"


def _clean_name(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", name or "").strip("._")
    return cleaned[:40] or "dataset"


def build_filename(run: dict) -> str:
    dataset_name = _clean_name(run["dataset_name"])
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return "report-%s-run-%d-%s.md" % (dataset_name, int(run["id"]), stamp)


def content_disposition(filename: str) -> str:
    fallback = "report.md"
    encoded = quote(filename, safe="")
    return 'attachment; filename="%s"; filename*=UTF-8\'\'%s' % (fallback, encoded)


def _rank_key(item: dict[str, Any]) -> tuple:
    metrics = item["metrics"]
    return (
        -(metrics["composite_score"] if metrics else -1),
        -(metrics["task_completion_rate"] if metrics else -1),
        -(metrics["quality_score"] if metrics else -1),
        item["target"]["label"],
        int(item["target"]["id"]),
    )


def _repro_commands(run: dict, targets: list[dict]) -> str:
    snapshot = json.loads(run["snapshot"])
    rule_config = json.loads(run["rule_config"])
    body = {
        "dataset_id": run["dataset_id"],
        "rubric_id": run["rubric_id"],
        "target_ids": [int(target["target_id"]) for target in targets],
        "concurrency": run["concurrency"],
        "timeout_seconds": run["timeout_seconds"],
        "retry_count": run["retry_count"],
        "rule_config": rule_config,
    }
    payload = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
    return "\n".join(
        [
            "```text",
            "# 将 <port> 替换为实际服务端口（本机默认 127.0.0.1:<port>）",
            "curl -X POST http://127.0.0.1:<port>/api/runs -H \"Content-Type: application/json\" -d '%s'" % payload,
            "curl http://127.0.0.1:<port>/api/runs/<new_run_id>/progress",
            "curl -X POST http://127.0.0.1:<port>/api/runs/<new_run_id>/report",
            "```",
        ]
    )


def build_report(db_path, run_id: int) -> tuple[str, str]:
    run = db.get_run(db_path, run_id)
    if run is None:
        raise ReportError("not_found")
    if run["status"] != "succeeded":
        raise ReportError("not_finished")

    # 自愈：状态已 succeeded 但指标可能尚未落库（worker 聚合与状态切换之间的窗口），
    # 报告入口同步聚合（幂等），避免刚完成即生成报告得到误导性 422。
    try:
        metrics.ensure_run_metrics(db_path, run_id)
    except Exception as exc:  # noqa: BLE001 - 转可读错误，不再静默
        raise ReportError("metrics_unavailable") from exc
    # 同一窗口下的 BadCase 沉淀也补齐（幂等）；失败不阻塞报告主体。
    try:
        db.sink_badcases_for_run(db_path, run_id)
    except Exception:  # noqa: BLE001
        pass

    targets = db.get_run_targets(db_path, run_id)
    items: list[dict[str, Any]] = []
    for target in targets:
        metrics_data = json.loads(target["metrics"]) if target["metrics"] else None
        if metrics_data is not None:
            items.append({"target": target, "metrics": metrics_data})
    if not items or len(items) != len(targets):
        raise ReportError("metrics_unavailable")

    recommended = min(items, key=_rank_key)
    badcases = db.top_badcases_for_run(db_path, run_id, 5)
    snapshot = json.loads(run["snapshot"])
    rule_config = json.loads(run["rule_config"])

    lines: list[str] = []
    lines.append("# 评测报告：%s / run %d" % (run["dataset_name"], int(run["id"])))
    lines.append("")
    lines.append("## 1. 概览")
    lines.append("")
    lines.append("- 数据集：%s" % run["dataset_name"])
    lines.append("- Rubric：%s" % run["rubric_name"])
    lines.append("- 运行 ID：%d" % int(run["id"]))
    lines.append("- 状态：succeeded（已完成）")
    lines.append("- 版本数：%d；样本数：%d" % (len(items), int(run["total"]) // max(1, len(items))))
    lines.append("- 数据集样本数：%d" % len(snapshot["dataset"]["samples"]))
    lines.append("- 开始时间：%s" % (run["started_at"] or "—"))
    lines.append("- 结束时间：%s" % (run["finished_at"] or "—"))
    lines.append("")

    lines.append("## 2. 运行参数")
    lines.append("")
    lines.append("| 参数 | 值 |")
    lines.append("|---|---|")
    lines.append("| 数据集 | %s（ID %d） |" % (_cell(run["dataset_name"]), int(run["dataset_id"])))
    lines.append("| Rubric | %s（ID %d） |" % (_cell(run["rubric_name"]), int(run["rubric_id"])))
    for item in items:
        target = item["target"]
        target_snapshot = json.loads(target["snapshot"])
        lines.append(
            "| 版本 %s | %s / %s / %s |"
            % (
                _cell(target["label"]),
                _cell(target_snapshot.get("provider", "")),
                _cell(target_snapshot.get("base_url", "")),
                _cell(target_snapshot.get("model", "")),
            )
        )
    lines.append(
        "| 并发 / 超时 / 重试 | %s / %ss / %s |"
        % (run["concurrency"], run["timeout_seconds"], run["retry_count"])
    )
    lines.append("| 规则检查配置 | `%s` |" % _cell(json.dumps(rule_config, ensure_ascii=False)))
    lines.append("")

    lines.append("## 3. 五项指标")
    lines.append("")
    lines.append(
        "| 版本 | 样本数 | 有效 | 失败 | 失败率 | 指令跟随 | 任务完成 | 幻觉 | 合规 | 质量均分 | 综合分 |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for item in items:
        metric_values = item["metrics"]
        lines.append(
            "| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |"
            % (
                _cell(item["target"]["label"]),
                metric_values["n_total"],
                metric_values["n_valid"],
                metric_values["n_failed"],
                _fmt(metric_values["failure_rate"]),
                _fmt(metric_values["instruction_following_rate"]),
                _fmt(metric_values["task_completion_rate"]),
                _fmt(metric_values["hallucination_rate"]),
                _fmt(metric_values["compliance_rate"]),
                _fmt(metric_values["quality_score"]),
                _fmt(metric_values["composite_score"]),
            )
        )
    lines.append("")

    lines.append("## 4. 版本对比与推荐")
    lines.append("")
    recommended_metrics = recommended["metrics"]
    lines.append(
        "推荐版本：**%s**（综合分 %s，任务完成率 %s，质量均分 %s）。"
        % (
            recommended["target"]["label"],
            _fmt(recommended_metrics["composite_score"]),
            _fmt(recommended_metrics["task_completion_rate"]),
            _fmt(recommended_metrics["quality_score"]),
        )
    )
    lines.append("")
    lines.append("排序规则：综合分 → 任务完成率 → 内容质量均分 → 版本标识字母序（R-08）。")
    if len(items) > 1:
        ordered = sorted(items, key=_rank_key)
        lines.append("")
        lines.append("| 排名 | 版本 | 综合分 | 任务完成率 | 质量均分 |")
        lines.append("|---|---|---|---|---|")
        for rank, item in enumerate(ordered, start=1):
            m = item["metrics"]
            lines.append(
                "| %d | %s | %s | %s | %s |"
                % (
                    rank,
                    _cell(item["target"]["label"]),
                    _fmt(m["composite_score"]),
                    _fmt(m["task_completion_rate"]),
                    _fmt(m["quality_score"]),
                )
            )
    else:
        lines.append("")
        lines.append("本次运行仅 1 个版本，无横向对比。")
    lines.append("")

    lines.append("## 5. Top 5 BadCase")
    lines.append("")
    if badcases:
        lines.append("| # | 版本 | 输入（摘要） | 加权分 | 标签 |")
        lines.append("|---|---|---|---|---|")
        for index, badcase in enumerate(badcases, start=1):
            try:
                tags = json.loads(badcase["tags"]) if badcase["tags"] else []
            except (TypeError, ValueError):
                tags = []
            lines.append(
                "| %d | %s | %s | %s | %s |"
                % (
                    index,
                    _cell(badcase["target_label"]),
                    _cell(_truncate(badcase["input"])),
                    _fmt(badcase["weighted_score"]),
                    _cell("、".join(tags) if tags else "—"),
                )
            )
    else:
        lines.append("本次运行没有沉淀 BadCase。")
    lines.append("")

    lines.append("## 6. 复现命令")
    lines.append("")
    lines.append(_repro_commands(run, targets))
    lines.append("")

    return build_filename(run), "\n".join(lines)
