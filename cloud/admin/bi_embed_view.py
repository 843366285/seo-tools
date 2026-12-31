"""§6.7 BI 嵌入承载页：签发 Superset guest token 并渲染 iframe（超管/ops）。

职责边界（P3）：
- 只签发/展示；真正的 Superset 服务由 ``cloud/deploy/superset/`` 编排；
- ``SECRET_KEY`` **只从环境读取**（不落 sys_flags、不入库、不出现在审计）；
- 行级隔离用 guest token 的 ``rls`` clause（默认注入 ``tenant_id``）。
"""
from __future__ import annotations

import os

from flask import abort, current_app, request
from flask_appbuilder import BaseView, expose

from cloud.bi.embed import base_url, configured_dashboards, iframe_url
from cloud.bi.guest_token import BITokenError, build_guest_token
from cloud.db import connect


class BIEmbedView(BaseView):
    """Superset 嵌入入口。密钥缺失时返回说明页而非 5xx。"""

    route_base = "/bi"
    class_permission_name = "BIEmbedView"
    base_permissions = ["can_list", "can_show"]
    default_view = "index"

    def _guard(self) -> None:
        sm = current_app.appbuilder.sm
        if not sm.has_access("can_show", self.class_permission_name):
            abort(403)

    @expose("/")
    def index(self):
        self._guard()
        with connect() as conn:
            base = base_url(conn)
            dashboards = configured_dashboards(conn)
        return self.render_template(
            "admin/bi_embed.html",
            dashboards=dashboards,
            configured=bool(base),
            base_url=base,
            embed=None,
            error=None,
        )

    @expose("/embed/<dashboard_id>")
    def embed(self, dashboard_id):
        self._guard()
        tenant_id = request.args.get("tenant_id") or ""
        try:
            info = build_guest_token(
                dashboard_id=dashboard_id,
                secret=os.environ.get("SUPERSET_SECRET_KEY", ""),
                tenant_id=tenant_id or None,
            )
        except BITokenError as exc:
            return self.render_template(
                "admin/bi_embed.html", dashboards=[], configured=False,
                base_url="", embed=None, error=exc.message,
            )
        ref = info["payload"]["resources"][0]["id"]
        with connect() as conn:
            base = base_url(conn)
        iframe = iframe_url(base=base, dashboard_ref=ref, token=info["token"])
        embed = {"dashboard_id": ref, "expires_at": info["expires_at"],
                 "rls": info["payload"]["rls"], "iframe_url": iframe}
        return self.render_template(
            "admin/bi_embed.html", dashboards=[], configured=bool(base),
            base_url=base, embed=embed, error=None,
        )
