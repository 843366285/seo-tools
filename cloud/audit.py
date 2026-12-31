"""审计写入公共层：所有服务层写操作统一留痕（§6.5）。"""
from __future__ import annotations

import json

from cloud.db import execute


def write_audit(conn, *, action: str, target_type: str, target_id,
                actor_label: str = "system", actor_user_id=None, detail=None,
                ip=None, result: str = "ok") -> None:
    execute(
        conn,
        """INSERT INTO audit_logs(actor_user_id, actor_label, action, target_type,
                                  target_id, detail, ip, result)
           VALUES (%(au)s::uuid, %(al)s, %(a)s, %(tt)s, %(ti)s,
                   %(d)s::jsonb, %(ip)s::inet, %(r)s)""",
        {"au": str(actor_user_id) if actor_user_id else None, "al": actor_label,
         "a": action, "tt": target_type, "ti": str(target_id),
         "d": json.dumps(detail or {}, ensure_ascii=False), "ip": ip, "r": result},
    )
