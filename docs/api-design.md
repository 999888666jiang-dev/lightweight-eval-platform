# 接口设计 · 轻量化评测中台

> 版本：v1.0｜日期：2026-12-04｜门禁：G3（T-03）｜状态：设计已交付，待架构师验收
> 依据：`requirements.md` v1.2（R-01…R-17；错误文案唯一清单 §6）、`database-design.md`、Q-01…Q-11 裁决。
> 形态：本机 Demo，服务仅监听 `127.0.0.1`；页面与 API 同源，前端一律请求相对路径 `/api/...`（R-16）。
> 统一响应：`{"code":0,"message":"ok","data":{...}}`；失败 `data=null`，`code` 与 HTTP 状态码一致，`message` **逐字**取 `requirements.md` §6（下文用 `E-xx` 引用）。成功码：查询/更新/删除 200、创建 201（R-15）。

## 1. 通用约定

| 项 | 约定 |
|---|---|
| 基础路径 | `/api` |
| 请求/响应类型 | JSON（`Content-Type: application/json; charset=utf-8`）；导出与报告下载例外（见 §6） |
| 分页 | `page`（默认 1，≥1）、`page_size`（默认 20，1–100）；响应 `data = {items, total, page, page_size}`；非法 → 422 E-49 |
| 时间 | ISO 8601 带时区：`2026-12-04T02:15:13+08:00` |
| ID | 整数自增 |
| 分数 | 维度分 1–5 整数；加权分/均分 0–5，两位小数；百分比 0–100，两位小数（R-06） |
| 空值 | 指标无有效样本时为 `null`（页面显示「—」） |
| 失败 | `{code: 422|404|409, message: "<§6 原句>", data: null}` |
| 请求体 | 非法 JSON / 非对象 → 422 E-50 |
| 并发 | 运行执行并发 1–3（默认 2）；API 并发上限由运行参数约束（R-13） |

## 2. 接口总表

