# 项目约定 · 轻量化评测中台

> 版本：v1.1｜日期：2026-12-04｜状态：G4（T-04 后端骨架）
> 本文件只写**继承 / 偏离 / 不适用**三张表与项目特有约定；未写明部分按架构师工作区基线 `AGENTS.md` + `conventions.md` 执行（仓库外，随开工任务书提供）。
> 规则映射依据：架构师工作区的合规总览（S/M/D 系列，仓库外）。
> 背景与需求真源：架构师提供的开工任务书 `brief.md`（仓库外，只读）。

## 1. 继承（工作区基线在本项目的落地）

| 基线规则 | 摘要 | 本项目落地 |
|---|---|---|
| S-04 / M-01 | 一次一个小步、六阶段顺序推进 | 按 G0→G6 门禁推进；每步声明文件、实测、写报告，上一步未验收不进入下一步 |
| S-05 | 前端原生 HTML/CSS/JS、无框架/构建/npm | 前端部分**偏离**（见 §2 偏离 1）；「页面与 API 同源、相对路径 `/api/...`」照常继承 |
| S-06 | 用户输入 `textContent`、禁 `innerHTML`、aria 语义 | 改为 Vue 文本插值渲染，**禁止 `v-html` / `innerHTML`**；交互状态用语义属性；空态/字段错误/成功提示齐全 |
| S-07 | Python 3.12 + FastAPI + `create_app(db_path=...)` 工厂 | 完整继承；路由与业务校验集中在工厂 |
| S-08 | 统一响应 `{code,message,data}`、200/201/422/404/409、错误 `data=null`、`message` 复用需求原句 | 完整继承，细则见 `AGENTS.md` §4 |
| S-09 | SQLite + 标准库 `sqlite3`、不用 ORM、`PRAGMA foreign_keys=ON`、`CHECK`/`UNIQUE`、`IntegrityError` 映射 | 完整继承 |
| S-10 | 依赖精确 pin、项目自建 `.venv`、不复用其它项目环境 | 后端 `requirements.txt` 精确 pin；前端锁 `package-lock.json`；`.venv` 在项目根 |
| S-11 | 目录固定：AGENTS / README / requirements / docs 全套 / prototype / frontend / backend / data / tests | 完整继承，另加 `.dsh-production/`（制作过程，不提交） |
| S-12 | spec 只写规则与验收（先有什么 → 做什么 → 应该看到什么），禁伪代码/逐行实现/常识，不确定项单列 | 完整继承，见 `docs/requirements.md` |
| S-13 | `R-xx` 全链贯通，规则变化文档+代码+测试同改 | 完整继承；链路列在 `AGENTS.md` §7 |
| S-14 | 六阶段：需求→原型→设计→编码→测试→运行 | 完整继承，对应 G1–G6 |
| S-15 | 四类测试：正常、错误、边界、持久化 | 完整继承；持久化含「重启服务读回」 |
| S-16 | 页面与数据都查，失败后原数据保留 | 完整继承 |
| S-17 | `verification.md` 只记实际执行，未执行≠通过 | 完整继承 |
| S-18 | README 必须四段（安装/运行/测试/访问地址） | 完整继承；T-14 实测后回填 |
| S-19 | 环境事实以实测为准；本机无 uv | 继承；本项目环境复核结果见 §4 |
| S-27 | 本机 demo：`127.0.0.1`、同源、无跨域 | 完整继承 |
| S-30 | PowerShell 5.1 兼容、脚本不参与业务 | 继承；本项目暂不引入自定义脚本 |
| D-01～D-08 | 不过度乐观、C 盘慎改、不杀用户应用、先止损等长期安全规则 | 完整继承 |

## 2. 偏离（工作区基线不适用或按用户要求替换的部分）

