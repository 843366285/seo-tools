"""§6.6 自定义域名校验脚本：DNS TXT `_ffverify.<domain>` == verify_token。

用法::

    # 直接指定域名 + token（只探测，不写库）
    python -m cloud.scripts.check_custom_domain --domain agency.example.com --token abc...

    # 单租户：从 tenant_branding 读取并回写 domain_status
    python -m cloud.scripts.check_custom_domain --tenant-id <uuid>

    # 批量：所有未 verified 的租户域名（计划任务 CloudDomainCheck 用）
    python -m cloud.scripts.check_custom_domain --all-pending

输出 JSON；退出码：全部 verified=0，仍有 pending=2，出现 failed=3。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# 以文件路径直接运行时，需要仓库根（cloud/ 的父目录）在 sys.path 上，
# 与其他 scripts/*.py 一致用 parents[2]；写死 parents[1] 会指向 cloud/ 内层导致 ModuleNotFoundError。
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from cloud.branding import BrandError, check_custom_domain, refresh_domain_status  # noqa: E402
from cloud.db import connect  # noqa: E402
from cloud.scripts.pg_ready import ensure_pg  # noqa: E402

EXIT = {"verified": 0, "pending": 2, "failed": 3}


def _batch_pending(conn) -> tuple[dict, str]:
    rows = conn.execute(
        """SELECT tenant_id, custom_domain FROM tenant_branding
            WHERE custom_domain <> '' AND domain_status <> 'verified'
            ORDER BY tenant_id"""
    ).fetchall()
    results, counts = [], {}
    for tid, domain in rows:
        try:
            item = refresh_domain_status(conn, tenant_id=str(tid),
                                         actor_label="scheduled-domain-check")
            status = item["domain_status"]
        except BrandError as exc:
            status = "failed"
            item = {"domain_status": status, "check": {"detail": exc.message}}
        conn.commit()
        counts[status] = counts.get(status, 0) + 1
        results.append({"tenant_id": str(tid), "domain": domain,
                        "status": status, "check": item.get("check")})
    summary = {"checked": len(results), "counts": counts, "results": results}
    if not counts:
        overall = "verified"  # 没有待校验域名＝无需处理
    elif counts.get("failed"):
        overall = "failed"
    elif counts.get("pending"):
        overall = "pending"
    else:
        overall = "verified"
    return summary, overall


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="白标自定义域名 DNS TXT 校验")
    ap.add_argument("--tenant-id", help="租户 UUID；提供时从 tenant_branding 读取")
    ap.add_argument("--domain", help="自定义域名（与 --tenant-id 二选一）")
    ap.add_argument("--token", help="期望的 TXT 值（与 --tenant-id 二选一）")
    ap.add_argument("--all-pending", action="store_true",
                    help="批量校验所有未 verified 的租户域名并回写状态")
    args = ap.parse_args(argv)

    if not ensure_pg():
        print("[pg_ready] 未确认 PostgreSQL 已启动，仍按原逻辑连接", flush=True)

    conn = connect()
    try:
        if args.all_pending:
            result, status = _batch_pending(conn)
        elif args.tenant_id:
            try:
                item = refresh_domain_status(conn, tenant_id=args.tenant_id)
            except BrandError as exc:
                print(json.dumps({"status": "failed", "detail": exc.message},
                                 ensure_ascii=False))
                return EXIT["failed"]
            conn.commit()
            result = item
            status = item["domain_status"]
        else:
            if not args.domain or not args.token:
                ap.error("需要 --tenant-id / --all-pending，或 --domain 与 --token")
            status = check_custom_domain(args.domain, args.token)["status"]
            result = {"status": status}
        print(json.dumps(result, ensure_ascii=False, default=str))
        return EXIT.get(status, 3)
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
