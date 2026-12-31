"""平台五角色 RBAC 权限矩阵与同步（清单 §6.2）。

F.A.B. 权限模型：权限点 = (动作, 视图类名)，形如 ``('can_add', 'InvitationsModelView')``；
角色经 ab_permission_view 关联权限点。菜单可见性与路由访问都由该权限点控制
（无 can_list/can_show 的视图不进菜单、直接访问返回 403）。

本模块声明 **业务视图** 的角色→动作矩阵，并在每次 ``create_app`` 时幂等同步
（只增不减：新增视图/动作自动补进对应角色，人工额外授权不被回滚）。

角色（对齐清单 §6.2）：
- super_admin：业务全量 CRUD（含删租户、License 签发/吊销）；另有「签名公钥」页。
- ops：业务只读 + 发卡（邀请码增删改）+ 调额度（quota_daily 写）；**不可签发 License**。
- support：业务只读 + users 状态维护 + 重置密码 action + License/订阅延期。
- finance：订阅计划/订阅/支付回调/支付单据（退款=payment_records 编辑、发票=订阅字段）；
  **无任何用量类视图权限**（quota_daily / daily_metrics / licenses / 用户与邀请）。
- developer：只读全业务视图 + 运营看板（P3 观察项，2026-12-31 开放；排障/调试用，不可写、不可签发）。

已知边界：列级权限 F.A.B. 不支持——support 拿到 UsersModelView 的 can_edit 后可改
edit_columns 白名单内任意列（email/name/status），不止于「重置密码」这一动作。
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:  # 仅类型检查期导入，避免循环依赖
    from flask_appbuilder import AppBuilder

# 动作集合
READ = frozenset({"can_list", "can_show"})
WRITE = READ | {"can_add", "can_edit"}
ADMIN = WRITE | {"can_delete"}

ROLE_MATRIX: dict[str, dict[str, frozenset[str]]] = {
    # '*' 表示全部业务视图；显式键覆盖通配。
    "super_admin": {
        "*": ADMIN,
        # F.A.B. action 权限点独立于 CRUD（super_admin 才做升级/手工激活/平移）
        "SubscriptionsModelView": frozenset({"change_plan_pro", "manual_activate"}),
        "TenantsModelView": frozenset({"link_local_profile"}),
    },
    "ops": {
        "*": READ,
        "InvitationsModelView": ADMIN,   # 发卡/吊销/改有效期
        "QuotaDailyModelView": WRITE,    # 调额度
        # §5.5 升级 action / §4.7 手工激活（F.A.B. action 需独立权限点）
        "SubscriptionsModelView": READ | {"can_edit", "change_plan_pro", "manual_activate"},
        "TenantsModelView": READ | {"link_local_profile"},
        # §6.6 白标：ops 可维护租户品牌，support 只读（通配），finance 无权限
        "TenantBrandingModelView": WRITE,
    },
    "support": {
        "*": READ,
        "UsersModelView": READ | {"can_edit", "reset_password"},  # 状态维护 + 重置密码 action
        "LicensesModelView": READ | {"can_edit"},                # 延期（expires_at）
        "SubscriptionsModelView": READ | {"can_edit"},           # 宽限/账期
    },
    "finance": {
        # 只给支付域：看不到用量/授权/客户账号
        "PlansModelView": READ | {"can_edit"},
        "SubscriptionsModelView": WRITE | {"manual_activate"},  # 手工收款激活/续期
        "SubscriptionEventsModelView": READ,
        "PaymentRecordsModelView": WRITE,  # 退款/发票状态
    },
    "developer": {
        # P3 开放（2026-12-31）：全业务只读，便于开发/排查；不含任何写动作
        "*": READ,
    },
}

# LicenseKeyView：验签公钥导出，仅 super_admin（见 SPECIAL_GRANTS）。
# DashboardView：运营看板只读，超管/ops/developer 可见；finance 不给（不接触用量域）。
SPECIAL_GRANTS: dict[str, dict[str, frozenset[str]]] = {
    "super_admin": {
        "LicenseKeyView": frozenset({"can_list", "can_show"}),
        "DashboardView": frozenset({"can_list", "can_show"}),
        # §6.4 租户档案页 / §6.5 审计导出（support、finance 不可见）
        "TenantDetailView": frozenset({"can_list", "can_show"}),
        "AuditView": frozenset({"can_list", "can_show"}),
        "BIEmbedView": frozenset({"can_list", "can_show"}),   # §6.7
        "BrandView": frozenset({"can_list", "can_show"}),      # §6.6 平台品牌页
    },
    "ops": {
        "DashboardView": frozenset({"can_list", "can_show"}),
        "TenantDetailView": frozenset({"can_list", "can_show"}),
        "AuditView": frozenset({"can_list", "can_show"}),
        "BIEmbedView": frozenset({"can_list", "can_show"}),   # §6.7
        "BrandView": frozenset({"can_list", "can_show"}),      # §6.6 平台品牌页
    },
    "developer": {
        "DashboardView": frozenset({"can_list", "can_show"}),   # 只读看板，不涉 BI 嵌入/审计/品牌写
    },
}


def _business_modelview_names() -> tuple[str, ...]:
    """由 SPEC 推导已注册的业务 ModelView 类名（与 _build 命名规则一致）。"""
    from .modelviews import SPEC

    return tuple(
        "".join(p.title() for p in table.split("_")) + "ModelView" for table in SPEC
    )


def _expand_matrix(matrix: dict[str, dict[str, frozenset[str]]],
                   business_views: tuple[str, ...]) -> list[tuple[str, str, frozenset[str]]]:
    """展开为 (role, view_class_name, actions)；'*' 展开到业务视图集。"""
    grants: list[tuple[str, str, frozenset[str]]] = []
    for role, per_view in matrix.items():
        wildcard = per_view.get("*")
        if wildcard is not None:
            for name in business_views:
                grants.append((role, name, wildcard))
        for name, actions in per_view.items():
            if name == "*":
                continue
            grants.append((role, name, actions))
    for role, per_view in SPECIAL_GRANTS.items():
        for name, actions in per_view.items():
            grants.append((role, name, actions))
    return grants


def sync_roles(appbuilder: "AppBuilder") -> int:
    """把矩阵写入 ab_role / ab_permission_view（幂等，只增不减）。返回新增授权条数。"""
    sm = appbuilder.sm
    business = _business_modelview_names()
    grants = _expand_matrix(ROLE_MATRIX, business)
    added = 0
    for role_name, view_name, actions in grants:
        role = sm.find_role(role_name)
        if role is None:
            role = sm.add_role(role_name)
        for action in sorted(actions):
            pv = sm.add_permission_view_menu(action, view_name)
            if pv is not None and pv not in role.permissions:
                sm.add_permission_role(role, pv)
                added += 1
    return added
