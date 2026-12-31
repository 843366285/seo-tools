"""看板聚合层实测（清单 §7.1）：造数 → build_dashboard → 断言 → 清理，可重复运行。

只验证只读查询口径（不扫 events 大表）；数据为合成，结束即删。

用法：
    .venv\\Scripts\\python.exe cloud\\tests\\dashboard\\test_service.py
"""
from __future__ import annotations

import sys
import uuid
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from cloud.db import connect, fetchone  # noqa: E402
from cloud.dashboard.service import build_dashboard  # noqa: E402

_failures: list[str] = []


def check(label: str, cond: bool, detail: str = "") -> None:
    mark = "PASS" if cond else "FAIL"
    print(f"[{mark}] {label}" + (f"  ({detail})" if detail and not cond else ""))
    if not cond:
        _failures.append(label)


def main() -> int:
    suffix = uuid.uuid4().hex[:8]
    conn = connect()
    today = date.today()
    trial_id = fetchone(conn, "SELECT id FROM plans WHERE code='trial'")["id"]
    pro_id = fetchone(conn, "SELECT id FROM plans WHERE code='pro'")["id"]

    # 基线快照：库里可能已有内部 dogfood 租户等既有数据，后续一律按「增量」断言，
    # 使本用例不依赖绝对计数、在任何基线下可重复（此前直接断言全局值，
    # 预置内部租户后会因 paid/付费 多 1 而误报）。
    base = build_dashboard(conn)
    base_stages = {s["stage"]: s["tenants"] for s in base["funnel"]}
    base_conv = base["conversion"]

    # 三个合成租户：
    #  a = 试用（有核销、有消耗、license 3 天后到期）
    #  b = 付费 pro（有消耗、额度接近耗尽）
    #  c = 静默（只有 40 天前的历史事件）
    t_a = str(uuid.uuid4())
    t_b = str(uuid.uuid4())
    t_c = str(uuid.uuid4())
    u_a = str(uuid.uuid4())
    u_b = str(uuid.uuid4())
    u_c = str(uuid.uuid4())
    try:
        for uid, tid, name in ((u_a, t_a, f"dash-a-{suffix}"),
                               (u_b, t_b, f"dash-b-{suffix}"),
                               (u_c, t_c, f"dash-c-{suffix}")):
            conn.execute("INSERT INTO users(id, email, name) VALUES (%s,%s,%s)",
                         (uid, f"{name}@example.com", name))
            # owner_user_id NOT NULL：合成租户须挂一个客户账号
            conn.execute(
                "INSERT INTO tenants(id, name, slug, owner_user_id) VALUES (%s,%s,%s,%s)",
                (tid, name, name, uid),
            )
        # 订阅：a=trial 有效，b=pro 有效，c 无
        conn.execute(
            """INSERT INTO subscriptions(tenant_id, plan_id, status, period_start, period_end)
               VALUES (%s,%s,'active', now(), now()+interval '30 days')""",
            (t_a, trial_id),
        )
        conn.execute(
            """INSERT INTO subscriptions(tenant_id, plan_id, status, period_start, period_end)
               VALUES (%s,%s,'active', now(), now()+interval '30 days')""",
            (t_b, pro_id),
        )
        # licenses：a 到期 +3 天（无付费订阅 → 应进到期预警）
        conn.execute(
            """INSERT INTO licenses(tenant_id, plan_id, domains, expires_at)
               VALUES (%s,%s,'["a.example.com"]', now()+interval '3 days')""",
            (t_a, trial_id),
        )
        conn.execute(
            """INSERT INTO licenses(tenant_id, plan_id, domains, expires_at)
               VALUES (%s,%s,'["b.example.com"]', now()+interval '30 days')""",
            (t_b, pro_id),
        )
        # daily_metrics：a/b 今日事件，c 仅 40 天前
        rows = [
            (t_a, today - timedelta(days=1), "account.created", 1),
            (t_b, today - timedelta(days=1), "account.created", 1),
            (t_a, today - timedelta(days=1), "invitation.redeemed", 1),
            (t_a, today - timedelta(days=1), "serp.call", 5),
            (t_b, today - timedelta(days=1), "serp.call", 9),
            (t_a, today - timedelta(days=1), "pipeline.done", 1),
            (t_b, today - timedelta(days=3), "gsc.query", 4),
            (t_a, today - timedelta(days=4), "quality.task.failed", 2),
            (t_c, today - timedelta(days=40), "serp.call", 1),
        ]
        for row in rows:
            conn.execute(
                "INSERT INTO daily_metrics(tenant_id, day, metric, value) VALUES (%s,%s,%s,%s)",
                row,
            )
        # quota_daily：a 少量消耗；b 近 7 天日均 ≥ 2700（pro serp.call 限额 3000 的 90%）
        conn.execute(
            "INSERT INTO quota_daily(tenant_id, day, metric, used) VALUES (%s,%s,'serp.call',5)",
            (t_a, today - timedelta(days=1)),
        )
        for k in range(1, 8):
            conn.execute(
                "INSERT INTO quota_daily(tenant_id, day, metric, used) VALUES (%s,%s,'serp.call',%s)",
                (t_b, today - timedelta(days=k), 2800),
            )
        conn.commit()

        data = build_dashboard(conn)
        check("窗口 30 天", data["window"]["days"] == 30, str(data["window"]))
        check("聚合新鲜度非空", bool(data["freshness"]))

        stages = {s["stage"]: s["tenants"] for s in data["funnel"]}
        check("漏斗：注册账户 +2",
              stages.get("账户创建") == (base_stages.get("账户创建") or 0) + 2, str(stages))
        check("漏斗：邀请码核销 +1",
              stages.get("邀请码核销") == (base_stages.get("邀请码核销") or 0) + 1, str(stages))
        check("漏斗：首次运行 +2（有消耗事件）",
              stages.get("首次运行") == (base_stages.get("首次运行") or 0) + 2, str(stages))
        check("漏斗：付费 +1",
              stages.get("付费") == (base_stages.get("付费") or 0) + 1, str(stages))
        check("漏斗：访问未采集", stages.get("访问") is None)

        conv = data["conversion"]
        exp_trial = base_conv["trial_tenants"] + 1
        exp_paid = base_conv["paid_tenants"] + 1
        check("转化：trial +1 / paid +1",
              conv["trial_tenants"] == exp_trial and conv["paid_tenants"] == exp_paid,
              str(conv))
        exp_rate = round(exp_paid / (exp_trial + exp_paid), 4)
        check("转化：rate 同步变化", conv["rate"] == exp_rate, str(conv))

        # c 的事件在 40 天前（聚合窗口外），故活跃只比基线多 a/b
        check("MAU 30 天活跃 +2",
              data["mau"]["d30"]["active_tenants"] == base["mau"]["d30"]["active_tenants"] + 2,
              str(data["mau"]))
        check("MAU 7 天活跃 +2",
              data["mau"]["d7"]["active_tenants"] == base["mau"]["d7"]["active_tenants"] + 2,
              str(data["mau"]))

        top = data["quota_top"]
        check("额度 TOP 第一名=b used=19600",
              bool(top) and top[0]["name"].startswith("dash-b-") and top[0]["used"] == 19600
              and top[0]["plan"] == "pro", str(top[:1]))
        check("额度 TOP 含 a(trial)", any(r["plan"] == "trial" for r in top), str(top))

        ch = data["churn"]
        check("到期预警含 a", any(r["name"].startswith("dash-a-") for r in ch["expiring_licenses"]),
              str(ch["expiring_licenses"]))
        check("静默租户含 c", any(r["name"].startswith("dash-c-") for r in ch["silent_tenants"]),
              str(ch["silent_tenants"]))
        check("额度耗尽含 b", any(r["name"].startswith("dash-b-") for r in ch["exhausted_tenants"]),
              str(ch["exhausted_tenants"]))

        check("GSC 30 天调用=4", data["gsc"]["calls_30d"] == 4, str(data["gsc"]["calls_30d"]))
        check("质量异常=2", data["quality"]["events_30d"] == 2, str(data["quality"]))
        check("指标目录含 account.created", "account.created" in data["catalog"])
    finally:
        conn.rollback()
        for tid in (t_a, t_b, t_c):
            conn.execute("DELETE FROM daily_metrics WHERE tenant_id=%s", (tid,))
            conn.execute("DELETE FROM quota_daily WHERE tenant_id=%s", (tid,))
            conn.execute("DELETE FROM licenses WHERE tenant_id=%s", (tid,))
            conn.execute("DELETE FROM subscriptions WHERE tenant_id=%s", (tid,))
            conn.execute("DELETE FROM tenants WHERE id=%s", (tid,))
        for uid in (u_a, u_b, u_c):
            conn.execute("DELETE FROM users WHERE id=%s", (uid,))
        conn.commit()
        conn.close()

    print(f"\n{'全部通过' if not _failures else '失败 ' + str(len(_failures)) + ' 项: ' + ', '.join(_failures)}")
    return 0 if not _failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
