"""幂等初始化数据库账号与授权（最小权限，部署前置步骤）。

用途：新库首次部署时创建应用账号并授权，替代手工执行 README 里的 SQL：

- ``cloud_migrator``：库 owner / DDL（迁移、分区维护、归档、备份演练）；
- ``cloud_app``：仅 DML + 序列 USAGE（API / 后台运行账号）。

动作（全部幂等，可重复执行）：
1. 不存在则创建两个 LOGIN 角色（``NOSUPERUSER NOBYPASSRLS``）；
2. 目标库不存在则以 ``cloud_migrator`` 为 owner 创建；已存在但 owner 不同则改 owner；
3. 对 ``public`` schema 的**既有**表/序列授予 ``cloud_app`` DML/USAGE；
4. 设置 ``cloud_migrator`` 的 default privileges，使其**未来**新建的表/序列同样授权。

环境变量（也可用同名 CLI 覆盖）：
    ADMIN_DATABASE_URL      超级用户/建库运维连接（必需，如 postgres 库）
    INITDB_DATABASE         目标业务库名（默认 cloud）
    INITDB_MIGRATOR_PASSWORD / INITDB_APP_PASSWORD   两账号口令（必需）
    MIGRATOR_USER / APP_USER 角色名（默认 cloud_migrator / cloud_app）

用法（仓库根执行）：

    .venv\\Scripts\\python.exe -m cloud.scripts.init_db
    .venv\\Scripts\\python.exe -m cloud.scripts.init_db --dry-run

compose 中由 ``initdb`` 服务调用（见 cloud/deploy/docker-compose.yml）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

import psycopg
from psycopg import sql

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from cloud.db import normalize_url  # noqa: E402

_IDENT_RE = re.compile(r"^[a-z_][a-z0-9_]*$")


def _check_ident(name: str, what: str) -> str:
    if not _IDENT_RE.match(name):
        raise ValueError(f"{what} 含非法字符（仅允许小写字母/数字/下划线）：{name!r}")
    return name


def _role_exists(conn, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM pg_roles WHERE rolname = %(n)s", {"n": name}
    ).fetchone()
    return row is not None


def _db_owner(conn, database: str) -> str | None:
    row = conn.execute(
        "SELECT r.rolname FROM pg_database d JOIN pg_roles r ON r.oid = d.datdba "
        "WHERE d.datname = %(n)s",
        {"n": database},
    ).fetchone()
    return row[0] if row else None


def build_plan(admin_dsn: str, *, database: str, migrator_user: str,
               app_user: str, migrator_password: str, app_password: str,
               rotate_passwords: bool, dry_run: bool) -> dict:
    """产出将执行的动作清单（不连库，供 --dry-run / 摘要使用）。"""
    for label, value in (("database", database), ("migrator_user", migrator_user),
                         ("app_user", app_user)):
        _check_ident(value, label)
    if not migrator_password or not app_password:
        raise ValueError("INITDB_MIGRATOR_PASSWORD / INITDB_APP_PASSWORD 不能为空")
    return {
        "admin_dsn": normalize_url(admin_dsn),
        "database": database,
        "roles": [migrator_user, app_user],
        "rotate_passwords": rotate_passwords,
        "dry_run": dry_run,
    }


def run(admin_dsn: str, *, database: str, migrator_user: str, app_user: str,
        migrator_password: str, app_password: str,
        rotate_passwords: bool = False, dry_run: bool = False) -> dict:
    plan = build_plan(admin_dsn, database=database, migrator_user=migrator_user,
                      app_user=app_user, migrator_password=migrator_password,
                      app_password=app_password,
                      rotate_passwords=rotate_passwords, dry_run=dry_run)
    result = {"plan": {k: v for k, v in plan.items() if k != "admin_dsn"},
              "actions": []}

    def _log(action: str, detail: str = "") -> None:
        result["actions"].append({"action": action, "detail": detail})

    admin_url = normalize_url(admin_dsn)
    # 第一段：角色与库（在运维库上执行，需要 autocommit——CREATE DATABASE 不能在事务里）
    conn = psycopg.connect(admin_url, autocommit=True)
    try:
        for role, password, is_migrator in (
            (migrator_user, migrator_password, True),
            (app_user, app_password, False),
        ):
            attrs = "NOSUPERUSER NOBYPASSRLS"
            if _role_exists(conn, role):
                if rotate_passwords:
                    conn.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(
                        sql.Identifier(role), sql.Literal(password)))
                    _log("alter_role_password", role)
                else:
                    _log("role_exists", role)
            else:
                conn.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} {}").format(
                    sql.Identifier(role), sql.Literal(password), sql.SQL(attrs)))
                _log("create_role", role)

        owner = _db_owner(conn, database)
        if owner is None:
            if dry_run:
                _log("would_create_database", database)
            else:
                conn.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(
                    sql.Identifier(database), sql.Identifier(migrator_user)))
                _log("create_database", f"{database} owner={migrator_user}")
        elif owner != migrator_user:
            if dry_run:
                _log("would_alter_database_owner", f"{database}: {owner} -> {migrator_user}")
            else:
                conn.execute(sql.SQL("ALTER DATABASE {} OWNER TO {}").format(
                    sql.Identifier(database), sql.Identifier(migrator_user)))
                _log("alter_database_owner", f"{database}: {owner} -> {migrator_user}")
        else:
            _log("database_ok", f"{database} owner={migrator_user}")

        # 第二段：在目标库内授权（既有对象 + default privileges）
        if dry_run:
            _log("would_grant_schema", f"{database}: USAGE public -> {app_user}")
            _log("would_grant_tables", f"{database}: DML all tables -> {app_user}")
            _log("would_grant_sequences", f"{database}: USAGE,SELECT sequences -> {app_user}")
            _log("would_set_default_privileges", f"{database}: for role {migrator_user}")
            return result
    finally:
        conn.close()

    target_url = admin_url.rsplit("/", 1)[0] + "/" + database
    conn = psycopg.connect(target_url, autocommit=True)
    try:
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(
            sql.Identifier(app_user)))
        _log("grant_schema", f"USAGE public -> {app_user}")
        conn.execute(sql.SQL(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {}"
        ).format(sql.Identifier(app_user)))
        _log("grant_tables", "DML all tables -> " + app_user)
        conn.execute(sql.SQL(
            "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}"
        ).format(sql.Identifier(app_user)))
        _log("grant_sequences", "USAGE,SELECT all sequences -> " + app_user)
        for kind, privs in (("TABLES", "SELECT, INSERT, UPDATE, DELETE"),
                            ("SEQUENCES", "USAGE, SELECT")):
            conn.execute(sql.SQL(
                "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public "
                f"GRANT {privs} ON {kind} TO {{}}"
            ).format(sql.Identifier(migrator_user), sql.Identifier(app_user)))
        _log("default_privileges", f"for role {migrator_user} -> {app_user}")
    finally:
        conn.close()
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="幂等初始化数据库账号与授权（最小权限）")
    ap.add_argument("--database", default=os.environ.get("INITDB_DATABASE", "cloud"))
    ap.add_argument("--migrator-user", default=os.environ.get("MIGRATOR_USER", "cloud_migrator"))
    ap.add_argument("--app-user", default=os.environ.get("APP_USER", "cloud_app"))
    ap.add_argument("--migrator-password",
                    default=os.environ.get("INITDB_MIGRATOR_PASSWORD"))
    ap.add_argument("--app-password", default=os.environ.get("INITDB_APP_PASSWORD"))
    ap.add_argument("--rotate-passwords", action="store_true",
                    help="对已存在角色强制重置口令（需同步更新应用配置）")
    ap.add_argument("--dry-run", action="store_true", help="只打印计划，不执行")
    args = ap.parse_args(argv)

    admin_dsn = os.environ.get("ADMIN_DATABASE_URL")
    if not admin_dsn:
        print(json.dumps({"error": "missing_admin_database_url",
                          "message": "需要 ADMIN_DATABASE_URL（超级用户/建库运维连接）"}),
              file=sys.stderr)
        return 2
    if not args.migrator_password or not args.app_password:
        print(json.dumps({"error": "missing_password",
                          "message": "需要 INITDB_MIGRATOR_PASSWORD / INITDB_APP_PASSWORD"}),
              file=sys.stderr)
        return 2

    result = run(admin_dsn, database=args.database, migrator_user=args.migrator_user,
                 app_user=args.app_user, migrator_password=args.migrator_password,
                 app_password=args.app_password,
                 rotate_passwords=args.rotate_passwords, dry_run=args.dry_run)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
