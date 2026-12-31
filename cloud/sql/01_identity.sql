-- 01_identity.sql — 身份与租户（人读基准，Alembic 迁移与其保持一致）
-- 客户账号（平台账号在 Flask-AppBuilder 的 ab_user，逻辑关联、不建物理 FK）

CREATE TABLE users (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email            citext NOT NULL UNIQUE,
  google_sub       text UNIQUE,                       -- Google OAuth sub，可空
  password_hash    text,                              -- argon2/bcrypt；纯 OAuth 用户为空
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

CREATE TABLE tenants (
  id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  name             text NOT NULL,
  slug             text NOT NULL UNIQUE,
  owner_user_id    uuid NOT NULL REFERENCES users(id),
  status           text NOT NULL DEFAULT 'active'
                   CHECK (status IN ('active','suspended','deleted')),
  source_campaign  text,                              -- 获客渠道/活动（归因起点）
  channel_owner_id uuid,                              -- 预留：代理/分销归属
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