| # | 方法 | 路径 | 用途 | 成功码 | 适用 R |
|---|---|---|---|---|---|
| 1 | GET | `/api/health` | 健康检查 | 200 | R-15 |
| 2 | GET | `/api/datasets` | 数据集列表 | 200 | R-01 |
| 3 | POST | `/api/datasets` | 新建数据集 | 201 | R-01 |
| 4 | GET | `/api/datasets/{dataset_id}` | 数据集详情 | 200 | R-01 |
| 5 | PATCH | `/api/datasets/{dataset_id}` | 重命名数据集 | 200 | R-01 |
| 6 | DELETE | `/api/datasets/{dataset_id}` | 删除数据集 | 200 | R-01、R-12 |
| 7 | GET | `/api/datasets/{dataset_id}/samples` | 样本列表 | 200 | R-01 |
| 8 | POST | `/api/datasets/{dataset_id}/samples` | 新增样本 | 201 | R-01 |
| 9 | POST | `/api/datasets/{dataset_id}/samples/import` | JSON 批量导入 | 201 | R-01 |
| 10 | PATCH | `/api/samples/{sample_id}` | 编辑样本 | 200 | R-01 |
| 11 | DELETE | `/api/samples/{sample_id}` | 删除样本 | 200 | R-01 |
| 12 | GET | `/api/rubrics` | Rubric 列表 | 200 | R-02 |
| 13 | POST | `/api/rubrics` | 新建 Rubric | 201 | R-02 |
| 14 | GET | `/api/rubrics/{rubric_id}` | Rubric 详情（含维度） | 200 | R-02 |
| 15 | PUT | `/api/rubrics/{rubric_id}` | 全量保存 Rubric | 200 | R-02 |
| 16 | DELETE | `/api/rubrics/{rubric_id}` | 删除 Rubric | 200 | R-02、R-12 |
| 17 | GET | `/api/targets` | 版本列表 | 200 | R-03 |
| 18 | POST | `/api/targets` | 新建版本 | 201 | R-03 |
| 19 | GET | `/api/targets/{target_id}` | 版本详情 | 200 | R-03 |
| 20 | PUT | `/api/targets/{target_id}` | 编辑版本 | 200 | R-03 |
| 21 | DELETE | `/api/targets/{target_id}` | 删除版本 | 200 | R-03 |
| 22 | POST | `/api/targets/{target_id}/copy` | 复制版本 | 201 | R-03 |
| 23 | POST | `/api/targets/{target_id}/test` | 连通性测试 | 200 | R-03 |
| 24 | POST | `/api/runs` | 发起评测（含快照） | 201 | R-04、R-05、R-13 |
| 25 | GET | `/api/runs` | 运行列表 | 200 | R-04 |
| 26 | GET | `/api/runs/{run_id}` | 运行详情 | 200 | R-04 |
| 27 | GET | `/api/runs/{run_id}/progress` | 进度轮询 | 200 | R-04、R-14 |
| 28 | POST | `/api/runs/{run_id}/cancel` | 取消运行 | 200 | R-04、R-13 |
| 29 | POST | `/api/runs/{run_id}/rerun` | 重跑（全量新运行） | 201 | R-13 |
| 30 | GET | `/api/runs/{run_id}/metrics` | 各版本五指标 | 200 | R-06 |
| 31 | GET | `/api/runs/{run_id}/samples` | 样本结果列表 | 200 | R-05 |
| 32 | GET | `/api/run-samples/{run_sample_id}` | 单样本结果详情 | 200 | R-05 |
| 33 | GET | `/api/compare` | 多版本对比数据 | 200 | R-08 |
| 34 | POST | `/api/runs/{run_id}/report` | 生成 Markdown 报告 | 201 | R-09 |
| 35 | GET | `/api/runs/{run_id}/report` | 下载 Markdown 报告 | 200 | R-09 |
| 36 | GET | `/api/badcases` | BadCase 列表 | 200 | R-07 |
| 37 | PATCH | `/api/badcases/{badcase_id}` | 改标签/备注 | 200 | R-07 |
| 38 | GET | `/api/badcases/export` | 导出 JSON/CSV | 200 | R-07 |
| 39 | GET | `/api/settings` | 读取设置（key 掩码） | 200 | R-10 |
| 40 | PUT | `/api/settings` | 保存设置 | 200 | R-10 |
| 41 | POST | `/api/settings/test` | 设置连通性测试 | 200 | R-10、R-03 |
| 42 | POST | `/api/seed` | 一键导入示例数据 | 201 / 200 | R-11 |

## 3. 通用数据结构

| 结构 | 字段 |
|---|---|
| `DatasetSummary` | `id`, `name`, `sample_count`, `created_at`, `updated_at` |
| `Sample` | `id`, `dataset_id`, `position`, `input`, `reference`, `metadata`(object), `created_at`, `updated_at` |
| `RubricSummary` | `id`, `name`, `is_builtin`, `judge_prompt`, `dimension_count`, `enabled_dimension_count`, `updated_at` |
| `RubricDetail` | `RubricSummary` + `dimensions[]`：`{id, name, description, weight, anchors:{1..5}, enabled, position}` |
| `Target` | `id`, `label`, `provider`, `base_url`, `model`, `system_prompt`, `temperature`, `max_tokens`(null), `status`, `last_test_at`, `last_test_error`, `created_at`, `updated_at` |
| `RunSummary` | `id`, `dataset_id`, `dataset_name`, `rubric_id`, `rubric_name`, `parent_run_id`, `status`, `concurrency`, `timeout_seconds`, `retry_count`, `total`, `completed`, `failed`, `created_at`, `started_at`, `finished_at` |
| `RunTargetSummary` | `id`, `target_id`, `label`, `provider`, `model`, `system_prompt`, `temperature`, `max_tokens`, `metrics`(null 或 §3.1 `Metrics`) |
| `Metrics` | §3.1 |
| `RunSampleListItem` | `id`, `run_id`, `run_target_id`, `target_label`, `sample_index`, `input`, `output`, `status`, `rule_passed`, `weighted_score`, `judge_tags`, `judge_error`, `failure_reason`, `attempt`, `elapsed_ms` |
| `RunSampleDetail` | `RunSampleListItem` + `rule_result[]`：`{key, label, passed, detail}` + `judge_scores[]`：`{dimension_key, dimension_name, weight, score, reason}` |
| `Badcase` | `id`, `run_id`, `run_sample_id`, `dataset_id`, `dataset_name`, `target_label`, `input`, `output`, `reference`, `tags`, `note`, `weighted_score`, `source`, `created_at`, `updated_at` |
| `TestResult` | `ok`(bool), `elapsed_ms`(int), `error`(string|null) |
| `SettingsView` | 嵌套结构：`{ollama: {base_url, model}, openai: {base_url, model, api_key_masked}}`（D-0005 起） |

