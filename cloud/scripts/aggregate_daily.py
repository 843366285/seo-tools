"""P0-4 每日聚合脚本（重跑安全；对应工单 §4）。

职责：
  1. 聚合指定日（默认昨天）的 events → daily_metrics，单事务「先删后插」，任务可反复执行不重复累加；
  2. 聚合后独立校验：daily_metrics 与原始 events SUM 比对，差异即告警；
  3. outcome 类指标 T+3 重算：--recheck-days N 对最近 N 天逐日重跑（GSC 效果数据有 2~3 天延迟）。

账号：DML 即可，走 cloud_app（DATABASE_URL）。
调度：每日 02:00（任务计划程序 / cron）。

用法：
  python cloud\\scripts\\aggregate_daily.py                 # 聚合昨天
  python cloud\\scripts\\aggregate_daily.py --day 2026-12-27
  python cloud\\scripts\\aggregate_daily.py --recheck-days 3
  python cloud\\scripts\\aggregate_daily.py --day 2026-12-27 --twice   # 连跑两次，自证重跑一致
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from cloud.db import connect  # noqa: E402
from cloud.scripts.pg_ready import ensure_pg  # noqa: E402


def log(msg: str) -> None:
    print(f"[agg] {msg}", flush=True)


def aggregate_day(conn, day: date) -> int:
    """重跑安全：同一事务内 DELETE + INSERT（两条语句，commit 保证原子）。返回写入行数。"""
    params = {
        "day": day.isoformat(),
        "start": day.isoformat(),
        "end": (day + timedelta(days=1)).isoformat(),
    }
    conn.execute("DELETE FROM daily_metrics WHERE day = %(day)s", params)
    cur = conn.execute(
        """
        INSERT INTO daily_metrics(tenant_id, day, metric, value, updated_at)
        SELECT tenant_id,
               date_trunc('day', ts)::date,
               metric,
               sum(value),
               now()
        FROM   events
        WHERE  ts >= %(start)s AND ts < %(end)s
        GROUP  BY 1, 2, 3
        """,
        params,
    )
    conn.commit()
    return cur.rowcount


def snapshot_day(conn, day: date) -> list[tuple]:
    return conn.execute(
        """SELECT tenant_id, metric, value FROM daily_metrics
           WHERE day = %(day)s ORDER BY 1, 2""",
        {"day": day.isoformat()},
    ).fetchall()


def verify_day(conn, day: date) -> dict:
    """独立比对聚合值与原始 SUM（允许 1e-9 数值噪声）。"""
    row = conn.execute(
        """
        WITH raw AS (
          SELECT tenant_id, metric, sum(value) AS s
          FROM events
          WHERE ts >= %(start)s AND ts < %(end)s
          GROUP BY 1, 2
        ),
        agg AS (
          SELECT tenant_id, metric, value AS v FROM daily_metrics WHERE day = %(day)s
        )
        SELECT count(*) AS pairs,
               count(*) FILTER (WHERE abs(COALESCE(raw.s, 0) - COALESCE(agg.v, 0)) > 1e-9) AS mismatch
        FROM raw FULL OUTER JOIN agg USING (tenant_id, metric)
        """,
        {
            "day": day.isoformat(),
            "start": day.isoformat(),
            "end": (day + timedelta(days=1)).isoformat(),
        },
    ).fetchone()
    return {"pairs": row[0], "mismatch": row[1]}


def main() -> int:
    ap = argparse.ArgumentParser(description="daily_metrics 重跑安全聚合")
    ap.add_argument("--day", type=date.fromisoformat, default=None,
                    help="聚合日 YYYY-MM-DD（默认昨天）")
    ap.add_argument("--recheck-days", type=int, default=0,
                    help="额外对最近 N 天（含目标日）重算 outcome 等延迟指标，默认 0=不重算")
    ap.add_argument("--twice", action="store_true", help="连跑两次自证重跑一致")
    args = ap.parse_args()

    if not ensure_pg():
        log("[pg_ready] 未确认 PostgreSQL 已启动，仍按原逻辑连接")

    target = args.day or (date.today() - timedelta(days=1))
    report = {"days": [], "recheck_days": args.recheck_days}

    conn = connect()  # app 账号即可（DML）
    try:
        first = None
        for i in range(2 if args.twice else 1):
            n = aggregate_day(conn, target)
            snap = snapshot_day(conn, target)
            if args.twice:
                if first is None:
                    first = snap
                elif first != snap:
                    print("[FAIL] 重跑两次结果不一致！")
                    return 1
            log(f"{target}: 聚合 {n} 行（第 {i + 1} 次）")

        check = verify_day(conn, target)
        report["days"].append({"day": str(target), "rows": n, "verify": check})
        if check["mismatch"]:
            print(f"[FAIL] 校验失败：{check['mismatch']}/{check['pairs']} 组与原始 SUM 不一致")
            return 1
        log(f"校验通过：{check['pairs']} 组与原始 SUM 一致")

        # outcome 等延迟指标：对最近 N 天重算（重跑安全，结果收敛）
        for k in range(1, args.recheck_days + 1):
            d = target - timedelta(days=k)
            n = aggregate_day(conn, d)
            c = verify_day(conn, d)
            report["days"].append({"day": str(d), "rows": n, "verify": c, "recheck": True})
            if c["mismatch"]:
                print(f"[FAIL] 重算 {d} 校验失败：{c['mismatch']}/{c['pairs']} 组不一致")
                return 1
            log(f"重算 {d}: {n} 行，校验通过")
    finally:
        conn.close()

    print("=== 聚合报告 ===")
    print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
