# 数据库设计 · 轻量化评测中台

> 版本：v1.0｜日期：2026-12-04｜门禁：G3（T-03）｜状态：设计已交付，待架构师验收
> 依据：`requirements.md` v1.2（R-01…R-17，Q-01…Q-11 已裁决）；技术基线见 `AGENTS.md` 与 `conventions.md`。
> 技术：SQLite 3.45.3（Python 3.12.7 内置，已实测 `json_valid` 可用）；标准库 `sqlite3`、手写 schema、不用 ORM。
> 文件：正式库 `data/app.db`（不入库）；测试使用 `create_app(db_path=<临时文件>)` 注入临时库。

## 1. 设计总则

1. **连接规范**（每个连接建立后立即执行）：`PRAGMA foreign_keys = ON;`、`PRAGMA busy_timeout = 5000;`；初始化时对主库执行一次 `PRAGMA journal_mode = WAL;`（提高运行中进度轮询与写入的并发读性能，R-14）。
2. **类型**：主键 `INTEGER PRIMARY KEY AUTOINCREMENT`；布尔用 `INTEGER` + `CHECK (x IN (0,1))`；枚举用 `TEXT` + `CHECK (x IN (...))`；时间用 `TEXT`，格式 ISO 8601 带时区（如 `2026-12-04T02:15:13+08:00`），**由应用写入**（不用 SQLite 默认本地时间，避免时区不确定）；JSON 用 `TEXT` + `CHECK (json_valid(x))`。
3. **外键一律 `ON DELETE RESTRICT`**：被运行引用的数据不可删除（R-12 验收 3 要求 409 且原有数据保留）；运行、样本结果、裁判分不提供删除接口。
4. **约束是最后防线**：应用层先校验并返回 `requirements.md` §6 的原句；数据库 CHECK/UNIQUE/FK 兜底，`sqlite3.IntegrityError` 按 §6 映射（见 §6）。
5. **事务**：批量导入样本、创建运行（run + run_targets + 全部 pending run_samples）、BadCase 批量沉淀、Rubric 全量保存均为单事务；失败回滚（R-12 验收 2）。
6. **历史不可变**：run 启动时冻结快照（§4.1）；`run_samples` / `judge_scores` 创建后只更新自身状态与结果字段，不回写历史；人工修改 BadCase 不触发指标重算（R-06）。
7. **命名**：表名复数 `snake_case`；字段 `snake_case`；索引 `idx_<表>_<用途>`；约束显式命名不强制（SQLite 匿名约束足够），但错误映射按「表 + 列」识别。

## 2. 表清单与关系

| # | 表 | 用途 | 主要关联 |
|---|---|---|---|
| 1 | `schema_version` | schema 版本与迁移记录 | 无 |
| 2 | `datasets` | 数据集 | 1:N `samples`、1:N `runs` |
| 3 | `samples` | 样本（input/reference/metadata） | N:1 `datasets` |
| 4 | `rubrics` | Rubric（含评判提示词） | 1:N `rubric_dimensions`、1:N `runs` |
| 5 | `rubric_dimensions` | 维度（名称/说明/权重/1–5 锚点/启用） | N:1 `rubrics` |
| 6 | `targets` | 评测版本（provider/模型/Prompt/参数） | 1:N `run_targets` |
| 7 | `runs` | 一次批量评测（含快照与状态机） | 1:N `run_targets`、1:N `run_samples`、1:N `badcases` |
| 8 | `run_targets` | 运行内每个版本的配置快照与指标 | N:1 `runs`、N:1 `targets` |
| 9 | `run_samples` | 每版本每样本的执行结果 | N:1 `runs`、N:1 `run_targets` |
| 10 | `judge_scores` | 裁判逐维度分数与理由 | N:1 `run_samples` |
| 11 | `badcases` | 自动沉淀的坏样本 | N:1 `runs`、`run_samples`、`datasets` |
| 12 | `settings` | KV 配置（含本地 API key） | 无 |

