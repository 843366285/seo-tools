"""指标目录（events.metric → 类别 / 展示名）。

用途：
- ``daily_metrics`` 只按 ``metric`` 聚合成数值、**丢失了 category**，
  看板需要这份映射还原「生命周期 / 消耗 / 产出 / 效果 / 质量」五类语义；
- 新增 metric 时在此登记即可在看板出现，无需改 SQL。

五类对齐 schema v1 ``events.category`` CHECK（lifecycle/consumption/
production/outcome/quality）。``plans.quotas`` 的 key 即 consumption 类 metric。
"""
from __future__ import annotations

# metric -> (category, 中文标签)
CATALOG: dict[str, tuple[str, str]] = {
    # 生命周期
    "account.created": ("lifecycle", "账户创建"),
    "invitation.redeemed": ("lifecycle", "邀请码核销"),
    "subscription.started": ("lifecycle", "订阅开始"),
    "subscription.renewed": ("lifecycle", "订阅续费"),
    "subscription.canceled": ("lifecycle", "订阅取消"),
    # 消耗（与 plans.quotas 同名）
    "serp.call": ("consumption", "SERP 调用"),
    "ai.article": ("consumption", "AI 文章"),
    "psi.check": ("consumption", "PSI 检查"),
    "gsc.query": ("consumption", "GSC 查询"),
    # 产出
    "pipeline.done": ("production", "流水线完成"),
    "article.published": ("production", "文章发布"),
    # 效果（待客户端上报 outcome 事件后自动出现在 GSC 汇总）
    "gsc.impressions": ("outcome", "GSC 曝光"),
    "gsc.clicks": ("outcome", "GSC 点击"),
    # 质量健康（待客户端上报 quality 事件后自动出现在异常排行）
    "task.failed": ("quality", "任务失败"),
    "ingest.rejected": ("quality", "上报被拒"),
}


def category_of(metric: str) -> str:
    return CATALOG.get(metric, ("consumption", metric))[0]


def label_of(metric: str) -> str:
    return CATALOG.get(metric, ("consumption", metric))[1]


def by_category(*cats: str) -> list[str]:
    """按类别取 metric 列表（SQL 过滤用）。"""
    want = set(cats)
    return [m for m, (c, _) in CATALOG.items() if c in want]
