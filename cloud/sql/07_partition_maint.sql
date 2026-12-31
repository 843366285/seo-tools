-- 07_partition_maint.sql — 分区维护函数（人读基准，Alembic 迁移与其保持一致）
-- 调用方：scripts/partition_maintenance.py（P0-3）；v1 迁移即写入，保证新库立即可用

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
