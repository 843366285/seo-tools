"""License 服务：签发 / 校验 / 吊销 / 宽限语义。

调用方负责连接与事务边界（API 层一个请求一个事务；测试可控）。
"""
from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timedelta, timezone

from cloud.db import execute, fetchone
from cloud.flags import get_flag
from cloud.quota import snapshot

from .crypto import TokenError, decode, sign

LICENSES_SELECT = """
SELECT l.id, l.tenant_id, l.plan_id, l.domains, l.issued_at, l.expires_at,
       l.revoked_at, l.revoke_reason
FROM licenses l WHERE l.id = %(lic)s::uuid
"""


class LicenseError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 401):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def _audit(conn, *, action, target_type, target_id, actor_label="system",
           actor_user_id=None, detail=None, ip=None, result="ok") -> None:
    execute(
        conn,
        """INSERT INTO audit_logs(actor_user_id, actor_label, action, target_type,
                                  target_id, detail, ip, result)
           VALUES (%(au)s::uuid, %(al)s, %(a)s, %(tt)s, %(ti)s, %(d)s::jsonb, %(ip)s::inet, %(r)s)""",
        {"au": actor_user_id, "al": actor_label, "a": action, "tt": target_type,
         "ti": str(target_id), "d": json.dumps(detail or {}, ensure_ascii=False),
         "ip": ip, "r": result},
    )


def issue(conn, *, tenant_id, plan_id, domains, expires_at: datetime,
          note=None, created_by=None) -> dict:
    """签发：写台账 + 签 JWT。返回含 ``token``（仅此处回传一次）。"""
    lic = uuid.uuid4()
    row = execute(
        conn,
        """INSERT INTO licenses(id, tenant_id, plan_id, domains, expires_at, note, created_by)
           VALUES (%(id)s::uuid, %(tid)s::uuid, %(pid)s::uuid, %(dom)s::jsonb,
                   %(exp)s::timestamptz, %(note)s, %(cb)s::uuid)
           RETURNING issued_at""",
        {"id": str(lic), "tid": str(tenant_id), "pid": str(plan_id),
         "dom": json.dumps(list(domains or []), ensure_ascii=False),
         "exp": expires_at.isoformat(), "note": note,
         "cb": str(created_by) if created_by else None},
        returning=True,
    )
    plan = fetchone(conn, "SELECT code, name, sites_max FROM plans WHERE id=%(p)s::uuid",
                    {"p": str(plan_id)})
    if plan is None:
        raise LicenseError("plan_not_found", "plan 不存在", 400)

    now = time.time()
    claims = {
        "ver": 1,
        "lic": str(lic),
        "ten": str(tenant_id),
        "plan": plan["code"],
        "sites": int(plan["sites_max"]),
        "dom": list(domains or []),
        "iat": int(now),
        "exp": int(expires_at.timestamp()),
    }
    token = sign(claims)
    _audit(conn, action="license.issue", target_type="license", target_id=lic,
           actor_label="system", actor_user_id=created_by,
           detail={"plan": plan["code"], "expires_at": expires_at.isoformat()})

    return {
        "license_id": str(lic),
        "tenant_id": str(tenant_id),
        "plan": {"code": plan["code"], "name": plan["name"], "sites_max": int(plan["sites_max"])},
        "domains": list(domains or []),
        "issued_at": row["issued_at"].isoformat(),
        "expires_at": expires_at.isoformat(),
        "token": token,
    }


def verify(conn, token: str, *, domain: str | None = None) -> dict:
    """校验 License（JWT + 台账 + 域名白名单 + 宽限降级）。

    抛出 :class:`LicenseError`（HTTP 语义见 ``http_status``）。
    """
    try:
        # verify_exp=False：JWT 自身过期不直接拒——宽限期由台账 expires_at + grace.days 裁决，
        # 否则离线宽限永远走不到（令牌签发后 exp 到期即被 JWT 层拦掉）。
        claims = decode(token, verify_exp=False)
    except TokenError as exc:
        raise LicenseError("invalid_license", f"令牌无效或已过期（签名/格式）: {exc}", 401) from exc

    lic = str(claims.get("lic") or "")
    if not lic:
        raise LicenseError("invalid_license", "令牌缺少 lic", 401)
    row = fetchone(conn, LICENSES_SELECT, {"lic": lic})
    if row is None:
        raise LicenseError("invalid_license", "License 不存在", 401)
    if row["revoked_at"] is not None:
        raise LicenseError("revoked", f"License 已吊销: {row['revoke_reason'] or ''}".strip(), 401)

    now = datetime.now(timezone.utc)
    exp: datetime = row["expires_at"]
    grace_days = int(get_flag(conn, "grace.days", 7))
    readonly = False
    grace_until: datetime | None = None
    if exp < now:
        grace_until = exp + timedelta(days=grace_days)
        if now > grace_until:
            raise LicenseError("expired", f"License 已于 {exp.isoformat()} 到期且超出宽限期", 401)
        readonly = True

    domains = list(row["domains"] or [])
    if domain and domain not in domains:
        raise LicenseError("domain_not_allowed", f"域名 {domain} 不在白名单内", 403)

    plan = fetchone(conn, "SELECT code, name FROM plans WHERE id=%(p)s::uuid",
                    {"p": str(row["plan_id"])}) or {}
    return {
        "ok": True,
        "license_id": lic,
        "tenant_id": str(row["tenant_id"]),
        "plan": {
            "code": claims.get("plan") or plan.get("code"),
            "name": plan.get("name"),
            "sites_max": claims.get("sites"),
        },
        "expires_at": exp.isoformat(),
        "domains": domains,
        "quota": snapshot(conn, row["tenant_id"]),
        "readonly": readonly,
        "grace_until": grace_until.isoformat() if grace_until else None,
    }


def revoke(conn, license_id: str, *, reason: str | None = None,
           actor_label: str = "system", actor_user_id=None) -> dict:
    row = execute(
        conn,
        """UPDATE licenses SET revoked_at = now(), revoke_reason = %(reason)s
           WHERE id = %(lic)s::uuid AND revoked_at IS NULL
           RETURNING id""",
        {"reason": reason, "lic": str(license_id)},
        returning=True,
    )
    if row is None:
        raise LicenseError("not_found", "License 不存在或已吊销", 404)
    _audit(conn, action="license.revoke", target_type="license", target_id=license_id,
           actor_label=actor_label, actor_user_id=actor_user_id, detail={"reason": reason})
    return {"license_id": str(license_id), "revoked": True}