```mermaid
erDiagram
    datasets ||--o{ samples : "包含"
    datasets ||--o{ runs : "被评测"
    rubrics ||--o{ rubric_dimensions : "包含"
    rubrics ||--o{ runs : "被评测"
    targets ||--o{ run_targets : "被引用"
    runs ||--o{ run_targets : "包含"
    runs ||--o{ run_samples : "包含"
    run_targets ||--o{ run_samples : "产生"
    run_samples ||--o{ judge_scores : "包含"
    runs ||--o{ badcases : "沉淀"
    run_samples ||--o{ badcases : "沉淀"
```

## 3. 表定义（DDL）

> 以下 DDL 按顺序执行；全部使用 `IF NOT EXISTS` 保证幂等（R-10 验收 3）。`--` 后为字段说明。

### 3.1 schema_version

```sql
CREATE TABLE IF NOT EXISTS schema_version (
  id          INTEGER PRIMARY KEY CHECK (id = 1),      -- 单行表
  version     INTEGER NOT NULL,                        -- 当前 schema 版本，初始 1（R-10、R-12 迁移幂等）
  applied_at  TEXT NOT NULL                            -- 迁移执行时间 ISO 8601 +08:00
);
```

### 3.2 datasets

```sql
CREATE TABLE IF NOT EXISTS datasets (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  name        TEXT NOT NULL UNIQUE
              CHECK (length(trim(name)) BETWEEN 1 AND 50),   -- R-01 名称 1–50 字、全局唯一
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_datasets_updated ON datasets(updated_at DESC);
```

### 3.3 samples

```sql
CREATE TABLE IF NOT EXISTS samples (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  dataset_id  INTEGER NOT NULL REFERENCES datasets(id) ON DELETE RESTRICT,
  position    INTEGER NOT NULL DEFAULT 0,                    -- 导入/创建顺序，用于稳定展示
  input       TEXT NOT NULL
              CHECK (length(trim(input)) BETWEEN 1 AND 10000),  -- R-01 input 必填 1–10000 字
  reference   TEXT NOT NULL DEFAULT ''
              CHECK (length(reference) <= 10000),               -- R-01 reference 可选 ≤10000 字
  metadata    TEXT NOT NULL DEFAULT '{}'
              CHECK (json_valid(metadata) AND json_type(metadata) = 'object'
                     AND length(metadata) <= 10000),             -- R-01 metadata 必须是 JSON 对象
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_samples_dataset ON samples(dataset_id, position, id);
```

### 3.4 rubrics

```sql
CREATE TABLE IF NOT EXISTS rubrics (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  name         TEXT NOT NULL UNIQUE
               CHECK (length(trim(name)) BETWEEN 1 AND 50),  -- R-02 Rubric 名称唯一
  judge_prompt TEXT NOT NULL DEFAULT '',                    -- R-02 评判提示词可编辑
  is_builtin   INTEGER NOT NULL DEFAULT 0 CHECK (is_builtin IN (0,1)),  -- 默认五维=1
  created_at   TEXT NOT NULL,
  updated_at   TEXT NOT NULL
);
```

### 3.5 rubric_dimensions

```sql
CREATE TABLE IF NOT EXISTS rubric_dimensions (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  rubric_id   INTEGER NOT NULL REFERENCES rubrics(id) ON DELETE RESTRICT,
  position    INTEGER NOT NULL DEFAULT 0,
  name        TEXT NOT NULL
              CHECK (length(trim(name)) BETWEEN 1 AND 30),   -- R-02 维度名 1–30 字
  description TEXT NOT NULL DEFAULT '',
  weight      REAL NOT NULL CHECK (weight > 0),              -- R-02 权重大于 0
  anchor_1    TEXT NOT NULL CHECK (length(trim(anchor_1)) > 0),  -- R-02 1 分锚点
  anchor_2    TEXT NOT NULL CHECK (length(trim(anchor_2)) > 0),  -- 2 分锚点
  anchor_3    TEXT NOT NULL CHECK (length(trim(anchor_3)) > 0),  -- 3 分锚点
  anchor_4    TEXT NOT NULL CHECK (length(trim(anchor_4)) > 0),  -- 4 分锚点
  anchor_5    TEXT NOT NULL CHECK (length(trim(anchor_5)) > 0),  -- 5 分锚点
  enabled     INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0,1)),  -- R-02 启用/停用
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL,
  UNIQUE (rubric_id, name)                                   -- R-02 同一 Rubric 内维度名唯一
);
CREATE INDEX IF NOT EXISTS idx_rubric_dimensions_rubric ON rubric_dimensions(rubric_id, position, id);
```

