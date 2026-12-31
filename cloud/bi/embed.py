"""§6.7 BI 嵌入公共件：基础 URL、已配置仪表盘清单与 iframe URL 拼装。

平台后台 ``/bi/embed/<id>`` 与租户侧 API ``GET /v1/bi/embed/<dashboard>`` 共用，
避免两处各写一份导致契约漂移。密钥仍只在调用方从环境读取（本模块不落任何密钥）。
"""
from __future__ import annotations

import json
import os


def base_url(conn) -> str:
    """Superset 基址：``SUPERSET_BASE_URL`` 优先，其次 sys_flags ``superset.base_url``。"""
    value = str(os.environ.get("SUPERSET_BASE_URL") or "")
    if not value:
        try:
            from cloud.flags import get_flag

            value = str(get_flag(conn, "superset.base_url", "") or "")
        except Exception:  # noqa: BLE001
            value = ""
    return value.rstrip("/")


def configured_dashboards(conn) -> list[dict]:
    """sys_flags ``superset.dashboards`` JSON（元素可为字符串 id 或 {id,title}）。"""
    row = conn.execute(
        "SELECT value FROM sys_flags WHERE key='superset.dashboards'").fetchone()
    if not row:
        return []
    try:
        raw = row[0]
    except (TypeError, ValueError):
        return []
    # jsonb 列可能被 psycopg 直接解码成 Python 对象；文本形态再 json.loads
    if not isinstance(raw, (list, dict)):
        try:
            raw = json.loads(str(raw))
        except (TypeError, ValueError):
            return []
    items = raw if isinstance(raw, list) else []
    out = []
    for item in items:
        if isinstance(item, str):
            out.append({"id": item, "title": item})
        elif isinstance(item, dict) and item.get("id"):
            out.append({"id": str(item["id"]),
                        "title": str(item.get("title") or item["id"])})
    return out


def iframe_url(*, base: str, dashboard_ref: str, token: str) -> str:
    """Superset v3/v4 内嵌页：standalone 只渲仪表盘，guest_token 走查询串。"""
    return f"{base}/dashboard/{dashboard_ref}?standalone=true&guest_token={token}"
