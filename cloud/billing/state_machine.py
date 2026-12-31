"""订阅状态机（工单 P0-5 / §十一）。

规则：
  - 所有转移只能经本模块落库，并写 audit_logs；禁止外部直接 UPDATE status；
  - payment_records / license 顺延均天然幂等（唯一键 / GREATEST），webhook 重放不叠加；
  - grace.days 来自 sys_flags（flags 读取层）。

时间参数接受 ISO 字符串或 datetime；provider_ref 为 NULL 时（manual）由调用方保证唯一。
"""
from __future__ import annotations

from psycopg.types.json import Jsonb

from cloud import flags


def _audit(conn, *, action: str, target_type: str, target_id: str,
           detail: dict | None = None, actor_label: str = "system", result: str = "ok") -> None:
    conn.execute(
        """INSERT INTO audit_logs(actor_label, action, target_type, target_id, detail, result)
           VALUES (%(actor_label)s, %(action)s, %(target_type)s, %(target_id)s,
                   COALESCE(%(detail)s::jsonb, '{}'::jsonb), %(result)s)""",
        {
            "actor_label": actor_label,
            "action": action,
            "target_type": target_type,
            "target_id": str(target_id),
            "detail": Jsonb(detail) if detail is not None else None,
            "result": result,
        },
    )


def _insert_payment(conn, *, subscription_id, provider, provider_ref, amount_cents,
                    currency, status, payload=None) -> bool:
    """写入支付单据；返回 True=首次写入，False=重复（唯一键拦截）。"""
    cur = conn.execute(
        """INSERT INTO payment_records(tenant_id, subscription_id, provider, type,
                                       amount_cents, currency, status, provider_ref, payload)
           SELECT s.tenant_id, s.id, %(provider)s, 'payment',
                  %(amount)s, %(currency)s, %(status)s, %(ref)s,
                  COALESCE(%(payload)s::jsonb, '{}'::jsonb)
           FROM subscriptions s
           WHERE s.id = %(sub)s
           ON CONFLICT (provider, provider_ref) DO NOTHING""",
        {
            "provider": provider,
            "amount": amount_cents,
            "currency": currency,
            "status": status,
            "ref": provider_ref,
            "payload": Jsonb(payload) if payload is not None else None,
            "sub": str(subscription_id),
        },
    )
    return cur.rowcount == 1


def roll_period(conn, subscription_id: str) -> tuple[str, str]:
    """无显式周期参数时按当前 period_end + plans.interval 滚动出下一周期（ISO 字符串）。"""
    row = conn.execute(
        """SELECT s.period_end, p.interval FROM subscriptions s
           JOIN plans p ON p.id = s.plan_id WHERE s.id=%(sub)s""",
        {"sub": str(subscription_id)},
    ).fetchone()
    base = row[0]
    months = 12 if row[1] == "year" else 1
    year, month = base.year, base.month + months
    if month > 12:
        year, month = year + 1, month - 12
    day = min(base.day, [31, 29 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 28,
                         31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1])
    nxt = base.replace(year=year, month=month, day=day)
    return base.isoformat(), nxt.isoformat()


def mark_paid(conn, *, subscription_id, amount_cents: int, period_start, period_end,
              provider: str, provider_ref: str | None = None, currency: str = "USD",
              payload: dict | None = None, actor_label: str = "system") -> dict:
    """invoice.paid / 手动收款：转 active、顺延周期与 License、登记支付单据。"""
    sid = str(subscription_id)
    ref = provider_ref or f"{provider}:{sid}:paid"

    first = _insert_payment(
        conn, subscription_id=sid, provider=provider, provider_ref=ref,
        amount_cents=amount_cents, currency=currency, status="succeeded", payload=payload,
    )

    conn.execute(
        """UPDATE subscriptions
           SET status = 'active', period_start = %(ps)s, period_end = %(pe)s,
               grace_until = NULL, last_invoice_status = 'paid',
               provider = %(prov)s, updated_at = now()
           WHERE id = %(sub)s""",
        {"ps": period_start, "pe": period_end, "sub": sid, "prov": provider},
    )
    lic = conn.execute(
        """UPDATE licenses
           SET expires_at = GREATEST(expires_at, %(pe)s)
           WHERE tenant_id = (SELECT tenant_id FROM subscriptions WHERE id = %(sub)s)
             AND revoked_at IS NULL AND expires_at < %(pe)s""",
        {"pe": period_end, "sub": sid},
    )
    _audit(
        conn, action="subscription.paid", target_type="subscription", target_id=sid,
        detail={"provider": provider, "amount_cents": amount_cents,
                "period_end": str(period_end), "duplicate": not first},
        actor_label=actor_label,
    )
    return {"duplicate": not first, "licenses_extended": lic.rowcount}


