"""T-06 数据集测试：CRUD、重名/长度校验、被引用删除 409、分页、404。"""

from __future__ import annotations

from pathlib import Path

from backend import db
from backend.app import (
    MSG_DATASET_NAME_EMPTY,
    MSG_DATASET_NAME_EXISTS,
    MSG_DATASET_NAME_LENGTH,
    MSG_DATASET_NOT_FOUND,
    MSG_DATASET_REFERENCED,
    MSG_PAGINATION_INVALID,
)


def _create_dataset(client, name: str):
    return client.post("/api/datasets", json={"name": name})


def _insert_run_referencing(tmp_db: Path, dataset_id: int) -> None:
    """直接向 runs 表插入一条引用行，构造「被运行引用」状态（测试专用）。"""
    conn = db.connect(tmp_db)
    try:
        stamp = db.now_iso()
        cur = conn.execute(
            "INSERT INTO rubrics (name, judge_prompt, is_builtin, created_at, updated_at) VALUES (?, '', 0, ?, ?)",
            ("测试 Rubric", stamp, stamp),
        )
        rubric_id = int(cur.lastrowid)
        conn.execute(
            """INSERT INTO runs
               (dataset_id, rubric_id, status, concurrency, timeout_seconds, retry_count,
                total, completed, failed, rule_config, snapshot, created_at)
               VALUES (?, ?, 'pending', 2, 60, 1, 1, 0, 0, '{}', '{}', ?)""",
            (dataset_id, rubric_id, stamp),
        )
        conn.commit()
    finally:
        conn.close()


def test_list_datasets_empty(client):
    resp = client.get("/api/datasets")
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 0
    assert body["data"] == {"items": [], "total": 0, "page": 1, "page_size": 20}


def test_create_get_dataset(client):
    resp = _create_dataset(client, "客服意图")
    assert resp.status_code == 201
    data = resp.json()["data"]
    assert data["name"] == "客服意图"
    assert data["sample_count"] == 0
    assert data["id"] > 0

    got = client.get(f"/api/datasets/{data['id']}")
    assert got.status_code == 200
    assert got.json()["data"] == data


def test_create_duplicate_409(client):
    assert _create_dataset(client, "回归集").status_code == 201
    resp = _create_dataset(client, "回归集")
    assert resp.status_code == 409
    assert resp.json()["code"] == 409
    assert resp.json()["message"] == MSG_DATASET_NAME_EXISTS
    assert resp.json()["data"] is None


def test_name_validation_422(client):
    empty = _create_dataset(client, "   ")
    assert empty.status_code == 422
    assert empty.json()["message"] == MSG_DATASET_NAME_EMPTY

    long_name = _create_dataset(client, "名" * 51)
    assert long_name.status_code == 422
    assert long_name.json()["message"] == MSG_DATASET_NAME_LENGTH

    ok = _create_dataset(client, "名" * 50)
    assert ok.status_code == 201


def test_rename_dataset_and_conflict(client):
    first = _create_dataset(client, "A 集").json()["data"]
    second = _create_dataset(client, "B 集").json()["data"]

    resp = client.patch(f"/api/datasets/{second['id']}", json={"name": "C 集"})
    assert resp.status_code == 200
    assert resp.json()["data"]["name"] == "C 集"

    conflict = client.patch(f"/api/datasets/{second['id']}", json={"name": "A 集"})
    assert conflict.status_code == 409
    assert conflict.json()["message"] == MSG_DATASET_NAME_EXISTS

    missing = client.patch("/api/datasets/999999", json={"name": "X"})
    assert missing.status_code == 404
    assert missing.json()["message"] == MSG_DATASET_NOT_FOUND


def test_delete_dataset_and_missing(client):
    dataset = _create_dataset(client, "待删除").json()["data"]
    resp = client.delete(f"/api/datasets/{dataset['id']}")
    assert resp.status_code == 200
    assert resp.json()["data"] is None
    assert client.get(f"/api/datasets/{dataset['id']}").status_code == 404
    assert client.delete("/api/datasets/999999").status_code == 404


def test_delete_referenced_dataset_409(client, tmp_db: Path):
    dataset = _create_dataset(client, "被引用集").json()["data"]
    _insert_run_referencing(tmp_db, dataset["id"])

    resp = client.delete(f"/api/datasets/{dataset['id']}")
    assert resp.status_code == 409
    assert resp.json()["message"] == MSG_DATASET_REFERENCED
    assert resp.json()["data"] is None
    # 原数据仍在
    assert client.get(f"/api/datasets/{dataset['id']}").status_code == 200


def test_list_pagination_and_keyword(client):
    for name in ("分页一", "分页二", "分页三"):
        assert _create_dataset(client, name).status_code == 201

    page1 = client.get("/api/datasets?page=1&page_size=2").json()["data"]
    assert page1["total"] == 3
    assert len(page1["items"]) == 2
    page2 = client.get("/api/datasets?page=2&page_size=2").json()["data"]
    assert len(page2["items"]) == 1

    searched = client.get("/api/datasets?keyword=分页二").json()["data"]
    assert searched["total"] == 1
    assert searched["items"][0]["name"] == "分页二"

    for query in ("page=0", "page_size=0", "page_size=101"):
        resp = client.get(f"/api/datasets?{query}")
        assert resp.status_code == 422
        assert resp.json()["message"] == MSG_PAGINATION_INVALID


def test_delete_dataset_with_samples_succeeds(client):
    dataset = _create_dataset(client, "带样本删除").json()["data"]
    client.post(f"/api/datasets/{dataset['id']}/samples", json={"input": "样本一"})
    client.post(f"/api/datasets/{dataset['id']}/samples", json={"input": "样本二"})
    resp = client.delete(f"/api/datasets/{dataset['id']}")
    assert resp.status_code == 200
    assert client.get(f"/api/datasets/{dataset['id']}").status_code == 404


def test_dataset_sample_count_reflects_samples(client):
    dataset = _create_dataset(client, "带样本").json()["data"]
    client.post(
        f"/api/datasets/{dataset['id']}/samples",
        json={"input": "第一条"},
    )
    client.post(
        f"/api/datasets/{dataset['id']}/samples",
        json={"input": "第二条"},
    )
    got = client.get(f"/api/datasets/{dataset['id']}").json()["data"]
    assert got["sample_count"] == 2
