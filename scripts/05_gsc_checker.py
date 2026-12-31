#!/usr/bin/env python3
"""⑤ Google Search Console 收录查询
查询 URL 是否被 Google 收录、排名情况。

加了 `--funnel` 后兼做页面级漏斗：每个页面的曝光/点击/CTR/排名 + 带来流量的 Top 查询，
落成 data/gsc_page_funnel.xlsx。这一步不依赖 GA4——GSC 数据本来就在手，
回答的是「哪个页面拿到了曝光却没拿到点击」，比单看总量有用。

前置：Google Cloud Console 创建服务账号，下载 JSON 凭据，
     放到项目根目录（默认 gsc_credentials.json），
     并在 GSC 里把该服务账号邮箱加为属性用户。
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import telemetry  # noqa: E402


def load_config():
    cfg_path = Path(__file__).parent.parent / "config.json"
    if not cfg_path.exists():
        sys.exit("缺少 config.json")
    return json.loads(cfg_path.read_text(encoding="utf-8"))


def check_index(url, cfg):
    import core

    creds_path = (
        Path(__file__).parent.parent / cfg.get("gsc_credentials_path", "gsc_credentials.json")
    )
    if not core.gsc_creds_available(str(creds_path)):
        sys.exit("缺少 GSC 凭据（OAuth token 或服务账号文件均不存在）")

    return core.check_index(
        url,
        cfg.get("gsc_site_url", "sc-domain:fitfeverwear.com"),
        str(creds_path),
        proxies=core.proxy_from_config(cfg),
    )


def main():
    parser = argparse.ArgumentParser(description="GSC 收录查询 / 页面级漏斗")
    parser.add_argument("--url", help="要查询收录状态的 URL")
    parser.add_argument("--funnel", action="store_true",
                        help="生成页面级漏斗（曝光/点击/CTR/判断/Top 查询）")
    parser.add_argument("--days", type=int, default=28, help="漏斗时间窗口（默认 28 天）")
    parser.add_argument("--output", default=None, help="漏斗 xlsx 输出路径")
    args = parser.parse_args()

    if not args.url and not args.funnel:
        parser.error("需要 --url（单 URL 收录）或 --funnel（页面级漏斗）")

    import core

    core.ensure_license()

    cfg = load_config()
    if args.funnel:
        site_url, cred_path, proxies = (
            cfg.get("gsc_site_url", "sc-domain:fitfeverwear.com"),
            str(Path(__file__).parent.parent /
                cfg.get("gsc_credentials_path", "gsc_credentials.json")),
            core.proxy_from_config(cfg),
        )
        if not Path(cred_path).exists():
            sys.exit(f"缺少 GSC 凭据文件：{cred_path}")
        rows = core.get_page_funnel(site_url, cred_path, proxies,
                                    days=args.days)
        if not rows:
            totals = core.gsc_impression_totals(site_url, cred_path, proxies, days=180)
            print(f"最近 {args.days} 天没有页面级数据。")
            print(f"  接口正常（已连上 GSC），但属性最近 {totals['days']} 天"
                  f"总曝光 {totals['impressions']}、点击 {totals['clicks']}。")
            print("  → 这不是代码问题：站点还没拿到任何搜索展示（未收录/未排名）。"
                  "先把页面搞进索引，漏斗等有曝光后自然会有行。")
            return
        out = core.save_page_funnel(rows, args.output, days=args.days)
        print(f"最近 {args.days} 天 · {len(rows)} 个页面 → {out}\n")
        print(f"{'点击':>5} {'曝光':>7} {'CTR%':>6} {'排名':>5}  页面 / 判断")
        for r in rows[:20]:
            print(f"{r['clicks']:>5} {r['impressions']:>7} {r['ctr']:>6.2f} "
                  f"{r['position']:>5.1f}  {r['url']}")
            if r["diagnosis"]:
                print(f"{'':>28}  └ {r['diagnosis']}")
            if r["top_queries"]:
                print(f"{'':>28}  └ 词：{' / '.join(r['top_queries'][:3])}")
        telemetry.safe_emit("gsc.query", len(rows), {"scope": "funnel"})
        return

    result = check_index(args.url, cfg)
    status = result.get("indexStatus", result)

    print(f"URL: {args.url}")
    print(f"  收录判定: {status.get('verdict', 'N/A')}")
    print(f"  可索引性: {status.get('indexability', 'N/A')}")
    if status.get("coverageState"):
        print(f"  覆盖状态: {status['coverageState']}")
    if status.get("lastCrawlTime"):
        print(f"  上次抓取: {status['lastCrawlTime']}")
    if result.get("inspectionLink"):
        print(f"  GSC 检查页: {result['inspectionLink']}")
    telemetry.safe_emit("gsc.query", 1, {"scope": "single"})


if __name__ == "__main__":
    main()
