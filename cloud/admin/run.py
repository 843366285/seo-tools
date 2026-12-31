"""本地启动总后台：默认 127.0.0.1:8080（ADMIN_PORT 可覆盖）。

生产：waitress-serve --host=127.0.0.1 --port=8080 cloud.admin.run:app
（仅监听回环，前置反代/防火墙控制暴露面）
"""
from __future__ import annotations

import os

from .app import create_app

app, _appbuilder = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("ADMIN_PORT", "8080"))
    app.run(host="127.0.0.1", port=port)
