# 轻量化评测中台（lightweight-eval-platform）

给个人 AI 项目（InfantCog）搭的**本地可跑、无重型依赖**的 LLM/Agent 自动化评测中台：数据集 → 多版本批量评测 → 规则 + LLM 裁判双层打分 → 五大指标 → BadCase 回流 → 版本对比 → Markdown 报告，形成可量化的迭代闭环。

> **本仓库为本地 Demo**：服务只监听 `127.0.0.1`；远程 OpenAI 兼容调用需在运行期于设置页提供 API key（只存本地 SQLite，不落盘、不入库）。

> 当前状态：**v1.0 / 已交付（G6 通过，架构师终检 2026-12-04）**。仓库：https://github.com/999888666jiang-dev/lightweight-eval-platform · Release：https://github.com/999888666jiang-dev/lightweight-eval-platform/releases/tag/v1.0.0
> 四类测试与 R 矩阵已实测回填（R-01…R-17 通过）；`pytest 141 passed`；真实 50×2 Ollama 压测、重启读回与安全边界检查通过。本机 `data/app.db` 保留实测数据（Git 忽略）。

## 亮点

- **本机可跑、无重型依赖**：FastAPI + SQLite + 单进程线程队列，不装 Redis / Celery，`127.0.0.1` 打开即用。
- **双层评分**：规则硬指标（非空 / 长度 / JSON / 关键词 / 禁止词 / 参考答案匹配）+ LLM-as-Judge 按 Rubric 1–5 分打分并给理由与标签；解析失败明确判失败，不伪造分数。
- **闭环可复盘**：五项指标统一口径、BadCase 自动沉淀、多版本 ECharts 对比与综合分推荐、一键 Markdown 报告与复现命令。

## 安装

本机实测环境：Windows + PowerShell、Python 3.12.7、Node.js v24.16.0 / npm 11.13.0。

```powershell
# 1) 后端依赖（项目根；本机已有 .venv，首次使用先执行 python -m venv .venv）
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2) 前端依赖与构建
cd frontend
npm install
npm run build
cd ..
```

实测结果（2026-12-04）：`pip install -r requirements.txt` → 23 行依赖全部 `Requirement already satisfied`（exit 0）；`npm install` → `added 40 packages in 8s`；`npm run build` → Vite 7.3.8 构建成功（632 modules，产物 `dist/index.html` + `dist/assets/index-*.js/css`；ECharts 一并打包，JS 约 1.29 MB、gzip 436.73 kB）。`frontend/dist/` 不入库，部署/运行前需先构建。

## 运行

```powershell
.\.venv\Scripts\python.exe run.py
# 默认仅监听 127.0.0.1:8000，页面与 API 同源
```

可选环境变量（PowerShell 示例）：

```powershell
$env:EVAL_PORT = "8001"          # 8000 被占用时改用 8001
$env:EVAL_WORKER_THREADS = "2"   # 执行器线程数 1–3，默认 2
.\.venv\Scripts\python.exe run.py
```

前端开发模式（可选，需要后端同时运行）：`cd frontend; npm run dev` → `http://127.0.0.1:5173`，Vite 将 `/api` 代理到 `http://127.0.0.1:8000`。

实测结果（2026-12-04）：`python run.py` 启动成功；`GET /api/health` → 200（`schema_version=2`）；`GET /` 返回前端 `index.html`、静态资源 200。E2E 完成后已停止服务进程，未留后台服务。

## 测试

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

实测结果（2026-12-04）：**141 passed**（1 warning：`StarletteDeprecationWarning` 提示 httpx 与 testclient，环境事实），单次约 28s；D-0010 竞态修复后全量连续 5 次均 `130 passed`（G5 补测后为 141）。测试全部使用临时库，不写 `data/`。

## 访问地址

**http://127.0.0.1:8000**（本次实测端口；hash 路由，任意页面直接访问/刷新不会 404）

页面：`/#/dashboard` 概览、`/#/datasets` 数据集、`/#/rubrics` Rubric、`/#/targets` 评测版本、`/#/runs` 评测运行（发起/进度/取消/结果）、`/#/compare` 版本对比、`/#/badcases` BadCase、`/#/settings` 设置。

