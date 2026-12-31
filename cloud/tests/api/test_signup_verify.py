"""§8.1 邮箱验证：signup_tokens + 激活链接一次性消费（API 全链路）。"""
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
from cloud.scripts.privacy_requests import delete_tenant  # noqa: E402


class _FakeNotifier:
    def __init__(self, ok: bool = True):
        self.ok = ok
        self.sent = []

    def send(self, *, to, subject, text, html=None, sender=""):
        self.sent.append({"to": to, "subject": subject, "text": text,
                          "html": html, "sender": sender})
        return self.ok


class SignupVerifyTest(unittest.TestCase):
    def setUp(self):
        self.conn = connect()
        self.app = create_app(dsn=None)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()
        self.tenant_ids: list[str] = []
        self.user_ids: list[str] = []
        self.emails: list[str] = []
        self._set_flag("signup.enabled", True)
        self._set_flag("signup.verify_email", False)

    def tearDown(self):
        try:
            for tid in self.tenant_ids:
                delete_tenant(self.conn, uuid.UUID(tid))
            for uid in self.user_ids:
                self.conn.execute("DELETE FROM users WHERE id=%s", (uid,))
            for email in self.emails:
                self.conn.execute("DELETE FROM signup_tokens WHERE email=%s",
                                  (email,))
            self.conn.commit()
        except Exception:  # noqa: BLE001 - 清理失败也要复位开关
            self.conn.rollback()
        finally:
            try:
                self._set_flag("signup.verify_email", None)
                self._set_flag("signup.enabled", None)  # 复位测试改动的开关，避免污染后续模块
            except Exception:  # noqa: BLE001
                self.conn.rollback()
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

    def test_pending_does_not_open_account(self):
        self._set_flag("signup.verify_email", True)
        email = f"pend-{uuid.uuid4().hex[:8]}@example.com"
        self.emails.append(email)
        r = self.client.post("/v1/signup", json={
            "email": email, "name": "待验证", "domains": ["pend.example.com"]})
        self.assertEqual(r.status_code, 200, r.data)
        data = r.get_json()
        self.assertTrue(data["pending_verification"])
        self.assertNotIn("tenant_id", data)
        user = fetchone(self.conn, "SELECT 1 FROM users WHERE email=%(e)s",
                        {"e": email})
        self.assertIsNone(user)
        tok = fetchone(self.conn,
                       "SELECT id, consumed_at FROM signup_tokens WHERE email=%s "
                       "ORDER BY created_at DESC LIMIT 1", (email,))
        self.assertIsNotNone(tok)
        self.assertIsNone(tok["consumed_at"])

    def test_verify_consumes_and_opens_account(self):
        from cloud.signup import SignupError, register, verify_email

        self._set_flag("signup.verify_email", True)
        notifier = _FakeNotifier()
        email = f"ver-{uuid.uuid4().hex[:8]}@example.com"
        self.emails.append(email)
        pending = register(
            self.conn, email=email, name="验证用户",
            domains=["verified.example.com"], notifier=notifier)
        self.conn.commit()
        self.assertTrue(pending["pending_verification"])
        self.assertEqual(len(notifier.sent), 1)
        self.assertIn(f"/v1/signup/verify?token={pending['token_id']}",
                      notifier.sent[0]["text"])

        info = verify_email(self.conn, token=pending["token_id"])
        self.conn.commit()
        self.tenant_ids.append(info["tenant_id"])
        self.user_ids.append(info["user_id"])
        self.assertTrue(info["verified"])
        self.assertEqual(info["plan"]["code"], "trial")
        self.assertEqual(info["domains"], ["verified.example.com"])
        row = fetchone(self.conn,
                       "SELECT consumed_at IS NOT NULL AS used FROM signup_tokens "
                       "WHERE id=%s", (pending["token_id"],))
        self.assertTrue(row["used"])
        audit = fetchone(
            self.conn,
            "SELECT action FROM audit_logs WHERE target_id=%s AND action LIKE 'account.%%'",
            (info["tenant_id"],))
        self.assertEqual(audit["action"], "account.signup")

    def test_verify_api_and_replay(self):
        self._set_flag("signup.verify_email", True)
        email = f"api-{uuid.uuid4().hex[:8]}@example.com"
        self.emails.append(email)
        r = self.client.post("/v1/signup", json={"email": email})
        self.assertEqual(r.status_code, 200, r.data)
        token = r.get_json()["token_id"]
        first = self.client.get(f"/v1/signup/verify?token={token}")
        self.assertEqual(first.status_code, 200, first.data)
        data = first.get_json()
        self.tenant_ids.append(data["tenant_id"])
        self.user_ids.append(data["user_id"])
        second = self.client.get(f"/v1/signup/verify?token={token}")
        self.assertEqual(second.status_code, 409)
        self.assertEqual(second.get_json()["error"]["code"], "token_already_used")

    def test_invalid_and_unknown_token(self):
        bad = self.client.get("/v1/signup/verify?token=not-a-uuid")
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.get_json()["error"]["code"], "invalid_token")
        ghost = self.client.get(
            f"/v1/signup/verify?token={uuid.uuid4()}")
        self.assertEqual(ghost.status_code, 404)
        self.assertEqual(ghost.get_json()["error"]["code"], "invalid_token")

    def test_expired_token_rejected(self):
        email = f"exp-{uuid.uuid4().hex[:8]}@example.com"
        self.emails.append(email)
        tok = self.conn.execute(
            """INSERT INTO signup_tokens(email, expires_at)
               VALUES (%s, now() - interval '1 hour') RETURNING id""",
            (email,)).fetchone()[0]
        self.conn.commit()
        from cloud.signup import SignupError, verify_email

        with self.assertRaises(SignupError) as ctx:
            verify_email(self.conn, token=str(tok))
        self.assertEqual(ctx.exception.code, "token_expired")
        self.assertEqual(ctx.exception.http_status, 410)

    def test_mail_failure_blocks_signup(self):
        from cloud.signup import SignupError, register

        email = f"mailfail-{uuid.uuid4().hex[:8]}@example.com"
        self.emails.append(email)
        with self.assertRaises(SignupError) as ctx:
            register(self.conn, email=email, notifier=_FakeNotifier(ok=False),
                     verify_email=True)
        self.assertEqual(ctx.exception.code, "signup_mail_failed")
        self.assertEqual(ctx.exception.http_status, 502)
        self.conn.rollback()


if __name__ == "__main__":
    unittest.main(verbosity=2)
