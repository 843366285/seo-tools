"""§6.4 租户管理：运营备注 + 本地客户档案绑定。

- tenants.note：状态/运营备注（后台可编辑、审计留痕）；
- tenant_profiles：把 ``data/profiles/<domain>.json`` 平移绑定到租户（站点/域名来源），
  一个租户一条（PK=tenant_id）。

Revision ID: 0004_tenant_profiles_note
Revises: 0003_device_and_roles_refund
Create Date: 2026-12-29
"""
from alembic import op

revision = "0004_tenant_profiles_note"
down_revision = "0003_device_roles_refund"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE tenants ADD COLUMN IF NOT EXISTS note text")
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS tenant_profiles (
          tenant_id   uuid PRIMARY KEY REFERENCES tenants(id) ON DELETE CASCADE,
          profile_file text NOT NULL,
          site_url     text,
          linked_at    timestamptz NOT NULL DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS tenant_profiles")
    op.execute("ALTER TABLE tenants DROP COLUMN IF EXISTS note")