### 3.6 targets

```sql
CREATE TABLE IF NOT EXISTS targets (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  label         TEXT NOT NULL UNIQUE
                CHECK (label GLOB '[A-Z]*' AND length(label) BETWEEN 1 AND 4),  -- R-03 A/B/C… 自动递增
  provider      TEXT NOT NULL CHECK (provider IN ('ollama','openai_compatible')),  -- R-03 双 provider
  base_url      TEXT NOT NULL CHECK (length(trim(base_url)) BETWEEN 1 AND 500),
  model         TEXT NOT NULL CHECK (length(trim(model)) BETWEEN 1 AND 200),
  system_prompt TEXT NOT NULL DEFAULT '',
  temperature   REAL NOT NULL DEFAULT 0.7 CHECK (temperature BETWEEN 0 AND 2),     -- R-03 温度 0–2
  max_tokens    INTEGER CHECK (max_tokens IS NULL OR max_tokens > 0),
  status        TEXT NOT NULL DEFAULT 'untested'
                CHECK (status IN ('untested','available','unreachable')),          -- 未测试/可用/连接失败
  last_test_at  TEXT,
  last_test_error TEXT NOT NULL DEFAULT '',
  created_at    TEXT NOT NULL,
  updated_at    TEXT NOT NULL
);
```

### 3.7 runs

```sql
CREATE TABLE IF NOT EXISTS runs (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  dataset_id      INTEGER NOT NULL REFERENCES datasets(id) ON DELETE RESTRICT,
  rubric_id       INTEGER NOT NULL REFERENCES rubrics(id) ON DELETE RESTRICT,
  parent_run_id   INTEGER REFERENCES runs(id) ON DELETE RESTRICT,   -- 「重跑」来源运行（R-13、Q-11）
  status          TEXT NOT NULL DEFAULT 'pending'
                  CHECK (status IN ('pending','running','succeeded','failed','canceled','interrupted')),  -- R-04/R-13
  concurrency     INTEGER NOT NULL DEFAULT 2 CHECK (concurrency BETWEEN 1 AND 3),   -- R-04/R-13
  timeout_seconds INTEGER NOT NULL DEFAULT 60 CHECK (timeout_seconds BETWEEN 1 AND 600),  -- R-04
  retry_count     INTEGER NOT NULL DEFAULT 1 CHECK (retry_count BETWEEN 0 AND 3),   -- R-04
  total           INTEGER NOT NULL CHECK (total BETWEEN 1 AND 5000),                -- 快照样本数
  completed       INTEGER NOT NULL DEFAULT 0 CHECK (completed >= 0 AND completed <= total),
  failed          INTEGER NOT NULL DEFAULT 0 CHECK (failed >= 0 AND failed <= completed),
  rule_config     TEXT NOT NULL
                  CHECK (json_valid(rule_config) AND json_type(rule_config) = 'object'),  -- R-04/R-05 运行级规则参数
  snapshot        TEXT NOT NULL
                  CHECK (json_valid(snapshot) AND json_type(snapshot) = 'object'),        -- §4.1 冻结快照
  error_message   TEXT,                                                             -- 运行级失败原因（可读，不含 key）
  created_at      TEXT NOT NULL,
  started_at      TEXT,
  finished_at     TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_status  ON runs(status, id DESC);
CREATE INDEX IF NOT EXISTS idx_runs_dataset ON runs(dataset_id, id DESC);
```

