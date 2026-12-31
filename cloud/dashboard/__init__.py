"""运营看板（清单 §7.1）只读查询层。

口径约束（工单 §7）：**只读聚合表与小表，永不扫原始大表**——
消耗/效果数字一律来自 ``daily_metrics`` / ``quota_daily``（按天聚合），
仅漏斗与流失判定需要小表（tenants / licenses / subscriptions），
绝不对 ``events`` 分区大表做范围扫描。
"""
from .service import build_dashboard, metric_catalog  # noqa: F401
