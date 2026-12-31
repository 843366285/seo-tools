"""§6.6 白标：自定义域名校验 token（DNS TXT 持有证明）。

Revision ID: 0008_add_verify_token
Revises: 0007_signup_verify
Create Date: 2026-12-30

``tenant_branding.verify_token`` 是「域名持有者校验」的随机令牌：客户把
``_ffverify.<custom_domain>`` 的 TXT 记录配成该值即视为 verified。
"""
from alembic import op

revision = "0008_add_verify_token"
down_revision = "0007_signup_verify"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE tenant_branding ADD COLUMN IF NOT EXISTS verify_token text"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE tenant_branding DROP COLUMN IF EXISTS verify_token")
