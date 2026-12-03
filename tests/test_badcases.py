"""T-12 BadCase 测试：三条件沉淀、去重、标签/备注、筛选、JSON/CSV 导出。"""

from __future__ import annotations

import csv
import io
import json
import time
from pathlib import Path

from fastapi.testclient import TestClient

from conftest import is_judge_messages, judge_json_for_messages
from backend import db
from backend.app import (
    MSG_BADCASE_NOT_FOUND,
    MSG_BADCASE_TAG_INVALID,
    MSG_EXPORT_FORMAT_INVALID,
    create_app,
)


class ScriptedLLM:
    def __init__(self, generations: dict[str, str], judge_factory):
        self.generations = generations
        self.judge_factory = judge_factory

    def chat(self, provider, config, messages, timeout_seconds=60):
        if is_judge_messages(messages):
            return self.judge_factory(messages)
        return self.generations.get(messages[-1]["content"], "默认回答")


def _judge(messages):
    text = "\n".join(str(message.get("content", "")) for message in messages)
    if "低分样本" in text:
        return judge_json_for_messages(messages, score=2)
    if "幻觉样本" in text:
        return judge_json_for_messages(messages, score=4, tags=["幻觉"])
    return judge_json_for_messages(messages, score=4)


def _prepare(client):
    dataset = client.post("/api/datasets", json={"name": "BadCase 数据集"}).json()["data"]
    for text in ("低分样本", "格式样本", "幻觉样本", "正常样本"):
        client.post(f"/api/datasets/{dataset['id']}/samples", json={"input": text})
    rubric_id = next(
        item["id"] for item in client.get("/api/rubrics").json()["data"]["items"] if item["is_builtin"]
    )
    target = client.post(
        "/api/targets",
        json={
            "provider": "ollama",
            "base_url": "http://127.0.0.1:11434",
            "model": "qwen2.5:7b",
            "system_prompt": "你是助手。",
        },
    ).json()["data"]
    return dataset["id"], rubric_id, target["id"]


def _wait(client, run_id, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        data = client.get(f"/api/runs/{run_id}").json()["data"]["run"]
        if data["status"] in ("succeeded", "failed", "canceled", "interrupted"):
            return data
        time.sleep(0.02)
    raise AssertionError("run did not finish")


def _wait_badcases(client, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        data = client.get("/api/badcases").json()["data"]
        if data["total"] >= 3:
            return data
        time.sleep(0.02)
    raise AssertionError("badcases not sunk")


def test_badcases_sunk_by_three_conditions_and_dedup(tmp_db: Path):
    llm = ScriptedLLM(
        {
            "低分样本": '{"ok": true}',
            "格式样本": "不是 JSON",
            "幻觉样本": '{"ok": true}',
            "正常样本": '{"ok": true}',
        },
        _judge,
    )
    app = create_app(db_path=tmp_db, llm_client=llm)
    with TestClient(app) as client:
        dataset_id, rubric_id, target_id = _prepare(client)
        run = client.post(
            "/api/runs",
            json={
                "dataset_id": dataset_id,
                "rubric_id": rubric_id,
                "target_ids": [target_id],
                "rule_config": {"require_json": True},
            },
        ).json()["data"]["run"]
        _wait(client, run["id"])
        data = _wait_badcases(client)
        assert data["total"] == 3
        inputs = [item["input"] for item in data["items"]]
        assert set(inputs) == {"低分样本", "格式样本", "幻觉样本"}
        by_input = {item["input"]: item for item in data["items"]}
        assert by_input["低分样本"]["weighted_score"] == 2.0
        assert by_input["幻觉样本"]["tags"] == ["幻觉"]
        assert by_input["格式样本"]["weighted_score"] == 4.0
        assert all(item["run_id"] == run["id"] for item in data["items"])
        assert all(item["target_label"] == "A" for item in data["items"])
        assert all(item["source"] == "auto" for item in data["items"])

        # 重复沉淀不重复
        assert db.sink_badcases_for_run(tmp_db, run["id"]) == 0
        assert client.get("/api/badcases").json()["data"]["total"] == 3

        # 筛选
        assert client.get("/api/badcases?tag=幻觉").json()["data"]["total"] == 1
        assert client.get(f"/api/badcases?run_id={run['id']}").json()["data"]["total"] == 3
        assert client.get(f"/api/badcases?dataset_id={dataset_id}").json()["data"]["total"] == 3
        assert client.get(f"/api/badcases?target_id={target_id}").json()["data"]["total"] == 3
        assert client.get("/api/badcases?tag=不存在标签").json()["message"] == MSG_BADCASE_TAG_INVALID

        # 改标签/备注并读回
        badcase_id = by_input["幻觉样本"]["id"]
        note = '备注, 含逗号与"引号"和\n换行'
        patched = client.patch(
            f"/api/badcases/{badcase_id}",
            json={"tags": ["幻觉", "多轮断裂"], "note": note},
        )
        assert patched.status_code == 200
        assert patched.json()["data"]["tags"] == ["幻觉", "多轮断裂"]
        assert patched.json()["data"]["note"] == note
        assert client.patch(
            f"/api/badcases/{badcase_id}", json={"tags": ["非法标签"]}
        ).json()["message"] == MSG_BADCASE_TAG_INVALID
        assert client.patch("/api/badcases/999999", json={"note": "x"}).json()["message"] == MSG_BADCASE_NOT_FOUND

        # JSON 导出
        export_json = client.get("/api/badcases/export?format=json")
        assert export_json.status_code == 200
        assert "application/json" in export_json.headers["content-type"]
        assert "attachment" in export_json.headers["content-disposition"]
        payload = json.loads(export_json.text)
        assert len(payload) == 3
        assert set(payload[0]) == {
            "id", "dataset", "version", "input", "output", "reference", "tags", "note", "score", "run_id"
        }
        assert "sk-" not in export_json.text

        # CSV 导出：BOM、表头、行数、转义
        export_csv = client.get("/api/badcases/export?format=csv")
        assert export_csv.status_code == 200
        assert "text/csv" in export_csv.headers["content-type"]
        text = export_csv.text
        assert text.startswith("\ufeff")
        rows = list(csv.reader(io.StringIO(text[1:])))
        assert rows[0] == ["id", "dataset", "version", "input", "output", "reference", "tags", "note", "score", "run_id"]
        assert len(rows) == 4
        by_id = {row[0]: row for row in rows[1:]}
        note_row = by_id[str(badcase_id)]
        assert note_row[7] == note
        assert note_row[6] == "幻觉|多轮断裂"

        # 筛选导出
        filtered = client.get("/api/badcases/export?format=json&tag=幻觉")
        assert len(json.loads(filtered.text)) == 1
        assert client.get("/api/badcases/export?format=xml").json()["message"] == MSG_EXPORT_FORMAT_INVALID

    conn = db.connect(tmp_db)
    try:
        total = conn.execute("SELECT COUNT(*) AS n FROM badcases").fetchone()["n"]
    finally:
        conn.close()
    assert total == 3
