# 验证记录 · 轻量化评测中台

> 版本：v2.2（G6 交付）｜日期：2026-12-04｜状态：G6（通过，已交付）
> **记录规则**：本文件只记录**实际执行**过的验证（命令、样本、预期、实测、证据）；「未执行」≠「通过」；未实现项与待确认项单列，不得隐藏或默认通过。
> 规则来源：`requirements.md`（R-01…R-17）；测试在 G4/G5 随任务补充，T-16 汇总为四类测试，T-17 回填运行验收。

## 1. 门禁进度

| 门 | 内容 | 状态 | 证据 / 说明 |
|---|---|---|---|
| G0 交底 | brief + 基线审计 | 通过（架构师，2026-12-04） | 架构师运行档案 `runs/轻量化评测中台/` |
| G1 需求 | 本项目 AGENTS / conventions / requirements / user-stories / glossary / verification 骨架 | **通过（2026-12-04，D-0001 验收 PASS）** | 架构师结论：8 个交付文件 + 2 个协调文件与声明一致；R-01…R-17 批准；Q-01…Q-11 已裁决；证据见 `.dsh-production/maker-report.md` |
| G2 原型 | 单文件可点原型 + 走查截图 | **通过（2026-12-04，D-0002 验收 PASS）** | 架构师结论：8 路由可打开、模拟数据标注、`innerHTML`/`v-html`/`alert` 0 命中、无 CDN；6 张截图非空；原型 `prototype/index.html`；截图 `.dsh-production/evidence/g2-*.png` |
| G3 设计 | database-design / api-design / specs×4 / plans / tasks / ui-design / architecture + R 链贯通 | **通过（2026-12-04，D-0003 验收 PASS）** | 架构师结论：设计包齐全、R 链 6 文档 17/17、任务 14 个依赖无环、42 接口均标 R、12 表均标 R、审计 block=0；Mermaid 渲染留 T-17 |
| G4 编码 | 任务逐项验收（T-04…T-15） | **通过（2026-12-04，D-0012 后架构师复验）** | T-04…T-15 功能与任务级实测见 §7–§17；全量 `pytest 141 passed`（G5 补测后）；截图 E2E/console 0 error |
| G5 测试 | 四类测试 + R 矩阵实测 | **通过（2026-12-04，T-16 完成；架构师复验 141 passed）** | 全量 `pytest 141 passed`；R-01…R-16 实测 + R-17 发布后回填（详见 §2/§18/§19）；真实 50×2 压测 379.57s、重启读回、XSS/密钥/监听检查通过 |
| G6 运行 | 启动/走查/重启读回/README 四段/终检 + GitHub | **通过（2026-12-04，架构师终检「可交付」）** | 终检证据：运行档案 `acceptance.md`（仓库外，不发布）；仓库 public/main/匿名 200；remote tree 85 blobs 无禁用文件；release v1.0.0；架构师独立复跑 `pytest 141 passed`、health 200、数据可读；A-07 为 Vue/dist 机械误报（`frontend/src` 0 命中、XSS 实测通过），人工复核通过 |

## 2. R 矩阵（G5 / T-16 实测回填）

> 状态：通过 / 未执行。命令默认在项目根执行 `.\\.venv\\Scripts\\python.exe -m pytest ...`；证据路径相对项目根。

| R 编号 | 验收方式 | 状态 | 证据 / 命令 |
|---|---|---|---|
| R-01 评测集与样本管理 | 接口 + 页面 + 数据库断言 | **通过** | `tests/test_datasets.py` 10 + `tests/test_samples.py` 10 + `tests/test_boundaries.py::test_sample_input_length_boundary`；`test_import_rollback_on_invalid_item`（整批回滚）、`test_import_limit_2000`、`test_import_dataset_sample_limit_5000`、被引用 409；页面截图 `g4-datasets-1440.png`/`g4-dataset-detail-1440.png` |
| R-02 Rubric 管理 | 接口 + 页面断言 | **通过** | `tests/test_rubrics.py` 8 + `test_boundaries.py::test_rubric_name_length_boundary`；默认五维 5 维/权重 100；全停用 422；快照冻结 `test_runs.py::test_snapshot_frozen_after_edits` |
| R-03 评测目标（版本）管理 | 接口 + 连通性实测 | **通过** | `tests/test_targets.py` 10 + `tests/test_llm.py` 12 + `test_boundaries.py::test_target_temperature_boundaries`；真实 Ollama 探活（D-0006：`/api/tags` 200、模型 qwen2.5:7b；`POST /api/targets/1/test` ok）；E2E 真机版本 A/B |
| R-04 批量对照评测 | 接口 + 进度轮询 | **通过** | `tests/test_runs.py` 7 + `tests/test_runner.py` 9（含 `test_three_queued_runs_complete_independently`）+ `test_boundaries.py::test_run_parameter_upper_boundaries`；真实运行 1/2/3/13（压测 100 执行） |
| R-05 双层自动评分 | 接口 + judge_scores 断言 | **通过** | `tests/test_rule_check.py` 8 + `tests/test_judge.py` 16；`test_rule_failure_does_not_block_judge`、`test_judge_parse_failure_marks_sample_failed`（JC-01…05） |
| R-06 五大核心指标 | 固定样本集复算 | **通过** | `tests/test_metrics.py` 8（手算示例综合分 72.04、阈值 3.00/2.99、Nvalid=0、half-up）；`test_run_detail_returns_metrics_and_db_matches`；R-14 实测分母 Nvalid=48=50−2，指标可查看 |
| R-07 BadCase 自动沉淀 | 接口 + 导出文件校验 | **通过** | `tests/test_badcases.py::test_badcases_sunk_by_three_conditions_and_dedup`（三条件/去重/编辑/筛选/JSON-CSV）；真实 E2E 导出 `g4-badcases.json`/`g4-badcases.csv` |
| R-08 多版本对比看板 | 页面 + 接口断言 | **通过** | `tests/test_compare.py` 6（含 `test_compare_tie_break_prefers_label_order`）；E2E 对比截图 `g4-compare-1440.png`；422/单运行占位/雷达/折线/柱状/下钻 |
| R-09 Markdown 评测报告 | 文件内容校验 | **通过** | `tests/test_report.py` 5；真实报告 `g4-report.md`（1881B）、`t16-readme-report.md`（1890B）；未完成 422、数值一致 |
| R-10 设置与 LLM 连接安全 | 接口 + 日志 + 密钥扫描 | **通过** | `tests/test_settings.py` 13 + `tests/test_llm.py` 12 + targets 连通性；`g4-seed…`/`t16-security.txt`：v-html 0、真实 key 模式 0；迁移 `test_health.py::test_v1_schema_migrates_to_v2` |
| R-11 示例资产 | 页面 + 文件校验 | **通过（Mermaid GitHub 渲染待 T-17）** | `tests/test_seed.py` 5；`docs/examples/` 6 文件（数据集 25 条/五维/2 版本/报告/BadCase/README）；真实 201/200；Mermaid 静态核对（`docs/architecture.md` flowchart 节点覆盖浏览器/FastAPI/队列/SQLite/双链路），GitHub 实际渲染未执行（T-17） |
| R-12 数据持久化与重启读回 | 重启前后数据核对 | **通过** | 回滚 `test_import_rollback_on_invalid_item`、引用 409；真实服务停/启读回 `.dsh-production/evidence/t16-real-service.json` → `restart_readback.equal=true`（运行/样本/指标一致） |
| R-13 异步任务与重启对账 | 中断/取消/重跑实测 | **通过** | `tests/test_runner.py`（cancel/reconcile/rerun/no-dup/queue-3）；真实服务运行中强杀 → 重启 `interrupted`（2 条已完成结果保留、4 条 canceled）→ 重跑新运行 `succeeded`（t16-real-service.json `r12_r13`） |
| R-14 性能与响应 | 50×2 真机实测 + 计时 | **通过** | 真实 50 样本 × 2 版本：100 执行、**379.57s**、`succeeded`、failed=4（每版本 2）；接口延迟 max 62ms（datasets/settings/progress/index，76 次采样）；指标可查看、无挂起（t16-real-service.json `r14`） |
| R-15 可测试性与统一响应契约 | pytest + 状态码断言 | **通过** | 全量 `pytest -q` → **141 passed**；统一 `{code,message,data}` 与 422/404/409 原句断言分布于全部测试；临时库、`data/` 无测试库 |
| R-16 渲染安全与网络边界 | 页面 + 源码 + 监听地址 | **通过** | XSS 样本 DOM：无 `<img>` 标签、原文转义显示（`t16-xss-dom.html`）；`v-html`/`innerHTML` 0 命中；真实 key 模式 0 命中；监听仅 `127.0.0.1:8000`，局域网 IP 访问失败（`t16-security.txt`） |
| R-17 发布与仓库交付 | 仓库访问 + 文件扫描 + README | **通过** | GitHub public 仓库 `https://github.com/999888666jiang-dev/lightweight-eval-platform`（main，commit `7f5782b…` + 回填提交）；匿名 GET 200；remote tree 85 blobs，无 `.dsh-production`/`data/*.db`/`.venv`/`node_modules`/`frontend/dist`/`.env`；7 张截图 + LICENSE；`docs/architecture.md` 含 `mermaid` flowchart（GitHub 原生渲染）；release https://github.com/999888666jiang-dev/lightweight-eval-platform/releases/tag/v1.0.0 |

