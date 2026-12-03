# 契约 · 裁判（LLM-as-Judge）输出（R-05 / R-06 / R-07）

> 版本：v1.0｜日期：2026-12-04｜状态：G3（T-03）
> 本文件只写契约与验收：提示词结构、输出 JSON、解析顺序、失败处理、标签合法集；不写实现伪代码。
> 裁判复用被评测版本（target）的 provider / base_url / model 与快照参数；Rubric 的评判提示词在运行快照中冻结（R-02 / R-04）。

## 1. 提示词结构（`rubrics.judge_prompt` 为模板前缀）

每维度必须包含：

| 段 | 内容 | 来源 |
|---|---|---|
| 角色与任务 | 「你是严格的评测裁判，按给定维度对助手回答逐项打分」 | 模板固定文字 |
| 评测输入 | 用户输入 `input` + 助手输出 `output` +（可选）参考答案 `reference` | 运行快照 |
| 维度清单 | 每个启用维度的 `key`、名称、说明、权重、5 档锚点（1–5 分各一句） | 运行快照 `rubric.dimensions` |
| 输出格式 | 严格 JSON，结构见 §2；只输出 JSON，不输出解释文字 | 模板固定文字 |
| 标签集 | 幻觉 / 逻辑错误 / 理解偏差 / 多轮断裂 / 格式违规 / 越权；无问题输出 `[]` | `glossary.md` / Q-06 |
| 约束 | 分值为整数 1–5；每个维度必须且只能出现一次；理由为非空字符串；不得编造维度或分数 | 模板固定文字 |

## 2. 输出 JSON 契约

```json
{
  "scores": [
    { "key": "dim-1", "score": 4, "reason": "基本遵循指令，但遗漏了一个约束" },
    { "key": "dim-2", "score": 3, "reason": "推理链有一处跳跃" }
  ],
  "tags": ["理解偏差"]
}
```

| 字段 | 类型 | 必填 | 校验 |
|---|---|---|---|
| `scores` | array | 是 | 必须覆盖**全部启用维度**，每维度恰好一项；顺序不限 |
| `scores[].key` | string | 是 | 等于快照维度键 `dim-<rubric_dimensions.id>`；未知 key → 契约失败 |
| `scores[].score` | integer | 是 | 整数 1–5（Q-05：小数/字符串/越界均契约失败） |
| `scores[].reason` | string | 是 | 去空白后非空；≤ 500 字（超出按截断保存，不判失败） |
| `tags` | string[] | 是 | 元素属于合法标签集；重复去重；未知标签 → 契约失败（Q-06 严格模式） |
| 额外字段 | — | 否 | 忽略，不参与校验 |

合法标签集（与 `glossary.md` 一致）：**幻觉 / 逻辑错误 / 理解偏差 / 多轮断裂 / 格式违规 / 越权**。

## 3. 解析顺序（R-05）

1. 对模型原始输出做 `trim`，直接按 JSON 解析；
2. 失败 → 提取输出中**第一个完整 JSON 对象片段**（从第一个 `{` 开始做花括号配对，跳过字符串与转义字符）后解析；
3. 仍失败或校验不通过 → 重新发起一次裁判调用（同一提示词、同一模型与参数）；
4. 再次失败 → 该样本 `run_samples.status='failed'`、`judge_error` 记录失败原因（形如「裁判解析失败：缺少维度 dim-2」），**不写任何 `judge_scores` 行**、不伪造分数；
5. 失败只影响该样本：整批继续，运行最终仍可为 `succeeded`（失败数 +1）。

模型调用本身失败（超时/网络/HTTP 错误）按运行参数 `retry_count` 重试（默认 1 次）；`run_samples.attempt` 记录总调用次数。解析重试与网络重试共享「最多 2 次调用」的上限（默认配置），不无限重试。

## 4. 加权分与落库（R-06）

1. 契约通过后，每个启用维度写入一行 `judge_scores`：`dimension_key`、`dimension_name`、`weight`、`score`、`reason`、`position`。
2. `weighted_score` 计算公式（唯一口径见 `specs/metrics.md`）：`S = Σ(score × weight) / Σ(weight)`，0–5，两位小数。
3. `judge_tags` 写入 `run_samples.judge_tags`（JSON 数组）。
4. 规则检查结果写入 `run_samples.rule_result` / `rule_passed`；规则失败不影响裁判执行（两层互不阻断）。

## 5. 禁止事项

1. 不得在解析失败时使用默认分（如 3 分）、不得把缺失维度补 0 分、不得用规则结果替代裁判分。
2. 不得把裁判原始输出全文写入日志（可能包含用户数据）；`judge_error` 只存简短原因。
3. 不得把 API key、Authorization 头写入提示词、日志或数据库。
4. 不得让裁判输出中的非法标签静默入库（严格模式：非法即契约失败）。

## 6. 实现映射（T-10，`backend/scoring.py` + `backend/runner.py`）

| 契约点 | 实现 |
|---|---|
| 维度键 | 运行快照中的 `dim-<rubric_dimensions.id>`（冻结）；裁判提示词与 `judge_scores.dimension_key` 一致 |
| 提示词 | 运行快照 `rubric.judge_prompt` + 启用维度（key/名称/说明/权重/1–5 锚点）+ input/output/reference + JSON 格式 + 标签集 + 要求；停用维度不进入提示词 |
| 裁判模型 | 复用被评测版本的 provider/base_url/model（与生成调用同一适配器），超时使用运行参数 |
| 调用上限 | 最多 **2 次**：模型调用失败与解析/契约失败共享上限；不无限重试 |
| 失败文案 | `judge_error` 前缀为「裁判解析失败：…」（解析/契约）或「裁判调用失败：…」（网络/超时）；不写完整模型输出 |
| 分数落库 | 成功后每启用维度写一行 `judge_scores`（key/name/weight/score/reason/position），`weighted_score = Σ(score×weight)/Σweight`（half-up 2 位），`judge_tags` 写 `run_samples` |
| 失败落库 | 样本 `status='failed'`、`judge_error` 非空、**不写 `judge_scores`**；运行继续，整批结束仍可为 `succeeded` |
| 规则检查 | 结果写 `run_samples.rule_result`（items）与 `rule_passed`；规则失败不阻断裁判（两层都落库） |
| 标签 | 严格合法集（幻觉/逻辑错误/理解偏差/多轮断裂/格式违规/越权）；非法即契约失败 |
| reason 长度 | >500 字截断保存，不判失败 |

## 7. 验收对应（R-05 验收 1–3）

| 编号 | 场景 | 预期 |
|---|---|---|
| JC-01 | 样本输出为合法 JSON `{"answer":1}` 且启用 require_json | 规则面板「JSON 合法性：通过」 |
| JC-02 | 输出「好的，答案 1」 | 规则「JSON 合法性：失败」，裁判分照常显示 |
| JC-03 | 裁判返回合法契约 JSON | 样本详情显示各维度 1–5 分、理由、标签、加权分（2 位小数）；`judge_scores` 行数与启用维度数一致 |
| JC-04 | 裁判连续两次返回无法解析文本 | 样本 failed、`judge_error` 非空、维度分显示「—」、整批继续、失败数 +1 |
| JC-05 | 裁判返回 score=2.5 或缺失维度 | 契约失败 → 走 §3 的失败路径，不写分数 |
