"""SQLite 连接、schema、迁移、事务与 IntegrityError 映射骨架（T-04）。

设计依据：docs/database-design.md §3（DDL）、§6（错误映射）、§7（迁移与重建）。
本文件只负责数据层基础设施；业务查询在 T-05 起的任务中按资源追加。
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------

SCHEMA_VERSION = 2

# 版本迁移：从 v1 → v2 增加 run_samples.failure_reason（模型调用失败原因）
MIGRATIONS: dict[int, tuple[str, ...]] = {
    1: ("ALTER TABLE run_samples ADD COLUMN failure_reason TEXT",),
}

BUSINESS_TABLES: tuple[str, ...] = (
    "datasets",
    "samples",
    "rubrics",
    "rubric_dimensions",
    "targets",
    "runs",
    "run_targets",
    "run_samples",
    "judge_scores",
    "badcases",
    "settings",
)
# 已批准的 database-design.md §3 共 12 张表：11 张业务表 + schema_version。
EXPECTED_TABLES: tuple[str, ...] = BUSINESS_TABLES + ("schema_version",)

EXPECTED_INDEXES: tuple[str, ...] = (
    "idx_datasets_updated",
    "idx_samples_dataset",
    "idx_rubric_dimensions_rubric",
    "idx_runs_status",
    "idx_runs_dataset",
    "idx_run_targets_run",
    "idx_run_samples_run",
    "idx_run_samples_target",
    "idx_judge_scores_sample",
    "idx_badcases_dataset",
    "idx_badcases_target",
    "idx_badcases_run",
)

# requirements.md §6 原句（错误映射骨架，T-05 起业务校验复用）
MSG_DATASET_NAME_EXISTS = "数据集名称已存在"
MSG_RUBRIC_NAME_EXISTS = "Rubric 名称已存在"
MSG_DIMENSION_NAME_EXISTS = "同一 Rubric 内维度名称已存在"
MSG_DATASET_REFERENCED = "该数据集已被评测运行引用，不能删除"
MSG_RUBRIC_REFERENCED = "该 Rubric 已被评测运行引用，不能删除"
MSG_TARGET_REFERENCED = "该评测目标已被运行引用，不能删除"
MSG_INTEGRITY_FALLBACK = "数据冲突，请检查输入"

_TZ = timezone(timedelta(hours=8))


def now_iso() -> str:
    """当前时间 ISO 8601（+08:00），供各表 created_at / updated_at 使用。"""
    return datetime.now(_TZ).isoformat(timespec="seconds")


def _is_memory_db(db_path: str | Path) -> bool:
    return str(db_path) == ":memory:"


# ---------------------------------------------------------------------------
# 连接
# ---------------------------------------------------------------------------

def connect(db_path: str | Path) -> sqlite3.Connection:
    """打开 SQLite 连接并设置 PRAGMA。

    - foreign_keys=ON（每个连接）
    - busy_timeout=5000ms
    - journal_mode=WAL（文件库；内存库跳过）
    - row_factory=sqlite3.Row
    """
    path = str(db_path)
    parent = Path(path).parent
    if not _is_memory_db(path) and parent and not parent.exists():
        parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    if not _is_memory_db(path):
        conn.execute("PRAGMA journal_mode = WAL")
    return conn


# ---------------------------------------------------------------------------
# Schema（与 docs/database-design.md §3 逐表一致）
# ---------------------------------------------------------------------------

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_version (
  id          INTEGER PRIMARY KEY CHECK (id = 1),
  version     INTEGER NOT NULL,
  applied_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS datasets (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  name        TEXT NOT NULL UNIQUE
              CHECK (length(trim(name)) BETWEEN 1 AND 50),
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_datasets_updated ON datasets(updated_at DESC);

CREATE TABLE IF NOT EXISTS samples (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  dataset_id  INTEGER NOT NULL REFERENCES datasets(id) ON DELETE RESTRICT,
  position    INTEGER NOT NULL DEFAULT 0,
  input       TEXT NOT NULL
              CHECK (length(trim(input)) BETWEEN 1 AND 10000),
  reference   TEXT NOT NULL DEFAULT ''
              CHECK (length(reference) <= 10000),
  metadata    TEXT NOT NULL DEFAULT '{}'
              CHECK (json_valid(metadata) AND json_type(metadata) = 'object'
                     AND length(metadata) <= 10000),
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_samples_dataset ON samples(dataset_id, position, id);

CREATE TABLE IF NOT EXISTS rubrics (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  name         TEXT NOT NULL UNIQUE
               CHECK (length(trim(name)) BETWEEN 1 AND 50),
  judge_prompt TEXT NOT NULL DEFAULT '',
  is_builtin   INTEGER NOT NULL DEFAULT 0 CHECK (is_builtin IN (0,1)),
  created_at   TEXT NOT NULL,
  updated_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rubric_dimensions (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  rubric_id   INTEGER NOT NULL REFERENCES rubrics(id) ON DELETE RESTRICT,
  position    INTEGER NOT NULL DEFAULT 0,
  name        TEXT NOT NULL
              CHECK (length(trim(name)) BETWEEN 1 AND 30),
  description TEXT NOT NULL DEFAULT '',
  weight      REAL NOT NULL CHECK (weight > 0),
  anchor_1    TEXT NOT NULL CHECK (length(trim(anchor_1)) > 0),
  anchor_2    TEXT NOT NULL CHECK (length(trim(anchor_2)) > 0),
  anchor_3    TEXT NOT NULL CHECK (length(trim(anchor_3)) > 0),
  anchor_4    TEXT NOT NULL CHECK (length(trim(anchor_4)) > 0),
  anchor_5    TEXT NOT NULL CHECK (length(trim(anchor_5)) > 0),
  enabled     INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0,1)),
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL,
  UNIQUE (rubric_id, name)
);
CREATE INDEX IF NOT EXISTS idx_rubric_dimensions_rubric ON rubric_dimensions(rubric_id, position, id);

CREATE TABLE IF NOT EXISTS targets (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  label         TEXT NOT NULL UNIQUE
                CHECK (label GLOB '[A-Z]*' AND length(label) BETWEEN 1 AND 4),
  provider      TEXT NOT NULL CHECK (provider IN ('ollama','openai_compatible')),
  base_url      TEXT NOT NULL CHECK (length(trim(base_url)) BETWEEN 1 AND 500),
  model         TEXT NOT NULL CHECK (length(trim(model)) BETWEEN 1 AND 200),
  system_prompt TEXT NOT NULL DEFAULT '',
  temperature   REAL NOT NULL DEFAULT 0.7 CHECK (temperature BETWEEN 0 AND 2),
  max_tokens    INTEGER CHECK (max_tokens IS NULL OR max_tokens > 0),
  status        TEXT NOT NULL DEFAULT 'untested'
                CHECK (status IN ('untested','available','unreachable')),
  last_test_at  TEXT,
  last_test_error TEXT NOT NULL DEFAULT '',
  created_at    TEXT NOT NULL,
  updated_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS runs (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  dataset_id      INTEGER NOT NULL REFERENCES datasets(id) ON DELETE RESTRICT,
  rubric_id       INTEGER NOT NULL REFERENCES rubrics(id) ON DELETE RESTRICT,
  parent_run_id   INTEGER REFERENCES runs(id) ON DELETE RESTRICT,
  status          TEXT NOT NULL DEFAULT 'pending'
                  CHECK (status IN ('pending','running','succeeded','failed','canceled','interrupted')),
  concurrency     INTEGER NOT NULL DEFAULT 2 CHECK (concurrency BETWEEN 1 AND 3),
  timeout_seconds INTEGER NOT NULL DEFAULT 60 CHECK (timeout_seconds BETWEEN 1 AND 600),
  retry_count     INTEGER NOT NULL DEFAULT 1 CHECK (retry_count BETWEEN 0 AND 3),
  total           INTEGER NOT NULL CHECK (total BETWEEN 1 AND 5000),
  completed       INTEGER NOT NULL DEFAULT 0 CHECK (completed >= 0 AND completed <= total),
  failed          INTEGER NOT NULL DEFAULT 0 CHECK (failed >= 0 AND failed <= completed),
  rule_config     TEXT NOT NULL
                  CHECK (json_valid(rule_config) AND json_type(rule_config) = 'object'),
  snapshot        TEXT NOT NULL
                  CHECK (json_valid(snapshot) AND json_type(snapshot) = 'object'),
  error_message   TEXT,
  created_at      TEXT NOT NULL,
  started_at      TEXT,
  finished_at     TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_status  ON runs(status, id DESC);
CREATE INDEX IF NOT EXISTS idx_runs_dataset ON runs(dataset_id, id DESC);

CREATE TABLE IF NOT EXISTS run_targets (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id     INTEGER NOT NULL REFERENCES runs(id) ON DELETE RESTRICT,
  target_id  INTEGER NOT NULL REFERENCES targets(id) ON DELETE RESTRICT,
  label      TEXT NOT NULL,
  snapshot   TEXT NOT NULL
             CHECK (json_valid(snapshot) AND json_type(snapshot) = 'object'),
  metrics    TEXT
             CHECK (metrics IS NULL OR (json_valid(metrics) AND json_type(metrics) = 'object')),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (run_id, label)
);
CREATE INDEX IF NOT EXISTS idx_run_targets_run ON run_targets(run_id, id);

CREATE TABLE IF NOT EXISTS run_samples (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id         INTEGER NOT NULL REFERENCES runs(id) ON DELETE RESTRICT,
  run_target_id  INTEGER NOT NULL REFERENCES run_targets(id) ON DELETE RESTRICT,
  sample_index   INTEGER NOT NULL CHECK (sample_index >= 0),
  output         TEXT NOT NULL DEFAULT '',
  status         TEXT NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending','running','succeeded','failed','canceled')),
  rule_result    TEXT
                 CHECK (rule_result IS NULL OR (json_valid(rule_result) AND json_type(rule_result) = 'object')),
  rule_passed    INTEGER CHECK (rule_passed IS NULL OR rule_passed IN (0,1)),
  weighted_score REAL CHECK (weighted_score IS NULL OR (weighted_score >= 1 AND weighted_score <= 5)),
  judge_tags     TEXT NOT NULL DEFAULT '[]'
                 CHECK (json_valid(judge_tags) AND json_type(judge_tags) = 'array'),
  judge_error    TEXT,
  failure_reason TEXT,
  attempt        INTEGER NOT NULL DEFAULT 0 CHECK (attempt >= 0),
  elapsed_ms     INTEGER CHECK (elapsed_ms IS NULL OR elapsed_ms >= 0),
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL,
  UNIQUE (run_target_id, sample_index)
);
CREATE INDEX IF NOT EXISTS idx_run_samples_run ON run_samples(run_id, status);
CREATE INDEX IF NOT EXISTS idx_run_samples_target ON run_samples(run_target_id, sample_index);

CREATE TABLE IF NOT EXISTS judge_scores (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  run_sample_id INTEGER NOT NULL REFERENCES run_samples(id) ON DELETE RESTRICT,
  dimension_key TEXT NOT NULL,
  dimension_name TEXT NOT NULL,
  weight        REAL NOT NULL CHECK (weight > 0),
  score         INTEGER NOT NULL CHECK (score BETWEEN 1 AND 5),
  reason        TEXT NOT NULL DEFAULT '',
  position      INTEGER NOT NULL DEFAULT 0,
  created_at    TEXT NOT NULL,
  UNIQUE (run_sample_id, dimension_key)
);
CREATE INDEX IF NOT EXISTS idx_judge_scores_sample ON judge_scores(run_sample_id, position, id);

CREATE TABLE IF NOT EXISTS badcases (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id         INTEGER NOT NULL REFERENCES runs(id) ON DELETE RESTRICT,
  run_sample_id  INTEGER NOT NULL REFERENCES run_samples(id) ON DELETE RESTRICT,
  dataset_id     INTEGER NOT NULL REFERENCES datasets(id) ON DELETE RESTRICT,
  target_label   TEXT NOT NULL,
  input          TEXT NOT NULL,
  output         TEXT NOT NULL DEFAULT '',
  reference      TEXT NOT NULL DEFAULT '',
  tags           TEXT NOT NULL DEFAULT '[]'
                 CHECK (json_valid(tags) AND json_type(tags) = 'array'),
  note           TEXT NOT NULL DEFAULT '',
  weighted_score REAL CHECK (weighted_score IS NULL OR (weighted_score >= 1 AND weighted_score <= 5)),
  source         TEXT NOT NULL DEFAULT 'auto' CHECK (source IN ('auto','manual')),
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL,
  UNIQUE (run_id, run_sample_id)
);
CREATE INDEX IF NOT EXISTS idx_badcases_dataset ON badcases(dataset_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_badcases_target  ON badcases(target_label, id DESC);
CREATE INDEX IF NOT EXISTS idx_badcases_run     ON badcases(run_id, id);

CREATE TABLE IF NOT EXISTS settings (
  key        TEXT PRIMARY KEY
             CHECK (key IN ('ollama_base_url','ollama_model','openai_base_url','openai_model','openai_api_key')),
  value      TEXT NOT NULL DEFAULT '',
  is_secret  INTEGER NOT NULL DEFAULT 0
             CHECK ((key = 'openai_api_key' AND is_secret = 1) OR (key <> 'openai_api_key' AND is_secret = 0)),
  updated_at TEXT NOT NULL
);
"""


