-- §6.7 BI 只读角色（cloud_dev）。用 psql 执行，密码经变量注入、不落在文件里：
--
--   psql "$CLOUD_ADMIN_URL" -v pw='生成一个强口令' -f cloud/deploy/superset/ro_role.sql
--
-- 权限口径：仅 CONNECT + USAGE + SELECT 白名单表；显式 REVOKE 其余表的任何权限；
-- 并为 cloud_migrator 未来新建的表预授 SELECT（迁移后自动可读，仍需人工核字段敏感性）。

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bi_ro') THEN
        CREATE ROLE bi_ro LOGIN PASSWORD :'pw';
    ELSE
        ALTER ROLE bi_ro WITH LOGIN PASSWORD :'pw';
    END IF;
END
$$;

-- 先收干净，再按白名单放权（顺序重要）
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM bi_ro;
GRANT CONNECT ON DATABASE cloud_dev TO bi_ro;
GRANT USAGE ON SCHEMA public TO bi_ro;

-- 只读聚合/账本/事件 + 租户维度（用于 join 出 slug/name；不含任何凭据/Key 列）
GRANT SELECT ON daily_metrics, quota_daily, events, tenants TO bi_ro;

-- 未来 cloud_migrator 新建的表自动对 bi_ro 可读
ALTER DEFAULT PRIVILEGES FOR ROLE cloud_migrator IN SCHEMA public
    GRANT SELECT ON TABLES TO bi_ro;

-- 复核（应只有 SELECT）：
-- SELECT grantee, table_name, privilege_type FROM information_schema.role_table_grants
--  WHERE grantee='bi_ro' ORDER BY table_name;
