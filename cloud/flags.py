"""P0-6 sys_flags 读取层（功能开关集中管理）。

默认值即代码内兜底：sys_flags 缺行时用 defaults，不阻塞启动。
进程内 TTL 缓存（默认 60s），后台改开关最多 1 分钟生效。
"""
from __future__ import annotations

import time
from typing import Any

DEFAULTS: dict[str, Any] = {
    "billing.provider": "off",        # off | paddle | stripe；off=纯手动模式
    "signup.enabled": False,
    "grace.days": 7,
    "telemetry.retention_days": 180,
    "quota.warn_ratio": 0.8,          # 当日用量达 limit 的 80% 触发 quota.warning 事件
    "dunning.retry_days": "1,3,7",    # Dunning 重试节奏（天），仅供报告/通知编排
    "dunning.remind_days_before": 3,  # 到期前 N 天提醒
    "billing.webhook.require_signature": True,  # 验签开关；置 false 仅限沙盒联调
    # §6.6 白标：平台默认品牌（私有部署/Agency 可通过 sys_flags 覆盖，
    # tenant_branding 再做租户级覆盖）
    "brand.name": "FitFeverwear Cloud",
    "brand.tagline": "SEO 内容自动化控制台",
    "brand.logo_url": "",
    "brand.primary_color": "#0f766e",
    "brand.home_url": "",
    "brand.signup_headline": "",
}

_CACHE_TTL = 60.0
_cache: dict[str, Any] = {"ts": 0.0, "data": {}}


def _fetch_all(conn) -> dict[str, Any]:
    rows = conn.execute("SELECT key, value FROM sys_flags").fetchall()
    return {k: v for k, v in rows}


def get_flags(conn, *, force: bool = False) -> dict[str, Any]:
    """一次性取全部开关（带 TTL 缓存）。"""
    now = time.monotonic()
    if force or now - _cache["ts"] > _CACHE_TTL:
        _cache["data"] = _fetch_all(conn)
        _cache["ts"] = now
    return _cache["data"]


def get_flag(conn, key: str, default: Any = None) -> Any:
    return get_flags(conn).get(key, DEFAULTS.get(key, default))


def billing_provider(conn) -> str | None:
    """在线计费服务商；'off'/None 表示纯手动模式（DoD 8）。"""
    v = str(get_flag(conn, "billing.provider", "off")).lower()
    return None if v in ("off", "none", "") else v
