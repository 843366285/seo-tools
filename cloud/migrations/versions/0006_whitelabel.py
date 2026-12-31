"""§6.6 白标 / 私有部署：平台品牌默认值 + 租户级覆盖（Agency 档）。

- tenant_branding：一个租户一条，覆盖平台默认品牌（名称/Logo/主色/注册页标题/
  自定义域名）；domain_status=pending|verified|failed，仅 verified 才允许对外
  作为可信自定义域名使用。
- 平台默认值不入库结构，走 ``sys_flags``（flags 读取层），便于私有部署时
  按环境注入（``whitelabel_apply.py``）。

Revision ID: 0006_whitelabel
Revises: 0005_provider_manual
Create Date: 2026-12-29
"""
from alembic import op

revision = "0006_whitelabel"
down_revision = "0005_provider_manual"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS tenant_branding (
          tenant_id      uuid PRIMARY KEY REFERENCES tenants(id) ON DELETE CASCADE,
          brand_name     text NOT NULL DEFAULT '',
          logo_url       text,
          primary_color  text,
          custom_domain  text,
          domain_status  text NOT NULL DEFAULT 'pending'
                         CHECK (domain_status IN ('pending', 'verified', 'failed')),
          signup_headline text,
          updated_at     timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS tenant_branding_custom_domain "
        "ON tenant_branding (custom_domain) WHERE custom_domain IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS tenant_branding")
