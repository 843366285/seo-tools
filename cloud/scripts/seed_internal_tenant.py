"""§10.6 fitfeverwear 内部租户预置（吃自己的狗粮，幂等）。

创建（已存在则不重复创建，仅报告）：
  -  owner 账号（默认 ops@fitfeverwear.internal，可用 --owner-email 覆盖）
  -  租户 slug=fitfeverwear、name=FitFeverWear 内部
  -  pro 订阅（period_end = now + 365d，provider=none）
  -  邀请码 INTERNAL-DOGFOOD（max_activations 充足，供现有本地账号平滑迁移，不锁死）
  -  （--with-license）签发一张 pro License；无私钥时跳过并说明

用法：
  python cloud\\scripts\\seed_internal_tenant.py                 # 幂等预置
  python cloud\\scripts\\seed_internal_tenant.py --dry-run       # 只看将要做什么
  python cloud\\scripts\\seed_internal_tenant.py --teardown      # 删除预置（测试/回退用）
"""
from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from cloud.db import connect  # noqa: E402

SLUG = "fitfeverwear"
NAME = "FitFeverWear 内部"
INVITE_CODE = "INTERNAL-DOGFOOD"


def log(msg: str) -> None:
    print(f"[seed] {msg}", flush=True)


def find_tenant(conn) -> dict | None:
    row = conn.execute(
        "SELECT id, name, slug, status, owner_user_id FROM tenants WHERE slug=%s", (SLUG,)
    ).fetchone()
    if row is None:
        return None
    keys = ("id", "name", "slug", "status", "owner_user_id")
    d = dict(zip(keys, row))
    d["id"], d["owner_user_id"] = str(d["id"]), str(d["owner_user_id"])
    return d


def ensure_user(conn, email: str) -> uuid.UUID:
    row = conn.execute("SELECT id FROM users WHERE email=%s", (email,)).fetchone()
    if row:
        return uuid.UUID(str(row[0]))
    uid = uuid.uuid4()
    conn.execute(
        "INSERT INTO users(id, email, name, status) VALUES (%s,%s,'FitFeverWear Ops','active')",
        (str(uid), email),
    )
    return uid


def seed(conn, *, owner_email: str, with_license: bool, dry_run: bool) -> dict:
    existing = find_tenant(conn)
    report = {"tenant": existing, "created": False, "license": None, "dry_run": dry_run}
    if existing is not None:
        log(f"租户已存在: {existing['name']}（{existing['slug']}），不重复创建")
        return report

    tenant_id = uuid.uuid4()
    user_id = ensure_user(conn, owner_email)
    plan_id = conn.execute("SELECT id FROM plans WHERE code='pro'").fetchone()
    if plan_id is None:
        raise RuntimeError("plans 无 pro，请先跑 seeds/migration")
    now = datetime.now(timezone.utc)
    sub_id = uuid.uuid4()

    if dry_run:
        report["created"] = False
        report["planned"] = {
            "tenant": {"id": str(tenant_id), "name": NAME, "slug": SLUG, "owner": owner_email},
            "subscription": {"plan": "pro", "period_end": (now + timedelta(days=365)).isoformat()},
            "invitation": INVITE_CODE,
        }
        log(f"[dry-run] 将创建租户 {SLUG} / pro 订阅 / 邀请码 {INVITE_CODE}")
        conn.rollback()
        return report

    conn.execute(
        """INSERT INTO tenants(id, name, slug, owner_user_id, source_campaign, status)
           VALUES (%s,%s,%s,%s,'internal-dogfood','active')""",
        (str(tenant_id), NAME, SLUG, str(user_id)),
    )
    conn.execute(
        "INSERT INTO tenant_members(tenant_id, user_id, role) VALUES (%s,%s,'owner')",
        (str(tenant_id), str(user_id)),
    )
    conn.execute(
        """INSERT INTO subscriptions(id, tenant_id, plan_id, status, period_start, period_end,
                                     provider, auto_renew)
           VALUES (%s,%s,%s,'active',%s,%s,'none',false)""",
        (str(sub_id), str(tenant_id), str(plan_id[0]), now, now + timedelta(days=365)),
    )
    # 迁移用邀请码：允许大量激活、长期有效；不影响正式渠道
    conn.execute(
        """INSERT INTO invitations(code, campaign, plan_id, max_activations, valid_to, note)
           VALUES (%s,'internal',%s,999,now() + interval '10 years','内部租户迁移用')""",
        (INVITE_CODE, str(plan_id[0])),
    )

    if with_license:
        try:
            from cloud.license.service import issue

            lic = issue(
                conn, tenant_id=uuid.UUID(str(tenant_id)), plan_id=uuid.UUID(str(plan_id[0])),
                domains=[SLUG + ".internal"], expires_at=now + timedelta(days=365),
                note="内部租户 dogfood",
            )
            report["license"] = {"license_id": lic.get("license_id"),
                                 "plan": lic.get("plan", {}).get("code"),
                                 "expires_at": lic.get("expires_at"),
                                 "token_head": str(lic.get("token", ""))[:16] + "..."}
            log("License 已签发")
        except Exception as e:  # noqa: BLE001 - 无私钥等环境因素时降级为跳过
            report["license"] = {"skipped": str(e)}
            log(f"[WARN] License 签发跳过: {e}")

    conn.commit()
    report["created"] = True
    report["tenant"] = {"id": str(tenant_id), "name": NAME, "slug": SLUG}
    report["subscription_id"] = str(sub_id)
    log(f"内部租户就绪: {NAME}（{tenant_id}）")
    return report


def teardown(conn) -> dict:
    t = find_tenant(conn)
    if t is None:
        log("未找到内部租户，无需清理")
        return {"removed": False}

    from cloud.scripts.privacy_requests import delete_tenant

    owner_id = uuid.UUID(str(t["owner_user_id"]))
    counts = delete_tenant(conn, uuid.UUID(str(t["id"])))
    # owner 账号若不再属于任何租户/成员关系，则一并删除（测试库回退）
    still_used = conn.execute(
        """SELECT EXISTS(SELECT 1 FROM tenants WHERE owner_user_id=%s)
              OR EXISTS(SELECT 1 FROM tenant_members WHERE user_id=%s)
              OR EXISTS(SELECT 1 FROM invitation_usages WHERE user_id=%s)""",
        (str(owner_id), str(owner_id), str(owner_id)),
    ).fetchone()[0]
    removed_user = None
    if not still_used:
        conn.execute("DELETE FROM users WHERE id=%s", (str(owner_id),))
        removed_user = str(owner_id)
    conn.execute("DELETE FROM invitations WHERE code=%s AND campaign='internal'", (INVITE_CODE,))
    conn.commit()
    log(f"内部租户已删除: {counts}; owner 账号 {'已删' if removed_user else '保留（仍被引用）'}")
    return {"removed": True, "counts": counts, "removed_user": removed_user}


def main() -> int:
    ap = argparse.ArgumentParser(description="fitfeverwear 内部租户预置（幂等）")
    ap.add_argument("--owner-email", default="ops@fitfeverwear.internal")
    ap.add_argument("--with-license", action="store_true", help="同时签发 pro License（需私钥）")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--teardown", action="store_true", help="删除预置（回退用）")
    args = ap.parse_args()

    conn = connect()
    try:
        if args.teardown:
            report = teardown(conn)
        else:
            report = seed(conn, owner_email=args.owner_email,
                          with_license=args.with_license, dry_run=args.dry_run)
        print("=== 内部租户预置报告 ===")
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
