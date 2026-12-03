# 任务清单 · 轻量化评测中台

> 版本：v1.0｜日期：2026-12-04｜状态：G3（T-03）
> 依据：`requirements.md` v1.2（R-01…R-17）、`api-design.md`、`database-design.md`、`specs/`、`plans/plan.md`。
> 规则：一个任务 = 一个制作师回合可完成的可独立验收小步；状态从「待开始」→「进行中」→「已完成（待验收）」→「通过」；前置任务未验收不启动。
> 依赖无环（见 `plans/plan.md` §2 拓扑图）；R↔T 追溯见 §2。

## 1. 任务表（T-04…T-17）

| 编号 | 标题 | 需求编号 | 前置任务 | 涉及文件 | 验收条件（命令/走查） | 复杂度 | 状态 |
|---|---|---|---|---|---|---|---|
| T-04 | 后端骨架 + DB schema/迁移 + 健康检查 + 静态托管 | R-12、R-15、R-10（建库/迁移）、R-16（仅 127.0.0.1） | T-03 | `backend/app.py`、`backend/db.py`、`requirements.txt`、`tests/conftest.py`、`tests/test_health.py` | `python -m pytest tests/test_health.py -q` 全绿；临时库建表两次幂等；删除临时库重建成功；`GET /api/health` 200 `code=0` `data.status="ok"`；`create_app(db_path=...)` 可用 | M | 通过 |
| T-05 | 设置 KV + API key 掩码 + 日志脱敏 | R-10、R-16 | T-04 | `backend/app.py`（settings 路由）、`backend/db.py`、`tests/test_settings.py` | pytest：保存假 key `test-key-abcd1234` 后 `GET /api/settings` 返回 `****1234` 且响应/日志无原文；`PUT` 省略 key 保持不变、空串清空；重启后读回 | M | 通过 |
| T-06 | 数据集与样本 API（CRUD/导入/上限/事务） | R-01、R-12 | T-04 | `backend/app.py`、`backend/db.py`、`tests/test_datasets.py`、`tests/test_samples.py` | pytest：CRUD 200/201/404；重名 409 E-08；空 input 422 E-19 且整批回滚（样本数不变）；>2000 条 422 E-24；>5000 条 422 E-25；删除被引用 409 E-09；分页参数 422 E-49 | L | 通过 |
| T-07 | Rubric API（维度/锚点/权重/默认五维） | R-02 | T-04 | `backend/app.py`、`backend/db.py`、`tests/test_rubrics.py` | pytest：初始化存在「默认五维」5 维权重合计 100；维度重名 409 E-11；权重 0 → 422 E-29；锚点缺失 422 E-30；停用全部 422 E-31；全量保存后读回一致 | M | 通过 |
| T-08 | 评测目标 API + LLM 双链路适配器 + 探活 | R-03、R-10、R-16 | T-05 | `backend/app.py`（targets 路由）、`backend/llm.py`、`tests/test_targets.py`、`tests/test_llm.py` | pytest（注入假 HTTP）：A/B 标识自动递增、复制生成 C、温度 2.5 → 422 E-35、连通性 `ok=true/false`（200）与 `elapsed_ms`、`ok=false` 时 `error` 非空；Ollama 探活 3 秒 + 模型存在判定；key 不出现在异常/日志 | L | 通过 |
| T-09 | 运行创建 + 快照冻结 + 线程队列 + 状态机 + 取消 + 重启对账/重跑 | R-04、R-13、R-12 | T-06、T-07、T-08 | `backend/app.py`（runs 路由）、`backend/runner.py`、`backend/db.py`、`tests/test_runs.py`、`tests/test_runner.py` | pytest：发起返回 201 + 进度；空数据集 422 E-37；未选版本 422 E-38；>5 版本 422 E-39；取消后 5 秒内 completed 不增；重启对账 running→interrupted 且已完成样本保留；interrupted 重跑 201 且原运行不变；快照后改 Rubric 历史详情不变 | L | 通过 |
| T-10 | 规则检查 + Judge 契约 + 解析降级 | R-05、R-15 | T-09 | `backend/scoring.py`、`backend/llm.py`（judge 调用）、`backend/app.py`（样本详情）、`tests/test_rule_check.py`、`tests/test_judge.py` | pytest（注入假裁判）：6 类规则逐项通过/失败；合法 JSON → 写 `judge_scores` 行数 = 启用维度数、加权分 2 位；非法 JSON 两次 → 样本 failed + `judge_error` + 维度分「—」、整批继续；score 2.5 → 契约失败、不写分数 | L | 通过 |
| T-11 | 指标聚合 + 进度接口 + 性能护栏 | R-06、R-13、R-14 | T-10 | `backend/metrics.py`、`backend/runner.py`、`backend/app.py`、`tests/test_metrics.py`、`tests/test_progress.py` | pytest：按 `specs/metrics.md` §5 手算示例断言六项数值；Nvalid=0 五项 `null` + 失败率 100.00；综合分 72.04；进度轮询字段齐全；阈值 3.00/2.99 边界 | M | 通过 |
| T-12 | BadCase 自动沉淀 + 标签/备注 + JSON/CSV 导出 | R-07 | T-11 | `backend/scoring.py`（沉淀判定）、`backend/app.py`（badcases 路由）、`backend/db.py`、`tests/test_badcases.py` | pytest：低分/规则失败/裁判标记三条件各沉淀 1 条且不重复；改标签/备注 200 且读回；非法标签 422 E-47；导出 JSON 字段齐全、CSV 有 BOM/表头/转义正确、行数 = 筛选条数 | L | 通过 |
| T-13 | 多版本对比 + 综合分推荐 + Markdown 报告 | R-08、R-09 | T-11 | `backend/app.py`（compare/report 路由）、`backend/metrics.py`、`backend/report.py`、`tests/test_compare.py`、`tests/test_report.py` | pytest：对比表/雷达/推荐正确；数据集或 Rubric 不一致 422 E-44；仅 1 运行 200 `comparable=false` + `hint`；报告 6 段齐全、未完成 422 E-46、下载 `Content-Disposition` 文件名规则、数值与接口一致 | L | 已完成（D-0010 修复，待复验） |
| T-14 | 前端页面（Vue3 + Vite + ECharts，8 页 + 联调） | R-01…R-11（UI 侧）、R-16 | T-13 | `frontend/package.json`、`frontend/package-lock.json`、`frontend/vite.config.js`、`frontend/src/**` | `npm run build` 成功；8 个页面可访问；空态/加载/错误/toast 齐全；375 汉堡菜单与表格滚动提示生效；`v-html`/`innerHTML` 0 命中；E2E 截图存档 | L | 通过 |
| T-15 | 示例资产 + 架构图 + 演示报告 + seed API | R-11、R-09（示例报告）、R-17（部分） | T-12、T-13 | `docs/examples/demo_dataset.json`、`demo_rubric.json`、`demo_targets.json`、`demo_report.md`、`badcase_sample.json`、`backend/seed.py`、`tests/test_seed.py`、`docs/architecture.md` | pytest：首次 seed 201 创建 1 数据集（≥20 条）/1 Rubric/2 版本；重复 seed 200 message「示例数据已导入」且条数不变；示例 JSON 可解析；`docs/architecture.md` Mermaid 可渲染 | M | 通过 |
| T-16 | 联调 + 四类测试补全 + verification 实测回填 | R-12…R-16（实测）、全部 R（回归） | T-14、T-15 | `tests/**`、`backend/**`、`frontend/**`、`docs/verification.md` | `python -m pytest -q` 全绿；四类测试各至少 1 用例（正常/错误/边界/持久化）；verification R 矩阵按实测回填，未执行项单列；E2E 走查截图 | L | 已完成（待验收） |
| T-17 | 发布准备 + GitHub push | R-17 | T-16 | `README.md`、`docs/screenshots/**`、`docs/examples/**`、`docs/architecture.md`、`LICENSE`、`.gitignore`、Git 仓库 | 按 README 四段命令逐条执行成功；仓库文件扫描无 `.env`/`db`/`node_modules`/`.venv`/真实 key；`gh repo view` 可访问；Mermaid 正常渲染 | M | 通过（已完成） |

