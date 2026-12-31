"""§4.7 纯手动模式：subscriptions.provider 允许 'manual'（手工激活/延期）。

schema v1 的 CHECK 只有 none/paddle/stripe；手动收款会把 provider 记为 manual，
需放开约束。payment_records 早已包含 manual。

Revision ID: 0005_provider_manual
Revises: 0004_tenant_profiles_note
Create Date: 2026-12-29
"""
from alembic import op

revision = "0005_provider_manual"
down_revision = "0004_tenant_profiles_note"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE subscriptions DROP CONSTRAINT IF EXISTS subscriptions_provider_check")
    op.execute(
        "ALTER TABLE subscriptions ADD CONSTRAINT subscriptions_provider_check "
        "CHECK (provider IN ('none','paddle','stripe','manual'))"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE subscriptions DROP CONSTRAINT IF EXISTS subscriptions_provider_check")
    op.execute(
        "ALTER TABLE subscriptions ADD CONSTRAINT subscriptions_provider_check "
        "CHECK (provider IN ('none','paddle','stripe'))"
    )
