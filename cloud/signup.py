"""自助门户注册服务（§8.1）：``signup.enabled`` 开关 + 公共注册。

模式（共用同一套 tenant / invite / license 服务）：
- **邀请码**：走 ``invitations.redeem``（含全部防滥用与归因）；
- **邮箱**：无码自助注册；``signup.verify_email=true`` 时先落 ``signup_tokens``
  并发激活邮件，点击后 ``verify_email`` 消费 token 才真正开户（见
  ``cloud/notifications.py`` 的 Log/SMTP 后端）；关闭时维持「邮箱即开」。
- **Google OAuth**：``GOOGLE_OAUTH_CLIENT_ID`` 已配置则用 ``google-auth``
  验签 id_token 并开户（见 ``cloud/oauth.py``），未配置返回 501。

``signup.enabled=False``（默认）时一律拒绝，仅保留后台手动开户 + 发卡。
"""
from __future__ import annotations

import re
import uuid

from cloud.db import fetchone
from cloud.flags import get_flag
from cloud.invitations import InvitationError, open_account, redeem
from cloud.notifications import LogNotifier

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_VERIFY_TTL_HOURS = 24


class SignupError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def enabled(conn) -> bool:
    return bool(get_flag(conn, "signup.enabled", False))


def _verify_required(conn) -> bool:
    return str(get_flag(conn, "signup.verify_email", "false")).lower() == "true"


def _base_url(conn) -> str:
    return (
        str(get_flag(conn, "signup.base_url", "")
            or "http://127.0.0.1:5000").rstrip("/") + "/v1/signup/verify?token="
    )


def register(conn, *, email: str | None = None, code: str | None = None,
             name: str = "", domains: list[str] | None = None,
             google_id_token: str | None = None, instance_fp: str = "signup",
             ip: str | None = None, notifier=None,
             verify_email: bool | None = None) -> dict:
    """注册入口；返回账户信息或 ``{"pending_verification": true, ...}``。

    ``notifier`` 可注入（测试假件）；缺省取 ``notifications.get_notifier()``。
    """
    if not enabled(conn):
        raise SignupError("signup_disabled", "自助注册未开启（signup.enabled=false）", 403)

    if google_id_token:
        from cloud.oauth import OAuthError, claims_from_id_token

        try:
            claims = claims_from_id_token(google_id_token)
        except OAuthError as exc:
            raise SignupError(exc.code, exc.message, exc.http_status) from exc
        email = claims["email"]
        name = name or claims.get("name", "")

    if not code and not email:
        raise SignupError("need_email_or_code", "邮箱与邀请码至少提供一项")

    if code:
        try:
            return redeem(conn, code=code, email=(email or "").strip().lower(),
                          name=name, domains=domains, instance_fp=instance_fp,
                          device_fp="", ip=ip)
        except InvitationError as exc:
            raise SignupError(exc.code, exc.message, exc.http_status) from exc

    email = (email or "").strip().lower()
    if not _EMAIL_RE.match(email):
        raise SignupError("invalid_email", "邮箱格式不正确")
    exists = fetchone(conn, "SELECT 1 FROM users WHERE email=%(e)s", {"e": email})
    if exists:
        raise SignupError("email_taken", "该邮箱已注册，请直接登录或使用邀请码", 409)

    need_verify = _verify_required(conn) if verify_email is None else bool(verify_email)
    if need_verify:
        return _create_pending(
            conn, email=email, name=name, domains=domains,
            instance_fp=instance_fp, ip=ip,
            notifier=notifier or _default_notifier(),
        )

    plan = fetchone(conn, "SELECT id FROM plans WHERE code='trial' AND active")
    if plan is None:
        raise SignupError("plan_missing", "试用方案未配置", 500)
    return open_account(
        conn, email=email, name=name, domains=domains, plan_id=str(plan["id"]),
        campaign="self-signup", instance_fp=instance_fp, source="signup", ip=ip,
    )


def _default_notifier():
    from cloud.notifications import get_notifier

    return get_notifier()


def _create_pending(conn, *, email: str, name: str, domains: list[str] | None,
                    instance_fp: str, ip: str | None, notifier) -> dict:
    """落一条未消费的 ``signup_tokens`` 并发激活邮件（不建租户）。"""
    import json

    cur = conn.execute(
        """INSERT INTO signup_tokens (email, name, domains, expires_at)
           VALUES (%(e)s, %(n)s, CAST(%(d)s AS jsonb),
                   now() + make_interval(hours => %(ttl)s))
           RETURNING id, expires_at""",
        {
            "e": email, "n": name,
            "d": json.dumps(domains or []),
            "ttl": str(int(_VERIFY_TTL_HOURS)),
        },
    )
    row = cur.fetchone()
    token_id, expires_at = row[0], row[1]
    link = f"{_base_url(conn)}{token_id}"
    sender = str(get_flag(conn, "signup.mail_from", "") or "")
    ok = notifier.send(
        to=email,
        subject="验证你的邮箱以开通账号",
        text=f"请点击链接完成注册：{link}\n链接 {_VERIFY_TTL_HOURS} 小时内有效。",
        html=(f'<p>请点击 <a href="{link}">完成注册</a>。'
              f"</p><p>链接 {_VERIFY_TTL_HOURS} 小时内有效。</p>"),
        sender=sender,
    )
    if not ok:
        raise SignupError(
            "signup_mail_failed", "激活邮件发送失败，请稍后重试或联系管理员", 502,
        )
    return {
        "pending_verification": True,
        "email": email,
        "token_id": str(token_id),
        "expires_at": expires_at.isoformat(),
    }


def verify_email(conn, *, token: str, instance_fp: str = "signup",
                 ip: str | None = None) -> dict:
    """消费激活 token 并开户（一次性、过期失效）。"""
    raw = (token or "").strip()
    try:
        uuid.UUID(raw)
    except (ValueError, AttributeError):
        raise SignupError("invalid_token", "无效的激活链接", 400)
    cur = conn.execute(
        """SELECT id, email, name, domains, expires_at, consumed_at
             FROM signup_tokens WHERE id=%(t)s FOR UPDATE""",
        {"t": raw},
    )
    row = cur.fetchone()
    if row is None:
        raise SignupError("invalid_token", "无效的激活链接", 404)
    token_id, email, name, domains_json, expires_at, consumed_at = row
    now_row = conn.execute("SELECT now() AS n").fetchone()
    db_now = now_row[0]
    if consumed_at is not None:
        raise SignupError("token_already_used", "该激活链接已被使用", 409)
    if expires_at <= db_now:
        raise SignupError("token_expired", "激活链接已过期，请重新注册", 410)
    exists = fetchone(conn, "SELECT 1 FROM users WHERE email=%(e)s", {"e": email})
    if exists:
        raise SignupError("email_taken", "该邮箱已注册，请直接登录", 409)
    conn.execute(
        "UPDATE signup_tokens SET consumed_at=now() WHERE id=%(t)s", {"t": raw}
    )
    domains = domains_json
    if isinstance(domains, str):  # 兼容直接 SQL 插入的文本形态
        import json

        domains = json.loads(domains)
    plan = fetchone(conn, "SELECT id FROM plans WHERE code='trial' AND active")
    if plan is None:
        raise SignupError("plan_missing", "试用方案未配置", 500)
    info = open_account(
        conn, email=email, name=name, domains=domains, plan_id=str(plan["id"]),
        campaign="self-signup", instance_fp=instance_fp, source="signup", ip=ip,
    )
    info["verified"] = True
    return info
