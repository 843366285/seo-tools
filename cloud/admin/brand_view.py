"""§6.6 平台品牌后台页：编辑 sys_flags ``brand.*``（超管/ops）。

只改平台层默认；租户级覆盖仍走 TenantBrandingModelView。所有写操作经
``branding.set_platform``（校验 + 审计），页面不做直接 SQL。
"""
from __future__ import annotations

from flask import abort, current_app, flash, redirect, request, url_for
from flask_appbuilder import BaseView, expose

from cloud.branding import PLATFORM_FIELDS, BrandError, get_platform, set_platform
from cloud.db import connect

_LABELS = {
    "name": "品牌名称",
    "tagline": "标语",
    "logo_url": "Logo URL",
    "primary_color": "主色",
    "home_url": "主页 URL",
    "signup_headline": "注册页标题",
}
_PLACEHOLDERS = {
    "primary_color": "#0f766e",
    "home_url": "https://example.com",
}


class BrandView(BaseView):
    route_base = "/brand"
    class_permission_name = "BrandView"
    base_permissions = ["can_list", "can_show"]
    default_view = "index"

    def _guard(self) -> None:
        sm = current_app.appbuilder.sm
        if not sm.has_access("can_show", self.class_permission_name):
            abort(403)

    @expose("/", methods=["GET", "POST"])
    def index(self):
        self._guard()
        from flask_wtf.csrf import generate_csrf, validate_csrf

        error = None
        if request.method == "POST":
            try:
                validate_csrf(request.form.get("csrf_token", ""))
            except Exception:  # noqa: BLE001 - CSRFError 统一提示
                error = "CSRF 校验失败，请刷新页面后重试"
            if error is None:
                fields = {key: request.form.get(key, "").strip()
                          for key in PLATFORM_FIELDS}
                try:
                    with connect() as conn:
                        set_platform(conn, fields=fields,
                                     actor_label=self._actor_label())
                        conn.commit()
                    flash("平台品牌已更新", "success")
                    return redirect(url_for("BrandView.index"))
                except BrandError as exc:
                    error = exc.message
        with connect() as conn:
            brand = get_platform(conn)
        return self.render_template(
            "admin/brand.html", brand=brand, labels=_LABELS,
            placeholders=_PLACEHOLDERS, error=error,
            csrf=generate_csrf(),
        )

    @staticmethod
    def _actor_label() -> str:
        try:
            from flask_login import current_user

            if current_user.is_authenticated:
                return str(getattr(current_user, "username", "") or "admin")
        except Exception:  # noqa: BLE001
            pass
        return "admin"
