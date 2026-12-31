"""后台应用配置回归：引擎开启 pool_pre_ping（PG 重启后不再 500）。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))


class AppConfigTest(unittest.TestCase):
    def test_engine_pool_pre_ping_enabled(self):
        from cloud.admin.app import create_app, db

        app, _ = create_app()
        self.assertIs(
            app.config["SQLALCHEMY_ENGINE_OPTIONS"]["pool_pre_ping"], True
        )
        with app.app_context():
            # SQLAlchemy QueuePool 的 pre_ping 开关应已落到连接池上
            self.assertTrue(db.engine.pool._pre_ping)


if __name__ == "__main__":
    unittest.main(verbosity=2)
