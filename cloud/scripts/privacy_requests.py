"""§10.5 隐私请求执行器：租户数据导出 / 删除（可验证的「可导出、可删除」）。

- ``export``：把某租户的全部业务数据导成 JSON（含 events / daily_metrics / quota_daily）；
- ``delete``：按外键依赖顺序清空该租户数据（tenant_members 随 tenants 级联），
  用户账号行本身保留（账号生命周期独立，避免误删跨租户引用）。

删除不可逆：必须显式 ``--yes``；建议先 ``export --out`` 留档再删。

用法：
  python cloud\\scripts\\privacy_requests.py export --tenant <uuid> --out tenant_x.json
  python cloud\\scripts\\privacy_requests.py delete --tenant <uuid> --yes
"""
from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from cloud.db import connect  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402


def log(msg: str) -> None:
    print(f"[privacy] {msg}", flush=True)


# （表名，租户列）——导出/删除范围；不含 plans/invitations 等全局配置
TENANT_TABLES = [
    ("licenses", "tenant_id"),
    ("subscriptions", "tenant_id"),
    ("payment_records", "tenant_id"),
    ("invitation_usages", "tenant_id"),
    ("events", "tenant_id"),
    ("ingest_dedup", "tenant_id"),
    ("daily_metrics", "tenant_id"),
    ("quota_daily", "tenant_id"),
]


def _rows(conn, sql: str, params=None) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, params)
        return [dict(r) for r in cur.fetchall()]


def export_tenant(conn, tenant_id: uuid.UUID) -> dict:
    tid = str(tenant_id)
    out: dict = {"tenant_id": tid, "tables": {}}
    for table, col in TENANT_TABLES:
        out["tables"][table] = _rows(
            conn, f"SELECT * FROM {table} WHERE {col}=%s ORDER BY 1", (tid,)
        )
    subs = _rows(conn, "SELECT id FROM subscriptions WHERE tenant_id=%s", (tid,))
    out["tables"]["subscription_events"] = [
        r
        for s in subs
        for r in _rows(
            conn,
            "SELECT * FROM subscription_events WHERE subscription_id=%s ORDER BY id",
            (s["id"],),
        )
    ]
    out["licenses_detail"] = _rows(
        conn,
        """SELECT l.id, l.plan_id, l.domains, l.issued_at, l.expires_at, l.revoked_at,
                  l.revoke_reason, l.note
           FROM licenses l WHERE l.tenant_id=%s ORDER BY l.issued_at""",
        (tid,),
    )
    return out


def delete_tenant(conn, tenant_id: uuid.UUID) -> dict:
    counts: dict[str, int] = {}

    def run(sql: str, params) -> int:
        cur = conn.execute(sql, params)
        n = cur.rowcount
        counts[sql.split("FROM")[1].split()[0].strip()] = n
        return n

    sub_ids = [r[0] for r in conn.execute(
        "SELECT id FROM subscriptions WHERE tenant_id=%s", (str(tenant_id),)).fetchall()]
    if sub_ids:
        run("DELETE FROM subscription_events WHERE subscription_id = ANY(%s::uuid[])", (sub_ids,))
    run("DELETE FROM subscriptions WHERE tenant_id=%s", (str(tenant_id),))
    for table, col in TENANT_TABLES:
        if table in ("subscriptions",):
            continue
        run(f"DELETE FROM {table} WHERE {col}=%s", (str(tenant_id),))
    # 审计只清「以该租户为目标」的记录（target_id 为 text）
    run("DELETE FROM audit_logs WHERE target_type='tenant' AND target_id=%s", (str(tenant_id),))
    run("DELETE FROM tenants WHERE id=%s", (str(tenant_id),))  # tenant_members 级联
    return counts


def main() -> int:
    ap = argparse.ArgumentParser(description="租户数据导出/删除（隐私请求）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export", help="导出租户数据为 JSON")
    e.add_argument("--tenant", required=True)
    e.add_argument("--out", default=None, help="输出文件（缺省打印到 stdout）")
    d = sub.add_parser("delete", help="删除租户数据（不可逆）")
    d.add_argument("--tenant", required=True)
    d.add_argument("--yes", action="store_true", help="确认删除")
    args = ap.parse_args()

    try:
        tid = uuid.UUID(args.tenant)
    except ValueError:
        print(f"[ERR] 非法 UUID: {args.tenant}")
        return 2
    if args.cmd == "delete" and not args.yes:
        print("[ERR] 删除需显式 --yes；建议先 export --out 留档")
        return 2

    conn = connect()
    try:
        if args.cmd == "export":
            data = export_tenant(conn, tid)
            text = json.dumps(data, ensure_ascii=False, indent=2, default=str)
            if args.out:
                Path(args.out).write_text(text, encoding="utf-8")
                log(f"导出完成: {args.out}（{len(text)} 字节）")
            else:
                print(text)
            return 0

        exists = conn.execute("SELECT 1 FROM tenants WHERE id=%s", (str(tid),)).fetchone()
        if not exists:
            print(f"[ERR] 租户不存在: {tid}")
            return 1
        counts = delete_tenant(conn, tid)
        conn.commit()
        log(f"已删除租户 {tid}：{counts}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
