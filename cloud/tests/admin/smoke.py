"""总后台冒烟：登录 + 全列表页 + add 表单 + 过滤器/编辑抽查（需服务在线）。

用法::

    # 先启动：ADMIN_PORT=8099 .venv/Scripts/python.exe -m cloud.admin.run
    ADMIN_URL=http://127.0.0.1:8099 \
    ADMIN_USER=admin ADMIN_PASSWORD=<口令> \
      .venv/Scripts/python.exe cloud/tests/admin/smoke.py

设置 SMOKE_DB_CHECK=1 时额外用真实数据做「过滤器 + 编辑表单」抽查（连库读一行）；
默认只做无数据依赖的列表/add 页检查。退出码 0 = 全部通过。
"""
from __future__ import annotations

import http.cookiejar
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("ADMIN_URL", "http://127.0.0.1:8099").rstrip("/")
USER = os.environ.get("ADMIN_USER", "")
PWD = os.environ.get("ADMIN_PASSWORD", "")

cj = http.cookiejar.CookieJar()
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))


def get(path):
    r = op.open(BASE + path, timeout=15)
    return r.status, r.read().decode("utf-8", "replace")


def post(path, data):
    req = urllib.request.Request(BASE + path, data=urllib.parse.urlencode(data).encode())
    r = op.open(req, timeout=15)
    return r.status, r.read().decode("utf-8", "replace"), r.geturl()


def main() -> int:
    if not (USER and PWD):
        print("[smoke] 缺少 ADMIN_USER/ADMIN_PASSWORD 环境变量")
        return 2

    st, html = get("/login/")
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    if not (st == 200 and m):
        print(f"[smoke] GET /login/ -> {st}，无法提取 csrf")
        return 1

    st, html, final = post("/login/", {"username": USER, "password": PWD, "csrf_token": m.group(1)})
    if st != 200 or "Wrong" in html or "Invalid" in html:
        print(f"[smoke] 登录失败 -> {st} final={final}")
        return 1
    print(f"[smoke] 登录成功（{final}）")

    st, html = get("/")
    routes = sorted(set(re.findall(r'href="(/[a-z_]+/list/?)"', html)))
    if not (st == 200 and routes):
        print(f"[smoke] GET / -> {st}，未发现列表路由")
        return 1
    print(f"[smoke] 菜单列表路由 {len(routes)} 个")

    ok = 0
    views = []
    for path in routes:
        view = path.split("/")[1]
        views.append(view)
        try:
            st, body = get(path)
            err = ("Traceback" in body) or ("Internal Server Error" in body)
            print(f"[smoke] GET {path} -> {st} {'ERR' if err else 'ok'}")
            ok += (st == 200 and not err)
        except Exception as e:  # noqa: BLE001
            print(f"[smoke] GET {path} EXC {e}")
    print(f"[smoke] 列表页通过 {ok}/{len(routes)}")

    # ---- add 表单：验证 UUID/JSONB/CITEXT 字段渲染不再 KeyError/500 ----
    add_ok = 0
    add_total = 0
    for view in views:
        try:
            st, body = get(f"/{view}/add")
            bad = "Traceback" in body
            # can_add=False 的视图会 302 跳回列表；200/302 均可，唯独 500/Traceback 不行
            good = st in (200, 302) and not bad
            print(f"[smoke] GET /{view}/add -> {st} {'ERR' if bad else 'ok'}")
            add_ok += good
            add_total += 1
        except urllib.error.HTTPError as e:
            # F.A.B. 安全配置类视图（roles/permissions/viewmenus）默认禁止 add：预期行为
            if e.code == 403:
                print(f"[smoke] GET /{view}/add -> 403 skip")
            else:
                print(f"[smoke] GET /{view}/add EXC {e}")
                add_total += 1
        except Exception as e:  # noqa: BLE001
            print(f"[smoke] GET /{view}/add EXC {e}")
            add_total += 1
    print(f"[smoke] add 表单通过 {add_ok}/{add_total}")

    # ---- 真实数据抽查：等值/like 过滤 + 编辑表单（SMOKE_DB_CHECK=1）----
    data_ok = data_total = 0
    if os.environ.get("SMOKE_DB_CHECK") == "1":
        data_ok, data_total = _db_checks(get, views)
        print(f"[smoke] 数据抽查通过 {data_ok}/{data_total}")

    # ---- 写操作实测：POST add 写入 JSONB+UUID 字段并回读（SMOKE_WRITE_CHECK=1）----
    write_ok = write_total = 0
    if os.environ.get("SMOKE_WRITE_CHECK") == "1":
        write_ok, write_total = _write_check(get, post, views)
        print(f"[smoke] 写操作通过 {write_ok}/{write_total}")

    # ---- RBAC 越权实测：五角色登录验证权限矩阵（SMOKE_RBAC_CHECK=1）----
    rbac_ok = rbac_total = 0
    if os.environ.get("SMOKE_RBAC_CHECK") == "1":
        rbac_ok, rbac_total = _rbac_check()
        print(f"[smoke] RBAC 通过 {rbac_ok}/{rbac_total}")

    total_ok = ok + add_ok + data_ok + write_ok + rbac_ok
    total = len(routes) + add_total + data_total + write_total + rbac_total
    print(f"[smoke] 总计通过 {total_ok}/{total}")
    return 0 if total_ok == total else 1


