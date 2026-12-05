"""⑥ 网站技术检查：PSI + Core Web Vitals + 页面 Schema + 死链 + 站点级 P0 探针。

用法：
  # 单页
  python scripts/07_tech_check.py --url https://fitfeverwear.com/product/xxx

  # 站点体检（批量，默认不跑 PSI：批量下 PSI 是每页 2 次外部请求，很贵）
  python scripts/07_tech_check.py --urls-file data/pages.txt --sitemaps

  # T1：直接用 sitemap 里的 URL 做全站体检（不用手写清单）
  python scripts/07_tech_check.py --from-sitemaps --sitemap-health

  # 批量 + PSI（改动前后各跑一次做 diff）
  python scripts/07_tech_check.py --urls-file data/pages.txt --with-psi

P0 探针（不依赖 PSI，任何环境都能跑）：
  - 占位图：src 指向加载占位图、真图在 data-src → P0-2 懒加载失效
  - 混合内容：页面内 http:// 资源 → P0-6 表单会被浏览器拦截
  - sitemap：列出站点所有可用 sitemap → P0-9 避免重复提交
  - meta description / og / canonical：T3，缺 description 单独计数
  - sitemap 健康检查：逐个抓 <loc> 状态码（T2，需 --sitemap-health）

JSON 结构体见 core.tech_check / core.scan_html_issues 的 docstring。
"""
import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import core  # noqa: E402

CATEGORY_LABELS = core.PSI_CATEGORY_LABELS


def load_cfg():
    """读 config.json；缺失/损坏明确报错退出（对齐 10 号脚本，不静默吞异常）。"""
    path = ROOT / "config.json"
    if not path.exists():
        print("缺少 config.json：可复制 config.example.json 填写后重跑"
              "（不填也能跑页面抓取/Schema/探针，只是没有代理和 PSI）",
              file=sys.stderr)
        sys.exit(2)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"读取 config.json 失败: {e}", file=sys.stderr)
        sys.exit(2)


def schema_types(schema):
    """core._extract_schema 返回 {count, types, parse_errors}，兼容旧 list 形态。"""
    if not schema:
        return []
    if isinstance(schema, dict):
        return list(schema.get("types") or [])
    return [s.get("@type", "?") if isinstance(s, dict) else str(s) for s in schema]


def _mark(v, good, bad):
    if v is None:
        return "-"
    return ("v " if v <= good else ("! " if v <= bad else "x "))


def psi_block(r):
    """PSI / CWV 文本块（单页与批量共用）。

    core._run_psi 返回 {"scores": {category: int}, ...}，core._parse_cwv 返回
    {label: {value, good, needs_improvement, rating, unit}}——按真实结构读。
    """
    psi = r.get("psi")
    if psi is None:
        if any("PSI 失败" in e for e in (r.get("errors") or [])):
            return ["PSI: 请求失败（详见下方提示）"]
        return ["PSI: 本次未跑（未配置 key 或未加 --with-psi；其余检查正常）"]
    scores = psi.get("scores") or {}
    out = []
    for cat in ("performance", "accessibility", "best-practices", "seo"):
        v = scores.get(cat)
        if v is not None:
            out.append(f"{CATEGORY_LABELS[cat]}: {v:.0f}")
    if not out:
        out.append("PSI: 无分类分数")
    cwv = r.get("cwv") or {}
    if cwv:
        lines = [f"{name} {_mark(m['value'], m['good'], m['needs_improvement'])}"
                 f"{fmt_val(m['value'])}{m.get('unit') or ''} ({m['rating']})"
                 for name, m in cwv.items()]
        poor = sum(1 for m in cwv.values() if m.get("rating") == "poor")
        out.append(f"CWV: poor {poor} / 共 {len(cwv)} 项")
        out += ["  " + x for x in lines]
    else:
        out.append("CWV: 无 field 数据")
    return out


def fmt_val(v):
    return "n/a" if v is None else (f"{v:.0f}" if v >= 100 else f"{v:.2f}")


def html_issues_block(r):
    issues = r.get("html_issues") or {}
    ph = issues.get("placeholder_images") or []
    lazy = issues.get("lazy_attrs", 0)
    mixed = issues.get("mixed_content") or []
    out = [f"图片探针: 懒加载属性 {lazy} 处；"
           f"占位图（src=加载图、真图在 data-src）{len(ph)} 处"]
    for it in ph[:3]:
        out.append(f"  - src={it['src']} -> data-src={it['data_src']}")
    if len(ph) > 3:
        out.append(f"  ... 另 {len(ph) - 3} 处")
    out.append(f"混合内容: {len(mixed)} 处 http:// 资源")
    for u in mixed[:3]:
        out.append(f"  - {u}")
    return out


def meta_block(r):
    """meta description / og / canonical（T3）。"""
    m = r.get("meta") or {}
    desc = m.get("description")
    d = f"{len(desc)}字" if desc else "无"
    return [f"Meta: title={'有' if m.get('title') else '无'}"
            f" | description={d}"
            f" | og_title={'有' if m.get('og_title') else '无'}"
            f" | canonical={m.get('canonical') or '无'}"]


