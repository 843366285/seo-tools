"""把 schema v1 的表接进 F.A.B. 后台（automap 反射，零 ORM 手写）。

要点：
- 不复制 schema 定义：从 PG 反射成 automap 模型，schema 变更后重启即跟随；
- 仅反射白名单表（避开 ``events`` 分区表与 ``ab_*`` 元数据表）；
- 写权限按平台五角色裁剪（§6.2）：权限矩阵在 [roles.py](roles.py)，
  本模块只负责视图形态与显式的删租户开关。

扩展点（后续迭代方式）：
- 需要自定义列/搜索/校验 → 在 SPEC 里加配置，或改为显式 ``ModelView`` 子类；
- 需要菜单分组/排序 → 改 SPEC 的 ``category`` 或 ``register_views``；
- 需要新页面（如运营看板）→ 继承 ``BaseView`` + ``@expose`` 加路由。

类型转换（清单 §6.1b）已补齐：见 [converters.py](converters.py)——UUID/CITEXT/INET/JSONB
均可进搜索框与 add/edit 表单（uuid 等值过滤、jsonb JSONTextAreaField 解析）。
写操作的 add/edit 列在 SPEC 里显式白名单（避开整行手改 uuid pk 等风险）。
"""
from __future__ import annotations

import secrets
from typing import Any

from flask import abort, current_app, flash, redirect, request
from flask_appbuilder import AppBuilder, BaseView, ModelView, expose
from flask_appbuilder.actions import action
from sqlalchemy import MetaData, Engine
from sqlalchemy.ext.automap import automap_base
from sqlalchemy.orm import Session
from werkzeug.security import generate_password_hash

from cloud.license import crypto as license_crypto

from .converters import CloudSQLAInterface

