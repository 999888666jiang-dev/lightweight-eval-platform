"""pytest 公共 fixture（T-04）：临时库 + 应用工厂 + TestClient。"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app import create_app  # noqa: E402

JUDGE_MARK = "评测裁判"


def is_judge_messages(messages: list[dict]) -> bool:
    """测试替身用：判断本次调用是否为裁判调用（系统提示词包含「评测裁判」）。"""
    for message in messages:
        if isinstance(message, dict) and JUDGE_MARK in str(message.get("content", "")):
            return True
    return False


def judge_json_for_messages(messages: list[dict], score: int = 4, tags: list[str] | None = None) -> str:
    """按提示词中的 dim-<id> 生成本次裁判调用的合法 JSON（测试替身）。"""
    keys: list[str] = []
    for message in messages:
        for match in re.findall(r"dim-\d+", str(message.get("content", ""))):
            if match not in keys:
                keys.append(match)
    payload = {
        "scores": [{"key": key, "score": score, "reason": "测试裁判理由"} for key in keys],
        "tags": list(tags or []),
    }
    return json.dumps(payload, ensure_ascii=False)


@pytest.fixture()
def tmp_db(tmp_path: Path) -> Path:
    """临时目录下的数据库路径；pytest 结束自动清理，不写 data/。"""
    return tmp_path / "test_app.db"


@pytest.fixture()
def app(tmp_db: Path):
    return create_app(db_path=tmp_db)


@pytest.fixture()
def client(app):
    with TestClient(app) as test_client:
        yield test_client
