"""§2.5 设备指纹限领：邀请码按「不同设备/实例指纹」限领。

- invitations.device_limit：每枚邀请码允许的不同指纹数（0=不限，兼容旧数据）；
- invitation_usages.device_fp：本次核销所用实例指纹（可空）。

（§6.3 三角色与 §4.6 退款在 schema v1 已预留：tenant_members.role CHECK
owner/member/viewer、payment_records.type 含 refund/chargeback，无需本迁移改动。）

Revision ID: 0003_device_roles_refund
Revises: 0002_plans_seed
Create Date: 2026-12-29
"""
from alembic import op

revision = "0003_device_roles_refund"
down_revision = "0002_plans_seed"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE invitations ADD COLUMN IF NOT EXISTS device_limit integer NOT NULL DEFAULT 0")
    op.execute("ALTER TABLE invitation_usages ADD COLUMN IF NOT EXISTS device_fp text")


def downgrade() -> None:
    op.execute("ALTER TABLE invitation_usages DROP COLUMN IF EXISTS device_fp")
    op.execute("ALTER TABLE invitations DROP COLUMN IF EXISTS device_limit")