# 表 -> (菜单名, 分组, 列表列, 搜索列, 新增列, 编辑列)
# add/edit 用显式白名单：uuid 主键/外键不进新增表单（避免空串绕过后端默认值），
# 高风险/只读列（id、事件载荷、时间戳）不进编辑。
SPEC: dict[str, dict[str, Any]] = {
    "tenants": dict(
        label="租户", category="运营数据",
        columns=["id", "name", "slug", "status", "note", "source_campaign", "created_at"],
        search=["id", "name", "slug", "status", "source_campaign"],
        add=["name", "slug", "status", "note", "source_campaign", "channel_owner_id"],
        edit=["name", "slug", "status", "note", "source_campaign", "channel_owner_id"],
        deletable=True,  # 仅 super_admin 角色拥有 can_delete（见 roles.py）
    ),
    "users": dict(
        label="客户账号", category="运营数据",
        columns=["id", "email", "name", "status", "last_login_at", "created_at"],
        search=["id", "email", "name", "status"],
        add=["email", "name", "status"],
        edit=["email", "name", "status"],
    ),
    "tenant_members": dict(
        label="席位成员", category="运营数据",
        columns=["tenant_id", "user_id", "role", "joined_at"],
        search=["role"],
        add=["tenant_id", "user_id", "role"],
        edit=["role"],
    ),
    "daily_metrics": dict(
        label="每日聚合", category="运营数据",
        columns=["tenant_id", "day", "metric", "value", "updated_at"],
        search=["metric", "day"],
        add=["tenant_id", "day", "metric", "value"],
        edit=["value"],
    ),
    "quota_daily": dict(
        label="额度账本", category="运营数据",
        columns=["tenant_id", "day", "metric", "used"],
        search=["metric", "day"],
        add=["tenant_id", "day", "metric", "used"],
        edit=["used"],
    ),
    "plans": dict(
        label="订阅计划", category="订阅与支付",
        columns=["code", "name", "sites_max", "price_cents", "currency", "interval", "active"],
        search=["code", "name", "interval", "active"],
        add=["code", "name", "sites_max", "quotas", "price_cents", "currency", "interval", "active"],
        edit=["name", "sites_max", "quotas", "price_cents", "active"],
    ),
    "subscriptions": dict(
        label="订阅", category="订阅与支付",
        columns=["id", "tenant_id", "plan_id", "status", "auto_renew", "period_start", "period_end", "grace_until", "provider"],
        search=["status", "provider"],
        add=["tenant_id", "plan_id", "status", "auto_renew", "period_start", "period_end", "cancel_at_period_end", "provider"],
        edit=["status", "auto_renew", "period_end", "grace_until", "provider", "last_invoice_status", "cancel_at_period_end"],
    ),
    "subscription_events": dict(
        label="支付回调流水", category="订阅与支付",
        columns=["id", "subscription_id", "provider", "provider_event_id", "type", "created_at"],
        search=["provider", "type", "provider_event_id"],
        add=["subscription_id", "provider", "provider_event_id", "type", "payload"],
        edit=[],
    ),
    "tenant_branding": dict(
        label="白标品牌", category="订阅与支付",
        columns=["tenant_id", "brand_name", "logo_url", "primary_color",
                 "custom_domain", "domain_status", "signup_headline", "updated_at"],
        search=["brand_name", "custom_domain", "domain_status"],
        add=["tenant_id", "brand_name", "logo_url", "primary_color",
             "custom_domain", "signup_headline"],
        # domain_status 允许超管/ops 手工置 verified（DNS 校验见私有部署文档）
        edit=["brand_name", "logo_url", "primary_color", "custom_domain",
              "domain_status", "signup_headline"],
        deletable=False,
    ),
    "payment_records": dict(
        label="支付单据", category="订阅与支付",
        columns=["id", "tenant_id", "subscription_id", "provider", "type", "amount_cents", "currency", "status", "provider_ref"],
        search=["provider", "type", "status", "currency"],
        add=["tenant_id", "subscription_id", "provider", "type", "amount_cents", "currency", "status", "provider_ref"],
        edit=["status"],
    ),
    "licenses": dict(
        label="License 台账", category="授权与试用",
        columns=["id", "tenant_id", "plan_id", "domains", "issued_at", "expires_at", "revoked_at", "created_by"],
        search=["id", "expires_at", "revoked_at"],
        add=["tenant_id", "plan_id", "domains", "expires_at", "note"],
        edit=["domains", "expires_at", "note", "revoked_at", "revoke_reason"],
    ),
    "invitations": dict(
        label="邀请码", category="授权与试用",
        columns=["code", "campaign", "max_activations", "activation_count", "per_email_limit", "valid_from", "valid_to", "revoked", "channel_owner_id"],
        search=["code", "campaign", "revoked"],
        add=["code", "campaign", "plan_id", "max_activations", "per_email_limit", "valid_from", "valid_to", "channel_owner_id", "created_by", "note"],
        edit=["campaign", "max_activations", "per_email_limit", "valid_to", "revoked", "note"],
    ),
    "invitation_usages": dict(
        label="邀请码核销", category="授权与试用",
        columns=["invitation_code", "user_id", "tenant_id", "redeemed_at"],
        search=["redeemed_at"],
        add=["invitation_code", "user_id", "tenant_id"],
        edit=[],
    ),
    "audit_logs": dict(
        label="审计日志", category="系统",
        columns=["id", "actor_label", "action", "target_type", "target_id", "result", "ip", "created_at"],
        search=["action", "target_type", "result"],
        # ip(INET) 不进表单（F.A.B. 无 INET 字段且保留只读展示+等值搜索即可）
        add=["actor_label", "action", "target_type", "target_id", "detail", "result"],
        edit=[],
    ),
}

_Base = None


def _reflect(engine: Engine):
    """按需反射一次（进程内缓存）。"""
    global _Base
    md = MetaData()
    md.reflect(bind=engine, only=list(SPEC))
    _Base = automap_base(metadata=md)
    _Base.prepare()
    return _Base


def _build(table: str, spec: dict, session: Session) -> ModelView:
    model = getattr(_Base.classes, table)
    columns = spec["columns"]
    add_cols, edit_cols = spec.get("add") or [], spec.get("edit") or []
    attrs = {
        "datamodel": CloudSQLAInterface(model, session=session),
        "list_columns": columns,
        "search_columns": spec.get("search") or columns[:3],
        "label": spec["label"],
        "add_columns": add_cols,
        "edit_columns": edit_cols,
        "can_add": bool(add_cols),
        "can_edit": bool(edit_cols),
        "can_delete": bool(spec.get("deletable")),
        "__doc__": f"auto-generated ModelView for table `{table}`",
    }
    cls_name = "".join(p.title() for p in table.split("_")) + "ModelView"
    return type(cls_name, (ModelView,), attrs)


class UsersModelView(ModelView):
    """客户账号：显式子类仅为挂「重置密码」action（动态 _build 无法携带 action）。"""

    @action(
        "reset_password",
        "重置密码",
        "生成随机口令并覆盖 password_hash（仅展示一次，请立即安全转达）",
        icon="fa-key",
        multiple=False,
        single=True,
    )
    def reset_password(self, item):
        new_pwd = secrets.token_urlsafe(9)
        self.datamodel.edit(item, {"password_hash": generate_password_hash(new_pwd)})
        flash(
            f"已重置 {item.email} 的密码：{new_pwd}（仅此一次明文展示，之后只存 hash）",
            "warning",
        )
        return redirect(request.referrer or self.appbuilder.get_url_for_index)


