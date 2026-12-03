"""T-04 冒烟测试：健康检查、幂等迁移、删库重建、PRAGMA/表/索引、静态托管占位。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from backend import db
from backend.app import FRONTEND_DIST, create_app


def test_health_ok(client):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["code"] == 0
    assert body["message"] == "ok"
    assert body["data"]["status"] == "ok"
    assert body["data"]["schema_version"] == db.SCHEMA_VERSION
    # 不暴露绝对路径，只给 basename
    assert body["data"]["db_path"].endswith(".db")
    assert "\\" not in body["data"]["db_path"] and "/" not in body["data"]["db_path"]


def test_init_db_idempotent(tmp_db: Path):
    db.init_db(tmp_db)
    db.init_db(tmp_db)
    db.init_db(tmp_db)

    assert db.get_schema_version(tmp_db) == db.SCHEMA_VERSION
    assert db.list_tables(tmp_db) == set(db.EXPECTED_TABLES)

    conn = db.connect(tmp_db)
    try:
        rows = conn.execute("SELECT COUNT(*) AS n FROM schema_version").fetchone()
        assert rows["n"] == 1
    finally:
        conn.close()


def test_rebuild_after_delete(tmp_db: Path):
    app = create_app(db_path=tmp_db)
    with TestClient(app) as client:
        assert client.get("/api/health").json()["data"]["status"] == "ok"
    assert db.list_tables(tmp_db) == set(db.EXPECTED_TABLES)

    # 删除主库及 WAL/SHM 文件后重建
    for path in tmp_db.parent.glob(tmp_db.name + "*"):
        path.unlink()
    assert not tmp_db.exists()

    app2 = create_app(db_path=tmp_db)
    with TestClient(app2) as client:
        body = client.get("/api/health").json()
        assert body["code"] == 0
        assert body["data"]["status"] == "ok"
        assert body["data"]["schema_version"] == db.SCHEMA_VERSION
    assert db.list_tables(tmp_db) == set(db.EXPECTED_TABLES)


def test_pragmas_tables_and_indexes(tmp_db: Path):
    app = create_app(db_path=tmp_db)
    with TestClient(app):
        pass

    conn = db.connect(tmp_db)
    try:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"

        tables = {
            r["name"]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        assert tables == set(db.EXPECTED_TABLES)
        assert len(db.EXPECTED_TABLES) == 12  # 11 张业务表 + schema_version（database-design.md §3）

        indexes = {
            r["name"]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%'"
            )
        }
        assert set(db.EXPECTED_INDEXES).issubset(indexes)
    finally:
        conn.close()


def test_root_without_frontend_build(client):
    if (FRONTEND_DIST / "index.html").is_file():
        # 前端构建产物存在时（T-14 之后）应返回页面而不是 500
        resp = client.get("/")
        assert resp.status_code == 200
        assert "text/html" in resp.headers.get("content-type", "")
    else:
        resp = client.get("/")
        assert resp.status_code == 200
        body = resp.json()
        assert body["code"] == 0
        assert body["data"]["status"] == "backend-only"


def test_unknown_api_route_is_uniform_404(client):
    resp = client.get("/api/not-implemented")
    assert resp.status_code == 404
    body = resp.json()
    assert body["code"] == 404
    assert body["data"] is None
    assert body["message"] == "接口不存在"


def test_data_dir_has_no_test_db():
    project_data = Path(__file__).resolve().parents[1] / "data"
    # data/app.db 是 run.py 的正式库（T-14 E2E 演示数据）；测试不得产生其它库
    unexpected = [path for path in project_data.glob("*.db") if path.name != "app.db"]
    assert not unexpected, "测试不得在 data/ 创建数据库：%s" % unexpected


def test_run_samples_has_failure_reason_column(tmp_db: Path):
    create_app(db_path=tmp_db)
    conn = db.connect(tmp_db)
    try:
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(run_samples)")}
    finally:
        conn.close()
    assert "failure_reason" in columns


def test_v1_schema_migrates_to_v2(tmp_path: Path):
    """构造一个 v1 结构的库（run_samples 无 failure_reason），init_db 后迁移到当前版本。"""
    path = tmp_path / "v1.db"
    conn = sqlite3.connect(path)
    try:
        conn.executescript(
            """
            CREATE TABLE schema_version (
              id INTEGER PRIMARY KEY CHECK (id = 1),
              version INTEGER NOT NULL,
              applied_at TEXT NOT NULL
            );
            CREATE TABLE run_samples (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              run_id INTEGER NOT NULL,
              run_target_id INTEGER NOT NULL,
              sample_index INTEGER NOT NULL,
              output TEXT NOT NULL DEFAULT '',
              status TEXT NOT NULL DEFAULT 'pending',
              rule_result TEXT,
              rule_passed INTEGER,
              weighted_score REAL,
              judge_tags TEXT NOT NULL DEFAULT '[]',
              judge_error TEXT,
              attempt INTEGER NOT NULL DEFAULT 0,
              elapsed_ms INTEGER,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL,
              UNIQUE (run_target_id, sample_index)
            );
            INSERT INTO schema_version (id, version, applied_at) VALUES (1, 1, '2026-12-04T00:00:00+08:00');
            """
        )
        conn.commit()
    finally:
        conn.close()

    db.init_db(path)
    assert db.get_schema_version(path) == db.SCHEMA_VERSION
    conn = db.connect(path)
    try:
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(run_samples)")}
    finally:
        conn.close()
    assert "failure_reason" in columns
