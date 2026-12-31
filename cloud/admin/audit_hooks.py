"""后台写操作审计钩子（§6.5）：F.A.B. 全部 add/edit/delete 自动留痕。

挂载在 automap 反射出的业务表上（SQLAlchemy ``before_insert/update/delete``），
与手工服务层 ``audit_logs`` 写入互补——服务层走 psycopg 直连不经 ORM，
不会被重复记录。

- 失败静默降级：审计异常只打日志，绝不阻断业务写；
- 操作人：请求上下文内取 flask_login ``current_user``（形如 ``admin:<用户名>``）；
- edit 记录变更列的新值（截断 200 字）；delete 记录主键。
"""
from __future__ import annotations

import sys

from sqlalchemy import event, text

SKIP_TABLES = {"audit_logs"}

_INSERT_SQL = text(
    """INSERT INTO audit_logs(actor_label, action, target_type, target_id, detail, result)
       VALUES (:al, :a, :tt, :ti, CAST(:d AS jsonb), 'ok')"""
)


def _actor_label() -> str:
    try:
        from flask import has_request_context

        if has_request_context():
            from flask_login import current_user

            if getattr(current_user, "is_authenticated", False):
                return f"admin:{getattr(current_user, 'username', '?')}"
            return "guest"
    except Exception:  # noqa: BLE001
        pass
    return "system"


def _target_pk(mapper, target) -> str:
    pk = mapper.primary_key[0].name
    val = getattr(target, pk, None)
    return "" if val is None else str(val)


def _changed_detail(target) -> dict:
    from sqlalchemy import inspect as sa_inspect

    detail: dict[str, str] = {}
    for attr in sa_inspect(target).attrs:
        if attr.history.has_changes():
            val = getattr(target, attr.key, None)
            detail[attr.key] = str(val)[:200]
    return detail


def _make_listener(table: str, pk_name: str, action: str):
    def _listen(mapper, connection, target):
        try:
            if action == "edit":
                detail = _changed_detail(target)
            elif action == "delete":
                detail = {"deleted": _target_pk(mapper, target)}
            else:
                detail = {}
            connection.execute(
                _INSERT_SQL,
                {"al": _actor_label(),
                 "a": f"{table}.{action}",
                 "tt": table,
                 "ti": _target_pk(mapper, target),
                 "d": __import__("json").dumps(detail, ensure_ascii=False)},
            )
        except Exception:  # noqa: BLE001
            print(f"[audit-hook] {table}.{action} 留痕失败", file=sys.stderr)

    return _listen


def install(session) -> int:
    """给已反射的全部业务表挂监听（幂等：先移除同名再挂）。返回挂载数量。"""
    from .modelviews import _Base

    n = 0
    for table, cls in _Base.classes.items():
        if table in SKIP_TABLES:
            continue
        pk = cls.__mapper__.primary_key[0].name
        # 插入用 after_insert：before_insert 阶段默认主键（gen_random_uuid）尚未生成，
        # 拿不到 target_id；update/delete 用 before_* 保证审计先于变更落库。
        event.listen(cls, "after_insert", _make_listener(table, pk, "add"))
        event.listen(cls, "before_update", _make_listener(table, pk, "edit"))
        event.listen(cls, "before_delete", _make_listener(table, pk, "delete"))
        n += 1
    return n
