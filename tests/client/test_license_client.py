#!/usr/bin/env python3
"""批次 C 客户端许可/埋点回归（总后台清单 §9）。

运行：
    python tests/client/test_license_client.py        # 直接跑
    python -m unittest tests.client.test_license_client -v

覆盖（全部确定性、不依赖外网）：
- off 模式零感知红线：不联网、不建 state/queue 文件、guard 直接放行；
- cloud 激活与在线校验（本地起 HTTP server 扮演授权服务）；
- 离线宽限裁决（在线失败 + grace_until 未来 → 只读放行；无缓存 → 拦截）；
- 套餐版本不足拦截；
- 队列 7 天丢弃、flush 成功才删行、拒绝保留、幂等；
- instance_fp 持久化、_domain_of 解析；
- core.ensure_license guard（off/cloud/warn_only）。

隔离：telemetry.STATE_PATH / QUEUE_PATH / DATA_DIR 全部重定向到临时目录，
真实 data/ 与 config.json 不受影响。
"""
import http.server
import json
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

import telemetry  # noqa: E402
from cryptography.exceptions import InvalidSignature  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

GOOD_TOKEN = "good.token.value"
TRIAL = "trial"
PRO = "pro"


def _iso(dt):
    return dt.isoformat(timespec="seconds")


