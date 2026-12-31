"""计费事件写入：所有计费相关 events 统一从这里落（幂等）。"""
from __future__ import annotations

import uuid

from cloud.ingest import ingest_batch


def emit(conn, *, tenant_id: str, metric: str, meta: dict,
         idempotency_key: str | None = None) -> bool:
    """写一条 lifecycle 计费事件；返回是否首次写入。

    ``idempotency_key``（如 provider:event_id）相同时只写一次，重复投递天然去重。
    """
    eid = str(uuid.uuid5(
        uuid.NAMESPACE_URL,
        f"billing-event|{idempotency_key}|{tenant_id}|{metric}" if idempotency_key
        else f"billing-event|{tenant_id}|{metric}",
    ))
    report = ingest_batch(
        conn,
        tenant_id=str(tenant_id),
        instance_fp="billing",
        events=[{"event_id": eid, "category": "lifecycle", "metric": metric,
                 "value": 1, "meta": {**meta, "key": idempotency_key} if idempotency_key else meta}],
    )
    return report["accepted"] > 0
