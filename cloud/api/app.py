"""Flask 应用壳：每请求一连接；错误统一 JSON；语义对齐 contract/v1-openapi.yaml。"""
from __future__ import annotations

import os
import traceback
import uuid
from datetime import datetime, timezone

from flask import Flask, g, jsonify, request

from cloud.db import connect
from cloud.flags import get_flag
from cloud.ingest import IngestError, ingest_batch
from cloud.license.service import LicenseError, verify


def _error(code: str, message: str, status: int):
    return jsonify({"error": {"code": code, "message": message}}), status


def _bearer_token() -> str:
    header = request.headers.get("Authorization", "")
    if not header.lower().startswith("bearer "):
        raise LicenseError("missing_license", "缺少 Authorization: Bearer <license>", 401)
    token = header.split(" ", 1)[1].strip()
    if not token:
        raise LicenseError("missing_license", "Authorization 为空", 401)
    return token


def create_app(dsn: str | None = None) -> Flask:
    app = Flask(__name__)
    app.config["JSON_AS_ASCII"] = False
    dsn = dsn or os.environ.get("API_DATABASE_URL")
    # 服务形态启动即校验 License 签名私钥：缺失/不可解析立即失败，
    # 不允许运行期自动生成（会导致重建后已签发 License 全部验签失败）。
    from cloud.license.crypto import is_service_mode, public_key_fingerprint

    if is_service_mode():
        print(f"[license] 签名公钥指纹 {public_key_fingerprint()}")

    @app.before_request
    def _open_conn():
        g.conn = connect(dsn=dsn)

    @app.teardown_request
    def _close_conn(_exc):
        conn = getattr(g, "conn", None)
        if conn is not None:
            conn.close()

    @app.post("/v1/license/verify")
    def license_verify():
        body = request.get_json(silent=True) or {}
        try:
            info = verify(g.conn, _bearer_token(), domain=body.get("domain"))
        except LicenseError as e:
            return _error(e.code, e.message, e.http_status)
        return jsonify(info)

    @app.post("/v1/ingest")
    def ingest():
        body = request.get_json(silent=True) or {}
        try:
            info = verify(g.conn, _bearer_token())
            report = ingest_batch(
                g.conn,
                tenant_id=info["tenant_id"],
                instance_fp=str(body.get("instance_fp") or ""),
                events=body.get("events") or [],
            )
            g.conn.commit()
        except (LicenseError, IngestError) as e:
            g.conn.rollback()
            return _error(getattr(e, "code", "invalid_request"), e.message, e.http_status)
        except Exception:  # noqa: BLE001
            g.conn.rollback()
            traceback.print_exc()
            return _error("internal_error", "服务内部错误", 500)
        return jsonify(report)

    @app.post("/v1/signup")
    def signup():
        """§8.1 自助注册：邀请码或邮箱必填其一；开关关闭时 403。"""
        from cloud.signup import SignupError, register

        body = request.get_json(silent=True) or {}
        try:
            info = register(
                g.conn,
                email=body.get("email"), code=body.get("code"),
                name=str(body.get("name") or ""),
                domains=body.get("domains") or None,
                google_id_token=body.get("google_id_token"),
                instance_fp=str(body.get("instance_fp") or "signup"),
                ip=request.remote_addr,
            )
            g.conn.commit()
        except SignupError as e:
            g.conn.rollback()
            return _error(e.code, e.message, e.http_status)
        except Exception:  # noqa: BLE001
            g.conn.rollback()
            traceback.print_exc()
            return _error("internal_error", "服务内部错误", 500)
        return jsonify(info)

    @app.get("/v1/brand")
    def brand():
        """§6.6 白标：公开返回平台品牌默认值（无租户上下文，不含密钥）。"""
        from cloud.branding import effective

        return jsonify(effective(g.conn))

    @app.get("/v1/signup/verify")
    def signup_verify():
        """§8.1 邮箱激活：消费一次性 token，成功即开户。"""
        from cloud.signup import SignupError, verify_email

        try:
            info = verify_email(
                g.conn, token=str(request.args.get("token") or ""),
                instance_fp="signup-verify", ip=request.remote_addr,
            )
            g.conn.commit()
        except SignupError as e:
            g.conn.rollback()
            return _error(e.code, e.message, e.http_status)
        except Exception:  # noqa: BLE001
            g.conn.rollback()
            traceback.print_exc()
            return _error("internal_error", "服务内部错误", 500)
        return jsonify(info)

    @app.get("/v1/bi/embed/<dashboard>")
    def bi_embed(dashboard: str):
        """§6.7 租户侧嵌入签发：License Bearer 鉴权，RLS 绑定该 License 的租户。

        与后台 `/bi/embed/<id>` 同契约；密钥只从环境读取。仪表盘必须在
        sys_flags ``superset.dashboards`` 白名单内，防止越权签发任意资源。
        """
        from cloud.bi.embed import base_url, configured_dashboards, iframe_url
        from cloud.bi.guest_token import BITokenError, build_guest_token

        secret = os.environ.get("SUPERSET_SECRET_KEY", "")
        try:
            license_info = verify(g.conn, _bearer_token())
        except LicenseError as e:
            return _error(e.code, e.message, e.http_status)
        if len(secret.encode("utf-8")) < 32:
            return _error("bi_secret_missing",
                          "Superset SECRET_KEY 未配置或过短（<32 字节）", 503)

        base = base_url(g.conn)
        dashboards = configured_dashboards(g.conn)
        if not base or not dashboards:
            return _error("bi_not_configured",
                          "BI 未配置（缺 SUPERSET_BASE_URL 或 superset.dashboards）", 409)
        try:
            requested = str(uuid.UUID(dashboard))
        except ValueError:
            requested = dashboard.strip()
        allowed = set()
        for item in dashboards:
            try:
                allowed.add(str(uuid.UUID(item["id"])))
            except ValueError:
                allowed.add(item["id"].strip())
        if requested not in allowed:
            return _error("dashboard_not_found", f"仪表盘不在白名单: {dashboard}", 404)

        try:
            token = build_guest_token(
                dashboard_id=requested, secret=secret,
                tenant_id=str(license_info["tenant_id"]),
            )
        except BITokenError as exc:
            return _error(exc.code, exc.message, exc.http_status)
        ref = token["payload"]["resources"][0]["id"]
        url = iframe_url(base=base, dashboard_ref=ref, token=token["token"])
        return jsonify({
            "tenant_id": str(license_info["tenant_id"]),
            "dashboard_id": ref,
            "iframe_url": url,
            "expires_at": token["expires_at"],
            "rls": token["payload"]["rls"],
        })

    @app.post("/v1/billing/webhook/<provider>")
    def billing_webhook(provider: str):
        """§4.2 服务商 webhook HTTP 入口：先验签，再交给幂等登记 + 状态机。"""
        from cloud.billing.providers import WebhookVerificationError, get_provider
        from cloud.billing.webhook import UnknownSubscription, handle_webhook

        if str(get_flag(g.conn, "billing.provider", "off")).lower() == "off":
            # off=纯手动模式；线上模式（paddle/stripe）才接受 webhook
            return _error("billing_disabled", "未启用在线计费", 409)
        try:
            adapter = get_provider(provider)
        except ValueError:
            return _error("unknown_provider", f"不支持的 provider: {provider}", 404)
        if str(get_flag(g.conn, "billing.webhook.require_signature", "true")).lower() != "false":
            try:
                if not adapter.verify(dict(request.headers), request.get_data()):
                    return _error("invalid_signature", "webhook 签名校验失败", 401)
            except WebhookVerificationError as exc:
                return _error("invalid_signature", str(exc), 401)
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return _error("invalid_request", "webhook body 必须是 JSON")
        try:
            normalized = adapter.normalize(payload)
        except (ValueError, KeyError) as exc:
            return _error("unmapped_event", f"无法归一事件: {exc}")
        try:
            report = handle_webhook(g.conn, provider=provider, **normalized)
            g.conn.commit()
        except UnknownSubscription as exc:
            g.conn.rollback()
            # 未知订阅：配置/时序问题，记录后回 200 避免服务商无限重试
            print(f"[billing] 未知订阅 webhook: provider={provider} sub={exc}", flush=True)
            return jsonify({"handled": False, "error": "unknown_subscription"}), 200
        except Exception:  # noqa: BLE001
            g.conn.rollback()
            traceback.print_exc()
            return _error("internal_error", "服务内部错误", 500)
        return jsonify(report)

    @app.get("/v1/me/quota")
    def me_quota():
        try:
            info = verify(g.conn, _bearer_token())
        except LicenseError as e:
            return _error(e.code, e.message, e.http_status)
        return jsonify({
            "tenant_id": info["tenant_id"],
            "plan": {"code": info["plan"]["code"], "name": info["plan"]["name"]},
            "as_of": datetime.now(timezone.utc).isoformat(),
            "quota": info["quota"],
        })

    @app.get("/healthz")
    def healthz():
        try:
            g.conn.execute("SELECT 1")
            return jsonify({"ok": True})
        except Exception:  # noqa: BLE001
            return _error("db_unavailable", "数据库不可达", 503)

    @app.errorhandler(404)
    def _not_found(_e):
        return _error("not_found", "接口不存在", 404)

    @app.errorhandler(405)
    def _method_not_allowed(_e):
        return _error("method_not_allowed", "方法不允许", 405)

    return app


app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("API_PORT", "8070"))
    app.run(host="127.0.0.1", port=port)
