#!/usr/bin/env python3
"""SEO 流水线自动化脚本（定时任务用）

自动执行：
  ① SERP 采集（每个种子词 → Excel 原始数据）
  ② 选题评分（生成带公式的评分表，D–J 列留空待人工打分）
  ⑤ GSC 收录检查（对已发布 URL 列表逐个查询）

保留人工环节：
  ③ AI 生成文章初稿（需人工核查内容质量）
  ④ WordPress 发布（需人工核查后操作）

输出目录：data/pipeline/YYYY-MM-DD/
  ├── serp_raw_{seed}.xlsx      ① 采集结果
  ├── topics_scored_{seed}.xlsx ② 评分表
  ├── gsc_report.json           ⑤ 收录检查结果
  ├── pipeline_report.md        汇总报告
  └── pipeline.log              运行日志

用法：
  python scripts/run_pipeline.py                    # 跑全部种子词
  python scripts/run_pipeline.py --seed "custom gift boxes"  # 只跑指定种子词
  python scripts/run_pipeline.py --skip-serp        # 跳过采集，只跑评分 + GSC
  python scripts/run_pipeline.py --skip-gsc         # 跳过 GSC 检查

配置文件：
  config.json                                    # API Key 等（已有）
  data/pipeline_seeds.json                       # 种子词列表（本脚本读取）
  data/published_urls.txt                        # 已发布 URL 列表（每行一条）
"""
import argparse
import json
import sys
import time
import traceback
from datetime import datetime
from pathlib import Path

# 把项目根目录加进 sys.path，让 core 能被 import
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import core  # noqa: E402
import telemetry  # noqa: E402

import pandas as pd  # noqa: E402


# ---------------------------------------------------------------------------
# 配置与路径
# ---------------------------------------------------------------------------

def load_config():
    cfg_path = PROJECT_ROOT / "config.json"
    if not cfg_path.exists():
        sys.exit("缺少 config.json，请复制 config.example.json 并填写密钥")
    return json.loads(cfg_path.read_text(encoding="utf-8"))


def load_seeds(seeds_path=None):
    """读取种子词列表。

    data/pipeline_seeds.json 格式：
    [
      {"seed": "custom gift boxes", "mode": "standard", "gl": "us", "hl": "en"},
      {"seed": "swimwear manufacturer", "mode": "deep", "competitor": "competitor.com"}
    ]

    如果文件不存在，返回内置默认种子词。
    """
    seeds_path = (Path(seeds_path) if seeds_path
                 else PROJECT_ROOT / "data" / "pipeline_seeds.json")
    if seeds_path.exists():
        seeds = json.loads(seeds_path.read_text(encoding="utf-8"))
        if isinstance(seeds, list) and seeds:
            return seeds
    # 默认种子词
    return [{"seed": "custom gift boxes", "mode": "standard", "gl": "us", "hl": "en"}]


def load_published_urls():
    """读取已发布 URL 列表（每行一条，# 开头为注释）。"""
    urls_path = PROJECT_ROOT / "data" / "published_urls.txt"
    if not urls_path.exists():
        return []
    urls = []
    for line in urls_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            urls.append(line)
    return urls


# ---------------------------------------------------------------------------
# 流水线步骤
# ---------------------------------------------------------------------------

