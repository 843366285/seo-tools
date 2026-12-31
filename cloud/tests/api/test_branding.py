"""§6.6 白标：平台默认 + 租户覆盖、校验、公开端点与注入脚本。"""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from cloud.api.app import create_app  # noqa: E402
from cloud.branding import BrandError, effective, set_platform, set_tenant  # noqa: E402
from cloud.db import connect, fetchone  # noqa: E402
from cloud.flags import get_flags  # noqa: E402
from cloud.invitations import open_account  # noqa: E402
from cloud.scripts import whitelabel_apply  # noqa: E402
from cloud.scripts.privacy_requests import delete_tenant  # noqa: E402

_BRAND_KEYS = [f"brand.{k}" for k in
               ("name", "tagline", "logo_url", "primary_color", "home_url",
                "signup_headline")]


class BrandingTest(unittest.TestCase):
    def setUp(self):
        self.conn = connect()
        self.app = create_app(dsn=None)
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()
        self.tenant_ids: list[str] = []
        self.user_ids: list[str] = []

    def tearDown(self):
        try:
            for tid in self.tenant_ids:
                delete_tenant(self.conn, uuid.UUID(tid))
            for uid in self.user_ids:
                self.conn.execute("DELETE FROM users WHERE id=%s", (uid,))
            # 还原平台品牌 flags（测试写入的键直接删掉，回到 DEFAULTS）
            for key in _BRAND_KEYS:
                self.conn.execute("DELETE FROM sys_flags WHERE key=%s", (key,))
            self.conn.commit()
            get_flags(self.conn, force=True)
        finally:
            self.conn.close()

    def _new_tenant(self, email: str) -> dict:
        plan = fetchone(self.conn, "SELECT id FROM plans WHERE code='trial'")
        info = open_account(self.conn, email=email, plan_id=str(plan["id"]),
                            source="script")
        self.conn.commit()
        self.tenant_ids.append(info["tenant_id"])
        self.user_ids.append(info["user_id"])
        return info

    def test_platform_defaults_and_public_endpoint(self):
        got = effective(self.conn)
        self.assertEqual(got["name"], "FitFeverwear Cloud")
        self.assertEqual(got["primary_color"], "#0f766e")
        self.assertIsNone(got["verified_custom_domain"])
        r = self.client.get("/v1/brand")
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertEqual(body["name"], "FitFeverwear Cloud")
        self.assertNotIn("custom_domain", body)  # 平台层无租户上下文

    def test_set_platform_validates_and_audits(self):
        updated = set_platform(
            self.conn,
            fields={"name": "Agency SEO Cloud", "primary_color": "#1f2937",
                    "logo_url": "https://cdn.example.com/logo.svg"},
        )
        self.assertEqual(updated["name"], "Agency SEO Cloud")
        self.assertEqual(updated["primary_color"], "#1f2937")
        row = fetchone(self.conn,
                       "SELECT action FROM audit_logs WHERE action='brand.platform'")
        self.assertIsNotNone(row)

        with self.assertRaises(BrandError) as ctx:
            set_platform(self.conn, fields={"primary_color": "red"})
        self.assertEqual(ctx.exception.code, "invalid_primary_color")
        with self.assertRaises(BrandError) as ctx:
            set_platform(self.conn, fields={"logo_url": "ftp://x/y.png"})
        self.assertEqual(ctx.exception.code, "invalid_logo_url")
        with self.assertRaises(BrandError) as ctx:
            set_platform(self.conn, fields={"mystery": "x"})
        self.assertEqual(ctx.exception.code, "bad_field")

    def test_tenant_override_merge_and_verified_domain(self):
        info = self._new_tenant(f"brand-{uuid.uuid4().hex[:8]}@example.com")
        tid = info["tenant_id"]
        set_tenant(self.conn, tenant_id=tid,
                   fields={"brand_name": "客户品牌", "primary_color": "#112233"})
        merged = effective(self.conn, tenant_id=tid)
        # 合并逻辑把租户 brand_name 放进 name 字段
        self.assertEqual(merged["name"], "客户品牌")
        self.assertEqual(merged["primary_color"], "#112233")
        self.assertIsNone(merged["verified_custom_domain"])

        set_tenant(self.conn, tenant_id=tid,
                   fields={"custom_domain": "app.client.com"})
        self.assertEqual(effective(self.conn, tenant_id=tid)["domain_status"], "pending")
        self.conn.execute(
            "UPDATE tenant_branding SET domain_status='verified' WHERE tenant_id=%s",
            (tid,))
        self.conn.commit()
        merged = effective(self.conn, tenant_id=tid)
        self.assertEqual(merged["verified_custom_domain"], "app.client.com")

    def test_tenant_missing_and_bad_fields(self):
        with self.assertRaises(BrandError) as ctx:
            set_tenant(self.conn, tenant_id=str(uuid.uuid4()),
                       fields={"brand_name": "x"})
        self.assertEqual(ctx.exception.code, "tenant_not_found")
        self.assertEqual(ctx.exception.http_status, 404)
        info = self._new_tenant(f"brand-bad-{uuid.uuid4().hex[:8]}@example.com")
        with self.assertRaises(BrandError) as ctx:
            set_tenant(self.conn, tenant_id=info["tenant_id"],
                       fields={"custom_domain": "not a host"})
        self.assertEqual(ctx.exception.code, "invalid_custom_domain")
        with self.assertRaises(BrandError) as ctx:
            set_tenant(self.conn, tenant_id=info["tenant_id"], fields={})
        self.assertEqual(ctx.exception.code, "empty")

    def _run_apply(self, argv: list[str]) -> tuple[int, dict]:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = whitelabel_apply.main(argv)
        return rc, json.loads(buf.getvalue())

    @staticmethod
    def _txt_answer(values):
        return [SimpleNamespace(strings=[v.encode() for v in values])]

    def test_whitelabel_apply_verify_domain_verified(self):
        import dns.resolver

        info = self._new_tenant(f"wl-verify-{uuid.uuid4().hex[:8]}@example.com")
        tid = info["tenant_id"]
        row = set_tenant(self.conn, tenant_id=tid,
                         fields={"custom_domain": "live.example.com"})
        self.conn.commit()
        argv = ["--tenant-id", tid, "--tenant-json",
                json.dumps({"custom_domain": "live.example.com"}),
                "--verify-domain"]
        with mock.patch("dns.resolver.resolve",
                        return_value=self._txt_answer([row["verify_token"]])):
            rc, out = self._run_apply(argv)
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["domain_status"], "verified")
        self.assertEqual(out["domain_check"]["domain_status"], "verified")
        self.assertEqual(out["verified_custom_domain"], "live.example.com")

    def test_whitelabel_apply_verify_domain_pending(self):
        import dns.resolver

        info = self._new_tenant(f"wl-pending-{uuid.uuid4().hex[:8]}@example.com")
        tid = info["tenant_id"]
        set_tenant(self.conn, tenant_id=tid,
                   fields={"custom_domain": "pending.example.com"})
        self.conn.commit()
        argv = ["--tenant-id", tid, "--tenant-json",
                json.dumps({"custom_domain": "pending.example.com"}),
                "--verify-domain"]
        with mock.patch("dns.resolver.resolve",
                        side_effect=dns.resolver.NXDOMAIN("no")):
            rc, out = self._run_apply(argv)
        self.assertEqual(rc, 2)
        self.assertEqual(out["domain_status"], "pending")
        self.assertIsNone(out["verified_custom_domain"])

    def test_whitelabel_apply_cli(self):
        env = {**os.environ, "BRAND_NAME": "CLI Brand", "BRAND_PRIMARY_COLOR": "#000000"}
        proc = subprocess.run(
            [sys.executable, "-m", "cloud.scripts.whitelabel_apply", "--from-env"],
            capture_output=True, text=True, env=env,
            cwd=str(Path(__file__).resolve().parents[3]),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out["name"], "CLI Brand")
        self.assertEqual(out["primary_color"], "#000000")


if __name__ == "__main__":
    unittest.main(verbosity=2)
