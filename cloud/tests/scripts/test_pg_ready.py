"""pg_ready 就绪守卫：仅 Windows 生效、已运行直接通过、未运行拉起后再探活。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from cloud.scripts import pg_ready  # noqa: E402


class PgReadyTest(unittest.TestCase):
    def setUp(self):
        self._platform = pg_ready.sys.platform

    def tearDown(self):
        pg_ready.sys.platform = self._platform

    def test_non_windows_is_noop(self):
        with mock.patch.object(pg_ready.sys, "platform", "linux"), \
             mock.patch.object(pg_ready, "_run") as run:
            self.assertFalse(pg_ready.ensure_pg())
            run.assert_not_called()

    def test_already_running(self):
        with mock.patch.object(pg_ready.sys, "platform", "win32"), \
             mock.patch.object(pg_ready, "_run", return_value=0) as run:
            self.assertTrue(pg_ready.ensure_pg())
            self.assertEqual(run.call_count, 1)  # 只探测，不启动

    def test_start_then_probe(self):
        # 第一次探测 2（无响应）→ pg_ctl start 0 → 复查 0
        codes = iter([2, 0, 0])
        with mock.patch.object(pg_ready.sys, "platform", "win32"), \
             mock.patch.object(pg_ready, "_run", side_effect=lambda *a, **k: next(codes)) as run:
            self.assertTrue(pg_ready.ensure_pg())
            self.assertEqual(run.call_count, 3)

    def test_start_fails_still_reports_false(self):
        codes = iter([2, 1, 2])
        with mock.patch.object(pg_ready.sys, "platform", "win32"), \
             mock.patch.object(pg_ready, "_run", side_effect=lambda *a, **k: next(codes)):
            self.assertFalse(pg_ready.ensure_pg())

    def test_missing_binary_skips(self):
        with mock.patch.object(pg_ready.sys, "platform", "win32"), \
             mock.patch.object(pg_ready, "_run") as run:
            self.assertFalse(pg_ready.ensure_pg(pg_bin=r"Z:\no-such-dir"))
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
