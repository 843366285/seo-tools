"""看板只读聚合查询（清单 §7.1）。

约束：只读 ``daily_metrics`` / ``quota_daily``（按天聚合）与租户/许可证/
订阅小表；**永不对 ``events`` 分区大表做范围扫描**。所有函数接受外部传入
连接（通常 ``cloud.db.connect()``，app 账号只读即可），不自行提交事务。

刷新机制：``daily_metrics`` 由 [aggregate_daily.py](../scripts/aggregate_daily.py)
每日 02:00 重跑生成（先删后插、可重复执行）；本模块纯读，页面展示数据截止
时间与聚合新鲜度。
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Optional

from cloud.dashboard.catalog import CATALOG, by_category, label_of

# 默认回看窗口（天，含今日则减一）
WINDOW_DAYS = 30


def _window(end: Optional[date] = None, days: int = WINDOW_DAYS) -> tuple[date, date]:
    end = end or (date.today() - timedelta(days=1))
    return end - timedelta(days=days - 1), end


def _scalar(conn, sql: str, params: Optional[dict] = None) -> Any:
    cur = conn.execute(sql, params or {})
    row = cur.fetchone()
    return row[0] if row else None


def _rows(conn, sql: str, params: Optional[dict] = None) -> list[tuple]:
    cur = conn.execute(sql, params or {})
    return cur.fetchall()


def metric_catalog() -> dict[str, dict[str, str]]:
    """指标目录（给页面图例用）。"""
    return {m: {"category": c, "label": l} for m, (c, l) in CATALOG.items()}


# ---------- 注册转化漏斗 ----------

def _funnel(conn, start: date, end: date) -> list[dict[str, Any]]:
    """五阶段：访问 → 注册 → 核销 → 首跑 → 付费。

    访问数无采集来源（清单约束：不加站点访问埋点），返回 None 由页面标注。
    「首跑」口径 = 窗口内有任意消耗/产出事件（真正跑过任务）的去重租户。
    """
    stages: list[dict[str, Any]] = [{"stage": "访问", "tenants": None,
                                     "note": "未采集（工具无站点访问埋点）"}]
    lifecycle = by_category("lifecycle")
    cons_prod = by_category("consumption", "production")

    for metric in ("account.created", "invitation.redeemed"):
        n = _scalar(
            conn,
            """SELECT count(DISTINCT tenant_id) FROM daily_metrics
               WHERE day BETWEEN %(start)s AND %(end)s AND metric = %(metric)s""",
            {"start": start, "end": end, "metric": metric},
        )
        stages.append({"stage": label_of(metric), "tenants": int(n or 0)})

    first_run = _scalar(
        conn,
        """SELECT count(DISTINCT tenant_id) FROM daily_metrics
           WHERE day BETWEEN %(start)s AND %(end)s AND metric = ANY(%(metrics)s)""",
        {"start": start, "end": end, "metrics": cons_prod},
    )
    stages.append({"stage": "首次运行", "tenants": int(first_run or 0)})

    paid = _scalar(
        conn,
        """SELECT count(DISTINCT s.tenant_id) FROM subscriptions s
             JOIN plans p ON p.id = s.plan_id
           WHERE s.status IN ('active','past_due') AND p.code <> 'trial'""",
        {},
    )
    stages.append({"stage": "付费", "tenants": int(paid or 0)})
    return stages


# ---------- 转化 / 活跃 ----------

def _conversion(conn) -> dict[str, Any]:
    trial = _scalar(
        conn,
        """SELECT count(DISTINCT s.tenant_id) FROM subscriptions s
             JOIN plans p ON p.id = s.plan_id
           WHERE s.status IN ('active','past_due') AND p.code = 'trial'""",
        {},
    )
    paid = _scalar(
        conn,
        """SELECT count(DISTINCT s.tenant_id) FROM subscriptions s
             JOIN plans p ON p.id = s.plan_id
           WHERE s.status IN ('active','past_due') AND p.code <> 'trial'""",
        {},
    )
    trial, paid = int(trial or 0), int(paid or 0)
    return {
        "trial_tenants": trial,
        "paid_tenants": paid,
        # 付费 / (试用+付费)，分母为 0 时返回 None 由页面显示「—」
        "rate": round(paid / (trial + paid), 4) if (trial + paid) else None,
    }


def _mau(conn, end: date, days: int) -> dict[str, Any]:
    start = end - timedelta(days=days - 1)
    active = _scalar(
        conn,
        """SELECT count(DISTINCT tenant_id) FROM daily_metrics
           WHERE day BETWEEN %(start)s AND %(end)s""",
        {"start": start, "end": end},
    )
    return {"window_days": days, "active_tenants": int(active or 0)}


# ---------- 额度消耗 TOP ----------

def _quota_top(conn, start: date, end: date, limit: int = 10) -> list[dict[str, Any]]:
    rows = _rows(
        conn,
        """WITH agg AS (
             SELECT tenant_id, sum(used) AS used
             FROM quota_daily WHERE day BETWEEN %(start)s AND %(end)s
             GROUP BY tenant_id
           )
           SELECT a.tenant_id, t.name,
                  (SELECT p.code FROM licenses l JOIN plans p ON p.id = l.plan_id
                    WHERE l.tenant_id = a.tenant_id AND l.revoked_at IS NULL
                    ORDER BY l.expires_at DESC LIMIT 1) AS plan,
                  a.used
           FROM agg a LEFT JOIN tenants t ON t.id = a.tenant_id
           ORDER BY a.used DESC LIMIT %(limit)s""",
        {"start": start, "end": end, "limit": limit},
    )
    return [
        {"tenant_id": str(r[0]), "name": r[1] or "(已删除租户)", "plan": r[2] or "-",
         "used": int(r[3])}
        for r in rows
    ]


# ---------- 流失 / 续约预警 ----------

def _expiring_licenses(conn, within_days: int = 7) -> list[dict[str, Any]]:
    """许可证 7 天内到期且无有效付费订阅（口径：不续费的直接流失风险）。"""
    rows = _rows(
        conn,
        """SELECT l.tenant_id, t.name, l.expires_at::date
           FROM licenses l JOIN tenants t ON t.id = l.tenant_id
           WHERE l.revoked_at IS NULL
             AND l.expires_at >= now()
             AND l.expires_at < now() + (%(d)s || ' days')::interval
             AND NOT EXISTS (
               SELECT 1 FROM subscriptions s JOIN plans p ON p.id = s.plan_id
               WHERE s.tenant_id = l.tenant_id
                 AND s.status IN ('active','past_due') AND p.code <> 'trial')
           ORDER BY l.expires_at""",
        {"d": within_days},
    )
    return [{"tenant_id": str(r[0]), "name": r[1], "expires_at": str(r[2])} for r in rows]


def _silent_tenants(conn, silent_days: int = 7) -> list[dict[str, Any]]:
    """连续 N 天无任何上报事件、但历史上活跃过的租户（流失预警）。"""
    today = date.today()
    cutoff = today - timedelta(days=silent_days)
    rows = _rows(
        conn,
        """SELECT tenant_id FROM daily_metrics WHERE day <= %(cutoff)s
           GROUP BY tenant_id
           EXCEPT
           SELECT tenant_id FROM daily_metrics WHERE day > %(cutoff)s
           GROUP BY tenant_id""",
        {"cutoff": cutoff},
    )
    out = []
    for (tid,) in rows:
        name = _scalar(conn, "SELECT name FROM tenants WHERE id = %(id)s", {"id": tid})
        out.append({"tenant_id": str(tid), "name": name or "(已删除租户)"})
    return out


def _exhausted_tenants(conn, days: int = 7, ratio: float = 0.9) -> list[dict[str, Any]]:
    """近 7 天日均消耗达套餐限额 90% 且未升级/续费（额度耗尽未续）。"""
    cutoff = date.today() - timedelta(days=days)
    rows = _rows(
        conn,
        """WITH per_day AS (
             SELECT tenant_id, sum(used) AS used
             FROM quota_daily WHERE day > %(cutoff)s
             GROUP BY tenant_id, day
           ),
           lim AS (
             SELECT DISTINCT ON (l.tenant_id) l.tenant_id,
                    (p.quotas->>'serp.call')::numeric AS serp_limit
             FROM licenses l JOIN plans p ON p.id = l.plan_id
             WHERE l.revoked_at IS NULL AND (p.quotas->>'serp.call')::numeric > 0
             ORDER BY l.tenant_id, l.expires_at DESC
           )
           SELECT pd.tenant_id, round(avg(pd.used), 1), max(pd.used), lim.serp_limit
           FROM per_day pd JOIN lim ON lim.tenant_id = pd.tenant_id
           GROUP BY pd.tenant_id, lim.serp_limit
           HAVING avg(pd.used) >= lim.serp_limit * %(ratio)s
           ORDER BY 1""",
        {"cutoff": cutoff, "ratio": ratio},
    )
    out = []
    for tid, avg_used, peak, serp_limit in rows:
        name = _scalar(conn, "SELECT name FROM tenants WHERE id = %(id)s", {"id": tid})
        out.append({"tenant_id": str(tid), "name": name or "(已删除租户)",
                    "avg_used_7d": float(avg_used), "peak_used": int(peak),
                    "serp_limit": int(serp_limit)})
    return out


# ---------- GSC 汇总 / 异常排行 ----------

def _gsc_summary(conn, start: date, end: date) -> dict[str, Any]:
    total = _scalar(
        conn,
        """SELECT sum(value) FROM daily_metrics
           WHERE day BETWEEN %(start)s AND %(end)s
             AND starts_with(metric, 'gsc.')""",
        {"start": start, "end": end},
    )
    by_day = _rows(
        conn,
        """SELECT day, sum(value) FROM daily_metrics
           WHERE day BETWEEN %(start)s AND %(end)s
             AND starts_with(metric, 'gsc.')
           GROUP BY day ORDER BY day""",
        {"start": start, "end": end},
    )
    return {
        "calls_30d": int(total or 0),
        "by_day": [{"day": str(d), "value": int(v)} for d, v in by_day],
        "note": "当前仅有 gsc.query 调用计数；曝光/点击需客户端补报 outcome 事件"
                "（catalog: gsc.impressions / gsc.clicks）后自动展示。",
    }


def _quality_rank(conn, start: date, end: date) -> dict[str, Any]:
    total = _scalar(
        conn,
        """SELECT sum(value) FROM daily_metrics
           WHERE day BETWEEN %(start)s AND %(end)s
             AND starts_with(metric, 'quality.')""",
        {"start": start, "end": end},
    )
    by_metric = _rows(
        conn,
        """SELECT metric, sum(value) FROM daily_metrics
           WHERE day BETWEEN %(start)s AND %(end)s
             AND starts_with(metric, 'quality.')
           GROUP BY metric ORDER BY 2 DESC""",
        {"start": start, "end": end},
    )
    return {
        "events_30d": int(total or 0),
        "by_metric": [{"metric": m, "label": label_of(m), "value": int(v)}
                      for m, v in by_metric],
        "note": "暂无质量/异常事件上报（catalog: task.failed / ingest.rejected）；"
                "客户端接入后自动出现在这里。",
    }


# ---------- 汇总入口 ----------

def build_dashboard(conn, *, days: int = WINDOW_DAYS,
                    end: Optional[date] = None) -> dict[str, Any]:
    start, end = _window(end, days)
    freshness = _scalar(conn, "SELECT max(updated_at) FROM daily_metrics")
    return {
        "window": {"days": days, "start": str(start), "end": str(end)},
        "freshness": str(freshness) if freshness else None,
        "funnel": _funnel(conn, start, end),
        "conversion": _conversion(conn),
        "mau": {"d30": _mau(conn, end, min(30, days)), "d7": _mau(conn, end, 7)},
        "quota_top": _quota_top(conn, start, end),
        "churn": {
            "expiring_licenses": _expiring_licenses(conn),
            "silent_tenants": _silent_tenants(conn),
            "exhausted_tenants": _exhausted_tenants(conn),
        },
        "gsc": _gsc_summary(conn, start, end),
        "quality": _quality_rank(conn, start, end),
        "catalog": metric_catalog(),
    }