### 3.1 Metrics（每个版本一组；R-06 唯一公式）

```json
{
  "target_id": 1,
  "target_label": "A",
  "n_total": 20,
  "n_valid": 19,
  "n_failed": 1,
  "failure_rate": 5.00,
  "instruction_following_rate": 84.21,
  "task_completion_rate": 73.68,
  "hallucination_rate": 10.53,
  "compliance_rate": 94.74,
  "quality_score": 4.05,
  "composite_score": 84.42
}
```

- 百分比字段为 0–100 数值、两位小数；`quality_score` 0–5 两位小数；`composite_score` 0–100 两位小数。
- `n_valid = 0` 时五个指标字段为 `null`（页面显示「—」），`failure_rate = 100.00`；`composite_score = null`。
- 仅 `status=succeeded` 的运行产出正式指标（`run_targets.metrics` 写入）；其它状态 `metrics=null`。

## 4. 接口明细

### 4.1 健康检查

**`GET /api/health`** → 200
`data = {"status":"ok","db":"ok","schema_version":1}`；`message="ok"`（S-01）。适用 R-15。

### 4.2 数据集与样本

**`GET /api/datasets`** → 200
查询：`keyword`（可选，名称包含）、`page`、`page_size`。
`data.items[] = DatasetSummary`；数据按 `updated_at DESC`。适用 R-01。

**`POST /api/datasets`** → 201
请求体：`{"name": string}`（必填）。
`data = DatasetSummary`（`sample_count=0`）。
错误：422 E-17/E-18；409 E-08。适用 R-01。

**`GET /api/datasets/{dataset_id}`** → 200 `data = DatasetSummary`；404 E-01。适用 R-01。

**`PATCH /api/datasets/{dataset_id}`** → 200
请求体：`{"name": string}`（必填）；`data = DatasetSummary`。
错误：422 E-17/E-18；409 E-08；404 E-01。适用 R-01。

**`DELETE /api/datasets/{dataset_id}`** → 200 `data = null`
错误：409 E-09（被运行引用）；404 E-01。适用 R-01、R-12。

**`GET /api/datasets/{dataset_id}/samples`** → 200
查询：`page`、`page_size`。
`data.items[] = Sample`（按 `position, id` 升序）。404 E-01。适用 R-01。

**`POST /api/datasets/{dataset_id}/samples`** → 201
请求体：`{"input": string 必填, "reference": string 可选 默认"", "metadata": object 可选 默认{}}`。
`data = Sample`。
错误：422 E-19/E-20/E-21/E-22/E-25；404 E-01。适用 R-01。

**`POST /api/datasets/{dataset_id}/samples/import`** → 201
请求体：`{"samples": [{"input": string, "reference": string?, "metadata": object?}]}`（必填，数组）。
`data = {"imported": n, "sample_count": total}`。
整批单事务：任一条不合法 → 全部不写入（R-01 验收 2）。
错误：422 E-22/E-23/E-24/E-25/E-19/E-20；404 E-01。适用 R-01、R-12。

**`PATCH /api/samples/{sample_id}`** → 200
请求体：`{"input"?: string, "reference"?: string, "metadata"?: object}`（至少一项）。
`data = Sample`。错误：422 E-19/E-20/E-21/E-22；404 E-02。适用 R-01。

