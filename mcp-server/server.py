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
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import core  # noqa: E402
import ai_suggest  # noqa: E402
import reddit_growth  # noqa: E402

from mcp.server.fastmcp import FastMCP  # noqa: E402

mcp = FastMCP("fitfeverwear-serper")


def _licensed(fn):
    """工具入口许可校验（总后台 §9.8）。

    license_mode=off（默认）直接放行，零感知；cloud 模式无有效许可时抛
    LicenseRequired，拒绝本次调用（只读查看类工具不套此装饰器）。
    不改变函数签名：functools.wraps 保留原签名供 FastMCP 生成 schema。
    """
    import functools

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        core.ensure_license()
        return fn(*args, **kwargs)

    return wrapper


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


def _load_cfg():
    """读 config.json（工具类共用；缺失/损坏明确报错）。"""
    try:
        return json.loads((core.BASE_DIR / "config.json").read_text(encoding="utf-8"))
    except OSError as e:
        raise ValueError(f"读取 config.json 失败: {e}") from e
    except json.JSONDecodeError as e:
        raise ValueError(f"config.json 不是合法 JSON: {e}") from e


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
@_licensed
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
@_licensed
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


@mcp.tool()
@_licensed
def tech_check_page(
    url: str,
    strategy: str = "mobile",
    with_psi: bool = False,
    check_links: bool = True,
) -> dict:
    """单页技术检查：PSI/CWV、JSON-LD、死链、站点探针（占位图/混合内容）、Product schema。

    with_psi=True 才调 PageSpeed Insights（消耗 Google API Key 额度）；
    代理连不上时自动回落直连。
    """
    cfg = _load_cfg()
    kw = {
        "psi_api_key": ((cfg.get("psi_api_key", "").strip() or None)
                        if with_psi else None),
        "sa_credentials": ((cfg.get("gcp_sa_credentials") or None)
                            if with_psi else None),
        "proxies": core.proxy_from_config(cfg),
        "strategy": strategy,
        "check_links": check_links,
    }
    r = core.tech_check(url, **kw)
    errs = r.get("errors") or []
    if any("页面抓取失败" in e for e in errs):
        direct = core.tech_check(url, proxies=None, **kw)
        d_errs = direct.get("errors") or []
        if not any("页面抓取失败" in e for e in d_errs):
            merged = [e for e in d_errs if "页面抓取失败" not in e]
            merged += [e for e in errs if "页面抓取失败" not in e]
            seen, uniq = set(), []
            for e in merged:
                if e not in seen:
                    seen.add(e)
                    uniq.append(e)
            uniq.append("代理不可用，已回落直连")
            direct["errors"] = uniq
            r = direct
    if r.get("psi"):
        # audits 体积大且对 agent 无用，只留分数
        r["psi"] = {k: v for k, v in r["psi"].items() if k != "audits"}
    return r


@mcp.tool()
@_licensed
def wc_product_audit(
    status: str = "any",
    brand: str = "",
    limit: int = 0,
) -> dict:
    """WooCommerce 产品审计：slug/描述/主图/属性/尺码/品牌问题 + 重复 slug。

    需要 config.json 填 wc_consumer_key / wc_consumer_secret。
    status: any / publish / draft；brand 按名称包含过滤；limit>0 截断数量。
    """
    cfg = _load_cfg()
    try:
        products = core.wc_list_products(
            cfg, proxies=core.proxy_from_config(cfg), status=status)
    except core.WCCredentialError as e:
        raise ValueError(str(e)) from e
    if brand:
        products = [p for p in products
                    if brand.lower() in (p.get("name") or "").lower()]
    if limit > 0:
        products = products[:limit]
    out = core.wc_audit_products(products, brand_allow=cfg.get("wc_brand"))
    out["status"] = status
    return out