def run_baseline(urls, output_dir):
    """⓿ 基线：对已发布 URL 批量跑确定性技术检查（PSI 除外），存 site_baseline.json。

    目的：站点改动的效果需要可对比——每次运行都留一份当次快照，改前/改后各跑
    一次即可 diff；也是流水线里唯一不消耗 Serper/GSC 额度的站点级健康检查。
    """
    if not urls:
        return {"status": "skip", "reason": "没有已发布 URL（data/published_urls.txt 为空）"}

    cfg = load_config()
    proxies = core.proxy_from_config(cfg)
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    def check_one(url):
        try:
            r = core.tech_check(url, psi_api_key=None, proxies=proxies,
                                check_links=False)
        except Exception as e:
            return {"url": url, "p0_count": 1,
                    "errors": [core.friendly_error(e)]}
        issues = r.get("html_issues") or {}
        fetch_failed = any("页面抓取失败" in e for e in (r.get("errors") or []))
        ph = len(issues.get("placeholder_images") or [])
        mixed = len(issues.get("mixed_content") or [])
        broken = len(r.get("broken_links") or [])
        ps = r.get("product_schema")
        return {
            "url": url,
            "schema_types": list((r.get("schema") or {}).get("types") or []),
            "has_description": bool(((r.get("meta") or {}).get("description"))),
            "placeholder_images": ph,
            "mixed_content": mixed,
            "broken_links": broken,
            "product_schema_issues": (len(ps) if ps is not None else None),
            "p0_count": ph + mixed + broken + (1 if fetch_failed else 0),
            # 「本次未跑 PSI」是预期行为（基线不消耗额度），不算错误
            "errors": [e for e in (r.get("errors") or [])
                        if "本次未跑 PSI" not in e],
        }

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=5) as pool:
        rows = list(pool.map(check_one, urls))

    out_path = output_dir / "site_baseline.json"
    out_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2),
                        encoding="utf-8")
    return {
        "status": "ok",
        "total": len(rows),
        "p0": sum(x["p0_count"] for x in rows),
        "no_desc": sum(1 for x in rows if not x["has_description"]),
        "file": str(out_path.relative_to(PROJECT_ROOT)),
    }


def run_serp_collect(seed_cfg, output_dir, skip_done=False):
    """① SERP 采集：种子词 → 检索式 → Excel

    skip_done=True（--incremental-serp）时，已在 data/serp_seed_log.json
    登记完成的 seed 直接跳过，避免重复烧额度；重采需先删日志或不带该参数。
    """
    seed = seed_cfg["seed"]
    if skip_done and core.serp_seed_done(seed):
        return {"seed": seed, "status": "skip",
                "reason": "已采集过（增量模式）；强制重采请删 data/serp_seed_log.json 或不加 --incremental-serp"}
    mode = seed_cfg.get("mode", "standard")
    gl = seed_cfg.get("gl", "us")
    hl = seed_cfg.get("hl", "en")
    competitor = seed_cfg.get("competitor", "")
    channels = seed_cfg.get("channels") or None

    queries = core.build_dork_queries(
        seed, mode=mode, competitor=competitor, channels=channels
    )
    if not queries:
        return {"seed": seed, "status": "skip", "reason": "检索式为空"}

    cfg = load_config()
    serp = core.resolve_serp_config(cfg)
    if not serp["api_key"]:
        return {
            "seed": seed,
            "status": "error",
            "reason": f"config.json 缺少 {serp['key_field']}，请去对应平台注册",
        }

    rows = []
    for q in queries:
        platform = core.describe_platform(q)
        try:
            data = core.serp_search(
                q, serp["api_key"], gl=gl, hl=hl, provider=serp["provider"]
            )
        except Exception as e:
            print(f"  ⚠ 采集失败 [{q}]: {e}")
            continue

        for r in data.get("organic", []):
            rows.append({
                "query": q,
                "channel": core.describe_query(q),
                "platform": platform,
                "on_channel": core.is_on_channel(r.get("link", ""), platform),
                "type": "organic",
                "position": r.get("position"),
                "title": r.get("title", ""),
                "url": r.get("link", ""),
                "snippet": r.get("snippet", ""),
            })
        for paa in data.get("peopleAlsoAsk", []):
            rows.append({
                "query": q,
                "channel": core.describe_query(q),
                "platform": platform,
                "on_channel": True,
                "type": "PAA",
                "position": None,
                "title": paa.get("question", ""),
                "url": paa.get("link", ""),
                "snippet": paa.get("snippet", ""),
            })
        time.sleep(1)  # 避免频率限制

    df = pd.DataFrame(rows)
    # 文件名安全化：种子词中的特殊字符替换为下划线
    safe_name = "".join(c if c.isalnum() else "_" for c in seed).strip("_")
    out_path = output_dir / f"serp_raw_{safe_name}.xlsx"
    df.to_excel(out_path, index=False)
    # 记录本 seed 已完成（供下次 --incremental-serp 跳过）
    try:
        core.mark_serp_seed_done(seed, len(queries), len(df), str(out_path))
    except Exception:
        pass

    return {
        "seed": seed,
        "status": "ok",
        "queries": len(queries),
        "rows": len(df),
        "organic": len(df[df["type"] == "organic"]),
        "paa": len(df[df["type"] == "PAA"]),
        "file": str(out_path.relative_to(PROJECT_ROOT)),
    }


