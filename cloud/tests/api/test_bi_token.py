"""§6.7 Superset guest token：签发/校验、RLS 注入与参数校验。"""
from __future__ import annotations

import sys
import time
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from cloud.bi.guest_token import (BITokenError, build_guest_token,  # noqa: E402
                                 decode_guest_token)

SECRET = "unit-test-secret-key-0123456789-abcdefghijklmnop"
DASH = "3f2b8e40-1c2d-4e5a-9b6f-0a1b2c3d4e5f"


class GuestTokenTest(unittest.TestCase):
    def test_payload_shape_and_expiry(self):
        info = build_guest_token(dashboard_id=DASH, secret=SECRET, ttl_seconds=600)
        p = info["payload"]
        self.assertEqual(p["resources"], [{"type": "dashboard", "id": DASH}])
        self.assertEqual(p["user"]["username"], "bi-guest")
        self.assertLessEqual(p["exp"] - int(time.time()), 600)
        self.assertGreaterEqual(p["exp"] - int(time.time()), 595)
        decoded = decode_guest_token(info["token"], SECRET)
        self.assertEqual(decoded["resources"][0]["id"], DASH)

    def test_numeric_dashboard_accepted(self):
        info = build_guest_token(dashboard_id="12345", secret=SECRET)
        self.assertEqual(info["payload"]["resources"][0]["id"], "12345")

    def test_tenant_rls_injected_and_ordered_last(self):
        tid = str(uuid.uuid4())
        info = build_guest_token(dashboard_id=DASH, secret=SECRET,
                                 tenant_id=tid,
                                 rls_clauses=["status = 'active'"])
        clauses = [r["clause"] for r in info["payload"]["rls"]]
        self.assertEqual(clauses, ["status = 'active'", f"tenant_id = '{tid}'"])

    def test_tampered_or_wrong_secret_rejected(self):
        info = build_guest_token(dashboard_id=DASH, secret=SECRET)
        with self.assertRaises(BITokenError) as ctx:
            decode_guest_token(info["token"], "other-secret-key-99999999")
        self.assertEqual(ctx.exception.code, "invalid_token")
        with self.assertRaises(BITokenError):
            decode_guest_token(info["token"][:-2] + "xx", SECRET)

    def test_missing_secret_and_weak_secret_rejected(self):
        with self.assertRaises(BITokenError) as ctx:
            build_guest_token(dashboard_id=DASH, secret="")
        self.assertEqual(ctx.exception.code, "missing_secret")
        with self.assertRaises(BITokenError):
            build_guest_token(dashboard_id=DASH, secret="short")

    def test_bad_inputs_rejected(self):
        with self.assertRaises(BITokenError) as ctx:
            build_guest_token(dashboard_id="not-a-dashboard", secret=SECRET)
        self.assertEqual(ctx.exception.code, "invalid_dashboard")
        with self.assertRaises(BITokenError) as ctx:
            build_guest_token(dashboard_id=DASH, secret=SECRET,
                              tenant_id="not-uuid")
        self.assertEqual(ctx.exception.code, "invalid_tenant")
        with self.assertRaises(BITokenError) as ctx:
            build_guest_token(dashboard_id=DASH, secret=SECRET,
                              rls_clauses=["x = 1; DROP TABLE y"])
        self.assertEqual(ctx.exception.code, "invalid_rls")


if __name__ == "__main__":
    unittest.main(verbosity=2)