@mcp.tool()
@_licensed
def gsc_page_funnel(days: int = 28, site_url: str = "") -> dict:
    """页面级漏斗（Google Search Console）：每页曝光/点击/CTR/排名 + Top 查询。

    只读。days 为回看天数（GSC 有约 2–3 天数据延迟）；结果另存
    data/gsc_page_funnel.xlsx。依赖 config.json 的 gsc_site_url /
    gsc_credentials_path，本机访问 Google 需代理（config.proxy）。
    """
    cfg = _load_cfg()
    site = (site_url or cfg.get("gsc_site_url") or "sc-domain:fitfeverwear.com").strip()
    cred = cfg.get("gsc_credentials_path", "gsc_credentials.json")
    if not core.gsc_creds_available(cred):
        raise ValueError("缺少 GSC 凭据（OAuth token 或服务账号文件均不存在）")
    rows = core.get_page_funnel(
        site, cred, core.proxy_from_config(cfg), days=int(days)
    )
    if not rows:
        return {
            "ok": True, "count": 0, "rows": [], "file": "",
            "note": "该窗口无页面级数据；可加大 days 或确认站点是否已有展示。",
        }
    out = core.save_page_funnel(rows, days=int(days))
    return {"ok": True, "count": len(rows), "rows": rows[:50],
            "total_rows": len(rows), "file": str(out)}


@mcp.tool()
@_licensed
def gsc_check_index(url: str, site_url: str = "") -> dict:
    """查一个 URL 在 Google 的收录状态（URL Inspection）。只读、单次调用。"""
    cfg = _load_cfg()
    site = (site_url or cfg.get("gsc_site_url") or "sc-domain:fitfeverwear.com").strip()
    cred = cfg.get("gsc_credentials_path", "gsc_credentials.json")
    if not core.gsc_creds_available(cred):
        raise ValueError("缺少 GSC 凭据（OAuth token 或服务账号文件均不存在）")
    try:
        return core.check_index(url, site, cred, proxies=core.proxy_from_config(cfg))
    except Exception as e:
        raise ValueError(core.friendly_error(e))


@mcp.tool()
@_licensed
def site_baseline(limit: int = 10) -> dict:
    """对 data/published_urls.txt 里的页面批量跑确定性技术体检（不含 PSI）。

    只读。limit>0 时只查前 N 条（全量 30+ 页约需 1–2 分钟）。
    结果存 data/site_baseline_mcp.json。用途：改动前后对比快照。
    """
    urls_path = core.BASE_DIR / "data" / "published_urls.txt"
    if not urls_path.exists():
        raise ValueError("没有 data/published_urls.txt")
    urls = [
        line.strip() for line in urls_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if limit > 0:
        urls = urls[:limit]
    cfg = _load_cfg()
    proxies = core.proxy_from_config(cfg)
    rows = []
    for u in urls:
        try:
            r = core.tech_check(u, psi_api_key=None, proxies=proxies, check_links=False)
            issues = r.get("html_issues") or {}
            fetch_failed = any("页面抓取失败" in e for e in (r.get("errors") or []))
            rows.append({
                "url": u,
                "schema_types": list((r.get("schema") or {}).get("types") or []),
                "has_description": bool(((r.get("meta") or {}).get("description"))),
                "placeholder_images": len(issues.get("placeholder_images") or []),
                "mixed_content": len(issues.get("mixed_content") or []),
                "broken_links": len(r.get("broken_links") or []),
                "p0_count": (len(issues.get("placeholder_images") or [])
                             + len(issues.get("mixed_content") or [])
                             + len(r.get("broken_links") or [])
                             + (1 if fetch_failed else 0)),
            })
        except Exception as e:
            rows.append({"url": u, "p0_count": 1, "error": core.friendly_error(e)})
    out = core.BASE_DIR / "data" / "site_baseline_mcp.json"
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "total": len(rows),
        "p0": sum(x["p0_count"] for x in rows),
        "no_desc": sum(1 for x in rows if not x["has_description"]),
        "file": str(out),
        "sample": rows[:5],
    }


def _find_serp_raw(data_dir, seed):
    """按 seed 找 SERP 原始表（取最新一份）。"""
    safe = "".join(c if c.isalnum() else "_" for c in (seed or "")).strip("_")
    if not safe:
        return None
    hits = sorted(data_dir.glob(f"**/serp_raw_{safe}.xlsx"))
    return hits[-1] if hits else None


def _score_one(target, seed_label, out_name):
    """单张评分：SERP 原始表 → 评分表 xlsx，返回摘要 dict。"""
    safe = "".join(c if c.isalnum() else "_" for c in (seed_label or target.stem)).strip("_")
    out = core.BASE_DIR / "data" / "pipeline" / f"{out_name}_{safe}_mcp.xlsx"
    core.score_topics(str(target), str(out))
    import pandas as pd
    df = pd.read_excel(out)
    return {"input": str(target), "output": str(out), "topics": len(df),
            "columns": [str(c) for c in df.columns]}