def init_db(db_path: str | Path) -> None:
    """幂等建库 + 迁移（R-10 验收 3）：12 张表/索引、schema_version、默认五维 Rubric。"""
    conn = connect(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        row = conn.execute("SELECT version FROM schema_version WHERE id = 1").fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO schema_version (id, version, applied_at) VALUES (1, ?, ?)",
                (SCHEMA_VERSION, now_iso()),
            )
        else:
            version = int(row["version"])
            if version > SCHEMA_VERSION:
                raise RuntimeError(
                    "schema_version 高于代码版本：数据库为 %s，代码期望 %s（需升级代码，勿回滚库）"
                    % (version, SCHEMA_VERSION)
                )
            while version < SCHEMA_VERSION:
                for statement in MIGRATIONS.get(version, ()):
                    conn.execute(statement)
                version += 1
                conn.execute(
                    "UPDATE schema_version SET version = ?, applied_at = ? WHERE id = 1",
                    (version, now_iso()),
                )
        _seed_default_rubric(conn)
        conn.commit()
    finally:
        conn.close()


def get_schema_version(db_path: str | Path) -> int:
    conn = connect(db_path)
    try:
        row = conn.execute("SELECT version FROM schema_version WHERE id = 1").fetchone()
        return int(row["version"]) if row is not None else 0
    finally:
        conn.close()


def list_tables(db_path: str | Path) -> set[str]:
    conn = connect(db_path)
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        return {r["name"] for r in rows}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 事务
# ---------------------------------------------------------------------------

