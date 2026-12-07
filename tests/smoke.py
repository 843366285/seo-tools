#!/usr/bin/env python3
"""打包前冒烟测试：python tests/smoke.py（标准库 unittest，无需 pytest）。

覆盖稳定性修复的回归点：GSC 凭据可用性、端口登记、看门狗端口解析、
Web 关键路径（健康/脱敏/回调地址）、档案只读往返。
只读为主，不写站点、不改真实配置；依赖外网或耗额度的用例不纳入。
"""
import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


class TestGscCreds(unittest.TestCase):
    def test_oauth_or_sa(self):
        import core
        # OAuth token 存在 → 即便 SA 路径不存在也放行
        self.assertTrue(core.gsc_creds_available(str(ROOT / "no-such-sa.json")))
        orig = core.OAUTH_TOKEN_DEFAULT
        try:
            core.OAUTH_TOKEN_DEFAULT = Path("X:/definitely-missing-token.json")
            # 两者都不存在 → 拒绝
            self.assertFalse(core.gsc_creds_available(str(ROOT / "no-such-sa.json")))
            # SA 文件存在即放行（用本文件占位）
            self.assertTrue(core.gsc_creds_available(__file__))
        finally:
            core.OAUTH_TOKEN_DEFAULT = orig


class TestPortState(unittest.TestCase):
    def test_roundtrip_and_pid(self):
        import runtime_paths as rp
        try:
            rp.write_port_state(59999, os.getpid())
            st = rp.read_port_state()
            self.assertEqual(st["port"], 59999)
            self.assertTrue(rp.pid_alive(os.getpid()))
            self.assertFalse(rp.pid_alive(0))
        finally:
            rp.clear_port_state()
        self.assertIsNone(rp.read_port_state())


class TestWatchdogResolve(unittest.TestCase):
    def test_prefers_registry(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import watchdog
        import runtime_paths as rp
        try:
            rp.write_port_state(59998, os.getpid())
            self.assertEqual(watchdog.resolve_port(0), 59998)
            self.assertEqual(watchdog.resolve_port(5001), 5001)
        finally:
            rp.clear_port_state()
        self.assertEqual(watchdog.resolve_port(0), 5000)


class TestWebSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import app as appmod
        appmod.app.config["TESTING"] = True
        cls.client = appmod.app.test_client()

    def test_health(self):
        r = self.client.get("/api/health")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.get_json()["ok"])

    def test_config_masks_secrets(self):
        r = self.client.get("/api/config")
        self.assertEqual(r.status_code, 200)
        cfg = r.get_json()
        for k in ("gcp_sa_credentials", "wc_consumer_secret_rw"):
            v = str(cfg.get(k, ""))
            self.assertTrue(v == "" or "****" in v, f"{k} 未脱敏")

    def test_redirect_uri_follows_host(self):
        import app as appmod
        with appmod.app.test_request_context(
                "http://127.0.0.1:5007/api/gsc/oauth/start", method="POST"):
            uri = appmod._gsc_redirect_uri()
        self.assertEqual(uri, "http://127.0.0.1:5007/api/gsc/oauth/callback")


class TestProfileReadonly(unittest.TestCase):
    def test_export_active_profile_is_json(self):
        import config_store
        name = config_store.get_active_name()
        if not name:
            self.skipTest("无激活档案")
        cfg = json.loads(config_store.export_profile(name))
        self.assertIn("wp_url", cfg)


if __name__ == "__main__":
    unittest.main(verbosity=2)