## 3. 四类测试矩阵（G5 实测）

| 类别 | 必测内容 | 状态 | 证据（测试名 / 通过数） |
|---|---|---|---|
| 正常 | 数据集导入 → 发起评测 → 指标/对比/BadCase/报告主流程 | **通过** | `test_runs::test_create_run_to_completion`、`test_metrics::test_run_detail_returns_metrics_and_db_matches`、`test_compare::test_compare_table_recommendation_radar_and_samples`、`test_badcases::test_badcases_sunk_by_three_conditions_and_dedup`、`test_report::test_report_content_and_download`、`test_seed::test_seed_then_create_run`；真实 E2E 运行 1/2/3/13/14/15 |
| 错误 | 非法输入、资源不存在、重复创建、运行状态不允许 | **通过** | `test_runs::test_run_creation_validation` / `test_missing_run_404` / `test_cancel_and_rerun_status_constraints`、`test_datasets::test_create_duplicate_409` / `test_delete_referenced_dataset_409`、`test_rubrics::test_rubric_validation_messages`、`test_targets::test_target_validation_messages`、`test_settings::test_settings_validation_422`、`test_samples::test_sample_validation_messages`、`test_report::test_report_requires_succeeded_run` |
| 边界 | 空数据集/空 Rubric、温度 0/2、长度上限、Nvalid=0、阈值 3.00/2.99、分页边界、导入 2000/5000 | **通过** | `tests/test_boundaries.py` 4（temp 0/2、input 10000/10001、Rubric 名 50/51、并发 3/超时 600）；`test_metrics::test_threshold_boundary_inclusive` / `test_nvalid_zero`；`test_samples::test_import_limit_2000` / `test_import_dataset_sample_limit_5000` / `test_sample_pagination_and_invalid`；`test_datasets::test_list_pagination_and_keyword` |
| 持久化 | 关闭重开临时库 / 真实重启读回运行结果 | **通过** | `test_settings::test_restart_readback`、`test_runner::test_restart_reconciliation_and_rerun`、`test_health::test_rebuild_after_delete`；真实服务停/启读回 `t16-real-service.json`（equal=true） |
| 汇总 | 全量测试 | **141 passed** | health 9 / settings 13 / datasets 10 / samples 10 / rubrics 8 / targets 10 / llm 12 / runs 7 / runner 9 / rule_check 8 / judge 16 / metrics 8 / badcases 1 / compare 6 / report 5 / seed 5 / boundaries 4 |

## 4. 发布门禁清单（G6 填充，未执行项不得勾选）

- [x] 四类测试实际通过（正常 / 错误 / 边界 / 持久化），有命令与通过数（§3，141 passed）
- [x] 真实 E2E 走查：`导入数据集 → 配两版本 → 跑评测 → 指标/对比/BadCase → 导出报告`，附截图（T-14 截图 + T-16 README 流程）
- [x] 重启服务后数据读回（数据集、运行、样本结果、指标）（§18，真实重启 equal=true）
- [x] 密钥扫描 0 命中：仓库、日志、URL、数据库之外无真实 key（`t16-security.txt`）
- [x] README 四段（安装 / 运行 / 测试 / 访问地址）按文档逐条执行成功（§18）
- [x] 访问地址与实测一致，仅监听 `127.0.0.1`（`t16-security.txt`）
- [x] GitHub 仓库可匿名访问，文件扫描无 `.env` / 数据库 / `node_modules` / `.venv` / 真实密钥（§19：public、匿名 200、tree 85 blobs 无禁用文件）
- [x] 用户确认项：按 brief A-01 默认仓库名 `lightweight-eval-platform`、public（D-0014 指令发布）

