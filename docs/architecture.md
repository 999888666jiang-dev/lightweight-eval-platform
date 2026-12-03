# 架构设计 · 轻量化评测中台

> 版本：v1.0｜日期：2026-12-04｜门禁：G3（T-03）｜状态：设计已交付，待架构师验收
> 依据：`requirements.md` v1.2、`database-design.md`、`api-design.md`、`specs/`、`AGENTS.md`。
> 形态：本机单进程 Web 应用，FastAPI 同源托管前端构建产物，仅监听 `127.0.0.1`（R-16）。

## 1. 总体架构

```mermaid
flowchart LR
  subgraph Browser["浏览器（同源，仅 127.0.0.1）"]
    UI["Vue 3 SPA（frontend/dist）"]
  end
  subgraph Server["FastAPI 单进程"]
    APP["app.py 应用工厂 + 路由 + 校验"]
    STATIC["静态托管 /（dist）"]
    RUN["runner.py 队列 + worker 状态机"]
    SCORE["scoring.py 规则检查 + Judge"]
    MET["metrics.py 五指标 + 综合分"]
    REP["report.py Markdown 报告"]
    SEED["seed.py 示例资产导入"]
    LLM["llm.py 双链路适配器"]
  end
  DB[("SQLite data/app.db")]
  OLL["Ollama 本地"]
  REM["OpenAI 兼容远程"]
  UI -->|"相对路径 /api/..."| APP
  STATIC --> UI
  APP --> DB
  APP --> RUN
  APP --> REP
  APP --> SEED
  RUN --> SCORE
  RUN --> LLM
  SCORE --> LLM
  LLM --> OLL
  LLM --> REM
  RUN --> MET
  MET --> DB
  RUN --> DB
  SCORE --> DB
  REP --> DB
  SEED --> DB
```

## 2. 数据流说明

1. **页面与接口同源**：浏览器打开 `http://127.0.0.1:<port>/`，FastAPI 返回 `frontend/dist/index.html` 与静态资源；前端用相对路径 `/api/...` 请求，不配置跨域（R-16）。
2. **配置与资产**：设置（含本地 key）写 SQLite；示例资产由 `POST /api/seed` 从 `docs/examples/` 读取并入库（R-10/R-11）。
3. **发起评测**：`POST /api/runs` 在一个事务内读取数据集 / Rubric / 版本，生成冻结快照并写入 `runs`、`run_targets` 与全部 `run_samples(pending)`，随后把运行入队（R-04）。
4. **后台执行**：worker 线程从队列取样本任务 → 调模型（`llm.py`，超时 + 重试）→ 规则检查（`scoring.py`）→ 裁判调用（同适配器）→ 写 `run_samples` / `judge_scores`；进度可轮询（R-05/R-13）。
5. **汇总与产出**：运行完成后 `metrics.py` 按冻结权重聚合五指标与综合分写入 `run_targets.metrics`；对比接口读指标；报告接口按需生成 Markdown，不落盘（R-06/R-08/R-09）。
6. **重启对账**：启动时把遗留 `pending/running` 运行置 `interrupted`、未完成样本置 `canceled`，保留已完成结果（R-13）。

## 3. 模块清单

| 模块 | 职责 | 主要接口 / 表 | 适用 R |
|---|---|---|---|
| `backend/app.py` | `create_app()` 应用工厂；路由、请求校验、统一响应与错误映射；静态托管；依赖注入 | 全部 `/api/*` | R-15、R-16 |
| `backend/db.py` | 连接（`foreign_keys=ON`/`busy_timeout`/WAL）、schema 与幂等迁移、查询封装、事务上下文 | 全部表（`database-design.md`） | R-10、R-12 |
| `backend/llm.py` | 双链路适配器：Ollama `POST /api/chat`、OpenAI 兼容 `POST /chat/completions`；探活（`/api/tags`，3 秒 + 模型存在）；超时/重试；错误可读且脱敏 | 读 `targets` / `settings` | R-03、R-05、R-10、Q-08 |
| `backend/runner.py` | 单进程 `queue.Queue` + 固定 worker 线程池；运行状态机、进度、取消、重启对账、重跑 | `runs` / `run_targets` / `run_samples` | R-04、R-13、R-14 |
| `backend/scoring.py` | 规则检查（6 类）；Judge 提示词组装、JSON 契约校验、解析降级；BadCase 沉淀判定 | `run_samples` / `judge_scores` / `badcases` | R-05、R-07 |
| `backend/metrics.py` | 五指标与综合分唯一公式、舍入、`Nvalid=0` 处理、对比雷达归一化 | `run_targets.metrics`、`api-design` §3.1 | R-06、R-08 |
| `backend/report.py` | Markdown 报告生成（6 段）与下载文件名规则；不落盘 | `runs` 快照与指标 | R-09 |
| `backend/seed.py` | 从 `docs/examples/` 读取示例资产并幂等导入 | 数据集 / Rubric / 版本 | R-11 |
| `frontend/` | Vue 3 + Vite + ECharts；8 页、路由、API 封装、空态/加载/错误、375 汉堡（`ui-design.md`） | `/api/*` | R-01…R-11（UI 侧）、R-16 |
| `tests/` | pytest：四类测试、R 矩阵断言、替身注入 | 临时库 | R-12…R-16、全部 R |

