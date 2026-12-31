"""schema v1（P0 建库工单 §2 全量 DDL + §3 分区函数）

与 cloud/sql/*.sql 人读基准保持一致；迁移走 cloud_migrator（有 DDL），
应用账号 cloud_app 仅 DML。幂等写入 SQL 见 cloud/sql/05_events.sql 注释段
（P0-5 在 ingest 服务里落地）。

Revision ID: 0001_schema_v1
Revises:
Create Date: 2026-12-28
"""
from alembic import op

revision = "0001_schema_v1"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # --- 00_extensions.sql ---
    op.execute("CREATE EXTENSION IF NOT EXISTS citext")
    op.execute(
        """
        CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger AS $$
        BEGIN NEW.updated_at := now(); RETURN NEW; END $$ LANGUAGE plpgsql;
        """
    )

    # --- 01_identity.sql ---
    op.execute(
        """
        CREATE TABLE users (
          id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          email            citext NOT NULL UNIQUE,
          google_sub       text UNIQUE,
          password_hash    text,
          name             text NOT NULL DEFAULT '',
          status           text NOT NULL DEFAULT 'active'
                           CHECK (status IN ('active','suspended','deleted')),
          email_verified_at timestamptz,
          last_login_at    timestamptz,
          created_at       timestamptz NOT NULL DEFAULT now(),
          updated_at       timestamptz NOT NULL DEFAULT now()
        );
        CREATE TRIGGER trg_users_updated BEFORE UPDATE ON users
          FOR EACH ROW EXECUTE FUNCTION set_updated_at();
        """
    )
    op.execute(
        """
        CREATE TABLE tenants (
          id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          name             text NOT NULL,
          slug             text NOT NULL UNIQUE,
          owner_user_id    uuid NOT NULL REFERENCES users(id),
          status           text NOT NULL DEFAULT 'active'
                           CHECK (status IN ('active','suspended','deleted')),
          source_campaign  text,
          channel_owner_id uuid,
          created_at       timestamptz NOT NULL DEFAULT now(),
          updated_at       timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX tenants_owner_idx ON tenants(owner_user_id);
        CREATE TRIGGER trg_tenants_updated BEFORE UPDATE ON tenants
          FOR EACH ROW EXECUTE FUNCTION set_updated_at();

        CREATE TABLE tenant_members (
          tenant_id  uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
          user_id    uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
          role       text NOT NULL CHECK (role IN ('owner','member','viewer')),
          invited_at timestamptz,
          joined_at  timestamptz NOT NULL DEFAULT now(),
          PRIMARY KEY (tenant_id, user_id)
        );
        """
    )

    # --- 02_billing.sql ---
    op.execute(
        """
        CREATE TABLE plans (
          id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          code        text NOT NULL UNIQUE,
          name        text NOT NULL,
          sites_max   int NOT NULL DEFAULT 1 CHECK (sites_max >= 1),
          quotas      jsonb NOT NULL DEFAULT '{}',
          price_cents bigint NOT NULL DEFAULT 0,
          currency    char(3) NOT NULL DEFAULT 'USD',
          interval    text NOT NULL DEFAULT 'month' CHECK (interval IN ('month','year')),
          features    jsonb NOT NULL DEFAULT '{}',
          active      boolean NOT NULL DEFAULT true,
          created_at  timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE subscriptions (
          id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          tenant_id            uuid NOT NULL REFERENCES tenants(id),
          plan_id              uuid NOT NULL REFERENCES plans(id),
          status               text NOT NULL
                               CHECK (status IN ('trial','active','past_due','canceled','expired')),
          auto_renew           boolean NOT NULL DEFAULT true,
          period_start         timestamptz NOT NULL,
          period_end           timestamptz NOT NULL,
          cancel_at_period_end boolean NOT NULL DEFAULT false,
          grace_until          timestamptz,
          provider             text NOT NULL DEFAULT 'none'
                               CHECK (provider IN ('none','paddle','stripe')),
          provider_customer_id text,
          provider_sub_id      text,
          last_invoice_status  text,
          created_at           timestamptz NOT NULL DEFAULT now(),
          updated_at           timestamptz NOT NULL DEFAULT now()
        );
        CREATE UNIQUE INDEX subscriptions_one_open ON subscriptions(tenant_id)
          WHERE status IN ('trial','active','past_due');
        CREATE INDEX subscriptions_period_end_idx ON subscriptions(period_end)
          WHERE status IN ('trial','active','past_due');
        CREATE TRIGGER trg_subscriptions_updated BEFORE UPDATE ON subscriptions
          FOR EACH ROW EXECUTE FUNCTION set_updated_at();

        CREATE TABLE subscription_events (
          id                bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
          subscription_id   uuid NOT NULL REFERENCES subscriptions(id) ON DELETE CASCADE,
          provider          text NOT NULL CHECK (provider IN ('paddle','stripe')),
          provider_event_id text NOT NULL,
          type              text NOT NULL,
          payload           jsonb NOT NULL DEFAULT '{}',
          created_at        timestamptz NOT NULL DEFAULT now(),
          UNIQUE (provider, provider_event_id)
        );
        CREATE INDEX subscription_events_sub_idx ON subscription_events(subscription_id, created_at DESC);

        CREATE TABLE payment_records (
          id              bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
          tenant_id       uuid REFERENCES tenants(id) ON DELETE SET NULL,
          subscription_id uuid REFERENCES subscriptions(id) ON DELETE SET NULL,
          provider        text NOT NULL CHECK (provider IN ('paddle','stripe','manual')),
          type            text NOT NULL CHECK (type IN ('payment','refund','chargeback')),
          amount_cents    bigint NOT NULL,
          currency        char(3) NOT NULL DEFAULT 'USD',
          status          text NOT NULL CHECK (status IN ('succeeded','failed','pending')),
          provider_ref    text,
          payload         jsonb NOT NULL DEFAULT '{}',
          created_at      timestamptz NOT NULL DEFAULT now(),
          UNIQUE (provider, provider_ref)
        );
        """
    )

    # --- 03_invitations.sql ---
    op.execute(
        """
        CREATE TABLE invitations (
          code             text PRIMARY KEY,
          campaign         text NOT NULL DEFAULT '',
          plan_id          uuid REFERENCES plans(id),
          quota_override   jsonb,
          max_activations  int NOT NULL DEFAULT 1 CHECK (max_activations >= 1),
          activation_count int NOT NULL DEFAULT 0 CHECK (activation_count <= max_activations),
          per_email_limit  int NOT NULL DEFAULT 1 CHECK (per_email_limit >= 1),
          valid_from       timestamptz NOT NULL DEFAULT now(),
          valid_to         timestamptz,
          revoked          boolean NOT NULL DEFAULT false,
          channel_owner_id uuid,
          created_by       uuid,
          note             text,
          created_at       timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX invitations_campaign_idx ON invitations(campaign, revoked, valid_to);

        CREATE TABLE invitation_usages (
          invitation_code text NOT NULL REFERENCES invitations(code) ON DELETE CASCADE,
          user_id         uuid NOT NULL REFERENCES users(id),
          tenant_id       uuid REFERENCES tenants(id),
          redeemed_at     timestamptz NOT NULL DEFAULT now(),
          PRIMARY KEY (invitation_code, user_id)
        );
        """
    )

    # --- 04_licenses.sql ---
    op.execute(
        """
        CREATE TABLE licenses (
          id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          tenant_id    uuid NOT NULL REFERENCES tenants(id),
          plan_id      uuid NOT NULL REFERENCES plans(id),
          domains      jsonb NOT NULL DEFAULT '[]',
          issued_at    timestamptz NOT NULL DEFAULT now(),
          expires_at   timestamptz NOT NULL,
          revoked_at   timestamptz,
          revoke_reason text,
          note         text,
          created_by   uuid,
          created_at   timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX licenses_tenant_active_idx ON licenses(tenant_id, expires_at DESC)
          WHERE revoked_at IS NULL;
        """
    )

    # --- 05_events.sql ---
    op.execute(
        """
        CREATE TABLE events (
          id          bigint GENERATED BY DEFAULT AS IDENTITY,
          event_id    uuid NOT NULL,
          tenant_id   uuid NOT NULL,
          instance_fp text NOT NULL,
          ts          timestamptz NOT NULL DEFAULT now(),
          category    text NOT NULL CHECK (category IN
                      ('lifecycle','consumption','production','outcome','quality')),
          metric      text NOT NULL,
          value       numeric(18,6) NOT NULL DEFAULT 1,
          meta        jsonb NOT NULL DEFAULT '{}',
          PRIMARY KEY (id, ts)
        ) PARTITION BY RANGE (ts);

        CREATE TABLE events_default PARTITION OF events DEFAULT;

        CREATE INDEX events_tenant_ts_idx ON events(tenant_id, ts DESC);
        CREATE INDEX events_metric_ts_idx ON events(metric, ts DESC);
        CREATE INDEX events_ts_brin_idx ON events USING brin(ts);

        CREATE TABLE ingest_dedup (
          event_id      uuid PRIMARY KEY,
          tenant_id     uuid NOT NULL,
          first_seen_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ingest_dedup_seen_idx ON ingest_dedup(first_seen_at);

        CREATE TABLE daily_metrics (
          tenant_id  uuid NOT NULL,
          day        date NOT NULL,
          metric     text NOT NULL,
          value      numeric(18,6) NOT NULL DEFAULT 0,
          updated_at timestamptz NOT NULL DEFAULT now(),
          PRIMARY KEY (tenant_id, day, metric)
        );
        """
    )

    # --- 06_ops.sql ---
    op.execute(
        """
        CREATE TABLE quota_daily (
          tenant_id uuid NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
          day       date NOT NULL,
          metric    text NOT NULL,
          used      bigint NOT NULL DEFAULT 0 CHECK (used >= 0),
          PRIMARY KEY (tenant_id, day, metric)
        );

        CREATE TABLE audit_logs (
          id            bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
          actor_user_id uuid,
          actor_label   text,
          action        text NOT NULL,
          target_type   text NOT NULL,
          target_id     text,
          detail        jsonb NOT NULL DEFAULT '{}',
          ip            inet,
          result        text NOT NULL DEFAULT 'ok' CHECK (result IN ('ok','denied','error')),
          created_at    timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX audit_actor_idx ON audit_logs(actor_user_id, created_at DESC);
        CREATE INDEX audit_target_idx ON audit_logs(target_type, target_id);
        CREATE INDEX audit_ts_brin_idx ON audit_logs USING brin(created_at);

        CREATE TABLE sys_flags (
          key        text PRIMARY KEY,
          value      jsonb NOT NULL,
          note       text,
          updated_at timestamptz NOT NULL DEFAULT now()
        );
        INSERT INTO sys_flags(key, value, note) VALUES
          ('billing.provider', '"off"',    'off|paddle|stripe，默认 off=纯手动模式'),
          ('signup.enabled',   'false',    '自助注册开关（P2 再开）'),
          ('grace.days',       '7',        '扣款失败宽限天数'),
          ('telemetry.retention_days', '180', 'events/dedup 保留期');
        """
    )

    # --- 07_partition_maint.sql（函数随 v1 落库，P0-3 脚本即可直接调用）---
    op.execute(
        """
        CREATE OR REPLACE FUNCTION create_events_partition(target date)
        RETURNS text LANGUAGE plpgsql AS $$
        DECLARE
          part     text := 'events_' || to_char(target, 'YYYY_MM');
          start_ts timestamptz := date_trunc('month', target);
          end_ts   timestamptz := start_ts + interval '1 month';
        BEGIN
          IF to_regclass('public.' || part) IS NOT NULL THEN
            RETURN part || ' already exists';
          END IF;
          EXECUTE format(
            'CREATE TABLE %I PARTITION OF events FOR VALUES FROM (%L) TO (%L)',
            part, start_ts, end_ts);
          RETURN part;
        END $$;
        """
    )