def _rbac_check() -> tuple[int, int]:
    """§6.2 权限矩阵行为验证：建五个测试账号分属五角色，逐条断言可达/拒绝，最后清理。"""
    import pathlib
    import secrets as _secrets

    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[3]))
    from cloud.admin.app import create_app  # noqa: E402
    from cloud.db import connect  # noqa: E402

    pw = _secrets.token_urlsafe(9)
    accounts = [
        ("smoke_ops", "ops"),
        ("smoke_support", "support"),
        ("smoke_finance", "finance"),
        ("smoke_developer", "developer"),
        ("smoke_super", "super_admin"),
    ]
    app, ab = create_app()
    created = []
    try:
        with app.app_context():
            for uname, role_name in accounts:
                u = ab.sm.find_user(username=uname)
                if u is not None:
                    # 口令每轮随机：存在即按对象删除重建，保证凭据一致
                    ab.sm.delete_user(u)
                user = ab.sm.add_user(
                    uname, "Smoke", role_name,
                    f"{uname}@example.com", ab.sm.find_role(role_name), pw,
                )
                if user is None:
                    print(f"[smoke-rbac] 建账号失败 {uname}")
                    return 0, 1
                created.append(uname)

        conn = connect()
        uid = None
        try:
            row = conn.execute("SELECT id FROM users LIMIT 1").fetchone()
            uid = str(row[0]) if row else None
        finally:
            conn.close()

        # (账号, 路径, 期望状态码)
        cases = [
            ("smoke_ops", "/invitationsmodelview/list/", 200),   # 可读邀请码
            ("smoke_ops", "/invitationsmodelview/add", 200),    # 可发卡
            ("smoke_ops", "/licensesmodelview/add", 403),       # 不可签发 License
            ("smoke_ops", "/quotadailymodelview/add", 200),     # 可调额度
            ("smoke_support", "/usersmodelview/list/", 200),
            ("smoke_support", "/paymentrecordsmodelview/list/", 200),    # 全只读：可见
            ("smoke_support", "/paymentrecordsmodelview/add", 403),     # 不可写支付
            ("smoke_support", "/quotadailymodelview/list/", 200),        # 全只读可见用量
            ("smoke_finance", "/paymentrecordsmodelview/list/", 200),
            ("smoke_finance", "/quotadailymodelview/list/", 403),     # 不可看用量
            ("smoke_finance", "/dailymetricsmodelview/list/", 403),   # 不可看聚合
            ("smoke_finance", "/licensesmodelview/list/", 403),       # 不碰授权
            ("smoke_super", "/license-key/", 200),             # 公钥导出页仅超管
            ("smoke_super", "/brand/", 200),                   # §6.6 平台品牌页超管可编辑
            ("smoke_ops", "/brand/", 200),                     # ops 可编辑平台品牌
            ("smoke_support", "/brand/", 403),                 # support 无入口
            ("smoke_finance", "/brand/", 403),                 # finance 无入口
            # developer（P3 只读）：可看用量与看板，不可写任何业务、不可签发、不可编辑品牌
            ("smoke_developer", "/quotadailymodelview/list/", 200),
            ("smoke_developer", "/dailymetricsmodelview/list/", 200),
            ("smoke_developer", "/dashboard/", 200),
            ("smoke_developer", "/invitationsmodelview/add", 403),
            ("smoke_developer", "/licensesmodelview/add", 403),
            ("smoke_developer", "/brand/", 403),
            ("smoke_developer", "/license-key/", 403),
        ]
        if uid:
            cases.append(("smoke_support", f"/usersmodelview/edit/{uid}", 200))  # 可改账户

        ok = total = 0
        openers = {}
        for uname, path, expect in cases:
            if uname not in openers:
                cj_i = http.cookiejar.CookieJar()
                op_i = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj_i))
                st_i, html_i = _login(op_i, uname, pw)
                if st_i != 200 or "ogout" not in html_i:  # 登录失败会重渲染 login 页（无 Logout）
                    print(f"[smoke-rbac] 登录失败 {uname} -> {st_i}")
                    return ok, total + (len(cases) - total)
                openers[uname] = op_i
            try:
                r = openers[uname].open(BASE + path, timeout=15)
                code = r.status
            except urllib.error.HTTPError as e:
                code = e.code
            good = code == expect
            print(f"[smoke-rbac] {uname} GET {path} -> {code} 期望 {expect} {'ok' if good else 'ERR'}")
            ok += good
            total += 1
        return ok, total
    finally:
        with app.app_context():
            for uname in created:
                u = ab.sm.find_user(username=uname)
                if u is not None:
                    ab.sm.delete_user(u)