## 5. 记录模板（每项验证照此追加）

```text
- 日期时间：
- 规则 / 任务：
- 命令（含工作目录）：
- 样本 / 输入：
- 预期：
- 实测（通过数 / 失败数 / 关键输出）：
- 数据 / 页面状态：
- 证据路径（截图 / 输出文件）：
- 结论：通过 / 失败 / 未执行
```

## 6. 未实现 / 未执行 / 待确认

- 未实现：无（T-04…T-15 功能已交付；G4 已通过）。
- 未执行（如实记录）：
  - 真实远程 OpenAI 兼容调用：无真实 key，按 Q-10 用注入替身验证（`test_llm.py`、`test_settings.py`）；真实远程调用留 G6（仍无 key 则记「未执行（无 key）」）。
- 待确认：**无未决项**（Q-01…Q-11 已于 D-0002 裁决）。

## 7. G4 任务级实测（T-04）

> 只记录实际执行；R 矩阵仍保持「未执行」（T-16 统一回填）。本节验证骨架、迁移与健康检查，不验证业务 R。

- 日期：2026-12-04（T-04）
- 环境：项目 `.venv`（Python 3.12.7）；依赖见根 `requirements.txt`（23 行全部 `==`，与 `pip freeze` 差异 0）
- 命令与实测：
  - `.\.venv\Scripts\python.exe -m pytest -q` → **7 passed**，1 warning（starlette 1.10.0 建议 `httpx2` 的 StarletteDeprecationWarning，不影响结果）
  - 临时库自检（`.dsh-production/check-t04`，运行后已删除）：`GET /api/health` → 200 `{"code":0,"message":"ok","data":{"status":"ok","schema_version":1,"db_path":"app.db"}}`；`GET /` → 200 `{"code":0,"message":"ok","data":{"status":"backend-only","hint":"frontend not built"}}`
  - `PRAGMA foreign_keys=1`、`busy_timeout=5000`、`journal_mode=wal`
  - `sqlite_master`：**12 张表**（11 张业务表 + `schema_version`）与 **12 个索引**全部存在；`schema_version=1`
  - `init_db` 连续 3 次、删除 db 文件后重建 → 均为 12 表 + `schema_version=1`，无报错、无数据丢失
- 数据状态：`data/` 下 `*.db` 数量 = 0（测试只用临时库；临时库已删除）
- 未执行：R 矩阵与四类测试（G5/T-16）、业务接口（T-05 起）

## 8. G4 任务级实测（T-05）

> 只记录实际执行；R 矩阵仍「未执行」（T-16 统一回填）。

- 日期：2026-12-04（T-05，D-0005）
- 命令：`.\.venv\Scripts\python.exe -m pytest tests/test_settings.py -q` → **13 passed**（全量 39 passed）
- 接口实测（临时库 `.dsh-production/check-t05t06`，运行后已删除）：
  - `GET /api/settings` 默认 → 200 `{"code":0,"message":"ok","data":{"ollama":{"base_url":"","model":""},"openai":{"base_url":"","model":"","api_key_masked":""}}}`
  - `PUT /api/settings`（含假 key `test-key-abcd1234`）→ 200，`api_key_masked="****1234"`，**响应不含 key 原文**；GET 读回一致
  - `POST /api/settings/test`（注入假 LLM 客户端）→ 200 `{ok:true,elapsed_ms:12,error:null}`；替身收到 provider/base_url/model；失败态 `{ok:false,...}` 亦为 200
  - 非法 URL → 422 `base_url 必须是合法的 http(s) URL`（E-51）；空 base_url → 422 E-33；空 model → 422 E-32；非法 provider → 422 E-34
  - key 语义：缺省保持、空串清空、非空更新（掩码随之变化）
  - 重启读回：同一 db 重新 `create_app` 后 GET 与 PUT 结果一致
  - 日志：`caplog` 断言日志文本不含 key 原文；key 只存本地 SQLite（DB 断言）
- 数据状态：`data/*.db` 数量 0；临时库与自检脚本已删除
- 未执行：真实 Ollama / 远程 OpenAI 兼容连通性（使用注入替身；真实链路留 T-16/G6，Q-10）

## 9. G4 任务级实测（T-06）

> 只记录实际执行；R 矩阵仍「未执行」（T-16 统一回填）。

- 日期：2026-12-04（T-06，D-0005）
- 命令：`.\.venv\Scripts\python.exe -m pytest tests/test_datasets.py tests/test_samples.py -q` → **19 passed**（datasets 9 / samples 10；全量 39 passed）
- 接口实测（临时库，已删除）：
  - `POST /api/datasets` → 201 `{id,name,sample_count:0,...}`；重名 → 409 `数据集名称已存在`；空名 → 422 E-17；超 50 字 → 422 E-18
  - `PATCH /api/datasets/{id}` 重命名 200；改成已有名 409；不存在 404 E-01
  - `DELETE /api/datasets/{id}` → 200；被 `runs` 引用时 409 `该数据集已被评测运行引用，不能删除`（测试直接插入 runs 引用行构造）
  - 样本：新增 201 / 列表分页 / 编辑 200 / 删除 200；空 input → 422 E-19；input >10000 → 422 E-20；reference >10000 → 422 E-21；metadata 非对象 → 422 E-22；不存在 404 E-02
  - 批量导入：2 条 → 201 `{imported:2,sample_count:3}`；含非法项（整批）→ 422 `样本 input 不能为空`，接口与数据库样本数均保持 3（**整批回滚**）；>2000 条 → 422 E-24；数据集已有 4999 条再导入 2 条 → 422 E-25 且保持 4999
  - 分页 `page=0` / `page_size=0` / `page_size=101` → 422 E-49
- 数据状态：`data/*.db` 数量 0；测试全部使用临时库
- 未执行：R 矩阵与四类测试（T-16）

## 10. G4 任务级实测（T-07）

> 只记录实际执行；R 矩阵仍「未执行」（T-16 统一回填）。

