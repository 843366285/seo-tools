"""P0-3 分区维护脚本（每日跑；Windows 原生路线）。

职责（工单 §3）：
  1. 建次月分区，保证跨月零感知；
  2. 归档超过保留期的月份分区：DETACH CONCURRENTLY → Python 导出 csv.gz（不依赖系统 gzip.exe）→ 行数校验 → DROP；
  3. 清理 ingest_dedup 中超出保留期的行；
  4. 输出 JSON 报告。

账号：本脚本需要 DDL（建分区 / DETACH / DROP），走 cloud_migrator（见 cloud/db.py）。
调度：任务计划程序（Windows）或 cron（WSL/Linux）。

用法：
  python cloud\\scripts\\partition_maintenance.py                 # 标准日跑
  python cloud\\scripts\\partition_maintenance.py --dry-run       # 只看不动的预演
  python cloud\\scripts\\partition_maintenance.py --retention-days 30
  --upload        # 归档 csv.gz 同步到对象存储（§10.3）

--upload：导出并校验行数后，先把归档上传对象存储（cloud/storage），成功才 DROP 分区；
上传失败则保留本地文件且不删表（status=upload-failed），退出码非 0。
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from cloud.db import connect  # noqa: E402
from cloud.scripts.pg_ready import ensure_pg  # noqa: E402

PART_RE = re.compile(r"^events_(\d{4})_(\d{2})$")
EVENT_COLS = "id, event_id, tenant_id, instance_fp, ts, category, metric, value, meta"


def log(msg: str) -> None:
    print(f"[maint] {msg}", flush=True)


def get_retention_days(conn, override: int | None) -> int:
    if override is not None:
        return override
    row = conn.execute(
        "SELECT value FROM sys_flags WHERE key = 'telemetry.retention_days'"
    ).fetchone()
    return int(row[0]) if row else 180


def ensure_next_month_partition(conn, today: date) -> str:
    """建次月分区（函数自带幂等）。"""
    if today.month == 12:
        target = date(today.year + 1, 1, 1)
    else:
        target = date(today.year, today.month + 1, 1)
    row = conn.execute("SELECT create_events_partition(%s::date)", (target,)).fetchone()
    log(f"次月分区: {row[0]}")
    return row[0]


def list_month_partitions(conn) -> list[tuple[str, date]]:
    rows = conn.execute(
        """
        SELECT c.relname
        FROM pg_inherits i
        JOIN pg_class c ON c.oid = i.inhrelid
        WHERE i.inhparent = 'events'::regclass
          AND c.relname ~ '^events_[0-9]{4}_[0-9]{2}$'
        ORDER BY 1
        """
    ).fetchall()
    out: list[tuple[str, date]] = []
    for (name,) in rows:
        m = PART_RE.match(name)
        out.append((name, date(int(m.group(1)), int(m.group(2)), 1)))
    return out


def count_rows(conn, part: str) -> int:
    # part 名来自 pg_class 白名单正则，拼接安全
    return conn.execute(f"SELECT count(*) FROM {part}").fetchone()[0]


def export_to_csv_gz(conn, part: str, dest: Path) -> int:
    """COPY TO STDOUT 流式写入 gzip；返回数据行数（不含 header）。"""
    with conn.cursor() as cur:
        with cur.copy(
            f"COPY (SELECT {EVENT_COLS} FROM {part}) TO STDOUT "
            f"WITH (FORMAT CSV, HEADER true)"
        ) as cp, gzip.open(dest, "wb") as gz:
            for chunk in cp:
                gz.write(chunk)
    with gzip.open(dest, "rt", encoding="utf-8") as gz:
        return sum(1 for _ in gz) - 1


def archive_one(part: str, archive_dir: Path, dry_run: bool, upload: bool = False) -> dict:
    """DETACH CONCURRENTLY（PG≥14，不阻塞写入）→ 导出 → 校验 → DROP。"""
    result = {"partition": part, "rows": None, "file": None, "status": "skipped"}
    with connect(migrator=True) as c:
        total = count_rows(c, part)

    if dry_run:
        result.update(rows=total, status="dry-run")
        log(f"[dry-run] 将归档 {part}（{total} 行）")
        return result

    # DETACH 不能在事务块内 → autocommit 连接。
    # PG 限制：存在 default 分区时不允许 DETACH CONCURRENTLY（PG16 仍如此），
    # 此时降级为普通 DETACH（ACCESS EXCLUSIVE 短锁；凌晨维护窗口可接受）。
    detach_mode = "concurrent"
    try:
        with connect(migrator=True, autocommit=True) as c:
            c.execute(f"ALTER TABLE events DETACH PARTITION {part} CONCURRENTLY")
    except psycopg.errors.ObjectNotInPrerequisiteState:
        detach_mode = "normal(default-partition-present)"
        with connect(migrator=True, autocommit=True) as c:
            c.execute(f"ALTER TABLE events DETACH PARTITION {part}")
    log(f"{part}: detached [{detach_mode}]")

    dest = archive_dir / f"{part}.csv.gz"
    with connect(migrator=True) as c:
        written = export_to_csv_gz(c, part, dest)
    if written != total:
        raise RuntimeError(f"{part}: 导出行数 {written} != 表内 {total}，拒绝删除")
    log(f"{part}: 导出 {dest}（{written} 行，校验一致）")

    if upload:
        # 先传对象存储，成功才 DROP：避免归档只有一份且上传失败仍删表
        from cloud.storage import ObjectStorageError, upload_file

        key = f"archive/{dest.name}"
        try:
            target = upload_file(dest, key)
        except ObjectStorageError as e:
            result.update(status="upload-failed", error=str(e))
            log(f"[ERR] {part}: 上传 {key} 失败，保留本地归档与分区表不删: {e}")
            return result
        result["uploaded_to"] = target
        log(f"{part}: 已上传 {target}")

    with connect(migrator=True, autocommit=True) as c:
        c.execute(f"DROP TABLE {part}")
    result.update(rows=total, file=str(dest), status="archived", detach_mode=detach_mode)
    log(f"{part}: dropped")
    return result


def cleanup_dedup(conn, retention_days: int, dry_run: bool) -> int:
    sql = ("SELECT count(*) FROM ingest_dedup WHERE first_seen_at < now() - make_interval(days => %s)"
           if dry_run else
           "DELETE FROM ingest_dedup WHERE first_seen_at < now() - make_interval(days => %s)")
    cur = conn.execute(sql, (retention_days,))
    n = cur.fetchone()[0] if dry_run else cur.rowcount
    log(f"[{'dry-run' if dry_run else 'dedup'}] 超 {retention_days} 天的 dedup 行: {n}")
    return n


def main() -> int:
    ap = argparse.ArgumentParser(description="events 月分区维护（建/归档/清理）")
    ap.add_argument("--date", type=date.fromisoformat, default=None,
                    help="基准日 YYYY-MM-DD（默认系统当天）")
    ap.add_argument("--retention-days", type=int, default=None,
                    help="覆盖 sys_flags 的 telemetry.retention_days")
    ap.add_argument("--archive-dir",
                    default=str(Path(__file__).resolve().parents[1] / "archive"))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--skip-archive", action="store_true")
    ap.add_argument("--upload", action="store_true",
                    help="归档上传对象存储（STORAGE_BACKEND，见 cloud/storage）")
    ap.add_argument("--archive-keep-days", type=int, default=30,
                    help="本地归档副本保留天数（0=不清理；对象存储侧由桶生命周期管理）")
    args = ap.parse_args()

    # 本机 zip 版 PG 不自启：任务动作可能未经 ensure-pg.ps1 包装（遗留任务无权重载），
    # 入口先做就绪守卫（非 Windows/无 pg_ctl 时自动跳过）。
    if not ensure_pg():
        log("[pg_ready] 未确认 PostgreSQL 已启动，仍按原逻辑连接")

    today = args.date or date.today()
    archive_dir = Path(args.archive_dir)
    archive_dir.mkdir(parents=True, exist_ok=True)

    report = {
        "date": str(today),
        "retention_days": None,
        "created_partition": None,
        "archived": [],
        "archive_pruned": 0,
        "dedup_deleted": 0,
        "dry_run": args.dry_run,
    }

    conn = connect(migrator=True)
    try:
        retention = get_retention_days(conn, args.retention_days)
        report["retention_days"] = retention
        report["created_partition"] = ensure_next_month_partition(conn, today)
        conn.commit()

        if not args.skip_archive:
            cutoff_d = today - timedelta(days=retention)
            cutoff = date(cutoff_d.year, cutoff_d.month, 1)
            stale = [(p, m) for p, m in list_month_partitions(conn) if m < cutoff]
            for part, _month in stale:
                report["archived"].append(
                    archive_one(part, archive_dir, args.dry_run, upload=args.upload)
                )
            if not args.dry_run and args.archive_keep_days > 0:
                from cloud.storage import prune_local

                removed = prune_local(archive_dir, keep_days=args.archive_keep_days)
                report["archive_pruned"] = len(removed)
                if removed:
                    log(f"本地归档清理 {len(removed)} 个超 {args.archive_keep_days} 天")
            conn.commit()

        report["dedup_deleted"] = cleanup_dedup(conn, retention, args.dry_run)
        conn.commit()
    finally:
        conn.close()

    print("=== 分区维护报告 ===")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    failed = [a for a in report["archived"] if a.get("status") == "upload-failed"]
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
