"""本地文件系统实现（清单 §10.3，默认后端）。

把 key 当相对路径落在 root 下；拒绝 ``..``、绝对路径与盘符/反斜杠，防止路径穿越。
容器里 root 指向挂载卷（如 /var/lib/cloud/archive），Windows 下为任意目录。
"""
from __future__ import annotations

import os
import time
from pathlib import Path, PurePosixPath

from .base import ObjectStorage, ObjectStorageError


def _safe_join(root: Path, key: str) -> Path:
    """key → root 下的路径；越界即抛 ObjectStorageError。"""
    if not key:
        raise ObjectStorageError("空 key")
    if "\\" in key or key.startswith("/") or (len(key) > 1 and key[1] == ":"):
        raise ObjectStorageError(f"非法 key（分隔符/盘符）: {key!r}")
    parts = PurePosixPath(key).parts
    if any(part == ".." for part in parts):
        raise ObjectStorageError(f"非法 key（含 ..）: {key!r}")
    target = root.joinpath(*parts)
    try:
        resolved = target.resolve()
    except OSError as e:
        raise ObjectStorageError(f"无法解析路径: {key!r}") from e
    if not resolved.is_relative_to(root.resolve()):
        raise ObjectStorageError(f"key 越出根目录: {key!r}")
    return target


def prune_local(
    root: str | os.PathLike[str],
    prefix: str = "",
    keep_days: int = 30,
    *,
    now: float | None = None,
) -> list[str]:
    """删除 root/prefix 下 mtime 早于 keep_days 的对象，返回被删 key（posix 相对路径）。

    用于「归档/备份本地副本保留 N 天」——对象存储上的副本由桶生命周期策略另行管理。
    """
    base = _safe_join(Path(root), prefix) if prefix else Path(root)
    if not base.is_dir():
        return []
    cutoff = (now if now is not None else time.time()) - keep_days * 86400
    removed: list[str] = []
    for p in sorted(base.rglob("*")):
        if not p.is_file() or p.suffix == ".part":
            continue
        try:
            if p.stat().st_mtime < cutoff:
                rel = p.relative_to(Path(root)).as_posix()
                p.unlink()
                removed.append(rel)
        except OSError as e:
            raise ObjectStorageError(f"清理失败 {p}: {e}") from e
    return removed


class LocalBlobStorage(ObjectStorage):
    def __init__(self, root: str | os.PathLike[str]):
        self.root = Path(root)

    def upload(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        path = _safe_join(self.root, key)
        tmp = path.with_name(path.name + ".part")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_bytes(data)
            tmp.replace(path)
        except OSError as e:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise ObjectStorageError(f"写入失败 {key}: {e}") from e
        return str(path)

    def download(self, key: str) -> bytes:
        path = _safe_join(self.root, key)
        try:
            return path.read_bytes()
        except FileNotFoundError as e:
            raise ObjectStorageError(f"对象不存在: {key}") from e
        except OSError as e:
            raise ObjectStorageError(f"读取失败 {key}: {e}") from e

    def exists(self, key: str) -> bool:
        try:
            return _safe_join(self.root, key).is_file()
        except ObjectStorageError:
            return False

    def delete(self, key: str) -> None:
        try:
            _safe_join(self.root, key).unlink(missing_ok=True)
        except OSError as e:
            raise ObjectStorageError(f"删除失败 {key}: {e}") from e
