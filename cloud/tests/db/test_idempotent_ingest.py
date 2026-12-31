"""P0 工单 DoD 2/3 冒烟：幂等写入与分区兜底。

- 同一 event_id 并发重放 100 次 → events 仅 1 行、ingest_dedup 仅 1 行
- 未建月份分区时，事件落入 events_default 且不丢

用法（先启动 PG 与迁移）：
    .venv\\Scripts\\python.exe cloud\\tests\\db\\test_idempotent_ingest.py
幂等写入 SQL 与工单 05_events.sql 一致，由服务端 ingest 服务复用（P0-5）。
"""
from __future__ import annotations

import os
import sys
import threading
import uuid
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

# 工单 §2.5 幂等写入：先抢 dedup，抢到才写 events
IDEMPOTENT_INSERT = text(
    """
    WITH ins AS (
      INSERT INTO ingest_dedup(event_id, tenant_id) VALUES (:event_id, :tenant_id)
      ON CONFLICT (event_id) DO NOTHING
      RETURNING event_id
    )
    INSERT INTO events(event_id, tenant_id, instance_fp, ts, category, metric, value, meta)
    SELECT :event_id, :tenant_id, :instance_fp, :ts, :category, :metric, :value, CAST(:meta AS jsonb)
    WHERE EXISTS (SELECT 1 FROM ins)
    """
)

WORKERS = 100
# 本机 PG 默认 max_connections=100，限制同时在线写入的连接数，避免打满连接上限
MAX_CONCURRENT_CONN = 64


def main() -> int:
    url = os.environ.get("DATABASE_URL")
    if not url:
        print("[FAIL] 缺少 DATABASE_URL（cloud/.env）")
        return 1

    event_id = uuid.uuid4()
    tenant_id = uuid.uuid4()

    engine = create_engine(url, poolclass=NullPool)
    errors: list[str] = []
    sem = threading.Semaphore(MAX_CONCURRENT_CONN)

    def worker() -> None:
        try:
            with sem:
                with engine.connect() as conn:
                    with conn.begin():
                        conn.execute(
                        IDEMPOTENT_INSERT,
                        {
                            "event_id": event_id,
                            "tenant_id": tenant_id,
                            "instance_fp": "smoke",
                            "ts": "2026-12-28T03:00:00+08",
                            "category": "consumption",
                            "metric": "serp_calls",
                            "value": 1,
                            "meta": "{}",
                        },
                    )
        except Exception as e:  # noqa: BLE001
            errors.append(str(e))

    threads = [threading.Thread(target=worker) for _ in range(WORKERS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    ok = True
    if errors:
        ok = False
        print(f"[FAIL] {len(errors)} 个并发写入报错，示例：{errors[0]}")

    with engine.connect() as conn:
        ev = conn.execute(
            text("SELECT count(*) FROM events WHERE event_id = :e"), {"e": event_id}
        ).scalar()
        dd = conn.execute(
            text("SELECT count(*) FROM ingest_dedup WHERE event_id = :e"), {"e": event_id}
        ).scalar()
        landed = conn.execute(
            text("SELECT tableoid::regclass::text FROM events WHERE event_id = :e"),
            {"e": event_id},
        ).scalar()

    if ev != 1 or dd != 1:
        ok = False
        print(f"[FAIL] 幂等不成立：events={ev} 行, ingest_dedup={dd} 行（期望各 1）")
    else:
        print(f"[PASS] 并发 {WORKERS} 次重放同一 event_id：events=1 行, ingest_dedup=1 行")

    if landed == "events_default":
        print("[PASS] 未建月份分区，事件落入 events_default（兜底不丢数据）")
    else:
        ok = False
        print(f"[FAIL] 预期落 events_default，实际落 {landed}")

    # 清理本次冒烟数据（可重复运行）
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM events WHERE event_id = :e"), {"e": event_id})
        conn.execute(text("DELETE FROM ingest_dedup WHERE event_id = :e"), {"e": event_id})

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
