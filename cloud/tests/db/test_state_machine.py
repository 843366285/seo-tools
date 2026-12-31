"""P0-5 单测：webhook 幂等 + 订阅状态机 + License 期限不叠加（工单 DoD 6）。

直接调用 cloud.billing（同连接同事务，末尾统一 commit/rollback）。
自建测试数据并清理，可重复运行。

用法：
    .venv\\Scripts\\python.exe cloud\\tests\\db\\test_state_machine.py
"""
from __future__ import annotations

import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from cloud.billing.webhook import handle_webhook          # noqa: E402
from cloud.db import connect as db_connect                # noqa: E402


def main() -> int:
    ok = True
    conn = db_connect()
    plan_id = user_id = tenant_id = sub_id = None
    try:
        # ---- 造数：plan / user / tenant / subscription(trial) / license ----
        plan_id = str(uuid.uuid4())
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        conn.execute(
            "INSERT INTO plans(id, code, name, price_cents) VALUES (%s, %s, 'p0-5-test', 9900)",
            (plan_id, f"p0-5-{uuid.uuid4().hex[:8]}"),
        )
        conn.execute(
            "INSERT INTO users(id, email, name) VALUES (%s, %s, 'p0-5')",
            (user_id, f"p0-5-{uuid.uuid4().hex[:8]}@example.com"),
        )
        conn.execute(
            """INSERT INTO tenants(id, name, slug, owner_user_id)
               VALUES (%s, 'p0-5 tenant', %s, %s)""",
            (tenant_id, f"p0-5-{uuid.uuid4().hex[:8]}", user_id),
        )
        sub_id = str(uuid.uuid4())
        conn.execute(
            """INSERT INTO subscriptions(id, tenant_id, plan_id, status, period_start, period_end,
                                         provider, provider_sub_id)
               VALUES (%s, %s, %s, 'trial', '2026-12-01T00:00:00+00', '2026-12-31T00:00:00+00',
                       'paddle', %s)""",
            (sub_id, tenant_id, plan_id, "sub_p0_5_test"),
        )
        conn.execute(
            """INSERT INTO licenses(id, tenant_id, plan_id, domains, expires_at)
               VALUES (gen_random_uuid(), %s, %s, '[]', '2026-12-31T00:00:00+00')""",
            (tenant_id, plan_id),
        )
        conn.commit()

        def q1(sql, params):
            return conn.execute(sql, params).fetchone()[0]

        # ---- invoice.paid ----
        r1 = handle_webhook(
            conn, provider="paddle", provider_event_id="evt_paid_1", event_type="invoice.paid",
            payload={"subscription_id": "sub_p0_5_test", "amount_cents": 9900, "currency": "USD",
                     "period_start": "2027-01-01T00:00:00+00", "period_end": "2027-01-31T00:00:00+00",
                     "provider_ref": "pay_1"},
        )
        conn.commit()
        checks = [
            ("paid 后状态 active", q1("SELECT status FROM subscriptions WHERE id=%s", (sub_id,)) == "active"),
            ("License 顺延至 2027-01-31",
             q1("SELECT expires_at = '2027-01-31T00:00:00+00'::timestamptz FROM licenses WHERE tenant_id=%s", (tenant_id,))),
            ("支付单据 1 条",
             q1("SELECT count(*) FROM payment_records WHERE subscription_id=%s", (sub_id,)) == 1),
            ("webhook 流水 1 条",
             q1("SELECT count(*) FROM subscription_events WHERE subscription_id=%s", (sub_id,)) == 1),
            ("handled", r1.get("handled") is True),
        ]

        # ---- 同一 webhook 重放 ----
        r2 = handle_webhook(
            conn, provider="paddle", provider_event_id="evt_paid_1", event_type="invoice.paid",
            payload={"subscription_id": "sub_p0_5_test", "amount_cents": 9900, "currency": "USD",
                     "period_start": "2027-01-01T00:00:00+00", "period_end": "2027-01-31T00:00:00+00",
                     "provider_ref": "pay_1"},
        )
        conn.commit()
        checks += [
            ("重放被拦截 duplicate=True", r2.get("duplicate") is True),
            ("重放后 webhook 仍 1 条",
             q1("SELECT count(*) FROM subscription_events WHERE subscription_id=%s", (sub_id,)) == 1),
            ("重放后单据仍 1 条",
             q1("SELECT count(*) FROM payment_records WHERE subscription_id=%s", (sub_id,)) == 1),
            ("重放后 License 不叠加",
             q1("SELECT expires_at = '2027-01-31T00:00:00+00'::timestamptz FROM licenses WHERE tenant_id=%s", (tenant_id,))),
        ]

        # ---- payment_failed → past_due + grace ----
        r3 = handle_webhook(
            conn, provider="paddle", provider_event_id="evt_fail_1", event_type="payment_failed",
            payload={"subscription_id": "sub_p0_5_test", "provider_ref": "pay_f1"},
        )
        conn.commit()
        checks += [
            ("失败后 past_due", q1("SELECT status FROM subscriptions WHERE id=%s", (sub_id,)) == "past_due"),
            ("宽限已设（>now）",
             q1("SELECT grace_until > now() FROM subscriptions WHERE id=%s", (sub_id,)) is True),
            ("grace 返回值", r3["result"]["status"] == "past_due"),
        ]

        # ---- retry_succeeded → active ----
        r4 = handle_webhook(
            conn, provider="paddle", provider_event_id="evt_retry_1", event_type="retry_succeeded",
            payload={"subscription_id": "sub_p0_5_test", "amount_cents": 9900, "provider_ref": "pay_r1"},
        )
        conn.commit()
        checks += [
            ("重试成功回 active", q1("SELECT status FROM subscriptions WHERE id=%s", (sub_id,)) == "active"),
            ("宽限已清",
             q1("SELECT grace_until IS NULL FROM subscriptions WHERE id=%s", (sub_id,)) is True),
        ]

        # ---- 宽限耗尽 → canceled ----
        conn.execute(
            "UPDATE subscriptions SET grace_until = now() - interval '1 day' WHERE id=%s",
            (sub_id,),
        )
        conn.commit()
        r5 = handle_webhook(
            conn, provider="paddle", provider_event_id="evt_fail_2", event_type="payment_failed",
            payload={"subscription_id": "sub_p0_5_test", "provider_ref": "pay_f2"},
        )
        conn.commit()
        checks += [
            ("宽限耗尽转 canceled",
             q1("SELECT status FROM subscriptions WHERE id=%s", (sub_id,)) == "canceled"),
            ("canceled 由状态机返回", r5["result"]["status"] == "canceled"),
            ("audit_logs 有 paid 记录",
             q1("SELECT count(*) FROM audit_logs WHERE action='subscription.paid'", ()) >= 1),
        ]

        for name, passed in checks:
            print(("[PASS] " if passed else "[FAIL] ") + name)
            ok = ok and passed

    finally:
        # 清理（按外键依赖倒序）
        if sub_id:
            conn.execute("DELETE FROM subscription_events WHERE subscription_id=%s", (sub_id,))
            conn.execute("DELETE FROM payment_records WHERE subscription_id=%s", (sub_id,))
        if tenant_id:
            conn.execute("DELETE FROM licenses WHERE tenant_id=%s", (tenant_id,))
        if sub_id:
            conn.execute("DELETE FROM subscriptions WHERE id=%s", (sub_id,))
        if tenant_id:
            # events 无外键，租户删除后即成孤儿；必须显式清理，否则污染后续
            # health_report 的 orphan_events 统计（events 残留 → value != 1）。
            conn.execute("DELETE FROM events WHERE tenant_id=%s", (tenant_id,))
            conn.execute("DELETE FROM daily_metrics WHERE tenant_id=%s", (tenant_id,))
            conn.execute("DELETE FROM quota_daily WHERE tenant_id=%s", (tenant_id,))
            conn.execute("DELETE FROM tenant_members WHERE tenant_id=%s", (tenant_id,))
            conn.execute("DELETE FROM tenants WHERE id=%s", (tenant_id,))
        if plan_id:
            conn.execute("DELETE FROM plans WHERE id=%s", (plan_id,))
        if user_id:
            conn.execute("DELETE FROM users WHERE id=%s", (user_id,))
        conn.execute("DELETE FROM audit_logs WHERE actor_label='system' AND target_type='subscription'")
        conn.commit()
        conn.close()

    print("=== P0-5 状态机验证 " + ("全部通过 ===" if ok else "存在失败 ==="))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
