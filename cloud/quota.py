"""额度账本（``quota_daily``）：计费准。

约定：
- ``plans.quotas`` 的 key 与上报事件 ``events.metric`` **同名**（如 ``serp.call``）；
- 消耗类事件入账 = ``INSERT ... ON CONFLICT (tenant_id, day, metric) DO UPDATE SET used = quota_daily.used + EXCLUDED.used``；
- 额度判定只读这张账本（不扫 ``events``）；快照 = limit（plans）- 当日累计 used。
"""
from __future__ import annotations

import json
import uuid
from datetime import date

from cloud.db import execute, fetchall, fetchone
from cloud.flags import get_flag

# 达阈值告警事件（§3.3）：category=quality，metric=quota.warning，不参与额度扣减
WARNING_EVENT_SQL = """
WITH ins AS (
  INSERT INTO ingest_dedup(event_id, tenant_id) VALUES (%(event_id)s::uuid, %(tenant_id)s::uuid)
  ON CONFLICT (event_id) DO NOTHING
  RETURNING event_id
)
INSERT INTO events(event_id, tenant_id, instance_fp, ts, category, metric, value, meta)
SELECT %(event_id)s::uuid, %(tenant_id)s::uuid, 'quota-watch', now(),
       'quality', 'quota.warning', 1, CAST(%(meta)s AS jsonb)
WHERE EXISTS (SELECT 1 FROM ins)
"""

UPSERT_DAILY = """
INSERT INTO quota_daily(tenant_id, day, metric, used)
VALUES (%(tenant_id)s, %(day)s::date, %(metric)s, %(value)s)
ON CONFLICT (tenant_id, day, metric)
DO UPDATE SET used = quota_daily.used + EXCLUDED.used
"""


def record(conn, *, tenant_id: str, metric: str, value: float, day: date | None = None) -> None:
    """把一次消耗入账（同事务提交由调用方控制）。"""
    execute(
        conn,
        UPSERT_DAILY,
        {"tenant_id": str(tenant_id), "day": (day or date.today()).isoformat(),
         "metric": metric, "value": value},
    )


def _today() -> date:
    return date.today()


def snapshot(conn, tenant_id: str) -> dict[str, dict]:
    """返回 {metric: {limit, used, left}}；limit=None 表示不限。"""
    plan = fetchone(
        conn,
        """SELECT p.quotas FROM subscriptions s JOIN plans p ON p.id = s.plan_id
           WHERE s.tenant_id = %(tid)s
             AND s.status IN ('trial','active','past_due')
           ORDER BY s.created_at DESC LIMIT 1""",
        {"tid": str(tenant_id)},
    )
    quotas: dict = (plan or {}).get("quotas") or {}
    used = {
        r["metric"]: r["used"]
        for r in fetchall(
            conn,
            "SELECT metric, used FROM quota_daily WHERE tenant_id=%(tid)s AND day=%(d)s",
            {"tid": str(tenant_id), "d": _today().isoformat()},
        )
    }
    out: dict[str, dict] = {}
    for metric, raw_limit in quotas.items():
        u = int(used.get(metric, 0))
        # -1 = 不限量：对外输出 null（契约 QuotaItem.limit/left nullable）
        limit = None if int(raw_limit) < 0 else int(raw_limit)
        out[metric] = {
            "limit": limit,
            "used": u,
            "left": (limit - u) if limit is not None else None,
        }
    return out


def exhausted(conn, tenant_id: str) -> list[str]:
    """已用尽的 metric 列表（left <= 0，限额外不再拦截历史补报）。"""
    return [m for m, q in snapshot(conn, tenant_id).items() if q["left"] is not None and q["left"] <= 0]


def warn_ratio(conn) -> float:
    """告警阈值（sys_flags ``quota.warn_ratio``，默认 0.8）。"""
    raw = get_flag(conn, "quota.warn_ratio", "0.8")
    try:
        ratio = float(raw)
    except (TypeError, ValueError):
        return 0.8
    return ratio if 0 < ratio <= 1 else 0.8


def notify_thresholds(
    conn,
    *,
    tenant_id: str,
    metrics: set[str],
    day: date | None = None,
) -> list[dict]:
    """§3.3 额度预警：达阈（used/limit >= 阈值）写一条 ``quota.warning`` 事件。

- 同日同 metric **只发一次**（event_id 由 tenant|day|metric 派生 + ingest_dedup 兜底）；
- category=quality，不参与额度扣减；
- limit=None（不限量）不告警；limit=0 视为不可用不告警。
    返回本次新写入的告警明细（用于 ingest 响应回显）。
    """
    day = day or _today()
    snap = snapshot(conn, tenant_id)
    threshold = warn_ratio(conn)
    warnings: list[dict] = []
    for metric in sorted(metrics):
        q = snap.get(metric)
        if not q or q["limit"] in (None, 0):
            continue
        limit, used = int(q["limit"]), int(q["used"])
        if used < limit * threshold:
            continue
        eid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"quota-warning|{tenant_id}|{day.isoformat()}|{metric}"))
        meta = json.dumps({"metric": metric, "limit": limit, "used": used, "ratio": threshold},
                          ensure_ascii=False)
        cur = conn.execute(
            WARNING_EVENT_SQL,
            {"event_id": eid, "tenant_id": str(tenant_id), "meta": meta},
        )
        if cur.rowcount:  # 幂等：仅新插入时回报
            warnings.append({"metric": metric, "limit": limit, "used": used})
    return warnings