def run_topic_scorer(serp_file, seed, output_dir):
    """② 选题评分：生成带公式的评分表"""
    safe_name = "".join(c if c.isalnum() else "_" for c in seed).strip("_")
    out_path = output_dir / f"topics_scored_{safe_name}.xlsx"
    try:
        core.score_topics(serp_file, out_path)
    except Exception as e:
        return {"seed": seed, "status": "error", "reason": core.friendly_error(e)}

    # 读回统计
    df = pd.read_excel(out_path)
    return {
        "seed": seed,
        "status": "ok",
        "topics": len(df),
        "file": str(out_path.relative_to(PROJECT_ROOT)),
    }


def run_gsc_check(urls, output_dir):
    """⑤ GSC 收录检查：逐个 URL 查询收录状态"""
    if not urls:
        return {"status": "skip", "reason": "没有已发布 URL（data/published_urls.txt 为空）"}

    cfg = load_config()
    creds_path = PROJECT_ROOT / cfg.get("gsc_credentials_path", "gsc_credentials.json")
    if not core.gsc_creds_available(str(creds_path)):
        return {"status": "error",
                "reason": "缺少 GSC 凭据（OAuth token 或服务账号文件均不存在）"}

    site_url = cfg.get("gsc_site_url", "sc-domain:fitfeverwear.com")
    proxies = core.proxy_from_config(cfg)

    # 24h 缓存：同一天重复跑流水线不必逐条重查（省时间也省 API 配额）
    cache_path = PROJECT_ROOT / "data" / "gsc_index_cache.json"
    try:
        cache = json.loads(cache_path.read_text(encoding="utf-8"))
    except Exception:
        cache = {}
    now = time.time()
    ttl = 24 * 3600

    def fetch_one(url):
        hit = cache.get(url)
        if hit and (now - hit.get("ts", 0)) < ttl:
            return {
                "url": url, "status": "cached",
                "verdict": hit.get("verdict", "N/A"),
                "coverageState": hit.get("coverageState", "N/A"),
                "lastCrawlTime": hit.get("lastCrawlTime", ""),
            }
        try:
            result = core.check_index(url, site_url, str(creds_path), proxies=proxies)
            status = result.get("indexStatus", {})
            row = {
                "url": url,
                "status": "ok",
                "verdict": status.get("verdict", "N/A"),
                "coverageState": status.get("coverageState", "N/A"),
                "lastCrawlTime": status.get("lastCrawlTime", ""),
                "inspectionLink": result.get("inspectionLink", ""),
            }
            cache[url] = {
                "ts": now,
                "verdict": row["verdict"],
                "coverageState": row["coverageState"],
                "lastCrawlTime": row["lastCrawlTime"],
            }
            return row
        except Exception as e:
            return {"url": url, "status": "error", "reason": core.friendly_error(e)}

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(fetch_one, urls))

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2),
                          encoding="utf-8")

    out_path = output_dir / "gsc_report.json"
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    ok = sum(1 for r in results if r["status"] == "ok")
    cached = sum(1 for r in results if r["status"] == "cached")
    err = len(results) - ok - cached
    return {
        "status": "ok",
        "total": len(results),
        "ok": ok,
        "cached": cached,
        "error": err,
        "file": str(out_path.relative_to(PROJECT_ROOT)),
    }


