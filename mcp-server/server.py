#!/usr/bin/env python3
"""fitfeverwear Serper MCP Server

把 ① 数据采集的能力暴露成 MCP 工具，供 Claude Code / Codex CLI 等 agent 调用。
检索式展开与 SERP 采集逻辑直接复用 core.py，与桌面工具保持同一套行为。

启动（stdio）：
    python mcp-server/server.py

API Key 来源（按顺序）：
    1. 环境变量 SERPER_API_KEY / SERPBASE_API_KEY
    2. ../config.json 的 serp_provider + 对应的 serper_api_key / serpbase_api_key
       （和桌面工具共用，不用重复填）
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import core  # noqa: E402

from mcp.server.fastmcp import FastMCP  # noqa: E402

mcp = FastMCP("fitfeverwear-serper")

_ENV_MAP = {"serper": "SERPER_API_KEY", "serpbase": "SERPBASE_API_KEY"}


def _provider_key(provider=None):
    """读出 SERP 数据源与对应的 API Key。

    provider 显式指定时优先；不传则按 config.json 的 serp_provider 走。
    同一数据源的 Key：环境变量优先于 config.json。
    返回 (provider, name, api_key)。
    """
    try:
        cfg = json.loads((core.BASE_DIR / "config.json").read_text(encoding="utf-8"))
    except OSError:
        cfg = {}

    chosen = (provider or core.resolve_serp_config(cfg)["provider"]
              or core.DEFAULT_SERP_PROVIDER).lower()
    if chosen not in core.SERP_PROVIDERS:
        raise ValueError(
            f"未知的 SERP 数据源: {chosen}（可选: {', '.join(core.SERP_PROVIDERS)}）"
        )

    key_field = "serpbase_api_key" if chosen == "serpbase" else "serper_api_key"
    env_key = os.environ.get(_ENV_MAP[chosen], "").strip()
    key = env_key or (cfg.get(key_field) or "").strip()
    return chosen, core.SERP_PROVIDERS[chosen], key


def _need_key(name):
    return (
        f"没有可用的 {name} API Key。请任选一种："
        f"① 设置环境变量 {_ENV_MAP['serper']} / {_ENV_MAP['serpbase']}；"
        f"② 在 config.json 填对应的 serper_api_key / serpbase_api_key"
    )


@mcp.tool()
def serper_dorks(
    seed: str, mode: str = "standard", competitor: str = "", channels: str = ""
) -> dict:
    """把种子关键词展开成检索式（dorks）。不调用 API、不消耗额度。

    mode:
      plain    —— 仅原词（1 次调用）
      standard —— 标题 + URL + 各渠道讨论帖（5 次调用）
      deep     —— 追加 how to / best / vs + related:竞品（9 次调用，需竞品域名）

    channels: 逗号分隔，可选 google,facebook,reddit,quora；不传 = google,reddit,quora
    """
    chans = [c.strip() for c in channels.split(",") if c.strip()] or None
    queries = core.build_dork_queries(seed, mode=mode, competitor=competitor, channels=chans)
    return {
        "seed": seed,
        "mode": mode,
        "channels": chans or core.DEFAULT_CHANNELS,
        "cost": len(queries),
        "detail": [
            {
                "channel": core.describe_query(q),
                "platform": core.describe_platform(q),
                "query": q,
            }
            for q in queries
        ],
    }


@mcp.tool()
def serper_search(
    query: str,
    gl: str = "us",
    hl: str = "en",
    num: int = 20,
    provider: str = "",
) -> dict:
    """查一次 Google SERP，返回自然结果 + People Also Ask。消耗 1 次搜索调用。

    provider 可选：serpbase / serper；不传则按 config.json 的 serp_provider 走。
    """
    provider, provider_name, key = _provider_key(provider or None)
    if not key:
        raise ValueError(_need_key(provider_name))

    data = core.serp_search(query, key, gl=gl, hl=hl, num=num, provider=provider)
    return {
        "provider": provider,
        "provider_name": provider_name,
        "query": query,
        "cost": 1,
        "credits_left": data.get("credits"),
        "organic": [
            {
                "position": r.get("position"),
                "title": r.get("title", ""),
                "url": r.get("link", ""),
                "snippet": r.get("snippet", ""),
            }
            for r in data.get("organic", [])
        ],
        "paa": [
            {
                "question": p.get("question", ""),
                "snippet": p.get("snippet", ""),
                "url": p.get("link", ""),
            }
            for p in data.get("peopleAlsoAsk", [])
        ],
    }


@mcp.tool()
def serper_collect(
    seed: str = "",
    mode: str = "standard",
    competitor: str = "",
    channels: str = "",
    queries: str = "",
    gl: str = "us",
    hl: str = "en",
    output: str = "",
    provider: str = "",
) -> dict:
    """按检索式批量采集 SERP，返回全部结果（可选写入 Excel）。

    给 seed 就按 mode 自动展开检索式；给 queries（每行一条）则用自定义检索式。
    一条检索式 = 一次搜索调用，跑之前先看 cost。
    channels 可选：google,facebook,reddit,quora；不传 = google,reddit,quora。
    provider 可选：serpbase / serper；不传则按 config.json 的 serp_provider 走。
    """
    provider, provider_name, key = _provider_key(provider or None)
    if not key:
        raise ValueError(_need_key(provider_name))

    custom = [q.strip() for q in queries.splitlines() if q.strip()]
    if custom:
        plan = custom
    elif seed:
        chans = [c.strip() for c in channels.split(",") if c.strip()] or None
        plan = core.build_dork_queries(
            seed, mode=mode, competitor=competitor, channels=chans
        )
    else:
        raise ValueError("请给 seed 或 queries")

    df = core.serp_collect(plan, key, gl=gl, hl=hl, provider=provider)

    written = ""
    if output:
        out = Path(output)
        out.parent.mkdir(parents=True, exist_ok=True)
        df.to_excel(out, index=False)
        written = str(out)

    return {
        "provider": provider,
        "provider_name": provider_name,
        "queries": plan,
        "cost": len(plan),
        "rows": len(df),
        "file": written,
        "detail": [
            {
                "channel": core.describe_query(q),
                "platform": core.describe_platform(q),
                "query": q,
            }
            for q in plan
        ],
        "results": df.to_dict("records"),
    }


if __name__ == "__main__":
    mcp.run(transport="stdio")