def _bad_count(r):
    """P0 级问题计数：占位图 + 混合内容 + 死链 + 抓取失败（没查到等于没结论）。"""
    issues = r.get("html_issues") or {}
    fetch_failed = sum(1 for e in (r.get("errors") or []) if "页面抓取失败" in e)
    return (len(issues.get("placeholder_images") or [])
            + len(issues.get("mixed_content") or [])
            + len(r.get("broken_links") or []) + fetch_failed)


def _check(url, cfg, with_psi, no_links, strategy="mobile"):
    """跑一次技术检查；代理连不上时回落直连。

    config.json 里配了代理但代理软件没启动是常见状态，自有站点直连通常可达
    （core.discover_sitemaps_all 也是这个策略：先直连、失败再用代理兜底）。
    直连成功时合并两边的 errors（去重），不能只留代理那次、把直连真实的
    PSI 失败/网络错误丢掉（P0-2）。
    """
    kw = {"psi_api_key": (cfg.get("psi_api_key", "").strip() if with_psi else None),
          "sa_credentials": (cfg.get("gcp_sa_credentials") or None) if with_psi else None,
          "strategy": strategy,
          "check_links": not no_links}
    r = core.tech_check(url, proxies=core.proxy_from_config(cfg), **kw)
    errs = r.get("errors") or []
    if not any("页面抓取失败" in e for e in errs):
        return r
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
        return direct
    direct["errors"] = errs + ["直连回落亦失败"]
    return direct


def read_urls_file(path):
    urls = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            urls.append(s)
    return urls


def run_single(url, cfg, args):
    r = _check(url, cfg, args.with_psi, args.no_links, args.strategy)
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 1 if _bad_count(r) else 0

    print(f"== {url} ==")
    for line in psi_block(r):
        print(line)
    schema = r.get("schema") or {}
    types = schema_types(schema)
    print(f"Schema: {', '.join(types) if types else '无 JSON-LD'}")
    if isinstance(schema, dict) and schema.get("parse_errors"):
        print(f"Schema 解析告警: {schema['parse_errors']}")
    for line in meta_block(r):
        print(line)
    for line in html_issues_block(r):
        print(line)
    ps = r.get("product_schema")
    if ps:
        print(f"Product schema: {len(ps)} 项待补")
        for it in ps[:5]:
            print(f"  - {it['item']}（{it['detail']}）")
    elif ps is not None:
        print("Product schema: 齐全（brand/offers/标识符/物流退换都在）")
    broken = r.get("broken_links") or []
    print(f"内链 404: {len(broken)}")
    for b in broken[:5]:
        print(f"  - {b}")
    for e in r.get("errors", []):
        print(f"提示: {e}")
    return 1 if _bad_count(r) else 0


def _has_desc(r):
    return bool(((r.get("meta") or {}).get("description")))


def _expand_urls(urls, cfg, args):
    """T1：从 sitemap 抓 URL 列表，可选替换/追加到清单。"""
    origin = ((cfg.get("wp_url", "") or "").strip().rstrip("/")
              or "{0.scheme}://{0.netloc}".format(urlparse(urls[0])))
    # 先试配置代理，失败回落直连（与 _check 一致）。
    sitemaps = []
    for px in (core.proxy_from_config(cfg), None):
        sitemaps = core.discover_sitemaps_all(origin, px)
        if sitemaps:
            break
    extra = []
    for px in (core.proxy_from_config(cfg), None):
        for s in sitemaps:
            extra.extend(core.fetch_sitemap_urls(s["url"], proxies=px))
        if extra:
            break
    if args.from_sitemaps:
        urls = list(dict.fromkeys(extra))
    elif args.expand_sitemaps:
        seen, merged = set(), []
        for u in list(urls) + list(extra):
            if u not in seen:
                seen.add(u)
                merged.append(u)
        urls = merged
    return urls[:args.max_urls], sitemaps