class TenantsModelView(ModelView):
    """租户：显式子类仅为挂「平移本地 profile」action（§6.4）。"""

    @action(
        "link_local_profile",
        "平移本地 profile",
        "按首个在册域名匹配 data/profiles/<domain>.json 并绑定（§6.4）",
        icon="fa-link",
        multiple=True,
        single=True,
    )
    def link_local_profile(self, items):
        from cloud.db import connect as db_connect
        from cloud.tenants import TenantError, link_profile

        ok, failed = 0, []
        for item in items:
            try:
                with db_connect() as c:
                    link_profile(c, tenant_id=str(item.id), actor_label="admin")
                ok += 1
            except TenantError as exc:
                failed.append(f"{item.id}: {exc.message}")
            except Exception as exc:  # noqa: BLE001
                failed.append(f"{item.id}: {exc}")
        if failed:
            flash(f"成功 {ok} 个；未匹配：{'; '.join(failed)}", "warning")
        else:
            flash(f"已完成 {ok} 个租户的 profile 平移", "success")
        return redirect(request.referrer or self.appbuilder.get_url_for_index)


class SubscriptionsModelView(ModelView):
    """订阅：显式子类仅为挂「原地升级/降级」action（§5.5，动态 _build 无法携带 action）。"""

    @action(
        "change_plan_pro",
        "升级为 Pro（原地保留数据）",
        "切换方案但不重建租户/域名/License；周期不变（§5.5）",
        icon="fa-arrow-up",
        multiple=True,
        single=True,
    )
    def change_plan_pro(self, items):
        from cloud.db import connect as db_connect
        from cloud.subscriptions import SubscriptionError, change_plan

        ok, failed = 0, []
        for item in items:
            try:
                # 服务层契约是 psycopg 连接（自带事务）；连接上下文成功即提交
                with db_connect() as c:
                    change_plan(c, tenant_id=str(item.tenant_id), plan_code="pro",
                                actor_label="admin")
                ok += 1
            except SubscriptionError as exc:
                failed.append(f"{item.tenant_id}: {exc.message}")
            except Exception as exc:  # noqa: BLE001
                failed.append(f"{item.tenant_id}: {exc}")
        if failed:
            flash(f"成功 {ok} 个；失败：{'; '.join(failed)}", "warning")
        else:
            flash(f"已完成 {ok} 个租户的方案切换", "success")
        return redirect(request.referrer or self.appbuilder.get_url_for_index)

    @action(
        "manual_activate",
        "手工激活/续期（纯手动模式）",
        "按当前周期滚动收款并顺延 License（provider=manual，§4.7）",
        icon="fa-money",
        multiple=True,
        single=True,
    )
    def manual_activate(self, items):
        from cloud.billing.service import BillingError, activate_manual
        from cloud.db import connect as db_connect

        ok, failed = 0, []
        for item in items:
            try:
                with db_connect() as c:
                    activate_manual(c, tenant_id=str(item.tenant_id), plan_code="pro",
                                    days=30, actor_label="admin")
                ok += 1
            except BillingError as exc:
                failed.append(f"{item.tenant_id}: {exc.message}")
            except Exception as exc:  # noqa: BLE001
                failed.append(f"{item.tenant_id}: {exc}")
        if failed:
            flash(f"成功 {ok} 个；失败：{'; '.join(failed)}", "warning")
        else:
            flash(f"已手工激活/续期 {ok} 个订阅", "success")
        return redirect(request.referrer or self.appbuilder.get_url_for_index)


class LicenseKeyView(BaseView):
    """License 验签公钥导出（仅 super_admin）：私钥永不离开服务端。"""

    route_base = "/license-key"
    class_permission_name = "LicenseKeyView"
    base_permissions = ["can_list", "can_show"]
    default_view = "show"  # BaseView 无 list 路由，菜单 url_for 需指向 show

    @expose("/")
    def show(self):
        # 同 DashboardView：BaseView 无 protect/response_403，按权限矩阵手工判定
        sm = current_app.appbuilder.sm
        if not sm.has_access("can_show", self.class_permission_name):
            abort(403)
        try:
            pem = license_crypto.public_key_pem()
            fingerprint = license_crypto.public_key_fingerprint()
            state = "签名密钥已配置，客户端可用下方公钥离线验签"
        except Exception as exc:  # noqa: BLE001
            pem = ""
            fingerprint = ""
            state = f"签名密钥不可用：{exc}"
        return self.render_template(
            "admin/license_key.html",
            pem=pem,
            fingerprint=fingerprint,
            state=state,
        )