### 3.8 run_targets（补充表，理由见 §4.1）

```sql
CREATE TABLE IF NOT EXISTS run_targets (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id     INTEGER NOT NULL REFERENCES runs(id) ON DELETE RESTRICT,
  target_id  INTEGER NOT NULL REFERENCES targets(id) ON DELETE RESTRICT,
  label      TEXT NOT NULL,                                   -- 版本标识快照（R-03、R-04）
  snapshot   TEXT NOT NULL
             CHECK (json_valid(snapshot) AND json_type(snapshot) = 'object'),  -- 版本配置冻结快照（R-03、R-04）
  metrics    TEXT
             CHECK (metrics IS NULL OR (json_valid(metrics) AND json_type(metrics) = 'object')),  -- 完成后写入五指标+综合分（R-06、R-08）
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (run_id, label)
);
CREATE INDEX IF NOT EXISTS idx_run_targets_run ON run_targets(run_id, id);
```

> 补充理由：R-04/R-06/R-08 需要「按版本聚合指标、按版本对比」；把版本快照与指标独立成表，避免在 `runs.snapshot` 的 JSON 里反复解析与更新，也让 `run_samples` 能按 `run_target_id` 分组查询。表仍受 `targets` 外键 RESTRICT 保护，保证 R-03「被运行引用不能删除」。

### 3.9 run_samples

```sql
CREATE TABLE IF NOT EXISTS run_samples (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id         INTEGER NOT NULL REFERENCES runs(id) ON DELETE RESTRICT,
  run_target_id  INTEGER NOT NULL REFERENCES run_targets(id) ON DELETE RESTRICT,
  sample_index   INTEGER NOT NULL CHECK (sample_index >= 0),  -- 对应 runs.snapshot.dataset.samples[].index
  output         TEXT NOT NULL DEFAULT '',                    -- 模型原始输出（失败时可为空串）
  status         TEXT NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending','running','succeeded','failed','canceled')),  -- R-05/R-13
  rule_result    TEXT
                 CHECK (rule_result IS NULL OR (json_valid(rule_result) AND json_type(rule_result) = 'object')),  -- 规则检查逐项结果
  rule_passed    INTEGER CHECK (rule_passed IS NULL OR rule_passed IN (0,1)),  -- 全部规则检查是否通过（R-06）
  weighted_score REAL CHECK (weighted_score IS NULL OR (weighted_score >= 1 AND weighted_score <= 5)),  -- S（R-06）
  judge_tags     TEXT NOT NULL DEFAULT '[]'
                 CHECK (json_valid(judge_tags) AND json_type(judge_tags) = 'array'),  -- 裁判标签数组（R-05/R-06/R-07）
  judge_error    TEXT,                                        -- 裁判最终失败原因；成功为 NULL（R-05）
  failure_reason TEXT,                                        -- 模型调用/执行失败原因（脱敏，R-05/R-13）
  attempt        INTEGER NOT NULL DEFAULT 0 CHECK (attempt >= 0),  -- 模型调用尝试次数（含重试）
  elapsed_ms     INTEGER CHECK (elapsed_ms IS NULL OR elapsed_ms >= 0),
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL,
  UNIQUE (run_target_id, sample_index)                        -- 同版本同样本只有一行（R-13 验收 3：无重复执行）
);
CREATE INDEX IF NOT EXISTS idx_run_samples_run ON run_samples(run_id, status);
CREATE INDEX IF NOT EXISTS idx_run_samples_target ON run_samples(run_target_id, sample_index);
```

> input / reference / metadata **不重复存于本表**：历史输入以 `runs.snapshot.dataset.samples[sample_index]` 为唯一来源（冻结后不受样本编辑影响）。理由：样本正文最长 10000 字，若每版本复制会产生 1–5 倍冗余；执行与展示时服务端读一次快照即可。`badcases` 因需独立导出，才复制 input/output 正文。

