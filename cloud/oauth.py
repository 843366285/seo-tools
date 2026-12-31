"""第三方登录（§8.1）：Google OAuth ``id_token`` 校验。

仅做「不依赖前端 SDK 的服务端校验」：客户端把 Google 登录拿到的 ``id_token``
随注册请求提交，此处用 Google 官方 ``google-auth`` 验签并核对
``aud == GOOGLE_OAUTH_CLIENT_ID``、``email_verified``；通过后按邮箱匹配/开户。

未配置环境变量时返回 ``oauth_not_supported``（501），与历史占位行为一致。
"""
from __future__ import annotations

import os

_ENV_CLIENT_ID = "GOOGLE_OAUTH_CLIENT_ID"


class OAuthError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def client_id() -> str:
    return os.environ.get(_ENV_CLIENT_ID, "").strip()


def claims_from_id_token(id_token: str) -> dict:
    """校验 Google ``id_token``，成功返回 {email, name, sub}。

    异常：未配置 ``GOOGLE_OAUTH_CLIENT_ID`` → 501；验签失败/过期 → 401；
    邮箱缺失或未验证 → 400。
    """
    cid = client_id()
    if not cid:
        raise OAuthError(
            "oauth_not_supported",
            "Google OAuth 未配置（缺 GOOGLE_OAUTH_CLIENT_ID）", 501,
        )
    token = (id_token or "").strip()
    if not token:
        raise OAuthError("oauth_invalid_token", "id_token 为空", 400)

    try:
        import google.oauth2.id_token as id_token_mod
        import requests

        claims = id_token_mod.verify_oauth2_token(
            token, requests.Request(), audience=cid,
            clock_skew_in_seconds=10,
        )
    except Exception as exc:  # noqa: BLE001 - google-auth 抛多种校验异常
        raise OAuthError("oauth_invalid_token", f"id_token 校验失败: {exc}", 401) from exc

    email = str(claims.get("email") or "").strip().lower()
    if not email:
        raise OAuthError("oauth_email_missing", "id_token 未携带邮箱", 400)
    if claims.get("email_verified") is not True:
        raise OAuthError(
            "oauth_email_unverified", "Google 账号邮箱未验证，无法用于注册", 400,
        )
    return {
        "email": email,
        "name": str(claims.get("name") or ""),
        "sub": str(claims.get("sub") or ""),
    }
