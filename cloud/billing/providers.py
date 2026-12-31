"""支付服务商适配层（§4.1）：PaymentProvider 接口 + Paddle / Stripe 实现。

约定：
- 金额一律 **bigint 最小货币单位**（cents），禁止 float 参与计算；
- 每个 adapter 只负责两件事：``verify`` 校验 webhook 签名、``normalize``
  把厂商原始事件归一成内部 ``{event_type, provider_event_id, payload}``；
- 密钥只从环境变量读取（PADDLE_WEBHOOK_SECRET / STRIPE_WEBHOOK_SECRET 等），
  不落库、不进日志；未配置密钥时 verify 直接 False（fail closed）。

Paddle 为 MoR（记录商户）模式，OSS/VAT 由其处理；Stripe 为备选。
"""
from __future__ import annotations

import hashlib
import hmac
import os
from typing import Any, Protocol

# 厂商事件 → 内部事件（与 cloud.billing.webhook.SUPPORTED_EVENTS 对应）
EVENT_MAP = {
    "paddle": {
        "subscription.payment_succeeded": "invoice.paid",
        "subscription.payment_failed": "payment_failed",
        "subscription.payment_refunded": "refund",          # 预留，webhook 层按需扩展
        "subscription.updated": "subscription.updated",     # 预留
        "subscription.canceled": "subscription.canceled",
    },
    "stripe": {
        "invoice.paid": "invoice.paid",
        "invoice.payment_failed": "payment_failed",
        "charge.refunded": "refund",
        "customer.subscription.deleted": "subscription.canceled",
    },
}


class WebhookVerificationError(Exception):
    """签名缺失或不匹配。"""


class PaymentProvider(Protocol):
    name: str

    def verify(self, headers: dict, body: bytes) -> bool: ...

    def normalize(self, body: dict) -> dict:
        """返回 {event_type, provider_event_id, payload}。"""


def _secret(env_key: str) -> str:
    return (os.environ.get(env_key) or "").strip()

class PaddleAdapter:
    """Paddle Classic webhook（MoR）。

    签名头：``Paddle-Signature: ts=<毫秒时间戳>;h1=<hex hmac-sha256>``
    消息：``"<ts>:" + 原始 body 文本``（按字节原文参与 HMAC，不做重序列化，避免
    字段序歧义）。生产接入前应在沙盒用真实回调核对本实现与 Paddle 签名串构造
    是否一致（见 §11.7 验收项）；不一致时以官方算法为准调整此处。
    """

    name = "paddle"

    def verify(self, headers: dict, body: bytes) -> bool:
        secret = _secret("PADDLE_WEBHOOK_SECRET")
        if not secret:
            return False
        raw = ""
        for k, v in headers.items():
            if k.lower() == "paddle-signature":
                raw = v
                break
        if not raw or ";h1=" not in raw:
            raise WebhookVerificationError("缺少 Paddle-Signature(ts;h1)")
        ts_part, _, sig = raw.partition(";h1=")
        ts = ts_part.split("=", 1)[-1]
        msg = f"{ts}:".encode() + body
        expect = hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expect, sig.strip())

    def normalize(self, body: dict) -> dict:
        event = str(body.get("event_type") or body.get("alert_name") or "")
        mapped = EVENT_MAP["paddle"].get(event)
        if mapped is None:
            raise ValueError(f"未映射的 Paddle 事件: {event}")
        data = body.get("data") or body
        sub = data.get("subscription_id") or data.get("id") or body.get("subscription_id")
        return {
            "event_type": mapped,
            "provider_event_id": str(body.get("occurred_at") or body.get("alert_id") or event),
            "payload": {
                "subscription_id": str(sub) if sub else None,
                "amount_cents": _to_cents(data.get("sale_gross") or data.get("amount")),
                "currency": data.get("currency", "USD"),
                "period_start": data.get("next_bill_date"),
                "period_end": data.get("next_bill_date"),
                "provider_ref": data.get("order_id") or data.get("receipt_url"),
                "raw_event": event,
            },
        }


class StripeAdapter:
    """Stripe webhook（备选）。签名：``Stripe-Signature: t=<ts>,v1=<sig>``。"""

    name = "stripe"

    def verify(self, headers: dict, body: bytes) -> bool:
        secret = _secret("STRIPE_WEBHOOK_SECRET")
        if not secret:
            return False
        raw = ""
        for k, v in headers.items():
            if k.lower() == "stripe-signature":
                raw = v
                break
        if not raw:
            raise WebhookVerificationError("缺少 Stripe-Signature")
        parts = dict(p.split("=", 1) for p in raw.split(",") if "=" in p)
        ts, sig = parts.get("t", ""), parts.get("v1", "")
        if not ts or not sig:
            raise WebhookVerificationError("Stripe-Signature 缺 t/v1")
        msg = f"{ts}.".encode() + body
        expect = hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expect, sig)

    def normalize(self, body: dict) -> dict:
        event = str(body.get("type") or "")
        mapped = EVENT_MAP["stripe"].get(event)
        if mapped is None:
            raise ValueError(f"未映射的 Stripe 事件: {event}")
        data = (body.get("data") or {}).get("object") or {}
        sub = data.get("subscription")
        if isinstance(sub, dict):
            sub = sub.get("id")
        items = (((data.get("lines") or {}).get("data")) or [{}])
        total = data.get("total") or data.get("amount_paid") or 0
        return {
            "event_type": mapped,
            "provider_event_id": str(body.get("id") or ""),
            "payload": {
                "subscription_id": str(sub) if sub else None,
                "amount_cents": int(total),
                "currency": (data.get("currency") or "usd").upper(),
                "period_start": None,
                "period_end": data.get("lines", {}).get("data", [{}])[0].get("period", {}).get("end")
                            if items and isinstance(items[0], dict) else None,
                "provider_ref": data.get("payment_intent") or data.get("charge"),
                "raw_event": event,
            },
        }


def get_provider(name: str) -> PaddleAdapter | StripeAdapter:
    if name == "paddle":
        return PaddleAdapter()
    if name == "stripe":
        return StripeAdapter()
    raise ValueError(f"未知 provider: {name}")


def _to_cents(amount: Any) -> int:
    """金额 → bigint 最小单位；入参可为字符串元（Paddle sale_gross）或整数分。"""
    if amount is None:
        return 0
    if isinstance(amount, int):
        return amount
    text = str(amount).strip().replace(",", "")
    try:
        if "." in text:
            # 字符串元 → 分（四舍五入到分）
            return int(round(float(text) * 100))
        return int(text)  # 无小数点视为已是分
    except ValueError:
        return 0
