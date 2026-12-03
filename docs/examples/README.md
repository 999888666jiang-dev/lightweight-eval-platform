# 示例资产（docs/examples/）

本目录是仓库随附的**演示数据**，用于面试/演示时一键体验完整闭环；与真实用户数据、真实评测排名严格区分。

| 文件 | 用途 | 结构 |
|---|---|---|
| `demo_dataset.json` | 示例数据集「示例-中文指令」，24 条中文样本（指令跟随/常识/写作/多轮澄清/安全合规/真实性） | `{name, description, samples:[{input, reference?, metadata?}]}` |
| `demo_rubric.json` | 默认五维 Rubric：指令跟随/逻辑性/真实性/流畅度/幻觉抑制，权重各 20，每维 1–5 锚点与评判提示词 | `{name, judge_prompt, dimensions:[{name, description, weight, anchors, enabled}]}` |
| `demo_targets.json` | 2 个 Ollama 示例版本（同模型 qwen2.5:7b，不同 System Prompt 与温度），导入后状态为「未测试」 | `[{provider, base_url, model, system_prompt, temperature, max_tokens?, note?}]` |
| `demo_report.md` | 演示用 Markdown 评测报告（含「演示数据」声明与 6 段结构） | Markdown |
| `badcase_sample.json` | BadCase 示例（标签、备注、加权分），用于展示编辑与导出格式 | `[{input, output, reference, target_label, weighted_score, tags, note, source}]` |

## 一键导入

1. 启动服务：`python run.py`；
2. 打开 `http://127.0.0.1:8000` → 设置页或概览页点击「导入示例数据」（或 `POST /api/seed`）；
3. 首次导入返回 201：创建数据集「示例-中文指令」、复用/创建「默认五维」Rubric、创建 2 个示例版本；
4. 再次导入返回 200 +「示例数据已导入」（`data.already=true`），**不会重复创建**；仅补缺失部分；
5. 导入后直接在「评测运行」选择示例数据集 + 默认五维 + 示例版本发起评测。

## 严格区分

- 示例数据文件名与内容均标注「示例/演示」；
- 示例报告中的指标为**演示数值**，不是真实模型排名；
- 生产数据在 `data/app.db`，不入库；示例资产随仓库发布。