### 3.10 judge_scores

```sql
CREATE TABLE IF NOT EXISTS judge_scores (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  run_sample_id INTEGER NOT NULL REFERENCES run_samples(id) ON DELETE RESTRICT,
  dimension_key TEXT NOT NULL,                                -- 快照维度键：dim-<rubric_dimensions.id>（R-05）
  dimension_name TEXT NOT NULL,                               -- 维度名快照（R-05）
  weight        REAL NOT NULL CHECK (weight > 0),             -- 权重快照（R-06 加权复算）
  score         INTEGER NOT NULL CHECK (score BETWEEN 1 AND 5), -- Q-05 仅整数 1–5（R-05、R-06）
  reason        TEXT NOT NULL DEFAULT '',                     -- 该维度理由
  position      INTEGER NOT NULL DEFAULT 0,
  created_at    TEXT NOT NULL,
  UNIQUE (run_sample_id, dimension_key)                       -- 每样本每维度一行
);
CREATE INDEX IF NOT EXISTS idx_judge_scores_sample ON judge_scores(run_sample_id, position, id);
```

### 3.11 badcases

```sql
CREATE TABLE IF NOT EXISTS badcases (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id         INTEGER NOT NULL REFERENCES runs(id) ON DELETE RESTRICT,
  run_sample_id  INTEGER NOT NULL REFERENCES run_samples(id) ON DELETE RESTRICT,
  dataset_id     INTEGER NOT NULL REFERENCES datasets(id) ON DELETE RESTRICT,
  target_label   TEXT NOT NULL,                               -- 版本标识快照
  input          TEXT NOT NULL,                               -- 输入正文快照（导出用）
  output         TEXT NOT NULL DEFAULT '',                    -- 输出正文快照（导出用）
  reference      TEXT NOT NULL DEFAULT '',                    -- 参考答案快照（导出用）
  tags           TEXT NOT NULL DEFAULT '[]'
                 CHECK (json_valid(tags) AND json_type(tags) = 'array'),  -- 合法标签集由应用层校验（R-07）
  note           TEXT NOT NULL DEFAULT '',
  weighted_score REAL CHECK (weighted_score IS NULL OR (weighted_score >= 1 AND weighted_score <= 5)),
  source         TEXT NOT NULL DEFAULT 'auto' CHECK (source IN ('auto','manual')),
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL,
  UNIQUE (run_id, run_sample_id)                              -- R-07 去重键：同一 run + 样本只入库一次
);
CREATE INDEX IF NOT EXISTS idx_badcases_dataset ON badcases(dataset_id, id DESC);
CREATE INDEX IF NOT EXISTS idx_badcases_target  ON badcases(target_label, id DESC);
CREATE INDEX IF NOT EXISTS idx_badcases_run     ON badcases(run_id, id);
```

> 合法标签集（幻觉 / 逻辑错误 / 理解偏差 / 多轮断裂 / 格式违规 / 越权）无法用单行 CHECK 表达数组元素（SQLite CHECK 不支持子查询）。设计为：应用层校验合法集，DB 只保证 JSON 数组；`docs/specs/judge-contract.md` 与 `api-errors`（E-47）定义非法标签的 422 行为。

### 3.12 settings

```sql
CREATE TABLE IF NOT EXISTS settings (
  key        TEXT PRIMARY KEY
             CHECK (key IN ('ollama_base_url','ollama_model','openai_base_url','openai_model','openai_api_key')),  -- R-10 配置键白名单
  value      TEXT NOT NULL DEFAULT '',
  is_secret  INTEGER NOT NULL DEFAULT 0
             CHECK ((key = 'openai_api_key' AND is_secret = 1) OR (key <> 'openai_api_key' AND is_secret = 0)),  -- R-10 key 掩码、R-16 不泄露
  updated_at TEXT NOT NULL
);
```

