"""轻量化评测中台后端包。

模块划分见 docs/architecture.md §3：
- app.py     应用工厂 + 路由 + 校验 + 静态托管
- db.py      SQLite 连接 / schema / 迁移 / 事务 / 错误映射骨架
（llm.py / runner.py / scoring.py / metrics.py / report.py / seed.py 在后续任务 T-08 起追加）
"""
