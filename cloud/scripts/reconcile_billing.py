"""计费对账兜底（§4.5）：webhook 漏收 / 状态不一致清单，可选自动修复。

用法：
  python cloud\\scripts\\reconcile_billing.py           # 只报告
  python cloud\\scripts\\reconcile_billing.py --fix     # 顺带跑一轮 Dunning
退出码：发现不一致或逾期未扣 = 1（供任务计划/巡检告警）；否则 0。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from cloud.billing.sweep import reconcile, run_dunning  # noqa: E402
from cloud.db import connect  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="计费对账")
    ap.add_argument("--fix", action="store_true", help="顺带执行一轮 Dunning 修复逾期")
    args = ap.parse_args()

    conn = connect()
    try:
        report = reconcile(conn)
        if args.fix:
            fix = run_dunning(conn, dry_run=False)
            if fix["started"] or fix["canceled"]:
                conn.commit()
            else:
                conn.rollback()
            report["dunning"] = fix
        else:
            conn.rollback()
    finally:
        conn.close()

    print("=== 计费对账报告 ===")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    bad = bool(report["inconsistent_paid"] or report["payments_without_webhook"]
               or report["overdue"])
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
