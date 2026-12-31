"""§6.3 租户三角色席位：增删改 + 「至少一名 owner」不变量。"""
from __future__ import annotations

import sys
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from cloud.db import connect  # noqa: E402
from cloud.invitations import generate, redeem  # noqa: E402
from cloud.members import MemberError, add_member, list_members, remove_member, set_role  # noqa: E402
from cloud.scripts.privacy_requests import delete_tenant  # noqa: E402


class MembersTest(unittest.TestCase):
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

    def _open(self) -> tuple[str, str]:
        code = generate(self.conn, max_activations=1, prefix=f"MB{uuid.uuid4().hex[:6]}")[0]["code"]
        self.codes.append(code)
        r = redeem(self.conn, code=code, email=f"{uuid.uuid4().hex[:8]}@example.com",
                   domains=["members.example.com"])
        self.tenant_ids.append(r["tenant_id"])
        self.user_ids.append(r["user_id"])
        self.conn.commit()
        return r["tenant_id"], r["user_id"]

    def test_add_list_change_remove(self):
        tid, owner = self._open()
        a = add_member(self.conn, tenant_id=tid, email="alice@example.com", role="member")
        self.assertTrue(a["created"])
        b = add_member(self.conn, tenant_id=tid, email="bob@example.com", role="viewer")
        self.user_ids.extend([a["user_id"], b["user_id"]])
        members = {m["email"]: m["role"] for m in list_members(self.conn, tid)}
        self.assertEqual(members["alice@example.com"], "member")
        self.assertEqual(members["bob@example.com"], "viewer")
        self.assertEqual(sum(1 for m in members.values() if m == "owner"), 1)
        # 重复添加同角色幂等
        again = add_member(self.conn, tenant_id=tid, email="alice@example.com", role="member")
        self.assertFalse(again["changed"])
        # 改角色
        ch = set_role(self.conn, tenant_id=tid, user_id=a["user_id"], role="viewer")
        self.assertTrue(ch["changed"])
        # 移除 viewer
        remove_member(self.conn, tenant_id=tid, user_id=b["user_id"])
        emails = [m["email"] for m in list_members(self.conn, tid)]
        self.assertNotIn("bob@example.com", emails)
        audits = self.conn.execute(
            "SELECT action FROM audit_logs WHERE target_type='tenant' AND target_id=%s "
            "ORDER BY id", (tid,)).fetchall()
        got = {r[0] for r in audits}
        self.assertIn("tenant.member.added", got)
        self.assertIn("tenant.member.role", got)
        self.assertIn("tenant.member.removed", got)

    def test_last_owner_invariant(self):
        tid, owner = self._open()
        with self.assertRaises(MemberError) as ctx:
            set_role(self.conn, tenant_id=tid, user_id=owner, role="member")
        self.assertEqual(ctx.exception.code, "last_owner")
        self.conn.rollback()
        with self.assertRaises(MemberError) as ctx2:
            remove_member(self.conn, tenant_id=tid, user_id=owner)
        self.assertEqual(ctx2.exception.code, "last_owner")
        self.conn.rollback()
        # 有第二 owner 后可降原 owner
        second = add_member(self.conn, tenant_id=tid, email="second@example.com", role="owner")
        self.user_ids.append(second["user_id"])
        ok = set_role(self.conn, tenant_id=tid, user_id=owner, role="viewer")
        self.assertTrue(ok["changed"])
        self.assertEqual(len(list_members(self.conn, tid)), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
