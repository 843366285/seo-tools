"""P1 端到端实测：License 签发 → verify（白名单/宽限/吊销）→ ingest 幂等 → 额度扣减。

走 Flask test_client 调 /v1 三接口（不起服务、不开浏览器），服务层 license.service 负责签发。
自建测试数据并在结束时清理，可重复运行。

用法：
    .venv\\Scripts\\python.exe cloud\\tests\\api\\e2e_license_quota.py
"""
from __future__ import annotations

import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from cloud.api.app import create_app                      # noqa: E402
from cloud.db import connect as db_connect, fetchone      # noqa: E402
from cloud.invitations import (                           # noqa: E402
    InvitationError,
    generate as generate_invites,
    redeem as redeem_invite,
    revoke_code,
)
from cloud.license.service import issue as issue_license, revoke  # noqa: E402
from cloud.quota import record as quota_record, snapshot  # noqa: E402

DOMAIN_OK = "fitfeverwear.com"
DOMAIN_BAD = "someone-else.com"

_failures: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    mark = "PASS" if cond else "FAIL"
    print(f"[{mark}] {label}" + (f"  ({detail})" if detail and not cond else ""))
    if not cond:
        _failures.append(label)


def main() -> int:
    suffix = uuid.uuid4().hex[:8]
    conn = db_connect()
    app = create_app()
    client = app.test_client()

    plan = fetchone(conn, "SELECT id FROM plans WHERE code='pro'")
    assert plan is not None, "plans 未播种，请先执行 alembic upgrade head"

    user_id = tenant_id = None
    invite_users: list[str] = []
    invite_tenants: list[str] = []
    invite_codes: list[str] = []
    lic_active = lic_grace = lic_expired = lic_revoked = None
    try:
        # ---- 造数：user / tenant / owner member / pro 订阅 ----
        user_id = str(uuid.uuid4())
        tenant_id = str(uuid.uuid4())
        conn.execute("INSERT INTO users(id, email, name) VALUES (%s,%s,%s)",
                     (user_id, f"e2e-{suffix}@example.com", "e2e"))
        conn.execute("INSERT INTO tenants(id, name, slug, owner_user_id) VALUES (%s,%s,%s,%s)",
                     (tenant_id, "e2e tenant", f"e2e-{suffix}", user_id))
        conn.execute("INSERT INTO tenant_members(tenant_id, user_id, role) VALUES (%s,%s,'owner')",
                     (tenant_id, user_id))
        conn.execute(
            """INSERT INTO subscriptions(tenant_id, plan_id, status, period_start, period_end)
               VALUES (%s,%s,'active', now(), now() + interval '30 days')""",
            (tenant_id, plan["id"]),
        )
        now = datetime.now(timezone.utc)

        def mk_license(expires_at: datetime) -> str:
            out = issue_license(
                conn, tenant_id=tenant_id, plan_id=plan["id"],
                domains=[DOMAIN_OK], expires_at=expires_at,
                note="e2e",
            )
            return out["token"]

        lic_active = mk_license(now + timedelta(days=30))
        lic_grace = mk_license(now - timedelta(days=1))     # 到期但仍在宽限期
        lic_expired = mk_license(now - timedelta(days=30))  # 超出宽限期（默认 7 天）
        lic_revoked = mk_license(now + timedelta(days=30))
        conn.commit()
        revoke(conn, _lic_id_of(lic_revoked), reason="e2e 吊销")
        conn.commit()

        # ---- 1) verify：白名单域名 ----
        r = client.post("/v1/license/verify",
                        json={"domain": DOMAIN_OK},
                        headers={"Authorization": f"Bearer {lic_active}"})
        j = r.get_json()
        check("verify 白名单域名 200 且 ok", r.status_code == 200 and j.get("ok") is True)
        check("verify 返回 pro 套餐与额度",
              j["plan"]["code"] == "pro" and j["quota"]["serp.call"]["limit"] == 3000)

        # ---- 2) verify：域名不在白名单 ----
        r = client.post("/v1/license/verify",
                        json={"domain": DOMAIN_BAD},
                        headers={"Authorization": f"Bearer {lic_active}"})
        j = r.get_json()
        check("非白名单域名被拒 403",
              r.status_code == 403 and j["error"]["code"] == "domain_not_allowed")

        # ---- 3) ingest：首次写入 ----
        batch = [
            {"event_id": str(uuid.uuid4()), "ts": now.isoformat(), "category": "consumption",
             "metric": "serp.call", "value": 5, "meta": {"provider": "serpbase"}},
            {"event_id": str(uuid.uuid4()), "ts": now.isoformat(), "category": "consumption",
             "metric": "serp.call", "value": 3},
            {"event_id": str(uuid.uuid4()), "ts": now.isoformat(), "category": "production",
             "metric": "article.count", "value": 1},
            {"event_id": "not-a-uuid", "category": "consumption", "metric": "serp.call"},
            {"event_id": str(uuid.uuid4()), "category": "bogus", "metric": "serp.call"},
        ]
        r = client.post("/v1/ingest",
                        json={"instance_fp": f"e2e-{suffix}", "events": batch},
                        headers={"Authorization": f"Bearer {lic_active}"})
        j = r.get_json()
        check("ingest 首次：accepted=3 rejected=2",
              r.status_code == 200 and j["accepted"] == 3 and len(j["rejected"]) == 2, str(j))

        # ---- 4) ingest：同批重放（幂等） ----
        r = client.post("/v1/ingest",
                        json={"instance_fp": f"e2e-{suffix}", "events": batch},
                        headers={"Authorization": f"Bearer {lic_active}"})
        j = r.get_json()
        check("ingest 重放：duplicates=3 accepted=0",
              r.status_code == 200 and j["duplicates"] == 3 and j["accepted"] == 0, str(j))

        # ---- 5) 额度扣减 ----
        r = client.get("/v1/me/quota", headers={"Authorization": f"Bearer {lic_active}"})
        q = r.get_json()["quota"]
        check("me/quota：serp.call used=8 left=2992",
              q["serp.call"]["used"] == 8 and q["serp.call"]["left"] == 2992, str(q))

        # 打满额度：账本层应可标记耗尽（API 不拦截历史补报）
        quota_record(conn, tenant_id=tenant_id, metric="serp.call", value=2992)
        conn.commit()
        check("额度耗尽可被识别", snapshot(conn, tenant_id)["serp.call"]["left"] == 0)
        q = client.get("/v1/me/quota",
                       headers={"Authorization": f"Bearer {lic_active}"}).get_json()["quota"]
        check("me/quota 反映 left=0", q["serp.call"]["left"] == 0)

        # ---- 6) 宽限期：到期未超期 → readonly ----
        r = client.post("/v1/license/verify",
                        headers={"Authorization": f"Bearer {lic_grace}"})
        j = r.get_json()
        check("宽限内 verify readonly=true 且 grace_until 非空",
              r.status_code == 200 and j["readonly"] is True and bool(j["grace_until"]), str(j))

        # ---- 7) 超宽限 → expired ----
        r = client.post("/v1/license/verify",
                        headers={"Authorization": f"Bearer {lic_expired}"})
        j = r.get_json()
        check("超宽限 verify 401 expired",
              r.status_code == 401 and j["error"]["code"] == "expired", str(j))

        # ---- 8) 吊销 ----
        r = client.post("/v1/license/verify",
                        headers={"Authorization": f"Bearer {lic_revoked}"})
        j = r.get_json()
        check("吊销后 verify 401 revoked",
              r.status_code == 401 and j["error"]["code"] == "revoked", str(j))

        # ---- 9) 伪令牌 ----
        r = client.post("/v1/license/verify",
                        headers={"Authorization": "Bearer aaa.bbb.ccc"})
        j = r.get_json()
        check("伪令牌 401 invalid_license",
              r.status_code == 401 and j["error"]["code"] == "invalid_license", str(j))

        # ---- 10) healthz ----
        check("healthz 200", client.get("/healthz").status_code == 200)

        # ---- 11) 邀请码：生成 → 核销开户 → 限领/上限/吊销/过期 ----
        trial = fetchone(conn, "SELECT id FROM plans WHERE code='trial'")
        codes = generate_invites(conn, plan_id=str(trial["id"]), campaign="e2e-launch",
                                max_activations=2, per_email_limit=1,
                                valid_days=30, count=3, prefix="E2E")
        c1, c2, c3 = (c["code"] for c in codes)
        invite_codes += [c1, c2, c3]
        out_a = redeem_invite(conn, code=c1, email=f"inv-a-{suffix}@example.com",
                              name="inv-a", domains=["a.example.com"],
                              instance_fp=f"e2e-{suffix}")
        conn.commit()
        invite_users += [out_a["user_id"]]
        invite_tenants += [out_a["tenant_id"]]
        check("邀请码核销建号并签发 License", bool(out_a["token"]) and out_a["plan"]["code"] == "trial")

        r = client.post("/v1/license/verify", json={"domain": "a.example.com"},
                        headers={"Authorization": f"Bearer {out_a['token']}"})
        j = r.get_json()
        check("核销账户 verify=trial 且额度=200 SERP",
              r.status_code == 200 and j["plan"]["code"] == "trial"
              and j["quota"]["serp.call"]["limit"] == 200, str(j))

        try:
            redeem_invite(conn, code=c1, email=f"inv-a-{suffix}@example.com")
            conn.rollback()
            check("同码同邮箱重复核销被拒", False)
        except InvitationError as e:
            conn.rollback()
            check("同码同邮箱重复核销被拒", e.code == "duplicate_email", e.code)

        out_b = redeem_invite(conn, code=c1, email=f"inv-b-{suffix}@example.com")
        conn.commit()
        invite_users += [out_b["user_id"]]
        invite_tenants += [out_b["tenant_id"]]
        try:
            redeem_invite(conn, code=c1, email=f"inv-c-{suffix}@example.com")
            conn.rollback()
            check("激活数达上限被拒", False)
        except InvitationError as e:
            conn.rollback()
            check("激活数达上限被拒", e.code == "fully_redeemed", e.code)

        revoke_code(conn, c2)
        conn.commit()
        try:
            redeem_invite(conn, code=c2, email=f"inv-d-{suffix}@example.com")
            conn.rollback()
            check("整批吊销后核销被拒", False)
        except InvitationError as e:
            conn.rollback()
            check("整批吊销后核销被拒", e.code == "revoked", e.code)

        expired = generate_invites(conn, plan_id=str(trial["id"]), valid_days=-1,
                                  count=1, prefix="E2E-X")[0]
        conn.commit()
        try:
            redeem_invite(conn, code=expired["code"], email=f"inv-e-{suffix}@example.com")
            conn.rollback()
            check("过期邀请码被拒", False)
        except InvitationError as e:
            conn.rollback()
            check("过期邀请码被拒", e.code == "expired", e.code)

        n_redeemed = fetchone(conn,
            "SELECT COUNT(*) AS n FROM events WHERE metric='invitation.redeemed' AND tenant_id = ANY(%s)",
            (invite_tenants,)) ["n"]
        check("核销 lifecycle 事件已落库（每户 1 条）", n_redeemed == 2, f"n={n_redeemed}")

        invite_codes += [expired["code"]]
    finally:
        conn.rollback()
        if invite_codes:
            conn.execute("DELETE FROM invitation_usages WHERE invitation_code = ANY(%s)",
                         (invite_codes,))
            conn.execute("DELETE FROM invitations WHERE code = ANY(%s)", (invite_codes,))
            conn.execute("DELETE FROM audit_logs WHERE target_type='invitation' AND target_id = ANY(%s)",
                         (invite_codes,))
        conn.execute("DELETE FROM events WHERE tenant_id=%s", (tenant_id,))
        conn.execute("DELETE FROM ingest_dedup WHERE tenant_id=%s", (tenant_id,))
        conn.execute("DELETE FROM quota_daily WHERE tenant_id=%s", (tenant_id,))
        conn.execute("DELETE FROM licenses WHERE tenant_id=%s", (tenant_id,))
        conn.execute("DELETE FROM subscriptions WHERE tenant_id=%s", (tenant_id,))
        conn.execute("DELETE FROM tenant_members WHERE tenant_id=%s", (tenant_id,))
        conn.execute("DELETE FROM tenants WHERE id=%s", (tenant_id,))
        for tid in invite_tenants:
            conn.execute("DELETE FROM events WHERE tenant_id=%s", (tid,))
            conn.execute("DELETE FROM ingest_dedup WHERE tenant_id=%s", (tid,))
            conn.execute("DELETE FROM quota_daily WHERE tenant_id=%s", (tid,))
            conn.execute("DELETE FROM licenses WHERE tenant_id=%s", (tid,))
            conn.execute("DELETE FROM subscriptions WHERE tenant_id=%s", (tid,))
            conn.execute("DELETE FROM tenant_members WHERE tenant_id=%s", (tid,))
            conn.execute("DELETE FROM tenants WHERE id=%s", (tid,))
        for uid in invite_users:
            conn.execute("DELETE FROM users WHERE id=%s", (uid,))
        conn.execute(
            "DELETE FROM audit_logs WHERE target_type='license' AND target_id IN (%s,%s,%s,%s)",
            (_lic_id_of(lic_active), _lic_id_of(lic_grace),
             _lic_id_of(lic_expired), _lic_id_of(lic_revoked)),
        )
        conn.commit()
        conn.close()

    print(f"\n{'全部通过' if not _failures else '失败 ' + str(len(_failures)) + ' 项: ' + ', '.join(_failures)}")
    return 0 if not _failures else 1


def _lic_id_of(token: str) -> str:
    """从 JWT payload 里取 lic（避免为此解码签名，仅测试辅助）。"""
    import base64, json
    payload = token.split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    return claims["lic"]


if __name__ == "__main__":
    raise SystemExit(main())