| 编号 | 偏离内容 | 与基线的差异 | 约束 / 影响 | 依据 |
|---|---|---|---|---|
| D1 | 前端改用 **Vue 3 + Vite + ECharts** | 基线 S-05/S-06 要求原生单文件内联、无框架/无构建/无 npm；本项目允许框架、构建与构建期 npm 依赖 | 仍要求：同源 `/api/...` 相对路径、用户输入文本插值（禁 `v-html`/`innerHTML`）、空态/错误态/成功提示齐全、不引 Element Plus 等重型 UI 组件库；`frontend/dist/` 由 FastAPI 托管，不入库 | 用户本次明确要求（brief §2 偏离 1） |
| D2 | 异步任务用 **单进程 `queue.Queue` + 线程池 + SQLite 状态** | 基线未规定异步方案；常见方案 Celery/Redis 明确不用 | 并发 1–3（默认 2）；状态落库；服务重启把 `running` 对账为 `interrupted` 并可重跑；运行可取消；不引入外部 broker | brief §2 偏离 2、§4 |
| D3 | 允许 **npm 依赖**（仅构建期：vue / vite / echarts） | 基线禁止 npm；本项目仅构建期使用，运行时不依赖 Node | 提交 `package-lock.json` 锁定版本；`node_modules/`、`frontend/dist/` 不提交；README 写明安装与构建命令（T-14 实测回填） | brief §2 偏离 3 |
| D4 | 本轮起对接方式为 **DSH 会话 API 中继（每轮一条 D-xxxx 指令）**，不启用 `02-maker-prompt` §8.1 的文件 watcher 空闲监听 | 基线模式 B 要求文件监听唤醒；本项目按架构师指令改为消息驱动 | `.dsh-production/` 只保留 `maker-report.md`、`state.json`、`evidence/`；`state.json` 的 `watching` 恒为 `false`、`watchJobId` 为空；每轮结束即停，等下一指令 | D-0001（T-01 指令） |

**偏离处理规则**：以上四条已写入 `AGENTS.md`，未声明的偏离一律视为违规；新增偏离必须先经架构师确认并同步本表与 `AGENTS.md`。

## 3. 不适用（本项目 v1 明确不做）

| 项 | 不适用理由 |
|---|---|
| 登录 / 注册 / 权限 / 多用户 | v1 单机单用户使用，仅监听 `127.0.0.1`（brief §3 非目标） |
| 多租户 / 分布式 / 集群 / 外部任务队列（Celery、Redis） | 单进程线程队列即可满足 50 样本 × 2 版本的本地评测量级 |
| 在线公网部署 / HTTPS / 域名 | 本机 demo 形态；发布仅指 GitHub 仓库公开（R-17） |
| 模型微调训练 | 评测中台只调用模型，不训练（brief §3 非目标） |
| 多模态评测（图片 / 视频 / 音频） | v1 只评测文本输入输出（brief §3 非目标） |
| 浏览器插件 / IDE 插件 | 交付形态是 Web 管理台（brief §3 非目标） |
| CI/CD 流水线 | v1 不做，可留作后续（brief §3 非目标） |
| ORM（SQLAlchemy 等） | 基线要求标准库 `sqlite3`；本项目继承 |
| uv / Poetry / Conda | 本机无 uv；统一用系统 Python 3.12 自建 `.venv` + pip |
| 原生单文件内联前端 | 被 §2 偏离 D1 取代（Vue3 + Vite） |
| 文件 watcher 空闲监听（模式 B §8.1） | 被 §2 偏离 D4 取代（会话 API 中继） |

## 4. 环境事实（以实测为准）

| 项 | 实测值 | 来源与时间 |
|---|---|---|
| 操作系统 | Windows（本机） | 运行环境 |
| PowerShell | 5.1.26100.9818 | 2026-12-04 T-01 复核（`$PSVersionTable`） |
| Python | 3.12.7 | 2026-12-04 T-01 复核（`python --version`） |
| Node.js | v24.16.0 | 2026-12-04 T-01 复核（`node --version`） |
| npm | 11.13.0 | brief §8（架构师 2026-12-04 实测）；T-01 未跑 npm 复核 |
| uv | **无**（不使用 uv 命令） | brief §8；PATH 未使用 uv |
| Ollama | 0.40.19，本地服务运行中 | 2026-12-04 T-01 复核（`ollama --version`） |
| Ollama 模型 | `qwen2.5:7b` 存在（另有 `qwen3-vl:8b`、`nomic-embed-text`） | 2026-12-04 T-01 复核（`ollama list`） |
| 浏览器 | Chrome / Edge 均可用 | 2026-12-04 T-01 复核（安装路径存在） |
| 磁盘 | E 盘可用约 364GB | brief §8（架构师实测；未复核） |
| 网络 | 本机可访问 `127.0.0.1`；远程 OpenAI 兼容服务需运行期提供 key，不落盘 | brief §8 / Q-02 |
| 项目虚拟环境 | `仓库根 .venv`（Python 3.12.7 + pip 26.3）；不用 uv、不装全局包 | 2026-12-04 T-04 实测（`python -m venv`） |
| 后端依赖 pin | fastapi 0.165.1、uvicorn 0.55.0、pytest 9.2.0、httpx 0.29.0（含传递依赖；`requirements.txt` 23 行全 `==`；与 `pip freeze` 差异 0） | 2026-12-04 T-04 实测 |
| pytest 环境告警 | starlette 1.10.0 对 httpx 的 `StarletteDeprecationWarning`（建议 httpx2）；7 passed，不影响结果 | 2026-12-04 T-04 实测 |