def mark_payment_failed(conn, *, subscription_id, provider: str, provider_ref: str | None = None,
                        payload: dict | None = None, actor_label: str = "system") -> dict:
    """扣款失败：首次→past_due+宽限；宽限已过→canceled。"""
    sid = str(subscription_id)
    ref = provider_ref or f"{provider}:{sid}:failed"
    grace_days = int(flags.get_flag(conn, "grace.days", 7))

    _insert_payment(
        conn, subscription_id=sid, provider=provider, provider_ref=ref,
        amount_cents=0, currency="USD", status="failed", payload=payload,
    )

    row = conn.execute(
        """UPDATE subscriptions
           SET status = CASE
                          WHEN grace_until IS NOT NULL AND grace_until < now() THEN 'canceled'
                          ELSE 'past_due' END,
               grace_until = CASE
                               WHEN grace_until IS NOT NULL AND grace_until < now() THEN grace_until
                               ELSE now() + make_interval(days => %(gd)s) END,
               last_invoice_status = 'failed', updated_at = now()
           WHERE id = %(sub)s
           RETURNING status, grace_until""",
        {"gd": grace_days, "sub": sid},
    ).fetchone()
    _audit(
        conn, action="subscription.payment_failed", target_type="subscription", target_id=sid,
        detail={"provider": provider, "result_status": row[0]}, actor_label=actor_label,
    )
    return {"status": row[0], "grace_until": row[1]}


def mark_retry_succeeded(conn, *, subscription_id, amount_cents: int = 0,
                         provider: str = "stripe", provider_ref: str | None = None,
                         period_end=None, payload: dict | None = None,
                         actor_label: str = "system") -> dict:
    """重试扣款成功：恢复 active、清宽限。"""
    sid = str(subscription_id)
    ref = provider_ref or f"{provider}:{sid}:retry"
    _insert_payment(
        conn, subscription_id=sid, provider=provider, provider_ref=ref,
        amount_cents=amount_cents, currency="USD", status="succeeded", payload=payload,
    )
    sql = """UPDATE subscriptions
             SET status = 'active', grace_until = NULL,
                 last_invoice_status = 'paid', updated_at = now()"""
    params = {"sub": sid}
    if period_end is not None:
        sql += ", period_end = %(pe)s"
        params["pe"] = period_end
    sql += " WHERE id = %(sub)s"
    conn.execute(sql, params)
    _audit(conn, action="subscription.retry_succeeded", target_type="subscription",
           target_id=sid, detail={"provider": provider}, actor_label=actor_label)
    return {"status": "active"}


def cancel(conn, *, subscription_id, reason: str = "", actor_label: str = "system") -> dict:
    """终止订阅（provider webhook 或后台操作）。"""
    sid = str(subscription_id)
    conn.execute(
        """UPDATE subscriptions SET status = 'canceled', auto_renew = false,
               cancel_at_period_end = false, updated_at = now()
           WHERE id = %(sub)s""",
        {"sub": sid},
    )
    _audit(conn, action="subscription.canceled", target_type="subscription", target_id=sid,
           detail={"reason": reason}, actor_label=actor_label)
    return {"status": "canceled"}