**`DELETE /api/samples/{sample_id}`** → 200 `data = null`；404 E-02。适用 R-01。

### 4.3 Rubric

**`GET /api/rubrics`** → 200 `data.items[] = RubricSummary`（含 `dimension_count` / `enabled_dimension_count`）。适用 R-02。

**`POST /api/rubrics`** → 201
请求体：
```json
{
  "name": "客服五维",
  "judge_prompt": "可选，默认空串",
  "dimensions": [
    { "name": "指令跟随", "description": "可选", "weight": 20,
      "anchors": {"1": "……", "2": "……", "3": "……", "4": "……", "5": "……"},
      "enabled": true }
  ]
}
```
`data = RubricDetail`。
错误：422 E-26/E-27/E-28/E-29/E-30/E-31/E-52；409 E-10/E-11。适用 R-02。

**`GET /api/rubrics/{rubric_id}`** → 200 `data = RubricDetail`；404 E-03。适用 R-02。

**`PUT /api/rubrics/{rubric_id}`** → 200
请求体同 POST（**全量替换维度**；提交时先校验再事务写入；`is_builtin` 不可改）。
`data = RubricDetail`。错误：422 E-26…E-31/E-52；409 E-11；404 E-03。适用 R-02。

**`DELETE /api/rubrics/{rubric_id}`** → 200 `data = null`；409 E-12；404 E-03。适用 R-02、R-12。

### 4.4 评测目标（版本）

**`GET /api/targets`** → 200 `data.items[] = Target`（按 `label` 升序）。适用 R-03。

**`POST /api/targets`** → 201
请求体：`{"provider": "ollama|openai_compatible" 必填, "base_url": string 必填（合法 http(s) URL）, "model": string 必填, "system_prompt": string 必填非空, "temperature": number 可选 默认0.7, "max_tokens": int|null 可选}`。
`label` 由服务端按 A、B、C… 自动递增生成（取现有最大标识 +1，不复用已删除的最大序号）；`status="untested"`。
`data = Target`。错误：422 E-32/E-33/E-51/E-34/E-35/E-36/E-53。适用 R-03。

**`GET /api/targets/{target_id}`** → 200 `data = Target`；404 E-04。适用 R-03。

**`PUT /api/targets/{target_id}`** → 200（请求体同 POST，允许部分字段；不可改 `label`）`data = Target`。
错误：422 E-32/E-33/E-51/E-34/E-35/E-36/E-53；404 E-04。适用 R-03。

**`DELETE /api/targets/{target_id}`** → 200 `data = null`；409 E-13；404 E-04。适用 R-03。

**`POST /api/targets/{target_id}/copy`** → 201
无请求体；复制 provider/base_url/model/system_prompt/temperature/max_tokens，生成下一个标识。
`data = Target`（新版本，`status="untested"`）。错误：404 E-04。适用 R-03。

**`POST /api/targets/{target_id}/test`** → 200
无请求体（测试已保存配置）。实现按 R-03/R-10 与 Q-08：Ollama 先 `GET {base_url}/api/tags`（3 秒超时）并校验模型存在；OpenAI 兼容做一次最小请求（超时 10 秒）。
`data = TestResult`（`ok/elapsed_ms/error`，失败也是 200）；同时更新 `targets.status` 与 `last_test_*`。
错误：404 E-04。适用 R-03、R-10。

### 4.5 评测运行

**`POST /api/runs`** → 201（请求体见 §5）
`data = {"run": RunSummary, "progress": Progress}`。
校验与错误：422 E-37/E-38/E-39/E-40/E-41/E-42/E-43/E-31；404 E-01/E-03/E-04。
事务内完成：读取并冻结快照 → 写 `runs` / `run_targets` / 全部 `run_samples(pending)` → 入队；返回 201 后由 worker 异步执行（R-04、R-13）。