- 日期：2026-12-04（T-07，D-0006）
- 命令：`.\.venv\Scripts\python.exe -m pytest tests/test_rubrics.py -q` → **8 passed**（全量 70 passed）
- 接口实测（临时库，已删除）：
  - 默认五维：初始化后 `GET /api/rubrics` 含「默认五维」1 条，`is_builtin=true`，5 维度、5 启用、权重合计 100；重复 `create_app` 不重复创建
  - 创建/详情/全量保存：`POST /api/rubrics` 201 → `GET` 读回一致；`PUT` 全量替换维度后读回一致（增/删/改生效，position 重排）
  - 校验：空名称 422 E-26；>50 字 422 E-52；重名 409 E-10；维度空名 422 E-27；>30 字 422 E-28；权重 0 → 422 E-29；锚点缺失 → 422 E-30；全停用 → 422 E-31；维度重名 409 E-11；不存在 404 E-03
  - 被引用删除：插入 `runs.rubric_id` 引用行后 `DELETE` → 409 E-12，数据保留
  - 子资源删除：删除 Rubric 时先删其 `rubric_dimensions` 再删主记录（否则 FK RESTRICT 会误 409），已覆盖
- 数据状态：`data/*.db` 数量 0

## 11. G4 任务级实测（T-08）

> 只记录实际执行；R 矩阵仍「未执行」（T-16 统一回填）。

- 日期：2026-12-04（T-08，D-0006）
- 命令：`.\.venv\Scripts\python.exe -m pytest tests/test_targets.py tests/test_llm.py -q` → **22 passed**（targets 10 / llm 12；全量 70 passed）
- 版本 API 实测（临时库，已删除）：
  - 创建 A/B/C 自动标识、`status=untested`、temperature 默认 0.7；列表按标识顺序
  - 校验：provider 非法 422 E-34；base_url 空 422 E-33；URL 非法 422 E-51；model 空 422 E-32；温度 2.5 → 422 E-35；max_tokens 0 → 422 E-36；system_prompt 空 → 422 E-53
  - PUT 部分更新（label 不可改）；COPY 生成下一标识且配置一致；DELETE；被 `run_targets` 引用删除 409 E-13；不存在 404 E-04
  - 连通性（注入替身）：成功 200 `{ok:true,elapsed_ms:21,error:null}` 且目标状态变 `available`、`last_test_at` 有值；失败 200 `ok=false` 且状态 `unreachable`
  - OpenAI 兼容无 key：200 `ok=false` + 可读 error（不访问网络、不 500）
- **真实 Ollama 探活证据（只读，本机 127.0.0.1:11434；无外部网络、无真实远程 key）**：
  - `GET http://127.0.0.1:11434/api/tags` → **200**，耗时 47ms，模型列表 `['qwen2.5:7b','nomic-embed-text:latest','qwen3-vl:8b']`，含目标模型 `qwen2.5:7b` = True
  - 适配器 `probe_ollama` → `{"ok":true,"elapsed_ms":14,"error":null}`；`test_connection("ollama", ...)` → `{"ok":true,"elapsed_ms":31,"error":null}`
  - API `POST /api/targets/{id}/test`（临时库、真实 Ollama）→ 200 `{"code":0,"message":"ok","data":{"ok":true,"elapsed_ms":31,"error":null}}`；目标 `status="available"`、`last_test_at` 已写入
- 适配器单测（注入假 HTTP，不联网）：Ollama tags 成功/模型缺失/连接失败；OpenAI 无 key/成功（Authorization 头）/HTTP 500；chat 两端内容解析；超时重试 1 次成功；HTTP 400 不重试；错误信息不含 key
- 数据状态：`data/*.db` 数量 0；临时库与自检脚本已删除

## 12. G4 任务级实测（T-09）

> 只记录实际执行；R 矩阵仍「未执行」（T-16 统一回填）。

- 日期：2026-12-04（T-09，D-0007）
- 命令：`.\.venv\Scripts\python.exe -m pytest tests/test_runs.py tests/test_runner.py -q` → **15 passed**（runs 7 / runner 8；全量 **87 passed**）
- 环境：worker 线程默认 2（`EVAL_WORKER_THREADS` 1–3）；测试注入快速/可控假 LLM，不联网
- R-04 证据（正常/错误/取消）：
  - 2 样本 × 2 版本 → `POST /api/runs` 201，`total=4`，进度 `completed` 递增至 4、`percent=100.0`、状态 `succeeded`；`run_samples` 共 4 行，输出来自注入 LLM
  - 错误路径：空数据集 422 E-37；未选版本 422 E-38；6 版本 422 E-39；并发 0 → E-41；超时 0/601 → E-42；重试 4 → E-43；非法 rule_config（负数/非法正则）→ E-40；数据集/Rubric/版本不存在 → 404 E-01/E-03/E-04；运行不存在 404 E-05
  - 取消：运行中 `POST /cancel` → 200、状态 `canceled`、样本全部 `canceled`；被阻塞的模型调用返回后结果被丢弃，completed 不再增加（R-04 验收 3）；终态取消 → 409 E-14
- R-13 证据：
  - 重启对账：手工构造 `running` 运行（1 succeeded + 1 pending）→ 重新 `create_app` 后运行 `interrupted`、pending 样本 `canceled`、已完成输出保留（R-13 验收 2）
  - 重跑：对 `interrupted` 运行 `POST /rerun` → 201 新运行、`parent_run_id` 指向原运行、全量重执行并 `succeeded`；原运行仍 `interrupted`、completed 不变（不覆盖）
  - 非 `interrupted` 运行重跑 → 409 E-15
  - 无重复执行：2 样本 × 2 版本 → `run_samples` 行数 **4**、`(run_target_id, sample_index)` 去重后 **4**（R-13 验收 3）
  - 单样本失败不中断：1 条模拟 LLM 失败 → 运行仍 `succeeded`、`completed=2`、`failed=1`，失败样本 `failure_reason` 非空、另一条成功
  - 并发护栏：`concurrency=1` 时注入跟踪型 LLM 实测同一运行最大并发调用数 = 1（worker 池默认 2，验证运行级信号量生效）
- R-12 / 快照冻结证据：
  - 创建运行的单事务写入 runs + run_targets + 全部 pending run_samples；`create_app` 重启后运行与样本可读回
  - 创建后修改 Rubric 名称 / 版本 model → `GET /api/runs/{id}` 仍返回旧快照（`rubric_name` 与 `targets[].model` 不变）
  - schema v2：`run_samples.failure_reason` 列存在；构造 v1 结构库后 `init_db` 自动迁移到当前版本（测试覆盖）
- R-14（基础）：进度接口返回 status/completed/total/failed/percent/started_at/finished_at + 各版本进度；性能实测留 T-16
- 数据状态：`data/*.db` 数量 0；测试临时库删除；TestClient 退出后 worker 线程回收（`active_thread_count()==0`）
- 未执行：真实 Ollama 全流程运行评测（T-16）、指标/裁判（T-10/T-11）、R 矩阵与四类测试（T-16）

