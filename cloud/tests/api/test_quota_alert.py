"""§3.3 额度预警：达阈（quota.warn_ratio，默认 0.8）写 quota.warning 事件且同日幂等。"""
from __future__ import annotations

import sys
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from cloud.db import connect  # noqa: E402
from cloud.flags import get_flags  # noqa: E402
from cloud.ingest import ingest_batch  # noqa: E402
from cloud.invitations import generate, redeem  # noqa: E402
from cloud.scripts.privacy_requests import delete_tenant  # noqa: E402


def _events(conn, tenant_id: str, metric: str) -> int:
    row = conn.execute(
        "SELECT count(*) AS n FROM events WHERE tenant_id=%s AND metric=%s",
        (str(tenant_id), metric),
    ).fetchone()
    return int(row[0])


def _consume(conn, tenant_id: str, metric: str, total: int) -> dict:
    """按每批最多 500 条上报消耗事件。"""
    out = {"accepted": 0, "warnings": []}
    sent = 0
    while sent < total:
        n = min(200, total - sent)
        res = ingest_batch(
            conn,
            tenant_id=str(tenant_id),
            instance_fp="quota-test",
            events=[{"event_id": str(uuid.uuid4()), "category": "consumption",
                     "metric": metric, "value": 1} for _ in range(n)],
        )
        out["accepted"] += res["accepted"]
        out["warnings"].extend(res["warnings"])
        sent += n
    conn.commit()
    return out


class QuotaAlertTest(unittest.TestCase):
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

    def _open(self, plan_code: str = "trial") -> str:
        row = self.conn.execute("SELECT id FROM plans WHERE code=%s", (plan_code,)).fetchone()
        code = generate(self.conn, plan_id=str(row[0]), max_activations=1,
                        prefix=f"QA{uuid.uuid4().hex[:6]}")[0]["code"]
        self.codes.append(code)
        r = redeem(self.conn, code=code, email=f"{uuid.uuid4().hex[:8]}@example.com",
                   domains=["qa.example.com"])
        self.tenant_ids.append(r["tenant_id"])
        self.user_ids.append(r["user_id"])
        self.conn.commit()
        return r["tenant_id"]

    def test_threshold_triggers_once_and_is_idempotent(self):
        tid = self._open("trial")  # trial: serp.call=200, 阈值 0.8 → 160
        res = _consume(self.conn, tid, "serp.call", 160)
        self.assertEqual(res["accepted"], 160)
        self.assertEqual(len(res["warnings"]), 1)
        self.assertEqual(res["warnings"][0]["metric"], "serp.call")
        self.assertEqual(_events(self.conn, tid, "quota.warning"), 1)

        # 同日再消耗：不再重复发（幂等）
        res2 = _consume(self.conn, tid, "serp.call", 20)
        self.assertEqual(res2["warnings"], [])
        self.assertEqual(_events(self.conn, tid, "quota.warning"), 1)

    def test_below_threshold_no_warning(self):
        tid = self._open("trial")
        res = _consume(self.conn, tid, "serp.call", 50)  # 50 < 160
        self.assertEqual(res["warnings"], [])
        self.assertEqual(_events(self.conn, tid, "quota.warning"), 0)

    def test_warn_ratio_flag_configurable(self):
        old = self.conn.execute(
            "SELECT value FROM sys_flags WHERE key='quota.warn_ratio'").fetchone()
        try:
            self.conn.execute(
                "INSERT INTO sys_flags(key, value) VALUES ('quota.warn_ratio','0.5') "
                "ON CONFLICT (key) DO UPDATE SET value='0.5'")
            self.conn.commit()
            get_flags(self.conn, force=True)  # 测试内跳过 60s TTL 缓存
            tid = self._open("trial")  # 0.5*200 = 100
            res = _consume(self.conn, tid, "serp.call", 100)
            self.assertEqual(len(res["warnings"]), 1)
        finally:
            if old:
                self.conn.execute("UPDATE sys_flags SET value=%s WHERE key='quota.warn_ratio'",
                                  (old[0],))
            else:
                self.conn.execute("DELETE FROM sys_flags WHERE key='quota.warn_ratio'")
            self.conn.commit()
            get_flags(self.conn, force=True)

    def test_unlimited_metric_never_warns(self):
        tid = self._open("agency")  # agency: 全部 -1（不限量）
        res = _consume(self.conn, tid, "gsc.query", 5000)
        self.assertGreater(res["accepted"], 0)
        self.assertEqual(res["warnings"], [])
        self.assertEqual(_events(self.conn, tid, "quota.warning"), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
