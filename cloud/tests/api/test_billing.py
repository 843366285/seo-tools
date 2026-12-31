"""§4 订阅支付 P2：provider 适配与验签、webhook 状态机幂等、续费/Dunning/对账、手动模式。"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import sys
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from cloud.billing import state_machine, sweep  # noqa: E402
from cloud.billing.providers import (PaddleAdapter, StripeAdapter,  # noqa: E402
                                     WebhookVerificationError, _to_cents)
from cloud.billing.service import BillingError, activate_manual, extend_manual  # noqa: E402
from cloud.billing.webhook import UnknownSubscription, handle_webhook  # noqa: E402
from cloud.db import connect  # noqa: E402
from cloud.flags import get_flags  # noqa: E402
from cloud.invitations import generate, redeem  # noqa: E402
from cloud.scripts.privacy_requests import delete_tenant  # noqa: E402


class BillingTestBase(unittest.TestCase):
    def setUp(self):
        self.conn = connect()
        self.tenant_ids: list[str] = []
        self.user_ids: list[str] = []
        self.codes: list[str] = []

    def tearDown(self):
        try:
            for tid in self.tenant_ids:
                delete_tenant(self.conn, uuid.UUID(tid))
            for uid in self.user_ids:
                self.conn.execute("DELETE FROM users WHERE id=%s", (uid,))
            for code in self.codes:
                self.conn.execute("DELETE FROM invitation_usages WHERE invitation_code=%s", (code,))
                self.conn.execute("DELETE FROM invitations WHERE code=%s", (code,))
            self.conn.commit()
        finally:
            self.conn.close()

    def _open(self, email: str | None = None) -> dict:
        code = generate(self.conn, max_activations=1, prefix=f"BL{uuid.uuid4().hex[:6]}")[0]["code"]
        self.codes.append(code)
        r = redeem(self.conn, code=code,
                   email=email or f"{uuid.uuid4().hex[:8]}@example.com",
                   domains=["bill.example.com"])
        self.tenant_ids.append(r["tenant_id"])
        self.user_ids.append(r["user_id"])
        self.conn.commit()
        return r

    def _sub_id(self, tenant_id: str) -> str:
        return str(self.conn.execute(
            "SELECT id FROM subscriptions WHERE tenant_id=%s", (tenant_id,)).fetchone()[0])

    def _set_provider(self, sub_id: str, provider: str = "paddle", sub_ref: str = "sub-test-1") -> None:
        self.conn.execute(
            "UPDATE subscriptions SET provider=%s, provider_sub_id=%s WHERE id=%s",
            (provider, sub_ref, sub_id))
        self.conn.commit()


class ProviderAdapterTest(BillingTestBase):
    def test_to_cents(self):
        self.assertEqual(_to_cents("29.00"), 2900)
        self.assertEqual(_to_cents(2900), 2900)
        self.assertEqual(_to_cents("0.07"), 7)

    def test_paddle_roundtrip_and_tamper(self):
        old = os.environ.get("PADDLE_WEBHOOK_SECRET")
        os.environ["PADDLE_WEBHOOK_SECRET"] = "whsec_test"
        try:
            body = {"event_type": "subscription.payment_succeeded", "occurred_at": "2026-12-29T00:00:00Z",
                    "data": {"subscription_id": "sub-x", "sale_gross": "29.00", "currency": "USD",
                             "next_bill_date": "2027-01-29"}}
            raw = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
            ts = "1767000000000"
            sig = hmac.new(b"whsec_test", f"{ts}:".encode() + raw, hashlib.sha256).hexdigest()
            headers = {"Paddle-Signature": f"ts={ts};h1={sig}"}
            self.assertTrue(PaddleAdapter().verify(headers, raw))
            self.assertFalse(PaddleAdapter().verify(headers, raw + b"x"))
            with self.assertRaises(WebhookVerificationError):
                PaddleAdapter().verify({}, raw)
            norm = PaddleAdapter().normalize(body)
            self.assertEqual(norm["event_type"], "invoice.paid")
            self.assertEqual(norm["payload"]["amount_cents"], 2900)
            self.assertEqual(norm["payload"]["subscription_id"], "sub-x")
        finally:
            if old is None:
                os.environ.pop("PADDLE_WEBHOOK_SECRET", None)
            else:
                os.environ["PADDLE_WEBHOOK_SECRET"] = old

    def test_no_secret_fails_closed(self):
        os.environ.pop("STRIPE_WEBHOOK_SECRET", None)
        self.assertFalse(StripeAdapter().verify({"Stripe-Signature": "t=1,v1=x"}, b"{}"))

    def test_stripe_verify_and_normalize(self):
        old = os.environ.get("STRIPE_WEBHOOK_SECRET")
        os.environ["STRIPE_WEBHOOK_SECRET"] = "whsec_stripe"
        try:
            body = {"id": "evt_1", "type": "invoice.paid",
                    "data": {"object": {"total": 29000, "currency": "usd",
                                        "subscription": "sub_stripe",
                                        "lines": {"data": [{"period": {"end": 1800000000}}]}}}}
            raw = json.dumps(body, separators=(",", ":")).encode()
            ts = "1767000000"
            sig = hmac.new(b"whsec_stripe", f"{ts}.".encode() + raw, hashlib.sha256).hexdigest()
            self.assertTrue(StripeAdapter().verify({"Stripe-Signature": f"t={ts},v1={sig}"}, raw))
            norm = StripeAdapter().normalize(body)
            self.assertEqual(norm["event_type"], "invoice.paid")
            self.assertEqual(norm["provider_event_id"], "evt_1")
            self.assertEqual(norm["payload"]["amount_cents"], 29000)
        finally:
            if old is None:
                os.environ.pop("STRIPE_WEBHOOK_SECRET", None)
            else:
                os.environ["STRIPE_WEBHOOK_SECRET"] = old


class WebhookStateMachineTest(BillingTestBase):
    def test_invoice_paid_rolls_period_idempotent(self):
        r = self._open()
        sid = self._sub_id(r["tenant_id"])
        self._set_provider(sid, sub_ref="sub-paid-1")
        # 未带周期 → roll_period 滚动
        out = handle_webhook(self.conn, provider="paddle", provider_event_id="evt-paid-1",
                             event_type="invoice.paid",
                             payload={"subscription_id": "sub-paid-1", "amount_cents": 2900,
                                      "currency": "USD"})
        self.conn.commit()
        self.assertTrue(out["handled"])
        sub = self.conn.execute("SELECT status, last_invoice_status FROM subscriptions WHERE id=%s",
                                (sid,)).fetchone()
        self.assertEqual((sub[0], sub[1]), ("active", "paid"))
        pay = self.conn.execute(
            "SELECT count(*) FROM payment_records WHERE subscription_id=%s AND type='payment'",
            (sid,)).fetchone()[0]
        self.assertEqual(pay, 1)
        renewed = self.conn.execute(
            "SELECT count(*) FROM events WHERE tenant_id=%s AND metric='subscription.renewed'",
            (r["tenant_id"],)).fetchone()[0]
        self.assertEqual(renewed, 1)
        # 重放：只登记一次，不叠加
        again = handle_webhook(self.conn, provider="paddle", provider_event_id="evt-paid-1",
                               event_type="invoice.paid",
                               payload={"subscription_id": "sub-paid-1", "amount_cents": 2900})
        self.conn.commit()
        self.assertTrue(again["duplicate"])
        self.assertEqual(self.conn.execute(
            "SELECT count(*) FROM payment_records WHERE subscription_id=%s", (sid,)).fetchone()[0], 1)

    def test_unknown_subscription(self):
        r = self._open()
        with self.assertRaises(UnknownSubscription):
            handle_webhook(self.conn, provider="stripe", provider_event_id="evt-x",
                           event_type="invoice.paid",
                           payload={"subscription_id": "nope", "amount_cents": 1})
        self.conn.rollback()

    def test_refund_recorded(self):
        r = self._open()
        sid = self._sub_id(r["tenant_id"])
        self._set_provider(sid, sub_ref="sub-refund-1")
        out = handle_webhook(self.conn, provider="paddle", provider_event_id="evt-refund-1",
                             event_type="refund",
                             payload={"subscription_id": "sub-refund-1", "amount_cents": 500,
                                      "currency": "USD", "reason": "chargeback"})
        self.conn.commit()
        self.assertTrue(out["handled"])
        row = self.conn.execute(
            "SELECT type, amount_cents FROM payment_records WHERE subscription_id=%s AND type='refund'",
            (sid,)).fetchone()
        self.assertEqual((row[0], row[1]), ("refund", 500))


class SweepAndManualTest(BillingTestBase):
    def test_dunning_transitions(self):
        r = self._open()
        tid, sid = r["tenant_id"], self._sub_id(r["tenant_id"])
        self._set_provider(sid, sub_ref="sub-dunning-1")
        # 构造逾期 active（周期已结束）
        self.conn.execute(
            "UPDATE subscriptions SET status='active', auto_renew=true, "
            "period_end = now() - interval '1 day' WHERE id=%s", (sid,))
        self.conn.commit()

        dry = sweep.run_dunning(self.conn, dry_run=True)
        self.assertIn(sid, dry["started"])
        self.conn.rollback()
        self.assertEqual(self.conn.execute("SELECT status FROM subscriptions WHERE id=%s",
                                           (sid,)).fetchone()[0], "active")

        rep = sweep.run_dunning(self.conn, dry_run=False)
        self.conn.commit()
        self.assertIn(sid, rep["started"])
        self.assertEqual(self.conn.execute("SELECT status FROM subscriptions WHERE id=%s",
                                           (sid,)).fetchone()[0], "past_due")
        ev = self.conn.execute(
            "SELECT count(*) FROM events WHERE tenant_id=%s AND metric='subscription.dunning_started'",
            (tid,)).fetchone()[0]
        self.assertEqual(ev, 1)

        # 宽限耗尽 → canceled
        self.conn.execute("UPDATE subscriptions SET grace_until = now() - interval '1 hour' WHERE id=%s",
                          (sid,))
        self.conn.commit()
        rep2 = sweep.run_dunning(self.conn, dry_run=False)
        self.conn.commit()
        self.assertIn(sid, rep2["canceled"])
        self.assertEqual(self.conn.execute("SELECT status FROM subscriptions WHERE id=%s",
                                           (sid,)).fetchone()[0], "canceled")

    def test_reconcile_flags_overdue(self):
        r = self._open()
        sid = self._sub_id(r["tenant_id"])
        self.conn.execute(
            "UPDATE subscriptions SET status='active', auto_renew=true, "
            "period_end = now() - interval '1 day' WHERE id=%s", (sid,))
        self.conn.commit()
        rep = sweep.reconcile(self.conn)
        self.assertIn(sid, rep["overdue"])

    def test_manual_mode_activate_extend(self):
        r = self._open()  # trial 订阅
        tid, sid = r["tenant_id"], self._sub_id(r["tenant_id"])
        res = activate_manual(self.conn, tenant_id=tid, plan_code="pro", days=30,
                              actor_label="admin")
        self.conn.commit()
        self.assertEqual(res["subscription_id"], sid)
        sub = self.conn.execute("SELECT status, provider FROM subscriptions WHERE id=%s",
                                (sid,)).fetchone()
        self.assertEqual((sub[0], sub[1]), ("active", "manual"))
        before = self.conn.execute("SELECT expires_at FROM licenses WHERE tenant_id=%s",
                                   (tid,)).fetchone()[0]
        ext = extend_manual(self.conn, subscription_id=sid, days=30, actor_label="admin")
        self.conn.commit()
        self.assertFalse(ext["duplicate"])
        after = self.conn.execute("SELECT expires_at FROM licenses WHERE tenant_id=%s",
                                  (tid,)).fetchone()[0]
        self.assertGreater(after, before)


class ApiWebhookTest(BillingTestBase):
    """§4.2 HTTP 入口：off 模式拒绝、验签失败 401、关闭验签后正常处理。"""

    def _set_flag(self, key: str, value: str | None) -> None:
        # sys_flags.value 是 jsonb：字符串需带引号（json.dumps），布尔/数字同理
        stored = None if value is None else json.dumps(value)
        if stored is None:
            self.conn.execute("DELETE FROM sys_flags WHERE key=%s", (key,))
        else:
            self.conn.execute(
                "INSERT INTO sys_flags(key,value) VALUES (%s,CAST(%s AS jsonb)) "
                "ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value", (key, stored))
        self.conn.commit()
        get_flags(self.conn, force=True)

    def test_http_endpoint(self):
        from cloud.api.app import app

        r = self._open()
        sid = self._sub_id(r["tenant_id"])
        self._set_provider(sid, sub_ref="sub-http-1")
        client = app.test_client()
        body = {"event_type": "subscription.payment_succeeded", "occurred_at": "x",
                "data": {"subscription_id": "sub-http-1", "sale_gross": "9.99"}}
        os.environ.pop("PADDLE_WEBHOOK_SECRET", None)
        try:
            # 默认 off → 409
            resp = client.post("/v1/billing/webhook/paddle", json=body)
            self.assertEqual(resp.status_code, 409)
            # 开启 paddle + 未配密钥且要求验签 → 401
            self._set_flag("billing.provider", "paddle")
            resp = client.post("/v1/billing/webhook/paddle", json=body)
            self.assertEqual(resp.status_code, 401)
            # 沙盒联调：关闭验签 → 200 handled
            self._set_flag("billing.webhook.require_signature", "false")
            resp = client.post("/v1/billing/webhook/paddle", json=body)
            self.assertEqual(resp.status_code, 200)
            self.assertTrue(resp.get_json()["handled"])
        finally:
            self._set_flag("billing.provider", None)
            self._set_flag("billing.webhook.require_signature", None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