最小使用流程：
1. **数据集**：新建 → 新增样本或 JSON 批量导入；
2. **评测版本**：新建 Ollama / OpenAI 兼容版本（可先「测试」连通性）；
3. **评测运行**：选择数据集、Rubric、1–5 个版本与规则参数 → 发起 → 等待完成；
4. **运行详情**：查看五项指标、逐样本规则/裁判分与标签 → 下载报告 / 跳转对比；
5. **版本对比**：选择 2–5 个已完成运行 → 指标表 + ECharts 雷达/柱状图 + 推荐版本 + 样本下钻；
6. **BadCase**：筛选、编辑标签/备注、导出 JSON/CSV；**设置**页配置双链路并测试连通性。

## 示例数据

仓库随附 `docs/examples/` 演示资产（与真实数据严格区分，报告内标注「演示数据」）：

| 文件 | 内容 |
|---|---|
| `demo_dataset.json` | 数据集「示例-中文指令」，25 条中文样本（指令跟随/常识/写作/多轮澄清/安全合规/真实性） |
| `demo_rubric.json` | 默认五维 Rubric（权重各 20，1–5 锚点 + 评判提示词） |
| `demo_targets.json` | 2 个 Ollama 示例版本（qwen2.5:7b，不同 System Prompt/温度） |
| `demo_report.md` | 演示用 Markdown 报告（含演示声明） |
| `badcase_sample.json` | BadCase 示例（标签/备注/加权分） |

一键导入：启动服务后，在**设置页**或**概览页**点击「导入示例数据」（或 `POST /api/seed`）。首次返回 201「示例数据已导入成功」；重复导入返回 200「示例数据已导入」，不会产生重复记录（仅补缺失部分）。导入后可直接用示例数据集 + 默认五维 + 示例版本发起评测。说明见 [docs/examples/README.md](docs/examples/README.md)。

## 截图

| 概览 | 评测运行 |
|---|---|
| ![概览](docs/screenshots/dashboard-1440.png) | ![评测运行](docs/screenshots/runs-1440.png) |

| 版本对比（ECharts 折线/雷达/柱状） | BadCase |
|---|---|
| ![版本对比](docs/screenshots/compare-1440.png) | ![BadCase](docs/screenshots/badcases-1440.png) |

| 设置 | 375 响应式（汉堡导航） |
|---|---|
| ![设置](docs/screenshots/settings-1440.png) | ![375](docs/screenshots/dashboard-375.png) |

> 截图来自真实服务（headless Chrome，`TOTAL_CONSOLE_ERRORS=0`）；架构图见 [docs/architecture.md](docs/architecture.md)（Mermaid）。

## 目录结构

```text
轻量化评测中台/
├─ AGENTS.md              # 项目级约定：技术栈、响应契约、异步与 LLM 约束、禁止事项
├─ README.md              # 本文件
├─ LICENSE                # MIT
├─ run.py                 # 本机启动入口（127.0.0.1:8000，data/app.db）
├─ .gitignore             # 密钥、数据库、依赖、构建与制作过程文件
├─ requirements.txt       # 后端依赖，精确 pin（23 行 ==）
├─ docs/
│  ├─ conventions.md      # 继承 / 偏离 / 不适用 + 环境事实 + 代码风格
│  ├─ requirements.md     # 需求规则 R-01…R-17、唯一指标公式、§6 错误文案清单
│  ├─ user-stories.md     # 用户故事与 R 覆盖矩阵
│  ├─ database-design.md  # 表 / 字段 / 约束 / 快照 / judge_scores / 错误映射
│  ├─ api-design.md       # 接口 / 请求 / 响应 / 状态码 / 适用 R
│  ├─ ui-design.md        # 布局 / 配色 / 组件 / ECharts / 375 方案
│  ├─ architecture.md     # Mermaid 架构图、模块清单、测试注入点
│  ├─ glossary.md         # 术语表（UI 与接口统一用词）
│  ├─ tasks.md            # T-04…T-17 任务表 + R↔T 追溯
│  ├─ verification.md     # 实测验证记录（含 G4 任务级 / E2E / 稳定性）
│  ├─ specs/              # 契约：run-lifecycle / judge-contract / metrics / api-errors
│  ├─ plans/              # plan.md 里程碑 / 依赖 / 风险 / 回滚
│  ├─ examples/           # 示例资产：demo_dataset / demo_rubric / demo_targets / demo_report / badcase_sample
│  └─ screenshots/        # 发布截图（真实服务，1440 + 375）
├─ prototype/             # 单文件可点原型（G2，模拟数据）+ README
├─ frontend/              # Vue3 + Vite + ECharts 源码；dist/ 为构建产物（不入库）
├─ backend/               # app.py / db.py / llm.py / runner.py / scoring.py / metrics.py / report.py
├─ data/                  # 正式 SQLite 文件（不入库；本机 E2E 演示数据 app.db）
├─ tests/                 # pytest（临时库，不写 data/）
└─ .dsh-production/       # 制作过程文件：报告、状态、G4 截图/导出/报告证据（不入库）
```

