"""§8.1 自助门户：signup.enabled 开关 + POST /v1/signup（邮箱/邀请码两路径）。"""
from __future__ import annotations

import json
import sys
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from cloud.api.app import create_app  # noqa: E402
from cloud.db import connect, fetchone  # noqa: E402
from cloud.flags import get_flags  # noqa: E402
from cloud.invitations import generate  # noqa: E402
from cloud.scripts.privacy_requests import delete_tenant  # noqa: E402


class SignupTest(unittest.TestCase):
    def setUp(self):
        self.conn = connect()
        self.app = create_app(dsn=None)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()
        self.tenant_ids: list[str] = []
        self.user_ids: list[str] = []
        self.codes: list[str] = []
        self._set_flag("signup.enabled", False)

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
            try:
                self._set_flag("signup.enabled", None)
            except Exception:  # noqa: BLE001
                pass
            self.conn.close()

    def _set_flag(self, key: str, value) -> None:
        stored = None if value is None else json.dumps(value)
        if stored is None:
            self.conn.execute("DELETE FROM sys_flags WHERE key=%s", (key,))
        else:
            self.conn.execute(
                "INSERT INTO sys_flags(key,value) VALUES (%s,CAST(%s AS jsonb)) "
                "ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value", (key, stored))
        self.conn.commit()
        get_flags(self.conn, force=True)

    def _post(self, **body):
        return self.client.post("/v1/signup", json=body)

    def test_disabled_returns_403(self):
        r = self._post(email="disabled@example.com")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.get_json()["error"]["code"], "signup_disabled")

    def test_email_register_opens_trial_account(self):
        self._set_flag("signup.enabled", True)
        email = f"signup-{uuid.uuid4().hex[:8]}@example.com"
        r = self._post(email=email, name="自助用户", domains=["myshop.example.com"])
        self.assertEqual(r.status_code, 200, r.data)
        data = r.get_json()
        self.assertTrue(data["token"])
        self.assertEqual(data["plan"]["code"], "trial")
        self.assertEqual(data["domains"], ["myshop.example.com"])
        self.tenant_ids.append(data["tenant_id"])
        self.user_ids.append(data["user_id"])

        tenant = fetchone(self.conn, "SELECT * FROM tenants WHERE id=%s",
                          (data["tenant_id"],))
        self.assertEqual(tenant["source_campaign"], "self-signup")
        sub = fetchone(self.conn,
                       "SELECT status FROM subscriptions WHERE tenant_id=%s",
                       (data["tenant_id"],))
        self.assertEqual(sub["status"], "trial")
        plan = self.conn.execute(
            "SELECT quotas FROM plans WHERE code='trial'").fetchone()
        self.assertEqual(plan[0].get("serp.call"), 200)
        audit = fetchone(
            self.conn,
            "SELECT action FROM audit_logs WHERE target_id=%s AND action LIKE 'account.%%'",
            (data["tenant_id"],))
        self.assertIsNotNone(audit)
        self.assertEqual(audit["action"], "account.signup")

    def test_duplicate_email_conflict(self):
        self._set_flag("signup.enabled", True)
        email = f"dup-{uuid.uuid4().hex[:8]}@example.com"
        first = self._post(email=email)
        self.assertEqual(first.status_code, 200)
        data = first.get_json()
        self.tenant_ids.append(data["tenant_id"])
        self.user_ids.append(data["user_id"])
        second = self._post(email=email.upper())  # 大小写归一后同样冲突
        self.assertEqual(second.status_code, 409)
        self.assertEqual(second.get_json()["error"]["code"], "email_taken")

    def test_invitation_code_path(self):
        self._set_flag("signup.enabled", True)
        code = generate(self.conn, max_activations=5, count=1,
                        prefix=f"SG{uuid.uuid4().hex[:6]}")[0]["code"]
        self.conn.commit()  # HTTP 请求走独立连接，须先提交才能看到该码
        self.codes.append(code)
        r = self._post(code=code, email=f"inv-{uuid.uuid4().hex[:8]}@example.com")
        self.assertEqual(r.status_code, 200, r.data)
        data = r.get_json()
        self.tenant_ids.append(data["tenant_id"])
        self.user_ids.append(data["user_id"])
        used = fetchone(self.conn,
                        "SELECT 1 FROM invitation_usages WHERE invitation_code=%s",
                        (code,))
        self.assertIsNotNone(used)
        audit = fetchone(self.conn,
                         "SELECT action FROM audit_logs WHERE target_type='invitation' "
                         "AND target_id=%s", (code,))
        self.assertEqual(audit["action"], "invitation.redeem")
        count = fetchone(self.conn,
                         "SELECT activation_count FROM invitations WHERE code=%s",
                         (code,))["activation_count"]
        self.assertEqual(count, 1)

    def test_unknown_code_404(self):
        self._set_flag("signup.enabled", True)
        r = self._post(code="NOPE-00000000", email="x@example.com")
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.get_json()["error"]["code"], "not_found")

    def test_oauth_entry_reserved_501(self):
        self._set_flag("signup.enabled", True)
        r = self._post(google_id_token="fake.token.value", email="g@example.com")
        self.assertEqual(r.status_code, 501)
        self.assertEqual(r.get_json()["error"]["code"], "oauth_not_supported")

    def test_missing_email_and_code_400(self):
        self._set_flag("signup.enabled", True)
        r = self._post(name="谁")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["error"]["code"], "need_email_or_code")


if __name__ == "__main__":
    unittest.main(verbosity=2)
