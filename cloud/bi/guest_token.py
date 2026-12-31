"""§6.7 Superset guest token（HS256 JWT），用于后台 iframe 承载页。

契约对齐 Superset embedded 的 guest token：载荷含 ``user`` / ``resources`` /
``rls`` / ``exp``，用 Superset 的 ``SECRET_KEY`` 以 HS256 签名。行级隔离通过
``rls=[{"clause": "tenant_id = '<uuid>'"}]`` 表达，由 Superset 在查询时注入，
因此 BI 数据源账号只需只读权限即可（见 deploy/superset/ro_role.sql）。

自研边界：本模块只负责**签发与校验**；Superset 服务本身用
``cloud/deploy/superset/docker-compose.yml`` 起，密钥必须与 ``SECRET_KEY`` 一致。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import jwt


class BITokenError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def _dashboard_ref(value: str) -> str:
    v = str(value or "").strip()
    try:
        return str(uuid.UUID(v))
    except ValueError:
        pass
    if v.isdigit():  # 旧版数值 id
        return v
    raise BITokenError("invalid_dashboard", "dashboard id 必须是 UUID 或数字")


def _clean_clause(clause: str) -> str:
    c = (clause or "").strip()
    if not c or len(c) > 500 or ";" in c or "--" in c:
        raise BITokenError("invalid_rls", "rls clause 非法（空/超长/含分号或注释）")
    return c


def build_guest_token(*, dashboard_id: str, secret: str,
                      tenant_id: str | None = None, rls_clauses=(),
                      ttl_seconds: int = 600,
                      username: str = "bi-guest") -> dict:
    """生成 guest token 及其明文载荷；签名失败/参数非法抛 BITokenError。"""
    ref = _dashboard_ref(dashboard_id)
    # HS256 建议密钥 >=32 字节；否则 PyJWT 仅告警仍可用，生产必须设长随机值
    if not secret or len(secret) < 32:
        raise BITokenError("missing_secret", "Superset SECRET_KEY 缺失或过短（<32 字节）")

    now = datetime.now(timezone.utc)
    exp = now + timedelta(seconds=max(30, min(int(ttl_seconds), 3600)))

    rls = [{"clause": _clean_clause(c)} for c in rls_clauses]
    if tenant_id:
        try:
            tid = str(uuid.UUID(str(tenant_id)))
        except ValueError as exc:
            raise BITokenError("invalid_tenant", "tenant_id 不是合法 UUID") from exc
        rls.append({"clause": f"tenant_id = '{tid}'"})

    payload = {
        "user": {"username": username[:64], "first_name": "BI", "last_name": "Guest",
                 "email": ""},
        "resources": [{"type": "dashboard", "id": ref}],
        "rls": rls,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(payload, secret, algorithm="HS256")
    return {"token": token, "payload": payload,
            "expires_at": exp.isoformat()}


def decode_guest_token(token: str, secret: str) -> dict:
    """验签并解出载荷（过期/篡改/算法不符一律 BITokenError）。"""
    if not secret:
        raise BITokenError("missing_secret", "缺少 SECRET_KEY", 400)
    try:
        return jwt.decode(token, secret, algorithms=["HS256"],
                          options={"require": ["exp"]})
    except jwt.ExpiredSignatureError as exc:
        raise BITokenError("token_expired", "guest token 已过期", 401) from exc
    except jwt.InvalidTokenError as exc:
        raise BITokenError("invalid_token", f"guest token 校验失败：{exc}", 401) from exc