约束：本项目只写仓库根目录；不碰系统盘其它位置、不改 DSH profile、不杀用户正在使用的进程。

## 5. 代码风格与命名

### 5.1 通用

- 文档、页面文案、错误提示用中文；标识符（变量/函数/表名/字段/路由）用英文。
- 文件与目录名小写（除 Vue 组件文件用 PascalCase）；文档之间用相对链接互引。
- 不把演示数据、密钥、虚拟环境、依赖目录提交进仓库。

### 5.2 Python（后端）

- PEP 8；4 空格缩进；模块/函数/变量 `snake_case`；常量 `UPPER_SNAKE_CASE`；类 `PascalCase`。
- 后端固定 `backend/app.py`（`create_app` 工厂 + 路由 + 校验）与 `backend/db.py`（连接、schema、迁移）；测试只通过 `create_app(db_path=...)` 构造应用。
- 错误处理：业务异常统一映射为 `{code,message,data}`，不向客户端泄露堆栈或密钥。
- 依赖精确 pin（如 `fastapi==0.115.x`），写入根 `requirements.txt`；不写 `uv` 命令。

### 5.3 数据库（SQLite）

- 表名与字段 `snake_case`；表名用复数（`datasets`、`samples`、`rubrics`、`rubric_dimensions`、`targets`、`runs`、`run_samples`、`judge_scores`、`badcases`、`settings`）。
- 主键 `id INTEGER PRIMARY KEY AUTOINCREMENT`；时间字段 `created_at` / `updated_at`，文本 ISO 8601（`+08:00`）。
- 布尔用 `INTEGER 0/1`；状态/枚举用 `TEXT` + `CHECK`；唯一性用 `UNIQUE`；外键 `REFERENCES ... ON DELETE RESTRICT`；每个连接先 `PRAGMA foreign_keys = ON`。

### 5.4 接口（JSON API）

- 路径 `/api/<资源复数>`（REST 风格）；资源 ID 走路径；列表分页参数 `page` / `page_size`（按需）。
- JSON 字段 `snake_case`；响应统一 `{code,message,data}`；错误 `message` 用 `docs/requirements.md` 原句。
- 百分比指标返回 0–100 数值；均分/加权分返回 0–5 数值；统一保留 2 位小数。

### 5.5 前端（Vue 3 + Vite + ECharts）

- 组件文件 `PascalCase.vue`；统一 `<script setup>` 组合式 API；页面命名：Dashboard / Datasets / Rubrics / Targets / Runs / Compare / BadCases / Settings。
- 用户输入一律文本插值；**禁止 `v-html`、禁止手写 `innerHTML`**；外链 `rel="noopener noreferrer"`。
- 图表统一用 ECharts：折线（版本指标趋势）、柱状（逐样本得分分布）、雷达（五指标能力面）；无数据时显示占位文案，不留空白画布。
- 样式用项目内 CSS（手写或轻量工具类）；不引入 Element Plus 等重型组件库；状态色克制；375 宽可用。

### 5.6 文案与术语

- 术语以 `docs/glossary.md` 为准，UI 与接口用词一致。
- 按钮用动宾结构（「发起评测」「生成报告」「导出 JSON」「保存设置」）；错误提示复用需求原句；空态给下一步动作。

## 6. 文档与验收约定

- `docs/requirements.md` 与 `docs/specs/` 只写规则与验收；禁止伪代码、逐行实现思路、基础常识。
- 每条规则 `R-xx` 在 user-stories → database-design/api-design → tasks → tests → verification 全程可追；规则变化三处同改。
- `docs/verification.md` 只记录实际执行（命令、样本、预期、实测、证据）；「未执行」不得写成「通过」。
- README 四段以 T-14 实测为准回填；不得提前编造启动命令、端口或截图。

## 7. 变更记录

| 日期 | 变更 | 原因 |
|---|---|---|
| 2026-12-04 | 初版（T-01）：继承/偏离/不适用三表、环境事实、代码风格与命名 | G1 需求包 |
| 2026-12-04 | v1.1（T-04）：补项目 `.venv`、后端依赖 pin（与 freeze 差异 0）、pytest 告警说明 | G4 编码阶段 |