**`GET /api/runs`** → 200
查询：`dataset_id`、`status`、`page`、`page_size`。
`data.items[] = RunSummary`（按 `id DESC`）。适用 R-04。

**`GET /api/runs/{run_id}`** → 200
`data = {"run": RunSummary, "targets": [RunTargetSummary], "rule_config": object, "snapshot_summary": {"dataset_name","rubric_name","sample_count","target_count"}, "progress": Progress}`。
历史运行的目标配置读取 `run_targets.snapshot`（后续编辑版本不影响历史）。运行到达 `succeeded` 后，逐版本五项指标与综合分写入 `run_targets.metrics`，详情 `targets[].metrics` 返回（结构 §3.1）；`canceled` / `interrupted` / `failed` 运行不写指标。404 E-05。适用 R-04、R-06。

**`GET /api/runs/{run_id}/progress`** → 200（轮询间隔建议 1–2 秒，R-04/R-14）
```json
{
  "run_id": 12, "status": "running", "completed": 15, "total": 20, "failed": 1,
  "percent": 75.00,
  "started_at": "2026-12-04T02:10:00+08:00",
  "finished_at": null,
  "targets": [{"label": "A", "completed": 8, "failed": 0}, {"label": "B", "completed": 7, "failed": 1}],
  "updated_at": "2026-12-04T02:20:00+08:00"
}
```
`percent` = completed/total×100（两位小数）；404 E-05。适用 R-04、R-14。

**`POST /api/runs/{run_id}/cancel`** → 200
`data = RunSummary`（`status="canceled"`）；已产生结果保留、不再写入新结果（R-13）。
错误：409 E-14（终态）；404 E-05。适用 R-04、R-13。

**`POST /api/runs/{run_id}/rerun`** → 201
仅对 `interrupted` 运行允许（Q-11：新建 run、全量重执行，`parent_run_id` 指向原运行）。
`data = {"run": RunSummary, "progress": Progress}`。错误：409 E-15；404 E-05。适用 R-13。

**`GET /api/runs/{run_id}/metrics`** → 200
`data = {"run_id": 12, "status": "succeeded", "targets": [Metrics]}`；非 succeeded 时 `metrics` 为 `null` 且 `data.metrics_available=false`。404 E-05。适用 R-06。

**`GET /api/runs/{run_id}/samples`** → 200
查询：`target_label`（可选）、`status`（可选 `succeeded|failed|pending|running|canceled`）、`page`、`page_size`。
`data.items[] = RunSampleListItem`（`input` 来自运行快照）；404 E-05。适用 R-05。

**`GET /api/run-samples/{run_sample_id}`** → 200
`data = RunSampleDetail`（`rule_result` 逐项明细 + `judge_scores` 逐维度分与理由）。404 E-06。适用 R-05。

### 4.6 对比

**`GET /api/compare`** → 200
查询：`run_ids`（必填，逗号分隔，1–5 个）、`page`、`page_size`（样本下钻分页）。
- 少于 2 个**已完成**运行：200，`data = {"comparable": false, "hint": "仅 1 个版本，无法对比", ...}`（与 requirements §6.3 一致，不报错）；`canceled / interrupted / failed` 运行不参与对比。
- 运行不存在 → 404 E-05；来源数据集/Rubric 不一致 → 422 E-44；> 5 个 → 422 E-45。
响应：
```json
{
  "comparable": true,
  "hint": null,
  "runs": [
    {"run_id": 11, "target_id": 3, "target_label": "A", "created_at": "2026-12-04T02:10:00+08:00", "metrics": {"...": "见 §3.1"}},
    {"run_id": 12, "target_id": 4, "target_label": "B", "created_at": "2026-12-04T02:15:00+08:00", "metrics": {"...": "见 §3.1"}}
  ],
  "recommended_run_id": 11,
  "recommended_target_id": 3,
  "recommended_label": "A",
  "radar": [
    {"run_id": 11, "target_label": "A", "axes": {"instruction_following": 90.00, "task_completion": 80.00,
      "compliance": 95.00, "hallucination_suppression": 90.00, "quality": 82.40}}
  ],
  "samples": {
    "items": [
      {"sample_index": 0, "input": "……", "versions": [
        {"run_id": 11, "target_label": "A", "status": "succeeded", "output": "……", "weighted_score": 4.50, "judge_tags": []},
        {"run_id": 12, "target_label": "B", "status": "succeeded", "output": "……", "weighted_score": 4.10, "judge_tags": ["理解偏差"]}
      ]}
    ],
    "total": 20, "page": 1, "page_size": 20
  }
}
```
`recommended_run_id` / `recommended_target_id` 取 R-08 综合分最高者，并列规则同 R-08（任务完成率 → 质量均分 → 版本标识字母序）；`radar` 五轴归一化 0–100（质量 = 质量均分/5×100，幻觉抑制 = 100−幻觉率）。适用 R-08。

