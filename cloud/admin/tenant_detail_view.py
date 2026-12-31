"""租户详情/档案视图（§6.4）：BaseView 只读聚合 + 菜单入口。

数据来自 [cloud.tenants.get_detail](../tenants.py)：基本信息、成员席位、订阅、
License 与域名绑定、当日额度、本地 profile 平移状态。
"""
from __future__ import annotations

from flask import abort, current_app, redirect, url_for
from flask_appbuilder import BaseView, expose

from cloud.tenants import TenantError, get_detail


class TenantDetailView(BaseView):
    """租户档案（菜单「运营数据 / 租户档案」，超管与 ops 可见）。"""

    route_base = "/tenant-detail"
    class_permission_name = "TenantDetailView"
    base_permissions = ["can_list", "can_show"]
    default_view = "index"  # 菜单入口必须是无参路由；详情页从租户列表进入

    @expose("/")
    def index(self):
        sm = current_app.appbuilder.sm
        if not sm.has_access("can_show", self.class_permission_name):
            abort(403)
        return redirect(url_for("TenantsModelView.list"))

    @expose("/<tenant_id>")
    def show(self, tenant_id: str):
        from cloud.db import connect

        sm = current_app.appbuilder.sm
        if not sm.has_access("can_show", self.class_permission_name):
            abort(403)
        conn = connect()
        try:
            data = get_detail(conn, tenant_id)
        except TenantError as exc:
            abort(exc.http_status)
        finally:
            conn.close()
        return self.render_template("admin/tenant_detail.html", data=data)
