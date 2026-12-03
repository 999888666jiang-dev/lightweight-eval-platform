"""T-06 样本测试：CRUD、校验文案、批量导入事务回滚、数量上限、分页。"""

from __future__ import annotations

from pathlib import Path

from backend import db
from backend.app import (
    MSG_DATASET_NOT_FOUND,
    MSG_DATASET_SAMPLE_LIMIT,
    MSG_IMPORT_LIMIT,
    MSG_IMPORT_NOT_ARRAY,
    MSG_METADATA_OBJECT,
    MSG_PAGINATION_INVALID,
    MSG_REFERENCE_LENGTH,
    MSG_SAMPLE_INPUT_EMPTY,
    MSG_SAMPLE_INPUT_LENGTH,
    MSG_SAMPLE_NOT_FOUND,
)


def _dataset(client, name: str = "样本集") -> int:
    resp = client.post("/api/datasets", json={"name": name})
    assert resp.status_code == 201
    return int(resp.json()["data"]["id"])


def test_create_list_update_delete_sample(client):
    dataset_id = _dataset(client)

    created = client.post(
        f"/api/datasets/{dataset_id}/samples",
        json={"input": "  请解释评测集  ", "reference": "参考答案", "metadata": {"source": "demo"}},
    )
    assert created.status_code == 201
    sample = created.json()["data"]
    assert sample["input"] == "请解释评测集"
    assert sample["reference"] == "参考答案"
    assert sample["metadata"] == {"source": "demo"}
    assert sample["position"] == 0

    listed = client.get(f"/api/datasets/{dataset_id}/samples").json()["data"]
    assert listed["total"] == 1
    assert listed["items"][0]["id"] == sample["id"]

    updated = client.patch(f"/api/samples/{sample['id']}", json={"input": "改后的问题"})
    assert updated.status_code == 200
    assert updated.json()["data"]["input"] == "改后的问题"
    assert updated.json()["data"]["reference"] == "参考答案"

    deleted = client.delete(f"/api/samples/{sample['id']}")
    assert deleted.status_code == 200
    assert deleted.json()["data"] is None
    assert client.get(f"/api/datasets/{dataset_id}/samples").json()["data"]["total"] == 0


def test_missing_parent_and_sample_404(client):
    assert client.get("/api/datasets/999999/samples").status_code == 404
    assert (
        client.get("/api/datasets/999999/samples").json()["message"] == MSG_DATASET_NOT_FOUND
    )
    assert (
        client.post("/api/datasets/999999/samples", json={"input": "x"}).status_code == 404
    )
    assert client.patch("/api/samples/999999", json={"input": "x"}).status_code == 404
    assert client.patch("/api/samples/999999", json={"input": "x"}).json()["message"] == MSG_SAMPLE_NOT_FOUND
    assert client.delete("/api/samples/999999").status_code == 404


def test_sample_validation_messages(client):
    dataset_id = _dataset(client, "校验集")

    empty_input = client.post(f"/api/datasets/{dataset_id}/samples", json={"input": "   "})
    assert empty_input.status_code == 422
    assert empty_input.json()["message"] == MSG_SAMPLE_INPUT_EMPTY

    long_input = client.post(
        f"/api/datasets/{dataset_id}/samples", json={"input": "字" * 10001}
    )
    assert long_input.status_code == 422
    assert long_input.json()["message"] == MSG_SAMPLE_INPUT_LENGTH

    long_reference = client.post(
        f"/api/datasets/{dataset_id}/samples",
        json={"input": "问题", "reference": "参" * 10001},
    )
    assert long_reference.status_code == 422
    assert long_reference.json()["message"] == MSG_REFERENCE_LENGTH

    bad_metadata = client.post(
        f"/api/datasets/{dataset_id}/samples",
        json={"input": "问题", "metadata": ["not", "object"]},
    )
    assert bad_metadata.status_code == 422
    assert bad_metadata.json()["message"] == MSG_METADATA_OBJECT


def test_import_success(client):
    dataset_id = _dataset(client, "导入集")
    payload = {
        "samples": [
            {"input": "问题一"},
            {"input": "问题二", "reference": "答案二", "metadata": {"source": "demo"}},
            {"input": "问题三"},
        ]
    }
    resp = client.post(f"/api/datasets/{dataset_id}/samples/import", json=payload)
    assert resp.status_code == 201
    data = resp.json()["data"]
    assert data["imported"] == 3
    assert data["sample_count"] == 3

    listed = client.get(f"/api/datasets/{dataset_id}/samples").json()["data"]
    assert listed["total"] == 3
    assert [item["position"] for item in listed["items"]] == [0, 1, 2]
    assert listed["items"][1]["metadata"] == {"source": "demo"}