def run_batch(urls, cfg, args):
    results = []
    for u in urls:
        r = _check(u, cfg, args.with_psi, args.no_links, args.strategy)
        r["_bad"] = _bad_count(r)
        r["_no_desc"] = not _has_desc(r)
        results.append(r)

    # 探测顺序与 core.discover_sitemaps_all 保持一致：直连优先、代理兜底
    px = core.proxy_from_config(cfg)
    sitemaps = []
    if (args.sitemaps or args.sitemap_health) and urls:
        origin = "{0.scheme}://{0.netloc}".format(urlparse(urls[0]))
        for p in (None, px):
            sitemaps = core.discover_sitemaps_all(origin, p)
            if sitemaps:
                px = p
                break

    health = []
    if args.sitemap_health:
        locs = []
        for p in (None, px):
            for s in sitemaps:
                locs.extend(core.fetch_sitemap_urls(s["url"], proxies=p))
            if locs:
                px = p
                break
        uniq = list(dict.fromkeys(locs))
        health = core.check_urls_status(uniq, proxies=px)
        if any(it.get("status") is None for it in health) and px is not None:
            health = core.check_urls_status(uniq, proxies=None)

    if args.json:
        # 只输出正式字段：_bad/_no_desc 是 CLI 内部计数，不进 JSON
        clean = [{k: v for k, v in r.items() if not k.startswith("_")}
                 for r in results]
        print(json.dumps({"sitemaps": sitemaps, "sitemap_health": health,
                          "pages": clean},
                         ensure_ascii=False, indent=2))
    else:
        print(f"{'页面':<58} {'PSI':>4} {'CWV差':>5} {'Schema':>7} "
              f"{'描述':>4} {'死链':>4} {'占位图':>5} {'混合':>4} {'P0问题':>6}")
        for r in results:
            psi = r.get("psi")
            score = "n/a"
            if psi:
                vals = [psi.get("scores", {}).get(c) for c in
                        ("performance", "accessibility", "best-practices", "seo")]
                vals = [v for v in vals if isinstance(v, (int, float))]
                if vals:
                    score = "{:.0f}".format(sum(vals) / len(vals))
            cwv = r.get("cwv") or {}
            poor = sum(1 for m in cwv.values() if m.get("rating") == "poor")
            issues = r.get("html_issues") or {}
            print("{:<58} {:>4} {:>5} {:>7} {:>4} {:>4} {:>5} {:>4} {:>6}".format(
                r["url"][:56], score, poor,
                len(schema_types(r.get("schema"))), "无" if r["_no_desc"] else "有",
                len(r.get("broken_links") or []),
                len(issues.get("placeholder_images") or []),
                len(issues.get("mixed_content") or []), r["_bad"]))

        if sitemaps:
            print("\nsitemap（GSC 只提交其中一个）：")
            for s in sitemaps:
                print(f"  - {s['url']}")
        else:
            print("\nsitemap: 未探测到（网络或站点未开启）")

        if args.sitemap_health:
            n_err = sum(1 for it in health if it.get("kind") != "redirect")
            n_redir = sum(1 for it in health if it.get("kind") == "redirect")
            print(f"\nsitemap 健康检查: {n_err} 个异常 / {n_redir} 个跳转残留")
            for it in health[:10]:
                if it.get("kind") == "redirect":
                    print(f"  - [跳转 {it.get('status')}->{it.get('location', '')}] {it['url']}")
                else:
                    print(f"  - [异常 {it.get('status')}] {it['url']}")

        print("\n明细（仅有问题的页面）：")
        for r in results:
            if not r["_bad"] and not r["_no_desc"] and not (r.get("errors") or []):
                continue
            print(f"\n== {r['url']} ==")
            if r["_no_desc"]:
                print("  ! 缺 meta description")
            for line in html_issues_block(r):
                print(line)
            ps = r.get("product_schema")
            if ps:
                print(f"  ! Product schema {len(ps)} 项待补：")
                for it in ps[:3]:
                    print(f"     - {it['item']}（{it['detail']}）")
            for b in (r.get("broken_links") or [])[:5]:
                print(f"  - 死链: {b}")
            for e in (r.get("errors") or []):
                print(f"  ! {e}")

    total_bad = sum(r["_bad"] for r in results)
    total_nodesc = sum(1 for r in results if r["_no_desc"])
    print(f"\n合计 {len(results)} 页，P0 问题 {total_bad} 处，"
          f"缺 description {total_nodesc} 页", file=sys.stderr)
    return 1 if total_bad else 0


def main():
    p = argparse.ArgumentParser(
        description="网站技术检查（PSI / CWV / Schema / 死链 / P0 探针）")
    p.add_argument("--url", help="单页 URL")
    p.add_argument("--urls-file", help="批量：每行一个 URL，# 开头为注释")
    p.add_argument("--from-sitemaps", action="store_true",
                   help="T1：只用 sitemap 里的 URL 作为清单")
    p.add_argument("--expand-sitemaps", action="store_true",
                   help="T1：文件清单 + sitemap 展开去重")
    p.add_argument("--max-urls", type=int, default=300,
                   help="URL 数量上限（默认 300）")
    p.add_argument("--sitemap-health", action="store_true",
                   help="T2：逐个检查 sitemap 内 URL 状态码")
    p.add_argument("--no-links", action="store_true", help="跳过内链 404 检查")
    p.add_argument("--with-psi", action="store_true",
                   help="跑 PSI（批量模式默认跳过，省时省钱）")
    p.add_argument("--strategy", default="mobile", choices=["mobile", "desktop"],
                   help="PSI 策略（默认 mobile，移动端分数才是搜索排名的口径）")
    p.add_argument("--sitemaps", action="store_true",
                   help="批量模式：探测站点所有可用 sitemap（P0-9）")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    args = p.parse_args()

    cfg = load_cfg()
    if args.url:
        sys.exit(run_single(args.url, cfg, args))

    urls = read_urls_file(args.urls_file) if args.urls_file else []
    if args.from_sitemaps or args.expand_sitemaps:
        urls, _ = _expand_urls(urls, cfg, args)
    if not urls:
        print("页面清单为空（用 --urls-file 或 --from-sitemaps）", file=sys.stderr)
        sys.exit(2)
    sys.exit(run_batch(urls, cfg, args))


if __name__ == "__main__":
    main()
