"""§6.4 租户管理：详情聚合、运营备注、data/profiles 平移与路径安全。"""
from __future__ import annotations

import sys
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from cloud.db import connect  # noqa: E402
from cloud.invitations import generate, redeem  # noqa: E402
from cloud.scripts.privacy_requests import delete_tenant  # noqa: E402
from cloud.tenants import TenantError, get_detail, link_profile, profile_path, set_note  # noqa: E402


class TenantsTest(unittest.TestCase):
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

    def _open(self, domains: list[str]) -> dict:
        code = generate(self.conn, max_activations=1, prefix=f"TN{uuid.uuid4().hex[:6]}")[0]["code"]
        self.codes.append(code)
        r = redeem(self.conn, code=code, email=f"{uuid.uuid4().hex[:8]}@example.com",
                   domains=domains)
        self.tenant_ids.append(r["tenant_id"])
        self.user_ids.append(r["user_id"])
        self.conn.commit()
        return r

    def test_detail_and_note(self):
        r = self._open(["acme.example.com"])
        d = get_detail(self.conn, r["tenant_id"])
        self.assertEqual(d["tenant_id"], r["tenant_id"])
        self.assertEqual(d["members"][0]["role"], "owner")
        self.assertIsNotNone(d["subscription"])
        self.assertEqual([l["domains"] for l in d["licenses"]], [["acme.example.com"]])
        self.assertIn("serp.call", d["quota"])
        self.assertIsNone(d["profile"])

        set_note(self.conn, tenant_id=r["tenant_id"], note="重点客户，优先支持")
        self.conn.commit()
        self.assertEqual(get_detail(self.conn, r["tenant_id"])["note"], "重点客户，优先支持")
        audits = self.conn.execute(
            "SELECT action FROM audit_logs WHERE target_type='tenant' AND action='tenant.note'"
        ).fetchall()
        self.assertTrue(audits)

    def test_link_profile_auto_by_domain(self):
        r = self._open(["fitfeverwear.com"])  # data/profiles/fitfeverwear.com.json 存在
        res = link_profile(self.conn, tenant_id=r["tenant_id"])
        self.conn.commit()
        self.assertEqual(res["profile_file"], "fitfeverwear.com.json")
        self.assertIn("fitfeverwear.com", res["site_url"])
        d = get_detail(self.conn, r["tenant_id"])
        self.assertEqual(d["profile"]["profile_file"], "fitfeverwear.com.json")

    def test_link_profile_missing_and_unsafe(self):
        r = self._open(["not-exist.example.com"])
        with self.assertRaises(TenantError) as ctx:
            link_profile(self.conn, tenant_id=r["tenant_id"])
        self.assertEqual(ctx.exception.code, "profile_not_found")
        self.conn.rollback()
        with self.assertRaises(TenantError) as ctx2:
            link_profile(self.conn, tenant_id=r["tenant_id"], profile_file="../../etc/passwd")
        self.assertEqual(ctx2.exception.code, "invalid_profile")
        self.conn.rollback()
        # 穿越一律定位不到实体文件
        self.assertIsNone(profile_path("../../etc/passwd"))
        self.assertIsNone(profile_path("/etc/passwd"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