## 文档索引

| 文档 | 内容 |
|---|---|
| [AGENTS.md](AGENTS.md) | 项目级约定：技术栈、统一响应、异步任务、LLM 双链路、禁止事项 |
| [docs/conventions.md](docs/conventions.md) | 继承 / 偏离 / 不适用、环境事实、代码风格与命名 |
| [docs/requirements.md](docs/requirements.md) | 需求规则 R-01…R-17、唯一指标公式、§5 裁决、§6 错误文案清单 |
| [docs/user-stories.md](docs/user-stories.md) | 用户故事与 R 覆盖矩阵 |
| [docs/database-design.md](docs/database-design.md) | 12 张表 DDL、运行快照、judge_scores、BadCase 去重、设置掩码、迁移 |
| [docs/api-design.md](docs/api-design.md) | 42 个接口、请求/响应、rule_config、导出与报告文件规则 |
| [docs/ui-design.md](docs/ui-design.md) | 布局与配色 token、组件、ECharts 规范、375 汉堡与表格滚动提示 |
| [docs/architecture.md](docs/architecture.md) | Mermaid 架构图、模块清单、线程模型、测试注入点 |
| [docs/tasks.md](docs/tasks.md) | T-04…T-17 任务表、R↔T 追溯、完成定义 |
| [docs/specs/metrics.md](docs/specs/metrics.md) | 五指标与综合分唯一公式 + 可手算复算示例 |
| [docs/specs/api-errors.md](docs/specs/api-errors.md) | 50 条错误 + 成功文案清单（与 requirements §6 逐字一致） |
| [docs/plans/plan.md](docs/plans/plan.md) | G3–G6 里程碑、依赖图、风险与回滚 |
| [docs/glossary.md](docs/glossary.md) | 术语表（UI 与接口统一用词） |
| [docs/verification.md](docs/verification.md) | 实测验证记录（含 G4 任务级 / E2E / 稳定性 / seed） |
| [docs/examples/README.md](docs/examples/README.md) | 示例资产说明、一键导入与「演示数据」边界 |
| [prototype/README.md](prototype/README.md) | G2 交互原型：页面地图、配色 token、组件与交互说明 |

## 技术栈

- 后端：Python 3.12 + FastAPI（`create_app(db_path=...)` 应用工厂）
- 数据：SQLite（标准库 `sqlite3`，手写 schema，不用 ORM）
- 前端：Vue 3 + Vite + ECharts（构建产物由 FastAPI 同源托管）
- 异步：单进程 `queue.Queue` + 线程池，运行状态落库，重启可对账；**不用 Celery / Redis**
- 推理：Ollama 本地 / OpenAI 兼容远程双链路，自动模式优先本地

## 非目标（v1）

登录 / 多用户 / 权限、多租户、分布式 / 集群 / Celery / Redis、在线公网部署、模型微调、多模态评测、浏览器插件、CI/CD 流水线。

## 许可

[MIT](LICENSE) © 2026 999888666jiang-dev
