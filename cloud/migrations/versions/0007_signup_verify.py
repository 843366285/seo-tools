"""§8.1 自助注册邮箱验证：一次性激活 token。

``signup_tokens`` 仅存激活所需的邮箱与过期时间；账号/License/租户仍在点击
验证链接后创建（未验证不占 email、不发 License）。私有用例可整表清空。

Revision ID: 0007_signup_verify
Revises: 0006_whitelabel
Create Date: 2026-12-30
"""
from alembic import op

revision = "0007_signup_verify"
down_revision = "0006_whitelabel"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS signup_tokens (
          id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          email      text NOT NULL,
          name       text NOT NULL DEFAULT '',
          domains    jsonb,
          expires_at timestamptz NOT NULL,
          consumed_at timestamptz,
          created_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX IF NOT EXISTS signup_tokens_email ON signup_tokens (email)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS signup_tokens")
