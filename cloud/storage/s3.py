"""S3 兼容对象存储实现（清单 §10.3，可选后端）。

依赖 boto3（可选依赖，见 ``cloud/storage/requirements.txt``），延迟导入——
只用本地后端时无需安装。

环境变量：
    STORAGE_S3_ENDPOINT  自建/兼容服务地址（如 https://minio.internal:9000），留空走 AWS
    STORAGE_S3_REGION    区域（默认 us-east-1；endpoint 存在时通常可任意）
    STORAGE_S3_BUCKET    桶名（必填）
    STORAGE_S3_PREFIX    键前缀（如 cloud/prod），可留空
    凭证走标准 AWS_* 环境变量或实例角色
"""
from __future__ import annotations

import os

from .base import ObjectStorage, ObjectStorageError


def _boto():
    try:
        import boto3  # type: ignore
        from botocore.exceptions import BotoCoreError, ClientError  # type: ignore
    except ImportError as e:  # pragma: no cover - 取决于是否装了可选依赖
        raise ObjectStorageError(
            "STORAGE_BACKEND=s3 需要 boto3：pip install -r cloud/storage/requirements.txt"
        ) from e
    return boto3, BotoCoreError, ClientError


class S3Storage(ObjectStorage):
    def __init__(
        self,
        bucket: str | None = None,
        prefix: str | None = None,
        endpoint: str | None = None,
        region: str | None = None,
    ):
        boto3, self._BotoErr, self._ClientErr = _boto()
        self.bucket = bucket or os.environ.get("STORAGE_S3_BUCKET")
        if not self.bucket:
            raise ObjectStorageError("STORAGE_S3_BUCKET 未设置")
        self.prefix = (prefix if prefix is not None else os.environ.get("STORAGE_S3_PREFIX") or "").strip("/")
        endpoint = endpoint if endpoint is not None else os.environ.get("STORAGE_S3_ENDPOINT") or None
        region = region if region is not None else os.environ.get("STORAGE_S3_REGION") or "us-east-1"
        try:
            self.client = boto3.client(
                "s3",
                endpoint_url=endpoint,
                region_name=region,
                config=boto3.session.Config(signature_version="s3v4"),
            )
        except Exception as e:  # noqa: BLE001
            raise ObjectStorageError(f"初始化 S3 客户端失败: {e}") from e

    def _full_key(self, key: str) -> str:
        if not key:
            raise ObjectStorageError("空 key")
        return f"{self.prefix}/{key}" if self.prefix else key

    def upload(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        try:
            self.client.put_object(
                Bucket=self.bucket, Key=self._full_key(key), Body=data, ContentType=content_type
            )
        except (self._ClientErr, self._BotoErr) as e:
            raise ObjectStorageError(f"上传失败 {key}: {e}") from e
        return f"s3://{self.bucket}/{self._full_key(key)}"

    def download(self, key: str) -> bytes:
        try:
            r = self.client.get_object(Bucket=self.bucket, Key=self._full_key(key))
            return r["Body"].read()
        except self._ClientErr as e:
            code = getattr(e, "response", {}).get("Error", {}).get("Code", "")
            if code == "NoSuchKey":
                raise ObjectStorageError(f"对象不存在: {key}") from e
            raise ObjectStorageError(f"下载失败 {key}: {e}") from e
        except self._BotoErr as e:
            raise ObjectStorageError(f"下载失败 {key}: {e}") from e

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=self._full_key(key))
            return True
        except self._ClientErr:
            return False
        except self._BotoErr:
            return False

    def delete(self, key: str) -> None:
        try:
            self.client.delete_object(Bucket=self.bucket, Key=self._full_key(key))
        except (self._ClientErr, self._BotoErr) as e:
            raise ObjectStorageError(f"删除失败 {key}: {e}") from e