@mcp.tool()
@_licensed
def topics_score(seed: str = "", input_file: str = "", seeds_file: str = "") -> dict:
    """本地选题评分（8 维打分表）：SERP 原始表 → 带公式的评分表 xlsx。

    seed 给定时找 data/**/serp_raw_<seed>.xlsx；否则用最新的 serp_raw_*.xlsx。
    seeds_file 给定时批量处理（JSON 数组或 {"seeds":[...]}，元素含 seed 字段），
    与 CLI `--seeds-file` 同源口径。输出到 data/pipeline/topics_scored_<seed>_mcp.xlsx
    （不动流水线产物）。
    """
    data_dir = core.BASE_DIR / "data"
    if seeds_file:
        sp = Path(seeds_file)
        if not sp.is_absolute():
            sp = core.BASE_DIR / sp
        if not sp.exists():
            raise ValueError(f"找不到 seeds 文件：{seeds_file}")
        payload = json.loads(sp.read_text(encoding="utf-8"))
        entries = payload.get("seeds", []) if isinstance(payload, dict) else payload
        if not isinstance(entries, list) or not entries:
            raise ValueError("seeds 文件为空或格式不对（应为数组或 {'seeds':[...]}）")
        outputs, missing = [], []
        for item in entries:
            s = (item.get("seed") if isinstance(item, dict) else str(item) or "").strip()
            t = _find_serp_raw(data_dir, s)
            if not t:
                missing.append(s)
                continue
            outputs.append(_score_one(t, s, "topics_scored"))
        return {"ok": True, "outputs": outputs, "total_topics": sum(o["topics"] for o in outputs),
                "missing_seeds": missing}

    target = None
    if input_file:
        target = Path(input_file)
    elif seed:
        target = _find_serp_raw(data_dir, seed)
    else:
        hits = sorted(data_dir.glob("**/serp_raw_*.xlsx"),
                      key=lambda p: p.stat().st_mtime, reverse=True)
        target = hits[0] if hits else None
    if not target or not target.exists():
        raise ValueError("找不到 SERP 原始表：先用 serper_collect 采集，或指定 input_file")
    return _score_one(target, seed, "topics_scored")


@mcp.tool()
@_licensed
def wp_publish_draft(title: str, content_md: str, status: str = "draft",
                     category_id: int = 0) -> dict:
    """把文章发到 WordPress（默认 draft 草稿）。

    ⚠ AI 生成内容必须人工核查后再转 publish：本工具不校验事实与红线，
    调用方应明确指示「先建草稿、人工审阅后再公开」。status 传 "publish"
    会直接公开，谨慎使用。发布成功后自动登记 published_urls.txt 并回写
    评分表「已发布URL」列。需要 config.json 的 wp_url / wp_user / wp_app_password。
    """
    cfg = _load_cfg()
    for k in ("wp_url", "wp_user", "wp_app_password"):
        if not str(cfg.get(k) or "").strip():
            raise ValueError(f"config.json 缺少 {k}")
    result = core.publish_article(
        title, content_md,
        cfg["wp_url"], cfg["wp_user"], cfg["wp_app_password"],
        status=status or "draft",
        category_id=(int(category_id) if category_id else None),
    )
    # 正式发布后 best-effort 通知 GSC（探测 + 提交 sitemap），加速新页面被发现
    sitemap = None
    if (status or "").lower() == "publish":
        try:
            sitemap = core.submit_site_sitemap_to_gsc(
                cfg.get("gsc_site_url", ""),
                str(core.BASE_DIR / cfg.get("gsc_credentials_path", "gsc_credentials.json")),
                wp_url=cfg.get("wp_url", ""),
                proxies=core.proxy_from_config(cfg),
            )
        except Exception as e:
            sitemap = {"status": "error", "reason": str(e)}
    return {
        "id": result.get("id"),
        "link": result.get("link"),
        "status": result.get("status"),
        "title": result.get("title", {}).get("rendered") if isinstance(result.get("title"), dict) else result.get("title"),
        "sitemap": sitemap,
    }


