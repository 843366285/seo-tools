#!/usr/bin/env python3
"""⑰ 社群运营 CLI：Reddit 截流/标题/回复/发布/引用审计/引蜘蛛 + FB 群组草稿。

对应站点运营方《Reddit 双向反哺》SOP（2026-12 截图）：
  prospects  每日截流：site:reddit.com 找高热度可回复帖（只读采集，无 AI）
  titles     把已发布文章 SEO 标题改写成 Reddit 原生讨论体 + 摘要（AI，只出草稿）
  reply      对候选帖生成三段式高赞回复草稿（AI，含版面手册注入 + 合规 lint）
  post       把一篇文章转成 Reddit 首帖草稿（默认干跑；--register 记台账；
             --submit 需自建 App 凭据且仅限自用版面，尚未实测）
  audit      审计已发布文章是否落实 SKILL「第 1 屏真实来源引用」
  spider     引蜘蛛闭环：台账「已发」Reddit 帖 → 内链/Embed + GSC + X/Pinterest 清单
  fb-list    查看 Facebook 群组名录（截图②）
  fb-draft   生成 FB 群组帖草稿（AI，80-200 词，正文不带链接，人工发布）

用法：
  python scripts/20_reddit_ops.py prospects [--limit 30] [--max-age-days 400]
                                        [--playbook] [--subreddits ABraThatFits,running]
  python scripts/20_reddit_ops.py titles [--urls-file data/published_urls.txt] [--url ...]
  python scripts/20_reddit_ops.py reply --prospects data/reddit/prospects_xxx.json --top 3
  python scripts/20_reddit_ops.py post --source <URL|md> --subreddit fitfever --campaign slug
  python scripts/20_reddit_ops.py audit [--urls-file data/published_urls.txt]
  python scripts/20_reddit_ops.py spider [--redo]
  python scripts/20_reddit_ops.py fb-list
  python scripts/20_reddit_ops.py fb-draft --group "Running Moms" --source <URL|md|主题句>
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import core  # noqa: E402
import reddit_growth as rg  # noqa: E402


def load_cfg():
    try:
        return json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    except Exception as e:
        print(f"读取 config.json 失败: {e}", file=sys.stderr)
        sys.exit(2)


def read_lines(path):
    p = Path(path)
    if not p.is_absolute():
        p = ROOT / p
    if not p.exists():
        sys.exit(f"✗ 找不到文件：{p}")
    return [l.strip() for l in p.read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.strip().startswith("#")]


def read_queries_file(path):
    p = Path(path)
    if not p.is_absolute():
        p = ROOT / p
    return [l.strip() for l in p.read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.strip().startswith("#")]


def cmd_prospects(cfg, args):
    proxies = core.proxy_from_config(cfg)
    queries = read_queries_file(args.queries_file) if args.queries_file else None
    subreddits = [s.strip() for s in (args.subreddits or "").split(",") if s.strip()]
    if args.playbook or subreddits:
        if queries:
            print("提示：已指定 --queries-file，忽略 --playbook/--subreddits")
        else:
            queries = rg.playbook_queries(subreddits or None)
            print(f"[prospects] 版面手册检索式 {len(queries)} 条"
                  f"（版面：{', '.join(subreddits) if subreddits else '全部'}）")
    payload = rg.run_prospects(cfg, queries=queries, limit=args.limit,
                               gl=args.gl, hl=args.hl, proxies=proxies,
                               max_age_days=args.max_age_days)
    path = rg.save_json("prospects", payload)
    s = payload["stats"]
    print(f"[prospects] 原始 {s['raw']} · 去重 {s['unique']} · 保留 {s['kept']}"
          f" · 超龄剔除 {s.get('dropped_stale', 0)}"
          f" · 出错 {s['errors']}"
          + (f" · 时效窗口 {s['max_age_days']} 天" if s.get("max_age_days") else ""))
    print(f"草稿: {path}")
    for it in payload["items"][:args.show]:
        stats = []
        if it.get("points") is not None:
            stats.append(f"{it['points']} points")
        if it.get("comments") is not None:
            stats.append(f"{it['comments']} comments")
        if it.get("age_hint"):
            stats.append(it["age_hint"])
        print(f"  #{it['rank']} [{it['score']}] r/{it['subreddit']} "
              f"{('· ' + ' · '.join(stats)) if stats else ''}\n"
              f"      {it['title'][:100]}\n      {it['url']}")


def cmd_titles(cfg, args):
    proxies = core.proxy_from_config(cfg)
    urls = []
    if args.url:
        urls.append(args.url)
    elif args.urls_file:
        urls = read_lines(args.urls_file)
    else:
        urls = read_lines("data/published_urls.txt")
    if not urls:
        sys.exit("✗ 没有可用 URL（--url 或 --urls-file）")
    payload = rg.run_title_rewrites(cfg, urls, limit=args.limit, sleep=args.sleep,
                                    proxies=proxies)
    path = rg.save_json("reddit_titles", payload)
    s = payload["stats"]
    print(f"[titles] URL {s['urls']} · 成功 {s['ok']} · 出错 {s['errors']}")
    print(f"草稿: {path}")
    for it in payload["items"]:
        flag = "✓" if it["status"] == "ok" else f"✗ {it.get('error','')[:80]}"
        print(f"  · {it['url'][:70]}\n    原: {(it['original_title'] or '')[:90]}")
        if it.get("reddit_title"):
            print(f"    改: {it['reddit_title']}")
        if flag != "✓":
            print(f"    {flag}")


def cmd_reply(cfg, args):
    p = Path(args.prospects)
    if not p.is_absolute():
        p = ROOT / p
    data = json.loads(p.read_text(encoding="utf-8"))
    items = data.get("items") or []
    payload = rg.run_reply_drafts(cfg, items, top_n=args.top)
    out = rg.save_json("reddit_replies", payload)
    st = payload["stats"]
    print(f"[reply] 已起草 {st['ok']}/{st['total']} 条"
          f" · lint 未过 {st['lint_failed']} 条")
    print(f"草稿: {out}")
    for it in payload["items"]:
        print(f"\n  · r/{it['subreddit']} {it['title'][:80]}")
        print(f"    {it['url']}")
        body = it.get("reply") or f"[出错] {it.get('error','')[:150]}"
        for line in body.splitlines():
            print(f"    | {line}")
        lint = it.get("lint")
        if lint and not lint["ok"]:
            print(f"    ⚠️ lint：{'；'.join(lint['issues'])}（发布前必须改）")
        elif lint:
            print(f"    ✓ lint：{lint['word_count']} 词，无链接/价格/私信引导")


def cmd_post(cfg, args):
    proxies = core.proxy_from_config(cfg)
    if not args.draft_file and not args.source:
        sys.exit("✗ 需要 --source（文章 URL/本地 md）或 --draft-file（复用草稿）")
    if args.draft_file:
        p = Path(args.draft_file)
        if not p.is_absolute():
            p = ROOT / p
        draft = json.loads(p.read_text(encoding="utf-8"))
        print(f"[post] 复用已有草稿（不重新生成）: {p}")
    else:
        draft = rg.build_post_draft(cfg, args.source, subreddit=args.subreddit,
                                    mode=args.mode, campaign=args.campaign,
                                    proxies=proxies)
        path = rg.save_json("reddit_post_draft", draft)
        print(f"[post] 草稿: {path}")
    print(f"  目标: r/{draft['subreddit']} · 模式: {draft['mode']}")
    print(f"  标题: {draft['post_title']}")
    print(f"  正文:\n{draft['post_body']}")
    if draft.get("disclosure"):
        print(f"  披露行（如正文未含请补上）: {draft['disclosure']}")
    if draft.get("link"):
        print(f"  带 UTM 链接: {draft['link']}")
    if args.register:
        row = rg.register_post_draft(draft)
        print(f"  已登记台账：{core.PLACEMENT_PATH.name}（状态=待发）")
    if args.submit:
        if not rg.is_own_venue(args.subreddit) and not args.allow_public:
            sys.exit(f"✗ 安全边界：--submit 仅限自用版面 {rg.REDDIT_OWN_VENUES}；"
                     "公共版请人工复制发布，或显式加 --allow-public。")
        app = rg.load_reddit_app()
        if not app:
            sys.exit("✗ 缺少 data/reddit-app.txt（client_id/client_secret/username/password）。\n"
                     "  该 API 路径尚未实测；请先单条小流量验证，并确认已阅读 Reddit 自动化规则。")
        body = draft["post_body"]
        if draft.get("disclosure") and draft["disclosure"].lower() not in body.lower():
            body = f"{body}\n\n{draft['disclosure']}"
        try:
            out = rg.submit_reddit_post(app, draft["subreddit"], draft["post_title"],
                                        mode=draft["mode"], link=draft.get("link", ""),
                                        body=body, allow_public=args.allow_public)
        except rg.RedditApiError as e:
            sys.exit(f"✗ Reddit 提交失败：{e}")
        print(f"  ⚠️ 已提交 Reddit：{json.dumps(out, ensure_ascii=False)[:300]}")
    else:
        print("  未加 --submit，未向 Reddit 发送任何请求。")


def cmd_audit(cfg, args):
    proxies = core.proxy_from_config(cfg)
    urls = read_lines(args.urls_file)
    payload = rg.audit_citations(urls, proxies=proxies)
    path = rg.save_json("citation_audit", payload)
    s = payload["stats"]
    print(f"[audit] URL {s['urls']} · 抓取成功 {s['ok']} · 含来源标记 {s['with_marker']}"
          f" · 落在第 1 屏 {s['first_screen']}")
    print(f"报告: {path}")
    for r in payload["items"]:
        icon = "✓" if r["first_screen"] else ("△" if r["has_marker"] else "✗")
        mark = ",".join(r["markers"]) if r["markers"] else (r["error"][:60] or "-")
        print(f"  {icon} {r['url'][:80]}  标记:{mark}")


def cmd_spider(cfg, args):
    """引蜘蛛闭环：台账已发 Reddit 帖 → 三件套行动清单。"""
    payload = rg.build_spider_checklist(urls_file=args.urls_file, redo=args.redo)
    out = rg.save_json("spider_checklist", payload)
    s = payload["stats"]
    print(f"[spider] 待办 {s['items']} · 跳过（无 post_url/已完成）{s['skipped']}"
          f" · 配对到文章 {s['articles_matched']}")
    print(f"清单: {out}")
    for it in payload["items"]:
        print(f"\n  · {it['topic'][:90]}")
        print(f"    原帖: {it['reddit_post']}")
        print(f"    内链文章: {it['matched_article'] or '（未配对，先补选题或手动指定）'}")
        print(f"    位置: {it['actions']['where']}")
        gsc = it["actions"]["gsc_request_indexing"]
        print(f"    GSC 请求收录: {gsc['urls'] or '—'}")
        for link in gsc.get("inspect_links") or []:
            print(f"      ↳ 一键直达: {link}")
        for c in it["actions"]["x_copy"]:
            if c:
                print(f"    X 文案: {c}")
        pin = it["actions"]["pinterest"]
        print(f"    Pinterest: 目标链接 {pin['destination_link'] or '—'} · 来源 {pin['source_link']}")
        print(f"    完成后: {it['actions']['mark_done']}")


def cmd_fb_list(cfg, args):
    data = rg.load_fb_groups()
    print(f"[fb-groups] 名录（更新于 {data.get('updated_at', '')}）")
    print(f"  来源: {data.get('source', '')}")
    for i, g in enumerate(data.get("groups") or [], 1):
        promo = f" · 推广日 {g['promo_day']}" if g.get("promo_day") else ""
        print(f"  {i}. {g['name']}（{g.get('niche', '')}）{promo}")
        print(f"     打法: {g.get('strategy', '')}")


def cmd_fb_draft(cfg, args):
    proxies = core.proxy_from_config(cfg)
    try:
        draft = rg.fb_group_draft(cfg, args.group, args.source, proxies=proxies)
    except ValueError as e:
        sys.exit(f"✗ {e}")
    path = rg.save_json("fb_group_draft", draft)
    print(f"[fb-draft] 群: {draft['group']}"
          + (f"（推广日 {draft['promo_day']}）" if draft.get("promo_day") else ""))
    print(f"草稿: {path}")
    lint = draft["lint"]
    flag = "✓" if lint["ok"] else f"⚠️ {'；'.join(lint['issues'])}"
    print(f"  lint: {flag}（{lint['word_count']} 词）")
    print(f"  正文:\n{draft['post_body'] or '[空稿]'}")
    if draft.get("first_comment"):
        print(f"  首条评论（仅有人问时放）: {draft['first_comment']}")
    print(f"  备注: {draft['note']}")
    if args.register:
        row = rg.register_fb_draft(draft, campaign=args.campaign)
        print(f"  已登记台账：{core.PLACEMENT_PATH.name}（状态=待发）")


def main():
    p = argparse.ArgumentParser(description="⑰ Reddit 运营（默认只读/干跑）")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("prospects", help="采集高热度可回复的 Reddit 公开帖")
    a.add_argument("--limit", type=int, default=30)
    a.add_argument("--show", type=int, default=15, help="终端打印前 N 条")
    a.add_argument("--queries-file", default="", help="自定义检索式文件（每行一条）")
    a.add_argument("--playbook", action="store_true",
                   help="改用版面手册定向检索式（截图①，默认全部版面）")
    a.add_argument("--subreddits", default="",
                   help="只跑指定版面的手册检索式，如 ABraThatFits,running")
    a.add_argument("--max-age-days", type=int, default=0,
                   help="只保留最近 N 天内发布/仍可回复的帖（after: + 结果侧过滤；0=不过滤，建议 400）")
    a.add_argument("--gl", default="us")
    a.add_argument("--hl", default="en")
    a.set_defaults(func=cmd_prospects)

    t = sub.add_parser("titles", help="AI 把 SEO 标题改写成 Reddit 原生讨论体")
    t.add_argument("--urls-file", default="data/published_urls.txt")
    t.add_argument("--url", default="", help="只处理单个 URL")
    t.add_argument("--limit", type=int, default=0)
    t.add_argument("--sleep", type=float, default=0.3)
    t.set_defaults(func=cmd_titles)

    r = sub.add_parser("reply", help="对候选帖起草三段式回复")
    r.add_argument("--prospects", required=True, help="prospects 草稿 JSON")
    r.add_argument("--top", type=int, default=3)
    r.set_defaults(func=cmd_reply)

    o = sub.add_parser("post", help="把文章转成 Reddit 首帖草稿（默认干跑）")
    o.add_argument("--source", default="", help="文章 URL 或本地 md 文件（--draft-file 时可省略）")
    o.add_argument("--subreddit", required=True, help="目标版面，如 fitfeverwear")
    o.add_argument("--mode", choices=["link", "text"], default="link")
    o.add_argument("--campaign", default="", help="UTM campaign（选题 slug）")
    o.add_argument("--register", action="store_true", help="登记到 ⑧ 投放台账")
    o.add_argument("--draft-file", default="",
                   help="复用已有首帖草稿 JSON（避免 AI 重新生成导致内容漂移）")
    o.add_argument("--submit", action="store_true",
                   help="真的发到 Reddit（需凭据；仅限自用版面，API 路径尚未实测）")
    o.add_argument("--allow-public", action="store_true",
                   help="允许 --submit 发公共版面（仍建议人工复制，别自动化群发）")
    o.set_defaults(func=cmd_post)

    u = sub.add_parser("audit", help="审计已发布文章的真实来源引用落实情况")
    u.add_argument("--urls-file", default="data/published_urls.txt")
    u.set_defaults(func=cmd_audit)

    sp = sub.add_parser("spider", help="引蜘蛛闭环：台账已发 Reddit 帖 → 三件套清单")
    sp.add_argument("--urls-file", default="data/published_urls.txt",
                    help="站内已发布 URL 清单（用于配对内链文章）")
    sp.add_argument("--redo", action="store_true",
                    help="忽略 [spider-done] 标记，全部重出")
    sp.set_defaults(func=cmd_spider)

    fl = sub.add_parser("fb-list", help="查看 Facebook 群组名录")
    fl.set_defaults(func=cmd_fb_list)

    fd = sub.add_parser("fb-draft", help="生成 FB 群组帖草稿（AI，人工发布）")
    fd.add_argument("--group", required=True, help="群名（见 fb-list）")
    fd.add_argument("--source", required=True, help="文章 URL / 本地 md / 一句主题")
    fd.add_argument("--campaign", default="fb-group-organic", help="UTM campaign（登记台账用）")
    fd.add_argument("--register", action="store_true", help="登记到 ⑧ 投放台账")
    fd.set_defaults(func=cmd_fb_draft)

    args = p.parse_args()
    cfg = load_cfg()
    args.func(cfg, args)


if __name__ == "__main__":
    main()