> 读取掩码规则（R-10）：`openai_api_key` 永不返回原文；长度 > 4 时返回 `'****' || substr(value, -4)`，长度 ≤ 4 时返回 `'****'`；无值时返回空串。日志与错误响应禁止输出完整 key（R-16）。

## 4. 关键设计

### 4.1 运行快照（R-02 / R-03 / R-04）

**结论：用 JSON 快照列，不建快照表。**

- `runs.snapshot`：冻结「数据集样本 + Rubric 维度/权重/锚点/评判提示词 + 运行级规则参数 + 阈值 T=3.0」；
- `run_targets.snapshot`：冻结每个版本的 provider/base_url/model/System Prompt/temperature/max_tokens。

理由：快照只被「执行、报告、复算、历史详情」读取，从不按内部字段过滤；JSON 列使「一次运行 = 一行」、创建事务简单、不产生 5×样本数的重复行。代价是无法用 SQL 直接筛选快照字段（不需要），且快照体积随数据集增大（最坏 5000 条 × 10000 字 ≈ 50MB；v1 可接受，记录为已知限制）。

结构（字段名固定，实现按此读写）：

```json
{
  "schema": 1,
  "dataset": {
    "id": 1,
    "name": "示例-中文指令",
    "samples": [
      { "index": 0, "sample_id": 1, "input": "……", "reference": "……", "metadata": {} }
    ]
  },
  "rubric": {
    "id": 1,
    "name": "默认五维",
    "judge_prompt": "……",
    "dimensions": [
      { "key": "dim-1", "name": "指令跟随", "description": "……", "weight": 20,
        "anchors": { "1": "……", "2": "……", "3": "……", "4": "……", "5": "……" }, "enabled": true }
    ]
  },
  "rule_config": {
    "non_empty": true, "max_length": null, "require_json": false,
    "must_include": [], "forbidden_words": [], "reference_match": "none"
  },
  "threshold": 3.0
}
```

冻结时机：创建运行的事务内，按 `dataset_id` / `rubric_id` / `target_ids` 读取当前数据生成快照，随后写 `runs`、`run_targets`、全部 `run_samples(status='pending')`。此后编辑数据集 / Rubric / 版本均不影响该运行（R-02 验收 3、R-03、R-04）。

### 4.2 judge_scores：一行一维度（R-05 / R-06）

选择 `run_sample_id + dimension_key` 一行一维度，而不是把分数塞进 JSON：

- 每维度分数、理由可独立查询/断言，`UNIQUE(run_sample_id, dimension_key)` 防止重复打分；
- 加权分可在 SQL 层直接复算：`S = SUM(score * weight) / SUM(weight)`（仅存启用维度，见 R-06 公式）；
- 测试可直接按 `score BETWEEN 1 AND 5` 的 CHECK 与行数断言「每启用维度恰好一行」；
- 维度名与权重在行内冗余快照（`dimension_name` / `weight`），编辑 Rubric 后历史复算仍正确。

### 4.3 badcases（R-07）

- 去重键 `UNIQUE(run_id, run_sample_id)`：同一运行同一样本只沉淀一次，重复执行沉淀不新增；
- 触发条件（应用层判定）：S < 3.0、任一规则检查失败、`judge_tags` 非空；
- `tags` 为 JSON 数组，可人工改标签/备注；修改不回写 `run_samples` / 指标（R-06）；
- 导出 JSON/CSV 时复制 `input/output/reference`（本表已有快照，不依赖运行快照）。

### 4.4 settings（R-10）

- KV 单表；key 白名单见 CHECK；
- 保存时 `openai_api_key` 只写本表，返回一律掩码；
- 应用日志对 `value` 做脱敏（`****` + 后 4 位）；错误信息不回显请求体原文（R-16）。

### 4.5 状态与枚举

