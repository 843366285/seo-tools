"""总管理后台（POC / P1 骨架）——基于 Flask-AppBuilder（BSD-3，依赖方式集成，不 fork）。

身份双轨（与工单一致）：
- F.A.B. AuthDB（ab_user / ab_role / ab_permission / ...）= 平台侧账号（超管/运营/客服/财务）；
- schema v1 的 ``users`` = 客户侧租户成员（客户端 /v1 使用）。
两者逻辑关联（如 audit_logs.actor_user_id），不建物理 FK。

运行账号与权限：
- ab_* 元数据表由部署脚本 ``cloud/admin/fab_init.py`` 用 MIGRATION_DATABASE_URL（cloud_migrator）执行一次；
- 应用运行连 DATABASE_URL（cloud_app，仅 DML）。
"""
