"""部署脚本：初始化 F.A.B. 元数据（ab_* 表）+ 平台管理员。

用 **MIGRATION_DATABASE_URL**（cloud_migrator）执行，仅首次/新库需要；
之后应用运行一律走 DATABASE_URL（cloud_app，仅 DML）。

用法::

    .venv/Scripts/python.exe -m cloud.admin.fab_init \
        --username admin --email ops@example.com --password <强口令>

说明：
- ``ab_*`` 表不进业务 Alembic 迁移（避免绑死 F.A.B. 版本结构，跟随上游升级）；
- 平台五角色（super_admin/ops/support/finance）权限矩阵见 [roles.py](roles.py)，
  建完 ab_* 表后在此同步一次；应用启动时也会幂等同步。
"""
from __future__ import annotations

import argparse
import sys

from cloud.db import migrator_dsn


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="初始化总后台（ab_* 表 + 管理员）")
    p.add_argument("--username", default="admin")
    p.add_argument("--firstname", default="系统")
    p.add_argument("--lastname", default="管理员")
    p.add_argument("--email", required=True)
    p.add_argument("--password", required=True)
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)

    from flask_appbuilder.models.sqla import Model

    from .app import create_app

    # sync_roles=False：ab_* 表可能尚未创建，待 create_all + add_permissions 后再同步
    app, appbuilder = create_app(
        dsn=migrator_dsn(), app_name="总后台 · 初始化", sync_roles=False
    )

    with app.app_context():
        engine = appbuilder.session.get_bind(mapper=None, clause=None)
        Model.metadata.create_all(engine)  # ab_user / ab_role / ab_permission / ...
        appbuilder.add_permissions(update_perms=True)  # 收敛 can_list/can_show... 到各视图

        from .roles import sync_roles

        added = sync_roles(appbuilder)
        print(f"[fab_init] 角色权限已同步（新增 {added} 条授权）")

        sm = appbuilder.sm
        role = sm.find_role(sm.auth_role_admin)
        if role is None:
            role = sm.add_role(sm.auth_role_admin)

        if sm.find_user(username=args.username):
            print(f"[fab_init] 用户已存在，跳过: {args.username}")
        else:
            user = sm.add_user(
                args.username,
                args.firstname,
                args.lastname,
                args.email,
                role,
                args.password,
            )
            if not user:
                print("[fab_init] 建用户失败")
                return 1
            print(f"[fab_init] 管理员已创建: {args.username}（角色 {role.name}）")

    print("[fab_init] ab_* 表与权限已就绪")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
