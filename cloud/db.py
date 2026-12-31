"""cloud 数据访问公共层。

- 统一 .env 加载与 SQLAlchemy 风格 URL 归一化（`postgresql+psycopg://` → libpq `postgresql://`）；
- 应用账号（cloud_app，仅 DML）与迁移账号（cloud_migrator，DDL）两种连接；
- 未来 MySQL/Oracle 等数据库差异收敛在本模块（dialect 子层），业务代码不感知。

.env 键：
    DATABASE_URL             应用连接（DML）
    MIGRATION_DATABASE_URL   迁移/维护连接（DDL）
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

_PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(_PROJECT_ROOT / ".env")


def normalize_url(url: str) -> str:
    """SQLAlchemy 风格驱动前缀转 libpq 可识别的 scheme。"""
    return re.sub(r"^(postgresql|mysql)\+\w+", r"\1", url)


def app_dsn() -> str:
    return normalize_url(os.environ["DATABASE_URL"])


def migrator_dsn() -> str:
    return normalize_url(
        os.environ.get("MIGRATION_DATABASE_URL") or os.environ["DATABASE_URL"]
    )


def connect(dsn: str | None = None, *, migrator: bool = False, autocommit: bool = False):
    """建连。migrator=True 走 DDL 账号（迁移/分区维护/归档）。"""
    url = dsn or (migrator_dsn() if migrator else app_dsn())
    return psycopg.connect(normalize_url(url), autocommit=autocommit)


# ---- 便捷查询（dict 行，供 service/API 层使用） ---------------------------------

def execute(conn, query: str, params: dict | None = None, *, returning: bool = False):
    """执行写入；``returning=True`` 时返回首行 dict。"""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query, params)
        if returning:
            row = cur.fetchone()
            return dict(row) if row is not None else None
    return None


def fetchone(conn, query: str, params: dict | None = None) -> dict | None:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query, params)
        row = cur.fetchone()
        return dict(row) if row is not None else None


def fetchall(conn, query: str, params: dict | None = None) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(query, params)
        return [dict(r) for r in cur.fetchall()]
