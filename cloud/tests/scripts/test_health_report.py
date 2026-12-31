"""§10.4 健康巡检测试：指标新鲜度、聚合差异、webhook 与退出码。"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
import uuid
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from cloud.db import connect  # noqa: E402
from cloud.scripts import health_report as hr  # noqa: E402


def _synthetic_event(conn, tenant: uuid.UUID, day: date, metric: str, value: float) -> None:
    conn.execute(
        """INSERT INTO events(id, event_id, tenant_id, instance_fp, ts, category, metric, value, meta)
           VALUES (%s, %s, %s, 'health-report-test', %s::timestamptz, 'quality', %s, %s, '{}'::jsonb)""",
        (uuid.uuid4().int % 10**9, uuid.uuid4(), tenant,
         f"{day.isoformat()}T12:00:00+00", metric, value),
    )


class _FakeClockConn:
    """只为 check_clock 提供 SELECT now() 的假连接。"""

    def __init__(self, dt: datetime):
        self.dt = dt

    def execute(self, *a):  # noqa: ARG002
        return self

    def fetchone(self):
        return (self.dt,)


def _cleanup(conn, tenant: uuid.UUID) -> None:
    conn.execute("DELETE FROM events WHERE tenant_id=%s AND instance_fp='health-report-test'", (tenant,))
    conn.execute("DELETE FROM daily_metrics WHERE tenant_id=%s", (tenant,))
    conn.execute("DELETE FROM ingest_dedup WHERE tenant_id=%s", (tenant,))


class HealthReportTest(unittest.TestCase):
    def setUp(self):
        self.conn = connect()
        self.tenant = uuid.uuid4()

    def tearDown(self):
        try:
            _cleanup(self.conn, self.tenant)
            # 孤儿事件用例用的是不存在的租户，按指纹兜底清理
            self.conn.execute("DELETE FROM events WHERE instance_fp='health-report-test'")
            self.conn.commit()
        finally:
            self.conn.close()

    def _metric_day(self, days_ago: int) -> date:
        return date.today() - timedelta(days=days_ago)

    def test_fresh_metric_day_passes(self):
        d = self._metric_day(1)
        self.conn.execute("INSERT INTO daily_metrics(tenant_id, day, metric, value) VALUES (%s,%s,'serp.call',1)",
                          (self.tenant, d))
        self.conn.commit()
        c = hr.check_metrics_freshness(self.conn, max_age_days=1)
        self.assertTrue(c["ok"])
        self.assertEqual(c["value"], 1)  # 昨天 → 1 天前，阈值内

    def test_stale_metric_day_flagged(self):
        d = self._metric_day(5)
        self.conn.execute("INSERT INTO daily_metrics(tenant_id, day, metric, value) VALUES (%s,%s,'serp.call',1)",
                          (self.tenant, d))
        self.conn.commit()
        c = hr.check_metrics_freshness(self.conn, max_age_days=1)
        self.assertFalse(c["ok"])
        self.assertEqual(c["value"], 5)

    def test_aggregate_diff_matches_and_mismatch(self):
        d = self._metric_day(2)
        _synthetic_event(self.conn, self.tenant, d, "ai.article", 3)
        self.conn.execute("INSERT INTO daily_metrics(tenant_id, day, metric, value) VALUES (%s,%s,'ai.article',3)",
                          (self.tenant, d))
        self.conn.commit()
        ok_c = hr.check_aggregate_diff(self.conn, d)
        self.assertTrue(ok_c["ok"], ok_c)

        self.conn.execute("UPDATE daily_metrics SET value=99 WHERE tenant_id=%s AND day=%s",
                          (self.tenant, d))
        self.conn.commit()
        bad_c = hr.check_aggregate_diff(self.conn, d)
        self.assertFalse(bad_c["ok"])
        self.assertIn(f"{self.tenant}:ai.article", bad_c["value"])

    def test_build_report_shape(self):
        d = self._metric_day(1)
        _synthetic_event(self.conn, self.tenant, d, "serp.call", 1)
        self.conn.execute("INSERT INTO daily_metrics(tenant_id, day, metric, value) VALUES (%s,%s,'serp.call',1)",
                          (self.tenant, d))
        self.conn.commit()
        with tempfile.TemporaryDirectory() as tmp:
            backup = Path(tmp) / "backups"
            backup.mkdir()
            (backup / "x.dump").write_bytes(b"x")  # 让备份检查通过
            report = hr.build_report(
                api_base="", deep=True,
                backup_dir=backup, archive_dir=Path(tmp) / "archive",
                metrics_max_age_days=1, orphan_window_days=None,
                scheduled_task_names=None,
            )
        names = {c["name"] for c in report["checks"]}
        self.assertEqual(names, {"db", "api", "metrics", "aggregate_lag", "dedup",
                                 "clock", "autostart", "aggregate_diff", "backup", "archive", "disk"})
        by_name = {c["name"]: c for c in report["checks"]}
        self.assertTrue(by_name["metrics"]["ok"])
        self.assertTrue(by_name["clock"]["ok"])
        self.assertTrue(by_name["aggregate_diff"]["ok"])
        self.assertIsNone(by_name["api"]["ok"])  # 未配置 API_BASE_URL → 跳过
        self.assertIsNone(by_name["archive"]["ok"])  # 无归档 → 跳过

    def test_orphan_events_flagged_and_cleared(self):
        ghost = uuid.uuid4()
        _synthetic_event(self.conn, ghost, date.today(), "serp.call", 1)
        self.conn.commit()
        c = hr.check_orphan_events(self.conn)
        self.assertFalse(c["ok"])
        self.assertEqual(c["value"], 1)

        self.conn.execute("DELETE FROM events WHERE tenant_id=%s", (ghost,))
        self.conn.commit()
        ok_c = hr.check_orphan_events(self.conn)
        self.assertTrue(ok_c["ok"])

    def test_build_report_flags_orphan_events(self):
        _synthetic_event(self.conn, uuid.uuid4(), date.today(), "serp.call", 1)
        self.conn.commit()
        with tempfile.TemporaryDirectory() as tmp:
            backup = Path(tmp) / "backups"
            backup.mkdir()
            (backup / "x.dump").write_bytes(b"x")
            report = hr.build_report(
                api_base="", backup_dir=backup, archive_dir=Path(tmp) / "archive",
                metrics_max_age_days=1, deep=True,
            )
        by_name = {c["name"]: c for c in report["checks"]}
        self.assertIn("orphan_events", by_name)
        self.assertFalse(by_name["orphan_events"]["ok"])

    def test_clock_within_threshold(self):
        base = time.time()
        ticks = iter([base, base + 0.4])
        c = hr.check_clock(
            _FakeClockConn(datetime.fromtimestamp(base, tz=timezone.utc)),
            max_drift_seconds=5.0, clock=lambda: next(ticks),
        )
        self.assertTrue(c["ok"], c)
        self.assertLessEqual(c["value"], 250)  # 偏差≈RTT/2=200ms

    def test_clock_skew_flagged(self):
        base = time.time()
        ticks = iter([base, base + 0.2])
        c = hr.check_clock(
            _FakeClockConn(datetime.fromtimestamp(base - 30, tz=timezone.utc)),
            max_drift_seconds=5.0, clock=lambda: next(ticks),
        )
        self.assertFalse(c["ok"])
        self.assertGreater(c["value"], 29000)  # 数据库慢 30s

    def test_clock_unreadable_flagged(self):
        class Boom:
            def execute(self, *a):
                raise RuntimeError("no db")

        c = hr.check_clock(Boom(), max_drift_seconds=5.0, clock=time.time)
        self.assertFalse(c["ok"])

    def test_scheduled_tasks_pass_and_fail(self):
        c = hr.check_scheduled_tasks(runner=lambda n: 0)
        self.assertTrue(c["ok"])
        self.assertEqual(c["value"], None)

        c = hr.check_scheduled_tasks(
            names=["CloudPartitionMaintenance", "CloudDomainCheck"],
            runner=lambda n: 1 if n == "CloudDomainCheck" else 0,
        )
        self.assertFalse(c["ok"])
        self.assertEqual(c["value"], [{"task": "CloudDomainCheck", "last_result": 1}])

    def test_scheduled_tasks_skip_when_unreadable_or_non_windows(self):
        c = hr.check_scheduled_tasks(names=["X"], runner=lambda n: None)
        self.assertIsNone(c["ok"])

        with mock.patch.object(hr.sys, "platform", "linux"):
            c = hr.check_scheduled_tasks()
        self.assertIsNone(c["ok"])

    def test_autostart_all_present(self):
        with mock.patch.object(hr.sys, "platform", "win32"):
            c = hr.check_autostart(reader=lambda n: True)
        self.assertTrue(c["ok"], c)

    def test_autostart_missing_flagged(self):
        with mock.patch.object(hr.sys, "platform", "win32"):
            c = hr.check_autostart(
                names=["CloudPgAutostart", "CloudLocalStack"],
                reader=lambda n: n == "CloudPgAutostart",
            )
        self.assertFalse(c["ok"])
        self.assertEqual(c["value"], ["CloudLocalStack"])

    def test_autostart_unreadable_skipped(self):
        with mock.patch.object(hr.sys, "platform", "win32"):
            c = hr.check_autostart(reader=lambda n: None)
            self.assertIsNone(c["ok"])

            # 读取抛错同样按不可读处理（跳过而非误报缺失）
            def boom(_n):
                raise OSError("registry gone")

            c = hr.check_autostart(reader=boom)
        self.assertIsNone(c["ok"])

    def test_autostart_skip_on_non_windows_or_empty(self):
        c = hr.check_autostart(names=[], reader=lambda n: True)
        self.assertIsNone(c["ok"])

        with mock.patch.object(hr.sys, "platform", "linux"):
            c = hr.check_autostart()
        self.assertIsNone(c["ok"])

    @unittest.skipUnless(sys.platform == "win32", "HKCU Run 键仅 Windows")
    def test_run_key_present_real_read(self):
        # 本机应能读到注册表（存在或不存在都算可读）；不硬断言已登记，避免环境差异红测
        for n in ("CloudPgAutostart", "CloudLocalStack"):
            self.assertIn(hr._run_key_present(n), (True, False))

    def test_schtasks_last_result_real_read(self):
        # 本机已注册的任务应能读到 Last Result（若 schtasks 可用）
        code = hr._schtasks_last_result("CloudDomainCheck")
        if code is not None:
            self.assertIsInstance(code, int)
            self.assertEqual(code, 0)  # 今日 12:37 实测触发成功

    def test_webhook_posts_json(self):
        received: dict = {}

        class H(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                n = int(self.headers.get("Content-Length", 0))
                received.update(json.loads(self.rfile.read(n).decode()))
                self.send_response(200)
                self.end_headers()

            def log_message(self, *a):  # 静默
                pass

        srv = HTTPServer(("127.0.0.1", 0), H)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            url = f"http://127.0.0.1:{srv.server_address[1]}/hook"
            payload = {"ok": True, "failed": [], "warned": []}
            ok, note = hr._post_webhook(url, payload, token="tok", timeout=3)
            self.assertTrue(ok, note)
            self.assertEqual(received, payload)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_main_exit_code_on_failure(self):
        with mock.patch.object(hr, "build_report", return_value={"ok": False, "failed": ["db"], "checks": []}), \
             mock.patch.object(sys, "argv", ["health_report.py", "--quiet"]):
            self.assertEqual(hr.main(), 1)

    def test_main_exit_code_when_healthy(self):
        with mock.patch.object(hr, "build_report",
                               return_value={"ok": True, "failed": [], "warned": [], "checks": [1]}), \
             mock.patch.object(sys, "argv", ["health_report.py", "--quiet"]):
            self.assertEqual(hr.main(), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
