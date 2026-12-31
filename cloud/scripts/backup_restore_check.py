"""P0-7 备份与恢复演练（工单 §5 / DoD 7：恢复到临时库 smoke 通过）。

流程：
  1. pg_dump --compress=9 -Fc（app 账号，--no-owner）→ cloud/backups/cloud_dev_<ts>.dump；
  2. 用 ADMIN_DATABASE_URL 建临时库（owner=cloud_migrator）；
  3. pg_restore 进临时库（--no-owner）；
  4. smoke：源/备表计数一致、幂等重放（同 event_id 两次写入=1 行）、聚合抽查；
  5. DROP 临时库，输出报告（含 RTO≈恢复耗时）。

用法：
  python cloud\\scripts\\backup_restore_check.py                # 完整演练
  python cloud\\scripts\\backup_restore_check.py --skip-dump   # 只恢复已有最新 dump
--upload      # dump 同步到对象存储（§10.3）

--upload：dump 完成后上传对象存储（键 backups/<dump 文件名>）；上传失败会在报告里
标记 upload_error 且退出码非 0，但不影响恢复演练本身的验证结论。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from cloud.db import app_dsn, migrator_dsn, normalize_url  # noqa: E402
from cloud.scripts.pg_ready import ensure_pg  # noqa: E402

DEFAULT_PG_BIN = r"D:\pg\pgsql\pgsql\bin"

SMOKE_IDEMPOTENT = """
WITH ins AS (
  INSERT INTO ingest_dedup(event_id, tenant_id) VALUES (%(eid)s::uuid, %(tid)s::uuid)
  ON CONFLICT (event_id) DO NOTHING
  RETURNING event_id
)
INSERT INTO events(event_id, tenant_id, instance_fp, ts, category, metric, value, meta)
SELECT %(eid)s::uuid, %(tid)s::uuid, 'restore-smoke', now(), 'quality', 'smoke', 1, '{}'::jsonb
WHERE EXISTS (SELECT 1 FROM ins)
"""

# 参与计数比对的父级对象（events_default 与月份分区随维护变动，排除）
COUNT_TABLES = [
    "users", "tenants", "tenant_members", "plans", "subscriptions",
    "subscription_events", "payment_records", "invitations", "invitation_usages",
    "licenses", "events", "ingest_dedup", "daily_metrics", "quota_daily",
    "audit_logs", "sys_flags",
]


def log(msg: str) -> None:
    print(f"[bak] {msg}", flush=True)


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def table_counts(conn) -> dict[str, int]:
    out = {}
    for t in COUNT_TABLES:
        out[t] = conn.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
    return out


def latest_dump(backup_dir: Path) -> Path | None:
    dumps = sorted(backup_dir.glob("cloud_dev_*.dump"))
    return dumps[-1] if dumps else None


def main() -> int:
    ap = argparse.ArgumentParser(description="备份 + 恢复演练")
    ap.add_argument("--backup-dir", default=str(Path(__file__).resolve().parents[1] / "backups"))
    ap.add_argument("--pg-bin-dir", default=os.environ.get("PGBIN", DEFAULT_PG_BIN))
    ap.add_argument("--skip-dump", action="store_true")
    ap.add_argument("--upload", action="store_true",
                    help="dump 上传对象存储（STORAGE_BACKEND，见 cloud/storage）")
    ap.add_argument("--backup-keep-days", type=int, default=30,
                    help="本地备份副本保留天数（0=不清理；对象存储侧由桶生命周期管理）")
    args = ap.parse_args()

    if not ensure_pg(pg_bin=args.pg_bin_dir):
        print("[pg_ready] 未确认 PostgreSQL 已启动，仍按原逻辑连接", flush=True)

    pg = Path(args.pg_bin_dir)
    admin_url = os.environ.get("ADMIN_DATABASE_URL")
    if not admin_url:
        print("[ERR] 缺少 ADMIN_DATABASE_URL（cloud/.env），无法创建演练库")
        return 1

    report: dict = {"started_at": datetime.now().isoformat(timespec="seconds")}
    tmp_db = f"cloud_restore_check_{uuid.uuid4().hex[:8]}"
    backup_dir = Path(args.backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)

    upload_ok = True
    report["backup_pruned"] = 0
    try:
        # ---- 1) dump ----
        if not args.skip_dump:
            dump_path = backup_dir / f"cloud_dev_{datetime.now():%Y%m%d_%H%M%S}.dump"
            t0 = time.monotonic()
            r = run([str(pg / "pg_dump"), "--compress=9", "-Fc", "--no-owner",
                     "-f", str(dump_path), normalize_url(app_dsn())])
            if r.returncode != 0:
                print(f"[FAIL] pg_dump 失败\n{r.stderr}")
                return 1
            report["dump"] = {"file": str(dump_path),
                              "bytes": dump_path.stat().st_size,
                              "seconds": round(time.monotonic() - t0, 2)}
            log(f"dump 完成: {dump_path.name} ({report['dump']['bytes']} bytes)")
        else:
            d = latest_dump(backup_dir)
            if d is None:
                print(f"[FAIL] {backup_dir} 无可用 dump")
                return 1
            report["dump"] = {"file": str(d), "skipped": True}

        if args.upload and not report["dump"].get("skipped"):
            from cloud.storage import ObjectStorageError, upload_file

            key = "backups/" + Path(report["dump"]["file"]).name
            try:
                report["dump"]["uploaded_to"] = upload_file(report["dump"]["file"], key)
                log(f"dump 已上传 {report['dump']['uploaded_to']}")
            except ObjectStorageError as e:
                upload_ok = False
                report["dump"]["upload_error"] = str(e)
                log(f"[ERR] dump 上传 {key} 失败: {e}")

        if args.backup_keep_days > 0:
            from cloud.storage import prune_local

            removed = prune_local(backup_dir, keep_days=args.backup_keep_days)
            report["backup_pruned"] = len(removed)
            if removed:
                log(f"本地备份清理 {len(removed)} 个超 {args.backup_keep_days} 天")

        # ---- 2) 建临时库 ----
        # 注意：psql 的连接 URL 必须放在所有选项之后，否则选项会被当作多余位置参数忽略
        r = run([str(pg / "psql"), "-v", "ON_ERROR_STOP=1",
                 "-c", f'CREATE DATABASE {tmp_db} OWNER cloud_migrator',
                 normalize_url(admin_url)])
        if r.returncode != 0:
            print(f"[FAIL] 建演练库失败\n{r.stderr}")
            return 1

        # ---- 3) restore ----
        target = migrator_dsn().rsplit("/", 1)[0] + "/" + tmp_db
        t0 = time.monotonic()
        r = run([str(pg / "pg_restore"), "--no-owner", "-d", normalize_url(target),
                 report["dump"]["file"]])
        restore_secs = round(time.monotonic() - t0, 2)
        # pg_restore 对已存在的 extension（citext）可能报 warning，rc=0 即接受
        if r.returncode != 0:
            print(f"[FAIL] pg_restore 失败\n{r.stderr[-2000:]}")
            return 1
        report["restore"] = {"db": tmp_db, "seconds": restore_secs}
        log(f"恢复到 {tmp_db} 完成（{restore_secs}s）")

        # ---- 4) smoke ----
        from cloud.db import connect
        src = connect()                     # 源库（app）
        dst = connect(normalize_url(target))  # 恢复库（migrator）
        ok = True

        c_src, c_dst = table_counts(src), table_counts(dst)
        mismatch = {t: (c_src[t], c_dst[t]) for t in c_src if c_src[t] != c_dst.get(t)}
        if mismatch:
            ok = False
            print(f"[FAIL] 表计数不一致: {mismatch}")
        else:
            log(f"表计数一致（{len(c_src)} 张表）")

        # 幂等重放：同一事件连写两次 → 1 行
        eid, tid = str(uuid.uuid4()), str(uuid.uuid4())
        for _ in range(2):
            with dst.cursor() as cur:
                cur.execute(SMOKE_IDEMPOTENT, {"eid": eid, "tid": tid})
            dst.commit()
        n_ev = dst.execute("SELECT count(*) FROM events WHERE event_id=%s", (eid,)).fetchone()[0]
        n_dd = dst.execute("SELECT count(*) FROM ingest_dedup WHERE event_id=%s", (eid,)).fetchone()[0]
        if n_ev == 1 and n_dd == 1:
            log("幂等重放通过（events=1, dedup=1）")
        else:
            ok = False
            print(f"[FAIL] 幂等重放异常: events={n_ev}, dedup={n_dd}")

        # 聚合抽查：与源库同一天任意租户的 SUM 比对
        row = dst.execute(
            """SELECT tenant_id::text, metric, sum(value) FROM events
               WHERE instance_fp <> 'restore-smoke'
               GROUP BY 1, 2 ORDER BY 1, 2 LIMIT 1"""
        ).fetchone()
        agg_note = "无事件数据，跳过"
        if row:
            same = src.execute(
                """SELECT sum(value) FROM events
                   WHERE tenant_id=%s AND metric=%s AND instance_fp <> 'restore-smoke'""",
                (row[0], row[1]),
            ).fetchone()[0]
            if float(same) == float(row[2]):
                agg_note = f"metric={row[1]} sum 一致（{row[2]}）"
                log(f"聚合抽查通过（{agg_note}）")
            else:
                ok = False
                print(f"[FAIL] 聚合抽查: 源 {same} vs 恢复 {row[2]}")
        report["smoke"] = {"counts_ok": not mismatch, "idempotent_ok": n_ev == 1 and n_dd == 1,
                           "aggregate_check": agg_note}
        src.close()
        dst.close()
        report["ok"] = ok and upload_ok
    finally:
        r = run([str(pg / "psql"), "-v", "ON_ERROR_STOP=1",
                 "-c", f"DROP DATABASE IF EXISTS {tmp_db} WITH (FORCE)",
                 normalize_url(admin_url)])
        log(f"演练库 {tmp_db} 已清理" if r.returncode == 0 else f"演练库清理失败: {r.stderr}")

    print("=== 备份恢复演练报告 ===")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