## 2. R ↔ T 追溯（每个 R 至少 1 个 T）

| R | 任务 | 说明 |
|---|---|---|
| R-01 评测集与样本 | T-06、T-14 | 后端 API + 前端数据集页 |
| R-02 Rubric | T-07、T-14 | 后端 API + 前端 Rubric 页 |
| R-03 评测版本 | T-08、T-14 | 后端 API + LLM 适配 + 前端版本页 |
| R-04 批量对照评测 | T-09、T-14 | 运行创建/队列 + 前端发起页 |
| R-05 双层评分 | T-10 | 规则检查 + Judge 契约 |
| R-06 五大指标 | T-11 | 指标聚合与复算 |
| R-07 BadCase | T-12 | 沉淀/导出/人工维护 |
| R-08 对比看板 | T-13、T-14 | 对比接口 + 前端图表 |
| R-09 Markdown 报告 | T-13、T-15 | 报告接口 + 演示报告 |
| R-10 设置与安全 | T-05、T-08、T-14 | 设置/掩码 + LLM 配置 + 设置页 |
| R-11 示例资产 | T-15 | 示例数据 + seed |
| R-12 持久化与重启读回 | T-04、T-06、T-09、T-16 | 建库/事务/重启对账/测试 |
| R-13 异步任务与重启对账 | T-09、T-11、T-16 | 队列/状态机/重跑/测试 |
| R-14 性能与响应 | T-11、T-16 | 进度与实测 |
| R-15 可测试性与契约 | T-04、T-10、T-16 | 工厂/统一响应/替身/测试 |
| R-16 渲染安全与网络边界 | T-05、T-08、T-14、T-16 | 掩码/监听/前端渲染/测试 |
| R-17 发布与仓库交付 | T-15、T-17 | 示例资产 + 发布 |

断链检查：以上 17 个 R 均有 ≥1 个任务；任务表 14 个任务均有需求编号；依赖无环（拓扑序见 `plans/plan.md` §2）。**当前断链数 = 0**。

## 3. 任务完成定义（每个任务都要满足）

1. 只改「涉及文件」中声明的文件；新增文件在报告中声明。
2. pytest / 走查实测通过（命令 + 通过数/关键输出写入报告）。
3. 如规则有变，同步 requirements、本表、api-design/database-design、测试、verification（S-13）。
4. 更新 `.dsh-production/maker-report.md` 与 `state.json`；不提前做后续任务。
5. G5 前，`docs/verification.md` 中对应 R 行不得标「通过」；T-16 统一回填实测。

## 4. 变更记录

| 日期 | 变更 | 原因 |
|---|---|---|
| 2026-12-04 | 初版：T-04…T-17 共 14 个任务、R↔T 追溯、完成定义 | G3（T-03） |
