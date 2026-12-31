"""计费服务层（§4.6/§4.7）：退款登记、纯手动模式激活与延期。

- ``record_refund``：webhook 退款事件落 ``payment_records(type='refund')``，
  不自动改动订阅状态（是否回收由运营人工判断）；
- ``activate_manual`` / ``extend_manual``：``billing.provider=off`` 时后台手工
  开户/续期全流程，底层复用状态机与 License 顺延逻辑。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from psycopg.types.json import Jsonb

from cloud.billing import state_machine
from cloud.db import fetchone

REFUND_REF_PREFIX = "refund"


class BillingError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def record_refund(conn, *, subscription_id: str, provider: str, amount_cents: int,
                  currency: str = "USD", provider_ref: str | None = None,
                  reason: str = "", payload: dict | None = None,
                  actor_label: str = "system") -> dict:
    if amount_cents < 0:
        raise BillingError("invalid_amount", "退款金额不能为负")
    ref = provider_ref or f"{REFUND_REF_PREFIX}:{provider}:{uuid.uuid4().hex}"
    cur = conn.execute(
        """INSERT INTO payment_records(tenant_id, subscription_id, provider, type,
                                       amount_cents, currency, status, provider_ref, payload)
           SELECT s.tenant_id, s.id, %(provider)s, 'refund',
                  %(amount)s, %(currency)s, 'succeeded', %(ref)s,
                  COALESCE(%(payload)s::jsonb, '{}'::jsonb)
           FROM subscriptions s WHERE s.id=%(sub)s
           ON CONFLICT (provider, provider_ref) DO NOTHING""",
        {"provider": provider, "amount": int(amount_cents), "currency": currency,
         "ref": ref, "payload": Jsonb(payload) if payload is not None else None,
         "sub": str(subscription_id)},
    )
    first = cur.rowcount == 1
    conn.execute(
        """INSERT INTO audit_logs(actor_label, action, target_type, target_id, detail, result)
           VALUES (%(al)s, 'payment.refund', 'subscription', %(sid)s,
                   COALESCE(%(d)s::jsonb, '{}'::jsonb), 'ok')""",
        {"al": actor_label, "sid": str(subscription_id),
         "d": Jsonb({"provider": provider, "amount_cents": int(amount_cents),
                     "refund_ref": ref, "duplicate": not first})},
    )
    return {"duplicate": not first, "refund_ref": ref, "amount_cents": int(amount_cents)}


def _plan(conn, code: str) -> dict:
    p = fetchone(conn, "SELECT id, interval FROM plans WHERE code=%(c)s AND active", {"c": code})
    if p is None:
        raise BillingError("plan_not_found", f"方案 {code} 不存在或未启用")
    return p


def activate_manual(conn, *, tenant_id: str, plan_code: str = "pro", days: int = 30,
                    actor_label: str = "system", note: str = "") -> dict:
    """纯手动模式：无开放订阅则建 active 订阅并收款激活；有则直接续上。"""
    from cloud.subscriptions import get_open

    sub = get_open(conn, tenant_id)
    if sub is None:
        plan = _plan(conn, plan_code)
        now = datetime.now(timezone.utc)
        end = now + timedelta(days=int(days))
        cur = conn.execute(
            """INSERT INTO subscriptions(tenant_id, plan_id, status, auto_renew,
                                         period_start, period_end, provider, last_invoice_status)
               VALUES (%(t)s::uuid, %(p)s::uuid, 'active', false, %(ps)s, %(pe)s,
                       'manual', 'paid') RETURNING id""",
            {"t": str(tenant_id), "p": str(plan["id"]), "ps": now.isoformat(), "pe": end.isoformat()},
        )
        sub_id = str(cur.fetchone()[0])
    else:
        sub_id = str(sub["id"])
    ps, pe = state_machine.roll_period(conn, sub_id)
    result = state_machine.mark_paid(
        conn, subscription_id=sub_id, amount_cents=0,
        period_start=ps, period_end=pe, provider="manual",
        provider_ref=f"manual:{sub_id}:{datetime.now(timezone.utc):%Y%m%d%H%M%S}",
        payload={"note": note, "mode": "manual"}, actor_label=actor_label,
    )
    return {"subscription_id": sub_id, **result}


def extend_manual(conn, *, subscription_id: str, days: int = 30,
                  actor_label: str = "system") -> dict:
    """纯手动模式：按当前周期末端再延 N 天（补齐 grace 场景）。"""
    row = fetchone(conn, "SELECT period_end FROM subscriptions WHERE id=%(s)s",
                   {"s": str(subscription_id)})
    if row is None:
        raise BillingError("not_found", "订阅不存在", 404)
    base = row["period_end"]
    new_end = base + timedelta(days=int(days))
    result = state_machine.mark_paid(
        conn, subscription_id=subscription_id, amount_cents=0,
        period_start=base.isoformat(), period_end=new_end.isoformat(),
        provider="manual",
        provider_ref=f"manual-extend:{subscription_id}:{new_end:%Y%m%d}",
        payload={"days": int(days)}, actor_label=actor_label,
    )
    return result