class _Handler(http.server.BaseHTTPRequestHandler):
    """授权服务桩：verify 认 GOOD_TOKEN，ingest 原样回显。"""

    seen = []

    def log_message(self, *a):  # 静默
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length", "0"))
        body = json.loads(n and self.rfile.read(n) or b"{}")
        type(self).seen.append((self.path, body, dict(self.headers)))
        if self.path.endswith("/v1/license/verify"):
            auth = self.headers.get("Authorization", "")
            ok = auth.lower().startswith("bearer ") and auth.split(" ", 1)[1].strip() == GOOD_TOKEN
            if ok:
                self._json(200, {
                    "ok": True,
                    "license_id": "lic-1",
                    "tenant_id": "ten-1",
                    "plan": {"code": TRIAL, "name": "试用"},
                    "expires_at": "2027-01-01T00:00:00+00:00",
                    "domains": ["example.com"],
                    "quota": {"serp.call": 100},
                    "readonly": False,
                    "grace_until": "",
                })
            else:
                self._json(200, {"ok": False, "error": {"code": "invalid_license"}})
        elif self.path.endswith("/v1/ingest"):
            events = body.get("events") or []
            bad = [e for e in events if str(e.get("metric", "")).startswith("bad.")]
            rejected = [{"event_id": e["event_id"], "reason": "blocked"} for e in bad]
            self._json(200, {
                "accepted": len(events) - len(rejected),
                "duplicates": 0,
                "rejected": rejected,
            })
        else:
            self._json(404, {"error": {"code": "not_found"}})

    def _json(self, code, obj):
        raw = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class _Base(unittest.TestCase):
    """公共夹具：临时数据目录 + 可选的授权服务桩。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self._state_patches = [
            mock.patch.object(telemetry, "STATE_PATH", root / "license_state.json"),
            mock.patch.object(telemetry, "QUEUE_PATH", root / "telemetry_queue.jsonl"),
            mock.patch.object(telemetry, "DATA_DIR", root),
        ]
        for p in self._state_patches:
            p.start()
            self.addCleanup(p.stop)
        telemetry.clear_state()
        self._server = None
        self.base = ""

    # -- 工具 --
    def start_server(self):
        srv = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        def _stop():
            srv.shutdown()
            srv.server_close()

        self.addCleanup(_stop)
        self._server = srv
        self.base = f"http://127.0.0.1:{srv.server_address[1]}"
        return self.base

    def cfg(self, **kw):
        base = {"license_mode": "cloud", "license_token": GOOD_TOKEN}
        base.update(kw)
        return base

    def write_state(self, **kw):
        st = {"token": GOOD_TOKEN, "tenant_id": "ten-1", "license_id": "lic-1",
              "plan": TRIAL, "verified_at": _iso(datetime.now(timezone.utc))}
        st.update(kw)
        telemetry.save_state(st)
        return st

    def read_queue(self):
        if not telemetry.QUEUE_PATH.exists():
            return []
        return [json.loads(ln) for ln in
                telemetry.QUEUE_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]


class TestOffMode(_Base):
    """off（默认）一切 no-op —— 回归红线。"""

    def test_emit_is_noop(self):
        cfg = {"license_mode": "off"}
        self.assertFalse(telemetry.emit("pipeline.done", cfg=cfg))
        self.assertFalse(telemetry.safe_emit("pipeline.done", cfg=cfg))
        self.assertFalse(telemetry.QUEUE_PATH.exists())

    def test_flush_is_noop(self):
        cfg = {"license_mode": "off"}
        self.assertEqual(telemetry.flush(cfg=cfg), (0, 0))
        self.assertFalse(telemetry.QUEUE_PATH.exists())

    def test_guard_passes_without_touching_files(self):
        cfg = {}  # 无 license_mode 键 → 视为 off
        st = telemetry.check_license(cfg=cfg)
        self.assertTrue(st.allowed)
        self.assertEqual(st.mode, "off")
        self.assertFalse(telemetry.STATE_PATH.exists())

    def test_no_network_when_off(self):
        cfg = {}
        with mock.patch("requests.post", side_effect=AssertionError("不该联网")):
            telemetry.check_license(cfg=cfg)
            telemetry.flush(cfg=cfg)
            telemetry.safe_emit("a.b", cfg=cfg)

    def test_ensure_license_off(self):
        import core
        st = core.ensure_license(cfg={})
        self.assertTrue(st.allowed)
        self.assertEqual(st.mode, "off")


class TestCloudVerify(_Base):
    def test_online_verify_ok_and_state_cached(self):
        base = self.start_server()
        cfg = self.cfg(cloud_api_base=base)
        ok, body, err = telemetry.online_verify(GOOD_TOKEN, "www.example.com", cfg=cfg)
        self.assertTrue(ok)
        self.assertEqual(err, "")
        self.assertEqual(body["tenant_id"], "ten-1")

        st = telemetry.refresh(cfg=cfg)
        self.assertTrue(st.allowed)
        self.assertFalse(st.offline)
        self.assertEqual(st.plan, TRIAL)
        cached = telemetry.load_state()
        self.assertEqual(cached["tenant_id"], "ten-1")
        self.assertEqual(cached["plan"], TRIAL)

    def test_online_verify_rejects_bad_token(self):
        base = self.start_server()
        cfg = self.cfg(license_token="bad.token.value", cloud_api_base=base)
        ok, body, err = telemetry.online_verify("bad.token.value", "", cfg=cfg)
        self.assertFalse(ok)
        self.assertIn("invalid_license", err)

    def test_refresh_falls_back_to_grace_when_offline(self):
        grace = _iso(datetime.now(timezone.utc) + timedelta(days=2))
        self.write_state(grace_until=grace, readonly=True)
        cfg = self.cfg(cloud_api_base="http://127.0.0.1:1")  # 不可达端口 → 连接被拒
        st = telemetry.refresh(cfg=cfg)
        self.assertTrue(st.allowed)
        self.assertTrue(st.readonly)
        self.assertTrue(st.offline)
        self.assertEqual(st.grace_until, grace)
        self.assertIn("网络不可达", st.reason)

    def test_refresh_denies_without_cache_or_grace(self):
        cfg = self.cfg(cloud_api_base="http://127.0.0.1:1")
        st = telemetry.refresh(cfg=cfg)
        self.assertFalse(st.allowed)
        self.assertTrue(st.offline)

    def test_guard_blocks_without_license(self):
        cfg = self.cfg(cloud_api_base="http://127.0.0.1:1")
        with self.assertRaises(telemetry.LicenseRequired):
            telemetry.check_license(cfg=cfg)

    def test_guard_plan_rank(self):
        base = self.start_server()
        cfg = self.cfg(cloud_api_base=base)
        telemetry.refresh(cfg=cfg)  # server 返回 plan=trial
        st = telemetry.check_license(TRIAL, cfg=cfg)
        self.assertEqual(st.plan, TRIAL)
        with self.assertRaises(telemetry.LicenseRequired):
            telemetry.check_license(PRO, cfg=cfg)  # trial(1) < pro(2)

    def test_ensure_license_cloud_ok(self):
        import core
        base = self.start_server()
        cfg = self.cfg(cloud_api_base=base)
        st = core.ensure_license(cfg=cfg)
        self.assertTrue(st.allowed)
        self.assertEqual(st.plan, TRIAL)

    def test_ensure_license_warn_only(self):
        import core
        cfg = self.cfg(cloud_api_base="http://127.0.0.1:1")  # 不可达 → 无许可
        st = core.ensure_license(cfg=cfg, warn_only=True)
        self.assertFalse(st.allowed)
        with self.assertRaises(core.LicenseRequired):
            core.ensure_license(cfg=cfg)


class TestQueue(_Base):
    def _seed_queue(self, rows):
        telemetry.QUEUE_PATH.parent.mkdir(parents=True, exist_ok=True)
        telemetry.QUEUE_PATH.write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
            encoding="utf-8",
        )

    def _row(self, metric, ts=None):
        return {
            "event_id": f"evt-{metric}-{ts or 'now'}",
            "ts": ts or _iso(datetime.now(timezone.utc)),
            "category": "lifecycle",
            "metric": metric,
            "value": 1,
            "site_domain": "example.com",
            "meta": {},
        }

    def test_emit_writes_row_with_tenant(self):
        base = self.start_server()
        telemetry.refresh(cfg=self.cfg(cloud_api_base=base))
        self.assertTrue(telemetry.emit("pipeline.done", 3, {"a": 1},
                                        cfg=self.cfg(cloud_api_base=base)))
        rows = self.read_queue()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["tenant_id"], "ten-1")
        self.assertEqual(rows[0]["license_id"], "lic-1")
        self.assertEqual(rows[0]["site_domain"], "")
        self.assertEqual(rows[0]["value"], 3)

    def test_emit_skips_without_tenant(self):
        cfg = self.cfg()
        self.assertFalse(telemetry.emit("x.y", cfg=cfg))  # 无 state 缓存 → 无 tenant
        self.assertFalse(telemetry.QUEUE_PATH.exists())

    def test_flush_success_removes_rows_and_is_idempotent(self):
        base = self.start_server()
        cfg = self.cfg(cloud_api_base=base)
        telemetry.refresh(cfg=cfg)
        self._seed_queue([self._row("a.b"), self._row("c.d")])
        sent, remaining = telemetry.flush(cfg=cfg)
        self.assertEqual((sent, remaining), (2, 0))
        self.assertEqual(self.read_queue(), [])
        self.assertEqual(telemetry.flush(cfg=cfg), (0, 0))

    def test_flush_payload_contract_and_bearer(self):
        base = self.start_server()
        cfg = self.cfg(cloud_api_base=base)
        telemetry.refresh(cfg=cfg)
        self._seed_queue([self._row("a.b")])
        telemetry.flush(cfg=cfg)
        path, body, headers = _Handler.seen[-1]
        self.assertTrue(path.endswith("/v1/ingest"))
        self.assertEqual(body["instance_fp"], telemetry.instance_fp())
        ev = body["events"][0]
        self.assertEqual(sorted(ev), ["category", "event_id", "meta", "metric",
                                      "site_domain", "ts", "value"])
        self.assertEqual(headers.get("Authorization"), f"Bearer {GOOD_TOKEN}")

    def test_flush_keeps_rows_when_rejected(self):
        base = self.start_server()
        cfg = self.cfg(cloud_api_base=base)
        telemetry.refresh(cfg=cfg)
        self._seed_queue([self._row("bad.metric")])
        sent, remaining = telemetry.flush(cfg=cfg)
        self.assertEqual((sent, remaining), (0, 1))
        self.assertEqual(len(self.read_queue()), 1)

    def test_flush_drops_expired_rows(self):
        base = self.start_server()
        cfg = self.cfg(cloud_api_base=base)
        telemetry.refresh(cfg=cfg)
        old = _iso(datetime.now(timezone.utc) - timedelta(days=8))
        fresh = self._row("new.metric")
        self._seed_queue([self._row("old.metric", ts=old), fresh])
        sent, remaining = telemetry.flush(cfg=cfg)
        self.assertEqual(sent, 1)       # 只发未超龄的
        self.assertEqual(remaining, 0)  # 超龄行被丢弃
        self.assertEqual(self.read_queue(), [])

    def test_flush_network_failure_keeps_queue(self):
        cfg = self.cfg(cloud_api_base="http://127.0.0.1:1")
        telemetry.refresh(cfg=cfg)
        self._seed_queue([self._row("a.b")])
        sent, remaining = telemetry.flush(cfg=cfg)
        self.assertEqual((sent, remaining), (0, 1))
        self.assertEqual(len(self.read_queue()), 1)


class TestMisc(_Base):
    def test_instance_fp_persists(self):
        a = telemetry.instance_fp()
        b = telemetry.instance_fp()
        self.assertEqual(a, b)
        self.assertRegex(a, r"^[0-9a-f]{16}$")
        self.assertTrue((Path(telemetry.DATA_DIR) / "runtime" / "instance.json").exists())

    def test_domain_of(self):
        cases = {
            "https://www.example.com/path": "example.com",
            "http://example.com": "example.com",
            "sc-domain:example.com": "example.com",
            "WWW.Example.COM": "example.com",
            "not a url": "",
        }
        for raw, want in cases.items():
            self.assertEqual(telemetry._domain_of(raw), want, raw)

    def test_local_verify_roundtrip(self):
        from cloud.license import crypto
        key = Ed25519PrivateKey.generate()
        token = crypto.sign({"lic": "x", "exp": 9999999999}, key=key)
        pem = crypto.public_key_pem(key)
        claims = telemetry.local_verify(token, pem)
        self.assertEqual(claims["lic"], "x")
        # 篡改签名必须被拒
        bad = token[:-2] + ("AA" if not token.endswith("AA") else "BB")
        with self.assertRaises(InvalidSignature):
            telemetry.local_verify(bad, pem)

    def test_set_license_fields(self):
        import config_store
        cfg = {}
        config_store.set_license_fields(cfg, token="t1", mode="cloud", api_base="http://x")
        self.assertEqual(config_store.get_license_config(cfg)["token"], "t1")
        self.assertEqual(config_store.get_license_config(cfg)["mode"], "cloud")
        # None 键不动
        config_store.set_license_fields(cfg, mode="off")
        self.assertEqual(cfg["license_token"], "t1")
        self.assertEqual(cfg["license_mode"], "off")


if __name__ == "__main__":
    unittest.main(verbosity=2)

