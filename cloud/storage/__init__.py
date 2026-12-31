"""对象存储（清单 §10.3）。

用法::

    from cloud.storage import get_storage, upload_file

    storage = get_storage()          # 按 STORAGE_BACKEND 选后端（默认 local）
    storage.upload("backups/x.dump", data, "application/octet-stream")
    upload_file(Path("x.dump"), "backups/x.dump")   # 便捷：从本地文件上传

环境变量：
    STORAGE_BACKEND     local（默认，落 STORAGE_LOCAL_ROOT）| s3
    STORAGE_LOCAL_ROOT  本地根目录，默认 <仓库根>/var/storage
    STORAGE_S3_*       见 [s3](s3.md) / cloud/storage/s3.py 说明
"""
from __future__ import annotations

import os
from pathlib import Path

from .base import ObjectStorage, ObjectStorageError
from .local import LocalBlobStorage, prune_local

_ROOT = Path(__file__).resolve().parents[2]  # 仓库根（cloud/storage/__init__.py → cloud → 根）

DEFAULT_CONTENT_TYPES = {
    ".gz": "application/gzip",
    ".dump": "application/octet-stream",
    ".csv": "text/csv; charset=utf-8",
    ".json": "application/json",
}


def guess_content_type(name: str) -> str:
    return DEFAULT_CONTENT_TYPES.get(Path(name).suffix.lower(), "application/octet-stream")


def get_storage() -> ObjectStorage:
    """按 STORAGE_BACKEND 构造存储实例。"""
    backend = (os.environ.get("STORAGE_BACKEND") or "local").strip().lower()
    if backend == "local":
        root = os.environ.get("STORAGE_LOCAL_ROOT") or str(_ROOT / "var" / "storage")
        return LocalBlobStorage(root)
    if backend == "s3":
        from .s3 import S3Storage  # 延迟导入：只用本地时不需要 boto3

        return S3Storage()
    raise ObjectStorageError(f"未知 STORAGE_BACKEND: {backend!r}（支持 local|s3）")


def upload_file(path: str | os.PathLike[str], key: str) -> str:
    """从本地文件上传对象；返回存储标识。"""
    p = Path(path)
    return get_storage().upload(key, p.read_bytes(), guess_content_type(p.name))


__all__ = [
    "ObjectStorage",
    "ObjectStorageError",
    "LocalBlobStorage",
    "prune_local",
    "get_storage",
    "guess_content_type",
    "upload_file",
]
