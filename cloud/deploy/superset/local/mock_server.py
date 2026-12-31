"""§6.7 本地模拟 Superset：无 Docker 环境下提供可用的嵌入仪表盘。

用途：本机没有 Docker daemon 时，用与 ``cloud/bi/guest_token.py`` 完全一致的
guest-token 契约起一个「够用的 BI」——校验 JWT、按 ``rls`` 租户隔离取数、
渲染只读图表，让白标 + 嵌入链路可以真实点起来。

边界（有意简化，勿用于生产）：
- 仅接受查询串/header 里的 guest_token；只执行白名单内的图表 SQL；
- 所有查询在 ``READ ONLY`` 事务中执行，指标名走参数化；
- 不实现登录、权限、缓存、SQL 实验室等 Superset 能力；
- 首次启动若 ``sys_flags superset.dashboards`` 为空，写入一个演示仪表盘
  （可用环境变量 ``MOCK_NO_AUTO_SEED=true`` 关闭）。

运行::

    python -m cloud.deploy.superset.local.mock_server     # 127.0.0.1:8088
"""
from __future__ import annotations

import html
import json
import os
import re
import uuid

from flask import Flask, Response, request

from cloud.bi.guest_token import BITokenError, decode_guest_token
from cloud.db import connect

_HOST = os.environ.get("MOCK_LISTEN_HOST", "127.0.0.1")
_PORT = int(os.environ.get("SUPERSET_MOCK_PORT", "8088"))
_DEMO_DASHBOARD_ID = "11111111-2222-3333-4444-555555555555"

app = Flask(__name__)

# 图表类型白名单：kind -> SQL 模板（仅 SELECT，%(metric)s 参数化）
_CHART_SQL = {
    "events_count": """
        SELECT to_char(date_trunc('day', ts), 'YYYY-MM-DD') AS day, count(*) AS v
          FROM events
         WHERE tenant_id = %(tenant)s
         GROUP BY 1 ORDER BY 1 DESC LIMIT 30
    """,
    "metric_sum": """
        SELECT to_char(day, 'YYYY-MM-DD') AS day, sum(value) AS v
          FROM daily_metrics
         WHERE tenant_id = %(tenant)s AND metric = %(metric)s
         GROUP BY day ORDER BY day DESC LIMIT 30
    """,
    "quota_used": """
        SELECT to_char(day, 'YYYY-MM-DD') AS day, sum(used) AS v
          FROM quota_daily
         WHERE tenant_id = %(tenant)s AND metric = %(metric)s
         GROUP BY day ORDER BY day DESC LIMIT 30
    """,
}

_TENANT_CLAUSE_RE = re.compile(
    r"^tenant_id\s*=\s*'([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}"
    r"-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})'$"
)

_DEFAULT_CHARTS = [
    {"kind": "events_count", "title": "每日事件数"},
    {"kind": "metric_sum", "metric": "serp.call", "title": "SERP 调用（日）"},
    {"kind": "metric_sum", "metric": "article.publish", "title": "文章发布（日）"},
]


def _secret() -> str:
    return os.environ.get("SUPERSET_SECRET_KEY", "")


def _auto_seed(conn) -> None:
    """无仪表盘配置时写演示盘 + 默认图表（并发下靠唯一键兜底）。"""
    if str(os.environ.get("MOCK_NO_AUTO_SEED", "")).lower() == "true":
        return
    row = conn.execute(
        "SELECT 1 FROM sys_flags WHERE key='superset.dashboards'").fetchone()
    if row:
        return
    try:
        conn.execute(
            """INSERT INTO sys_flags(key, value) VALUES ('superset.dashboards',
                   CAST(%(v)s AS jsonb))
               ON CONFLICT (key) DO NOTHING""",
            {"v": json.dumps([{"id": _DEMO_DASHBOARD_ID,
                               "title": "本地演示仪表盘（Mock）"}])},
        )
        conn.execute(
            """INSERT INTO sys_flags(key, value) VALUES ('superset.charts',
                   CAST(%(v)s AS jsonb))
               ON CONFLICT (key) DO NOTHING""",
            {"v": json.dumps([dict(c, dashboard_id=_DEMO_DASHBOARD_ID)
                              for c in _DEFAULT_CHARTS])},
        )
        conn.commit()
    except Exception:  # noqa: BLE001 - 并发/权限失败不阻断启动
        conn.rollback()


def _charts(conn, dashboard_id: str) -> list[dict]:
    row = conn.execute(
        "SELECT value FROM sys_flags WHERE key='superset.charts'").fetchone()
    if not row:
        return []
    raw = row[0]
    if not isinstance(raw, list):
        try:
            raw = json.loads(str(raw))
        except (TypeError, ValueError):
            return []
    out = []
    for item in raw:
        if isinstance(item, dict) and str(item.get("dashboard_id")) == dashboard_id \
                and item.get("kind") in _CHART_SQL:
            out.append(item)
    return out