## 13. G4 任务级实测（T-10 / T-11）

> 只记录实际执行；R 矩阵仍「未执行」（T-16 统一回填）。

- 日期：2026-12-04（T-10 / T-11，D-0008）
- 命令：`.\.venv\Scripts\python.exe -m pytest tests/test_rule_check.py tests/test_judge.py tests/test_metrics.py -q` → **32 passed**（rule_check 8 / judge 16 / metrics 8；全量 **119 passed**）
- **T-10（R-05）证据**：
  - JC-01 规则 JSON 合法性：`require_json` 对 `{"a":1}` 通过、对「好的，答案 1」失败（items/detail 正确）；6 类规则（非空/长度/JSON/必须命中关键词与正则/禁止词/参考答案完全与包含匹配）逐项通过/失败；未启用项跳过
  - JC-02 规则失败不阻断裁判：运行 `rule_config.require_json=true`、生成输出非法 JSON → 样本 `rule_passed=false` 但 `status=succeeded`、`judge_scores` 5 行、`weighted_score=4.0`（裁判照常）
  - JC-03 合法裁判契约：默认五维 → `judge_scores` 行数 = 5、加权分 2 位、tags 落库；`run_samples.rule_result/rule_passed/judge_tags` 均写入
  - JC-04 裁判解析失败：连续两次非法 JSON → 样本 `status=failed`、`judge_error` 非空（「裁判解析失败：…」）、`weighted_score=null`、**judge_scores 0 行**、运行 `succeeded` 且 `failed=1`，裁判恰好调用 2 次（整批继续）
  - JC-05 契约违规：score=2.5 → 样本 failed；缺维度 / 未知维度 / 非法标签 / scores 非数组 单测均抛 `JudgeError`；reason>500 截断保存、tags 去重
  - 提示词：包含启用维度（key/名称/说明/权重/1–5 锚点）、input/output/reference；停用维度不出现；不含 key
  - 规则检查结果结构：每项 `{type,label,passed,detail}`；规则通过 = 全部启用项通过
- **T-11（R-06 / R-08 口径）证据**：
  - 手算示例（specs/metrics.md §5）：Ntotal=10、Nfailed=1 → 失败率 10.00、指令跟随 66.67、任务完成 55.56、幻觉 11.11、合规 88.89、质量 3.80、**综合分 72.04**（逐项断言）
  - 阈值边界：S=3.00 计入完成、S=2.99 不计入；质量均分 2.995 → half-up 3.00
  - Nvalid=0：五项 `null`、失败率 100.00、综合分 `null`（不显示 0、不除零）
  - 舍入：half-up 2 位（2.675→2.68、1.005→1.01、2.994→2.99）
  - 集成：2 样本 × 默认五维、裁判 score=4 → 详情 `targets[0].metrics`：n_total=2、n_valid=2、失败率 0.00、指令/完成/合规 100.00、幻觉 0.00、质量 4.00、**综合分 98.00**；与 DB `run_targets.metrics` 逐字段一致；judge_scores 10 行
  - `canceled` 运行：详情 `targets[].metrics = null`，DB `run_targets.metrics` 为 NULL（不写指标）
- 数据状态：`data/*.db` 数量 0；临时库删除
- 未执行：BadCase / 对比 / 报告 / seed / 前端（T-12 起）；R 矩阵与四类测试（T-16）；真实 Ollama 全流程（T-16）

## 14. G4 任务级实测（T-12 / T-13）

> 只记录实际执行；R 矩阵仍「未执行」（T-16 统一回填）。

- 日期：2026-12-04（T-12 / T-13，D-0009）
- 命令：`.\.venv\Scripts\python.exe -m pytest tests/test_badcases.py tests/test_compare.py tests/test_report.py -q` → **8 passed**（badcases 1 / compare 4 / report 3；全量 **127 passed**）
- **T-12（R-07）证据**：
  - 自动沉淀：4 样本（低分 S=2.0 / 规则失败 / 裁判标签「幻觉」/ 正常）→ 运行 `succeeded` 后 BadCase **3 条**，正常样本未入库；`source='auto'`、dataset/version/run_id/score/tags 正确
  - 去重：对同一运行再次 `sink_badcases_for_run` → 新增 **0** 条，列表仍 3 条（`UNIQUE(run_id, run_sample_id)`）
  - 人工编辑：PATCH 标签 `["幻觉","多轮断裂"]` + 备注（含逗号、双引号、换行）读回一致；非法标签 422 E-47；不存在 404 E-07
  - 筛选：`tag=幻觉` → 1 条；`dataset_id` / `run_id` / `target_id` → 各 3 条；非法标签 422
  - JSON 导出：`application/json; charset=utf-8`、`attachment`、数组 3 条、字段 `id/dataset/version/input/output/reference/tags/note/score/run_id`、无 key
  - CSV 导出：`text/csv`、**UTF-8 BOM**、首行表头固定、行数 = 3+1、含逗号/引号/换行的备注正确转义、`tags` 以 `|` 连接；非法 format 422 E-48
  - 编辑后的 `badcases` 行数 3（DB 直查一致）
- **T-13（R-08 / R-09）证据**：
  - 对比：同数据集同 Rubric 两运行（S=4.0 / S=2.0）→ 综合分 **98.00 / 64.00**；`recommended_run_id` 为高者（版本 A）；雷达轴 `quality=80.00/40.00`、`hallucination_suppression=100.00`；样本下钻 2 条、版本输出与加权分一致
  - 对比错误路径：数据集不一致 → 422 E-44；Rubric 不一致 → 422 E-44；单运行 → 200 `comparable=false` + hint「仅 1 个版本，无法对比」；>5 个 → 422 E-45；不存在 → 404 E-05；`canceled` 运行不参与（仅剩 1 个已完成 → comparable=false）
  - 报告：`POST /api/runs/{id}/report` 201，文件名 `report-报告数据集-run-<id>-<YYYYMMDD-HHMMSS>.md`；六段齐全（概览 / 运行参数 / 五项指标 / 对比与推荐 / Top 5 BadCase / 复现命令）；指标值 **63.33**、质量 3.33 与详情一致；推荐版本、BadCase 输入、`curl` 复现命令存在
  - 报告下载：`GET` 返回 `text/markdown; charset=utf-8`；`Content-Disposition` 含 `filename*=UTF-8''` 且解码文件名与 POST 一致；正文与 POST 生成内容一致
  - 报告错误路径：`canceled` 运行 → 422 E-46；不存在 → 404 E-05；文件名清洗：数据集名「报告 数据集/测试」→ 「报告_数据集_测试」（无 `/ \ 空格`）
