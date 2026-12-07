"""⑭ AI 建议层：审计问题的 AI 修复稿（只出建议，--apply 才写回）。

对应候选清单（Screaming Frog《How to Crawl with ChatGPT》启发）：
  alt        产品图缺 alt / alt 太弱 → AI 起草英文 alt
  meta       WP 条目缺 Rank Math description → AI 起草 ≤155 字符描述
  inventory  已发布页内容盘点 + 主题聚类 + 合并候选（只读）

默认全部是「干跑」：只生成草稿到 data/ai_suggest/，绝不改线上。
确认草稿无误后，加 --apply 才会写回（WordPress REST，逐条记录结果）。

前置：config.json 填 ai_provider 对应的 API Key；meta/apply 另需 wp_url /
      wp_user / wp_app_password；alt 扫描需 wc_consumer_key / secret。

用法：
  python scripts/14_ai_suggest.py alt
  python scripts/14_ai_suggest.py alt --all --limit 3        # 连「弱 alt」一起改，先拿 3 个产品试
  python scripts/14_ai_suggest.py meta --types post,page
  python scripts/14_ai_suggest.py meta --limit 5 --json
  python scripts/14_ai_suggest.py inventory --limit 10
  # 人工核对草稿后写回（示例：用最新草稿文件）：
  python scripts/14_ai_suggest.py alt --apply --draft data/ai_suggest/alt_20261206_1200.json
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import ai_suggest  # noqa: E402
import core  # noqa: E402


def load_cfg():
    try:
        return json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    except Exception as e:
        print(f"读取 config.json 失败: {e}", file=sys.stderr)
        sys.exit(2)


def read_urls(path):
    p = Path(path)
    if not p.is_absolute():
        p = ROOT / p
    return [l.strip() for l in p.read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.strip().startswith("#")]


def _writeback_cfg(cfg, args):
    """--admin 时切到管理员凭据（写回专用）；缺凭据直接退出。"""
    if not getattr(args, "admin", False):
        return cfg
    ac = ai_suggest.admin_cfg(cfg)
    if ac is None:
        print("找不到可用的管理员凭据 data/wp-admin-app.txt，无法 --admin 写回",
              file=sys.stderr)
        sys.exit(3)
    print("[写回] 使用管理员账户（data/wp-admin-app.txt）")
    return ac


def cmd_alt(cfg, args):
    proxies = core.proxy_from_config(cfg)
    if args.draft:
        payload = ai_suggest.load_draft(args.draft)
        if args.apply:
            wcfg = _writeback_cfg(cfg, args)
            results = ai_suggest.apply_alt(wcfg, payload.get("items") or [],
                                           dry_run=False)
            ok = sum(1 for r in results if r["ok"])
            print(f"写回完成：{ok}/{len(results)} 成功")
            for r in results:
                if not r["ok"]:
                    print(f"  ✗ media {r['image_id']}: {r['error'][:160]}")
            payload["apply_results"] = results
            path = ai_suggest.save_draft("alt_applied", payload)
            print(f"结果已存: {path}")
        else:
            print(json.dumps(payload.get("stats") or {}, ensure_ascii=False))
        return

    payload = ai_suggest.run_alt(
        cfg, status=args.status, only_missing=not args.all,
        limit=args.limit, sleep=args.sleep, proxies=proxies)
    path = ai_suggest.save_draft("alt", payload)
    s = payload["stats"]
    print(f"[alt] 产品 {s['products']} · 图片 {s['images']} · 待补 {s['issues']}"
          f" · 已起草 {s['suggestions']} · 出错 {s['errors']}")
    print(f"草稿: {path}")
    for it in payload["items"][:10]:
        print(f"  · {it['product_name'][:40]} img={it['image_id']}"
              f" [{it['reason']}] → {it['suggested_alt'][:90]}")
    if args.apply:
        wcfg = _writeback_cfg(cfg, args)
        results = ai_suggest.apply_alt(wcfg, payload["items"], dry_run=False)
        ok = sum(1 for r in results if r["ok"])
        print(f"写回完成：{ok}/{len(results)} 成功")
        payload["apply_results"] = results
        path = ai_suggest.save_draft("alt_applied", payload)
        print(f"结果已存: {path}")


def cmd_meta(cfg, args):
    proxies = core.proxy_from_config(cfg)
    if args.draft:
        payload = ai_suggest.load_draft(args.draft)
        if args.apply:
            wcfg = _writeback_cfg(cfg, args)
            results = ai_suggest.apply_meta(wcfg, payload.get("items") or [],
                                            dry_run=False,
                                            proxies=core.proxy_from_config(cfg))
            ok = sum(1 for r in results if r["ok"])
            print(f"写回完成：{ok}/{len(results)} 成功（回读已绕开 LiteSpeed 缓存）")
            if ok < len(results):
                print("  失败多为权限问题（页面/产品归管理员所有）；"
                      "需提升 AISEOTools 账户权限或换用管理员凭据后重试。")
            for r in results:
                if not r["ok"]:
                    print(f"  ✗ {r['type']} {r['id']}: {r['error'][:200]}")
            payload["apply_results"] = results
            path = ai_suggest.save_draft("meta_applied", payload)
            print(f"结果已存: {path}")
        else:
            print(json.dumps(payload.get("stats") or {}, ensure_ascii=False))
        return

    types = tuple(t.strip() for t in args.types.split(",") if t.strip())
    payload = ai_suggest.run_meta(cfg, types=types, limit=args.limit,
                                  sleep=args.sleep, check_html=not args.no_html,
                                  proxies=proxies)
    path = ai_suggest.save_draft("meta", payload)
    s = payload["stats"]
    print(f"[meta] 扫描 {s['scanned']} · 候选 {s['candidates']}"
          f" · 已起草 {s['suggested']} · 出错 {s['errors']}")
    print(f"草稿: {path}")
    for it in payload["items"][:10]:
        print(f"  · {it['type']} {it['url'][:60]} [{it['reason']}]"
              f" → {it['suggested_description'][:90]}")

    if args.apply:
        items = [x for x in payload["items"] if x.get("suggested_description")]
        wcfg = _writeback_cfg(cfg, args)
        results = ai_suggest.apply_meta(wcfg, items, dry_run=False,
                                        proxies=proxies)
        ok = sum(1 for r in results if r["ok"])
        print(f"写回完成：{ok}/{len(results)} 成功（回读已绕开 LiteSpeed 缓存）")
        for r in results:
            if not r["ok"]:
                print(f"  ✗ {r['type']} {r['id']}: {r['error'][:200]}")
        payload["apply_results"] = results
        path = ai_suggest.save_draft("meta_applied", payload)
        print(f"结果已存: {path}")


def cmd_inventory(cfg, args):
    urls = read_urls(args.urls_file)
    payload = ai_suggest.run_inventory(cfg, urls, limit=args.limit,
                                       sleep=args.sleep,
                                       proxies=core.proxy_from_config(cfg))
    path = ai_suggest.save_draft("inventory", payload)
    s = payload["stats"]
    print(f"[inventory] URL {s['urls']} · 抓取成功 {s['ok']} · 失败 {s['failed']}"
          f" · 主题簇 {s['clusters']} · 合并候选 {s['merge_candidates']}"
          f" · 近重复 {s['heuristic_dupes']}")
    print(f"草稿: {path}")
    for c in payload["clusters"][:8]:
        print(f"  · {c.get('topic','')}（{len(c.get('urls') or [])}）")
    for m in payload["merge_candidates"][:8]:
        print(f"  ⇄ 合并: {m.get('merge_into','')} ← {m.get('keep','')}"
              f"（{m.get('reason','')[:60]}）")


def cmd_export(cfg, args):
    if args.draft:
        files = [Path(args.draft)]
        if not files[0].is_absolute():
            files = [ROOT / files[0]]
    else:
        files = sorted((ROOT / "data" / "ai_suggest").glob(f"{args.kind}_*.json"))
        files = [f for f in files if "applied" not in f.name and "manual" not in f.name]
    if not files:
        print(f"没找到 {args.kind} 草稿")
        return
    payload = ai_suggest.load_draft(str(files[-1]))
    out = ai_suggest.export_manual_table(args.kind, payload.get("items") or [])
    print(f"已导出 {out['rows']} 行：\n  MD : {out['markdown']}\n  CSV: {out['csv']}")


def main():
    p = argparse.ArgumentParser(description="AI 建议层（默认干跑，--apply 才写回）")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("alt", help="产品图 alt 扫描与 AI 起草")
    a.add_argument("--status", default="publish",
                   choices=["any", "publish", "draft", "pending", "private"])
    a.add_argument("--all", action="store_true",
                   help="连「弱 alt」（过短/文件名式/泛词）一起改；默认只补缺失")
    a.add_argument("--limit", type=int, default=0, help="只处理前 N 个产品（0=全部）")
    a.add_argument("--sleep", type=float, default=0.3, help="每次 AI 调用间隔秒")
    a.add_argument("--apply", action="store_true", help="生成后直接写回媒体库 alt")
    a.add_argument("--admin", action="store_true",
                   help="用管理员凭据（data/wp-admin-app.txt）写回，解决页面/产品权限不足")
    a.add_argument("--draft", default="", help="改用已有草稿（可配 --apply 写回）")
    a.set_defaults(func=cmd_alt)

    m = sub.add_parser("meta", help="WP 条目 meta description 扫描与 AI 起草")
    m.add_argument("--types", default="post,page,product",
                   help="逗号分隔：post,page,product")
    m.add_argument("--limit", type=int, default=0, help="只扫前 N 条（0=全部）")
    m.add_argument("--no-html", action="store_true",
                   help="不抓线上 HTML 兜底（只看 REST meta，速度快但可能漏判）")
    m.add_argument("--sleep", type=float, default=0.3)
    m.add_argument("--apply", action="store_true")
    m.add_argument("--admin", action="store_true",
                   help="用管理员凭据（data/wp-admin-app.txt）写回，解决页面/产品权限不足")
    m.add_argument("--draft", default="")
    m.set_defaults(func=cmd_meta)

    i = sub.add_parser("inventory", help="已发布页内容盘点 + AI 主题聚类（只读）")
    i.add_argument("--urls-file", default="data/published_urls.txt")
    i.add_argument("--limit", type=int, default=0)
    i.add_argument("--sleep", type=float, default=0.3)
    i.set_defaults(func=cmd_inventory)

    e = sub.add_parser("export", help="把草稿导成 Markdown/CSV，便于人工批量操作")
    e.add_argument("--kind", required=True, choices=["alt", "meta"])
    e.add_argument("--draft", default="", help="指定草稿文件（默认取最新同类型草稿）")
    e.set_defaults(func=cmd_export)

    args = p.parse_args()
    cfg = load_cfg()
    args.func(cfg, args)


if __name__ == "__main__":
    main()
