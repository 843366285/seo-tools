"""事件上报（``/v1/ingest`` 的服务层）：幂等写入 + 消耗类入账。

幂等 SQL 与工单 §2.5 / ``sql/05_events.sql`` 一致：先抢 ``ingest_dedup``，抢到才写 events。
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

from psycopg.rows import dict_row

from cloud.quota import notify_thresholds, record as quota_record

# 与 tests/db/test_idempotent_ingest.py 保持同一份 SQL
IDEMPOTENT_INSERT = """
WITH ins AS (
  INSERT INTO ingest_dedup(event_id, tenant_id) VALUES (%(event_id)s::uuid, %(tenant_id)s::uuid)
  ON CONFLICT (event_id) DO NOTHING
  RETURNING event_id
)
INSERT INTO events(event_id, tenant_id, instance_fp, ts, category, metric, value, meta)
SELECT %(event_id)s::uuid, %(tenant_id)s::uuid, %(instance_fp)s,
       COALESCE(%(ts)s::timestamptz, now()), %(category)s, %(metric)s, %(value)s,
       CAST(%(meta)s AS jsonb)
WHERE EXISTS (SELECT 1 FROM ins)
"""

VALID_CATEGORIES = {"lifecycle", "consumption", "production", "outcome", "quality"}
MAX_BATCH = 500


class IngestError(Exception):
    def __init__(self, message: str, http_status: int = 400):
        super().__init__(message)
        self.message = message
        self.http_status = http_status


def ingest_batch(conn, *, tenant_id: str, instance_fp: str, events: list[dict]) -> dict:
    """同事务内逐条幂等写入；返回 {accepted, duplicates, rejected}。"""
    if not instance_fp:
        raise IngestError("instance_fp 必填")
    if not isinstance(events, list) or not events:
        raise IngestError("events 必须是非空数组")
    if len(events) > MAX_BATCH:
        raise IngestError(f"单次最多 {MAX_BATCH} 条", 413)

    accepted = duplicates = 0
    rejected: list[dict] = []
    consumed: set[str] = set()

    with conn.cursor(row_factory=dict_row) as cur:
        for ev in events:
            eid = str(ev.get("event_id") or "")
            try:
                uuid.UUID(eid)
            except (ValueError, AttributeError):
                rejected.append({"event_id": eid, "reason": "invalid event_id"})
                continue
            category = ev.get("category")
            if category not in VALID_CATEGORIES:
                rejected.append({"event_id": eid, "reason": f"invalid category: {category}"})
                continue
            metric = str(ev.get("metric") or "").strip()
            if not metric:
                rejected.append({"event_id": eid, "reason": "metric 必填"})
                continue
            value = float(ev.get("value", 1))
            ts = ev.get("ts") or datetime.now(timezone.utc).isoformat()
            params = {
                "event_id": eid,
                "tenant_id": str(tenant_id),
                "instance_fp": str(instance_fp),
                "ts": ts,
                "category": category,
                "metric": metric,
                "value": value,
                "meta": json.dumps(ev.get("meta") or {}, ensure_ascii=False),
            }
            cur.execute(IDEMPOTENT_INSERT, params)
            if cur.rowcount == 1:
                accepted += 1
                if category == "consumption":
                    quota_record(conn, tenant_id=str(tenant_id), metric=metric, value=value)
                    consumed.add(metric)
            else:
                duplicates += 1

    # §3.3 额度预警：本批新入账的消耗类指标达阈时写 quota.warning（同日同 metric 幂等）
    warnings = notify_thresholds(conn, tenant_id=tenant_id, metrics=consumed) if consumed else []
    return {"accepted": accepted, "duplicates": duplicates, "rejected": rejected,
            "warnings": warnings}
