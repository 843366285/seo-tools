"""运营看板视图（清单 §7.1）：BaseView 挂路由 + 只读渲染。

数据来自 [cloud.dashboard.service](../dashboard/service.py)——只读聚合表
（daily_metrics / quota_daily）与小表，绝不在页面请求里扫 events 大表。
"""
from __future__ import annotations

from flask import abort, current_app
from flask_appbuilder import BaseView, expose

from cloud.dashboard import build_dashboard
from cloud.db import connect


class DashboardView(BaseView):
    """运营看板（菜单「运营数据 / 运营看板」，仅超管与 ops 可见）。"""

    route_base = "/dashboard"
    class_permission_name = "DashboardView"
    base_permissions = ["can_list", "can_show"]
    default_view = "show"  # BaseView 无 list 路由，菜单 url_for 指向 show

    @expose("/")
    def show(self):
        # 鉴权：F.A.B. 5 的 BaseView 无 protect()/response_403（那是 CRUD 视图的能力），
        # 这里按同一份权限矩阵（roles.SPECIAL_GRANTS）手工判定，菜单与路由保持一致
        sm = current_app.appbuilder.sm
        if not sm.has_access("can_show", self.class_permission_name):
            abort(403)
        conn = connect()
        try:
            data = build_dashboard(conn)
        finally:
            conn.close()
        return self.render_template("admin/dashboard.html", data=data)