| 字段 | 合法值 | 中文显示 | 规则 |
|---|---|---|---|
| `runs.status` | `pending` / `running` / `succeeded` / `failed` / `canceled` / `interrupted` | 排队中 / 运行中 / 已完成 / 已失败 / 已取消 / 已中断 | R-04、R-13；状态机见 `specs/run-lifecycle.md` |
| `run_samples.status` | `pending` / `running` / `succeeded` / `failed` / `canceled` | —（样本级，页面用「成功 / 失败（原因）」） | R-05、R-13；`succeeded` = 模型调用成功且裁判评分完成 |
| `targets.status` | `untested` / `available` / `unreachable` | 未测试 / 可用 / 连接失败 | R-03 |
| `badcases.source` | `auto` / `manual` | 自动 / 人工 | R-07 |
| 标签合法集 | 幻觉 / 逻辑错误 / 理解偏差 / 多轮断裂 / 格式违规 / 越权 | 同左 | R-05、R-06、R-07（含 Q-06 裁决） |
| `rule_config` 结构 | `non_empty: bool`、`max_length: int|null`、`require_json: bool`、`must_include: {mode: keyword\|regex, value: str}[]`、`forbidden_words: str[]`、`reference_match: none\|exact\|contains` | — | R-05；结构在 `api-design.md` §5.2 与 `specs/judge-contract.md` 展开 |

## 5. 索引与查询场景

| 索引 | 支撑查询 | 适用 R |
|---|---|---|
| `datasets.name` UNIQUE | 新建/重名校验、详情 | R-01 |
| `idx_datasets_updated` | 数据集列表按更新时间倒序 | R-01 |
| `idx_samples_dataset` | 数据集详情样本列表、导入后计数 | R-01 |
| `rubrics.name` UNIQUE | 重名校验 | R-02 |
| `idx_rubric_dimensions_rubric` | Rubric 详情按 position 展示维度 | R-02 |
| `targets.label` UNIQUE | 版本列表顺序与复制 | R-03 |
| `idx_runs_status` | 运行列表按状态筛选、重启对账扫描 running | R-04、R-13 |
| `idx_runs_dataset` | 按数据集筛选运行 | R-04 |
| `idx_run_targets_run` | 运行详情按版本聚合指标 | R-04、R-06、R-08 |
| `idx_run_samples_run` | 进度统计、样本结果列表、取消后停止写入 | R-04、R-13 |
| `idx_run_samples_target` | 按版本复算指标 / 下钻 | R-06、R-08 |
| `idx_judge_scores_sample` | 样本详情逐维度分、加权复算 | R-05、R-06 |
| `idx_badcases_dataset` / `idx_badcases_target` / `idx_badcases_run` | BadCase 筛选与导出 | R-07 |

## 6. 错误码映射（IntegrityError / 业务异常 → HTTP）

应用层先做完整校验（返回 §6 原句）；以下为数据库约束兜底映射，`data=null`：

| 来源 | 触发 | HTTP | code | message（requirements §6） |
|---|---|---|---|---|
| 业务校验 | 名称/长度/JSON/枚举/上限/状态机等 | 422 | 422 | 见 §6 对应 E-xx |
| `datasets.name` UNIQUE | 新建/重命名重名 | 409 | 409 | 数据集名称已存在 |
| `rubrics.name` UNIQUE | 新建/重命名重名 | 409 | 409 | Rubric 名称已存在 |
| `rubric_dimensions(rubric_id,name)` UNIQUE | 同 Rubric 维度重名 | 409 | 409 | 同一 Rubric 内维度名称已存在 |
| `targets.label` UNIQUE | 版本标识生成冲突（应用自动重试一次） | 409 | 409 | 数据冲突，请检查输入 |
| `datasets` FK RESTRICT | 删除被 runs 引用的数据集 | 409 | 409 | 该数据集已被评测运行引用，不能删除 |
| `rubrics` FK RESTRICT | 删除被 runs 引用的 Rubric | 409 | 409 | 该 Rubric 已被评测运行引用，不能删除 |
| `targets` FK RESTRICT | 删除被 run_targets 引用的版本 | 409 | 409 | 该评测目标已被运行引用，不能删除 |
| `runs` FK RESTRICT | 删除被引用的运行（无删除接口，防误删） | 409 | 409 | 数据冲突，请检查输入 |
| 其它 `IntegrityError` | CHECK 被绕过等未知冲突 | 409 | 409 | 数据冲突，请检查输入 |
| 记录不存在（查询后判断） | 任何 `{id}` 路径 | 404 | 404 | 见 §6 对应 E-xx |