def run_sitemap_submit(output_dir):
    """⑤+ sitemap：探测站点 sitemap → 若未提交则提交到 GSC。"""
    cfg = load_config()
    site_url = cfg.get("gsc_site_url", "")
    creds_path = PROJECT_ROOT / cfg.get("gsc_credentials_path", "gsc_credentials.json")
    if not core.gsc_creds_available(str(creds_path)):
        return {"status": "error",
                "reason": "缺少 GSC 凭据（OAuth token 或服务账号文件均不存在）"}
    proxies = core.proxy_from_config(cfg)

    feedpath = core.discover_sitemaps(cfg.get("wp_url", ""), proxies)
    if not feedpath:
        return {"status": "error", "reason": "未探测到站点 sitemap（/sitemap.xml 等）"}

    try:
        existing = core.list_sitemaps(site_url, str(creds_path), proxies)
        submitted = [s.get("path") for s in existing]
        if feedpath in submitted:
            return {"status": "ok", "feedpath": feedpath, "submitted": False,
                    "reason": "sitemap 已提交过"}
        core.submit_sitemap(feedpath, site_url, str(creds_path), proxies)
        return {"status": "ok", "feedpath": feedpath, "submitted": True}
    except Exception as e:
        return {"status": "error", "reason": core.friendly_error(e), "feedpath": feedpath}


