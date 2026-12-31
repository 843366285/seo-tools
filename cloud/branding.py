"""§6.6 白标 / 私有部署：平台品牌默认值 + 租户级覆盖（Agency 档）。

分层：
- **平台层**走 ``sys_flags``（``brand.*``），私有部署时用
  ``cloud/scripts/whitelabel_apply.py`` 注入，随镜像/环境固化；
- **租户层**走 ``tenant_branding``（一个租户一条），Agency 客户可把控制台换成
  自己的名称/Logo/主色/注册页标题，并可登记自定义域名（仅
  ``domain_status='verified'`` 才对外作为可信域名）。

对外只暴露合并后的 ``effective``（平台默认 + 租户覆盖），避免出现「直接读
tenant_branding 漏默认」的实现分叉。
"""
from __future__ import annotations

import json
import re
import secrets

from cloud import flags
from cloud.audit import write_audit
from cloud.db import execute, fetchone

PLATFORM_FIELDS = ("name", "tagline", "logo_url", "primary_color", "home_url",
                   "signup_headline")
# 租户列名与平台字段的差异：表用 brand_name，对外统一叫 name
TENANT_FIELD_TO_PLATFORM = {"brand_name": "name"}
TENANT_OVERRIDE_FIELDS = ("brand_name", "tagline", "logo_url", "primary_color",
                         "home_url", "signup_headline", "custom_domain")

_HOST_RE = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}$")
_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")

_MAXLEN = {"name": 120, "tagline": 240, "logo_url": 2048, "primary_color": 16,
           "home_url": 2048, "signup_headline": 200, "custom_domain": 253}

# 域名持有者校验：TXT 记录 _ffverify.<custom_domain> = verify_token
_DOMAIN_RECORD_PREFIX = "_ffverify"


class BrandError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def _clean_url(value: str, field: str) -> str:
    v = value.strip()
    if not v:
        return ""
    if len(v) > _MAXLEN[field] or not (v.startswith("http://") or v.startswith("https://")):
        raise BrandError(f"invalid_{field}", f"{field} 必须是 http(s) URL 且不超过 {_MAXLEN[field]} 字符")
    return v


def _clean_domain(value: str) -> str:
    d = (value or "").strip().lower()
    if "://" in d:
        d = d.split("://", 1)[1]
    d = d.split("/", 1)[0].split("@")[-1].split(":")[0]
    if not d:
        return ""
    if len(d) > _MAXLEN["custom_domain"] or not _HOST_RE.match(d):
        raise BrandError("invalid_custom_domain", "custom_domain 必须是合法主机名（如 agency.example.com）")
    return d


def clean_fields(fields: dict, *, allowed: tuple[str, ...], domain_pending: bool = False) -> dict:
    """校验并归一化；返回仅含允许字段的 dict。unknown 字段一律拒绝。"""
    out: dict = {}
    for key, value in fields.items():
        if key not in allowed:
            raise BrandError("bad_field", f"未知字段：{key}")
        if key == "custom_domain":
            out[key] = _clean_domain(str(value or ""))
            continue
        v = "" if value is None else str(value).strip()
        lookup = TENANT_FIELD_TO_PLATFORM.get(key, key)
        maxlen = _MAXLEN.get(lookup, 240)
        if len(v) > maxlen:
            raise BrandError(f"invalid_{key}", f"{key} 超长（>{maxlen}）")
        if key in ("logo_url", "home_url"):
            out[key] = _clean_url(v, key)
            continue
        if key == "primary_color" and v and not _COLOR_RE.match(v):
            raise BrandError("invalid_primary_color", "primary_color 必须是 #RGB 或 #RRGGBB")
        out[key] = v
    return out


def _default_platform() -> dict:
    return {
        "name": flags.DEFAULTS["brand.name"],
        "tagline": flags.DEFAULTS["brand.tagline"],
        "logo_url": flags.DEFAULTS["brand.logo_url"],
        "primary_color": flags.DEFAULTS["brand.primary_color"],
        "home_url": flags.DEFAULTS["brand.home_url"],
        "signup_headline": flags.DEFAULTS["brand.signup_headline"],
    }


