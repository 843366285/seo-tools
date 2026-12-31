-- 00_extensions.sql — schema v1 扩展与公共触发器（人读基准，Alembic 迁移与其保持一致）
CREATE EXTENSION IF NOT EXISTS citext;      -- 大小写不敏感邮箱

-- 注：pgcrypto 未安装——gen_random_uuid() 自 PG13 起内置，schema v1 已够用。
--     如后续确需 pgcrypto 其他函数，再评估（它不是 trusted 扩展，需要迁移账号权限）。

-- 通用 updated_at 触发器（所有带 updated_at 的表复用）
CREATE OR REPLACE FUNCTION set_updated_at() RETURNS trigger AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$ LANGUAGE plpgsql;