def test_import_rollback_on_invalid_item(client, tmp_db: Path):
    dataset_id = _dataset(client, "回滚集")
    client.post(f"/api/datasets/{dataset_id}/samples", json={"input": "已有样本"})

    resp = client.post(
        f"/api/datasets/{dataset_id}/samples/import",
        json={"samples": [{"input": "合法一"}, {"input": "   "}, {"input": "合法二"}]},
    )
    assert resp.status_code == 422
    assert resp.json()["message"] == MSG_SAMPLE_INPUT_EMPTY
    assert resp.json()["data"] is None

    # 接口与数据库都不得新增
    listed = client.get(f"/api/datasets/{dataset_id}/samples").json()["data"]
    assert listed["total"] == 1
    conn = db.connect(tmp_db)
    try:
        count = conn.execute(
            "SELECT COUNT(*) AS n FROM samples WHERE dataset_id = ?", (dataset_id,)
        ).fetchone()["n"]
    finally:
        conn.close()
    assert count == 1


def test_import_limit_2000(client):
    dataset_id = _dataset(client, "上限集")
    items = [{"input": "q%04d" % index} for index in range(2001)]
    resp = client.post(f"/api/datasets/{dataset_id}/samples/import", json={"samples": items})
    assert resp.status_code == 422
    assert resp.json()["message"] == MSG_IMPORT_LIMIT


def test_import_dataset_sample_limit_5000(client, tmp_db: Path):
    dataset_id = _dataset(client, "总量上限集")
    db.import_samples(
        tmp_db,
        dataset_id,
        [("已有样本 %04d" % index, "", "{}") for index in range(4999)],
    )
    resp = client.post(
        f"/api/datasets/{dataset_id}/samples/import",
        json={"samples": [{"input": "新一"}, {"input": "新二"}]},
    )
    assert resp.status_code == 422
    assert resp.json()["message"] == MSG_DATASET_SAMPLE_LIMIT
    assert db.count_samples(tmp_db, dataset_id) == 4999


def test_import_body_validation(client):
    dataset_id = _dataset(client, "导入体校验")
    not_array = client.post(
        f"/api/datasets/{dataset_id}/samples/import", json={"samples": "oops"}
    )
    assert not_array.status_code == 422
    assert not_array.json()["message"] == MSG_IMPORT_NOT_ARRAY

    bad_item = client.post(
        f"/api/datasets/{dataset_id}/samples/import", json={"samples": ["string-item"]}
    )
    assert bad_item.status_code == 422
    assert bad_item.json()["message"] == MSG_IMPORT_NOT_ARRAY

    missing_parent = client.post(
        "/api/datasets/999999/samples/import", json={"samples": [{"input": "x"}]}
    )
    assert missing_parent.status_code == 404
    assert missing_parent.json()["message"] == MSG_DATASET_NOT_FOUND


def test_sample_pagination_and_invalid(client):
    dataset_id = _dataset(client, "样本分页")
    for index in range(3):
        client.post(f"/api/datasets/{dataset_id}/samples", json={"input": "问题 %d" % index})

    page1 = client.get(f"/api/datasets/{dataset_id}/samples?page=1&page_size=2").json()["data"]
    assert page1["total"] == 3
    assert len(page1["items"]) == 2
    page2 = client.get(f"/api/datasets/{dataset_id}/samples?page=2&page_size=2").json()["data"]
    assert len(page2["items"]) == 1

    resp = client.get(f"/api/datasets/{dataset_id}/samples?page=0")
    assert resp.status_code == 422
    assert resp.json()["message"] == MSG_PAGINATION_INVALID


def test_metadata_roundtrip_and_update(client):
    dataset_id = _dataset(client, "元数据")
    created = client.post(
        f"/api/datasets/{dataset_id}/samples",
        json={"input": "问题", "metadata": {"k": 1, "nested": {"a": [1, 2]}}},
    )
    sample = created.json()["data"]
    assert sample["metadata"] == {"k": 1, "nested": {"a": [1, 2]}}

    updated = client.patch(f"/api/samples/{sample['id']}", json={"metadata": {"k": 2}})
    assert updated.status_code == 200
    assert updated.json()["data"]["metadata"] == {"k": 2}
