"""§10.5 隐私请求测试：导出包含各表数据、删除按依赖清空且保留用户行。"""
from __future__ import annotations

import sys
import unittest
import uuid
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from cloud.db import connect  # noqa: E402
from cloud.scripts import privacy_requests as pr  # noqa: E402


class PrivacyRequestsTest(unittest.TestCase):
    def setUp(self):
        self.conn = connect()
        self.user = uuid.uuid4()
        self.tenant = uuid.uuid4()
        self.email = f"privacy-{uuid.uuid4().hex[:8]}@example.com"
        self.conn.execute(
            "INSERT INTO users(id, email, name) VALUES (%s,%s,'Privacy Test')",
            (str(self.user), self.email),
        )
        self.conn.execute(
            "INSERT INTO tenants(id, name, slug, owner_user_id) VALUES (%s,%s,%s,%s)",
            (str(self.tenant), "隐私测试租户", f"privacy-{uuid.uuid4().hex[:8]}", str(self.user)),
        )
        self.conn.commit()

    def tearDown(self):
        try:
            pr.delete_tenant(self.conn, self.tenant)
            self.conn.execute("DELETE FROM users WHERE id=%s", (str(self.user),))
            self.conn.commit()
        except Exception:
            self.conn.rollback()
        finally:
            self.conn.close()

    def _plan_id(self) -> str:
        return str(self.conn.execute("SELECT id FROM plans WHERE code='trial'").fetchone()[0])

    def test_export_contains_tenant_rows(self):
        lic = uuid.uuid4()
        self.conn.execute(
            """INSERT INTO licenses(id, tenant_id, plan_id, domains, expires_at)
               VALUES (%s,%s,%s,'["a.com"]','2030-01-01T00:00:00+00')""",
            (str(lic), str(self.tenant), self._plan_id()),
        )
        self.conn.execute(
            "INSERT INTO daily_metrics(tenant_id, day, metric, value) VALUES (%s,%s,'serp.call',2)",
            (str(self.tenant), date.today() - timedelta(days=1)),
        )
        self.conn.commit()

        data = pr.export_tenant(self.conn, self.tenant)
        self.assertEqual(data["tenant_id"], str(self.tenant))
        self.assertEqual(len(data["tables"]["licenses"]), 1)
        self.assertEqual(str(data["licenses_detail"][0]["id"]), str(lic))
        self.assertEqual(len(data["tables"]["daily_metrics"]), 1)
        # 无订阅 → subscription_events 为空
        self.assertEqual(data["tables"]["subscription_events"], [])

    def test_delete_clears_tenant_but_keeps_user(self):
        self.conn.execute(
            """INSERT INTO licenses(id, tenant_id, plan_id, domains, expires_at)
               VALUES (%s,%s,%s,'[]','2030-01-01T00:00:00+00')""",
            (str(uuid.uuid4()), str(self.tenant), self._plan_id()),
        )
        self.conn.execute(
            "INSERT INTO daily_metrics(tenant_id, day, metric, value) VALUES (%s,%s,'serp.call',1)",
            (str(self.tenant), date.today()),
        )
        self.conn.execute(
            "INSERT INTO tenant_members(tenant_id, user_id, role) VALUES (%s,%s,'owner')",
            (str(self.tenant), str(self.user)),
        )
        self.conn.commit()

        counts = pr.delete_tenant(self.conn, self.tenant)
        self.conn.commit()
        self.assertGreaterEqual(counts.get("licenses", 0), 1)
        self.assertIsNone(self.conn.execute("SELECT 1 FROM tenants WHERE id=%s", (str(self.tenant),)).fetchone())
        self.assertIsNone(self.conn.execute("SELECT 1 FROM tenant_members WHERE tenant_id=%s", (str(self.tenant),)).fetchone())
        self.assertEqual(
            self.conn.execute("SELECT count(*) FROM daily_metrics WHERE tenant_id=%s", (str(self.tenant),)).fetchone()[0],
            0,
        )
        # 用户账号保留（账号生命周期独立）
        self.assertIsNotNone(self.conn.execute("SELECT 1 FROM users WHERE id=%s", (str(self.user),)).fetchone())


if __name__ == "__main__":
    unittest.main(verbosity=2)