def get_platform(conn) -> dict:
    f = flags.get_flags(conn)
    base = _default_platform()
    for key in PLATFORM_FIELDS:
        raw = f.get(f"brand.{key}")
        if raw is not None:
            base[key] = raw if isinstance(raw, str) else str(raw)
    return base


def set_platform(conn, *, fields: dict, actor_label: str = "system") -> dict:
    cleaned = clean_fields(fields, allowed=PLATFORM_FIELDS)
    if not cleaned:
        raise BrandError("empty", "未提供任何可更新字段")
    for key, value in cleaned.items():
        execute(
            conn,
            "INSERT INTO sys_flags(key,value) VALUES (%(k)s, CAST(%(v)s AS jsonb)) "
            "ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value",
            {"k": f"brand.{key}", "v": json.dumps(value, ensure_ascii=False)},
        )
    flags.get_flags(conn, force=True)
    write_audit(conn, action="brand.platform", target_type="platform", target_id="brand",
                actor_label=actor_label, detail={"updated": sorted(cleaned)})
    return get_platform(conn)


def get_tenant(conn, tenant_id: str) -> dict | None:
    t = fetchone(conn, "SELECT id FROM tenants WHERE id=%(t)s", {"t": str(tenant_id)})
    if t is None:
        raise BrandError("tenant_not_found", "租户不存在", 404)
    row = fetchone(
        conn,
        """SELECT tenant_id, brand_name, logo_url, primary_color, custom_domain,
                  domain_status, signup_headline, verify_token, updated_at
           FROM tenant_branding WHERE tenant_id=%(t)s""",
        {"t": str(tenant_id)},
    )
    if row is None:
        return None
    return {
        "tenant_id": str(row["tenant_id"]),
        "brand_name": row["brand_name"],
        "logo_url": row["logo_url"],
        "primary_color": row["primary_color"],
        "custom_domain": row["custom_domain"],
        "domain_status": row["domain_status"],
        "signup_headline": row["signup_headline"],
        "verify_token": row["verify_token"],
        "updated_at": row["updated_at"].isoformat(),
    }


def set_tenant(conn, *, tenant_id: str, fields: dict,
               actor_label: str = "system") -> dict:
    cleaned = clean_fields(fields, allowed=TENANT_OVERRIDE_FIELDS)
    if not cleaned:
        raise BrandError("empty", "未提供任何可更新字段")
    current = get_tenant(conn, tenant_id) or {
        "brand_name": "", "logo_url": None, "primary_color": None,
        "custom_domain": None, "domain_status": "pending", "signup_headline": None,
    }
    new_domain = cleaned.get("custom_domain", current["custom_domain"])
    # 域名变更后必须重新验证，不允许带着旧的 verified 状态换域名；
    # 同时换发校验 token（旧 TXT 值立即失效）。
    domain_changed = new_domain != current["custom_domain"]
    domain_status = "pending" if domain_changed else current["domain_status"]
    verify_token = current.get("verify_token") or secrets.token_urlsafe(24)
    if domain_changed or not verify_token:
        verify_token = secrets.token_urlsafe(24)
    execute(
        conn,
        """INSERT INTO tenant_branding(tenant_id, brand_name, logo_url, primary_color,
                                        custom_domain, domain_status, signup_headline,
                                        verify_token)
           VALUES (%(t)s, %(bn)s, %(lu)s, %(pc)s, %(cd)s, %(ds)s, %(sh)s, %(vt)s)
           ON CONFLICT (tenant_id) DO UPDATE SET
             brand_name=EXCLUDED.brand_name, logo_url=EXCLUDED.logo_url,
             primary_color=EXCLUDED.primary_color, custom_domain=EXCLUDED.custom_domain,
             domain_status=EXCLUDED.domain_status,
             signup_headline=EXCLUDED.signup_headline,
             verify_token=EXCLUDED.verify_token, updated_at=now()""",
        {
            "t": str(tenant_id),
            "bn": cleaned.get("brand_name", current["brand_name"]),
            "lu": cleaned.get("logo_url", current["logo_url"]),
            "pc": cleaned.get("primary_color", current["primary_color"]),
            "cd": new_domain,
            "ds": domain_status,
            "sh": cleaned.get("signup_headline", current["signup_headline"]),
            "vt": verify_token,
        },
    )
    write_audit(conn, action="tenant.brand", target_type="tenant", target_id=tenant_id,
                actor_label=actor_label, detail={"updated": sorted(cleaned),
                                                 "domain_status": domain_status})
    return get_tenant(conn, tenant_id)


