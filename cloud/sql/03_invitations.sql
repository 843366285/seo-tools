-- 03_invitations.sql — 邀请码（人读基准，Alembic 迁移与其保持一致）

CREATE TABLE invitations (
  code             text PRIMARY KEY,                  -- FFW-<batch>-XXXX
  campaign         text NOT NULL DEFAULT '',          -- 渠道归因
  plan_id          uuid REFERENCES plans(id),
  quota_override   jsonb,                             -- 覆盖默认试用额度
  max_activations  int NOT NULL DEFAULT 1 CHECK (max_activations >= 1),
  activation_count int NOT NULL DEFAULT 0 CHECK (activation_count <= max_activations),
  per_email_limit  int NOT NULL DEFAULT 1 CHECK (per_email_limit >= 1),
  valid_from       timestamptz NOT NULL DEFAULT now(),
  valid_to         timestamptz,
  revoked          boolean NOT NULL DEFAULT false,
  channel_owner_id uuid,                              -- 预留：代理/分销
  created_by       uuid,                              -- ab_user.id（逻辑关联）
  note             text,
  created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX invitations_campaign_idx ON invitations(campaign, revoked, valid_to);

-- 核销明细：限领判定、审计与激活计数的真源
CREATE TABLE invitation_usages (
  invitation_code text NOT NULL REFERENCES invitations(code) ON DELETE CASCADE,
  user_id         uuid NOT NULL REFERENCES users(id),
  tenant_id       uuid REFERENCES tenants(id),
  redeemed_at     timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (invitation_code, user_id)
);
