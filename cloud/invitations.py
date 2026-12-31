"""邀请码服务：批量生成 / 核销开户 / 防滥用 / 归因。

对应功能清单 §5：
- 5.1 生成：code 渠道前缀 + campaign 归因 + max_activations + 有效期；
- 5.2 核销：建 users + tenants + tenant_members + trial 订阅 + License（白名单=登记域名）
  + invitation_usages + audit_logs + lifecycle 事件（account.created / invitation.redeemed）；
- 5.3 防滥用：同邮箱限领（per_email_limit）、激活数上限、整批吊销、channel_owner 归因预留；
  设备/实例指纹限领（device_limit，每码允许的不同指纹数）已实现。
- 5.4 试用额度池：由 plans(trial).quotas 承载（serp.call=200 等），零配置先用。
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import timedelta

from cloud.db import execute, fetchone
from cloud.ingest import ingest_batch
from cloud.license.service import issue as issue_license

TRIAL_DAYS = 14          # 后续如需可调，迁到 sys_flags('trial.days')
CODE_TRIES = 5


class InvitationError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def _audit(conn, *, action, target_type, target_id, actor_label="system",
           detail=None, ip=None, result="ok") -> None:
    execute(
        conn,
        """INSERT INTO audit_logs(actor_user_id, actor_label, action, target_type,
                                  target_id, detail, ip, result)
           VALUES (NULL, %(al)s, %(a)s, %(tt)s, %(ti)s, %(d)s::jsonb, %(ip)s::inet, %(r)s)""",
        {"al": actor_label, "a": action, "tt": target_type, "ti": str(target_id),
         "d": json.dumps(detail or {}, ensure_ascii=False), "ip": ip, "r": result},
    )


def generate(conn, *, plan_id: str | None = None, campaign: str = "",
             max_activations: int = 1, per_email_limit: int = 1, device_limit: int = 0,
             valid_days: int = 30, count: int = 1, prefix: str = "INV",
             channel_owner_id=None, created_by=None, note: str | None = None) -> list[dict]:
    """批量生成邀请码（幂等由调用方事务控制）。"""
    if count < 1 or count > 1000:
        raise InvitationError("invalid_count", "count 需在 1~1000")
    if plan_id is None:
        row = fetchone(conn, "SELECT id FROM plans WHERE code='trial'")
        if row is None:
            raise InvitationError("plan_not_found", "缺省计划 trial 不存在", 400)
        plan_id = str(row["id"])

    out: list[dict] = []
    for _ in range(count):
        code = _new_code(conn, prefix)
        execute(
            conn,
            """INSERT INTO invitations(code, campaign, plan_id, max_activations,
                                      per_email_limit, device_limit, valid_from, valid_to,
                                      channel_owner_id, created_by, note)
               VALUES (%(c)s, %(camp)s, %(pid)s::uuid, %(max_a)s, %(per_e)s, %(dev)s,
                       now(), now() + (%(days)s || ' days')::interval,
                       %(owner)s::uuid, %(cb)s::uuid, %(note)s)""",
            {"c": code, "camp": campaign, "pid": str(plan_id), "max_a": int(max_activations),
             "per_e": int(per_email_limit), "dev": int(device_limit or 0), "days": int(valid_days),
             "owner": str(channel_owner_id) if channel_owner_id else None,
             "cb": str(created_by) if created_by else None, "note": note},
        )
        out.append({"code": code, "campaign": campaign, "max_activations": max_activations,
                    "device_limit": int(device_limit or 0)})
    return out


def _new_code(conn, prefix: str) -> str:
    for _ in range(CODE_TRIES):
        code = f"{prefix}-{uuid.uuid4().hex[:12].upper()}"
        if fetchone(conn, "SELECT 1 FROM invitations WHERE code=%(c)s", {"c": code}) is None:
            return code
    raise InvitationError("code_collision", "邀请码碰撞过多，请重试")


def redeem(conn, *, code: str, email: str, name: str = "",
           domains: list[str] | None = None, instance_fp: str = "",
           device_fp: str = "", ip: str | None = None) -> dict:
    """验码 + 开户：同邮箱限领 → 原子占用激活数 → 建账号/租户/订阅/License/用量/事件。"""
    inv = fetchone(
        conn,
        """SELECT code, campaign, plan_id, max_activations, activation_count,
                  per_email_limit, device_limit, valid_from, valid_to, revoked, channel_owner_id
           FROM invitations WHERE code=%(c)s""",
        {"c": code},
    )
    if inv is None:
        raise InvitationError("not_found", "邀请码不存在", 404)
    if inv["revoked"]:
        raise InvitationError("revoked", "邀请码已被整批吊销", 410)
    # 有效期与周期一律用数据库时钟：Python 与 PG 时钟存在亚毫秒级偏差，
    # 用本地 now() 判定会偶发把刚生成的码判成 expired（曾实测复现）。
    now = fetchone(conn, "SELECT now() AS n")["n"]
    if now < inv["valid_from"] or (inv["valid_to"] and now > inv["valid_to"]):
        raise InvitationError(
            "expired",
            f"邀请码不在有效期内（now={now.isoformat()}, "
            f"valid={inv['valid_from'].isoformat()}~{inv['valid_to'] and inv['valid_to'].isoformat()}）",
            410,
        )
    if inv["activation_count"] >= inv["max_activations"]:
        raise InvitationError("fully_redeemed", "邀请码已达激活上限", 410)

    used = fetchone(
        conn,
        """SELECT COUNT(*) AS n FROM invitation_usages u
           JOIN users us ON us.id = u.user_id
           WHERE u.invitation_code=%(c)s AND us.email=%(e)s""",
        {"c": code, "e": email},
    )["n"]
    if used >= inv["per_email_limit"]:
        raise InvitationError("duplicate_email", "该邮箱已使用过此邀请码", 409)

    # §2.5 设备/实例指纹限领：同一指纹重复核销不额外计数；新指纹超上限则拒绝
    if inv["device_limit"] and device_fp:
        devices = fetchone(
            conn,
            """SELECT COUNT(DISTINCT device_fp) AS n FROM invitation_usages
               WHERE invitation_code=%(c)s AND device_fp IS NOT NULL""",
            {"c": code},
        )["n"]
        known = fetchone(
            conn,
            """SELECT 1 FROM invitation_usages
               WHERE invitation_code=%(c)s AND device_fp=%(d)s LIMIT 1""",
            {"c": code, "d": device_fp},
        )
        if known is None and devices >= inv["device_limit"]:
            raise InvitationError(
                "too_many_devices",
                f"该邀请码最多可在 {inv['device_limit']} 台设备上使用",
                409,
            )

    # 原子占用一个激活名额（条件更新，并发下也不会超发）
    row = execute(
        conn,
        """UPDATE invitations SET activation_count = activation_count + 1
           WHERE code=%(c)s AND activation_count < max_activations
           RETURNING activation_count""",
        {"c": code}, returning=True,
    )
    if row is None:
        raise InvitationError("fully_redeemed", "邀请码已达激活上限", 410)

    acct = open_account(
        conn, email=email, name=name, domains=domains,
        plan_id=str(inv["plan_id"]), campaign=inv["campaign"], code=code,
        channel_owner_id=inv["channel_owner_id"], instance_fp=instance_fp,
        device_fp=device_fp, source="invitation", ip=ip,
    )
    _audit(conn, action="invitation.redeem", target_type="invitation", target_id=code,
           actor_label="user",
           detail={"tenant_id": acct["tenant_id"], "plan_trial_end": acct["expires_at"]},
           ip=ip)
    return acct


def open_account(conn, *, email: str, name: str = "", domains=None, plan_id: str,
                 campaign: str = "", code: str | None = None, channel_owner_id=None,
                 instance_fp: str = "", device_fp: str = "", source: str = "signup",
                 ip: str | None = None) -> dict:
    """开户原子流程（redeem 与自助注册共用）：user + tenant + owner 席位 + trial 订阅
    + License（域名白名单）+ 事件 + 审计。调用方负责事务边界。

    - 时间一律取数据库时钟（避免 Python/PG 亚毫秒偏差，见 redeem 注释）；
    - ``code`` 非空时额外写 ``invitation_usages``；
    - 返回体含一次性 ``token``（仅此处回传）。
    """
    plan = fetchone(conn, "SELECT id, code, name, sites_max FROM plans WHERE id=%(p)s::uuid",
                    {"p": str(plan_id)})
    if plan is None:
        raise InvitationError("plan_not_found", "方案不存在", 400)

    now = fetchone(conn, "SELECT now() AS n")["n"]
    user_id = uuid.uuid4()
    conn.execute(
        "INSERT INTO users(id, email, name, email_verified_at) VALUES (%s,%s,%s,now())",
        (str(user_id), email, name or email.split("@")[0]),
    )
    tenant_id = uuid.uuid4()
    conn.execute(
        """INSERT INTO tenants(id, name, slug, owner_user_id, source_campaign, channel_owner_id)
           VALUES (%s,%s,%s,%s,%s,%s)""",
        (str(tenant_id), name or f"team-{uuid.uuid4().hex[:6]}", _slug(conn, email),
         str(user_id), campaign, str(channel_owner_id) if channel_owner_id else None),
    )
    conn.execute(
        "INSERT INTO tenant_members(tenant_id, user_id, role) VALUES (%s,%s,'owner')",
        (str(tenant_id), str(user_id)),
    )
    period_end = now + timedelta(days=TRIAL_DAYS)
    conn.execute(
        """INSERT INTO subscriptions(tenant_id, plan_id, status, period_start, period_end)
           VALUES (%s,%s,'trial',%s,%s)""",
        (str(tenant_id), str(plan["id"]), now.isoformat(), period_end.isoformat()),
    )

    lic = issue_license(
        conn, tenant_id=str(tenant_id), plan_id=str(plan["id"]),
        domains=list(domains or []), expires_at=period_end,
        note=f"{source}:{code}" if code else source,
    )
    if code:
        conn.execute(
            """INSERT INTO invitation_usages(invitation_code, user_id, tenant_id, device_fp)
               VALUES (%s,%s,%s,%s)""",
            (code, str(user_id), str(tenant_id), device_fp or None),
        )

    events = [{"event_id": str(uuid.uuid4()), "ts": now.isoformat(),
               "category": "lifecycle", "metric": "account.created", "value": 1,
               "meta": {"via": source, "code": code, "campaign": campaign}}]
    if code:
        events.append({"event_id": str(uuid.uuid4()), "ts": now.isoformat(),
                       "category": "lifecycle", "metric": "invitation.redeemed", "value": 1,
                       "meta": {"code": code, "campaign": campaign}})
    ingest_batch(conn, tenant_id=str(tenant_id), instance_fp=instance_fp or source, events=events)

    _audit(conn, action=f"account.{source}", target_type="tenant", target_id=tenant_id,
           actor_label="user",
           detail={"email": email, "plan": plan["code"], "trial_end": period_end.isoformat()},
           ip=ip)
    return {
        "user_id": str(user_id),
        "tenant_id": str(tenant_id),
        "license_id": lic["license_id"],
        "token": lic["token"],
        "plan": lic["plan"],
        "expires_at": period_end.isoformat(),
        "domains": list(domains or []),
    }


def revoke_code(conn, code: str, *, actor_label: str = "system") -> dict:
    """整批吊销：后续核销一律拒绝；已发出的 License 由 license.revoke 另行处理。"""
    row = execute(
        conn,
        """UPDATE invitations SET revoked = true WHERE code=%(c)s AND revoked=false
           RETURNING code""",
        {"c": code}, returning=True,
    )
    if row is None:
        raise InvitationError("not_found", "邀请码不存在或已吊销", 404)
    _audit(conn, action="invitation.revoke", target_type="invitation", target_id=code,
           actor_label=actor_label)
    return {"code": code, "revoked": True}


def _slug(conn, email: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", email.split("@")[0].lower()).strip("-") or "team"
    slug = f"{base[:24]}-{uuid.uuid4().hex[:6]}"
    while fetchone(conn, "SELECT 1 FROM tenants WHERE slug=%(s)s", {"s": slug}):
        slug = f"{base[:24]}-{uuid.uuid4().hex[:6]}"
    return slug