def _login(opener, username, password):
    """用独立 opener 登录，返回 (status, html)。"""
    st, html = None, ""
    r = opener.open(BASE + "/login/", timeout=15)
    st, html = r.status, r.read().decode("utf-8", "replace")
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    if not m:
        return st or 0, html
    req = urllib.request.Request(
        BASE + "/login/",
        data=urllib.parse.urlencode({"username": username, "password": password, "csrf_token": m.group(1)}).encode(),
    )
    r = opener.open(req, timeout=15)
    return r.status, r.read().decode("utf-8", "replace")


def _write_check(get, post, views) -> tuple[int, int]:
    """POST /licensesmodelview/add：UUID 外键文本往返 + JSONB 字符串写入，回读校验后清理。"""
    import sys
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[3]))
    from cloud.db import connect  # noqa: E402

    ok = total = 0
    conn = connect()
    try:
        tid = conn.execute("SELECT id FROM tenants LIMIT 1").fetchone()
        pid = conn.execute("SELECT id FROM plans WHERE code='pro'").fetchone()
        st, html = get("/licensesmodelview/add")
        m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
        if not (tid and pid and st == 200 and m):
            print("[smoke-write] 前置数据/表单不可用，跳过")
            return 0, 0
        form = {
            "csrf_token": m.group(1),
            "tenant_id": str(tid[0]), "plan_id": str(pid[0]),
            "domains": '[\"wr.example.com\"]',
            "expires_at": "2027-01-01 00:00:00",
            "note": "smoke-write-check",
        }
        st, body, final = post("/licensesmodelview/add", form)
        conn.rollback()  # 重新读取服务连接已提交的数据
        row = conn.execute(
            "SELECT domains, note FROM licenses WHERE note='smoke-write-check'"
        ).fetchone()
        good = st == 200 and row is not None and list(row[0]) == ["wr.example.com"]
        print(f"[smoke-write] POST licenses/add -> {st} row={'ok' if row else 'MISSING'} {'ok' if good else 'ERR'}")
        if not good:
            print(f"[smoke-write] row[0]={row[0]!r}" if row else "[smoke-write] row=None")
        ok += good
        total += 1
        conn.execute("DELETE FROM licenses WHERE note='smoke-write-check'")
        conn.commit()
    finally:
        conn.close()
    return ok, total


def _db_checks(get, views) -> tuple[int, int]:
    """用真实行数据验证：list 过滤器不 500、编辑表单 200（清单 §6.1b 回归）。"""
    import sys
    import urllib.error  # noqa: F401
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[3]))
    from cloud.db import connect  # noqa: E402

    ok = total = 0
    conn = connect()
    try:
        cases = [
            ("tenantsmodelview", "tenants", "slug", True),
            ("usersmodelview", "users", "email", False),
            ("plansmodelview", "plans", "code", False),
        ]
        for view, table, col, kind in cases:
            if view not in views:
                continue
            row = conn.execute(f"SELECT id, {col} FROM {table} LIMIT 1").fetchone()
            if row is None:
                print(f"[smoke-data] {table} 无数据，跳过")
                continue
            pk, value = str(row[0]), str(row[1])
            # list 过滤：_flt_0_<col>=<value>（0=该列第一个过滤器）
            st, body = get(f"/{view}/list/?_flt_0_{col}={urllib.parse.quote(value)}")
            good = st == 200 and "Traceback" not in body
            print(f"[smoke-data] 过滤 {view} by {col} -> {st} {'ok' if good else 'ERR'}")
            ok += good
            total += 1
            # 编辑表单（uuid pk 文本化往返）
            if kind:
                st, body = get(f"/{view}/edit/{pk}")
                good = st == 200 and "Traceback" not in body
                print(f"[smoke-data] 编辑表单 {view} -> {st} {'ok' if good else 'ERR'}")
                ok += good
                total += 1
    finally:
        conn.close()
    return ok, total


if __name__ == "__main__":
    raise SystemExit(main())


