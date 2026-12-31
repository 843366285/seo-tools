"""Superset 服务端配置（§6.7）。

由 compose 挂载到 ``/app/superset_config.py``；敏感值一律从环境读取。
``SECRET_KEY`` 必须与后台 ``SUPERSET_SECRET_KEY`` 一致——guest token 用 HS256
签发，密钥不同会全部校验失败。
"""
import os

SECRET_KEY = os.environ.get("SECRET_KEY") or "change-me-please"
SQLALCHEMY_DATABASE_URI = os.environ.get(
    "SQLALCHEMY_DATABASE_URI",
    "postgresql+psycopg://superset:changeme@superset-db:5432/superset",
)
REDIS_URL = os.environ.get("REDIS_URL", "redis://redis:6379/0")

# 允许嵌入式 guest token 访问（后台 iframe 依赖）
EMBEDDED_SUPERSET = os.environ.get("EMBEDDED_SUPERSET", "true").lower() == "true"
GUEST_ROLE_NAME = os.environ.get("GUEST_ROLE_NAME", "Gamma")
WTF_CSRF_ENABLED = False      # iframe 跨站嵌入场景；如需收紧按需开启
TALISMAN_ENABLED = False      # 同上（CSP/X-Frame 由反代统一处理）

# 数据源走 cloud_dev 只读角色 bi_ro（连接串在 Superset UI/API 中配置，
# 密码不写入本文件）