def _tenant_from_rls(clauses) -> tuple[str | None, bool]:
    """从 rls 提取并校验 tenant 子句；非法/缺失返回 (None, False)。"""
    if not isinstance(clauses, list) or len(clauses) != 1:
        return None, False
    first = clauses[0]
    clause = first.get("clause", "") if isinstance(first, dict) else ""
    m = _TENANT_CLAUSE_RE.match(clause.strip())
    return (m.group(1).lower(), True) if m else (None, False)


def _query_chart(conn, chart: dict, tenant_id: str) -> list[tuple[str, float]]:
    cur = conn.execute(
        _CHART_SQL[chart["kind"]],
        {"tenant": tenant_id, **({"metric": str(chart["metric"])}
                                 if "metric" in chart else {})},
    )
    return [(str(r[0]), float(r[1])) for r in cur.fetchall()]


@app.get("/healthz")
def healthz():
    return {"ok": True, "mock": "superset-local"}


@app.get("/dashboard/<dashboard_id>")
def dashboard(dashboard_id: str):
    secret = _secret()
    if len(secret.encode("utf-8")) < 32:
        return Response("Superset SECRET_KEY 未配置或过短", status=500)
    token = request.args.get("guest_token") or ""
    if not token:
        auth = request.headers.get("Authorization", "")
        if auth.lower().startswith("bearer "):
            token = auth.split(" ", 1)[1].strip()
    if not token:
        return Response("缺少 guest_token", status=401)
    try:
        ref = str(uuid.UUID(str(dashboard_id)))
    except ValueError:
        return Response("dashboard id 非法", status=404)
    try:
        claims = decode_guest_token(token, secret)
    except BITokenError as exc:
        return Response(f"guest_token 无效: {exc.message}", status=401)
    resources = claims.get("resources") or []
    if not any(str(r.get("id")) == ref for r in resources if isinstance(r, dict)):
        return Response("该 token 无权访问此 dashboard", status=403)
    tenant_id, ok = _tenant_from_rls(claims.get("rls") or [])
    if not ok:
        return Response("token 缺少合法的 tenant rls 子句", status=403)

    with connect() as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        series = []
        for chart in _charts(conn, ref):
            try:
                data = _query_chart(conn, chart, tenant_id)
            except Exception as exc:  # noqa: BLE001 - 单图失败不影响整页
                series.append({"title": chart.get("title") or chart["kind"],
                               "error": str(exc), "rows": []})
                continue
            series.append({"title": chart.get("title") or chart["kind"],
                           "rows": [{"day": d, "value": v} for d, v in data]})
    title = "Superset（本地模拟）"
    return Response(_render(ref, title, tenant_id, series), mimetype="text/html")


def _render(dashboard_id: str, title: str, tenant_id: str, series: list[dict]) -> str:
    cards = []
    for s in series:
        rows = s.get("rows") or []
        if s.get("error"):
            body = f'<div class="err">{html.escape(s["error"])}</div>'
        elif not rows:
            body = '<div class="muted">暂无数据</div>'
        else:
            peak = max((r["value"] for r in rows), default=0) or 1
            body = "".join(
                f'<div class="bar-row"><span class="day">{html.escape(r["day"])}</span>'
                f'<span class="bar" style="width:{max(2, int(180 * r["value"] / peak))}px"></span>'
                f'<span class="val">{r["value"]:g}</span></div>' for r in rows
            )
        cards.append(
            f'<div class="card"><h3>{html.escape(str(s["title"]))}</h3>{body}</div>')
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>{html.escape(title)}</title><style>
body{{font-family:-apple-system,'Segoe UI',sans-serif;margin:24px;background:#f6f7f9;color:#1f2933}}
h1{{font-size:20px}} .muted{{color:#7b8794}} .err{{color:#b42318}}
.card{{background:#fff;border:1px solid #e4e7eb;border-radius:8px;padding:16px;margin:0 0 16px;max-width:640px}}
.card h3{{margin:0 0 10px;font-size:14px;color:#52606d}}
.bar-row{{display:flex;align-items:center;gap:8px;font-size:12px;line-height:1.7}}
.day{{width:80px;color:#7b8794}} .bar{{background:#0f766e;height:10px;border-radius:2px}}
.val{{font-variant-numeric:tabular-nums}}
.meta{{font-size:12px;color:#7b8794;margin-top:8px}}
</style></head><body>
<h1>{html.escape(title)}</h1>
<div class="meta">dashboard <code>{html.escape(dashboard_id)}</code> ·
tenant <code>{html.escape(tenant_id)}</code> · 本地模拟（只读）</div>
{''.join(cards)}
</body></html>"""


def main() -> None:
    with connect() as conn:
        _auto_seed(conn)
    app.run(host=_HOST, port=_PORT, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
