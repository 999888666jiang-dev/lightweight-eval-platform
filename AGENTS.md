# 项目级约定 · 轻量化评测中台（lightweight-eval-platform）

> 版本：v2.4｜日期：2026-12-04｜当前门禁：G6（已通过，v1.0 可交付）
> 每个制作会话开工前必读。上游基线：架构师提供的开工任务书与工作区基线文档（仓库外，按开工任务书随附）。
> 需求真源：架构师提供的开工任务书 `brief.md`（仓库外，只读）；项目内规则编号从 `docs/requirements.md` 的 R-01 起。

## 1. 项目定位与用途

- 一句话：给个人 AI 项目（InfantCog）搭一套**本地可跑、无重型依赖**的 LLM/Agent 自动化评测中台。
- 闭环：数据集 → 多版本批量评测 → 规则 + LLM 裁判双层评分 → 五大指标 → BadCase 回流 → 版本对比 → Markdown 报告，形成量化迭代闭环。
- 用途：本人日常真实迭代 + 简历项目（GitHub public 发布）。
- 交付形态：本机 Web 应用，`127.0.0.1`，FastAPI 同源托管前端构建产物；不需要服务器、集群、Redis。
- v1 单用户、无登录、单进程、不公网部署。

## 2. 技术栈（含偏离声明）

| 层 | 选型 | 说明 / 偏离 |
|---|---|---|
| 后端 | Python 3.12.7 + FastAPI | 必须提供 `create_app(db_path=...)` 应用工厂；路由与业务校验集中在工厂 |
| 数据 | SQLite + 标准库 `sqlite3`（不用 ORM） | 手写 schema；每连接 `PRAGMA foreign_keys = ON`；`CHECK`/`UNIQUE`；`IntegrityError` 映射业务码 |
| 前端 | **Vue 3 + Vite + ECharts** | **偏离基线 S-05/S-06（原生单文件内联）**：允许构建与 npm（仅构建期）；`frontend/dist/` 由 FastAPI 同源托管；API 仍用相对路径 `/api/...`；用户输入一律 Vue 文本插值，禁止 `v-html` / `innerHTML` |
| 异步 | 单进程 `queue.Queue` + 线程池 | 并发 1–3（默认 2）；运行状态落 SQLite；**明确不用 Celery / Redis**；重启可对账 |
| LLM | 双链路：Ollama 本地 / OpenAI 兼容远程 | Ollama `POST {base}/api/chat`；OpenAI 兼容 `POST {base}/chat/completions`；自动模式优先本地、失败降级远程 |
| 测试 | pytest + FastAPI TestClient | 临时库（`create_app(db_path=tmp)`）；模型/裁判适配器可注入替身，不依赖网络 |
| 部署 | 本机 demo：仅监听 `127.0.0.1`，页面与 API 同源 | 换部署/换库/加鉴权必须先改项目文档并经架构师确认 |

依赖与版本：Python 依赖精确 pin 到根级 `requirements.txt`；项目自建 `.venv`，不复用其它项目环境；**本机没有 uv，不写 `uv` 命令**。前端依赖提交 `package-lock.json`，不提交 `node_modules/` 与 `frontend/dist/`。

## 3. 目录用途

```text
轻量化评测中台/
├─ AGENTS.md              # 本文件：项目级约定（入口）
├─ README.md              # 简介 + 安装/运行/测试/访问地址四段 + 目录结构
├─ .gitignore             # 密钥、数据库、依赖、构建与制作过程文件
├─ requirements.txt       # 后端依赖，精确 pin（T-04 已落地：23 行全部 ==）
├─ docs/
│  ├─ conventions.md      # 继承/偏离/不适用 + 环境事实 + 代码风格
│  ├─ requirements.md     # 需求规则 R-01…R-17、唯一公式、§6 错误文案清单（唯一源）
│  ├─ user-stories.md     # 用户故事与 R 覆盖矩阵
│  ├─ database-design.md  # 表/字段/约束/快照/judge_scores/错误映射（G3）
│  ├─ api-design.md       # 接口/请求/响应/状态码/适用 R（G3）
│  ├─ ui-design.md        # 布局/配色/组件/ECharts/375 汉堡与表格滚动提示（G3）
│  ├─ architecture.md     # Mermaid 架构图、模块清单、测试注入点（G3）
│  ├─ glossary.md         # 术语表（UI 与接口统一用词）
│  ├─ tasks.md            # T-04…T-17 任务表 + R↔T 追溯（G3）
│  ├─ verification.md     # 实际执行记录（未执行≠通过）
│  ├─ specs/              # 契约：run-lifecycle / judge-contract / metrics / api-errors（G3）
│  ├─ plans/              # plan.md 里程碑 / 依赖 / 风险 / 回滚（G3）
│  ├─ examples/           # （T-15）示例资产：demo_dataset / demo_rubric / demo_targets / demo_report / badcase_sample
│  └─ screenshots/        # （T-14/T-17）发布截图
├─ prototype/             # 单文件可点原型（G2，模拟数据）+ README（页面地图/组件/交互）
├─ frontend/              # （T-11）Vue3 源码；dist/ 为构建产物（不提交）
├─ backend/               # app.py（应用工厂 + 路由 + 校验）、db.py（连接/schema/迁移）、__init__.py（T-04 已落地）
├─ data/                  # 正式 SQLite 文件（不提交）
├─ tests/                 # pytest（使用临时库，不写 data/）
└─ .dsh-production/       # 制作过程文件（报告/状态/证据，不提交）
```

