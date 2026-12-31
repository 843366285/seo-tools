"""自动续费 / Dunning 编排脚本（§4.3/§4.4；每日跑）。

职责：漏收兜底——逾期 active → past_due（首次，含 grace_until）；
宽限耗尽的 past_due → canceled。扣款重试本身由服务商执行。

用法：
  python cloud\\scripts\\renewal_sweep.py            # 执行一轮
  python cloud\\scripts\\renewal_sweep.py --dry-run  # 只报告
  python cloud\\scripts\\renewal_sweep.py --due-soon-days 7
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from cloud.billing.sweep import due_soon, run_dunning  # noqa: E402
from cloud.db import connect  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="订阅续费/Dunning 一轮")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--due-soon-days", type=int, default=None)
    args = ap.parse_args()

    conn = connect()
    try:
        report = run_dunning(conn, dry_run=args.dry_run)
        if not args.dry_run and (report["started"] or report["canceled"]):
            conn.commit()
        else:
            conn.rollback()
        if args.due_soon_days is not None:
            report["due_soon"] = due_soon(conn, args.due_soon_days)
    finally:
        conn.close()
    print("=== 续费/Dunning 报告 ===")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
