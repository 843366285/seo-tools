"""§6.5 后台写操作审计钩子：F.A.B. ORM add/edit/delete 自动写入 audit_logs。"""
from __future__ import annotations

import sys
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from cloud.db import app_dsn, connect  # noqa: E402


class AuditHooksTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from sqlalchemy import create_engine
        from sqlalchemy.orm import Session

        from cloud.admin import modelviews

        cls.engine = create_engine(app_dsn())
        modelviews._reflect(cls.engine)
        cls.session = Session(cls.engine)
        from cloud.admin.audit_hooks import install

        install(cls.session)

    @classmethod
    def tearDownClass(cls):
        cls.session.close()
        cls.engine.dispose()

    def setUp(self):
        self.pids: list[str] = []

    def tearDown(self):
        if not self.pids:
            return
        conn = connect()
        try:
            conn.execute(
                "DELETE FROM audit_logs WHERE target_type='plans' AND target_id = ANY(%s)",
                (self.pids,))
            conn.execute("DELETE FROM plans WHERE id::text = ANY(%s)", (self.pids,))
            conn.commit()
        finally:
            conn.close()

    def _actions(self) -> list[str]:
        conn = connect()
        try:
            return [r[0] for r in conn.execute(
                "SELECT action FROM audit_logs WHERE target_type='plans' "
                "AND target_id = ANY(%s) ORDER BY id", (self.pids,)).fetchall()]
        finally:
            conn.close()

    def test_insert_update_delete_logged(self):
        from cloud.admin import modelviews

        Plans = modelviews._Base.classes.plans
        p = Plans(code=f"audit-hook-{uuid.uuid4().hex[:8]}", name="hook", sites_max=1,
                  quotas={"serp.call": 1}, price_cents=0, currency="USD",
                  interval="month", active=True)
        self.session.add(p)
        self.session.commit()
        self.pids.append(str(p.id))

        p.name = "hook-edited"
        self.session.commit()
        self.assertIn("plans.add", self._actions())
        self.assertIn("plans.edit", self._actions())

        self.session.delete(p)
        self.session.commit()
        self.assertIn("plans.delete", self._actions())


if __name__ == "__main__":
    unittest.main(verbosity=2)