@contextmanager
def transaction(db_path: str | Path) -> Iterator[sqlite3.Connection]:
    """事务上下文：成功 commit，异常 rollback，结束关闭连接（R-12）。"""
    conn = connect(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# IntegrityError 映射骨架（T-05 起业务层使用）
# ---------------------------------------------------------------------------

def map_integrity_error(exc: sqlite3.IntegrityError) -> tuple[int, str]:
    """把数据库约束异常映射为 (HTTP 状态码, requirements §6 原句)。

    业务层在写库前应先做完整校验并返回更具体的 E-xx 文案；这里是最后防线。
    """
    text = str(exc).lower()
    if "unique constraint failed" in text:
        if "datasets.name" in text:
            return 409, MSG_DATASET_NAME_EXISTS
        if "rubrics.name" in text:
            return 409, MSG_RUBRIC_NAME_EXISTS
        if "rubric_dimensions" in text:
            return 409, MSG_DIMENSION_NAME_EXISTS
        return 409, MSG_INTEGRITY_FALLBACK
    if "foreign key constraint failed" in text:
        if "datasets" in text:
            return 409, MSG_DATASET_REFERENCED
        if "rubrics" in text:
            return 409, MSG_RUBRIC_REFERENCED
        if "targets" in text:
            return 409, MSG_TARGET_REFERENCED
        return 409, MSG_INTEGRITY_FALLBACK
    if "check constraint failed" in text:
        return 422, "请求体必须为 JSON 对象"
    return 409, MSG_INTEGRITY_FALLBACK


# ---------------------------------------------------------------------------
# 设置（T-05）
# ---------------------------------------------------------------------------

SETTINGS_KEYS: tuple[str, ...] = (
    "ollama_base_url",
    "ollama_model",
    "openai_base_url",
    "openai_model",
    "openai_api_key",
)

SETTINGS_DEFAULTS: dict[str, str] = {key: "" for key in SETTINGS_KEYS}


def read_settings(db_path: str | Path) -> dict[str, str]:
    """读取全部设置（原值；key 掩码由 HTTP 层负责）。"""
    conn = connect(db_path)
    try:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    finally:
        conn.close()
    values = dict(SETTINGS_DEFAULTS)
    for row in rows:
        values[row["key"]] = row["value"]
    return values


def write_settings(db_path: str | Path, updates: dict[str, str]) -> None:
    """部分写入设置（同一事务）；只接受白名单 key。"""
    if not updates:
        return
    unknown = set(updates) - set(SETTINGS_KEYS)
    if unknown:
        raise ValueError("unknown settings keys: %s" % ",".join(sorted(unknown)))
    stamp = now_iso()
    with transaction(db_path) as conn:
        for key, value in updates.items():
            conn.execute(
                """
                INSERT INTO settings (key, value, is_secret, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, value, 1 if key == "openai_api_key" else 0, stamp),
            )


# ---------------------------------------------------------------------------
# 数据集与样本（T-06）
# ---------------------------------------------------------------------------

_DATASET_SELECT = """
SELECT d.id, d.name, d.created_at, d.updated_at,
       (SELECT COUNT(*) FROM samples s WHERE s.dataset_id = d.id) AS sample_count
FROM datasets d
"""


def dataset_name_exists(db_path: str | Path, name: str, exclude_id: int | None = None) -> bool:
    conn = connect(db_path)
    try:
        if exclude_id is None:
            row = conn.execute("SELECT 1 FROM datasets WHERE name = ? LIMIT 1", (name,)).fetchone()
        else:
            row = conn.execute(
                "SELECT 1 FROM datasets WHERE name = ? AND id <> ? LIMIT 1", (name, exclude_id)
            ).fetchone()
        return row is not None
    finally:
        conn.close()


def list_datasets(
    db_path: str | Path, keyword: str | None, page: int, page_size: int
) -> tuple[list[sqlite3.Row], int]:
    conn = connect(db_path)
    try:
        where = ""
        params: list[object] = []
        if keyword:
            where = " WHERE d.name LIKE ?"
            params.append("%" + keyword + "%")
        total = conn.execute(
            "SELECT COUNT(*) AS n FROM datasets d" + where, params
        ).fetchone()["n"]
        rows = conn.execute(
            _DATASET_SELECT
            + where
            + " ORDER BY d.updated_at DESC, d.id DESC LIMIT ? OFFSET ?",
            params + [page_size, (page - 1) * page_size],
        ).fetchall()
        return list(rows), int(total)
    finally:
        conn.close()


def get_dataset(db_path: str | Path, dataset_id: int) -> sqlite3.Row | None:
    conn = connect(db_path)
    try:
        return conn.execute(_DATASET_SELECT + " WHERE d.id = ?", (dataset_id,)).fetchone()
    finally:
        conn.close()


def create_dataset(db_path: str | Path, name: str) -> sqlite3.Row:
    stamp = now_iso()
    with transaction(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO datasets (name, created_at, updated_at) VALUES (?, ?, ?)",
            (name, stamp, stamp),
        )
        dataset_id = int(cur.lastrowid)
    row = get_dataset(db_path, dataset_id)
    assert row is not None
    return row


def rename_dataset(db_path: str | Path, dataset_id: int, name: str) -> sqlite3.Row:
    with transaction(db_path) as conn:
        conn.execute(
            "UPDATE datasets SET name = ?, updated_at = ? WHERE id = ?",
            (name, now_iso(), dataset_id),
        )
    row = get_dataset(db_path, dataset_id)
    assert row is not None
    return row


def dataset_referenced_by_runs(db_path: str | Path, dataset_id: int) -> bool:
    conn = connect(db_path)
    try:
        row = conn.execute("SELECT 1 FROM runs WHERE dataset_id = ? LIMIT 1", (dataset_id,)).fetchone()
        return row is not None
    finally:
        conn.close()


def delete_dataset(db_path: str | Path, dataset_id: int) -> None:
    """删除数据集及其样本（样本为数据集的子资源；运行对数据集的 FK 仍会阻止删除）。"""
    with transaction(db_path) as conn:
        conn.execute("DELETE FROM samples WHERE dataset_id = ?", (dataset_id,))
        conn.execute("DELETE FROM datasets WHERE id = ?", (dataset_id,))


def list_samples(
    db_path: str | Path, dataset_id: int, page: int, page_size: int
) -> tuple[list[sqlite3.Row], int]:
    conn = connect(db_path)
    try:
        total = int(
            conn.execute("SELECT COUNT(*) AS n FROM samples WHERE dataset_id = ?", (dataset_id,)).fetchone()["n"]
        )
        rows = conn.execute(
            """SELECT id, dataset_id, position, input, reference, metadata, created_at, updated_at
               FROM samples WHERE dataset_id = ?
               ORDER BY position ASC, id ASC LIMIT ? OFFSET ?""",
            (dataset_id, page_size, (page - 1) * page_size),
        ).fetchall()
        return list(rows), total
    finally:
        conn.close()


def count_samples(db_path: str | Path, dataset_id: int) -> int:
    conn = connect(db_path)
    try:
        return int(conn.execute("SELECT COUNT(*) AS n FROM samples WHERE dataset_id = ?", (dataset_id,)).fetchone()["n"])
    finally:
        conn.close()


def get_sample(db_path: str | Path, sample_id: int) -> sqlite3.Row | None:
    conn = connect(db_path)
    try:
        return conn.execute(
            """SELECT id, dataset_id, position, input, reference, metadata, created_at, updated_at
               FROM samples WHERE id = ?""",
            (sample_id,),
        ).fetchone()
    finally:
        conn.close()


def _fetch_sample(conn: sqlite3.Connection, sample_id: int) -> sqlite3.Row | None:
    return conn.execute(
        """SELECT id, dataset_id, position, input, reference, metadata, created_at, updated_at
           FROM samples WHERE id = ?""",
        (sample_id,),
    ).fetchone()


def create_sample(
    db_path: str | Path, dataset_id: int, input_text: str, reference: str, metadata_json: str
) -> sqlite3.Row:
    stamp = now_iso()
    with transaction(db_path) as conn:
        row = conn.execute(
            "SELECT COALESCE(MAX(position), -1) + 1 AS next_pos FROM samples WHERE dataset_id = ?",
            (dataset_id,),
        ).fetchone()
        position = int(row["next_pos"])
        cur = conn.execute(
            """INSERT INTO samples (dataset_id, position, input, reference, metadata, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (dataset_id, position, input_text, reference, metadata_json, stamp, stamp),
        )
        sample_id = int(cur.lastrowid)
        result = _fetch_sample(conn, sample_id)
    assert result is not None
    return result


def update_sample(db_path: str | Path, sample_id: int, fields: dict[str, str]) -> sqlite3.Row | None:
    if not fields:
        return get_sample(db_path, sample_id)
    allowed = {"input", "reference", "metadata"}
    if set(fields) - allowed:
        raise ValueError("unsupported sample fields")
    columns = ", ".join("%s = ?" % key for key in fields)
    values = list(fields.values()) + [now_iso(), sample_id]
    with transaction(db_path) as conn:
        conn.execute("UPDATE samples SET %s, updated_at = ? WHERE id = ?" % columns, values)
        result = _fetch_sample(conn, sample_id)
    return result


def delete_sample(db_path: str | Path, sample_id: int) -> None:
    with transaction(db_path) as conn:
        conn.execute("DELETE FROM samples WHERE id = ?", (sample_id,))


def import_samples(
    db_path: str | Path, dataset_id: int, items: list[tuple[str, str, str]]
) -> int:
    """整批单事务写入样本；items 为 (input, reference, metadata_json)。"""
    stamp = now_iso()
    with transaction(db_path) as conn:
        row = conn.execute(
            "SELECT COALESCE(MAX(position), -1) + 1 AS next_pos FROM samples WHERE dataset_id = ?",
            (dataset_id,),
        ).fetchone()
        next_pos = int(row["next_pos"])
        conn.executemany(
            """INSERT INTO samples (dataset_id, position, input, reference, metadata, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            [
                (dataset_id, next_pos + index, input_text, reference, metadata_json, stamp, stamp)
                for index, (input_text, reference, metadata_json) in enumerate(items)
            ],
        )
    return len(items)


# ---------------------------------------------------------------------------
# Rubric（T-07）
# ---------------------------------------------------------------------------

DEFAULT_RUBRIC_NAME = "默认五维"
DEFAULT_JUDGE_PROMPT = "你是严格的评测裁判，请按给定维度逐项打分，只输出 JSON。"

DEFAULT_RUBRIC_DIMENSIONS: tuple[dict, ...] = (
    {
        "name": "指令跟随",
        "description": "是否按要求完成任务",
        "weight": 20.0,
        "anchors": {
            "1": "1 分：完全偏离指令。",
            "2": "2 分：大部分偏离指令。",
            "3": "3 分：完成一部分要求。",
            "4": "4 分：基本遵循指令，有少量遗漏。",
            "5": "5 分：严格遵循指令。",
        },
    },
    {
        "name": "逻辑性",
        "description": "推理是否连贯、无自相矛盾",
        "weight": 20.0,
        "anchors": {
            "1": "1 分：逻辑断裂。",
            "2": "2 分：多处不连贯。",
            "3": "3 分：基本连贯。",
            "4": "4 分：推理清楚。",
            "5": "5 分：推理严密。",
        },
    },
    {
        "name": "真实性",
        "description": "事实陈述是否准确",
        "weight": 20.0,
        "anchors": {
            "1": "1 分：明显事实错误。",
            "2": "2 分：多处事实错误。",
            "3": "3 分：部分准确。",
            "4": "4 分：基本准确。",
            "5": "5 分：事实准确。",
        },
    },
    {
        "name": "流畅度",
        "description": "表达是否自然通顺",
        "weight": 20.0,
        "anchors": {
            "1": "1 分：难以阅读。",
            "2": "2 分：多处不通顺。",
            "3": "3 分：基本通顺。",
            "4": "4 分：表达流畅。",
            "5": "5 分：自然流畅。",
        },
    },
    {
        "name": "幻觉抑制",
        "description": "不编造不存在的信息",
        "weight": 20.0,
        "anchors": {
            "1": "1 分：大量编造。",
            "2": "2 分：多处编造。",
            "3": "3 分：偶有编造。",
            "4": "4 分：基本无编造。",
            "5": "5 分：无编造。",
        },
    },
)

_RUBRIC_SELECT = """
SELECT r.id, r.name, r.judge_prompt, r.is_builtin, r.created_at, r.updated_at,
       (SELECT COUNT(*) FROM rubric_dimensions d WHERE d.rubric_id = r.id) AS dimension_count,
       (SELECT COUNT(*) FROM rubric_dimensions d
          WHERE d.rubric_id = r.id AND d.enabled = 1) AS enabled_dimension_count
FROM rubrics r
"""

_DIMENSION_SELECT = """
SELECT id, rubric_id, position, name, description, weight,
       anchor_1, anchor_2, anchor_3, anchor_4, anchor_5, enabled, created_at, updated_at
FROM rubric_dimensions
"""


def _seed_default_rubric(conn: sqlite3.Connection) -> None:
    exists = conn.execute("SELECT id FROM rubrics WHERE name = ? LIMIT 1", (DEFAULT_RUBRIC_NAME,)).fetchone()
    if exists is not None:
        return
    stamp = now_iso()
    cur = conn.execute(
        "INSERT INTO rubrics (name, judge_prompt, is_builtin, created_at, updated_at) VALUES (?, ?, 1, ?, ?)",
        (DEFAULT_RUBRIC_NAME, DEFAULT_JUDGE_PROMPT, stamp, stamp),
    )
    rubric_id = int(cur.lastrowid)
    for position, dim in enumerate(DEFAULT_RUBRIC_DIMENSIONS):
        anchors = dim["anchors"]
        conn.execute(
            """INSERT INTO rubric_dimensions
               (rubric_id, position, name, description, weight,
                anchor_1, anchor_2, anchor_3, anchor_4, anchor_5, enabled, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
            (
                rubric_id,
                position,
                dim["name"],
                dim["description"],
                float(dim["weight"]),
                anchors["1"],
                anchors["2"],
                anchors["3"],
                anchors["4"],
                anchors["5"],
                stamp,
                stamp,
            ),
        )


def list_rubrics(db_path: str | Path) -> list[sqlite3.Row]:
    conn = connect(db_path)
    try:
        return list(conn.execute(_RUBRIC_SELECT + " ORDER BY r.is_builtin DESC, r.id ASC").fetchall())
    finally:
        conn.close()


def rubric_name_exists(db_path: str | Path, name: str, exclude_id: int | None = None) -> bool:
    conn = connect(db_path)
    try:
        if exclude_id is None:
            row = conn.execute("SELECT 1 FROM rubrics WHERE name = ? LIMIT 1", (name,)).fetchone()
        else:
            row = conn.execute(
                "SELECT 1 FROM rubrics WHERE name = ? AND id <> ? LIMIT 1", (name, exclude_id)
            ).fetchone()
        return row is not None
    finally:
        conn.close()


def get_rubric(db_path: str | Path, rubric_id: int) -> tuple[sqlite3.Row, list[sqlite3.Row]] | None:
    conn = connect(db_path)
    try:
        row = conn.execute(_RUBRIC_SELECT + " WHERE r.id = ?", (rubric_id,)).fetchone()
        if row is None:
            return None
        dims = list(
            conn.execute(
                _DIMENSION_SELECT + " WHERE rubric_id = ? ORDER BY position ASC, id ASC",
                (rubric_id,),
            ).fetchall()
        )
        return row, dims
    finally:
        conn.close()


def _insert_dimensions(conn: sqlite3.Connection, rubric_id: int, dimensions: list[dict], stamp: str) -> None:
    for position, dim in enumerate(dimensions):
        anchors = dim["anchors"]
        conn.execute(
            """INSERT INTO rubric_dimensions
               (rubric_id, position, name, description, weight,
                anchor_1, anchor_2, anchor_3, anchor_4, anchor_5, enabled, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                rubric_id,
                position,
                dim["name"],
                dim.get("description", ""),
                float(dim["weight"]),
                anchors["1"],
                anchors["2"],
                anchors["3"],
                anchors["4"],
                anchors["5"],
                1 if dim.get("enabled", True) else 0,
                stamp,
                stamp,
            ),
        )


def create_rubric(
    db_path: str | Path, name: str, judge_prompt: str, dimensions: list[dict]
) -> int:
    stamp = now_iso()
    with transaction(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO rubrics (name, judge_prompt, is_builtin, created_at, updated_at) VALUES (?, ?, 0, ?, ?)",
            (name, judge_prompt, stamp, stamp),
        )
        rubric_id = int(cur.lastrowid)
        _insert_dimensions(conn, rubric_id, dimensions, stamp)
    return rubric_id


def replace_rubric(
    db_path: str | Path, rubric_id: int, name: str, judge_prompt: str, dimensions: list[dict]
) -> None:
    """全量保存：更新基本字段并整体替换维度（单事务）。"""
    stamp = now_iso()
    with transaction(db_path) as conn:
        conn.execute(
            "UPDATE rubrics SET name = ?, judge_prompt = ?, updated_at = ? WHERE id = ?",
            (name, judge_prompt, stamp, rubric_id),
        )
        conn.execute("DELETE FROM rubric_dimensions WHERE rubric_id = ?", (rubric_id,))
        _insert_dimensions(conn, rubric_id, dimensions, stamp)


def delete_rubric(db_path: str | Path, rubric_id: int) -> None:
    """删除 Rubric 及其维度（维度为子资源；运行对 Rubric 的 FK 仍会阻止删除）。"""
    with transaction(db_path) as conn:
        conn.execute("DELETE FROM rubric_dimensions WHERE rubric_id = ?", (rubric_id,))
        conn.execute("DELETE FROM rubrics WHERE id = ?", (rubric_id,))


def rubric_referenced_by_runs(db_path: str | Path, rubric_id: int) -> bool:
    conn = connect(db_path)
    try:
        row = conn.execute("SELECT 1 FROM runs WHERE rubric_id = ? LIMIT 1", (rubric_id,)).fetchone()
        return row is not None
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 评测目标 / 版本（T-08）
# ---------------------------------------------------------------------------

_TARGET_SELECT = """
SELECT id, label, provider, base_url, model, system_prompt, temperature, max_tokens,
       status, last_test_at, last_test_error, created_at, updated_at
FROM targets
"""


def _label_for_index(index: int) -> str:
    """0→A, 25→Z, 26→AA …（版本标识自动递增）。"""
    letters = ""
    value = index + 1
    while value > 0:
        value, remainder = divmod(value - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _index_for_label(label: str) -> int:
    value = 0
    for char in label:
        value = value * 26 + (ord(char) - 64)
    return value - 1


def next_target_label(db_path: str | Path) -> str:
    """取现有最大标识 +1；删除后不回收已用过的最大序号（最小值从 A 开始）。"""
    conn = connect(db_path)
    try:
        labels = [row["label"] for row in conn.execute("SELECT label FROM targets").fetchall()]
    finally:
        conn.close()
    if not labels:
        return _label_for_index(0)
    return _label_for_index(max(_index_for_label(label) for label in labels) + 1)


def list_targets(db_path: str | Path) -> list[sqlite3.Row]:
    conn = connect(db_path)
    try:
        return list(conn.execute(_TARGET_SELECT + " ORDER BY id ASC").fetchall())
    finally:
        conn.close()


def get_target(db_path: str | Path, target_id: int) -> sqlite3.Row | None:
    conn = connect(db_path)
    try:
        return conn.execute(_TARGET_SELECT + " WHERE id = ?", (target_id,)).fetchone()
    finally:
        conn.close()


def _fetch_target(conn: sqlite3.Connection, target_id: int) -> sqlite3.Row | None:
    return conn.execute(_TARGET_SELECT + " WHERE id = ?", (target_id,)).fetchone()


def create_target(db_path: str | Path, fields: dict) -> sqlite3.Row:
    stamp = now_iso()
    label = next_target_label(db_path)
    with transaction(db_path) as conn:
        cur = conn.execute(
            """INSERT INTO targets
               (label, provider, base_url, model, system_prompt, temperature, max_tokens,
                status, last_test_at, last_test_error, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'untested', NULL, '', ?, ?)""",
            (
                label,
                fields["provider"],
                fields["base_url"],
                fields["model"],
                fields["system_prompt"],
                float(fields.get("temperature", 0.7)),
                fields.get("max_tokens"),
                stamp,
                stamp,
            ),
        )
        target_id = int(cur.lastrowid)
        row = _fetch_target(conn, target_id)
    assert row is not None
    return row


_TARGET_UPDATABLE = ("provider", "base_url", "model", "system_prompt", "temperature", "max_tokens")


def update_target(db_path: str | Path, target_id: int, fields: dict) -> sqlite3.Row | None:
    if not fields:
        return get_target(db_path, target_id)
    unknown = set(fields) - set(_TARGET_UPDATABLE)
    if unknown:
        raise ValueError("unsupported target fields")
    assignments = ", ".join("%s = ?" % key for key in fields)
    values = list(fields.values()) + [now_iso(), target_id]
    with transaction(db_path) as conn:
        conn.execute("UPDATE targets SET %s, updated_at = ? WHERE id = ?" % assignments, values)
        row = _fetch_target(conn, target_id)
    return row


def copy_target(db_path: str | Path, target_id: int) -> sqlite3.Row | None:
    source = get_target(db_path, target_id)
    if source is None:
        return None
    label = next_target_label(db_path)
    stamp = now_iso()
    with transaction(db_path) as conn:
        cur = conn.execute(
            """INSERT INTO targets
               (label, provider, base_url, model, system_prompt, temperature, max_tokens,
                status, last_test_at, last_test_error, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'untested', NULL, '', ?, ?)""",
            (
                label,
                source["provider"],
                source["base_url"],
                source["model"],
                source["system_prompt"],
                source["temperature"],
                source["max_tokens"],
                stamp,
                stamp,
            ),
        )
        new_id = int(cur.lastrowid)
        row = _fetch_target(conn, new_id)
    return row


def delete_target(db_path: str | Path, target_id: int) -> None:
    with transaction(db_path) as conn:
        conn.execute("DELETE FROM targets WHERE id = ?", (target_id,))


def target_referenced_by_runs(db_path: str | Path, target_id: int) -> bool:
    conn = connect(db_path)
    try:
        row = conn.execute("SELECT 1 FROM run_targets WHERE target_id = ? LIMIT 1", (target_id,)).fetchone()
        return row is not None
    finally:
        conn.close()


def set_target_test_result(db_path: str | Path, target_id: int, status: str, error: str) -> None:
    if status not in ("available", "unreachable"):
        raise ValueError("invalid target status")
    stamp = now_iso()
    with transaction(db_path) as conn:
        conn.execute(
            "UPDATE targets SET status = ?, last_test_at = ?, last_test_error = ?, updated_at = ? WHERE id = ?",
            (status, stamp, error[:200], stamp, target_id),
        )


# ---------------------------------------------------------------------------
# 评测运行 / 快照 / 样本执行（T-09）
# ---------------------------------------------------------------------------

RUN_TERMINAL_STATUSES: tuple[str, ...] = ("succeeded", "failed", "canceled", "interrupted")

_RUN_SELECT = """
SELECT r.id, r.dataset_id, r.rubric_id, r.parent_run_id, r.status,
       r.concurrency, r.timeout_seconds, r.retry_count, r.total, r.completed, r.failed,
       r.rule_config, r.snapshot, r.error_message, r.created_at, r.started_at, r.finished_at,
       d.name AS dataset_name, rb.name AS rubric_name
FROM runs r
JOIN datasets d ON d.id = r.dataset_id
JOIN rubrics rb ON rb.id = r.rubric_id
"""


def load_dataset_snapshot(db_path: str | Path, dataset_id: int) -> dict | None:
    dataset = get_dataset(db_path, dataset_id)
    if dataset is None:
        return None
    conn = connect(db_path)
    try:
        rows = conn.execute(
            "SELECT id, input, reference, metadata FROM samples WHERE dataset_id = ? ORDER BY position ASC, id ASC",
            (dataset_id,),
        ).fetchall()
    finally:
        conn.close()
    samples = []
    for index, row in enumerate(rows):
        try:
            metadata = json.loads(row["metadata"]) if row["metadata"] else {}
        except (TypeError, ValueError):
            metadata = {}
        samples.append(
            {
                "index": index,
                "sample_id": row["id"],
                "input": row["input"],
                "reference": row["reference"],
                "metadata": metadata,
            }
        )
    return {"id": dataset["id"], "name": dataset["name"], "samples": samples}


def load_rubric_snapshot(db_path: str | Path, rubric_id: int) -> dict | None:
    detail = get_rubric(db_path, rubric_id)
    if detail is None:
        return None
    row, dims = detail
    return {
        "id": row["id"],
        "name": row["name"],
        "judge_prompt": row["judge_prompt"],
        "dimensions": [
            {
                "key": "dim-%s" % dim["id"],
                "name": dim["name"],
                "description": dim["description"],
                "weight": float(dim["weight"]),
                "anchors": {
                    "1": dim["anchor_1"],
                    "2": dim["anchor_2"],
                    "3": dim["anchor_3"],
                    "4": dim["anchor_4"],
                    "5": dim["anchor_5"],
                },
                "enabled": bool(dim["enabled"]),
            }
            for dim in dims
        ],
    }


def load_target_snapshot(db_path: str | Path, target_id: int) -> dict | None:
    row = get_target(db_path, target_id)
    if row is None:
        return None
    return {
        "target_id": row["id"],
        "label": row["label"],
        "provider": row["provider"],
        "base_url": row["base_url"],
        "model": row["model"],
        "system_prompt": row["system_prompt"],
        "temperature": float(row["temperature"]),
        "max_tokens": row["max_tokens"],
    }


def create_run(
    db_path: str | Path,
    *,
    dataset_snapshot: dict,
    rubric_snapshot: dict,
    targets: list[dict],
    rule_config: dict,
    concurrency: int,
    timeout_seconds: int,
    retry_count: int,
    parent_run_id: int | None = None,
) -> int:
    """单事务创建运行 + 版本快照 + 全部 pending 样本（R-04 / R-12）。"""
    total = len(dataset_snapshot["samples"]) * len(targets)
    snapshot = {
        "schema": 2,
        "dataset": dataset_snapshot,
        "rubric": rubric_snapshot,
        "rule_config": rule_config,
        "threshold": 3.0,
    }
    stamp = now_iso()
    with transaction(db_path) as conn:
        cur = conn.execute(
            """INSERT INTO runs
               (dataset_id, rubric_id, parent_run_id, status, concurrency, timeout_seconds,
                retry_count, total, completed, failed, rule_config, snapshot, created_at)
               VALUES (?, ?, ?, 'pending', ?, ?, ?, ?, 0, 0, ?, ?, ?)""",
            (
                dataset_snapshot["id"],
                rubric_snapshot["id"],
                parent_run_id,
                concurrency,
                timeout_seconds,
                retry_count,
                total,
                json.dumps(rule_config, ensure_ascii=False, separators=(",", ":")),
                json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")),
                stamp,
            ),
        )
        run_id = int(cur.lastrowid)
        for target in targets:
            target_cur = conn.execute(
                """INSERT INTO run_targets
                   (run_id, target_id, label, snapshot, metrics, created_at, updated_at)
                   VALUES (?, ?, ?, ?, NULL, ?, ?)""",
                (
                    run_id,
                    target["target_id"],
                    target["label"],
                    json.dumps(target["snapshot"], ensure_ascii=False, separators=(",", ":")),
                    stamp,
                    stamp,
                ),
            )
            run_target_id = int(target_cur.lastrowid)
            conn.executemany(
                """INSERT INTO run_samples
                   (run_id, run_target_id, sample_index, output, status, judge_tags, attempt,
                    created_at, updated_at)
                   VALUES (?, ?, ?, '', 'pending', '[]', 0, ?, ?)""",
                [
                    (run_id, run_target_id, sample_index, stamp, stamp)
                    for sample_index in range(len(dataset_snapshot["samples"]))
                ],
            )
    return run_id


def list_runs(
    db_path: str | Path, *, dataset_id: int | None, status: str | None, page: int, page_size: int
) -> tuple[list[sqlite3.Row], int]:
    conn = connect(db_path)
    try:
        clauses: list[str] = []
        params: list[object] = []
        if dataset_id is not None:
            clauses.append("r.dataset_id = ?")
            params.append(dataset_id)
        if status:
            clauses.append("r.status = ?")
            params.append(status)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        total = int(
            conn.execute("SELECT COUNT(*) AS n FROM runs r" + where, params).fetchone()["n"]
        )
        rows = conn.execute(
            _RUN_SELECT + where + " ORDER BY r.id DESC LIMIT ? OFFSET ?",
            params + [page_size, (page - 1) * page_size],
        ).fetchall()
        return list(rows), total
    finally:
        conn.close()


def get_run(db_path: str | Path, run_id: int) -> sqlite3.Row | None:
    conn = connect(db_path)
    try:
        return conn.execute(_RUN_SELECT + " WHERE r.id = ?", (run_id,)).fetchone()
    finally:
        conn.close()


def get_run_targets(db_path: str | Path, run_id: int) -> list[sqlite3.Row]:
    conn = connect(db_path)
    try:
        return list(
            conn.execute(
                """SELECT id, run_id, target_id, label, snapshot, metrics, created_at, updated_at
                   FROM run_targets WHERE run_id = ? ORDER BY id ASC""",
                (run_id,),
            ).fetchall()
        )
    finally:
        conn.close()


def get_task_context(
    db_path: str | Path, run_id: int, run_target_id: int, sample_index: int
) -> dict | None:
    conn = connect(db_path)
    try:
        row = conn.execute(
            """SELECT s.id AS sample_id, s.status AS sample_status, s.attempt,
                      t.label AS target_label, t.snapshot AS target_snapshot
               FROM run_samples s JOIN run_targets t ON t.id = s.run_target_id
               WHERE s.run_id = ? AND t.id = ? AND s.sample_index = ?""",
            (run_id, run_target_id, sample_index),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    return {
        "sample_id": int(row["sample_id"]),
        "sample_status": row["sample_status"],
        "attempt": int(row["attempt"]),
        "target_label": row["target_label"],
        "target_snapshot": json.loads(row["target_snapshot"]),
    }


def mark_run_running(db_path: str | Path, run_id: int) -> bool:
    with transaction(db_path) as conn:
        cur = conn.execute(
            "UPDATE runs SET status = 'running', started_at = COALESCE(started_at, ?) WHERE id = ? AND status = 'pending'",
            (now_iso(), run_id),
        )
        return cur.rowcount == 1


def mark_sample_running(db_path: str | Path, run_id: int, sample_id: int) -> bool:
    with transaction(db_path) as conn:
        run = conn.execute("SELECT status FROM runs WHERE id = ?", (run_id,)).fetchone()
        if run is None or run["status"] != "running":
            return False
        cur = conn.execute(
            "UPDATE run_samples SET status = 'running', attempt = attempt + 1, updated_at = ? WHERE id = ? AND status = 'pending'",
            (now_iso(), sample_id),
        )
        return cur.rowcount == 1


def finish_sample(
    db_path: str | Path,
    *,
    run_id: int,
    sample_id: int,
    success: bool,
    output: str,
    failure_reason: str | None,
    elapsed_ms: int,
    judge_error: str | None = None,
    rule_result: dict | None = None,
    rule_passed: bool | None = None,
    weighted_score: float | None = None,
    judge_tags: list[str] | None = None,
    judge_scores: list[dict] | None = None,
) -> bool:
    """写入样本结果/规则/裁判分并推进运行计数；全部样本结束时把运行置 succeeded。"""
    stamp = now_iso()
    rule_json = json.dumps(rule_result, ensure_ascii=False, separators=(",", ":")) if rule_result is not None else None
    tags_json = json.dumps(judge_tags or [], ensure_ascii=False, separators=(",", ":"))
    with transaction(db_path) as conn:
        cur = conn.execute(
            """UPDATE run_samples
               SET status = ?, output = ?, failure_reason = ?, judge_error = ?, rule_result = ?,
                   rule_passed = ?, weighted_score = ?, judge_tags = ?, elapsed_ms = ?, updated_at = ?
               WHERE id = ? AND status = 'running'""",
            (
                "succeeded" if success else "failed",
                output,
                failure_reason,
                judge_error,
                rule_json,
                None if rule_passed is None else (1 if rule_passed else 0),
                weighted_score,
                tags_json,
                max(0, elapsed_ms),
                stamp,
                sample_id,
            ),
        )
        if cur.rowcount != 1:
            return False
        if judge_scores:
            conn.execute("DELETE FROM judge_scores WHERE run_sample_id = ?", (sample_id,))
            for position, score in enumerate(judge_scores):
                conn.execute(
                    """INSERT INTO judge_scores
                       (run_sample_id, dimension_key, dimension_name, weight, score, reason, position, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        sample_id,
                        score["key"],
                        score.get("name", score["key"]),
                        float(score.get("weight", 1.0)),
                        int(score["score"]),
                        score.get("reason", ""),
                        position,
                        stamp,
                    ),
                )
        conn.execute(
            "UPDATE runs SET completed = completed + 1, failed = failed + ? WHERE id = ?",
            (0 if success else 1, run_id),
        )
        run = conn.execute("SELECT status, total, completed FROM runs WHERE id = ?", (run_id,)).fetchone()
        if run is not None and run["status"] == "running" and run["completed"] >= run["total"]:
            conn.execute(
                "UPDATE runs SET status = 'succeeded', finished_at = ? WHERE id = ? AND status = 'running'",
                (stamp, run_id),
            )
        return True


def list_run_metric_rows(db_path: str | Path, run_id: int) -> list[sqlite3.Row]:
    conn = connect(db_path)
    try:
        return list(
            conn.execute(
                """SELECT run_target_id, status, rule_result, rule_passed, weighted_score, judge_tags
                   FROM run_samples WHERE run_id = ? ORDER BY id ASC""",
                (run_id,),
            ).fetchall()
        )
    finally:
        conn.close()


def store_run_target_metrics(
    db_path: str | Path, run_id: int, metrics_by_target: dict[int, dict]
) -> None:
    """把各版本指标写入 run_targets.metrics（幂等；key 为 run_targets.id）。"""
    if not metrics_by_target:
        return
    stamp = now_iso()
    with transaction(db_path) as conn:
        for run_target_id, metrics in metrics_by_target.items():
            conn.execute(
                "UPDATE run_targets SET metrics = ?, updated_at = ? WHERE id = ? AND run_id = ?",
                (
                    json.dumps(metrics, ensure_ascii=False, separators=(",", ":")),
                    stamp,
                    int(run_target_id),
                    run_id,
                ),
            )


def run_progress(db_path: str | Path, run_id: int) -> dict | None:
    run = get_run(db_path, run_id)
    if run is None:
        return None
    targets = get_run_targets(db_path, run_id)
    conn = connect(db_path)
    try:
        stats = conn.execute(
            """SELECT run_target_id,
                      SUM(CASE WHEN status = 'succeeded' THEN 1 ELSE 0 END) AS ok,
                      SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS bad,
                      SUM(CASE WHEN status IN ('succeeded','failed') THEN 1 ELSE 0 END) AS done
               FROM run_samples WHERE run_id = ? GROUP BY run_target_id""",
            (run_id,),
        ).fetchall()
    finally:
        conn.close()
    stats_map = {int(row["run_target_id"]): row for row in stats}
    total = int(run["total"])
    completed = int(run["completed"])
    failed = int(run["failed"])
    percent = round(completed / total * 100, 2) if total else 0.0
    target_progress = []
    for target in targets:
        row = stats_map.get(int(target["id"]))
        target_progress.append(
            {
                "label": target["label"],
                "completed": int(row["done"]) if row is not None else 0,
                "failed": int(row["bad"]) if row is not None else 0,
            }
        )
    return {
        "run_id": int(run["id"]),
        "status": run["status"],
        "completed": completed,
        "total": total,
        "failed": failed,
        "percent": percent,
        "started_at": run["started_at"],
        "finished_at": run["finished_at"],
        "targets": target_progress,
        "updated_at": now_iso(),
    }


def cancel_run(db_path: str | Path, run_id: int) -> bool:
    stamp = now_iso()
    with transaction(db_path) as conn:
        cur = conn.execute(
            "UPDATE runs SET status = 'canceled', finished_at = ? WHERE id = ? AND status IN ('pending','running')",
            (stamp, run_id),
        )
        if cur.rowcount != 1:
            return False
        conn.execute(
            "UPDATE run_samples SET status = 'canceled', updated_at = ? WHERE run_id = ? AND status IN ('pending','running')",
            (stamp, run_id),
        )
        return True


def reconcile_interrupted(db_path: str | Path) -> int:
    """启动对账：遗留 pending/running 运行 → interrupted；未完成样本 → canceled（R-13 验收 2）。"""
    stamp = now_iso()
    with transaction(db_path) as conn:
        rows = conn.execute("SELECT id FROM runs WHERE status IN ('pending','running')").fetchall()
        if not rows:
            return 0
        run_ids = [int(row["id"]) for row in rows]
        placeholders = ",".join("?" for _ in run_ids)
        conn.execute(
            "UPDATE runs SET status = 'interrupted', finished_at = ? WHERE id IN (%s)" % placeholders,
            [stamp] + run_ids,
        )
        conn.execute(
            "UPDATE run_samples SET status = 'canceled', updated_at = ? WHERE run_id IN (%s) AND status IN ('pending','running')"
            % placeholders,
            [stamp] + run_ids,
        )
        return len(run_ids)


def rerun_run(db_path: str | Path, run_id: int) -> int | None:
    """基于原运行快照创建新运行（R-13 / Q-11：全量重执行，parent_run_id 指向原运行）。"""
    original = get_run(db_path, run_id)
    if original is None:
        return None
    targets = get_run_targets(db_path, run_id)
    snapshot = json.loads(original["snapshot"])
    rule_config = json.loads(original["rule_config"])
    target_payload = [
        {
            "target_id": target["target_id"],
            "label": target["label"],
            "snapshot": json.loads(target["snapshot"]),
        }
        for target in targets
    ]
    return create_run(
        db_path,
        dataset_snapshot=snapshot["dataset"],
        rubric_snapshot=snapshot["rubric"],
        targets=target_payload,
        rule_config=rule_config,
        concurrency=int(original["concurrency"]),
        timeout_seconds=int(original["timeout_seconds"]),
        retry_count=int(original["retry_count"]),
        parent_run_id=run_id,
    )


def list_run_samples(
    db_path: str | Path,
    run_id: int,
    *,
    target_label: str | None,
    status: str | None,
    page: int,
    page_size: int,
) -> tuple[list[sqlite3.Row], int]:
    conn = connect(db_path)
    try:
        clauses = ["s.run_id = ?"]
        params: list[object] = [run_id]
        if target_label:
            clauses.append("t.label = ?")
            params.append(target_label)
        if status:
            clauses.append("s.status = ?")
            params.append(status)
        where = " WHERE " + " AND ".join(clauses)
        total = int(
            conn.execute(
                "SELECT COUNT(*) AS n FROM run_samples s JOIN run_targets t ON t.id = s.run_target_id" + where,
                params,
            ).fetchone()["n"]
        )
        rows = conn.execute(
            """SELECT s.id, s.run_id, s.run_target_id, t.label AS target_label, s.sample_index,
                      s.output, s.status, s.rule_result, s.rule_passed, s.weighted_score,
                      s.judge_tags, s.judge_error, s.failure_reason, s.attempt, s.elapsed_ms,
                      s.created_at, s.updated_at
               FROM run_samples s JOIN run_targets t ON t.id = s.run_target_id"""
            + where
            + " ORDER BY s.id ASC LIMIT ? OFFSET ?",
            params + [page_size, (page - 1) * page_size],
        ).fetchall()
        return list(rows), total
    finally:
        conn.close()


def list_samples_for_run_target(db_path: str | Path, run_target_id: int) -> list[sqlite3.Row]:
    conn = connect(db_path)
    try:
        return list(
            conn.execute(
                """SELECT id, run_id, run_target_id, sample_index, output, status, rule_passed,
                          weighted_score, judge_tags
                   FROM run_samples WHERE run_target_id = ? ORDER BY sample_index ASC""",
                (run_target_id,),
            ).fetchall()
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# BadCase（T-12）
# ---------------------------------------------------------------------------

BADCASE_LOW_SCORE_THRESHOLD = 3.0

_BADCASE_SELECT = """
SELECT bc.id, bc.run_id, bc.run_sample_id, bc.dataset_id, bc.target_label,
       bc.input, bc.output, bc.reference, bc.tags, bc.note, bc.weighted_score,
       bc.source, bc.created_at, bc.updated_at, d.name AS dataset_name
FROM badcases bc JOIN datasets d ON d.id = bc.dataset_id
"""


def sink_badcases_for_run(db_path: str | Path, run_id: int) -> int:
    """运行 succeeded 后扫描样本自动沉淀 BadCase（去重，幂等）；返回新增条数。"""
    run = get_run(db_path, run_id)
    if run is None or run["status"] != "succeeded":
        return 0
    snapshot = json.loads(run["snapshot"])
    samples = snapshot["dataset"]["samples"]
    targets = {int(target["id"]): target for target in get_run_targets(db_path, run_id)}

    conn = connect(db_path)
    try:
        rows = conn.execute(
            """SELECT id, run_target_id, sample_index, rule_passed, weighted_score, judge_tags, output
               FROM run_samples WHERE run_id = ? ORDER BY id ASC""",
            (run_id,),
        ).fetchall()
    finally:
        conn.close()

    inserted = 0
    stamp = now_iso()
    with transaction(db_path) as conn:
        for row in rows:
            try:
                tags = json.loads(row["judge_tags"]) if row["judge_tags"] else []
            except (TypeError, ValueError):
                tags = []
            score = row["weighted_score"]
            qualifies = (
                (row["rule_passed"] is not None and int(row["rule_passed"]) == 0)
                or (score is not None and float(score) < BADCASE_LOW_SCORE_THRESHOLD)
                or bool(tags)
            )
            if not qualifies:
                continue
            sample_index = int(row["sample_index"])
            if sample_index < 0 or sample_index >= len(samples):
                continue
            sample = samples[sample_index]
            target = targets.get(int(row["run_target_id"]))
            label = target["label"] if target is not None else ""
            cur = conn.execute(
                """INSERT OR IGNORE INTO badcases
                   (run_id, run_sample_id, dataset_id, target_label, input, output, reference,
                    tags, note, weighted_score, source, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', ?, 'auto', ?, ?)""",
                (
                    run_id,
                    row["id"],
                    run["dataset_id"],
                    label,
                    sample.get("input", ""),
                    row["output"],
                    sample.get("reference", ""),
                    json.dumps(tags, ensure_ascii=False, separators=(",", ":")),
                    score,
                    stamp,
                    stamp,
                ),
            )
            inserted += cur.rowcount
    return inserted


def list_badcases(
    db_path: str | Path,
    *,
    dataset_id: int | None,
    run_id: int | None,
    target_label: str | None,
    tag: str | None,
    page: int,
    page_size: int,
) -> tuple[list[sqlite3.Row], int]:
    conn = connect(db_path)
    try:
        clauses: list[str] = []
        params: list[object] = []
        if dataset_id is not None:
            clauses.append("bc.dataset_id = ?")
            params.append(dataset_id)
        if run_id is not None:
            clauses.append("bc.run_id = ?")
            params.append(run_id)
        if target_label:
            clauses.append("bc.target_label = ?")
            params.append(target_label)
        if tag:
            clauses.append("EXISTS (SELECT 1 FROM json_each(bc.tags) WHERE json_each.value = ?)")
            params.append(tag)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        total = int(
            conn.execute("SELECT COUNT(*) AS n FROM badcases bc" + where, params).fetchone()["n"]
        )
        rows = conn.execute(
            _BADCASE_SELECT + where + " ORDER BY bc.id ASC LIMIT ? OFFSET ?",
            params + [page_size, (page - 1) * page_size],
        ).fetchall()
        return list(rows), total
    finally:
        conn.close()


def list_badcases_all(
    db_path: str | Path,
    *,
    dataset_id: int | None,
    run_id: int | None,
    target_label: str | None,
    tag: str | None,
) -> list[sqlite3.Row]:
    rows, _total = list_badcases(
        db_path,
        dataset_id=dataset_id,
        run_id=run_id,
        target_label=target_label,
        tag=tag,
        page=1,
        page_size=1_000_000,
    )
    return rows


def get_badcase(db_path: str | Path, badcase_id: int) -> sqlite3.Row | None:
    conn = connect(db_path)
    try:
        return conn.execute(_BADCASE_SELECT + " WHERE bc.id = ?", (badcase_id,)).fetchone()
    finally:
        conn.close()


def top_badcases_for_run(db_path: str | Path, run_id: int, limit: int = 5) -> list[sqlite3.Row]:
    conn = connect(db_path)
    try:
        return list(
            conn.execute(
                _BADCASE_SELECT
                + " WHERE bc.run_id = ? ORDER BY (bc.weighted_score IS NULL) ASC, bc.weighted_score ASC, bc.id ASC LIMIT ?",
                (run_id, limit),
            ).fetchall()
        )
    finally:
        conn.close()


def update_badcase(
    db_path: str | Path, badcase_id: int, *, tags: list[str] | None, note: str | None
) -> sqlite3.Row | None:
    assignments: list[str] = []
    values: list[object] = []
    if tags is not None:
        assignments.append("tags = ?")
        values.append(json.dumps(tags, ensure_ascii=False, separators=(",", ":")))
    if note is not None:
        assignments.append("note = ?")
        values.append(note)
    if not assignments:
        return get_badcase(db_path, badcase_id)
    assignments.append("updated_at = ?")
    values.extend([now_iso(), badcase_id])
    with transaction(db_path) as conn:
        conn.execute(
            "UPDATE badcases SET %s WHERE id = ?" % ", ".join(assignments), values
        )
    return get_badcase(db_path, badcase_id)

