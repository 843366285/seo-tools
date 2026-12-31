"""对象存储抽象（清单 §10.3）。

归档 csv.gz 与备份 dump 的落地目标可切换：本地卷（默认）或 S3 兼容对象存储。
调用方只依赖本接口，换云/换供应商不改业务脚本。
"""
from __future__ import annotations

import abc


class ObjectStorage(abc.ABC):
    """最小对象存储接口（upload/download/exists/delete）。"""

    @abc.abstractmethod
    def upload(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        """上传对象，返回可定位标识（key 或 URL）。"""

    @abc.abstractmethod
    def download(self, key: str) -> bytes:
        """下载对象；不存在时抛 ObjectStorageError。"""

    @abc.abstractmethod
    def exists(self, key: str) -> bool:
        """对象是否存在。"""

    @abc.abstractmethod
    def delete(self, key: str) -> None:
        """删除对象；不存在时静默。"""


class ObjectStorageError(RuntimeError):
    """存储层错误（连接失败、桶不存在、权限不足等）。"""