### 4.7 报告

**`POST /api/runs/{run_id}/report`** → 201
无请求体。仅 `status=succeeded` 可生成（R-09）。
`data = {"filename": "report-示例-中文指令-run-12-20261204-021513.md", "markdown": "# ……"}`；**不落盘**（R-09 验收 2「不产生文件」）。
指标缺失时接口同步聚合（幂等，D-0010），不因 worker 聚合窗口返回 422。
错误：422 E-46（仅运行未完成）；500（`message`「运行指标聚合失败，请稍后重试」，自愈聚合失败）；404 E-05。适用 R-09。

**`GET /api/runs/{run_id}/report`** → 200 下载
服务端用与 POST 相同的生成逻辑重新生成 Markdown，直接返回文件（不落盘）：
- `Content-Type: text/markdown; charset=utf-8`
- `Content-Disposition: attachment; filename="report.md"; filename*=UTF-8''<percent-encoded 文件名>`；中文文件名经 RFC 5987 编码，解码后文件名含 `<数据集名>-run-<id>-<YYYYMMDD-HHMMSS>.md`；文件名中的 `\ / : * ? " < > |` 与空白替换为 `_`。
指标缺失时同样同步聚合（幂等，D-0010）。
错误：422 E-46（仅运行未完成）；500（自愈聚合失败）；404 E-05。适用 R-09、R-17。

报告内容固定 6 段（R-09）：标题与概览、运行参数（数据集/Rubric/版本/时间）、五项指标表（逐版本）、版本对比结论与推荐、Top 5 BadCase（不足按实际）、复现命令（可直接照抄的 API 步骤）。

### 4.8 BadCase

**`GET /api/badcases`** → 200
查询：`dataset_id`、`run_id`、`target_id`（或 `target_label`）、`tag`（合法标签之一）、`page`、`page_size`。
`data.items[] = Badcase`。适用 R-07。

**`PATCH /api/badcases/{badcase_id}`** → 200
请求体：`{"tags"?: string[], "note"?: string}`（至少一项）；`tags` 必须是合法标签子集。人工修改只影响 BadCase 本身，**不回写历史运行指标**（R-06）。
`data = Badcase`。错误：422 E-47；404 E-07。适用 R-07。

**`GET /api/badcases/export`** → 200 文件下载
查询：`format`（必填 `json|csv`）+ 与列表相同的筛选参数（`dataset_id` / `run_id` / `target_id` / `target_label` / `tag`）。
- JSON：`Content-Type: application/json; charset=utf-8`；数组元素含 `id / dataset / version / input / output / reference / tags / note / score / run_id`（R-07 验收 3）。
- CSV：`Content-Type: text/csv; charset=utf-8`；`Content-Disposition` 命名 `badcases-<YYYYMMDD-HHMMSS>.csv`；**首行表头** `id,dataset,version,input,output,reference,tags,note,score,run_id`；`tags` 以 `|` 连接；文件以 UTF-8 BOM（`\ufeff`）开头；换行 `\n`；字段含逗号、双引号或换行时用双引号包裹、内部双引号翻倍（R-07 验收 3）。
错误：422 E-48；非法标签筛选 → 422 E-47。适用 R-07。

