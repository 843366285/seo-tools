"""P0-5 支付服务商 webhook 入口：幂等登记 + 状态机路由。

- 同一 (provider, provider_event_id) 重放只入一条 subscription_events，不触发二次转移；
- provider_sub_id 无法定位订阅时抛 UnknownSubscription（调用方落死信/日志，P1）；
- 事务由调用方控制：本函数所有写入在同一连接上，成功路径由调用方 commit。
"""
from __future__ import annotations

from psycopg.types.json import Jsonb

from cloud.billing import state_machine

SUPPORTED_EVENTS = {
    "invoice.paid",
    "payment_failed",
    "retry_succeeded",
    "subscription.canceled",
    "refund",
}


class UnknownSubscription(Exception):
    """payload 中 provider_sub_id 找不到对应订阅。"""


def handle_webhook(conn, *, provider: str, provider_event_id: str,
                   event_type: str, payload: dict) -> dict:
    if provider not in ("paddle", "stripe"):
        raise ValueError(f"不支持的 provider: {provider}")
    if event_type not in SUPPORTED_EVENTS:
        raise ValueError(f"不支持的事件类型: {event_type}")

    row = conn.execute(
        "SELECT id FROM subscriptions WHERE provider_sub_id = %(sid)s",
        {"sid": payload.get("subscription_id")},
    ).fetchone()
    if row is None:
        raise UnknownSubscription(payload.get("subscription_id"))
    sub_id = str(row[0])

    # 1) webhook 幂等登记（重放拦截点）
    cur = conn.execute(
        """INSERT INTO subscription_events(subscription_id, provider, provider_event_id, type, payload)
           VALUES (%(sub)s, %(provider)s, %(eid)s, %(type)s, %(payload)s::jsonb)
           ON CONFLICT (provider, provider_event_id) DO NOTHING""",
        {
            "sub": sub_id,
            "provider": provider,
            "eid": provider_event_id,
            "type": event_type,
            "payload": Jsonb(payload),
        },
    )
    if cur.rowcount == 0:
        return {"duplicate": True, "handled": False}

    # 2) 状态机
    if event_type == "invoice.paid":
        ps, pe = payload.get("period_start"), payload.get("period_end")
        if not ps or not pe:
            # 服务商未带周期：按当前 period_end + plans.interval 滚动（§4.3）
            ps, pe = state_machine.roll_period(conn, sub_id)
        result = state_machine.mark_paid(
            conn,
            subscription_id=sub_id,
            amount_cents=int(payload.get("amount_cents") or 0),
            currency=payload.get("currency", "USD"),
            period_start=ps,
            period_end=pe,
            provider=provider,
            provider_ref=payload.get("provider_ref"),
            payload=payload,
            actor_label="webhook",
        )
        from .events import emit as emit_event

        tid = conn.execute("SELECT tenant_id FROM subscriptions WHERE id=%s", (sub_id,)).fetchone()[0]
        emit_event(conn, tenant_id=str(tid), metric="subscription.renewed",
                   meta={"provider": provider, "period_end": str(pe)},
                   idempotency_key=f"{provider}:{provider_event_id}")
    elif event_type == "payment_failed":
        result = state_machine.mark_payment_failed(
            conn, subscription_id=sub_id, provider=provider,
            provider_ref=payload.get("provider_ref"), payload=payload,
        )
    elif event_type == "refund":
        from .service import record_refund

        result = record_refund(
            conn,
            subscription_id=sub_id,
            provider=provider,
            amount_cents=int(payload.get("amount_cents") or 0),
            currency=payload.get("currency", "USD"),
            provider_ref=payload.get("provider_ref"),
            reason=payload.get("reason", ""),
            payload=payload,
        )
    elif event_type == "retry_succeeded":
        result = state_machine.mark_retry_succeeded(
            conn, subscription_id=sub_id, provider=provider,
            amount_cents=int(payload.get("amount_cents", 0)),
            provider_ref=payload.get("provider_ref"),
            period_end=payload.get("period_end"), payload=payload,
        )
    else:  # subscription.canceled
        result = state_machine.cancel(
            conn, subscription_id=sub_id, reason=payload.get("reason", ""),
        )
    return {"duplicate": False, "handled": True, "result": result}
