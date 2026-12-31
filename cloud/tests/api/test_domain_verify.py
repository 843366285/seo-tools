"""§6.6 自定义域名 DNS TXT 校验：token 生成/轮换、check/refresh 状态回写。"""
from __future__ import annotations

import sys
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from cloud.branding import (BrandError, check_custom_domain, effective,  # noqa: E402
                            get_platform, get_tenant, refresh_domain_status,
                            set_platform, set_tenant)
from cloud.db import connect, fetchone  # noqa: E402
from cloud.invitations import open_account  # noqa: E402
from cloud.scripts.privacy_requests import delete_tenant  # noqa: E402

_BRAND_KEYS = [f"brand.{k}" for k in
               ("name", "tagline", "logo_url", "primary_color", "home_url",
                "signup_headline")]


class DomainVerifyTest(unittest.TestCase):
    def setUp(self):
        self.conn = connect()
        self.tenant_id = None
        self.user_ids: list[str] = []

    def tearDown(self):
        try:
            if self.tenant_id:
                delete_tenant(self.conn, uuid.UUID(self.tenant_id))
            for uid in self.user_ids:
                self.conn.execute("DELETE FROM users WHERE id=%s", (uid,))
            for key in _BRAND_KEYS:
                self.conn.execute("DELETE FROM sys_flags WHERE key=%s", (key,))
            self.conn.commit()
        finally:
            self.conn.close()

    def _new_tenant(self) -> str:
        plan = fetchone(self.conn, "SELECT id FROM plans WHERE code='trial'")
        info = open_account(self.conn,
                            email=f"dom-{uuid.uuid4().hex[:8]}@example.com",
                            plan_id=str(plan["id"]), source="script")
        self.conn.commit()
        self.tenant_id = info["tenant_id"]
        self.user_ids.append(info["user_id"])
        return self.tenant_id

    @staticmethod
    def _txt_answer(values):
        rdata = SimpleNamespace(strings=[v.encode() for v in values])
        return [rdata]

    def test_set_tenant_issues_and_rotates_token(self):
        tid = self._new_tenant()
        first = set_tenant(self.conn, tenant_id=tid,
                           fields={"custom_domain": "agency.example.com"})
        self.conn.commit()
        self.assertEqual(first["domain_status"], "pending")
        self.assertTrue(first["verify_token"])
        second = set_tenant(self.conn, tenant_id=tid,
                            fields={"brand_name": "Agency"})
        self.conn.commit()
        self.assertEqual(second["verify_token"], first["verify_token"])  # 未换域名不轮换
        third = set_tenant(self.conn, tenant_id=tid,
                           fields={"custom_domain": "other.example.com"})
        self.conn.commit()
        self.assertNotEqual(third["verify_token"], first["verify_token"])
        self.assertEqual(third["domain_status"], "pending")

    def test_check_match_mismatch_missing(self):
        import dns.resolver

        with mock.patch("dns.resolver.resolve",
                        return_value=self._txt_answer(["tok-abc"])):
            ok = check_custom_domain("agency.example.com", "tok-abc")
        self.assertEqual(ok["status"], "verified")
        with mock.patch("dns.resolver.resolve",
                        return_value=self._txt_answer(["tok-other"])):
            bad = check_custom_domain("agency.example.com", "tok-abc")
        self.assertEqual(bad["status"], "failed")
        with mock.patch("dns.resolver.resolve",
                        side_effect=dns.resolver.NXDOMAIN("no")):
            miss = check_custom_domain("agency.example.com", "tok-abc")
        self.assertEqual(miss["status"], "pending")
        self.assertEqual(miss["record"], "_ffverify.agency.example.com")

    def test_refresh_updates_status_and_audit(self):
        tid = self._new_tenant()
        row = set_tenant(self.conn, tenant_id=tid,
                         fields={"custom_domain": "live.example.com"})
        self.conn.commit()
        with mock.patch("dns.resolver.resolve",
                        return_value=self._txt_answer([row["verify_token"]])):
            result = refresh_domain_status(conn=self.conn, tenant_id=tid)
        self.conn.commit()
        self.assertEqual(result["domain_status"], "verified")
        self.assertEqual(get_tenant(self.conn, tid)["domain_status"], "verified")
        # verified 后才作为可信域名对外输出
        self.assertEqual(effective(self.conn, tenant_id=tid)["verified_custom_domain"],
                         "live.example.com")
        audit = fetchone(self.conn,
                         "SELECT action FROM audit_logs WHERE target_id=%s "
                         "AND action='tenant.domain'", (tid,))
        self.assertIsNotNone(audit)

    def test_refresh_without_domain_400(self):
        tid = self._new_tenant()
        with self.assertRaises(BrandError) as ctx:
            refresh_domain_status(conn=self.conn, tenant_id=tid)
        self.assertEqual(ctx.exception.code, "domain_missing")

    def test_platform_page_roundtrip(self):
        # 后台页读写都走 set_platform/get_platform，这里验证字段级归一与审计
        updated = set_platform(self.conn, fields={"name": "Acme Cloud"},
                               actor_label="tester")
        self.conn.commit()
        self.assertEqual(updated["name"], "Acme Cloud")
        self.assertEqual(get_platform(self.conn)["name"], "Acme Cloud")
        audit = fetchone(self.conn, "SELECT action FROM audit_logs "
                                   "WHERE actor_label='tester' AND action='brand.platform'")
        self.assertIsNotNone(audit)
        set_platform(self.conn, fields={"name": "FitFeverwear Cloud"},
                     actor_label="tester")
        self.conn.commit()


if __name__ == "__main__":
    unittest.main(verbosity=2)