def run_backfill(output_dir):
    """⑤+ 效果回填：拉 Search Analytics + 查收录 → 逐张评分表回填 M–R 列。

    多 seed / 多内容线并存时对每张候选评分表各回填一次（analytics 只拉一次、
    收录状态跨表复用），避免只更新「最新一张」。
    """
    cfg = load_config()
    site_url = cfg.get("gsc_site_url", "")
    creds_path = PROJECT_ROOT / cfg.get("gsc_credentials_path", "gsc_credentials.json")
    if not core.gsc_creds_available(str(creds_path)):
        return {"status": "error",
                "reason": "缺少 GSC 凭据（OAuth token 或服务账号文件均不存在）"}

    # 候选评分表（排除备份/回填输出/MCP 派生）
    candidates = sorted(
        (
            p for p in (PROJECT_ROOT / "data").glob("**/topics_scored*.xlsx")
            if not any(tag in p.name.lower() for tag in ("bak", "backfilled", "_mcp"))
        ),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not candidates:
        return {"status": "skip", "reason": "没有评分表"}

    proxies = core.proxy_from_config(cfg)
    try:
        # 180 天窗口：多数页面 30 天内无数据，窗口太短会导致回填长期 0 条
        analytics = core.get_search_analytics(site_url, str(creds_path), proxies,
                                             days=180)
    except Exception as e:
        return {"status": "error", "reason": f"拉取 Search Analytics 失败: {core.friendly_error(e)}"}

    import pandas as pd
    index_cache = {}          # url -> indexStatus，跨表复用
    files = []
    total_updated = 0
    for scored_file in candidates:
        # 历史 URL 对齐：published_urls.txt → 该表空白 O 列（幂等）
        try:
            n_filled, _ = core.backfill_scored_urls_from_published(scored_file)
            if n_filled:
                print(f"↩ 历史 URL 对齐 {scored_file.name}：{n_filled} 行")
        except Exception:
            pass

        df = pd.read_excel(scored_file)
        urls = [
            str(v).strip() for v in df.get("已发布URL", []).dropna().tolist()
            if str(v).strip()
        ]
        for url in urls:
            if url in index_cache:
                continue
            try:
                r = core.check_index(url, site_url, str(creds_path), proxies)
                index_cache[url] = r.get("indexStatus", {})
            except Exception:
                continue

        out, info = core.backfill_tracking(scored_file, analytics, index_cache)
        total_updated += info.get("updated", 0)
        files.append(str(out.relative_to(PROJECT_ROOT)))

    return {
        "status": "ok",
        "files": files,
        "sheets": len(candidates),
        "file": files[0] if files else "",
        "updated": total_updated,
        "analytics_count": len(analytics),
        "index_count": len(index_cache),
    }


# ---------------------------------------------------------------------------
# 报告生成
# ---------------------------------------------------------------------------

def generate_report(results, output_dir):
    """生成 Markdown 汇总报告"""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        f"# SEO 流水线运行报告",
        f"",
        f"> 运行时间：{now}",
        f"> 脚本：`scripts/run_pipeline.py`",
        f"",
        f"---",
        f"",
        f"## ⓿ 站点基线（site_baseline.json）",
        f"",
    ]

    baseline_results = [r for r in results if r.get("step") == "baseline"]
    if baseline_results:
        b = baseline_results[0]
        if b["status"] == "ok":
            lines.append(
                f"已发布 URL **{b['total']}** 条：P0 问题 **{b['p0']}** 处，"
                f"缺 description **{b['no_desc']}** 页 → `{b['file']}`"
            )
        else:
            lines.append(f"（跳过：{b.get('reason', '')}）")
    else:
        lines.append("（跳过）")

    lines.extend([
        f"",
        f"## ① SERP 采集",
        f"",
    ])

    serp_results = [r for r in results if r.get("step") == "serp"]
    if serp_results:
        lines.append("| 种子词 | 状态 | 检索式 | 数据行 | organic | PAA | 文件 |")
        lines.append("|---|---|---|---|---|---|---|")
        for r in serp_results:
            if r["status"] == "ok":
                lines.append(
                    f"| {r['seed']} | ✅ | {r['queries']} | {r['rows']} | "
                    f"{r['organic']} | {r['paa']} | `{r['file']}` |"
                )
            else:
                lines.append(f"| {r['seed']} | ❌ | - | - | - | - | {r.get('reason', '')} |")
    else:
        lines.append("（跳过）")

    lines.extend([
        f"",
        f"## ② 选题评分",
        f"",
    ])

    score_results = [r for r in results if r.get("step") == "score"]
    if score_results:
        lines.append("| 种子词 | 状态 | 选题数 | 文件 |")
        lines.append("|---|---|---|---|")
        for r in score_results:
            if r["status"] == "ok":
                lines.append(f"| {r['seed']} | ✅ | {r['topics']} | `{r['file']}` |")
            else:
                lines.append(f"| {r['seed']} | ❌ | - | {r.get('reason', '')} |")
    else:
        lines.append("（跳过）")

    lines.extend([
        f"",
        f"## ⑤ GSC 收录检查",
        f"",
    ])

    gsc_results = [r for r in results if r.get("step") == "gsc"]
    if gsc_results:
        gsc = gsc_results[0]
        if gsc["status"] == "ok":
            _sum = f"共检查 **{gsc['total']}** 个 URL，成功 {gsc['ok']} 个，失败 {gsc['error']} 个"
            if gsc.get("cached"):
                _sum += f"（另 {gsc['cached']} 条为 24h 缓存命中）"
            lines.append(_sum)
            lines.append(f"")
            lines.append("| URL | 判定 | 覆盖状态 | 上次抓取 |")
            lines.append("|---|---|---|---|")
            # 读回 gsc_report.json 展示明细
            report_file = PROJECT_ROOT / gsc["file"]
            details = json.loads(report_file.read_text(encoding="utf-8"))
            for d in details:
                # cached = 24h 缓存命中，字段与 ok 一致，同样按明细展示
                # （旧逻辑只认 ok，缓存命中会被误渲染成 ❌）
                if d["status"] in ("ok", "cached"):
                    lines.append(
                        f"| {d['url']} | {d.get('verdict', 'N/A')} | "
                        f"{d.get('coverageState', 'N/A')} | {d.get('lastCrawlTime', 'N/A')} |"
                    )
                else:
                    lines.append(f"| {d['url']} | ❌ | {d.get('reason', '')} | - |")
        else:
            lines.append(f"⚠ {gsc.get('reason', '未知错误')}")
    else:
        lines.append("（跳过）")

    lines.extend([
        f"",
        f"## ⑤+ sitemap 提交",
        f"",
    ])

    sitemap_results = [r for r in results if r.get("step") == "sitemap"]
    if sitemap_results:
        s = sitemap_results[0]
        if s["status"] == "ok":
            flag = "新提交" if s.get("submitted") else "已存在（无需重复提交）"
            lines.append(f"✅ `{s['feedpath']}` —— {flag}")
        else:
            lines.append(f"❌ {s.get('reason', '未知错误')}")
    else:
        lines.append("（跳过）")

    lines.extend([
        f"",
        f"## ⑤+ 效果回填评分表",
        f"",
    ])

    backfill_results = [r for r in results if r.get("step") == "backfill"]
    if backfill_results:
        b = backfill_results[0]
        if b["status"] == "ok":
            sheets = b.get("sheets", 1)
            files_note = f"共 {sheets} 张评分表" if sheets > 1 else f"`{b['file']}`"
            lines.append(
                f"✅ 回填 **{b['updated']}** 条 → {files_note}"
                f"（Search Analytics {b['analytics_count']} 个 URL / 收录查询 {b['index_count']} 个）"
            )
            if sheets > 1:
                for f in b.get("files", []):
                    lines.append(f"   - {f}")
        else:
            lines.append(f"⚠ {b.get('reason', '未知错误')}")
    else:
        lines.append("（跳过）")

    lines.extend([
        f"",
        f"---",
        f"",
        f"## ⚠ 需要人工处理",
        f"",
        f"1. **填写评分表 D–J 列**（1–5 分），K/L 自动算出优先级",
        f"2. **P1 选题交给 `03_article_generator`** 生成初稿 → 人工核查",
        f"3. **核查后 `04_wp_publisher` 发布**（先 draft；发布后 URL 自动登记）",
        f"4. **下次运行自动查收录 + 回填效果**",
        f"",
    ])

    out_path = output_dir / "pipeline_report.md"
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="SEO 流水线自动化（①②⑤），③④ 保留人工核查",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--seed", help="只跑指定种子词（默认跑 pipeline_seeds.json 里全部）")
    parser.add_argument("--seeds-file", default=None,
                        help="指定种子词文件（如 data/pipeline_seeds_c.json；默认 data/pipeline_seeds.json）")
    parser.add_argument("--skip-baseline", action="store_true", help="跳过 ⓿ 站点基线检查")
    parser.add_argument("--skip-serp", action="store_true", help="跳过 ① SERP 采集")
    parser.add_argument("--incremental-serp", action="store_true",
                        help="增量采集：跳过 data/serp_seed_log.json 里已完成的种子词（省额度）")
    parser.add_argument("--skip-score", action="store_true", help="跳过 ② 选题评分")
    parser.add_argument("--skip-gsc", action="store_true", help="跳过 ⑤ GSC 收录检查")
    parser.add_argument("--skip-sitemap", action="store_true", help="跳过 ⑤+ sitemap 提交")
    parser.add_argument("--skip-backfill", action="store_true", help="跳过 ⑤+ 效果回填")
    parser.add_argument("--output-dir", help="输出目录（默认 data/pipeline/YYYY-MM-DD）")
    args = parser.parse_args()

    core.ensure_license()

    # 输出目录
    if args.output_dir:
        output_dir = Path(args.output_dir)
        # 相对路径按项目根解析，并统一成绝对路径 ——
        # 否则后续 out_path.relative_to(PROJECT_ROOT) 会抛 ValueError。
        if not output_dir.is_absolute():
            output_dir = PROJECT_ROOT / output_dir
    else:
        output_dir = PROJECT_ROOT / "data" / "pipeline" / datetime.now().strftime("%Y-%m-%d")
    output_dir = output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    # 日志同时输出到文件
    log_path = output_dir / "pipeline.log"

    class Tee:
        def __init__(self, *files):
            self.files = files

        def write(self, data):
            for f in self.files:
                f.write(data)

        def flush(self):
            for f in self.files:
                f.flush()

    log_file = open(log_path, "w", encoding="utf-8")
    _orig_stdout, _orig_stderr = sys.stdout, sys.stderr
    sys.stdout = Tee(_orig_stdout, log_file)
    sys.stderr = Tee(_orig_stderr, log_file)

    print(f"{'=' * 60}")
    print(f"SEO 流水线自动化")
    print(f"运行时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"输出目录: {output_dir}")
    print(f"{'=' * 60}")

    # 种子词
    if args.seed:
        seeds = [{"seed": args.seed, "mode": "standard", "gl": "us", "hl": "en"}]
    else:
        seeds = load_seeds(args.seeds_file)

    print(f"\n种子词列表: {[s['seed'] for s in seeds]}")

    results = []
    serp_files = {}

    # ⓿ 站点基线（最先跑：它是其余步骤的对照系）
    if not args.skip_baseline:
        print(f"\n{'─' * 40}")
        print("⓿ 站点基线（07 技术检查，批量、不带 PSI）")
        print(f"{'─' * 40}")
        urls = load_published_urls()
        # 先从 sitemap 补齐新页面（只增不删），保证基线/收录检查覆盖最新名单
        try:
            added, _ = core.sync_published_urls_from_sitemap()
            if added:
                urls = load_published_urls()
                print(f"  ↩ sitemap 同步：新增 {added} 条（现 {len(urls)} 条）")
        except Exception:
            pass
        print(f"\n已发布 URL: {len(urls)} 条")
        try:
            r = run_baseline(urls, output_dir)
            r["step"] = "baseline"
            results.append(r)
            if r["status"] == "ok":
                print(f"  ✅ P0 {r['p0']} 处 / 缺 description {r['no_desc']} 页 → {r['file']}")
            else:
                print(f"  ⚠ {r.get('reason', '未知错误')}")
        except Exception as e:
            traceback.print_exc()
            results.append({"step": "baseline", "status": "error",
                            "reason": core.friendly_error(e)})

    # ① SERP 采集
    if not args.skip_serp:
        print(f"\n{'─' * 40}")
        print("① SERP 采集")
        print(f"{'─' * 40}")
        for s in seeds:
            print(f"\n▶ 采集: {s['seed']} (mode={s.get('mode', 'standard')})")
            try:
                r = run_serp_collect(s, output_dir,
                                      skip_done=args.incremental_serp)
                r["step"] = "serp"
                results.append(r)
                if r["status"] == "ok":
                    serp_files[s["seed"]] = PROJECT_ROOT / r["file"]
                    print(f"  ✅ {r['rows']} 条数据 → {r['file']}")
                else:
                    print(f"  ❌ {r.get('reason', '未知错误')}")
            except Exception as e:
                traceback.print_exc()
                results.append({
                    "step": "serp", "seed": s["seed"],
                    "status": "error", "reason": core.friendly_error(e),
                })
    else:
        # 跳过采集时，尝试找已有的最新采集文件
        # 注意：必须按 mtime 倒序挑（而不是按路径字符串倒序）——
        # 否则 "manual-demo" 的字典序大于 "2026-xx-xx"，会选中演示目录的旧数据，
        # 把当天的评分表覆盖成过期选题。演示目录一并排除。
        for s in seeds:
            safe_name = "".join(c if c.isalnum() else "_" for c in s["seed"]).strip("_")
            candidates = sorted(
                (
                    p for p in (PROJECT_ROOT / "data" / "pipeline").glob(f"**/serp_raw_{safe_name}.xlsx")
                    if "manual-demo" not in p.parts
                ),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            if candidates:
                serp_files[s["seed"]] = candidates[0]

    # ② 选题评分
    if not args.skip_score:
        print(f"\n{'─' * 40}")
        print("② 选题评分")
        print(f"{'─' * 40}")
        for s in seeds:
            seed = s["seed"]
            if seed not in serp_files:
                print(f"\n▶ 跳过 {seed}（没有采集数据）")
                results.append({
                    "step": "score", "seed": seed,
                    "status": "skip", "reason": "没有采集数据",
                })
                continue
            print(f"\n▶ 评分: {seed}")
            try:
                r = run_topic_scorer(serp_files[seed], seed, output_dir)
                r["step"] = "score"
                results.append(r)
                if r["status"] == "ok":
                    print(f"  ✅ {r['topics']} 条选题 → {r['file']}")
                else:
                    print(f"  ❌ {r.get('reason', '未知错误')}")
            except Exception as e:
                traceback.print_exc()
                results.append({
                    "step": "score", "seed": seed,
                    "status": "error", "reason": core.friendly_error(e),
                })

    # ⑤ GSC 收录检查
    if not args.skip_gsc:
        print(f"\n{'─' * 40}")
        print("⑤ GSC 收录检查")
        print(f"{'─' * 40}")
        urls = load_published_urls()
        # 先从 sitemap 补齐新页面（只增不删），保证基线/收录检查覆盖最新名单
        try:
            added, _ = core.sync_published_urls_from_sitemap()
            if added:
                urls = load_published_urls()
                print(f"  ↩ sitemap 同步：新增 {added} 条（现 {len(urls)} 条）")
        except Exception:
            pass
        print(f"\n已发布 URL: {len(urls)} 条")
        try:
            r = run_gsc_check(urls, output_dir)
            r["step"] = "gsc"
            results.append(r)
            if r["status"] == "ok":
                msg = f"  ✅ 检查完成: {r['ok']}/{r['total']} 成功"
                if r.get("cached"):
                    msg += f"（另 {r['cached']} 条 24h 缓存命中）"
                if r.get("error"):
                    msg += f"，{r['error']} 条失败"
                print(msg)
            else:
                print(f"  ⚠ {r.get('reason', '未知错误')}")
        except Exception as e:
            traceback.print_exc()
            results.append({
                "step": "gsc", "status": "error", "reason": core.friendly_error(e),
            })

    # ⑤+ sitemap 提交
    if not args.skip_sitemap:
        print(f"\n{'─' * 40}")
        print("⑤+ sitemap 提交")
        print(f"{'─' * 40}")
        try:
            r = run_sitemap_submit(output_dir)
            r["step"] = "sitemap"
            results.append(r)
            if r["status"] == "ok":
                flag = "新提交" if r.get("submitted") else "已存在"
                print(f"  ✅ {r['feedpath']}（{flag}）")
            else:
                print(f"  ❌ {r.get('reason', '未知错误')}")
        except Exception as e:
            traceback.print_exc()
            results.append({"step": "sitemap", "status": "error", "reason": core.friendly_error(e)})

    # ⑤+ 效果回填
    if not args.skip_backfill:
        print(f"\n{'─' * 40}")
        print("⑤+ 效果回填评分表")
        print(f"{'─' * 40}")
        try:
            r = run_backfill(output_dir)
            r["step"] = "backfill"
            results.append(r)
            if r["status"] == "ok":
                sheets = r.get("sheets", 1)
                head = f"共 {sheets} 张评分表" if sheets > 1 else r['file']
                print(f"  ✅ 回填 {r['updated']} 条 → {head}"
                      f"（Search Analytics {r['analytics_count']} / 收录查询 {r['index_count']}）")
                for f in r.get("files", []):
                    print(f"     - {f}")
            else:
                print(f"  ⚠ {r.get('reason', '未知错误')}")
        except Exception as e:
            traceback.print_exc()
            results.append({"step": "backfill", "status": "error", "reason": core.friendly_error(e)})

    # 生成汇总报告
    report_path = generate_report(results, output_dir)
    print(f"\n{'=' * 60}")
    print(f"✅ 流水线完成！")
    print(f"   报告: {report_path.relative_to(PROJECT_ROOT)}")
    print(f"   日志: {log_path.relative_to(PROJECT_ROOT)}")
    print(f"{'=' * 60}")

    telemetry.safe_emit("pipeline.done", 1, {"results": len(results)})
    try:
        telemetry.flush()
    except Exception:
        pass

    # 恢复原始 stdout/stderr，再关闭日志文件
    sys.stdout = _orig_stdout
    sys.stderr = _orig_stderr
    log_file.close()


if __name__ == "__main__":
    main()
