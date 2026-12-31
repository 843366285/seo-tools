"""P0-4 验证：重跑安全聚合 / 与原始 SUM 一致 / outcome T+3 重算收敛。

真实跑 scripts/aggregate_daily.py（子进程，app 账号），自清理，可重复运行。

前置：PG 已启动、cloud_dev 已迁移。
用法：
    .venv\\Scripts\\python.exe cloud\\tests\\db\\test_aggregate_daily.py
"""
from __future__ import annotations

import subprocess
import sys
import uuid
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from cloud.db import connect as db_connect  # noqa: E402

PY = ROOT / ".venv" / "Scripts" / "python.exe"
SCRIPT = ROOT / "cloud" / "scripts" / "aggregate_daily.py"

DAY = date(2026, 12, 20)          # 固定历史日（未建分区 → default 兜底）
DAY_S = DAY.isoformat()


def run_script(*extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(PY), str(SCRIPT), *extra], capture_output=True, text=True
    )


def main() -> int:
    ok = True
    t1, t2 = str(uuid.uuid4()), str(uuid.uuid4())
    events = [
        (t1, "serp_calls", 2),
        (t1, "serp_calls", 3),     # 同 tenant 同 metric → 应合并 sum=5
        (t1, "ai_articles", 1),
        (t2, "serp_calls", 7),
    ]
    ids: list[str] = []

    conn = db_connect()   # app 账号（DML 足够）
    try:
        for tenant, metric, val in events:
            eid = str(uuid.uuid4())
            ids.append(eid)
            conn.execute(
                """INSERT INTO events(event_id, tenant_id, instance_fp, ts, category, metric, value, meta)
                   VALUES (%s, %s, 'p0-4-test', %s, 'consumption', %s, %s, '{}')""",
                (eid, tenant, f"{DAY_S}T08:00:00+00", metric, val),
            )
        conn.commit()

        # 1) 连跑两次自证重跑一致
        r = run_script("--day", DAY_S, "--twice")
        if r.returncode == 0 and "校验通过" in r.stdout and "[FAIL]" not in r.stdout:
            print("[PASS] --twice 重跑一致且校验通过")
        else:
            ok = False
            print(f"[FAIL] --twice 退出码 {r.returncode}\n{r.stdout[-1500:]}\n{r.stderr[-1500:]}")

        # 2) 数值核对
        got = dict(
            conn.execute(
                """SELECT (tenant_id::text, metric), value FROM daily_metrics
                   WHERE day = %s::date""",
                (DAY_S,),
            ).fetchall()
        )
        expect = {(t1, "serp_calls"): 5, (t1, "ai_articles"): 1, (t2, "serp_calls"): 7}
        if got == expect:
            print(f"[PASS] 聚合数值正确：{expect}")
        else:
            ok = False
            print(f"[FAIL] 聚合数值不符\n  期望 {expect}\n  实际 {got}")

        # 3) outcome T+3 重算窗口（目标日前一天也在窗口内）
        r2 = run_script("--day", DAY_S, "--recheck-days", "1")
        if r2.returncode == 0 and "[FAIL]" not in r2.stdout:
            print("[PASS] --recheck-days 1 重算链路通过")
        else:
            ok = False
            print(f"[FAIL] recheck 退出码 {r2.returncode}\n{r2.stdout[-1500:]}\n{r2.stderr[-1500:]}")

    finally:
        conn.execute(
            "DELETE FROM daily_metrics WHERE day = %s::date", (DAY_S,)
        )
        conn.execute(
            "DELETE FROM events WHERE instance_fp = 'p0-4-test'"
        )
        conn.commit()
        conn.close()

    print("=== P0-4 聚合验证 " + ("全部通过 ===" if ok else "存在失败 ==="))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
