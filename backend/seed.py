"""T-15 示例资产导入（seed）。

从 `docs/examples/` 读取演示资产并幂等写入：
- 数据集「示例-中文指令」（≥20 条；已存在则复用，空数据集时补齐样本）；
- Rubric「默认五维」（已存在则复用，不存在则按 demo_rubric.json 创建）；
- 示例评测版本（按 provider/base_url/model/system_prompt/temperature 去重，只补缺失）。
文件缺失/损坏抛 SeedError（接口映射 422，不返回 500 堆栈）。
"""

from __future__ import annotations

import json
from pathlib import Path

from backend import db

PROJECT_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES_DIR = PROJECT_ROOT / "docs" / "examples"

DATASET_NAME = "示例-中文指令"
RUBRIC_NAME = "默认五维"
SEED_FILES = ("demo_dataset.json", "demo_rubric.json", "demo_targets.json")


class SeedError(Exception):
    """示例资产缺失/格式错误；message 可直接返回给前端。"""


def _read_json(name: str) -> object:
    path = EXAMPLES_DIR / name
    if not path.is_file():
        raise SeedError("示例数据文件缺失：%s" % name)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SeedError("示例数据文件格式错误：%s" % name) from exc


def _validate_dataset(document: object) -> list[dict]:
    if not isinstance(document, dict):
        raise SeedError("示例数据文件格式错误：demo_dataset.json")
    samples = document.get("samples")
    if not isinstance(samples, list) or len(samples) < 20:
        raise SeedError("示例数据集样本不足 20 条：demo_dataset.json")
    normalized: list[dict] = []
    for item in samples:
        if not isinstance(item, dict) or not isinstance(item.get("input"), str) or not item["input"].strip():
            raise SeedError("示例数据文件格式错误：demo_dataset.json")
        metadata = item.get("metadata")
        normalized.append(
            {
                "input": item["input"].strip(),
                "reference": item.get("reference", "") if isinstance(item.get("reference", ""), str) else "",
                "metadata": metadata if isinstance(metadata, dict) else {},
            }
        )
    return normalized


def _validate_rubric(document: object) -> dict:
    if not isinstance(document, dict):
        raise SeedError("示例数据文件格式错误：demo_rubric.json")
    dimensions = document.get("dimensions")
    if not isinstance(dimensions, list) or len(dimensions) < 1:
        raise SeedError("示例数据文件格式错误：demo_rubric.json")
    total = 0.0
    for dimension in dimensions:
        if not isinstance(dimension, dict):
            raise SeedError("示例数据文件格式错误：demo_rubric.json")
        anchors = dimension.get("anchors")
        if not isinstance(anchors, dict) or any(point not in anchors for point in ("1", "2", "3", "4", "5")):
            raise SeedError("示例数据文件格式错误：demo_rubric.json")
        try:
            total += float(dimension.get("weight", 0))
        except (TypeError, ValueError):
            raise SeedError("示例数据文件格式错误：demo_rubric.json") from None
    if abs(total - 100.0) > 1e-6:
        raise SeedError("示例 Rubric 权重合计必须为 100：demo_rubric.json")
    return document


def _validate_targets(document: object) -> list[dict]:
    if not isinstance(document, list) or not document:
        raise SeedError("示例数据文件格式错误：demo_targets.json")
    normalized: list[dict] = []
    for item in document:
        if not isinstance(item, dict):
            raise SeedError("示例数据文件格式错误：demo_targets.json")
        for key in ("provider", "base_url", "model", "system_prompt"):
            if not isinstance(item.get(key), str) or not item[key].strip():
                raise SeedError("示例数据文件格式错误：demo_targets.json")
        normalized.append(
            {
                "provider": item["provider"],
                "base_url": item["base_url"],
                "model": item["model"],
                "system_prompt": item["system_prompt"],
                "temperature": float(item.get("temperature", 0.7)),
                "max_tokens": item.get("max_tokens"),
            }
        )
    return normalized


def _find_dataset(db_path, name: str):
    rows, _total = db.list_datasets(db_path, name, 1, 100)
    for row in rows:
        if row["name"] == name:
            return row
    return None


def _find_targets(db_path, configs: list[dict]) -> dict[int, dict]:
    existing = db.list_targets(db_path)
    matched: dict[int, dict] = {}
    for index, config in enumerate(configs):
        for row in existing:
            if (
                row["provider"] == config["provider"]
                and row["base_url"] == config["base_url"]
                and row["model"] == config["model"]
                and row["system_prompt"] == config["system_prompt"]
                and abs(float(row["temperature"]) - config["temperature"]) < 1e-9
            ):
                matched[index] = {"id": row["id"], "label": row["label"], "created": False}
                break
    return matched


def seed_examples(db_path) -> dict:
    """幂等导入示例资产；返回摘要（already=True 表示本次无新增）。"""
    samples = _validate_dataset(_read_json("demo_dataset.json"))
    rubric_document = _validate_rubric(_read_json("demo_rubric.json"))
    target_configs = _validate_targets(_read_json("demo_targets.json"))

    created = {"datasets": 0, "samples": 0, "rubrics": 0, "targets": 0}

    dataset = _find_dataset(db_path, DATASET_NAME)
    if dataset is None:
        dataset = db.create_dataset(db_path, DATASET_NAME)
        created["datasets"] += 1
        items = [
            (sample["input"], sample["reference"], json.dumps(sample["metadata"], ensure_ascii=False))
            for sample in samples
        ]
        created["samples"] += db.import_samples(db_path, dataset["id"], items)
        dataset = _find_dataset(db_path, DATASET_NAME)
    elif db.count_samples(db_path, dataset["id"]) == 0:
        items = [
            (sample["input"], sample["reference"], json.dumps(sample["metadata"], ensure_ascii=False))
            for sample in samples
        ]
        created["samples"] += db.import_samples(db_path, dataset["id"], items)
        dataset = _find_dataset(db_path, DATASET_NAME)

    rubric = next((row for row in db.list_rubrics(db_path) if row["name"] == RUBRIC_NAME), None)
    if rubric is None:
        rubric_id = db.create_rubric(
            db_path,
            RUBRIC_NAME,
            rubric_document.get("judge_prompt", ""),
            rubric_document["dimensions"],
        )
        created["rubrics"] += 1
        rubric = next(row for row in db.list_rubrics(db_path) if row["id"] == rubric_id)

    matched = _find_targets(db_path, target_configs)
    target_summaries: list[dict] = []
    for index, config in enumerate(target_configs):
        if index in matched:
            target_summaries.append(matched[index])
            continue
        row = db.create_target(db_path, config)
        created["targets"] += 1
        target_summaries.append({"id": row["id"], "label": row["label"], "created": True})

    sample_count = db.count_samples(db_path, dataset["id"])
    already = not any(created.values())
    return {
        "already": already,
        "dataset": {
            "id": dataset["id"],
            "name": dataset["name"],
            "sample_count": sample_count,
            "created": created["datasets"] > 0 or created["samples"] > 0,
        },
        "rubric": {"id": rubric["id"], "name": rubric["name"], "created": created["rubrics"] > 0},
        "targets": target_summaries,
        "created": created,
        "counts": {
            "samples": sample_count,
            "targets": len(db.list_targets(db_path)),
            "rubrics": len(db.list_rubrics(db_path)),
        },
    }
