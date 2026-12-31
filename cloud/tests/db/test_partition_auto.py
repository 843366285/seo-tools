"""P0-3 验证：跨月落分区 / default 兜底 / 归档导出校验 / dedup 清理。

真实跑 scripts/partition_maintenance.py（子进程），数据用随机 tenant/event id，
结束自清理，可重复运行。

前置：PG 已启动、cloud_dev 已迁移（alembic upgrade head）。
用法：
    .venv\\Scripts\\python.exe cloud\\tests\\db\\test_partition_auto.py
"""
from __future__ import annotations

import gzip
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from cloud.db import connect as db_connect  # noqa: E402

PY = ROOT / ".venv" / "Scripts" / "python.exe"
SCRIPT = ROOT / "cloud" / "scripts" / "partition_maintenance.py"

HIST_MONTH = "2025-10"                       # 必被归档的历史月
HIST_PART = f"events_{HIST_MONTH.replace('-', '_')}"
HIST_TS = "2025-10-15T09:00:00+00"
NOW_TS = "2026-12-28T09:00:00+00"            # 当月（未建分区 → default）


def main() -> int:
    ok = True
    tenant_id = str(uuid.uuid4())
    now_event = uuid.uuid4()
    old_dedup_event = uuid.uuid4()

    conn = db_connect(migrator=True, autocommit=True)
    try:
        # 0) 前置清理上次运行的残留（可能以挂载分区或独立表形态存在）
        attached = conn.execute(
            """SELECT count(*) FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
               WHERE i.inhparent = 'events'::regclass AND c.relname = %s""",
            (HIST_PART,),
        ).fetchone()[0]
        if attached:
            conn.execute(f"ALTER TABLE events DETACH PARTITION {HIST_PART}")
        conn.execute(f"DROP TABLE IF EXISTS {HIST_PART}")

        # 1) 建历史月分区并写入
        conn.execute("SELECT create_events_partition(%s::date)", (f"{HIST_MONTH}-01",))
        for _ in range(3):
            conn.execute(
                """INSERT INTO events(event_id, tenant_id, instance_fp, ts, category, metric, value, meta)
                   VALUES (gen_random_uuid(), %s, 'p0-3-test', %s, 'quality', 'smoke', 1, '{}')""",
                (tenant_id, HIST_TS),
            )
        conn.execute(
            """INSERT INTO events(event_id, tenant_id, instance_fp, ts, category, metric, value, meta)
               VALUES (%s, %s, 'p0-3-test', %s, 'quality', 'smoke_now', 1, '{}')""",
            (now_event, tenant_id, NOW_TS),
        )
        landed = conn.execute(
            "SELECT tableoid::regclass::text FROM events WHERE ts = %s AND tenant_id = %s LIMIT 1",
            (HIST_TS, tenant_id),
        ).fetchone()[0]
        if landed == HIST_PART:
            print(f"[PASS] 跨月事件落入 {landed}")
        else:
            ok = False
            print(f"[FAIL] 跨月事件落点异常: {landed}")

        landed_now = conn.execute(
            "SELECT tableoid::regclass::text FROM events WHERE event_id = %s",
            (now_event,),
        ).fetchone()[0]
        if landed_now == "events_default":
            print("[PASS] 未建月份分区的当月事件落 events_default")
        else:
            print(f"[INFO] 当月事件落在 {landed_now}（已有该月分区，非本次问题）")

        # 2) 旧 dedup 行（200 天前，必被清理）
        conn.execute(
            """INSERT INTO ingest_dedup(event_id, tenant_id, first_seen_at)
               VALUES (%s, %s, now() - interval '200 days')""",
            (old_dedup_event, tenant_id),
        )

        # 3) 跑维护脚本：归档 + 清 dedup
        with tempfile.TemporaryDirectory() as tmp:
            r = subprocess.run(
                [str(PY), str(SCRIPT), "--retention-days", "60", "--archive-dir", tmp],
                capture_output=True, text=True,
            )
            if r.returncode != 0:
                ok = False
                print(f"[FAIL] 脚本退出码 {r.returncode}\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")
            else:
                gz = Path(tmp) / f"{HIST_PART}.csv.gz"
                if not gz.exists():
                    ok = False
                    print(f"[FAIL] 归档文件不存在: {gz}")
                else:
                    with gzip.open(gz, "rt", encoding="utf-8") as f:
                        rows = sum(1 for _ in f) - 1
                    if rows == 3:
                        print(f"[PASS] 归档文件 {gz.name} 生成且行数校验一致（3 行）")
                    else:
                        ok = False
                        print(f"[FAIL] 归档行数 {rows} != 3")

            parts = [
                r_[0]
                for r_ in conn.execute(
                    """SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
                       WHERE i.inhparent = 'events'::regclass"""
                ).fetchall()
            ]
            if HIST_PART not in parts:
                print("[PASS] 归档后旧分区已 DETACH + DROP")
            else:
                ok = False
                print("[FAIL] 旧分区仍挂在 events 下")

        leftover = conn.execute(
            "SELECT count(*) FROM ingest_dedup WHERE event_id = %s", (old_dedup_event,)
        ).fetchone()[0]
        if leftover == 0:
            print("[PASS] 超保留期 dedup 行已清理")
        else:
            ok = False
            print("[FAIL] dedup 旧行未清理")

    finally:
        conn.execute("DELETE FROM events WHERE event_id = %s", (now_event,))
        conn.execute("DELETE FROM ingest_dedup WHERE event_id = %s", (old_dedup_event,))
        conn.close()

    print("=== P0-3 分区验证 " + ("全部通过 ===" if ok else "存在失败 ==="))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
