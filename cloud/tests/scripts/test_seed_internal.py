"""§10.6 内部租户预置测试：幂等创建与完整回退。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from cloud.db import connect  # noqa: E402
from cloud.scripts import seed_internal_tenant as seed_mod  # noqa: E402


class SeedInternalTenantTest(unittest.TestCase):
    def setUp(self):
        self.conn = connect()
        # 确保从干净状态开始
        seed_mod.teardown(self.conn)
        self.email = "ops@fitfeverwear.internal"

    def tearDown(self):
        try:
            seed_mod.teardown(self.conn)
        finally:
            self.conn.close()

    def test_seed_is_idempotent_and_teardown_clean(self):
        r1 = seed_mod.seed(self.conn, owner_email=self.email, with_license=False, dry_run=False)
        self.assertTrue(r1["created"])
        tid = r1["tenant"]["id"]
        self.assertEqual(
            self.conn.execute("SELECT count(*) FROM tenants WHERE id=%s", (tid,)).fetchone()[0], 1
        )
        self.assertEqual(
            self.conn.execute("SELECT status FROM subscriptions WHERE tenant_id=%s", (tid,)).fetchone()[0],
            "active",
        )

        # 第二次调用：不重复创建
        r2 = seed_mod.seed(self.conn, owner_email=self.email, with_license=False, dry_run=False)
        self.assertFalse(r2["created"])
        self.assertEqual(r2["tenant"]["id"], tid)

        # dry-run 不写库
        r3 = seed_mod.seed(self.conn, owner_email="other@example.com", with_license=False, dry_run=True)
        self.assertFalse(r3["created"])
        self.assertIsNone(self.conn.execute(
            "SELECT 1 FROM users WHERE email='other@example.com'").fetchone())

        # 回退：租户、订阅、邀请码、owner 账号全部清掉
        t = seed_mod.teardown(self.conn)
        self.assertTrue(t["removed"])
        self.assertIsNone(self.conn.execute("SELECT 1 FROM tenants WHERE id=%s", (tid,)).fetchone())
        self.assertIsNone(self.conn.execute(
            "SELECT 1 FROM invitations WHERE code='INTERNAL-DOGFOOD'").fetchone())
        self.assertIsNone(self.conn.execute(
            "SELECT 1 FROM users WHERE email=%s", (self.email,)).fetchone())


if __name__ == "__main__":
    unittest.main(verbosity=2)
