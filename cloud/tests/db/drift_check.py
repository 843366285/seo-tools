"""schema v1 漂移检测（对应 P0 工单 DoD 1：drift 检测为零）。

背景：本工程迁移用 op.execute 手写 SQL、未挂 ORM metadata，`alembic check`
暂不可用，故以 Inspector 显式校验期望清单。后续接入 ORM 模型后可切回
autogenerate + alembic check。

用法：
    .venv\\Scripts\\python.exe cloud\\tests\\db\\drift_check.py
退出码 0 = 全部通过；1 = 存在缺失项。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, inspect, text

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

EXPECTED_TABLES = [
    "users", "tenants", "tenant_members",
    "plans", "subscriptions", "subscription_events", "payment_records",
    "invitations", "invitation_usages",
    "licenses",
    "events", "events_default", "ingest_dedup", "daily_metrics",
    "quota_daily", "audit_logs", "sys_flags",
]

EXPECTED_INDEXES = {
    "tenants": ["tenants_owner_idx"],
    "subscriptions": ["subscriptions_one_open", "subscriptions_period_end_idx"],
    "subscription_events": ["subscription_events_sub_idx"],
    "invitations": ["invitations_campaign_idx"],
    "licenses": ["licenses_tenant_active_idx"],
    "events": ["events_tenant_ts_idx", "events_metric_ts_idx", "events_ts_brin_idx"],
    "ingest_dedup": ["ingest_dedup_seen_idx"],
    "audit_logs": ["audit_actor_idx", "audit_target_idx", "audit_ts_brin_idx"],
}

# (表, 列) -> CHECK 约束里必须出现的取值集合片段（SQL 文本包含即算通过）
EXPECTED_CHECKS = {
    ("users", "status"): ("active", "suspended", "deleted"),
    ("subscriptions", "status"): ("trial", "active", "past_due", "canceled", "expired"),
    ("subscriptions", "provider"): ("none", "paddle", "stripe"),
    ("payment_records", "type"): ("payment", "refund", "chargeback"),
    ("events", "category"): ("lifecycle", "consumption", "production", "outcome", "quality"),
}

EXPECTED_FUNCTIONS = ["set_updated_at", "create_events_partition"]
EXPECTED_FLAGS = ["billing.provider", "signup.enabled", "grace.days", "telemetry.retention_days"]


def main() -> int:
    url = os.environ.get("DATABASE_URL")
    if not url:
        print("[FAIL] 缺少 DATABASE_URL（cloud/.env）")
        return 1
    engine = create_engine(url)
    problems: list[str] = []

    with engine.connect() as conn:
        insp = inspect(conn)

        tables = set(insp.get_table_names())
        for t in EXPECTED_TABLES:
            if t not in tables:
                problems.append(f"缺表: {t}")

        for table, indexes in EXPECTED_INDEXES.items():
            if table not in tables:
                continue
            actual = {ix["name"] for ix in insp.get_indexes(table)}
            for ix in indexes:
                if ix not in actual:
                    problems.append(f"缺索引: {table}.{ix}")

        # 唯一约束：subscription_events(provider, provider_event_id)
        if "subscription_events" in tables:
            uk = insp.get_unique_constraints("subscription_events")
            cols = {tuple(sorted(c["column_names"])) for c in uk}
            if ("provider", "provider_event_id") not in cols:
                problems.append("缺唯一约束: subscription_events(provider, provider_event_id)")

        # CHECK 约束抽查
        for (table, column), needles in EXPECTED_CHECKS.items():
            if table not in tables:
                continue
            # 表名来自脚本内常量，无外部输入；避免 text() 对 ::regclass 的绑定解析歧义
            rows = conn.execute(
                text(
                    f"SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                    f"WHERE conrelid = '{table}'::regclass AND contype = 'c'"
                )
            ).fetchall()
            defs = " ".join(r[0] for r in rows).lower()
            for needle in needles:
                if needle.lower() not in defs:
                    problems.append(f"CHECK 缺取值: {table}.{column} -> {needle}")

        # 函数
        fns = {
            r[0]
            for r in conn.execute(text("SELECT proname FROM pg_proc WHERE pronamespace = 'public'::regnamespace")).fetchall()
        }
        for fn in EXPECTED_FUNCTIONS:
            if fn not in fns:
                problems.append(f"缺函数: {fn}")

        # 分区布局：events 必须是分区表且带 default 分区
        parts = {
            r[0]
            for r in conn.execute(
                text(
                    "SELECT inhrelid::regclass::text FROM pg_inherits "
                    "WHERE inhparent = 'events'::regclass"
                )
            ).fetchall()
        }
        if "events_default" not in parts:
            problems.append("events 缺少 default 分区")
        parent = conn.execute(
            text("SELECT relkind FROM pg_class WHERE oid = 'events'::regclass")
        ).scalar()
        if parent != "p":
            problems.append(f"events 应为分区表(relkind=p)，实际={parent}")

        # 种子开关
        flags = {
            r[0]
            for r in conn.execute(text("SELECT key FROM sys_flags")).fetchall()
        } if "sys_flags" in tables else set()
        for k in EXPECTED_FLAGS:
            if k not in flags:
                problems.append(f"sys_flags 缺种子: {k}")

        # 版本链
        try:
            head = conn.execute(text("SELECT version_num FROM alembic_version")).fetchall()
            print(f"[info] alembic_version = {[r[0] for r in head]}")
        except Exception as e:  # noqa: BLE001
            problems.append(f"alembic_version 不可读: {e}")

    if problems:
        print(f"[FAIL] 漂移 {len(problems)} 项：")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"[PASS] schema v1 漂移检测通过：{len(EXPECTED_TABLES)} 表 / "
          f"{sum(len(v) for v in EXPECTED_INDEXES.values())} 索引 / "
          f"{len(EXPECTED_CHECKS)} CHECK 组 / {len(EXPECTED_FUNCTIONS)} 函数 / {len(EXPECTED_FLAGS)} 开关")
    return 0


if __name__ == "__main__":
    sys.exit(main())