## 7. 初始化、迁移与重建（R-10 验收 3）

1. 启动时 `create_app(db_path=...)` 内执行 `init_db()`：连接 → `PRAGMA foreign_keys=ON` → `PRAGMA busy_timeout=5000` → `PRAGMA journal_mode=WAL`（首次）→ 按 §3 顺序执行 `CREATE TABLE IF NOT EXISTS` / `CREATE INDEX IF NOT EXISTS`。
2. `schema_version` 单行：不存在则 `INSERT (id=1, version=1, applied_at=now)`；存在则校验 `version <= 1`，不匹配则启动失败并给出可读错误（不静默改库）。
3. 内置「默认五维」Rubric：初始化时若 `rubrics.name='默认五维'` 不存在则插入（含 5 维度、权重各 20、锚点示例、`is_builtin=1`），幂等。
4. 示例资产（`docs/examples/`）**不在启动时导入**，只由 `POST /api/seed` 触发（R-11）；重复调用返回 200 + 「示例数据已导入」且不产生重复记录。
5. 不执行 `DROP`；删除 `data/app.db` 后重启会重建空库（R-10 验收 3），不产生 `.bak` 文件。
6. 测试库：`create_app(db_path=<tmp>)` 独立建表，测试结束删除临时文件（R-15）。
7. schema 版本：当前 **v2**；v1→v2 迁移为 `ALTER TABLE run_samples ADD COLUMN failure_reason TEXT`，启动时在版本校验后自动执行并更新 `schema_version`（幂等，R-10 验收 3）。
8. 删除语义（T-06/T-07 实现明确）：删除数据集 / Rubric 时，应用层先删除其子资源（`samples` / `rubric_dimensions`）再删除主记录；若主记录仍被 `runs` 引用，外键 `RESTRICT` 使删除失败并返回 409（R-01 / R-02 / R-12）。
9. BadCase 自动沉淀（T-12）：运行 `succeeded` 后扫描样本，命中 `weighted_score < 3.0` 或 `rule_passed = 0` 或 `judge_tags` 非空即入库；`UNIQUE(run_id, run_sample_id)` 去重（重复执行不重复）；人工改标签/备注只更新 `badcases`，不回写历史运行指标（R-06 / R-07）。

## 8. 验收对应（G5 测试将逐条落地）

| 设计点 | 对应测试 | 适用 R |
|---|---|---|
| 建表/索引/幂等迁移 | 临时库建表两次、删库重建 | R-10、R-12 |
| 批量导入事务回滚 | 非法第 2 条 → 样本数不变 | R-01、R-12 |
| FK RESTRICT | 删除被引用数据集/Rubric/版本 → 409 且记录仍在 | R-01、R-02、R-03、R-12 |
| 快照冻结 | 运行后改 Rubric/版本，历史运行详情不变 | R-02、R-03、R-04 |
| judge_scores 复算 | 按行加权复算 = 接口指标 | R-05、R-06 |
| BadCase 去重 | 同一运行重复沉淀不新增 | R-07 |
| 报告数据来源 | 报告生成的指标与参数读取 `runs` / `run_targets` / `runs.snapshot`，不落盘 | R-09 |
| settings 掩码 | 读取仅 `****` + 后 4 位，无原文 | R-10、R-16 |

## 9. 变更记录

| 日期 | 变更 | 原因 |
|---|---|---|
| 2026-12-04 | 初版：12 张表 DDL、快照/judge_scores/badcases/settings 设计、索引与错误映射、迁移策略 | G3（T-03） |
