"""看板视图实测（§7.1）：F.A.B. 页面可达性 + RBAC 权限点 + 菜单可见性。

用 Flask test_client 登录临时账号（ops 可读、finance 拒绝），不触碰 admin
账号与既有 smoke 基线；结束即删临时账号。

用法：
    .venv\\Scripts\\python.exe cloud\\tests\\dashboard\\test_view.py
"""
from __future__ import annotations

import re
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from cloud.admin.app import create_app  # noqa: E402

_failures: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    mark = "PASS" if cond else "FAIL"
    print(f"[{mark}] {label}" + (f"  ({detail})" if detail and not cond else ""))
    if not cond:
        _failures.append(label)


def login(client, username: str, password: str) -> int:
    """F.A.B. 登录流程（csrf + POST），返回状态码。"""
    r = client.get("/login/")
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', r.data.decode("utf-8", "replace"))
    if not m:
        return r.status_code
    r = client.post("/login/", data={
        "username": username, "password": password, "csrf_token": m.group(1),
    })
    return r.status_code


def main() -> int:
    pw = secrets.token_urlsafe(9)
    accounts = [("dash_ops", "ops"), ("dash_fin", "finance"),
                ("dash_super", "super_admin")]
    app, ab = create_app()
    created = []
    try:
        with app.app_context():
            for uname, role in accounts:
                u = ab.sm.find_user(username=uname)
                if u is not None:
                    ab.sm.delete_user(u)
                ab.sm.add_user(uname, "Dash", role, f"{uname}@example.com",
                               ab.sm.find_role(role), pw)
                created.append(uname)

            # 权限点断言：super_admin / ops 有 DashboardView，finance 没有
            def has_perm(role_name: str, action: str, view: str) -> bool:
                role = ab.sm.find_role(role_name)
                return any(pv.permission.name == action and pv.view_menu.name == view
                           for pv in role.permissions)

            check("super_admin 有 DashboardView can_list",
                  has_perm("super_admin", "can_list", "DashboardView"))
            check("ops 有 DashboardView can_show",
                  has_perm("ops", "can_show", "DashboardView"))
            check("finance 无 DashboardView",
                  not has_perm("finance", "can_list", "DashboardView"))

        # LicenseKeyView 同步改为手工鉴权：回归验证超管 200 / finance 403
        for uname, path, expect in (("dash_super", "/license-key/", 200),
                                    ("dash_fin", "/license-key/", 403),
                                    ("dash_ops", "/dashboard/", 200),
                                    ("dash_fin", "/dashboard/", 403)):
            c = app.test_client()
            st = login(c, uname, pw)
            check(f"{uname} 登录成功", st in (200, 302), f"status={st}")
            r = c.get(path)
            body = r.data.decode("utf-8", "replace")
            check(f"{uname} GET {path} -> {expect}", r.status_code == expect,
                  f"got {r.status_code}")
            if path == "/dashboard/" and expect == 200:
                check(f"{uname} 看板页含指标标题", "运营看板" in body and "注册转化漏斗" in body)
                check(f"{uname} 菜单含「运营看板」", "运营看板" in body)
            if path == "/license-key/" and expect == 200:
                check("公钥页含 PEM", "BEGIN PUBLIC KEY" in body)
    finally:
        with app.app_context():
            for uname in created:
                u = ab.sm.find_user(username=uname)
                if u is not None:
                    ab.sm.delete_user(u)

    print(f"\n{'全部通过' if not _failures else '失败 ' + str(len(_failures)) + ' 项: ' + ', '.join(_failures)}")
    return 0 if not _failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
