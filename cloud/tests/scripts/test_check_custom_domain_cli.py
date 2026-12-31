"""§6.6 CLI 路径回归：check_custom_domain.py 以文件绝对路径在任意 cwd 运行必须可导入。

背景：计划任务按 ``python <repo>\\cloud\\scripts\\check_custom_domain.py`` 调用；
脚本曾用 ``parents[1]``（指向 cloud/ 内层）注入 sys.path，导致 ModuleNotFoundError、
任务退出码 1。这里用子进程从无关 cwd 复现任务的真实调用形态。
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_SCRIPT = _REPO_ROOT / "cloud" / "scripts" / "check_custom_domain.py"


class CheckCustomDomainCliTest(unittest.TestCase):
    def _run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(_SCRIPT), *args],
            cwd=tempfile.gettempdir(), capture_output=True, text=True,
        )

    def test_help_importable_from_foreign_cwd(self):
        result = self._run("--help")
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("usage", result.stdout.lower())

    def test_all_pending_json_and_exit_code(self):
        result = self._run("--all-pending")
        # 路径/导入缺陷会得退出码 1（traceback）；业务态允许 0=无待校验，2=有 pending
        self.assertIn(result.returncode, (0, 2), msg=result.stderr)
        payload = json.loads(result.stdout)
        self.assertIn("checked", payload)
        self.assertIn("counts", payload)


if __name__ == "__main__":
    unittest.main(verbosity=2)