### 4.9 设置

**`GET /api/settings`** → 200
`data = {"ollama": {"base_url": string, "model": string}, "openai": {"base_url": string, "model": string, "api_key_masked": string}}`；`api_key_masked` 为 `****` + 后 4 位（无值为空串）；**任何响应不含 key 原文**。适用 R-10。

**`PUT /api/settings`** → 200
请求体（嵌套结构，字段均可选）：
```json
{
  "ollama": {"base_url": "http://127.0.0.1:11434", "model": "qwen2.5:7b"},
  "openai": {"base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat", "api_key": "sk-***"}
}
```
语义：字段缺省 = 不更新；`openai.api_key` 空串 = 清空、非空 = 更新；`base_url` 必须为合法 http(s) URL，`model` 非空。
`data = SettingsView`（掩码）。错误：422 E-33（base_url 为空）/ E-51（URL 非法）/ E-32（model 为空）。适用 R-10。

**`POST /api/settings/test`** → 200
请求体：`{"provider": "ollama|openai_compatible"}`（必填），测试**已保存**的配置。
`data = TestResult`（`{ok, elapsed_ms, error}`）；Ollama 按 Q-08（3 秒内 `GET {base_url}/api/tags` 且模型存在），OpenAI 兼容最小请求（10 秒）；配置缺失或不可达时 `ok=false`、`error` 为可读原因摘要且**不含 key 原文**，不抛 500。
错误：422 E-34（provider 非法）。适用 R-10、R-03。

### 4.10 示例数据

**`POST /api/seed`** → 201（首次）/ 200（已导入）
无请求体。导入 `docs/examples/` 的示例数据集（「示例-中文指令」≥20 条）、默认五维 Rubric、示例版本 A/B；重复调用不产生重复记录。
首次：`data = {"already": false, "created": {"datasets": 1, "rubrics": 1, "targets": 2}}`
重复：`data = {"already": true, "created": {"datasets": 0, "rubrics": 0, "targets": 0}}`，`message` 为 S-02「示例数据已导入」。
适用 R-11。

## 5. 运行创建请求体（R-04 / R-05）

```json
{
  "dataset_id": 1,
  "rubric_id": 1,
  "target_ids": [1, 2],
  "concurrency": 2,
  "timeout_seconds": 60,
  "retry_count": 1,
  "rule_config": {
    "non_empty": true,
    "max_length": null,
    "require_json": false,
    "must_include": [],
    "forbidden_words": [],
    "reference_match": "none"
  }
}
```

| 字段 | 类型 | 必填 | 默认 | 取值 / 校验 | 错误 |
|---|---|---|---|---|---|
| `dataset_id` | int | 是 | — | 存在且样本数 > 0 | 422 E-37；404 E-01 |
| `rubric_id` | int | 是 | — | 存在且至少 1 个启用维度 | 422 E-31；404 E-03 |
| `target_ids` | int[] | 是 | — | 1–5 个、均存在 | 422 E-38/E-39；404 E-04 |
| `concurrency` | int | 否 | 2 | 1–3 | 422 E-41 |
| `timeout_seconds` | int | 否 | 60 | 1–600 | 422 E-42 |
| `retry_count` | int | 否 | 1 | 0–3 | 422 E-43 |
| `rule_config` | object | 否 | 见下 | 字段类型/取值合法 | 422 E-40 |

### 5.1 rule_config 字段（R-05 规则检查项一一对应）

| 字段 | 类型 | 默认 | 语义 | 规则 |
|---|---|---|---|---|
| `non_empty` | bool | `true` | 输出去空白后非空 | 默认启用 |
| `max_length` | int \| null | `null` | 输出长度上限；`null` 不启用 | >0 |
| `require_json` | bool | `false` | 输出必须可解析为 JSON | 开启时规则名「JSON 合法性」 |
| `must_include` | array | `[]` | 必须命中项，元素 `{mode: "keyword"\|"regex", value: string}` | 空数组不启用；正则非法 → E-40 |
| `forbidden_words` | string[] | `[]` | 禁止出现词；命中任一即失败 | 元素非空串 |
| `reference_match` | enum | `"none"` | 与 `reference` 的比较：`none` / `exact` / `contains` | 无 `reference` 时该项跳过 |

