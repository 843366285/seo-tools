"""审计导出视图（§6.5）：仅超管/ops 可见，支持 CSV / JSON。

数据源为 ``audit_logs``：服务层写操作（license/subscription/member/tenant/profile）
+ 本后台全部 F.A.B. add/edit/delete（见 [audit_hooks.py](audit_hooks.py)）。
"""
from __future__ import annotations

import csv
import io
import json
from datetime import date

from flask import Response, abort, current_app, redirect, request
from flask_appbuilder import BaseView, expose
from psycopg.rows import dict_row

from cloud.db import connect

_FILTERS = {
    "action": "action = %(action)s",
    "target_type": "target_type = %(tt)s",
    "result": "result = %(result)s",
}


def _rows(limit: int, action: str | None, target_type: str | None,
          result: str | None, day_from: str | None, day_to: str | None) -> list[dict]:
    where = ["1=1"]
    params: dict = {"lim": limit}
    if action:
        where.append(_FILTERS["action"])
        params["action"] = action
    if target_type:
        where.append(_FILTERS["target_type"])
        params["tt"] = target_type
    if result:
        where.append(_FILTERS["result"])
        params["result"] = result
    if day_from:
        where.append("created_at >= %(df)s::date")
        params["df"] = day_from
    if day_to:
        where.append("created_at < (%(dt)s::date + 1)")
        params["dt"] = day_to
    sql = (
        "SELECT id, created_at, actor_label, action, target_type, target_id, "
        "       result, ip, detail FROM audit_logs WHERE "
        + " AND ".join(where)
        + " ORDER BY id DESC LIMIT %(lim)s"
    )
    conn = connect()
    try:
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(sql, params)
            return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


class AuditExportView(BaseView):
    """审计日志导出（菜单「系统 / 审计导出」，仅超管与 ops）。"""

    route_base = "/audit"
    class_permission_name = "AuditView"
    base_permissions = ["can_list", "can_show"]
    default_view = "index"  # 菜单入口为导出说明页（无参），导出走 export.csv / export.json

    @expose("/")
    def index(self):
        sm = current_app.appbuilder.sm
        if not sm.has_access("can_show", self.class_permission_name):
            abort(403)
        return redirect("export.csv")

    def _params(self) -> tuple[int, str | None, str | None, str | None, str | None, str | None]:
        try:
            limit = min(max(int(request.args.get("limit", 2000)), 1), 50000)
        except ValueError:
            limit = 2000
        df, dt = request.args.get("from") or None, request.args.get("to") or None
        for d in (df, dt):
            if d:
                date.fromisoformat(d)  # 非法日期直接 400
        return (limit, request.args.get("action") or None, request.args.get("target_type") or None,
                request.args.get("result") or None, df, dt)

    @expose("/export.csv")
    def export_csv(self):
        sm = current_app.appbuilder.sm
        if not sm.has_access("can_show", self.class_permission_name):
            abort(403)
        rows = _rows(*self._params())
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["id", "created_at", "actor_label", "action", "target_type",
                         "target_id", "result", "ip", "detail"])
        for r in rows:
            writer.writerow([r["id"], r["created_at"].isoformat(), r["actor_label"],
                             r["action"], r["target_type"], r["target_id"], r["result"],
                             str(r["ip"]) if r["ip"] else "",
                             json.dumps(r["detail"] or {}, ensure_ascii=False)])
        return Response(
            buf.getvalue(),
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="audit_logs.csv"'},
        )

    @expose("/export.json")
    def export_json(self):
        sm = current_app.appbuilder.sm
        if not sm.has_access("can_show", self.class_permission_name):
            abort(403)
        rows = _rows(*self._params())
        payload = [
            {**r, "created_at": r["created_at"].isoformat(),
             "detail": r["detail"] or {}} for r in rows
        ]
        return Response(
            json.dumps(payload, ensure_ascii=False, indent=2),
            mimetype="application/json; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="audit_logs.json"'},
        )