@mcp.tool()
@_licensed
def ai_alt_suggest(limit: int = 0, all_weak: bool = False) -> dict:
    """扫描 WooCommerce 产品图 alt，AI 起草英文替代文本（只出建议，不写回）。

    默认只补「缺失」；all_weak=True 时连过短/文件名式/泛词 alt 一起改。
    结果存草稿 data/ai_suggest/alt_*.json，需人工核对后由桌面/Web 端执行写回。
    需要 config.json 的 wc_consumer_key/secret 与 ai_provider 的 API Key。
    """
    cfg = _load_cfg()
    payload = ai_suggest.run_alt(
        cfg, only_missing=not all_weak, limit=int(limit),
        proxies=core.proxy_from_config(cfg))
    path = ai_suggest.save_draft("alt", payload)
    return {
        "draft": str(path),
        "stats": payload["stats"],
        "items": payload["items"][:15],
        "errors": payload["errors"][:5],
        "note": "仅为建议稿；写回媒体库 alt 请人工核对后通过桌面端或 "
                "scripts/14_ai_suggest.py alt --apply 执行。",
    }


@mcp.tool()
@_licensed
def ai_meta_suggest(types: str = "post,page,product", limit: int = 0,
                    no_html: bool = False) -> dict:
    """扫描 WordPress 条目的 Rank Math description，AI 起草 ≤155 字符描述（只出建议）。

    types 逗号分隔：post,page,product。现有 description 取线上渲染值（Google 实际看到的），
    所以默认会逐页抓 HTML；no_html=True 只看 REST 元数据（更快但可能漏判）。
    结果存草稿 data/ai_suggest/meta_*.json。
    """
    cfg = _load_cfg()
    tlist = tuple(t.strip() for t in types.split(",") if t.strip())
    payload = ai_suggest.run_meta(
        cfg, types=tlist, limit=int(limit), check_html=not no_html,
        proxies=core.proxy_from_config(cfg))
    path = ai_suggest.save_draft("meta", payload)
    return {
        "draft": str(path),
        "stats": payload["stats"],
        "items": payload["items"][:15],
        "errors": payload["errors"][:5],
        "note": "仅为建议稿；写回走 Rank Math 专用端点，需人工核对后执行 --apply。",
    }


@mcp.tool()
@_licensed
def ai_content_inventory(urls_file: str = "data/published_urls.txt",
                         limit: int = 0) -> dict:
    """已发布页内容盘点（只读）：标题/H1/描述/字数/Schema + GSC 漏斗 + AI 主题聚类。

    输出主题簇与合并候选，供判断哪些老页面该重写/合并/删除。无写回动作。
    """
    cfg = _load_cfg()
    p = Path(urls_file)
    if not p.is_absolute():
        p = core.BASE_DIR / p
    urls = [l.strip() for l in p.read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.strip().startswith("#")]
    payload = ai_suggest.run_inventory(
        cfg, urls, limit=int(limit), proxies=core.proxy_from_config(cfg))
    path = ai_suggest.save_draft("inventory", payload)
    return {
        "draft": str(path),
        "stats": payload["stats"],
        "clusters": payload["clusters"][:20],
        "merge_candidates": payload["merge_candidates"][:10],
        "heuristic_dupes": payload["heuristic_dupes"][:10],
        "errors": payload["errors"][:5],
    }


@mcp.tool()
@_licensed
def reddit_prospects(limit: int = 20, queries: str = "",
                     playbook: bool = False, subreddits: str = "",
                     max_age_days: int = 0) -> dict:
    """⑰ Reddit 截流候选：按内置/自定义检索式采集 Reddit 公开帖并按优先级排序。

    queries 逗号或换行分隔的自定义检索式；留空用内置清单（站点 SOP 的 4 条 + 品牌词变体）。
    playbook=True 改用版面手册定向检索式（截图①）；subreddits 可只跑指定版面。
    max_age_days>0 只保留最近 N 天内发布/仍可回复的帖。
    只读采集（消耗 SERP 额度）；结果存 data/reddit/prospects_*.json。
    """
    cfg = _load_cfg()
    qlist = [q.strip() for q in re.split(r"[,，\\n]", queries) if q.strip()] or None
    subs = [s.strip() for s in subreddits.split(",") if s.strip()]
    if (playbook or subs) and not qlist:
        qlist = reddit_growth.playbook_queries(subs or None)
    payload = reddit_growth.run_prospects(
        cfg, queries=qlist, limit=int(limit), max_age_days=int(max_age_days),
        proxies=core.proxy_from_config(cfg))
    path = reddit_growth.save_json("prospects", payload)
    return {
        "draft": str(path),
        "stats": payload["stats"],
        "items": [{
            "rank": it.get("rank"), "title": (it.get("title") or "")[:120],
            "url": it.get("url"), "subreddit": it.get("subreddit"),
            "points": it.get("points"), "comments": it.get("comments"),
            "age_hint": it.get("age_hint"), "score": it.get("score"),
            "playbook": bool(reddit_growth.playbook_for(it.get("subreddit"))),
        } for it in payload["items"][:20]],
        "errors": payload["errors"][:5],
        "note": "仅公开帖清单；回复/发布均为草稿，人工核查后再操作。",
    }