- 未启用的检查项「跳过」，不计通过也不计失败（R-05）。
- `rule_config` 在运行创建时冻结进 `runs.snapshot.rule_config` 与 `runs.rule_config`（R-04）。
- 规则、裁判两层互不阻断：规则失败仍执行裁判；裁判失败样本整体失败（R-05）。

## 6. 导出与报告的文件规则（R-07 / R-09）

| 项 | JSON 导出 | CSV 导出 | Markdown 报告 |
|---|---|---|---|
| Content-Type | `application/json; charset=utf-8` | `text/csv; charset=utf-8` | `text/markdown; charset=utf-8` |
| Content-Disposition | `attachment; filename="badcases-<YYYYMMDD-HHMMSS>.json"` | 同左 `.csv` | `attachment; filename="report-<dataset>-run-<id>-<YYYYMMDD-HHMMSS>.md"` |
| 编码/换行 | UTF-8 | UTF-8 + BOM `\ufeff`，`\n` | UTF-8 |
| 转义 | `json.dumps(ensure_ascii=False)` | 含 `,` `"` `\n` 的字段双引号包裹、`"` → `""` | 不适用 |
| 落盘 | 不落盘（流式返回） | 不落盘 | 生成接口不落盘；下载接口现生成 |

## 7. 安全与日志（R-10 / R-16）

1. `GET /api/settings` 与 `PUT /api/settings` 的响应只含掩码；任何接口不返回 `openai_api_key` 原文。
2. 日志脱敏：请求体中的 `openai_api_key` 打印为 `****abcd`；Authorization/Key 不入日志。
3. 错误响应不包含堆栈、SQL 原文、key、请求体原文（409/422 只返回 §6 原句）。
4. 服务仅监听 `127.0.0.1`；不配置 CORS 通配；页面与 API 同源，前端用相对路径 `/api/...`。
5. 报告与导出内容不含 key（R-07「导出内容不含真实密钥」）。

## 8. 变更记录

| 日期 | 变更 | 原因 |
|---|---|---|
| 2026-12-04 | 初版：42 个接口、请求/响应结构、rule_config、导出/报告文件规则、安全约束 | G3（T-03） |
| 2026-12-04 | D-0005：`SettingsView` 改为嵌套结构（ollama / openai）；PUT 请求体嵌套；新增 E-51 base_url URL 校验；连通性测试说明补充 | T-05 实现细化 |
| 2026-12-04 | D-0006：Rubric 名称长度 E-52；target system_prompt 必填非空 E-53、base_url 复用 E-51；版本标识递增规则写明 | T-07 / T-08 实现细化 |
| 2026-12-04 | D-0007：运行/进度/样本字段补 `started_at`/`finished_at`/`failure_reason`/`run_target_id`；运行详情返回 progress；样本 input 来自快照 | T-09 实现细化 |
| 2026-12-04 | D-0008：运行完成后写入 `run_targets.metrics` 并在详情返回；样本结果含规则检查/裁判分/标签字段；指标口径见 `specs/metrics.md` | T-10 / T-11 实现细化 |
| 2026-12-04 | D-0009：对比补 `target_id`/`recommended_target_id`/雷达轴与下钻字段；报告下载头改 RFC 5987 文件名；BadCase 筛选补 `run_id`/`target_id`、导出 tags 用 `|` 分隔 | T-12 / T-13 实现细化 |
| 2026-12-04 | D-0010：报告/对比读指标前同步自愈（幂等）；422 E-46 仅限运行未完成，自愈失败返回可读 500 | T-13 竞态修复 |
| 2026-12-04 | D-0011：对比 `runs[]` 补 `created_at`（前端折线图时间轴） | T-14 前端 |