- 数据状态：`data/*.db` 数量 0；临时库删除
- 未执行：seed / 前端（T-14 起）；R 矩阵与四类测试（T-16）；真实 Ollama 全流程（T-16）

## 15. 修复记录（D-0010：T-13 报告指标时序竞态）

> 只记录实际执行；R 矩阵仍「未执行」（T-16 统一回填）。

- 日期：2026-12-04（D-0010）
- **根因确认（与架构师定位一致）**：`runner._finalize_metrics` 在 `runs.status` 置 `succeeded` **之后**才聚合指标，且异常仅记日志；`report.build_report` 见指标缺失即抛 `ReportError` → 422 E-46。于是「刚变 succeeded 的瞬间」生成报告得到误导性 422，聚合真失败时可能永久 422。
- **修复内容**：
  1. `backend/metrics.py`：新增 `metrics_ready()` / `ensure_run_metrics()`（succeeded 且指标缺失时同步聚合，幂等）；`store_run_metrics` 已就绪时直接返回。
  2. `backend/report.py`：生成前调用 `ensure_run_metrics`；同一窗口的 BadCase 沉淀也幂等补齐；指标仍缺失 → `ReportError("metrics_unavailable")`。
  3. `backend/app.py`：报告 POST/GET 与 `GET /api/compare` 读取前同步自愈；`422 E-46` 仅用于运行确实未完成；自愈失败返回 **500** + 可读 message「运行指标聚合失败，请稍后重试」，不返回 200 空数据。
  4. `backend/runner.py`：聚合/沉淀异常仍不杀 worker，日志补 `run_id`。
  5. 状态语义、schema、依赖均未改。
- **回归用例（新增 3 个，原用例保留未放宽）**：
  - `test_report_immediately_after_succeeded_and_self_heal`：只等状态 succeeded 即 POST 报告 → 201；清空 metrics 后再 POST → 201 且指标写回；
  - `test_report_metrics_failure_returns_readable_error`：指标聚合抛异常 → 500 + 指定 message + `data=null`（GET 同样 500）；
  - `test_compare_self_heals_missing_metrics`：清空两运行指标后 GET compare → comparable=true 且指标写回；
  - 保留 `test_report_filename_sanitizes_dataset_name`（未删除、未放宽）。
- **测试确定性处理（不改产品语义）**：清空指标前显式 `runner.shutdown()`，避免 worker 重复 finalize 写回；报告 POST/GET 各自生成时间戳，文件名断言改为格式/数据集/run id（产品要求文件名含生成时间，秒级不同是正确行为），markdown 正文仍要求一致。
- **稳定性复跑（修复后实际输出）**：
  - 全量 `.\\.venv\\Scripts\\python.exe -m pytest -q` 连续 5 次：`130 passed` × 5；
  - `pytest tests/test_compare.py tests/test_report.py -q` 连续 10 次：`10 passed` × 10；
  - 结论：未再出现偶发失败。
- **未执行**：seed / 前端（T-14 起）；R 矩阵与四类测试（T-16）。

## 16. G4 任务级实测（T-14：前端 + 真实 E2E + README 实测）

> 只记录实际执行；R 矩阵仍「未执行」（T-16 统一回填）。

- 日期：2026-12-04（D-0011）
- **依赖与构建**（`frontend/package.json` 精确 pin + `package-lock.json`）：
  - `vue 3.5.47`、`vue-router 4.6.5`、`echarts 6.1.0`、`vite 7.3.8`、`@vitejs/plugin-vue 6.1.1`
  - `npm install` → `added 40 packages in 8s`（exit 0）
  - `npm run build` → Vite 7.3.8，`632 modules transformed`，产物 `dist/index.html` + `dist/assets/index-*.js`（1,292.91 kB，gzip 436.73 kB）+ `index-*.css`（7.21 kB），`built in 5.7–6.1s`（exit 0）
- **8 个页面清单**（hash 路由，直接访问/刷新不 404）：
  `/#/dashboard` 概览、`/#/datasets` 数据集（列表/详情）、`/#/rubrics` Rubric、`/#/targets` 评测版本、`/#/runs` 评测运行（列表/发起/详情）、`/#/compare` 版本对比、`/#/badcases` BadCase、`/#/settings` 设置
- **真实 E2E（真实服务 + 本机 Ollama qwen2.5:7b）**：
  - 服务：`.\\.venv\\Scripts\\python.exe run.py` → `127.0.0.1:8000`；`GET /api/health` 200（schema v2）；`GET /` 返回前端 index；E2E 后已停止服务
  - 数据集：`G4 E2E 中文指令集`，3 条中文样本（导入接口 201）
  - 版本：A = qwen2.5:7b + 「严谨简洁」提示词；B = 同模型 + 「友好分点」提示词；均指向 `http://127.0.0.1:11434`
  - 运行 A（单版本）：`succeeded`，3/3，失败 0，**22.15s**；指标：失败率 0.00 / 指令 100.00 / 完成 100.00 / 幻觉 0.00 / 合规 100.00 / 质量 5.00 / 综合分 **100.00**
  - 运行 B（单版本）：`succeeded`，3/3，失败 0，**12.10s**；质量 4.93 / 综合分 **99.87**；样本裁判加权分 4.8/5.0/5.0，`judge_error` 均为空（真实 Ollama 裁判调用成功）
  - 对比 A/B：`comparable=true`，推荐 A，雷达与逐样本下钻正常；真实时间见 `g4-e2e.json`
  - 追加运行 C（B + `must_include=__E2E_NEVER_PRESENT__`，用于触发规则失败）：`succeeded` 3/3，**14.23s**；指令跟随 0.00、任务完成 0.00、综合分 45.00；BadCase 自动沉淀 **3 条**
  - 报告：`POST /api/runs/1/report` 201；下载文件 `g4-report.md`（1,881 bytes，6 段齐全，含复现命令）
  - 导出：`g4-badcases.json` / `g4-badcases.csv`（UTF-8 BOM、表头、3 条）
  - 证据文件：`.dsh-production/evidence/g4-e2e.json`、`g4-report.md`、`g4-badcases.json`、`g4-badcases.csv`