规则：文档名即真实文件名；新增文档必须同步更新本表与 `README.md` 的文档索引。

## 4. 统一响应与状态码

所有 JSON 接口（含错误）统一结构：

```json
{ "code": 0, "message": "ok", "data": {} }
```

- `code`：成功为 `0`；失败为对应 HTTP 状态码（`422` / `404` / `409`）。
- 成功：查询、更新、删除 `200`；创建 `201`。
- 失败：业务校验 `422`；资源不存在 `404`；冲突/重复/被引用/状态不允许 `409`。
- 失败时 `data` 必须为 `null`；`message` **直接复用 `docs/requirements.md` 中的需求原句**，不在代码里另编文案。
- 时间字段统一 ISO 8601 带时区（本机 `+08:00`）；ID 为整数自增。
- 分数与比率：维度分 1–5；加权分、内容质量均分、百分比指标均保留 2 位小数；百分比按 0–100 数值返回。

## 5. 异步任务方案

- **单进程内** `queue.Queue` + 线程池执行评测样本，**不用 Celery / Redis / 外部 broker**；并发可配 1–3，默认 2。
- 评测运行（run）即异步任务，不另设对外任务实体；运行状态：`pending` / `running` / `succeeded` / `failed` / `canceled` / `interrupted`（中文显示：排队中 / 运行中 / 已完成 / 已失败 / 已取消 / 已中断）。
- 状态必须落 SQLite；页面与接口可随时查到进度（完成数 / 总数 / 失败数）。
- 服务重启对账：遗留 `running` 一律置为 `interrupted`，已完成样本结果保留；`interrupted` 运行可「重跑」生成新运行，不覆盖原运行。
- 运行可取消；取消后 worker 不再写入该运行的新样本结果。
- 单样本超时默认 60 秒、失败重试 1 次；单样本失败不中断整批。

## 6. LLM 双链路

| 链路 | 调用 | 默认 | 说明 |
|---|---|---|---|
| Ollama 本地 | `POST {base_url}/api/chat` | `http://127.0.0.1:11434`，模型 `qwen2.5:7b` | 探活 `GET {base_url}/api/tags` 且模型存在才视为可用 |
| OpenAI 兼容 | `POST {base_url}/chat/completions` | 用户配置（DeepSeek 等） | `Authorization: Bearer <key>`；key 只存本地 SQLite |

- 模式 `auto`：优先本地 Ollama；探活失败或模型缺失时降级远程；单次超时 + 重试 1 次，错误信息可读且不含 key。
- 裁判（Judge）输出要求 JSON：每个启用维度 1–5 分 + 理由 + 标签数组；解析失败先提取 JSON 片段重试 1 次，再失败记 `judge_error` 并将该样本计失败，**不伪造分数、不中断整批**。
- 密钥安全：key 不进代码 / 日志 / URL / 仓库；接口返回掩码（只显示后 4 位）。

## 7. 开发依据（R 链贯通）

```text
brief.md（架构师真源）
  → docs/requirements.md（R-xx 唯一规则源）
  → docs/user-stories.md
  → docs/database-design.md 的约束/错误码 + docs/api-design.md 的「适用规则」
  → docs/tasks.md（T-xx「需求编号」列）
  → tests/（测试用例标注 R-xx）
  → docs/verification.md（按 R 记录实测）
```

规则变化必须**文档、代码、测试三处同改**；没有「只改代码」的权利。R 编号不得跳号、重号、复用。

## 8. 验收要求

- 每个任务：先声明要改的文件 → 只改声明文件 → 实测 → 写报告；证据三件套（命令、输出摘要、状态/数据）。
- 测试四类：正常、错误、边界、持久化（关闭重开同一临时库 / 重启服务读回）。
- 页面与数据都查：接口返回之外，直接查 SQLite 记录；失败后原数据必须保持。
- `docs/verification.md` 只写实际执行；「未执行」不得写成「通过」；未实现项与待确认项单列。
- README 四段（安装、运行、测试、访问地址）必须在 T-14 用真实命令实测后填写。
- 发布门禁：四类测试实际通过 + 真实 E2E 走查截图 + 重启读回 + 密钥扫描 0 命中 + README 四段实测 + GitHub 仓库可访问。

## 9. 禁止事项

1. 编造数据、样例、排名、链接、时间；把演示/模拟数据混入正式页面。
2. 伪造测试结果；只跑正常流程就报通过；把「应该通过」写成「通过」。
3. 把真实 API key / token 写进代码、日志、URL、仓库（测试只用假值）。
4. 越权改文件：改项目外文件、写 C 盘、动 DSH profile、动其它项目；未声明文件就改。
5. 换栈 / 加依赖：未经项目文档声明增加框架、ORM、Celery/Redis、重型 UI 库，或使用未 pin 依赖。
6. 用 `v-html` / `innerHTML` 渲染用户输入；用 `eval`；外链不带 `noopener noreferrer`。
7. 一次做多个任务、提前实现后续任务、顺手重构无关代码。
8. 不备份就覆盖、与另一会话并发写同一文件。

