"""§10.4 监控告警：一键健康巡检报告（可推 webhook）。

检查项：
  - db             数据库可达（SELECT 1）
  - api            API /healthz 可达（API_BASE_URL，留空则跳过）
  - metrics        聚合新鲜度：daily_metrics 最新 day 距今天数
  - aggregate_lag  原始 events 与已聚合最大日期的滞后（上报积压信号）
  - dedup          ingest_dedup 总量与超 1 天未清理行数
  - orphan_events  近窗口内 tenant_id 无对应租户的事件（分区表无 FK，需清理）
  - clock           数据库时钟与本机时钟偏差（JWT exp / License 到期 / TLS 校验依赖，§10.2-9、§10.4-③）
  - scheduled_tasks （仅 Windows）Cloud* 计划任务 LastTaskResult != 0（静默失败告警）
  - autostart      （仅 Windows）HKCU Run 登录自启项是否还在（缺失=重启后不自动恢复，§10.4-①）
  - archive        本地归档目录最新文件年龄（无归档则跳过）
  - backup         本地最新 dump 年龄（无备份则 error）
  - disk           数据根目录磁盘占用率
  - aggregate_diff （--deep）daily_metrics 与 events 重算 SUM 抽查（最费时，默认关）

退出码：有关键项失败 → 1；仅告警 → 0。

用法：
  python cloud\\scripts\\health_report.py                 # 打印 JSON 报告
  python cloud\\scripts\\health_report.py --webhook https://ops.example.com/hook
  python cloud\\scripts\\health_report.py --deep --api-base http://127.0.0.1:8070
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from cloud.db import connect  # noqa: E402

DEFAULT_PG_BIN = r"D:\pg\pgsql\pgsql\bin"

# §10.2 注册的计划任务：上次执行 LastTaskResult != 0 即视为失败
SCHEDULED_TASK_NAMES = [
    "CloudPartitionMaintenance",
    "CloudAggregateDaily",
    "CloudBackupRestoreCheck",
    "CloudDomainCheck",
]

# HKCU Run 键登录自启项：缺失则机器重启后服务不会自动恢复（工单 §10.4 验收①）
AUTOSTART_NAMES = ["CloudPgAutostart", "CloudLocalStack"]


def log(msg: str) -> None:
    print(f"[health] {msg}", flush=True)


def _check(name: str, ok: bool | None, severity: str, detail: str, value=None) -> dict:
    return {"name": name, "ok": ok, "severity": severity, "detail": detail, "value": value}


def check_db() -> dict:
    try:
        conn = connect()
        try:
            conn.execute("SELECT 1").fetchone()
        finally:
            conn.close()
        return _check("db", True, "error", "数据库可达")
    except Exception as e:  # noqa: BLE001
        return _check("db", False, "error", f"数据库不可达: {e}")


def check_api(base_url: str, timeout: float) -> dict:
    if not base_url:
        return _check("api", None, "error", "未配置 API_BASE_URL，跳过")
    url = base_url.rstrip("/") + "/healthz"
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            body = r.read(200).decode("utf-8", "replace")
            ms = round((time.monotonic() - t0) * 1000)
            ok = r.status == 200 and '"ok":true' in body.replace(" ", "")
            return _check("api", ok, "error",
                          f"{url} HTTP {r.status}（{ms}ms）", {"latency_ms": ms})
    except urllib.error.HTTPError as e:
        return _check("api", False, "error", f"{url} HTTP {e.code}")
    except Exception as e:  # noqa: BLE001
        return _check("api", False, "error", f"{url} 探测失败: {e}")


def _max_metric_day(conn) -> date | None:
    row = conn.execute("SELECT max(day) AS d FROM daily_metrics").fetchone()
    return row[0] if row and row[0] else None


def check_metrics_freshness(conn, max_age_days: int) -> dict:
    day = _max_metric_day(conn)
    if day is None:
        return _check("metrics", False, "error", "daily_metrics 为空（从未聚合？）")
    age = (date.today() - day).days
    return _check("metrics", age <= max_age_days, "error",
                  f"最新聚合日 {day}（{age} 天前），阈值 {max_age_days} 天", age)


def check_aggregate_lag(conn, max_lag_days: int) -> dict:
    row = conn.execute("SELECT max(ts)::date AS d FROM events").fetchone()
    latest_event = row[0] if row else None
    if latest_event is None:
        return _check("aggregate_lag", None, "warn", "events 为空，跳过")
    metric_day = _max_metric_day(conn)
    if metric_day is None:
        return _check("aggregate_lag", False, "warn",
                      f"有事件（最新 {latest_event}）但 daily_metrics 为空")
    lag = (latest_event - metric_day).days
    return _check("aggregate_lag", lag <= max_lag_days, "warn",
                  f"原始事件最新 {latest_event} vs 聚合最新 {metric_day}，滞后 {lag} 天", lag)


def check_dedup(conn, max_rows: int) -> dict:
    total = conn.execute("SELECT count(*) FROM ingest_dedup").fetchone()[0]
    stale = conn.execute(
        "SELECT count(*) FROM ingest_dedup WHERE first_seen_at < now() - interval '1 day'"
    ).fetchone()[0]
    ok = total <= max_rows
    return _check("dedup", ok, "warn",
                  f"ingest_dedup 共 {total} 行（超 1 天未清 {stale} 行），阈值 {max_rows}",
                  {"total": total, "stale": stale})


def check_orphan_events(conn, window_days: float = 3) -> dict:
    """近窗口内 events.tenant_id 无对应 tenants 行。

    events / ingest_dedup / daily_metrics 是分区或无外键表，删租户不会级联，
    遗留数据会污染聚合与看板口径（清单 §7/§10.4）。
    """
    n = conn.execute(
        """SELECT count(*) FROM events e
           LEFT JOIN tenants t ON t.id = e.tenant_id
           WHERE t.id IS NULL AND e.ts >= now() - (%(d)s * interval '1 day')""",
        {"d": window_days},
    ).fetchone()[0]
    return _check("orphan_events", n == 0, "error",
                  f"近 {window_days:g} 天孤儿事件 {n} 条（tenant_id 无对应租户）", n)


def _db_now_epoch(conn) -> float:
    """数据库当前时间戳（epoch 秒）。"""
    row = conn.execute("SELECT now()").fetchone()
    if not row or row[0] is None:
        raise RuntimeError("now() 返回空")
    ts = row[0]
    # psycopg 可能返回 naive datetime（会话时区为 UTC 时），统一按 UTC 解释
    if ts.tzinfo is None:
        from datetime import timezone
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.timestamp()


def check_clock(conn, max_drift_seconds: float = 5.0, *, clock=time.time) -> dict:
    """本机时钟 vs 数据库时钟偏差（§10.2-9 / §10.4 验收③）。

    事件时间戳、License `exp`、Paddle/Stripe 对账与 TLS 校验都依赖时钟；用
    往返中点估计网络延迟：drift = |t1 - (db_now + rtt/2)|。无法读取时按失败报出，
    `clock` 可注入以便测试。
    """
    try:
        t0 = clock()
        db_epoch = _db_now_epoch(conn)
        t1 = clock()
    except Exception as e:  # noqa: BLE001
        return _check("clock", False, "error", f"无法读取数据库时钟: {e}")
    rtt = max(t1 - t0, 0.0)
    drift = abs(t1 - (db_epoch + rtt / 2.0))
    ok = drift <= max_drift_seconds
    return _check("clock", ok, "error",
                  f"本机与数据库时钟偏差 {drift * 1000:.1f}ms"
                  f"（RTT {rtt * 1000:.1f}ms，阈值 {max_drift_seconds:g}s）",
                  round(drift * 1000, 3))


def _schtasks_last_result(name: str) -> int | None:
    """schtasks /v /fo CSV 的「Last Result」列；不可用/无法解析返回 None。"""
    try:
        proc = subprocess.run(
            ["schtasks", "/query", "/tn", name, "/v", "/fo", "CSV"],
            capture_output=True, text=True, timeout=15,
            encoding="utf-8", errors="replace",
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    try:
        rows = list(csv.reader(io.StringIO(proc.stdout)))
    except csv.Error:
        return None
    if len(rows) < 2:
        return None
    header = [h.strip() for h in rows[0]]
    try:
        idx = header.index("Last Result")
    except ValueError:
        return None
    try:
        return int((rows[1][idx] or "").strip())
    except (ValueError, IndexError):
        return None


def check_scheduled_tasks(names=None, runner=None) -> dict:
    """计划任务上次执行结果巡检（仅 Windows）。

    机器重启后 PG 未自起等场景会让 Cloud* 任务静默失败（2026-12-31 补跑全部 Result=1），
    此前无任何告警出口；这里把 LastTaskResult != 0 报出来。非 Windows 或 schtasks
    不可用时跳过（ok=None）；runner 可注入以便测试。
    """
    names = SCHEDULED_TASK_NAMES if names is None else names
    if sys.platform != "win32" or not names:
        return _check("scheduled_tasks", None, "warn", "非 Windows 或无任务名，跳过")
    runner = runner or _schtasks_last_result
    bad = []
    for n in names:
        code = runner(n)
        if code is None:
            return _check("scheduled_tasks", None, "warn",
                          f"无法读取 {n} 的 LastTaskResult（schtasks 不可用？）")
        if code != 0:
            bad.append({"task": n, "last_result": code})
    if bad:
        return _check("scheduled_tasks", False, "error",
                      f"{len(bad)}/{len(names)} 个任务上次执行失败：{bad}", bad)
    return _check("scheduled_tasks", True, "error",
                  f"{len(names)} 个计划任务上次执行均成功（LastTaskResult=0）")


def _run_key_present(name: str) -> bool | None:
    """读 HKCU Run 键中某值是否存在；不可读（非 Windows/无注册表）返回 None。"""
    if sys.platform != "win32":
        return None
    try:
        import winreg
    except ImportError:  # pragma: no cover - 非 Windows 已在上面的 platform 判断拦截
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
            winreg.QueryValueEx(key, name)
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return None


def check_autostart(names=None, reader=None) -> dict:
    """登录自启登记巡检（仅 Windows，HKCU Run 键）。

    机器重启后能否自动恢复取决于这些自启项是否还在——批次 Q 曾出现脚本自身把
    Run 键清空、且无任何告警的情况，这里给出统一出口。非 Windows / 不可读时跳过
    （ok=None）；reader 可注入以便测试。
    """
    names = AUTOSTART_NAMES if names is None else names
    if sys.platform != "win32" or not names:
        return _check("autostart", None, "warn", "非 Windows 或无自启项名，跳过")
    reader = reader or _run_key_present
    missing, unreadable = [], []
    for n in names:
        try:
            present = reader(n)
        except Exception:  # noqa: BLE001 - 读取失败按不可读处理
            present = None
        if present is None:
            unreadable.append(n)
        elif not present:
            missing.append(n)
    if missing:
        return _check("autostart", False, "error",
                      f"{len(missing)}/{len(names)} 个登录自启缺失：{missing}"
                      "（重启后服务不会自动恢复；可用 register-tasks.ps1 / "
                      "run-local-stack.ps1 -Autostart 补登）", missing)
    if unreadable:
        return _check("autostart", None, "warn", f"无法读取自启登记：{unreadable}")
    return _check("autostart", True, "error", f"{len(names)} 个登录自启均已登记")


def _newest_age_hours(directory: Path) -> tuple[float | None, int]:
    if not directory.is_dir():
        return None, 0
    files = [p for p in directory.rglob("*") if p.is_file()]
    if not files:
        return None, 0
    newest = max(p.stat().st_mtime for p in files)
    return (time.time() - newest) / 3600, len(files)


def check_backup(backup_dir: Path, max_age_hours: float) -> dict:
    age, n = _newest_age_hours(backup_dir)
    if age is None:
        return _check("backup", False, "error", f"{backup_dir} 无备份文件")
    return _check("backup", age <= max_age_hours, "error",
                  f"最新备份 {n} 个文件中最新者为 {age:.1f} 小时前，阈值 {max_age_hours}h", age)


def check_archive(archive_dir: Path) -> dict:
    age, n = _newest_age_hours(archive_dir)
    if age is None:
        return _check("archive", None, "warn", f"{archive_dir} 暂无归档")
    return _check("archive", True, "warn",
                  f"{n} 个归档文件，最新 {age:.1f} 小时前", age)


def check_disk(root: Path, warn_percent: float, error_percent: float) -> dict:
    try:
        du = shutil.disk_usage(root)
    except OSError as e:
        return _check("disk", False, "error", f"无法读取磁盘: {e}")
    pct = round(du.used / du.total * 100, 1) if du.total else 0.0
    sev = "error" if pct >= error_percent else "warn"
    ok = pct < warn_percent
    return _check("disk", ok, sev,
                  f"{root} 磁盘占用 {pct}%（告警 {warn_percent}%，严重 {error_percent}%）", pct)


def check_aggregate_diff(conn, day: date | None = None) -> dict:
    """重算指定日（默认最新聚合日）的 SUM 与 daily_metrics 比对。"""
    day = day or _max_metric_day(conn)
    if day is None:
        return _check("aggregate_diff", None, "warn", "无聚合日，跳过")
    src = conn.execute(
        """SELECT tenant_id::text AS t, metric AS m, sum(value) AS s FROM events
           WHERE ts >= %(start)s AND ts < %(end)s GROUP BY 1,2""",
        {"start": day.isoformat(), "end": (day + timedelta(days=1)).isoformat()},
    ).fetchall()
    agg = conn.execute(
        """SELECT tenant_id::text AS t, metric AS m, sum(value) AS s FROM daily_metrics
           WHERE day=%(d)s GROUP BY 1,2""",
        {"d": day.isoformat()},
    ).fetchall()
    src_map = {(r[0], r[1]): float(r[2]) for r in src}
    agg_map = {(r[0], r[1]): float(r[2]) for r in agg}
    diff = {f"{k[0]}:{k[1]}": (src_map.get(k), agg_map.get(k))
            for k in set(src_map) | set(agg_map)
            if src_map.get(k) != agg_map.get(k)}
    return _check("aggregate_diff", not diff, "error",
                  f"{day} 重算比对：{len(diff)} 处不一致" if diff else f"{day} 重算一致",
                  diff if diff else None)


def build_report(
    *,
    api_base: str = "",
    timeout: float = 5.0,
    backup_dir: Path | None = None,
    archive_dir: Path | None = None,
    metrics_max_age_days: int = 1,
    lag_max_days: int = 1,
    dedup_max_rows: int = 100000,
    backup_max_age_hours: float = 36.0,
    disk_warn_percent: float = 85.0,
    disk_error_percent: float = 95.0,
    orphan_window_days: float | None = 3.0,
    clock_max_drift_seconds: float | None = 5.0,
    scheduled_task_names: list[str] | None = SCHEDULED_TASK_NAMES,
    autostart_names: list[str] | None = AUTOSTART_NAMES,
    deep: bool = False,
) -> dict:
    root = Path(__file__).resolve().parents[1]  # cloud/
    backup_dir = backup_dir or root / "backups"
    archive_dir = archive_dir or root / "archive"

    checks = [check_db(), check_api(api_base, timeout)]
    conn = None
    try:
        conn = connect()
        checks += [
            check_metrics_freshness(conn, metrics_max_age_days),
            check_aggregate_lag(conn, lag_max_days),
            check_dedup(conn, dedup_max_rows),
        ]
        if orphan_window_days is not None:
            checks.append(check_orphan_events(conn, orphan_window_days))
        if clock_max_drift_seconds is not None:
            checks.append(check_clock(conn, clock_max_drift_seconds))
        if deep:
            checks.append(check_aggregate_diff(conn))
    except Exception as e:  # noqa: BLE001
        checks.append(_check("db", False, "error", f"连接后查询失败: {e}"))
    finally:
        if conn is not None:
            conn.close()

    if scheduled_task_names is not None:
        checks.append(check_scheduled_tasks(scheduled_task_names))
    if autostart_names is not None:
        checks.append(check_autostart(autostart_names))
    checks += [
        check_backup(backup_dir, backup_max_age_hours),
        check_archive(archive_dir),
        check_disk(root, disk_warn_percent, disk_error_percent),
    ]
    failed = [c["name"] for c in checks if c["ok"] is False and c["severity"] == "error"]
    warned = [c["name"] for c in checks if c["ok"] is False and c["severity"] == "warn"]
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "ok": not failed,
        "failed": failed,
        "warned": warned,
        "checks": checks,
    }


def _post_webhook(url: str, payload: dict, token: str | None, timeout: float) -> tuple[bool, str]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status < 400, f"HTTP {r.status}"
    except Exception as e:  # noqa: BLE001
        return False, str(e)


def main() -> int:
    ap = argparse.ArgumentParser(description="总后台健康巡检报告")
    ap.add_argument("--api-base", default=os.environ.get("API_BASE_URL", "http://127.0.0.1:8070"))
    ap.add_argument("--backup-dir", default=str(Path(__file__).resolve().parents[1] / "backups"))
    ap.add_argument("--archive-dir", default=str(Path(__file__).resolve().parents[1] / "archive"))
    ap.add_argument("--webhook", help="把报告 POST 到该 URL（JSON）")
    ap.add_argument("--webhook-token", help="webhook 的 Bearer token")
    ap.add_argument("--timeout", type=float, default=5.0)
    ap.add_argument("--deep", action="store_true", help="聚合差异重算（扫 events，较慢）")
    ap.add_argument("--no-orphan-check", action="store_true", help="跳过孤儿事件检查")
    ap.add_argument("--clock-drift-seconds", type=float, default=5.0,
                    help="本机与数据库时钟偏差阈值（秒，默认 5）")
    ap.add_argument("--no-clock-check", action="store_true", help="跳过时钟漂移检查")
    ap.add_argument("--no-task-check", action="store_true", help="跳过计划任务 LastTaskResult 检查")
    ap.add_argument("--no-autostart-check", action="store_true", help="跳过 HKCU Run 登录自启登记检查")
    ap.add_argument("--quiet", action="store_true", help="只输出失败摘要")
    args = ap.parse_args()

    report = build_report(
        api_base=args.api_base,
        timeout=args.timeout,
        backup_dir=Path(args.backup_dir),
        archive_dir=Path(args.archive_dir),
        deep=args.deep,
        orphan_window_days=None if args.no_orphan_check else 3.0,
        clock_max_drift_seconds=None if args.no_clock_check else args.clock_drift_seconds,
        scheduled_task_names=None if args.no_task_check else SCHEDULED_TASK_NAMES,
        autostart_names=None if args.no_autostart_check else AUTOSTART_NAMES,
    )
    if args.webhook:
        ok, note = _post_webhook(args.webhook, report, args.webhook_token, args.timeout)
        log(f"webhook {'OK' if ok else '失败: ' + note}")
        if not ok:
            report["webhook_ok"] = False
    if not args.quiet or not report["ok"]:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        log(f"全部通过（{len(report['checks'])} 项）")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
