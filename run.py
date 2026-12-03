"""本机启动入口（D-0011 / T-14）。

仅监听 127.0.0.1；数据库默认 data/app.db；端口默认 8000（可用 EVAL_PORT 覆盖）。
前端构建产物存在时由 FastAPI 同源托管 frontend/dist。
"""

from __future__ import annotations

import os
from pathlib import Path

import uvicorn

from backend.app import create_app


def main() -> None:
    root = Path(__file__).resolve().parent
    db_path = root / os.environ.get("EVAL_DB_PATH", "data/app.db")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    port = int(os.environ.get("EVAL_PORT", "8000"))
    app = create_app(db_path=db_path)
    print("轻量化评测中台：http://127.0.0.1:%d" % port)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")


if __name__ == "__main__":
    main()
