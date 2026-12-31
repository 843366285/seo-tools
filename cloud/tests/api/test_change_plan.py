"""§5.5 升级保留：trial→pro 原地升级，租户/成员/域名/License 行与周期不重建。"""
from __future__ import annotations

import sys
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from cloud.db import connect  # noqa: E402
from cloud.invitations import generate, redeem  # noqa: E402
from cloud.license.service import verify  # noqa: E402
from cloud.quota import snapshot  # noqa: E402
from cloud.scripts.privacy_requests import delete_tenant  # noqa: E402
from cloud.subscriptions import SubscriptionError, change_plan, get_open  # noqa: E402


class ChangePlanTest(unittest.TestCase):
    def setUp(self):
        self.conn = connect()
        self.tenant_ids: list[str] = []
        self.user_ids: list[str] = []
        self.codes: list[str] = []

    def tearDown(self):
        try:
            for tid in self.tenant_ids:
                delete_tenant(self.conn, uuid.UUID(tid))
            for uid in self.user_ids:
                self.conn.execute("DELETE FROM users WHERE id=%s", (uid,))
            for code in self.codes:
                self.conn.execute("DELETE FROM invitation_usages WHERE invitation_code=%s", (code,))
                self.conn.execute("DELETE FROM invitations WHERE code=%s", (code,))
            self.conn.commit()
        finally:
            self.conn.close()

    def _open(self, email: str | None = None) -> dict:
        code = generate(self.conn, max_activations=1, prefix=f"CP{uuid.uuid4().hex[:6]}")[0]["code"]
        self.codes.append(code)
        r = redeem(self.conn, code=code,
                   email=email or f"{uuid.uuid4().hex[:8]}@example.com",
                   domains=["keep.example.com"])
        self.tenant_ids.append(r["tenant_id"])
        self.user_ids.append(r["user_id"])
        self.conn.commit()
        return r

    def test_upgrade_keeps_everything(self):
        r = self._open()
        tid = r["tenant_id"]
        lic_id = r["license_id"]
        before_members = self.conn.execute(
            "SELECT count(*) AS n FROM tenant_members WHERE tenant_id=%s", (tid,)).fetchone()[0]
        # 升级前先消耗，验证 quota_daily 不被清空
        self.conn.execute(
            "INSERT INTO quota_daily(tenant_id, day, metric, used) "
            "VALUES (%s, current_date, 'serp.call', 7)", (tid,))
        self.conn.commit()
        self.assertEqual(snapshot(self.conn, tid)["serp.call"]["limit"], 200)

        res = change_plan(self.conn, tenant_id=tid, plan_code="pro", actor_label="tester")
        self.conn.commit()
        self.assertEqual(res["from"], "trial")
        self.assertEqual(res["to"]["code"], "pro")
        self.assertEqual(res["licenses_updated"], [lic_id])

        sub = get_open(self.conn, tid)
        self.assertEqual(sub["plan_code"], "pro")
        self.assertEqual(sub["status"], "active")
        # 周期不变
        row = self.conn.execute(
            "SELECT period_start, period_end FROM subscriptions WHERE id=%s",
            (str(sub["id"]),)).fetchone()
        self.assertEqual(row[0].isoformat(), res["period_start"])
        self.assertEqual(row[1].isoformat(), res["period_end"])

        # License 行原地换 plan：id/域名/到期保留
        lic = self.conn.execute(
            "SELECT plan_id, domains, expires_at, revoked_at FROM licenses WHERE id=%s",
            (lic_id,)).fetchone()
        plan_row = self.conn.execute("SELECT id FROM plans WHERE code='pro'").fetchone()
        self.assertEqual(str(lic[0]), str(plan_row[0]))
        self.assertEqual(list(lic[1]), ["keep.example.com"])
        self.assertIsNone(lic[3])
        self.assertEqual(before_members,
                         self.conn.execute("SELECT count(*) AS n FROM tenant_members WHERE tenant_id=%s",
                                           (tid,)).fetchone()[0])
        # 账本保留、新额度即时生效
        self.assertEqual(snapshot(self.conn, tid)["serp.call"], {"limit": 3000, "used": 7, "left": 2993})
        # 旧 token 仍可验签，且返回的 quota 已是 pro
        info = verify(self.conn, r["token"])
        self.assertTrue(info["ok"])
        self.assertEqual(info["quota"]["serp.call"]["limit"], 3000)

        audit = self.conn.execute(
            "SELECT action FROM audit_logs WHERE target_type='subscription' AND target_id=%s",
            (str(sub["id"]),)).fetchall()
        self.assertIn("subscription.change_plan", [a[0] for a in audit])

    def test_same_plan_rejected(self):
        r = self._open()
        change_plan(self.conn, tenant_id=r["tenant_id"], plan_code="pro")
        self.conn.commit()
        with self.assertRaises(SubscriptionError) as ctx:
            change_plan(self.conn, tenant_id=r["tenant_id"], plan_code="pro")
        self.assertEqual(ctx.exception.code, "already_on_plan")
        self.conn.rollback()

    def test_no_subscription_rejected(self):
        # 裸租户（无订阅）：直接建 users+tenants
        uid = uuid.uuid4()
        tid = uuid.uuid4()
        self.conn.execute(
            "INSERT INTO users(id,email,name) VALUES (%s,%s,'n')",
            (str(uid), f"{uuid.uuid4().hex[:8]}@example.com"))
        self.conn.execute(
            "INSERT INTO tenants(id,name,slug,owner_user_id) VALUES (%s,'t',%s,%s)",
            (str(tid), f"slug-{uuid.uuid4().hex[:6]}", str(uid)))
        self.conn.commit()
        self.tenant_ids.append(str(tid))
        self.user_ids.append(str(uid))
        with self.assertRaises(SubscriptionError) as ctx:
            change_plan(self.conn, tenant_id=str(tid), plan_code="pro")
        self.assertEqual(ctx.exception.code, "no_subscription")
        self.conn.rollback()


if __name__ == "__main__":
    unittest.main(verbosity=2)
