"""§2.5 设备/实例指纹限领：同码不同设备超限拒绝，同设备不重复计数。"""
from __future__ import annotations

import sys
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from cloud.db import connect  # noqa: E402
from cloud.invitations import InvitationError, generate, redeem  # noqa: E402
from cloud.scripts.privacy_requests import delete_tenant  # noqa: E402


class DeviceLimitTest(unittest.TestCase):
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

    def _gen(self, device_limit: int) -> str:
        code = generate(self.conn, max_activations=10, per_email_limit=1,
                        device_limit=device_limit, count=1,
                        prefix=f"DEV{uuid.uuid4().hex[:6]}")[0]["code"]
        self.codes.append(code)
        return code

    def _redeem(self, code: str, email: str, device_fp: str) -> dict:
        r = redeem(self.conn, code=code, email=email, domains=["dev.example.com"],
                   instance_fp=device_fp, device_fp=device_fp)
        self.tenant_ids.append(r["tenant_id"])
        self.user_ids.append(r["user_id"])
        return r

    def test_same_device_not_double_counted(self):
        code = self._gen(device_limit=1)
        self._redeem(code, "a1@example.com", "fp-A")
        # 同一设备、新邮箱 → 仍在上限内
        self._redeem(code, "a2@example.com", "fp-A")

    def test_new_device_over_limit_rejected(self):
        code = self._gen(device_limit=1)
        self._redeem(code, "b1@example.com", "fp-A")
        with self.assertRaises(InvitationError) as ctx:
            self._redeem(code, "b2@example.com", "fp-B")
        self.assertEqual(ctx.exception.code, "too_many_devices")
        self.assertEqual(ctx.exception.http_status, 409)

    def test_device_limit_zero_unlimited(self):
        code = self._gen(device_limit=0)
        for i, fp in enumerate(("fp-1", "fp-2", "fp-3")):
            self._redeem(code, f"c{i}@example.com", fp)

    def test_empty_device_fp_skips_check(self):
        code = self._gen(device_limit=1)
        self._redeem(code, "d1@example.com", "")
        # 未带指纹的调用不参与判定（兼容旧客户端）
        self._redeem(code, "d2@example.com", "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
