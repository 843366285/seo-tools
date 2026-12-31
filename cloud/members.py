"""租户席位与三角色（§6.3）：owner / member / viewer。

- ``tenant_members`` 表已在 schema v1，本模块提供用例级服务：
  列表 / 添加成员（邮箱不存在则建号）/ 改角色 / 移除；
- 不变量：**每个租户至少保留一个 owner**（改角色/移除时校验）；
- 全部写操作写 ``audit_logs`` + ``tenant.member.*`` 生命周期事件。

调用方负责连接与事务边界。
"""
from __future__ import annotations

import uuid

from psycopg.rows import dict_row

from cloud.audit import write_audit
from cloud.db import execute, fetchone
from cloud.ingest import ingest_batch

ROLES = ("owner", "member", "viewer")


class MemberError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def _event(conn, *, tenant_id: str, metric: str, meta: dict) -> None:
    ingest_batch(
        conn,
        tenant_id=str(tenant_id),
        instance_fp="admin",
        events=[{"event_id": str(uuid.uuid4()), "category": "lifecycle",
                 "metric": metric, "value": 1, "meta": meta}],
    )


def list_members(conn, tenant_id: str) -> list[dict]:
    return [
        {"user_id": str(r["user_id"]), "email": r["email"], "name": r["name"],
         "role": r["role"], "joined_at": r["joined_at"].isoformat()}
        for r in _rows(conn, tenant_id)
    ]


def _rows(conn, tenant_id: str) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """SELECT m.user_id, m.role, m.joined_at, u.email, u.name
               FROM tenant_members m JOIN users u ON u.id = m.user_id
               WHERE m.tenant_id=%(t)s
               ORDER BY CASE m.role WHEN 'owner' THEN 0 WHEN 'member' THEN 1 ELSE 2 END,
                        m.joined_at""",
            {"t": str(tenant_id)},
        )
        return [dict(r) for r in cur.fetchall()]


def owners_count(conn, tenant_id: str) -> int:
    row = fetchone(conn, "SELECT count(*) AS n FROM tenant_members WHERE tenant_id=%(t)s AND role='owner'",
                   {"t": str(tenant_id)})
    return int(row["n"])


def _ensure_tenant(conn, tenant_id: str) -> dict:
    t = fetchone(conn, "SELECT id, name, slug FROM tenants WHERE id=%(t)s", {"t": str(tenant_id)})
    if t is None:
        raise MemberError("tenant_not_found", "租户不存在", 404)
    return t


def add_member(conn, *, tenant_id: str, email: str, role: str = "viewer",
               name: str = "", actor_label: str = "system") -> dict:
    """添加成员；邮箱未注册则顺带建号（无口令，需走重置密码流程）。"""
    _ensure_tenant(conn, tenant_id)
    email = (email or "").strip().lower()
    if "@" not in email:
        raise MemberError("invalid_email", "邮箱格式不正确")
    if role not in ROLES:
        raise MemberError("invalid_role", f"角色只能是 {'/'.join(ROLES)}")

    user = fetchone(conn, "SELECT id FROM users WHERE email=%(e)s", {"e": email})
    created = False
    if user is None:
        user_id = uuid.uuid4()
        conn.execute(
            "INSERT INTO users(id, email, name) VALUES (%s,%s,%s)",
            (str(user_id), email, name or email.split("@")[0]),
        )
        user = {"id": user_id}
        created = True
    else:
        user_id = user["id"]

    existing = fetchone(
        conn, "SELECT role FROM tenant_members WHERE tenant_id=%(t)s AND user_id=%(u)s",
        {"t": str(tenant_id), "u": str(user_id)},
    )
    if existing is not None:
        if existing["role"] == role:
            return {"user_id": str(user_id), "email": email, "role": role,
                    "created": created, "changed": False}
        return set_role(conn, tenant_id=tenant_id, user_id=str(user_id), role=role,
                        actor_label=actor_label)

    conn.execute(
        "INSERT INTO tenant_members(tenant_id, user_id, role) VALUES (%s,%s,%s)",
        (str(tenant_id), str(user_id), role),
    )
    write_audit(conn, action="tenant.member.added", target_type="tenant",
                target_id=tenant_id, actor_label=actor_label,
                detail={"user_id": str(user_id), "email": email, "role": role})
    _event(conn, tenant_id=tenant_id, metric="tenant.member.added",
           meta={"user_id": str(user_id), "role": role})
    return {"user_id": str(user_id), "email": email, "role": role,
            "created": created, "changed": True}


def set_role(conn, *, tenant_id: str, user_id: str, role: str,
             actor_label: str = "system") -> dict:
    _ensure_tenant(conn, tenant_id)
    if role not in ROLES:
        raise MemberError("invalid_role", f"角色只能是 {'/'.join(ROLES)}")
    cur = fetchone(
        conn, "SELECT role FROM tenant_members WHERE tenant_id=%(t)s AND user_id=%(u)s",
        {"t": str(tenant_id), "u": str(user_id)},
    )
    if cur is None:
        raise MemberError("not_member", "该用户不是此租户成员", 404)
    if cur["role"] == role:
        return {"user_id": str(user_id), "role": role, "changed": False}
    if cur["role"] == "owner" and owners_count(conn, tenant_id) <= 1:
        raise MemberError("last_owner", "必须保留至少一名 owner", 409)
    execute(
        conn,
        "UPDATE tenant_members SET role=%(r)s WHERE tenant_id=%(t)s AND user_id=%(u)s",
        {"r": role, "t": str(tenant_id), "u": str(user_id)},
    )
    write_audit(conn, action="tenant.member.role", target_type="tenant",
                target_id=tenant_id, actor_label=actor_label,
                detail={"user_id": str(user_id), "from": cur["role"], "to": role})
    _event(conn, tenant_id=tenant_id, metric="tenant.member.changed",
           meta={"user_id": str(user_id), "from": cur["role"], "to": role})
    return {"user_id": str(user_id), "role": role, "changed": True}


def remove_member(conn, *, tenant_id: str, user_id: str,
                  actor_label: str = "system") -> dict:
    _ensure_tenant(conn, tenant_id)
    cur = fetchone(
        conn, "SELECT role FROM tenant_members WHERE tenant_id=%(t)s AND user_id=%(u)s",
        {"t": str(tenant_id), "u": str(user_id)},
    )
    if cur is None:
        raise MemberError("not_member", "该用户不是此租户成员", 404)
    if cur["role"] == "owner" and owners_count(conn, tenant_id) <= 1:
        raise MemberError("last_owner", "必须保留至少一名 owner", 409)
    execute(
        conn,
        "DELETE FROM tenant_members WHERE tenant_id=%(t)s AND user_id=%(u)s",
        {"t": str(tenant_id), "u": str(user_id)},
    )
    write_audit(conn, action="tenant.member.removed", target_type="tenant",
                target_id=tenant_id, actor_label=actor_label,
                detail={"user_id": str(user_id), "role": cur["role"]})
    _event(conn, tenant_id=tenant_id, metric="tenant.member.removed",
           meta={"user_id": str(user_id), "role": cur["role"]})
    return {"user_id": str(user_id), "removed": True}
