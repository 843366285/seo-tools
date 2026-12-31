"""§6.7 租户侧 BI 嵌入签发 API：License 鉴权、白名单、RLS 绑定签发租户。"""
from __future__ import annotations

import json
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
from cloud.invitations import open_account  # noqa: E402
from cloud.scripts.privacy_requests import delete_tenant  # noqa: E402

_SECRET = "test-superset-secret-key-0123456789"


class BIEmbedApiTest(unittest.TestCase):
    def setUp(self):
        self.conn = connect()
        self.app = create_app(dsn=None)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()
        self.tenant_ids: list[str] = []
        self.user_ids: list[str] = []
        plan = fetchone(self.conn, "SELECT id FROM plans WHERE code='trial'")
        info = open_account(self.conn,
                            email=f"bi-{uuid.uuid4().hex[:8]}@example.com",
                            name="BI 租户", domains=["bi.example.com"],
                            plan_id=str(plan["id"]), source="script")
        self.conn.commit()
        # 先登记清理目标，再做任何可能抛错的字段提取（setUp 失败也要能回收）
        self.tenant_id = info["tenant_id"]
        self.tenant_ids.append(self.tenant_id)
        self.user_ids.append(info["user_id"])
        self.license_key = info["token"]
        self.dashboard = str(uuid.uuid4())
        # 备份现有 BI flags（本地 mock 栈可能依赖），tearDown 原样恢复
        self._saved_flags = {}
        for key in ("superset.dashboards", "superset.base_url"):
            row = self.conn.execute(
                "SELECT value FROM sys_flags WHERE key=%s", (key,)).fetchone()
            self._saved_flags[key] = row[0] if row else None
        self._set_flag("superset.dashboards",
                       [{"id": self.dashboard, "title": "运营概览"}])

    def _restore_flags(self) -> None:
        for key, value in self._saved_flags.items():
            if value is None:
                self.conn.execute("DELETE FROM sys_flags WHERE key=%s", (key,))
            else:
                stored = value if isinstance(value, str) else json.dumps(value)
                self.conn.execute(
                    """INSERT INTO sys_flags(key, value) VALUES (%s, CAST(%s AS jsonb))
                       ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value""",
                    (key, stored))

    def tearDown(self):
        try:
            self._restore_flags()
        except Exception:  # noqa: BLE001 - 恢复失败不掩盖主清理
            self.conn.rollback()
        for tid in self.tenant_ids:
            try:
                delete_tenant(self.conn, uuid.UUID(tid))
            except Exception:  # noqa: BLE001
                self.conn.rollback()
        for uid in self.user_ids:
            self.conn.execute("DELETE FROM users WHERE id=%s", (uid,))
        self.conn.commit()
        get_flags(self.conn, force=True)
        self.conn.close()

    def _set_flag(self, key: str, value) -> None:
        stored = value if isinstance(value, str) else json.dumps(value)
        self.conn.execute(
            "INSERT INTO sys_flags(key,value) VALUES (%s,CAST(%s AS jsonb)) "
            "ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value", (key, stored))
        self.conn.commit()
        get_flags(self.conn, force=True)

    def _get(self, dashboard=None, license_key=None):
        headers = {}
        if license_key is not None:
            headers["Authorization"] = f"Bearer {license_key}"
        target = dashboard if dashboard is not None else self.dashboard
        return self.client.get(f"/v1/bi/embed/{target}", headers=headers)

    def test_missing_license_401(self):
        r = self.client.get(f"/v1/bi/embed/{self.dashboard}")
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.get_json()["error"]["code"], "missing_license")

    def test_secret_missing_503(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SUPERSET_SECRET_KEY", None)
            os.environ["SUPERSET_BASE_URL"] = "http://superset.local"
            r = self._get(license_key=self.license_key)
        self.assertEqual(r.status_code, 503)
        self.assertEqual(r.get_json()["error"]["code"], "bi_secret_missing")

    def test_not_configured_409(self):
        with mock.patch.dict(os.environ, {"SUPERSET_SECRET_KEY": _SECRET}, clear=False):
            os.environ.pop("SUPERSET_BASE_URL", None)
            self.conn.execute("DELETE FROM sys_flags WHERE key='superset.base_url'")
            self.conn.commit()
            get_flags(self.conn, force=True)
            r = self._get(license_key=self.license_key)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.get_json()["error"]["code"], "bi_not_configured")

    def test_dashboard_not_in_whitelist_404(self):
        with mock.patch.dict(os.environ, {"SUPERSET_SECRET_KEY": _SECRET,
                                          "SUPERSET_BASE_URL": "http://superset.local"},
                             clear=False):
            r = self._get(dashboard=str(uuid.uuid4()), license_key=self.license_key)
        self.assertEqual(r.status_code, 404)
        self.assertEqual(r.get_json()["error"]["code"], "dashboard_not_found")

    def test_success_binds_license_tenant_rls(self):
        from cloud.bi.guest_token import decode_guest_token

        with mock.patch.dict(os.environ, {"SUPERSET_SECRET_KEY": _SECRET,
                                          "SUPERSET_BASE_URL": "http://superset.local"},
                             clear=False):
            r = self._get(license_key=self.license_key)
        self.assertEqual(r.status_code, 200, r.data)
        data = r.get_json()
        self.assertEqual(data["tenant_id"], self.tenant_id)
        self.assertEqual(data["dashboard_id"], self.dashboard)
        self.assertIn(f"/dashboard/{self.dashboard}?standalone=true&guest_token=",
                      data["iframe_url"])
        self.assertIn(f"tenant_id = '{self.tenant_id}'", [c["clause"] for c in data["rls"]])
        token = data["iframe_url"].split("guest_token=", 1)[1]
        claims = decode_guest_token(token, _SECRET)
        self.assertEqual(claims["resources"][0]["id"], self.dashboard)
        self.assertIn(f"tenant_id = '{self.tenant_id}'",
                      [c["clause"] for c in claims["rls"]])


if __name__ == "__main__":
    unittest.main(verbosity=2)
