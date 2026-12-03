"""T-07 Rubric 测试：默认五维、CRUD、全量保存、校验文案、被引用删除 409。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend import db
from backend.app import (
    MSG_ANCHOR_INVALID,
    MSG_DIMENSION_NAME_EMPTY,
    MSG_DIMENSION_NAME_EXISTS,
    MSG_DIMENSION_NAME_LENGTH,
    MSG_RUBRIC_NAME_EMPTY,
    MSG_RUBRIC_NAME_EXISTS,
    MSG_RUBRIC_NAME_LENGTH,
    MSG_RUBRIC_NO_ENABLED,
    MSG_RUBRIC_NOT_FOUND,
    MSG_RUBRIC_REFERENCED,
    MSG_WEIGHT_INVALID,
    create_app,
)

ANCHORS = {"1": "1 分", "2": "2 分", "3": "3 分", "4": "4 分", "5": "5 分"}


def _dim(name: str, weight: float = 50, *, enabled: bool = True, anchors=None) -> dict:
    return {
        "name": name,
        "description": "%s 维度" % name,
        "weight": weight,
        "anchors": anchors if anchors is not None else dict(ANCHORS),
        "enabled": enabled,
    }


def _payload(name: str = "自定义 Rubric", dims=None) -> dict:
    return {
        "name": name,
        "judge_prompt": "请按维度打分",
        "dimensions": [_dim("维度甲"), _dim("维度乙")] if dims is None else dims,
    }


def test_default_rubric_seeded(client):
    resp = client.get("/api/rubrics")
    assert resp.status_code == 200
    items = resp.json()["data"]["items"]
    default = [item for item in items if item["name"] == db.DEFAULT_RUBRIC_NAME]
    assert len(default) == 1
    assert default[0]["is_builtin"] is True
    assert default[0]["dimension_count"] == 5
    assert default[0]["enabled_dimension_count"] == 5

    detail = client.get(f"/api/rubrics/{default[0]['id']}").json()["data"]
    assert len(detail["dimensions"]) == 5
    assert sum(dim["weight"] for dim in detail["dimensions"]) == 100
    for dim in detail["dimensions"]:
        assert set(dim["anchors"]) == {"1", "2", "3", "4", "5"}
        assert all(dim["anchors"][key] for key in ("1", "2", "3", "4", "5"))
        assert dim["enabled"] is True


def test_default_rubric_not_duplicated(tmp_db: Path):
    create_app(db_path=tmp_db)
    create_app(db_path=tmp_db)
    app = create_app(db_path=tmp_db)
    with TestClient(app) as client:
        names = [item["name"] for item in client.get("/api/rubrics").json()["data"]["items"]]
    assert names.count(db.DEFAULT_RUBRIC_NAME) == 1


def test_create_and_get_rubric(client):
    resp = client.post("/api/rubrics", json=_payload("客服语气"))
    assert resp.status_code == 201
    created = resp.json()["data"]
    assert created["name"] == "客服语气"
    assert created["is_builtin"] is False
    assert len(created["dimensions"]) == 2
    assert created["dimensions"][0]["anchors"]["5"] == "5 分"

    detail = client.get(f"/api/rubrics/{created['id']}").json()["data"]
    assert detail == created

    listed = client.get("/api/rubrics").json()["data"]["items"]
    assert any(item["id"] == created["id"] and item["dimension_count"] == 2 for item in listed)


def test_rubric_validation_messages(client):
    assert client.post("/api/rubrics", json=_payload("   ")).json()["message"] == MSG_RUBRIC_NAME_EMPTY
    assert client.post("/api/rubrics", json=_payload("名" * 51)).json()["message"] == MSG_RUBRIC_NAME_LENGTH

    created = client.post("/api/rubrics", json=_payload("重名测试")).json()["data"]
    dup = client.post("/api/rubrics", json=_payload("重名测试"))
    assert dup.status_code == 409
    assert dup.json()["message"] == MSG_RUBRIC_NAME_EXISTS

    no_name = client.post("/api/rubrics", json=_payload("维度校验", [_dim("")]))
    assert no_name.status_code == 422
    assert no_name.json()["message"] == MSG_DIMENSION_NAME_EMPTY

    long_name = client.post("/api/rubrics", json=_payload("维度校验", [_dim("长" * 31)]))
    assert long_name.json()["message"] == MSG_DIMENSION_NAME_LENGTH

    bad_weight = client.post("/api/rubrics", json=_payload("权重校验", [_dim("甲", 0)]))
    assert bad_weight.json()["message"] == MSG_WEIGHT_INVALID

    missing_anchor = client.post(
        "/api/rubrics",
        json=_payload("锚点校验", [_dim("甲", 50, anchors={"1": "a", "2": "b"})]),
    )
    assert missing_anchor.json()["message"] == MSG_ANCHOR_INVALID

    all_disabled = client.post(
        "/api/rubrics",
        json=_payload("停用校验", [_dim("甲", enabled=False), _dim("乙", enabled=False)]),
    )
    assert all_disabled.json()["message"] == MSG_RUBRIC_NO_ENABLED

    duplicate_dim = client.post(
        "/api/rubrics", json=_payload("重名维度", [_dim("同名"), _dim("同名")])
    )
    assert duplicate_dim.status_code == 409
    assert duplicate_dim.json()["message"] == MSG_DIMENSION_NAME_EXISTS
    assert created["id"] > 0


def test_full_save_replaces_dimensions(client):
    created = client.post("/api/rubrics", json=_payload("全量保存")).json()["data"]
    payload = {
        "name": "全量保存（改）",
        "judge_prompt": "新的提示词",
        "dimensions": [
            _dim("新维度", 30, enabled=True),
            _dim("停用维度", 70, enabled=False),
        ],
    }
    resp = client.put(f"/api/rubrics/{created['id']}", json=payload)
    assert resp.status_code == 200
    saved = resp.json()["data"]
    assert saved["name"] == "全量保存（改）"
    assert saved["judge_prompt"] == "新的提示词"
    assert [dim["name"] for dim in saved["dimensions"]] == ["新维度", "停用维度"]
    assert saved["dimension_count"] == 2
    assert saved["enabled_dimension_count"] == 1
    assert saved["dimensions"][1]["enabled"] is False

    readback = client.get(f"/api/rubrics/{created['id']}").json()["data"]
    assert readback == saved


def test_delete_rubric_and_missing(client):
    created = client.post("/api/rubrics", json=_payload("待删除")).json()["data"]
    assert client.delete(f"/api/rubrics/{created['id']}").status_code == 200
    assert client.get(f"/api/rubrics/{created['id']}").status_code == 404
    assert client.delete(f"/api/rubrics/{created['id']}").status_code == 404
    assert client.put(f"/api/rubrics/{created['id']}", json=_payload("X")).status_code == 404
    assert client.get("/api/rubrics/999999").json()["message"] == MSG_RUBRIC_NOT_FOUND


def test_delete_referenced_rubric_409(client, tmp_db: Path):
    rubric = client.post("/api/rubrics", json=_payload("被引用 Rubric")).json()["data"]
    conn = db.connect(tmp_db)
    try:
        stamp = db.now_iso()
        cur = conn.execute(
            "INSERT INTO datasets (name, created_at, updated_at) VALUES ('引用数据集', ?, ?)",
            (stamp, stamp),
        )
        dataset_id = int(cur.lastrowid)
        conn.execute(
            """INSERT INTO runs
               (dataset_id, rubric_id, status, concurrency, timeout_seconds, retry_count,
                total, completed, failed, rule_config, snapshot, created_at)
               VALUES (?, ?, 'pending', 2, 60, 1, 1, 0, 0, '{}', '{}', ?)""",
            (dataset_id, rubric["id"], stamp),
        )
        conn.commit()
    finally:
        conn.close()

    resp = client.delete(f"/api/rubrics/{rubric['id']}")
    assert resp.status_code == 409
    assert resp.json()["message"] == MSG_RUBRIC_REFERENCED
    assert client.get(f"/api/rubrics/{rubric['id']}").status_code == 200


def test_rubric_dimensions_sorted_by_position(client):
    payload = _payload("排序校验", [_dim("第一"), _dim("第二"), _dim("第三")])
    created = client.post("/api/rubrics", json=payload).json()["data"]
    names = [dim["name"] for dim in created["dimensions"]]
    assert names == ["第一", "第二", "第三"]
    assert [dim["position"] for dim in created["dimensions"]] == [0, 1, 2]