- **走查截图（headless Chrome 158 + CDP）**：1440 宽 8 页各 1 张 + 概览 375 宽 + 汉堡抽屉展开 1 张，共 11 张，位于 `.dsh-production/evidence/g4-*.png`；`g4-console.json` 记录逐页错误，`TOTAL_CONSOLE_ERRORS=0`，375 页面无横向溢出（`scrollWidth == innerWidth`）。
- **README 四段命令实测**：`pip install -r requirements.txt`（23 行 already satisfied，exit 0）、`npm install`/`npm run build`、`pytest -q`（130 passed）、`run.py` + `http://127.0.0.1:8000` 访问；均为本次实际执行命令。
- **测试适配**：`test_data_dir_has_no_test_db` 允许 `data/app.db`（run.py 正式库/E2E 演示数据），仍禁止其它测试库写入 `data/`；全量 **130 passed**。
- 未执行：seed 示例资产（T-15）、G5 测试、R 矩阵与四类测试、GitHub 发布（T-17）。

## 17. G4 任务级实测（T-15：示例资产 + seed）

> 只记录实际执行；R 矩阵仍「未执行」（T-16 统一回填）。

- 日期：2026-12-04（D-0012）
- **示例文件清单与条数**（`docs/examples/`，全部 JSON 可解析）：
  - `demo_dataset.json`：数据集「示例-中文指令」，**25 条**中文样本（指令跟随 5 / 常识 5 / 写作 5 / 多轮澄清 3 / 安全合规 3 / 真实性 4），含可选 reference/metadata；
  - `demo_rubric.json`：「默认五维」，5 维各权重 20（合计 100），1–5 锚点 + judge_prompt；
  - `demo_targets.json`：2 个 Ollama 配置（qwen2.5:7b，temperature 0.2 / 0.7，不同 System Prompt）；
  - `demo_report.md`：含「演示数据」声明的 6 段演示报告；
  - `badcase_sample.json`：2 条 BadCase 示例（标签/备注/加权分）；
  - `README.md`：文件用途、一键导入、示例与真实数据边界。
- **真实库导入实测**（`data/app.db`，保留 E2E 数据）：
  - 导入前：datasets=1、rubrics=1、targets=2（E2E 数据；无示例数据集）
  - 首次 `POST /api/seed` → **201**，message `示例数据已导入成功`；创建示例数据集（id=2，**25 条样本**）与 Missing 示例版本；「默认五维」已存在 → 复用（不重复创建）；
  - 二次 `POST /api/seed` → **200**，message **`示例数据已导入`**，`data.already=true`，`created={datasets:0,samples:0,rubrics:0,targets:0}`；datasets=2、rubrics=1、targets=3（示例配置 B 与 E2E 版本 B 配置一致被去重复用；全新库由测试证明首次创建 2 个版本）
  - 对比导入前后：数据集/样本/版本条数不再变化，无重复记录
- **自动化测试**（`tests/test_seed.py`，5 个）：示例文件解析与条数；首次 201 + 样本 ≥20 + 版本 2 + 默认 Rubric 1；二次 200 + 原句 + 条数不变；删除版本后再导入只补 2 个版本；缺文件/损坏文件 422 可读 message；示例数据集 + 默认五维 + 示例版本可发起运行并用注入替身跑完。全量 **135 passed**。
- **前端入口**：概览页与设置页「导入示例数据」按钮启用（真实调用 `POST /api/seed`）；数据集空态增加导入引导；设置页展示导入摘要（数据集/样本数/Rubric/版本数）。
- **截图（1440）**：`g4-seed-dashboard-1440.png`、`g4-seed-dashboard-toast-1440.png`（toast「示例数据已导入」）、`g4-seed-settings-1440.png`、`g4-seed-settings-toast-1440.png`、`g4-seed-datasets-1440.png`；`TOTAL_CONSOLE_ERRORS=0`。
- **README**：新增「示例数据」小节与一键导入说明；测试数更新为 135。
- 未执行：G5 测试、R 矩阵回填（T-16）、发布（T-17）。

## 18. G5 汇总（T-16 实测，2026-12-04）

- **全量测试**：`.\.venv\Scripts\python.exe -m pytest -q` → **141 passed**，1 warning（StarletteDeprecationWarning），约 28s；新增 `tests/test_boundaries.py` 4 个、`test_runner::test_three_queued_runs_complete_independently`、`test_compare::test_compare_tie_break_prefers_label_order`。
- **R 矩阵回填**：R-01…R-17 = 通过（R-17 已发布后回填，详见 §19）；详见 §2。
- **四类测试**：正常 / 错误 / 边界 / 持久化均通过，详见 §3。
- **R-14 真实压测（未缩小规模）**：50 条样本 × 2 版本 = 100 次执行，真实 Ollama `qwen2.5:7b`，并发 2；`succeeded`，总耗时 **379.57s**，failed=4（每版本 2），`sample_rows=100`；版本 A 指标：n_total=50 / n_valid=48 / 失败率 4.00 / 指令 100.00 / 完成 100.00 / 幻觉 0.00 / 合规 97.92 / 质量 4.95 / 综合 99.60；运行期间接口延迟 max：datasets 47ms、settings 32ms、progress 62ms、index 32ms（76 次采样）；无挂起。证据 `.dsh-production/evidence/t16-real-service.json` → `r14`。
- **R-16 安全四项**（证据 `t16-security.txt` / `t16-xss-dom.html`）：
  1. 样本 input=`<img src=x onerror=alert(1)>` → 真实页面 DOM dump：无 `<img>` 标签、原文以转义文本显示（`&lt;img…`），无弹窗；
  2. 前端/后端源码 `v-html`、`innerHTML` → **0 命中**；
  3. 真实 key 模式扫描（排除 `.venv`/`node_modules`/`data/`）→ **0 命中**；
  4. 服务监听仅 `127.0.0.1:8000`；局域网 IP `172.18.176.1:8000` 访问失败（URLError/连接拒绝）；页面与 API 同源。
- **R-12 / R-13 真实服务记录**（`t16-real-service.json`）：运行中强杀进程 → 重启 → 原运行 `interrupted`（2 条已完成结果保留、4 条 canceled）→ 重跑生成新运行 `succeeded`；再次停/启后「运行/样本/指标」读回一致（`restart_readback.equal=true`）。
- **README 四段终检（逐条执行）**：
  - 安装：`.\.venv\Scripts\python.exe -m pip install -r requirements.txt` → 23 行 already satisfied（exit 0）；`cd frontend; npm install` → `up to date`（exit 0）；
  - 运行：`.\\.venv\\Scripts\\python.exe run.py` → `http://127.0.0.1:8000`，`GET /api/health` 200、`GET /` 200（473B index）；
  - 测试：`.\.venv\Scripts\python.exe -m pytest -q` → 141 passed；
  - 访问：真实 API 走查「`POST /api/seed` → 发起 2 个评测运行 → 指标/对比/报告」成功（运行 14/15 均 succeeded，推荐 A，报告 `t16-readme-report.md` 1,890B）；页面走查截图见 T-14 `g4-*.png`。
