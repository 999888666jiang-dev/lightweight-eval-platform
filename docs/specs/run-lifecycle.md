# 契约 · 运行生命周期（R-04 / R-13）

> 版本：v1.0｜日期：2026-12-04｜状态：G3（T-03）
> 本文件只写规则与验收，不写实现伪代码；状态枚举与字段见 `database-design.md` §4.5，接口见 `api-design.md` §4.5。

## 1. 运行状态机

```text
                 ┌──────────┐
     创建事务 ──▶ │ pending  │ 排队中
                 └────┬─────┘
                      │ worker 开始执行
                 ┌────▼─────┐
                 │ running  │ 运行中
                 └──┬─┬─┬─┬─┘
        全部样本结束 │ │ │ │ 用户取消
                 ┌──▼─┐│ │└──────────────┐
                 │succeeded││              │
                 └──────┘│ │        ┌─────▼─────┐
                  系统级错误│ │        │ canceled  │ 已取消
                 ┌──────▼─┐│        └───────────┘
                 │ failed  ││
                 └─────────┘│
                            │ 服务重启对账（running → interrupted）
                       ┌────▼────────┐
                       │ interrupted │ 已中断
                       └─────────────┘
```

| 状态 | 进入条件 | 可迁移到 | 说明 |
|---|---|---|---|
| `pending` | 创建运行事务提交、任务入队 | `running`、`interrupted`（重启时） | 尚未执行任何样本 |
| `running` | worker 取到该运行并开始执行 | `succeeded` / `failed` / `canceled` / `interrupted` | 进度可轮询 |
| `succeeded` | 该运行全部样本任务结束（允许存在 `failed` 样本） | 终态 | **样本失败不使整批失败**；正式指标只在此时产出 |
| `failed` | 系统级错误（如数据库写入失败导致批次无法继续） | 终态 | 需在 `error_message` 记录可读原因（不含 key） |
| `canceled` | 用户取消（R-04 验收 3） | 终态 | 已产生结果保留；不再写入新结果 |
| `interrupted` | 服务重启时对账遗留 `pending` / `running` | 终态（可重跑） | 已完成样本结果保留 |

## 2. 取消语义（R-04 验收 3）

1. `POST /api/runs/{run_id}/cancel` 仅对 `pending` / `running` 有效；终态返回 409 E-14「运行已结束，无法取消」。
2. 取消动作：置运行 `status='canceled'`，并设置取消标记；worker 在每个样本开始前检查标记，命中则不再执行。
3. **正在执行中的单次模型调用不强制中断**（HTTP 请求无法可靠取消），但其返回结果**丢弃**：该样本置为 `canceled`，不写 `judge_scores`、不计入任何指标。
4. 取消后 5 秒内 `completed` 不再增加（R-04 验收 3）；已写入的 `run_samples`（succeeded/failed）保留。
5. 取消不删除运行、不删除已有结果，不允许再次取消。

## 3. 样本级失败处理（R-05 / R-13）

1. 模型调用失败（超时/网络/HTTP 错误）：按运行参数 `retry_count`（默认 1）重试；重试后仍失败 → 该样本 `status='failed'`，记录 `failure_reason`。
2. 裁判输出不合法：按 `specs/judge-contract.md` 的处理顺序重试 1 次；仍失败 → 该样本 `status='failed'`，`judge_error` 非空，**不写维度分**。
3. 单样本失败**不中断整批**；运行继续执行其它样本（R-05）。
4. 运行结束时：`failed` 样本数计入 `runs.failed`；运行仍为 `succeeded`。
5. 未执行样本（取消时）状态为 `canceled`；成功运行的样本集合中不应存在 `pending` / `running` / `canceled`。

## 4. 重启对账（R-13 验收 2）

1. 服务启动、数据库初始化完成后，执行一次对账事务：
   - 所有 `status IN ('pending','running')` 的运行为 `interrupted`；
   - 这些运行下 `status IN ('pending','running')` 的样本为 `canceled`；
   - `succeeded` / `failed` 样本原样保留。
2. 对账只执行一次（启动时），不重复改写终态。
3. 页面与接口显示 `interrupted` 运行的中文「已中断」，并保留已完成样本与进度数值。
4. `interrupted` 运行不产出正式指标（不写 `run_targets.metrics`）。

## 5. 重跑（R-13 / Q-11 裁决）

1. 仅 `interrupted` 运行可重跑；其它状态返回 409 E-15「仅已中断的运行可以重跑」。
2. 重跑 = 新建运行：`parent_run_id` 指向原运行；**全量重新执行**，不支持仅重跑失败样本（Q-11）。
3. 新运行使用**原运行的快照内容**（数据集样本 / Rubric / 版本配置 / rule_config 与 T 值），保证可复现。
4. 原运行的记录、样本结果与指标不被修改或覆盖。

## 6. 并发与排队（R-13 验收 3）

1. 执行器为单进程队列 + 固定数量 worker 线程；worker 数默认 2，可配置 1–3（`EVAL_WORKER_THREADS`）。
2. 运行级 `concurrency` 限制**单个运行内**同时在执行的样本数（1–3，默认 2）；不同运行共享 worker，可同时推进。
3. 同一运行同一版本同一样本只执行一次（`run_samples` 有 `UNIQUE(run_target_id, sample_index)`），进度 `completed` 单调不减。
4. 运行入队顺序为创建顺序；取消或终态运行的任务出队时跳过。

## 7. 正式指标产物（R-06）

1. 仅当运行到达 `succeeded` 时，逐版本计算五项指标与综合分，写入 `run_targets.metrics`（结构见 `api-design.md` §3.1）。
2. `canceled` / `interrupted` / `failed` 运行不写指标；对比接口不纳入这些运行。
3. 指标计算输入：`run_samples.status`、`rule_passed`、`judge_tags`、`weighted_score`、`judge_scores`；公式见 `specs/metrics.md`。

## 8. 验收对应

| 编号 | 场景 | 预期 | 来源 |
|---|---|---|---|
| LC-01 | 发起 20 样本运行，连续两次轮询 | 状态 running，completed 单调不减 | R-04 验收 1 |
| LC-02 | 运行中取消 | 状态 canceled，5 秒内 completed 不再增加，已有结果保留 | R-04 验收 3 |
| LC-03 | 对终态运行取消 | 409 E-14 | R-04 验收 3 |
| LC-04 | 运行中强杀进程后重启 | 状态 interrupted，已完成样本保留 | R-13 验收 2 |
| LC-05 | 对 interrupted 运行重跑 | 201 新运行，原运行不变 | R-13 验收 2 |
| LC-06 | 对非 interrupted 运行重跑 | 409 E-15 | R-13、§5 |
| LC-07 | 排队 3 个运行（各并发 2） | 各运行进度独立推进，同一运行无重复样本结果 | R-13 验收 3 |
| LC-08 | 单样本模型失败 | 该样本 failed，运行继续并最终 succeeded | R-05、R-13 |