@mcp.tool()
@_licensed
def reddit_title_suggest(url: str = "", urls_file: str = "data/published_urls.txt",
                         limit: int = 3) -> dict:
    """⑰ AI 把已发布页 SEO 标题改写成 Reddit 原生讨论体标题 + 摘要（只出草稿）。

    url 优先；否则读 urls_file（默认已发布 URL 清单）。需要 config.json 的 AI API Key。
    结果存 data/reddit/reddit_titles_*.json，不写回任何站点。
    """
    cfg = _load_cfg()
    if url:
        urls = [url]
    else:
        p = Path(urls_file)
        if not p.is_absolute():
            p = core.BASE_DIR / p
        urls = [l.strip() for l in p.read_text(encoding="utf-8").splitlines()
                if l.strip() and not l.strip().startswith("#")]
    payload = reddit_growth.run_title_rewrites(
        cfg, urls, limit=int(limit),
        proxies=core.proxy_from_config(cfg))
    path = reddit_growth.save_json("reddit_titles", payload)
    return {
        "draft": str(path),
        "stats": payload["stats"],
        "items": payload["items"][:10],
        "errors": payload["errors"][:5],
        "note": "仅为建议稿；用于人工复制到 Reddit 个人页/相关版面。",
    }


@mcp.tool()
@_licensed
def reddit_spider_checklist(redo: bool = False,
                            urls_file: str = "data/published_urls.txt") -> dict:
    """⑰ 引蜘蛛闭环（截图④）：扫台账「已发」的 Reddit 帖，生成三件套清单。

    ① 站内文章内链/Reddit Embed ② GSC 请求收录 URL（人工提交）③ X/Pinterest 同步文案。
    备注含 [spider-done] 的行默认跳过；结果存 data/reddit/spider_checklist_*.json。
    """
    payload = reddit_growth.build_spider_checklist(urls_file=urls_file, redo=redo)
    path = reddit_growth.save_json("spider_checklist", payload)
    return {
        "draft": str(path),
        "stats": payload["stats"],
        "items": [{
            "topic": it["topic"][:90],
            "reddit_post": it["reddit_post"],
            "matched_article": it["matched_article"],
            "wp_embed_block": it["actions"]["wp_embed_block"],
            "gsc_urls": it["actions"]["gsc_request_indexing"]["urls"],
            "x_copy": [c for c in it["actions"]["x_copy"] if c],
            "pinterest": it["actions"]["pinterest"],
        } for it in payload["items"][:10]],
        "note": "全部为草稿/清单：人工执行并核查；GSC 收录走人工流程。",
    }


@mcp.tool()
def fb_group_roster() -> dict:
    """⑰ Facebook 群组名录（截图②）：群名/人群/打法/推广日。只读。"""
    data = reddit_growth.load_fb_groups()
    return {"updated_at": data.get("updated_at", ""), "source": data.get("source", ""),
            "groups": data.get("groups") or []}


@mcp.tool()
@_licensed
def fb_group_draft(group: str, source: str) -> dict:
    """⑰ 生成一篇 Facebook 群组帖草稿（80-200 词，正文不带链接）。

    group 见 fb_group_roster；source = 文章 URL / 本地 md / 一句主题。
    需要 config.json 的 AI API Key；结果存 data/reddit/fb_group_draft_*.json，不写回站点。
    """
    cfg = _load_cfg()
    draft = reddit_growth.fb_group_draft(
        cfg, group, source, proxies=core.proxy_from_config(cfg))
    path = reddit_growth.save_json("fb_group_draft", draft)
    return {
        "draft": str(path),
        "group": draft["group"],
        "promo_day": draft.get("promo_day", ""),
        "post_body": draft["post_body"],
        "first_comment": draft.get("first_comment", ""),
        "lint": draft["lint"],
        "note": draft["note"],
    }


if __name__ == "__main__":
    mcp.run(transport="stdio")
