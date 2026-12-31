"""订阅服务：方案变更（升级/降级）与周期保留语义。

对应功能清单 §5.5「升级保留」：trial→Pro **原地升级**——
- 租户、成员、域名绑定（``licenses.domains``）、台账 License 行一律不重建；
- 只改 ``subscriptions.plan_id`` / ``status`` 与在册 License 的 ``plan_id``；
- 当前计费周期（``period_start`` / ``period_end``）保持不变，避免中途改期引发对账混乱；
  续费与账单由 §4 支付链路（provider/webhook）负责。

调用方负责连接与事务边界。
"""
from __future__ import annotations

import json
import uuid

from psycopg.rows import dict_row

from cloud.db import execute, fetchone
from cloud.ingest import ingest_batch

OPEN_STATUSES = ("trial", "active", "past_due")


class SubscriptionError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def get_open(conn, tenant_id: str) -> dict | None:
    """当前未关闭订阅（唯一开放行，见 subscriptions_one_open 部分唯一索引）。"""
    return fetchone(
        conn,
        """SELECT s.id, s.tenant_id, s.plan_id, s.status, s.auto_renew,
                  s.period_start, s.period_end, p.code AS plan_code, p.name AS plan_name
           FROM subscriptions s JOIN plans p ON p.id = s.plan_id
           WHERE s.tenant_id=%(tid)s AND s.status IN ('trial','active','past_due')
           ORDER BY s.created_at DESC LIMIT 1""",
        {"tid": str(tenant_id)},
    )


def change_plan(conn, *, tenant_id: str, plan_code: str, actor_label: str = "system",
                note: str | None = None) -> dict:
    """原地切换方案（升级/降级通用）。

    幂等保护：目标与当前一致时抛 ``already_on_plan``（409），便于后台操作可重试定位。
    """
    sub = get_open(conn, tenant_id)
    if sub is None:
        raise SubscriptionError("no_subscription", "该租户没有进行中的订阅", 404)
    plan = fetchone(conn, "SELECT id, code, name, sites_max, active FROM plans WHERE code=%(c)s",
                    {"c": plan_code})
    if plan is None or not plan["active"]:
        raise SubscriptionError("plan_not_found", f"方案 {plan_code} 不存在或已下架", 400)
    if str(sub["plan_id"]) == str(plan["id"]):
        raise SubscriptionError("already_on_plan", f"该租户已在方案 {plan_code}", 409)

    old_code = sub["plan_code"]
    # trial → paid：随切换转 active；其余状态（active/past_due）原样保留
    new_status = "active" if sub["status"] == "trial" else sub["status"]
    execute(
        conn,
        """UPDATE subscriptions SET plan_id=%(pid)s::uuid, status=%(st)s
           WHERE id=%(sid)s::uuid""",
        {"pid": str(plan["id"]), "st": new_status, "sid": str(sub["id"])},
    )
    # 在册（未吊销）License 原地换 plan：域名白名单/到期日/行 id 全部保留
    # execute(returning=True) 只回首行；这里要收集全部在册 License
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """UPDATE licenses SET plan_id=%(pid)s::uuid
               WHERE tenant_id=%(tid)s::uuid AND revoked_at IS NULL
               RETURNING id, domains""",
            {"pid": str(plan["id"]), "tid": str(tenant_id)},
        )
        lic = [dict(r) for r in cur.fetchall()]

    execute(
        conn,
        """INSERT INTO audit_logs(actor_label, action, target_type, target_id, detail, result)
           VALUES (%(al)s, 'subscription.change_plan', 'subscription', %(sid)s,
                   %(d)s::jsonb, 'ok')""",
        {"al": actor_label, "sid": str(sub["id"]),
         "d": json.dumps({"from": old_code, "to": plan_code, "status": new_status,
                          "period_kept": True, "note": note}, ensure_ascii=False)},
    )
    ingest_batch(
        conn,
        tenant_id=str(tenant_id),
        instance_fp="admin",
        events=[{"event_id": str(uuid.uuid4()), "category": "lifecycle",
                 "metric": "plan.changed", "value": 1,
                 "meta": {"from": old_code, "to": plan_code}}],
    )
    return {
        "subscription_id": str(sub["id"]),
        "tenant_id": str(tenant_id),
        "from": old_code,
        "to": {"code": plan["code"], "name": plan["name"], "sites_max": int(plan["sites_max"])},
        "status": new_status,
        "period_start": sub["period_start"].isoformat(),
        "period_end": sub["period_end"].isoformat(),
        "licenses_updated": [str(r["id"]) for r in (lic or [])],
    }