### 3.1 计划目录（T-04 起逐步落地）

```text
轻量化评测中台/
├─ backend/
│  ├─ app.py            # create_app + 路由 + 静态托管 + 校验
│  ├─ db.py             # 连接 / schema / 迁移 / 事务 / 查询
│  ├─ llm.py            # 双链路适配 + 探活 + 重试 + 脱敏
│  ├─ runner.py         # 队列 / worker / 状态机 / 对账 / 重跑
│  ├─ scoring.py        # 规则检查 + Judge 契约
│  ├─ metrics.py        # 五指标 + 综合分
│  ├─ report.py         # Markdown 报告
│  └─ seed.py           # 示例资产导入
├─ frontend/
│  ├─ package.json / package-lock.json / vite.config.js
│  └─ src/              # 8 页 + 组件 + API 封装 + 图表
├─ docs/examples/       # demo_dataset / demo_rubric / demo_targets / demo_report / badcase_sample
├─ docs/screenshots/    # 发布截图（T-14/T-17）
├─ tests/               # 临时库，不写 data/
└─ data/                # app.db（不入库）
```

## 4. 线程与生命周期

- **单进程**：uvicorn 单 worker 启动（`uvicorn backend.app:create_app --factory` 形式由 README 实测后给出）；不使用多进程/gunicorn（内存队列无法跨进程）。
- **worker 池**：固定线程数默认 2，可配 1–3（`EVAL_WORKER_THREADS`）；运行级 `concurrency` 限制单运行并行样本数（`specs/run-lifecycle.md` §6）。
- **队列**：`queue.Queue`，任务粒度 = (run, target, sample)；取消/终态运行的任务执行前检查状态直接跳过。
- **生命周期**：启动 → 建库/迁移 → 重启对账 → 启动 worker → 提供 HTTP；关闭 → 停止接收 → worker 失效 → 状态保留（重启后对账为 interrupted）。
- **不引入 Celery / Redis / 外部 broker**（`AGENTS.md` §5）。

## 5. 测试注入点（R-15）

- 应用工厂：`create_app(db_path: str | Path, *, llm_client=None, judge_client=None) -> FastAPI`。
  - `db_path`：测试传临时文件路径；不存在则建表，测试结束删除。
  - `llm_client` / `judge_client`：实现最小协议的对象（`chat(messages, timeout) -> str` 等），测试注入固定输出替身；`None` 时使用真实 `llm.py` 适配器。
- 依赖存放：`app.state.db_path` / `app.state.llm_client` / `app.state.judge_client`；路由与 runner 从 `app.state` 读取，不在模块级单例里写死。
- 测试不启动真实网络：替身覆盖模型调用与裁判调用；Ollama 探活也走替身/可注入的探活函数。
- 测试库与正式库隔离：只写临时路径；断言 `data/` 无新增文件（R-15 验收 1）。
- 时间/随机：runner 的超时由注入时钟或显式参数控制，便于边界测试（不依赖真实等待）。

## 6. 安全边界

1. 服务仅监听 `127.0.0.1`；同源页面，无 CORS 通配（R-16）。
2. key 只存 SQLite；API 返回掩码；日志/错误/报告/导出不含完整 key（R-10/R-16）。
3. 用户输入前端文本插值渲染；后端错误返回 §6 原句，不返回堆栈/SQL（R-15/R-16）。
4. 报告与导出不落盘（生成接口）；下载接口即时生成，文件名清洗非法字符（`api-design.md` §6）。
5. 不开放文件/目录浏览，静态托管只映射 `frontend/dist`。

## 7. 与 R 链的对应

| 层 | 文档 | 说明 |
|---|---|---|
| 需求 | `requirements.md` | R 规则与唯一公式、§6 错误文案 |
| 设计 | `database-design.md` / `api-design.md` / `specs/` / `ui-design.md` / 本文件 | 表/接口/契约/UI/架构 |
| 任务 | `tasks.md` | T-04…T-17 与 R 编号 |
| 测试 | `tests/`（G4/G5） | 标注 R 编号与验收 |
| 验证 | `verification.md` | 按 R 记录实测，未执行≠通过 |

## 8. 验收对应

| 检查 | 预期 | 来源 |
|---|---|---|
| Mermaid 可渲染 | 上图在 GitHub/编辑器可渲染，节点覆盖浏览器/FastAPI/队列/SQLite/双链路 | R-11 验收 3、R-17 验收 3 |
| 工厂注入 | `create_app(db_path=tmp, llm_client=fake)` 可用，测试无网络 | R-15 验收 1/3 |
| 单进程队列 | 无 Celery/Redis 依赖；重启对账 | R-13 |
| 监听边界 | 仅 127.0.0.1 | R-16 验收 3 |

## 9. 变更记录

| 日期 | 变更 | 原因 |
|---|---|---|
| 2026-12-04 | 初版：总体架构图、数据流、模块清单、线程模型、测试注入点、安全边界 | G3（T-03） |
