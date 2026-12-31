"""§6.7 本地模拟 Superset 测试：token 校验、资源授权、租户隔离、只读与健康检查。"""
from __future__ import annotations

import json
import os
import sys
import unittest
import uuid
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from cloud.bi.guest_token import build_guest_token  # noqa: E402
from cloud.db import connect  # noqa: E402
from cloud.deploy.superset.local import mock_server  # noqa: E402

_SECRET = "local-test-secret-key-0123456789abcdef"

_DASH_A = "11111111-2222-3333-4444-555555555555"
_DASH_B = "99999999-8888-7777-6666-555555555555"


class LocalSupersetMockTest(unittest.TestCase):
    def setUp(self):
        os.environ["SUPERSET_SECRET_KEY"] = _SECRET
        self.conn = connect()
        self.tenant_a = uuid.uuid4()
        self.tenant_b = uuid.uuid4()
        self.users = []
        for tid in (self.tenant_a, self.tenant_b):
            uid = uuid.uuid4()
            self.users.append(uid)
            email = f"mock-{uuid.uuid4().hex[:8]}@example.com"
            self.conn.execute(
                "INSERT INTO users(id, email, name) VALUES (%s,%s,'Mock BI')",
                (str(uid), email),
            )
            self.conn.execute(
                "INSERT INTO tenants(id, name, slug, owner_user_id) VALUES (%s,%s,%s,%s)",
                (str(tid), "Mock BI", f"mock-{uuid.uuid4().hex[:8]}", str(uid)),
            )
        self.day = date.today() - timedelta(days=1)
        for tid, val in ((self.tenant_a, 5), (self.tenant_b, 50)):
            self.conn.execute(
                "INSERT INTO daily_metrics(tenant_id, day, metric, value) VALUES (%s,%s,'serp.call',%s)",
                (str(tid), self.day, val),
            )
            self.conn.execute(
                "INSERT INTO quota_daily(tenant_id, day, metric, used) VALUES (%s,%s,'serp.call',%s)",
                (str(tid), self.day, val * 2),
            )
        self.conn.commit()
        # 备份 BI flags（本地 mock 栈可能正依赖这些配置），tearDown 原样恢复
        self._saved_flags = {}
        for key in ("superset.dashboards", "superset.charts"):
            row = self.conn.execute(
                "SELECT value FROM sys_flags WHERE key=%s", (key,)).fetchone()
            self._saved_flags[key] = row[0] if row else None
        self.client = mock_server.app.test_client()

    def _restore_flags(self) -> None:
        for key, value in self._saved_flags.items():
            if value is None:
                self.conn.execute("DELETE FROM sys_flags WHERE key=%s", (key,))
            else:
                self.conn.execute(
                    """INSERT INTO sys_flags(key, value) VALUES (%s, CAST(%s AS jsonb))
                       ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value""",
                    (key, json.dumps(value)),
                )

    def tearDown(self):
        # 顺序：先按依赖删业务行 → 租户（级联成员/订阅/License）→ 用户 → flags；
        # 颠倒会在 users.owner_user_id 外键上抛错并整体回滚，留下残留。
        try:
            self.conn.execute("DELETE FROM events WHERE tenant_id IN (%s,%s)",
                              (str(self.tenant_a), str(self.tenant_b)))
            self.conn.execute("DELETE FROM daily_metrics WHERE tenant_id IN (%s,%s)",
                              (str(self.tenant_a), str(self.tenant_b)))
            self.conn.execute("DELETE FROM quota_daily WHERE tenant_id IN (%s,%s)",
                              (str(self.tenant_a), str(self.tenant_b)))
            self.conn.execute("DELETE FROM tenants WHERE id IN (%s,%s)",
                              (str(self.tenant_a), str(self.tenant_b)))
            for uid in self.users:
                self.conn.execute("DELETE FROM users WHERE id=%s", (str(uid),))
            self._restore_flags()
            self.conn.commit()
        except Exception:
            self.conn.rollback()
        finally:
            self.conn.close()

    def _token(self, dashboard_id: str, tenant_id) -> str:
        return build_guest_token(
            dashboard_id=dashboard_id, secret=_SECRET, tenant_id=str(tenant_id))["token"]

    def _seed_charts(self) -> None:
        import json
        self.conn.execute(
            "INSERT INTO sys_flags(key, value) VALUES ('superset.charts', CAST(%s AS jsonb)) "
            "ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value",
            (json.dumps([
                {"dashboard_id": _DASH_A, "kind": "events_count", "title": "事件"},
                {"dashboard_id": _DASH_A, "kind": "metric_sum", "metric": "serp.call", "title": "SERP"},
                {"dashboard_id": _DASH_A, "kind": "quota_used", "metric": "serp.call", "title": "配额"},
            ]),),
        )
        self.conn.commit()

    def test_healthz(self):
        resp = self.client.get("/healthz")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["ok"])

    def test_missing_and_invalid_token(self):
        self.assertEqual(self.client.get(f"/dashboard/{_DASH_A}").status_code, 401)
        resp = self.client.get(f"/dashboard/{_DASH_A}?guest_token=garbage")
        self.assertEqual(resp.status_code, 401)

    def test_resource_mismatch_forbidden(self):
        resp = self.client.get(
            f"/dashboard/{_DASH_A}?guest_token={self._token(_DASH_B, self.tenant_a)}")
        self.assertEqual(resp.status_code, 403)

    def test_tenant_isolation_and_data_render(self):
        self._seed_charts()
        body = self.client.get(
            f"/dashboard/{_DASH_A}?guest_token={self._token(_DASH_A, self.tenant_a)}")
        self.assertEqual(body.status_code, 200)
        html = body.get_data(as_text=True)
        self.assertIn("SERP", html)
        self.assertIn("5", html)
        self.assertNotIn("50", html)  # 租户 B 的数据不可见
        other = self.client.get(
            f"/dashboard/{_DASH_A}?guest_token={self._token(_DASH_A, self.tenant_b)}")
        self.assertIn("50", other.get_data(as_text=True))

    def test_unknown_chart_kind_ignored(self):
        import json
        self.conn.execute(
            "INSERT INTO sys_flags(key, value) VALUES ('superset.charts', CAST(%s AS jsonb)) "
            "ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value",
            (json.dumps([{"dashboard_id": _DASH_A, "kind": "DROP TABLE events", "title": "x"}]),),
        )
        self.conn.commit()
        charts = mock_server._charts(self.conn, _DASH_A)
        self.assertEqual(charts, [])
        resp = self.client.get(
            f"/dashboard/{_DASH_A}?guest_token={self._token(_DASH_A, self.tenant_a)}")
        self.assertEqual(resp.status_code, 200)

    def test_rls_clause_required(self):
        # 手工构造无 rls 的 token：签发方不允许，这里直接改校验输入验证拒绝路径
        token = self._token(_DASH_A, self.tenant_a)
        claims = mock_server.decode_guest_token(token, _SECRET)
        self.assertEqual(mock_server._tenant_from_rls(claims["rls"]), (str(self.tenant_a), True))
        self.assertFalse(mock_server._tenant_from_rls([])[1])
        self.assertFalse(mock_server._tenant_from_rls([{"clause": "1=1"}])[1])

    def test_auto_seed_inserts_demo_dashboard(self):
        self.conn.execute("DELETE FROM sys_flags WHERE key IN ('superset.dashboards','superset.charts')")
        self.conn.commit()
        mock_server._auto_seed(self.conn)
        row = self.conn.execute(
            "SELECT value FROM sys_flags WHERE key='superset.dashboards'").fetchone()
        self.assertIsNotNone(row)


if __name__ == "__main__":
    unittest.main(verbosity=2)
