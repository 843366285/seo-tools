"""§6.6 私有部署白标注入：把环境/JSON 里的品牌写入 sys_flags（平台层）。

用法（仓库根执行）：

    # 平台默认品牌：读环境变量
    BRAND_NAME="Agency SEO Cloud" BRAND_PRIMARY_COLOR="#1f2937" \
      .venv\\Scripts\\python.exe -m cloud.scripts.whitelabel_apply --from-env

    # 或直接给 JSON（字段名同 branding.PLATFORM_FIELDS）
    .venv\\Scripts\\python.exe -m cloud.scripts.whitelabel_apply \
      --json '{"name":"Agency SEO Cloud","primary_color":"#1f2937"}'

    # 租户级覆盖（Agency 客户专属品牌）：把 JSON 结果同时写进 tenant_branding
    ... --tenant-id <uuid> --tenant-json '{"brand_name":"客户品牌","custom_domain":"app.client.com"}'

    # 写入后立即做 DNS TXT 持有校验并回写 domain_status（§6.6 私有部署自动校验）
    ... --tenant-id <uuid> --tenant-json '{"custom_domain":"app.client.com"}' --verify-domain

输出为合并后的有效品牌 JSON（含 domain_status）；写入走审计 ``brand.platform`` /
``tenant.brand`` / ``tenant.domain``。``--verify-domain`` 时退出码：verified=0、
pending=2（TXT 记录还没配）、failed=3（值不匹配或解析异常）。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from cloud.branding import BrandError, effective, refresh_domain_status, set_platform, set_tenant
from cloud.db import connect

_ENV_KEYS = {
    "BRAND_NAME": "name",
    "BRAND_TAGLINE": "tagline",
    "BRAND_LOGO_URL": "logo_url",
    "BRAND_PRIMARY_COLOR": "primary_color",
    "BRAND_HOME_URL": "home_url",
    "BRAND_SIGNUP_HEADLINE": "signup_headline",
}


def _from_env() -> dict:
    fields = {}
    for env_key, field in _ENV_KEYS.items():
        value = os.environ.get(env_key)
        if value:
            fields[field] = value
    return fields


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="写入 §6.6 白标品牌（平台层，可选租户覆盖）")
    ap.add_argument("--json", help="平台品牌 JSON 字符串")
    ap.add_argument("--from-env", action="store_true", help="从 BRAND_* 环境变量读取")
    ap.add_argument("--tenant-id", help="同时写入该租户的 tenant_branding 覆盖")
    ap.add_argument("--tenant-json", help="租户覆盖 JSON（brand_name/custom_domain 等）")
    ap.add_argument("--verify-domain", action="store_true",
                    help="写入租户自定义域名后立即做 DNS TXT 校验并回写 "
                         "domain_status（需 dnspython；退出码 verified=0/pending=2/failed=3）")
    args = ap.parse_args(argv)

    if args.verify_domain and not args.tenant_id:
        ap.error("--verify-domain 需要与 --tenant-id 一起使用")

    fields = _from_env() if args.from_env else {}
    if args.json:
        payload = json.loads(args.json)
        if not isinstance(payload, dict):
            raise SystemExit("--json 必须是对象")
        fields.update(payload)
    if not fields and not args.tenant_json:
        ap.error("需要 --from-env / --json / --tenant-json 之一")

    tenant_fields = json.loads(args.tenant_json) if args.tenant_json else None
    with connect() as conn:
        try:
            if fields:
                set_platform(conn, fields=fields, actor_label="whitelabel-apply")
                conn.commit()
            if tenant_fields:
                set_tenant(conn, tenant_id=args.tenant_id, fields=tenant_fields,
                           actor_label="whitelabel-apply")
                conn.commit()
            result = effective(conn, tenant_id=args.tenant_id)
            domain_exit = 0
            check = None
            if args.verify_domain:
                try:
                    check = refresh_domain_status(
                        conn, tenant_id=args.tenant_id,
                        actor_label="whitelabel-apply")
                    conn.commit()
                    domain_exit = {"verified": 0, "pending": 2}.get(
                        check["domain_status"], 3)
                except BrandError as exc:
                    conn.rollback()
                    check = {"domain_status": "failed", "detail": exc.message}
                    domain_exit = 3
                result = effective(conn, tenant_id=args.tenant_id)
                result["domain_check"] = check
        except (BrandError, ValueError) as exc:
            conn.rollback()
            code = getattr(exc, "code", "invalid_json")
            print(json.dumps({"error": code, "message": str(exc)}, ensure_ascii=False),
                  file=sys.stderr)
            return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return domain_exit if args.verify_domain else 0


if __name__ == "__main__":
    raise SystemExit(main())
