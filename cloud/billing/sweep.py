"""Dunning / 自动续费编排（§4.3/§4.4）。

链路：服务商在 period_end 前后发起 merchant-initiated 扣款 → ``invoice.paid``
webhook 由状态机滚动周期并上报 ``subscription.renewed``。若漏收，由本模块兜底：

- ``overdue_active``：``active`` 且 ``period_end`` 已过 → 首次转 ``past_due`` 并设宽限；
- ``past_grace``：``past_due`` 且 ``grace_until`` 已过 → ``canceled``；
- 重试节奏（下次尝试日）来自 ``sys_flags dunning.retry_days``（默认 "1,3,7"），
  仅用于报告；实际扣款重试由服务商执行，平台只负责状态与通知事件。

所有转移仍走 ``state_machine``（唯一合法入口），本模块不直接改 status。
"""
from __future__ import annotations

from cloud.billing import state_machine
from cloud.billing.events import emit
from cloud.db import fetchall
from cloud.flags import get_flag

OPEN = ("trial", "active", "past_due")


def retry_schedule(conn) -> list[int]:
    raw = str(get_flag(conn, "dunning.retry_days", "1,3,7"))
    try:
        days = [int(x) for x in raw.split(",") if x.strip()]
    except ValueError:
        days = [1, 3, 7]
    return [d for d in days if d > 0] or [1, 3, 7]


def overdue_active(conn) -> list[dict]:
    """已到期待扣款但仍是 active 的订阅（漏收信号）。"""
    return fetchall(
        conn,
        """SELECT s.id::text AS id, s.tenant_id::text AS tenant_id, s.period_end,
                  p.interval
           FROM subscriptions s JOIN plans p ON p.id = s.plan_id
           WHERE s.status='active' AND s.auto_renew AND s.period_end < now()""",
    )


def past_grace(conn) -> list[dict]:
    """宽限期已过、待终止的 past_due 订阅。"""
    return fetchall(
        conn,
        """SELECT s.id::text AS id, s.tenant_id::text AS tenant_id, s.grace_until
           FROM subscriptions s WHERE s.status='past_due' AND s.grace_until < now()""",
    )


def due_soon(conn, days: int) -> list[dict]:
    """即将到期（用于提前提醒），不产生任何状态变更。"""
    return fetchall(
        conn,
        """SELECT s.id::text AS id, s.tenant_id::text AS tenant_id, s.period_end
           FROM subscriptions s
           WHERE s.status IN ('active','trial') AND s.period_end
                 BETWEEN now() AND now() + make_interval(days => %(d)s)
           ORDER BY s.period_end""",
        {"d": int(days)},
    )


def _provider(conn) -> str:
    v = str(get_flag(conn, "billing.provider", "off")).lower()
    return v if v in ("paddle", "stripe") else "manual"


def run_dunning(conn, *, dry_run: bool = False) -> dict:
    """执行一轮 Dunning：逾期未扣 → past_due（宽限）；宽限耗尽 → canceled。"""
    report = {"dry_run": dry_run, "started": [], "canceled": [], "schedule": retry_schedule(conn)}
    provider = _provider(conn)
    for sub in overdue_active(conn):
        if not dry_run:
            state_machine.mark_payment_failed(
                conn, subscription_id=sub["id"], provider=provider,
                provider_ref=f"dunning:{sub['id']}:{sub['period_end']:%Y%m%d}",
                payload={"source": "renewal_sweep"}, actor_label="dunning",
            )
            emit(conn, tenant_id=sub["tenant_id"], metric="subscription.dunning_started",
                 meta={"subscription_id": sub["id"]}, idempotency_key=f"dunning-start:{sub['id']}")
        report["started"].append(sub["id"])
    for sub in past_grace(conn):
        if not dry_run:
            state_machine.cancel(conn, subscription_id=sub["id"],
                                 reason="dunning: grace period expired")
            emit(conn, tenant_id=sub["tenant_id"], metric="subscription.dunning_canceled",
                 meta={"subscription_id": sub["id"]}, idempotency_key=f"dunning-cancel:{sub['id']}")
        report["canceled"].append(sub["id"])
    return report


def reconcile(conn) -> dict:
    """对账兜底（§4.5）：找出「已收款但状态未激活」与「逾期未扣」的不一致清单。"""
    inconsistent = fetchall(
        conn,
        """SELECT s.id::text AS id, s.status, e.provider_event_id
           FROM subscription_events e JOIN subscriptions s ON s.id = e.subscription_id
           WHERE e.type='invoice.paid' AND s.status <> 'active'
           GROUP BY s.id, s.status, e.provider_event_id""",
    )
    missing = fetchall(
        conn,
        """SELECT pr.id::text AS payment_id, pr.provider, pr.subscription_id::text AS sid
           FROM payment_records pr
           WHERE pr.status='succeeded' AND pr.provider IN ('paddle','stripe')
             AND NOT EXISTS (SELECT 1 FROM subscription_events e
                             WHERE e.provider=pr.provider AND e.provider_event_id=pr.provider_ref)""",
    )
    return {"inconsistent_paid": inconsistent, "payments_without_webhook": missing,
            "overdue": [s["id"] for s in overdue_active(conn)]}
