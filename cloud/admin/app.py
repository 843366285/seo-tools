"""Flask-AppBuilder 应用壳。

用法::

    from cloud.admin.app import create_app
    app, appbuilder = create_app()

二开策略：不 fork F.A.B. 源码，定制一律走扩展点（ModelView / 模板 / 主题 / 菜单）。
"""
from __future__ import annotations

import os
from typing import Optional

from flask import Flask
from flask_appbuilder import AppBuilder
from flask_babel import Babel
from flask_sqlalchemy import SQLAlchemy

from cloud.db import app_dsn

db = SQLAlchemy()


def create_app(dsn: Optional[str] = None, *, app_name: str = "总后台",
               sync_roles: bool = True) -> tuple[Flask, AppBuilder]:
    dsn = dsn or app_dsn()

    secret_key = os.environ.get("ADMIN_SECRET_KEY")
    _service_mode = os.environ.get("SERVICE", "").strip().lower() == "admin"
    if _service_mode and (not secret_key or secret_key == "change-me-in-prod-0123456789abcdef"):
        raise RuntimeError(
            "生产形态（SERVICE=admin）必须通过 ADMIN_SECRET_KEY 注入强会话密钥；"
            "默认值会导致会话/CSRF 签名可被伪造。"
        )
    # 服务形态启动即校验 License 签名私钥（签发/验证都依赖同一身份）。
    if _service_mode:
        from cloud.license.crypto import public_key_fingerprint

        print(f"[license] 签名公钥指纹 {public_key_fingerprint()}")

    app = Flask(__name__)
    app.config.update(
        APP_NAME=app_name,
        SECRET_KEY=secret_key or "change-me-in-prod-0123456789abcdef",
        SQLALCHEMY_DATABASE_URI=dsn,
        # PG 重启/维护后池内连接已死，首次使用会 500（server closed the connection
        # unexpectedly）。pre_ping 在取用时先探活，坏连接直接丢弃重连。
        SQLALCHEMY_ENGINE_OPTIONS={"pool_pre_ping": True},
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        BABEL_DEFAULT_LOCALE=os.environ.get("ADMIN_BABEL_LOCALE", "zh"),
        MAX_CONTENT_LENGTH=8 * 1024 * 1024,
    )
    Babel(app)
    db.init_app(app)

    # F.A.B. 5 的 SecurityManager 依赖 current_app，构造必须在 app context 内
    from .modelviews import register_views

    with app.app_context():
        appbuilder = AppBuilder(app, db.session)
        # 注册业务 ModelView（automap 反射 schema v1，不复制 ORM 定义）
        register_views(appbuilder, session=db.session, engine=db.engine)
        if sync_roles:
            # §6.2 平台五角色权限矩阵幂等同步（需 ab_* 表已存在；
            # fab_init 首次建表时传 sync_roles=False，建完再手动调）
            from .roles import sync_roles as _sync_roles

            _sync_roles(appbuilder)
    return app, appbuilder
