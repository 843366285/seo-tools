"""租户管理（§6.4）：详情档案、本地 profile 平移、状态备注。

``data/profiles/<domain>.json`` 是既有 WordPress 站点档案（wp_url/wp_user/密钥等）。
本模块把它**只读绑定**到云后台租户：记录 ``tenant_profiles`` 映射并回显站点地址，
不复制、不外泄档案内容（后台页面只展示文件名与站点 URL 摘要）。
"""
from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath

from psycopg.rows import dict_row

from cloud.audit import write_audit
from cloud.db import execute, fetchone
from cloud.members import list_members
from cloud.quota import snapshot
from cloud.subscriptions import get_open

PROFILES_DIR = Path(__file__).resolve().parent.parent / "data" / "profiles"
_DOMAIN_RE = re.compile(r"[^a-z0-9.-]+")


class TenantError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def _host(domain_or_url: str) -> str:
    d = (domain_or_url or "").strip().lower()
    if "://" in d:
        d = d.split("://", 1)[1]
    return d.split("/", 1)[0].split("@")[-1].split(":")[0]


def profile_path(host: str) -> Path | None:
    """由域名定位 data/profiles/<host>.json；任何越界一律拒绝。"""
    safe = _DOMAIN_RE.sub("", _host(host))
    if not safe:
        return None
    rel = PurePosixPath(f"{safe}.json")
    if rel.is_absolute() or ".." in rel.parts:
        return None
    root = PROFILES_DIR.resolve()
    target = (root / Path(*rel.parts)).resolve()
    if not target.is_relative_to(root):
        return None
    return target if target.is_file() else None


def get_detail(conn, tenant_id: str) -> dict:
    t = fetchone(
        conn,
        "SELECT id, name, slug, status, note, source_campaign, created_at "
        "FROM tenants WHERE id=%(t)s",
        {"t": str(tenant_id)},
    )
    if t is None:
        raise TenantError("tenant_not_found", "租户不存在", 404)
    sub = get_open(conn, tenant_id)
    licenses = []
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """SELECT id, domains, expires_at, revoked_at FROM licenses
               WHERE tenant_id=%(t)s ORDER BY issued_at DESC""",
            {"t": str(tenant_id)},
        )
        for r in cur.fetchall():
            licenses.append({"license_id": str(r["id"]), "domains": list(r["domains"] or []),
                             "expires_at": r["expires_at"].isoformat(),
                             "revoked_at": r["revoked_at"].isoformat() if r["revoked_at"] else None})
    prof = fetchone(conn, "SELECT profile_file, site_url, linked_at FROM tenant_profiles "
                          "WHERE tenant_id=%(t)s", {"t": str(tenant_id)})
    return {
        "tenant_id": str(t["id"]),
        "name": t["name"],
        "slug": t["slug"],
        "status": t["status"],
        "note": t["note"],
        "source_campaign": t["source_campaign"],
        "created_at": t["created_at"].isoformat(),
        "members": list_members(conn, tenant_id),
        "subscription": ({**sub, "id": str(sub["id"]), "tenant_id": str(sub["tenant_id"]),
                          "plan_id": str(sub["plan_id"]),
                          "period_start": sub["period_start"].isoformat(),
                          "period_end": sub["period_end"].isoformat()} if sub else None),
        "licenses": licenses,
        "quota": snapshot(conn, tenant_id),
        "profile": ({**prof, "tenant_id": str(tenant_id),
                     "linked_at": prof["linked_at"].isoformat()} if prof else None),
    }


def set_note(conn, *, tenant_id: str, note: str | None, actor_label: str = "system") -> dict:
    t = fetchone(conn, "SELECT id FROM tenants WHERE id=%(t)s", {"t": str(tenant_id)})
    if t is None:
        raise TenantError("tenant_not_found", "租户不存在", 404)
    note = (note or "")[:2000]
    execute(conn, "UPDATE tenants SET note=%(n)s WHERE id=%(t)s",
            {"n": note, "t": str(tenant_id)})
    write_audit(conn, action="tenant.note", target_type="tenant", target_id=tenant_id,
                actor_label=actor_label, detail={"note_len": len(note)})
    return {"tenant_id": str(tenant_id), "note": note}


def link_profile(conn, *, tenant_id: str, host: str | None = None,
                 profile_file: str | None = None, actor_label: str = "system") -> dict:
    """把 ``data/profiles/<host>.json`` 绑到租户（优先用指定 host，否则取首个在册域名）。"""
    t = fetchone(conn, "SELECT id FROM tenants WHERE id=%(t)s", {"t": str(tenant_id)})
    if t is None:
        raise TenantError("tenant_not_found", "租户不存在", 404)

    if profile_file:
        # 仅允许相对 data/profiles 的纯文件名
        rel = PurePosixPath(profile_file)
        if rel.is_absolute() or ".." in rel.parts or len(rel.parts) != 1:
            raise TenantError("invalid_profile", "profile_file 必须是 data/profiles 下的文件名")
        path = PROFILES_DIR / Path(*rel.parts)
        host_guess = rel.stem
    else:
        if host is None:
            row = fetchone(
                conn,
                """SELECT d AS dom FROM licenses l, jsonb_array_elements_text(l.domains) d
                   WHERE l.tenant_id=%(t)s AND l.revoked_at IS NULL
                     AND d <> '' ORDER BY l.issued_at LIMIT 1""",
                {"t": str(tenant_id)},
            )
            if row is None:
                raise TenantError("no_domain", "该租户暂无在册域名，无法推断 profile")
            host_guess = row["dom"]
        path = profile_path(host_guess)
        if path is None:
            raise TenantError("profile_not_found", f"data/profiles 下没有 {host_guess} 的档案", 404)

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TenantError("profile_unreadable", f"档案读取失败: {exc}") from exc
    site_url = str(data.get("wp_url") or "")

    execute(
        conn,
        """INSERT INTO tenant_profiles(tenant_id, profile_file, site_url)
           VALUES (%(t)s::uuid, %(f)s, %(u)s)
           ON CONFLICT (tenant_id) DO UPDATE SET profile_file=EXCLUDED.profile_file,
                                                  site_url=EXCLUDED.site_url,
                                                  linked_at=now()""",
        {"t": str(tenant_id), "f": path.name, "u": site_url or None},
    )
    write_audit(conn, action="tenant.profile.link", target_type="tenant", target_id=tenant_id,
                actor_label=actor_label, detail={"profile_file": path.name, "site_url": site_url})
    return {"tenant_id": str(tenant_id), "profile_file": path.name, "site_url": site_url}
