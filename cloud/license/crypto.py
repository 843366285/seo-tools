"""最小 JWT 实现（EdDSA/Ed25519），仅依赖 cryptography。

刻意不引入 PyJWT：License 只需签自己发的令牌，手写约 40 行，少一个依赖面。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

KEY_ENV = "LICENSE_SIGNING_KEY"
KEY_FILE = Path(__file__).resolve().parents[1] / ".license_ed25519"

_ALG_HEADER = {"alg": "EdDSA", "typ": "JWT"}


def is_service_mode() -> bool:
    """是否运行在服务形态（compose 注入 SERVICE=api/admin）。

    服务形态**禁止**自动生成签名密钥：容器无持久化卷，每次重建/多副本会各自
    生成不同私钥，导致已签发的 License 全部验签失败且不可恢复。
    """
    return os.environ.get("SERVICE", "").strip().lower() in {"api", "admin"}


class TokenError(Exception):
    """令牌无效/过期/被篡改。"""


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def load_private_key() -> Ed25519PrivateKey:
    pem = os.environ.get(KEY_ENV)
    if pem:
        return serialization.load_pem_private_key(pem.encode("utf-8"), password=None)
    if KEY_FILE.exists():
        return serialization.load_pem_private_key(KEY_FILE.read_bytes(), password=None)
    if is_service_mode():
        raise RuntimeError(
            f"生产形态（SERVICE={os.environ.get('SERVICE')}）必须通过环境变量 "
            f"{KEY_ENV} 注入固定的 Ed25519 私钥；自动生成会在重建/扩容后丢失签名身份，"
            "已签发 License 将全部验签失败。请用 scripts/gen_license_key.py 生成并注入。"
        )
    key = Ed25519PrivateKey.generate()
    KEY_FILE.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    print(f"[license] 未配置 {KEY_ENV}，已生成开发用签名密钥: {KEY_FILE}")
    return key


def sign(claims: dict[str, Any], key: Ed25519PrivateKey | None = None) -> str:
    key = key or load_private_key()
    header = _b64url_encode(json.dumps(_ALG_HEADER, separators=(",", ":")).encode())
    payload = _b64url_encode(json.dumps(claims, separators=(",", ":")).encode())
    signing_input = f"{header}.{payload}".encode("ascii")
    signature = key.sign(signing_input)
    return f"{header}.{payload}.{_b64url_encode(signature)}"


def public_key_pem(key: Ed25519PrivateKey | None = None) -> str:
    """验签公钥（SubjectPublicKeyInfo PEM）。仅公钥可对外分发——私钥永不导出。"""
    pub = (key or load_private_key()).public_key()
    return pub.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")


def public_key_fingerprint(key: Ed25519PrivateKey | None = None) -> str:
    """公钥 SHA-256 指纹（hex），供客户端固定/比对签名身份。"""
    raw = (key or load_private_key()).public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return hashlib.sha256(raw).hexdigest()


def decode(token: str, key: Ed25519PrivateKey | None = None, *,
           verify_exp: bool = True) -> dict[str, Any]:
    parts = token.split(".")
    if len(parts) != 3:
        raise TokenError("malformed token")
    header_b64, payload_b64, sig_b64 = parts
    try:
        header = json.loads(_b64url_decode(header_b64))
        if header.get("alg") != "EdDSA":
            raise TokenError("unsupported alg")
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        pubkey: Ed25519PublicKey = (key or load_private_key()).public_key()
        pubkey.verify(_b64url_decode(sig_b64), signing_input)
        claims = json.loads(_b64url_decode(payload_b64))
    except (InvalidSignature, ValueError, json.JSONDecodeError) as exc:
        raise TokenError(str(exc)) from exc
    if verify_exp and claims.get("exp") and float(claims["exp"]) < time.time():
        raise TokenError("expired")
    # verify_exp=False：容忍 JWT exp 已过，是否仍在宽限期由服务端台账
    # (licenses.expires_at + grace.days) 裁决——离线宽限要求令牌本身可过期读取。
    return claims