def register_views(appbuilder: AppBuilder, *, session: Session, engine: Engine) -> None:
    _reflect(engine)
    # §6.5：后台全部 F.A.B. 写操作自动审计（挂到 automap 类上，服务层 psycopg 直写不重复）
    from .audit_hooks import install as install_audit_hooks

    install_audit_hooks(session)
    for table, spec in SPEC.items():
        if table == "users":
            continue  # 走显式 UsersModelView（带 action）
        if table == "subscriptions":
            continue  # 走显式 SubscriptionsModelView（带 §5.5 升级 action）
        if table == "tenants":
            continue  # 走显式 TenantsModelView（带 §6.4 profile 平移 action）
        view = _build(table, spec, session)
        appbuilder.add_view(view, name=spec["label"], category=spec.get("category"))

    users_spec = SPEC["users"]
    users_model = getattr(_Base.classes, "users")
    # 动态子类：把反射到的 model 与列配置作为类属性注入（BaseCRUDView.__init__
    # 即需 datamodel，无法实例化后再挂；类名保持 UsersModelView 以复用权限点名）
    users_cls = type(
        "UsersModelView",
        (UsersModelView,),
        {
            "datamodel": CloudSQLAInterface(users_model, session=session),
            "list_columns": users_spec["columns"],
            "search_columns": users_spec["search"],
            "add_columns": users_spec["add"],
            "edit_columns": users_spec["edit"],
            "can_add": True,
            "can_edit": True,
            "__doc__": "auto-generated ModelView for table `users`",
        },
    )
    appbuilder.add_view(users_cls, name=users_spec["label"], category=users_spec["category"])

    sub_spec = SPEC["subscriptions"]
    sub_model = getattr(_Base.classes, "subscriptions")
    sub_cls = type(
        "SubscriptionsModelView",
        (SubscriptionsModelView,),
        {
            "datamodel": CloudSQLAInterface(sub_model, session=session),
            "list_columns": sub_spec["columns"],
            "search_columns": sub_spec["search"],
            "add_columns": sub_spec["add"],
            "edit_columns": sub_spec["edit"],
            "can_add": True,
            "can_edit": True,
            "__doc__": "auto-generated ModelView for table `subscriptions`",
        },
    )
    appbuilder.add_view(sub_cls, name=sub_spec["label"], category=sub_spec["category"])

    t_spec = SPEC["tenants"]
    t_model = getattr(_Base.classes, "tenants")
    t_cls = type(
        "TenantsModelView",
        (TenantsModelView,),
        {
            "datamodel": CloudSQLAInterface(t_model, session=session),
            "list_columns": t_spec["columns"],
            "search_columns": t_spec["search"],
            "add_columns": t_spec["add"],
            "edit_columns": t_spec["edit"],
            "can_add": True,
            "can_edit": True,
            "can_delete": True,
            "__doc__": "auto-generated ModelView for table `tenants`",
        },
    )
    appbuilder.add_view(t_cls, name=t_spec["label"], category=t_spec["category"])
    appbuilder.add_view(LicenseKeyView, name="签名公钥", category="系统")

    # §6.4 / §6.5：租户档案页与审计导出（权限走 roles.SPECIAL_GRANTS）
    from .audit_view import AuditExportView
    from .tenant_detail_view import TenantDetailView

    appbuilder.add_view(TenantDetailView, name="租户档案", category="运营数据")
    appbuilder.add_view(AuditExportView, name="审计导出", category="系统")

    # 运营看板（§7.1）：BaseView + 只读聚合，权限走 roles.SPECIAL_GRANTS
    from .dashboard_view import DashboardView

    appbuilder.add_view(DashboardView, name="运营看板", category="运营数据")

    # §6.6 平台品牌页（仅超管/ops；权限走 roles.SPECIAL_GRANTS）
    from .brand_view import BrandView

    appbuilder.add_view(BrandView, name="平台品牌", category="系统")

    # §6.7 BI / Superset 嵌入承载页（权限走 roles.SPECIAL_GRANTS）
    from .bi_embed_view import BIEmbedView

    appbuilder.add_view(BIEmbedView, name="BI 嵌入", category="运营数据")