def downgrade() -> None:
    # 严格按外键依赖倒序：先删引用方，再删被引用方
    op.execute("DROP TABLE IF EXISTS invitation_usages")
    op.execute("DROP TABLE IF EXISTS quota_daily")
    op.execute("DROP TABLE IF EXISTS licenses")
    op.execute("DROP TABLE IF EXISTS subscription_events")
    op.execute("DROP TABLE IF EXISTS payment_records")
    op.execute("DROP TABLE IF EXISTS subscriptions")
    op.execute("DROP TABLE IF EXISTS tenant_members")
    op.execute("DROP TABLE IF EXISTS tenants")
    op.execute("DROP TABLE IF EXISTS users")
    op.execute("DROP TABLE IF EXISTS invitations")
    op.execute("DROP TABLE IF EXISTS plans")
    # 分区表 DROP 会递归删除其分区（含 events_default / events_YYYY_MM）
    op.execute("DROP TABLE IF EXISTS events")
    op.execute("DROP TABLE IF EXISTS daily_metrics")
    op.execute("DROP TABLE IF EXISTS ingest_dedup")
    op.execute("DROP TABLE IF EXISTS audit_logs")
    op.execute("DROP TABLE IF EXISTS sys_flags")
    op.execute("DROP FUNCTION IF EXISTS create_events_partition(date)")
    op.execute("DROP FUNCTION IF EXISTS set_updated_at()")
    op.execute("DROP EXTENSION IF EXISTS citext")
