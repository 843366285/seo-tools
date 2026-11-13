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

_KEY_ERROR = (
    "没有可用的 SERP API Key。请任选一种："
    "① 设置环境变量 SERPER_API_KEY 或 SERPBASE_API_KEY；"
    "② 在 fitfeverwear-seo-tool/config.json 选 serp_provider 并填对应 Key"
)


def _provider_key():
    """读出当前启用的 SERP 数据源与对应的 API Key。

    返回 (provider, name, api_key)；环境变量优先于 config.json。
    """
    try:
        cfg = json.loads((core.BASE_DIR / "config.json").read_text(encoding="utf-8"))
    except OSError:
        return "", "", ""
    resolved = core.resolve_serp_config(cfg)
    env_map = {"serper": "SERPER_API_KEY", "serpbase": "SERPBASE_API_KEY"}
    env_key = os.environ.get(env_map[resolved["provider"]], "").strip()
    key = env_key or resolved["api_key"]
    return resolved["provider"], resolved["name"], key


@mcp.tool()
def serper_dorks(seed: str, mode: str = "standard", competitor: str = "") -> dict:
    """把种子关键词展开成 Google 检索式（dorks）。不调用 API、不消耗额度。

    mode:
      plain    —— 仅原词（1 次调用）
      standard —— 标题 + URL + Reddit/Quora（5 次调用）
      deep     —— 追加 how to / best / vs + related:竞品（9 次调用，需竞品域名）
    """
    queries = core.build_dork_queries(seed, mode=mode, competitor=competitor)
    return {
        "seed": seed,
        "mode": mode,
        "cost": len(queries),
        "detail": [
            {"channel": core.describe_query(q), "query": q} for q in queries
        ],
    }


@mcp.tool()
def serper_search(query: str, gl: str = "us", hl: str = "en", num: int = 20) -> dict:
    """查一次 Google SERP，返回自然结果 + People Also Ask。消耗 1 次搜索调用。"""
    provider, provider_name, key = _provider_key()
    if not key:
        raise ValueError(_KEY_ERROR)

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
    queries: str = "",
    gl: str = "us",
    hl: str = "en",
    output: str = "",
) -> dict:
    """按检索式批量采集 SERP，返回全部结果（可选写入 Excel）。

    给 seed 就按 mode 自动展开检索式；给 queries（每行一条）则用自定义检索式。
    一条检索式 = 一次搜索调用，跑之前先看 cost。
    """
    provider, provider_name, key = _provider_key()
    if not key:
        raise ValueError(_KEY_ERROR)

    custom = [q.strip() for q in queries.splitlines() if q.strip()]
    if custom:
        plan = custom
    elif seed:
        plan = core.build_dork_queries(seed, mode=mode, competitor=competitor)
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
            {"channel": core.describe_query(q), "query": q} for q in plan
        ],
        "results": df.to_dict("records"),
    }


if __name__ == "__main__":
    mcp.run(transport="stdio")