## 10. 读写范围与并发

- 只写本项目目录（仓库根）；只读架构师提供的开工任务书与工作区基线文档（仓库外）；不读写其它项目。
- 不碰 C 盘、不改 DSH profile、不杀用户正在使用的应用。
- 同一时刻只允许一个制作师写本项目文件；发现并发写入先停下报告，不互相覆盖。

## 11. 门禁与当前进度

| 门 | 内容 | 状态 |
|---|---|---|
| G0 | 交底（brief + 基线审计） | 通过（2026-12-04，架构师） |
| G1 | 需求（AGENTS / conventions / requirements / user-stories / glossary / verification） | 通过（2026-12-04，D-0001 验收 PASS；Q-01…Q-11 已裁决） |
| G2 | 原型（`prototype/index.html` 单文件 + 走查截图） | 通过（2026-12-04，D-0002 验收 PASS） |
| G3 | 设计（database-design / api-design / specs / plans / tasks / ui-design / architecture） | 通过（2026-12-04，D-0003 验收 PASS） |
| G4 | 编码（T-04…T-15） | **通过（2026-12-04，D-0012 后架构师复验）** |
| G5 | 测试（四类测试 + R 矩阵实测） | **通过（2026-12-04，T-16；架构师复验 141 passed）** |
| G6 | 运行与发布 | **通过（2026-12-04，终检可交付）** |

## 12. 变更记录

| 日期 | 变更 | 原因 |
|---|---|---|
| 2026-12-04 | 初版（T-01） | G1 需求包：项目约定、技术栈与偏离声明落地 |
| 2026-12-04 | v1.1（D-0002）：G1 通过、G2 进行中；原型目录说明；Q-01…Q-11 已裁决（见 requirements §5） | G2 阶段同步 |
| 2026-12-04 | v1.2（D-0003）：G2 通过、G3 进行中；目录补 database-design/api-design/ui-design/architecture/specs/plans/examples/screenshots；requirements 增加 §6 错误文案清单 | G3 阶段同步 |
| 2026-12-04 | v1.3（D-0004）：G3 通过、G4 进行中；requirements.txt 已 pin、backend 骨架（app/db/__init__）落地 | T-04 同步 |
| 2026-12-04 | v1.4（D-0005）：G4 进行中（T-06）；设置 KV（key 掩码）/ 数据集 / 样本接口与测试落地；全量 39 passed | T-05、T-06 同步 |
| 2026-12-04 | v1.5（D-0006）：G4 进行中（T-08）；Rubric 默认五维与 API、版本 API、LLM 双链路适配器落地；真实 Ollama 探活通过；全量 70 passed | T-07、T-08 同步 |
| 2026-12-04 | v1.6（D-0007）：G4 进行中（T-09）；运行创建/快照/线程队列/取消/对账/重跑落地；schema v2（run_samples.failure_reason）；全量 86 passed | T-09 同步 |
| 2026-12-04 | v1.7（D-0008）：G4 进行中（T-11）；规则检查 + LLM 裁判契约 + 五指标/综合分聚合落地；全量 119 passed | T-10、T-11 同步 |
| 2026-12-04 | v1.8（D-0009）：G4 进行中（T-13）；BadCase 自动沉淀/编辑/JSON-CSV 导出、多版本对比、Markdown 报告落地；全量 127 passed | T-12、T-13 同步 |
| 2026-12-04 | v1.9（D-0010）：T-13 报告指标时序竞态修复（报告/对比读前同步自愈、失败可读 500）；新增 3 个确定性回归用例；全量 130 passed（5 次稳定性复跑） | 修复同步 |
| 2026-12-04 | v2.0（D-0011）：T-14 Vue3/Vite/ECharts 前端 8 页、run.py 启动入口、真实 Ollama E2E、截图/报告/BadCase 导出、README 四段实测；G4 编码完成 | T-14 同步 |
| 2026-12-04 | v2.1（D-0012）：T-15 docs/examples 示例资产（25 条数据集/五维 Rubric/2 版本/演示报告/BadCase 示例）+ `POST /api/seed` 幂等导入 + 前端入口；全量 135 passed | T-15 同步 |
| 2026-12-04 | v2.2（D-0013）：G4 通过、G5 进行中（T-16 待验收）；四类测试补齐、R 矩阵回填（R-01…R-16 通过、R-17 未执行）、真实 50×2 压测/重启读回/R-16 安全；全量 141 passed | T-16 同步 |
| 2026-12-04 | v2.3（D-0014）：G5 通过、G6 发布完成；绝对路径/密钥扫描 0、public 仓库发布、匿名 200、R-17 回填、release v1.0.0 | T-17 同步 |
| 2026-12-04 | v2.4（D-0015）：G6 终检通过「可交付」；README/verification/任务表状态回填，仓库状态提交 | 收尾同步 |
