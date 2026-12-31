"""plans 种子：trial / pro / agency（P1 授权闭环前置，幂等）

订阅分层按「站点数 × 额度」（母方案 §五）。quotas 的 key 与上报事件 ``events.metric``
同名；``-1`` 表示该 metric 不限量（额度快照输出 limit=null）。

注意：jsonb 值一律走绑定参数——SQL 串里出现 ``{"k":200}`` 这类片段会被
SQLAlchemy text() 误解析为绑定参数（``:200``）。

Revision ID: 0002_plans_seed
Revises: 0001_schema_v1
Create Date: 2026-12-28
"""
import json

from alembic import op
from sqlalchemy import text

revision = "0002_plans_seed"
down_revision = "0001_schema_v1"
branch_labels = None
depends_on = None

SEED_PLANS = [
    ("trial", "试用", 1, {"serp.call": 200, "ai.article": 10, "psi.check": 20}, 0),
    ("pro", "专业版", 3,
     {"serp.call": 3000, "ai.article": 100, "psi.check": 200, "gsc.query": 5000}, 2900),
    ("agency", "代理/白标", 999,
     {"serp.call": -1, "ai.article": -1, "psi.check": -1, "gsc.query": -1}, 29000),
]

INSERT = text("""
INSERT INTO plans(code, name, sites_max, quotas, price_cents, currency, interval, active)
VALUES (:code, :name, :sites_max, CAST(:quotas AS jsonb),
        :price_cents, 'USD', 'month', true)
ON CONFLICT (code) DO NOTHING
""")


def upgrade() -> None:
    # Alembic 1.20 的 Operations.execute 只收纯 SQL，参数绑定须走 engine。
    bind = op.get_bind()
    for code, name, sites, quotas, price in SEED_PLANS:
        bind.execute(
            INSERT,
            {
                "code": code,
                "name": name,
                "sites_max": sites,
                "quotas": json.dumps(quotas, ensure_ascii=False),
                "price_cents": price,
            },
        )


def downgrade() -> None:
    op.execute(
        "DELETE FROM plans WHERE code IN ('trial','pro','agency') AND NOT EXISTS "
        "(SELECT 1 FROM subscriptions s WHERE s.plan_id = plans.id)"
    )