def check_custom_domain(domain: str, expected_token: str) -> dict:
    """DNS TXT 持有校验：`_ffverify.<domain>` 的值等于 expected_token 即 verified。

    记录不存在（NXDOMAIN/NoAnswer）返回 ``pending``（客户还没配）；值不匹配返回
    ``failed``；解析器异常返回 ``failed`` 并附 detail（``dns_error``）。
    """
    d = _clean_domain(domain)
    if not expected_token:
        return {"status": "failed", "detail": "缺少 verify_token"}
    name = f"{_DOMAIN_RECORD_PREFIX}.{d}"
    try:
        import dns.resolver

        answers = dns.resolver.resolve(name, "TXT")
    except Exception as exc:  # noqa: BLE001 - NXDOMAIN/NoAnswer/超时等
        err_name = type(exc).__name__
        pending = err_name in ("NXDOMAIN", "NoAnswer", "NoNameservers")
        return {
            "status": "pending" if pending else "failed",
            "record": name,
            "detail": f"{err_name}: {exc}",
        }
    values = []
    for rdata in answers:
        values.extend(s.decode() if isinstance(s, bytes) else str(s)
                     for s in rdata.strings)
    if expected_token in values:
        return {"status": "verified", "record": name, "values": values}
    return {"status": "failed", "record": name, "values": values,
            "detail": "TXT 值与 verify_token 不匹配"}


def refresh_domain_status(conn, *, tenant_id: str,
                         actor_label: str = "system") -> dict:
    """对租户当前 custom_domain 做一次 DNS 校验并回写 domain_status。"""
    row = get_tenant(conn, tenant_id)
    if row is None or not row.get("custom_domain"):
        raise BrandError("domain_missing", "该租户尚未登记自定义域名", 400)
    result = check_custom_domain(row["custom_domain"], row.get("verify_token") or "")
    status = result["status"]
    if status != row["domain_status"]:
        execute(
            conn,
            "UPDATE tenant_branding SET domain_status=%(s)s, updated_at=now() "
            "WHERE tenant_id=%(t)s",
            {"s": status, "t": str(tenant_id)},
        )
        write_audit(conn, action="tenant.domain", target_type="tenant",
                    target_id=str(tenant_id), actor_label=actor_label,
                    detail={"domain": row["custom_domain"], "status": status,
                             "check": result})
    return {"domain_status": status, "check": result,
            "tenant_id": str(tenant_id)}


def effective(conn, *, tenant_id: str | None = None) -> dict:
    """合并平台默认 + 租户覆盖；未验证的自定义域名不作为可信域名输出。"""
    brand = get_platform(conn)
    if tenant_id is not None:
        row = get_tenant(conn, tenant_id)
        if row:
            for key in ("brand_name", "tagline", "logo_url", "primary_color",
                        "home_url", "signup_headline"):
                value = row.get(key)
                if value not in (None, ""):
                    brand[TENANT_FIELD_TO_PLATFORM.get(key, key)] = value
            brand["custom_domain"] = row["custom_domain"]
            brand["domain_status"] = row["domain_status"]
    brand["verified_custom_domain"] = (
        brand.get("custom_domain") if brand.get("domain_status") == "verified" else None
    )
    return brand
