"""§8.1 Google OAuth：GOOGLE_OAUTH_CLIENT_ID 配置 + id_token 验签（mock google-auth）。"""
from __future__ import annotations

import os
import sys
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from cloud.api.app import create_app  # noqa: E402
from cloud.db import connect, fetchone  # noqa: E402
from cloud.flags import get_flags  # noqa: E402
from cloud.scripts.privacy_requests import delete_tenant  # noqa: E402


def _claims(**over):
    base = {
        "iss": "https://accounts.google.com",
        "aud": "test-client-id",
        "sub": "g-123",
        "email": "google-user@example.com",
        "email_verified": True,
        "name": "Google 用户",
    }
    base.update(over)
    return base


class GoogleOAuthTest(unittest.TestCase):
    def setUp(self):
        self.conn = connect()
        self.app = create_app(dsn=None)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()
        self.tenant_ids: list[str] = []
        self.user_ids: list[str] = []
        self._set_flag("signup.enabled", True)

    def tearDown(self):
        try:
            for tid in self.tenant_ids:
                delete_tenant(self.conn, uuid.UUID(tid))
            for uid in self.user_ids:
                self.conn.execute("DELETE FROM users WHERE id=%s", (uid,))
            for email in ("google-user@example.com", "taken-oauth@example.com"):
                if fetchone(self.conn, "SELECT 1 FROM users WHERE email=%(e)s",
                            {"e": email}):
                    self.conn.execute("DELETE FROM users WHERE email=%s", (email,))
            self.conn.commit()
        finally:
            self.conn.close()

    def _set_flag(self, key: str, value) -> None:
        import json

        stored = json.dumps(value)
        self.conn.execute(
            "INSERT INTO sys_flags(key,value) VALUES (%s,CAST(%s AS jsonb)) "
            "ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value",
            (key, stored))
        self.conn.commit()
        get_flags(self.conn, force=True)

    def test_configured_id_token_opens_account(self):
        email = f"g-{uuid.uuid4().hex[:8]}@example.com"
        claims = _claims(email=email)
        with mock.patch.dict(os.environ, {"GOOGLE_OAUTH_CLIENT_ID": "test-client-id"}), \
             mock.patch("google.oauth2.id_token.verify_oauth2_token",
                        return_value=claims):
            r = self.client.post("/v1/signup",
                                 json={"google_id_token": "fake.jwt.value"})
        self.assertEqual(r.status_code, 200, r.data)
        data = r.get_json()
        self.tenant_ids.append(data["tenant_id"])
        self.user_ids.append(data["user_id"])
        user = fetchone(self.conn, "SELECT name FROM users WHERE id=%s",
                        (data["user_id"],))
        self.assertEqual(user["name"], "Google 用户")
        tenant = fetchone(self.conn,
                          "SELECT source_campaign FROM tenants WHERE id=%s",
                          (data["tenant_id"],))
        self.assertEqual(tenant["source_campaign"], "self-signup")

    def test_unverified_email_rejected(self):
        email = f"gu-{uuid.uuid4().hex[:8]}@example.com"
        claims = _claims(email=email, email_verified=False)
        with mock.patch.dict(os.environ, {"GOOGLE_OAUTH_CLIENT_ID": "test-client-id"}), \
             mock.patch("google.oauth2.id_token.verify_oauth2_token",
                        return_value=claims):
            r = self.client.post("/v1/signup",
                                 json={"google_id_token": "fake.jwt.value"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["error"]["code"], "oauth_email_unverified")
        ghost = fetchone(self.conn, "SELECT 1 FROM users WHERE email=%(e)s",
                         {"e": email})
        self.assertIsNone(ghost)

    def test_verify_failure_401(self):
        from google.auth.exceptions import GoogleAuthError

        with mock.patch.dict(os.environ, {"GOOGLE_OAUTH_CLIENT_ID": "test-client-id"}), \
             mock.patch("google.oauth2.id_token.verify_oauth2_token",
                        side_effect=GoogleAuthError("bad signature")):
            r = self.client.post("/v1/signup",
                                 json={"google_id_token": "forged.jwt.value"})
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.get_json()["error"]["code"], "oauth_invalid_token")

    def test_without_client_id_still_501(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GOOGLE_OAUTH_CLIENT_ID", None)
            r = self.client.post("/v1/signup",
                                 json={"google_id_token": "x.y.z"})
        self.assertEqual(r.status_code, 501)
        self.assertEqual(r.get_json()["error"]["code"], "oauth_not_supported")


if __name__ == "__main__":
    unittest.main(verbosity=2)
