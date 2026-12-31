"""§6.2 权限矩阵回归：developer 只读角色（P3 观察项，2026-12-31 开放）。

断言：developer 拥有全部业务视图的 can_list/can_show，且没有任何写动作；
可看运营看板；不可访问签名公钥页；sync_roles 幂等。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))


class RolesMatrixTest(unittest.TestCase):
    def test_developer_role_is_read_only(self):
        from cloud.admin import roles
        from cloud.admin.app import create_app

        app, ab = create_app()
        with app.app_context():
            sm = ab.sm
            role = sm.find_role("developer")
            self.assertIsNotNone(role, "developer 角色应由 create_app 同步创建")
            perms = {(p.permission.name, p.view_menu.name) for p in role.permissions}
            business = set(roles._business_modelview_names())
            self.assertTrue(business)
            for name in business:
                self.assertIn(("can_list", name), perms)
                self.assertIn(("can_show", name), perms)
                for forbidden in ("can_add", "can_edit", "can_delete"):
                    self.assertNotIn((forbidden, name), perms,
                                     f"developer 不应有 {forbidden} on {name}")
            # 只读看板可用；敏感页不给
            self.assertIn(("can_list", "DashboardView"), perms)
            self.assertNotIn(("can_list", "LicenseKeyView"), perms)

    def test_sync_roles_idempotent(self):
        from cloud.admin import roles
        from cloud.admin.app import create_app

        app, ab = create_app()
        with app.app_context():
            first = roles.sync_roles(ab)
            second = roles.sync_roles(ab)
            self.assertEqual(second, 0, "第二次同步不应新增授权（只增不减亦不应重复）")
            self.assertGreaterEqual(first, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
