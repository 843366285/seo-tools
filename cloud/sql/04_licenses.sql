-- 04_licenses.sql — License 台账（人读基准，Alembic 迁移与其保持一致）

CREATE TABLE licenses (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),   -- JWT jti，客户端副本与服务端台账一致
  tenant_id    uuid NOT NULL REFERENCES tenants(id),
  plan_id      uuid NOT NULL REFERENCES plans(id),
  domains      jsonb NOT NULL DEFAULT '[]',                 -- 域名白名单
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
