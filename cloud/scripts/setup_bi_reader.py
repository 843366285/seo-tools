"""§6.7 创建/更新 Superset BI 只读角色（cloud_dev）。

只给 SELECT 白名单表 + CONNECT/USAGE；未来 cloud_migrator 新建的表通过 default
privileges 自动可读。凭据只走命令行/环境，不落盘、不写审计（属部署动作）。

用法：

    .venv\\Scripts\\python.exe -m cloud.scripts.setup_bi_reader \\
        --dsn "$MIGRATION_DATABASE_URL" --password "<强口令>"            # 实跑
    ... --dry-run                                                     # 只打印将执行的语句

需要可建角色的账号（cloud_migrator 或超级用户）。
"""
from __future__ import annotations

import argparse
import os
import sys

from psycopg import connect, sql


def build_statements(*, database: str) -> list[sql.Composable]:
    db = sql.Identifier(database)
    return [
        sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM bi_ro"),
        sql.SQL("GRANT CONNECT ON DATABASE {} TO bi_ro").format(db),
        sql.SQL("GRANT USAGE ON SCHEMA public TO bi_ro"),
        sql.SQL(
            "GRANT SELECT ON daily_metrics, quota_daily, events, tenants TO bi_ro"
        ),
        sql.SQL(
            "ALTER DEFAULT PRIVILEGES FOR ROLE cloud_migrator IN SCHEMA public "
            "GRANT SELECT ON TABLES TO bi_ro"
        ),
    ]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="配置 Superset BI 只读角色 bi_ro")
    ap.add_argument("--dsn", default=os.environ.get("MIGRATION_DATABASE_URL"),
                    help="管理连接串（需可建角色）")
    ap.add_argument("--database", default="cloud_dev",
                    help="业务库名（GRANT CONNECT / 默认权限作用域）")
    ap.add_argument("--password", default=os.environ.get("BI_READER_PASSWORD"),
                    help="bi_ro 口令（建议环境变量传入）")
    ap.add_argument("--dry-run", action="store_true", help="只打印将执行的角色/SQL")
    args = ap.parse_args(argv)
    if not args.dsn:
        ap.error("缺少 --dsn / MIGRATION_DATABASE_URL")
    # 兼容 cloud/.env 里 SQLAlchemy 风格的 postgresql+psycopg://
    dsn = args.dsn.replace("postgresql+psycopg://", "postgresql://").replace(
        "postgres+psycopg://", "postgresql://")

    statements = build_statements(database=args.database)
    if args.dry_run:
        print("[dry-run] 角色：bi_ro")
        print("[dry-run] " + "\n[dry-run] ".join(s.as_string() for s in statements))
        return 0
    if not args.password or len(args.password) < 12:
        ap.error("--password 至少 12 位（或用 BI_READER_PASSWORD）")

    with connect(dsn) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_roles WHERE rolname='bi_ro'").fetchone()
        # 工具语句不支持 $1 占位符；经 sql.Literal 转义（单引号包裹、内部按字面量转义）
        pw = sql.Literal(args.password)
        if exists:
            conn.execute(sql.SQL("ALTER ROLE bi_ro WITH PASSWORD {p}").format(p=pw))
            print("[setup-bi] bi_ro 已存在，已更新口令")
        else:
            conn.execute(
                sql.SQL("CREATE ROLE bi_ro LOGIN PASSWORD {p}").format(p=pw))
            print("[setup-bi] bi_ro 已创建")
        for stmt in statements:
            conn.execute(stmt)
        grants = conn.execute(
            """SELECT table_name, privilege_type FROM information_schema.role_table_grants
               WHERE grantee='bi_ro' ORDER BY table_name, privilege_type"""
        ).fetchall()
    print(f"[setup-bi] 现有授权 {len(grants)} 条：")
    for table, priv in grants:
        print(f"  {table}: {priv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
