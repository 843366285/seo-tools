"""配置备份同步：把客户档案与自动备份拷贝到仓库外的独立目录。

用途：仓库内 `data/profiles/`、`data/backups/` 之外再留一份，硬盘损坏 /
误删仓库时仍能恢复（含明文密钥，请放在可信位置，如移动硬盘 / 私有网盘目录）。

用法::

    python scripts/backup_sync.py                # 同步到默认目录
    python scripts/backup_sync.py --dir "D:\\buddy\\ffw-backup"
    python scripts/backup_sync.py --dry-run      # 只看会拷什么，不写盘

默认目录（优先级）：``--dir`` > 环境变量 ``FFW_BACKUP_DIR`` >
``%USERPROFILE%\\fitfeverwear-seo-backups``。

每次运行：
1. 镜像 ``data/profiles/*``（含 active.txt）到 ``<target>/profiles/``；
2. 镜像 ``data/backups/profiles/*`` 到 ``<target>/backups/``；
3. 若档案内容有变化，额外在 ``<target>/snapshots/<时间戳>/`` 存一份历史快照；
4. 清理超过 ``--keep-days``（默认 60）的 snapshots，避免无限增长。

可配合 Windows 任务计划或妙手 automation 定时执行；退出码 0=成功，非 0=出错。
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
PROFILES_DIR = BASE_DIR / "data" / "profiles"
BACKUPS_DIR = BASE_DIR / "data" / "backups" / "profiles"


def default_target() -> Path:
    env = os.environ.get("FFW_BACKUP_DIR")
    if env:
        return Path(env)
    return Path.home() / "fitfeverwear-seo-backups"


def _digest(paths) -> str:
    h = hashlib.sha256()
    for p in sorted(paths):
        h.update(p.name.encode("utf-8"))
        h.update(p.read_bytes())
    return h.hexdigest()


def _mirror(src_dir: Path, dst_dir: Path, dry_run: bool) -> tuple[int, int]:
    """把 src 下所有文件拷到 dst（同名覆盖）；返回 (新增/更新数, 跳过数)。"""
    changed = skipped = 0
    if not src_dir.exists():
        return 0, 0
    for f in sorted(src_dir.glob("*.json")):
        target = dst_dir / f.name
        same = target.exists() and target.read_bytes() == f.read_bytes()
        if same:
            skipped += 1
            continue
        changed += 1
        if not dry_run:
            dst_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, target)
    return changed, skipped


def main() -> int:
    ap = argparse.ArgumentParser(description="配置备份同步（仓库外副本）")
    ap.add_argument("--dir", default=None, help="目标目录（默认 %%USERPROFILE%%\\fitfeverwear-seo-backups）")
    ap.add_argument("--keep-days", type=int, default=60, help="历史快照保留天数（默认 60）")
    ap.add_argument("--dry-run", action="store_true", help="只打印将要发生的拷贝")
    args = ap.parse_args()

    target = Path(args.dir) if args.dir else default_target()
    if not PROFILES_DIR.exists():
        print(f"[错误] 找不到档案目录：{PROFILES_DIR}")
        return 2

    profile_files = list(PROFILES_DIR.glob("*.json"))
    backup_files = list(BACKUPS_DIR.glob("*.json")) if BACKUPS_DIR.exists() else []
    digest = _digest(profile_files)

    changed_p, skipped_p = _mirror(PROFILES_DIR, target / "profiles", args.dry_run)
    changed_b, skipped_b = _mirror(BACKUPS_DIR, target / "backups", args.dry_run)
    active_src = PROFILES_DIR / "active.txt"
    if active_src.exists():
        dst_active = target / "profiles" / "active.txt"
        if not dst_active.exists() or dst_active.read_text(encoding="utf-8") != active_src.read_text(encoding="utf-8"):
            if not args.dry_run:
                (target / "profiles").mkdir(parents=True, exist_ok=True)
                shutil.copy2(active_src, dst_active)

    # 内容有变化时额外存一份历史快照
    snap_marker = target / ".last_digest"
    need_snapshot = digest != (snap_marker.read_text(encoding="utf-8") if snap_marker.exists() else "")
    if need_snapshot:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        snap_dir = target / "snapshots" / stamp
        print(f"{'[dry-run] ' if args.dry_run else ''}[快照] 档案内容有变化，将写入 {snap_dir}")
        if not args.dry_run:
            snap_dir.mkdir(parents=True, exist_ok=True)
            for f in profile_files:
                shutil.copy2(f, snap_dir / f.name)
            shutil.copy2(active_src, snap_dir / "active.txt") if active_src.exists() else None
            snap_marker.write_text(digest, encoding="utf-8")
            # 清理过期快照
            cutoff = datetime.now().timestamp() - args.keep_days * 86400
            for d in (target / "snapshots").glob("*"):
                if d.is_dir() and d.stat().st_mtime < cutoff:
                    shutil.rmtree(d)
    elif not args.dry_run:
        snap_marker.write_text(digest, encoding="utf-8")

    mode = "[dry-run] " if args.dry_run else ""
    print(f"{mode}档案: {len(profile_files)} 个（更新 {changed_p} / 跳过 {skipped_p}），"
          f"备份快照: {len(backup_files)} 个（更新 {changed_b} / 跳过 {skipped_b}）")
    print(f"{mode}目标目录: {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