- **未执行**：真实远程 OpenAI 调用（无 key）；其余均已执行，见 §6。

## 19. G6 运行与发布（T-17，2026-12-04）

- **发布前清洗（已实际修改）**：
  - `AGENTS.md` 3 处绝对路径 → 通用描述（开工任务书/工作区基线在仓库外）；
  - `docs/conventions.md` 5 处 → 通用描述（工作区基线、合规总览、仓库根 `.venv`）；
  - `docs/requirements.md` 1 处 → 开工任务书（仓库外）；
  - `prototype/README.md` 1 处 `file:///E:/...` → 「直接双击本目录下的 `index.html`」。
- **三项扫描（发布前，证据 `.dsh-production/evidence/publish-scan.txt`）**：79 个文本文件扫描；绝对路径命中 **0**；真实密钥模式命中 **0**；待提交集合 85 文件，无 `.dsh-production`/`data/*.db`/`.venv`/`node_modules`/`frontend/dist`/`.env`/日志。
- **新增发布资产**：`docs/screenshots/` 7 张（dashboard/runs/run-detail/compare/badcases/settings 1440 + dashboard 375）；`LICENSE`（MIT，`Copyright (c) 2026 999888666jiang-dev`）；README 增截图、架构图链接、「本地 Demo / key 运行期提供」声明、许可段；`.gitignore` 补 `*.log`。
- **Git 与发布**：
  - `git init -b main`；用户 `999888666jiang-dev` / 邮箱 noreply；提交 `7f5782b30995a0ea396582c9c34a217342ce3201`（85 files, 17588 insertions）；
  - `E:\gh.exe repo create lightweight-eval-platform --public --source . --remote origin --push` → 成功；仓库 **https://github.com/999888666jiang-dev/lightweight-eval-platform**（public，默认分支 `main`）；
  - `gh repo view … --json url,visibility,defaultBranchRef` → `{"url":"https://github.com/999888666jiang-dev/lightweight-eval-platform","visibility":"PUBLIC","defaultBranchRef":{"name":"main"}}`；
  - 匿名访问（无头/无 cookie）`https://github.com/999888666jiang-dev/lightweight-eval-platform` → **HTTP 200**；raw README 200；
  - remote tree（`gh api repos/…/git/trees/HEAD?recursive=1`）：**85 blobs**，无 `.dsh-production`/`data/*.db`/`.venv`/`node_modules`/`frontend/dist`/`.env`/日志；含 7 张 `docs/screenshots/` 与 `LICENSE`；
  - `docs/architecture.md` 远程内容含 ` ```mermaid ` + `flowchart`（GitHub 原生渲染），节点覆盖浏览器/FastAPI/队列/SQLite/Ollama/OpenAI 兼容；
  - Release：https://github.com/999888666jiang-dev/lightweight-eval-platform/releases/tag/v1.0.0（tag `v1.0.0`）。
- **发布后回填**：R-17 = 通过；G5 = 通过；G6 = 进行中（发布完成，待架构师终检）；README 状态改「v1.0 / G6 运行交付」；`tasks.md` T-17 通过；回填内容以独立 docs 提交推送。
- 本地服务已停止；`data/app.db`（实测数据）未提交（Git 忽略）。
- **终检结论（2026-12-04）**：**可交付（G0–G6 全部通过）**。终检证据：运行档案 `acceptance.md`（仓库外，不发布）；架构师独立复跑 `pytest -q` → 141 passed、真实启动 health 200 / `/` 200、运行数据可读；`git status` 干净、服务已停。审计 A-07 为 Vue 框架/dist 的机械误报（`frontend/src` 0 命中、XSS 实测通过），已在 acceptance 记录人工复核结论，仓库无需改动。

## 20. 变更记录

| 日期 | 变更 | 原因 |
|---|---|---|
| 2026-12-04 | 初版骨架（T-01）：门禁、R 矩阵、四类测试、发布门禁、记录模板 | G1 需求包 |
| 2026-12-04 | G2 通过、G3 通过、G4 进行中；新增 G4 任务级实测（T-04） | D-0004 / T-04 |
| 2026-12-04 | G4 进行中（T-06）；新增 T-05 / T-06 实测；全量 39 passed | D-0005 / T-05、T-06 |
| 2026-12-04 | G4 进行中（T-08）；新增 T-07 / T-08 实测（含真实 Ollama 探活）；全量 70 passed | D-0006 / T-07、T-08 |
| 2026-12-04 | G4 进行中（T-09）；新增 T-09 实测（运行/取消/对账/重跑/快照/并发）；schema v2；全量 87 passed | D-0007 / T-09 |
| 2026-12-04 | G4 进行中（T-11）；新增 T-10 / T-11 实测（规则/裁判/指标）；全量 119 passed | D-0008 / T-10、T-11 |
| 2026-12-04 | G4 进行中（T-13）；新增 T-12 / T-13 实测（BadCase/对比/报告）；全量 127 passed | D-0009 / T-12、T-13 |
| 2026-12-04 | G4 进行中（T-13 修复 D-0010）：报告/对比指标自愈；新增 3 个回归用例；全量 130 passed（5 次稳定性复跑通过） | D-0010 |
| 2026-12-04 | G4 编码完成（T-14 待验收）：Vue3/Vite/ECharts 前端 8 页、真实 Ollama E2E、截图/报告/导出、README 四段实测；全量 130 passed | D-0011 / T-14 |
| 2026-12-04 | G4 编码完成（T-15 待验收）：docs/examples 示例资产 + `POST /api/seed` 幂等导入 + 前端入口；全量 135 passed | D-0012 / T-15 |
| 2026-12-04 | G4 通过；G5 进行中（T-16 待验收）：四类测试/R 矩阵回填（R-01…R-16 通过、R-17 未执行）、真实 50×2 压测、重启读回、R-16 安全；全量 141 passed | D-0013 / T-16 |
| 2026-12-04 | G5 通过；G6 进行中（发布完成待终检）：绝对路径清洗/密钥扫描 0、public 仓库发布、匿名 200、remote tree 85 blobs 无禁用文件、release v1.0.0、R-17 回填 | D-0014 / T-17 |
