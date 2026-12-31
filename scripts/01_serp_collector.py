#!/usr/bin/env python3
"""① SERP 采集器
采集 Google 搜索结果 + People Also Ask，输出 Excel 原始数据表。
数据源：SerpBase / Serper.dev（由 config.json 的 serp_provider 决定）

两种输入方式：
  --seed + --mode   自动把种子关键词展开成 Google 检索式（dorks）
  --queries         直接给检索式列表（每行/每个参数一条，优先级更高）
"""
import argparse
import json
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))
import core  # noqa: E402
import telemetry  # noqa: E402


def load_config():
    cfg_path = Path(__file__).parent.parent / "config.json"
    if not cfg_path.exists():
        sys.exit("缺少 config.json，请复制 config.example.json 并填写密钥")
    return json.loads(cfg_path.read_text(encoding="utf-8"))


def collect(queries, api_key, gl="us", hl="en", provider=None):
    rows = []
    for q in queries:
        print(f"采集: {q}")
        platform = core.describe_platform(q)
        data = core.serp_search(q, api_key, gl=gl, hl=hl, provider=provider)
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
        time.sleep(1)
    return pd.DataFrame(rows)


def main():
    parser = argparse.ArgumentParser(description="SERP 采集器")
    parser.add_argument("--queries", nargs="+", help="显式检索式列表（优先于 --seed）")
    parser.add_argument("--seed", help="种子关键词，按 --mode 展开成 Google 检索式")
    parser.add_argument(
        "--mode",
        choices=["plain", "standard", "deep"],
        default="standard",
        help="--seed 的检索式展开模式（默认 standard）",
    )
    parser.add_argument("--competitor", help="竞品域名，deep 模式下追加 related: 检索式")
    parser.add_argument(
        "--channels",
        default=None,
        help="采集渠道，逗号分隔：google,facebook,reddit,quora（默认 google,reddit,quora）",
    )
    parser.add_argument("--dry-run", action="store_true", help="只打印检索式，不调用 API")
    parser.add_argument("--skip-done-seeds", action="store_true",
                        help="该 seed 已在 data/serp_seed_log.json 登记完成时直接跳过（省额度）")
    parser.add_argument("--output", default="data/serp_raw.xlsx")
    parser.add_argument("--gl", default="us", help="Google 国家/地区代码")
    parser.add_argument("--hl", default="en", help="Google 语言代码")
    args = parser.parse_args()

    core.ensure_license()

    if args.queries:
        queries = args.queries
    elif args.seed:
        channels = None
        if args.channels:
            channels = [c for c in args.channels.split(",") if c.strip()]
        queries = core.build_dork_queries(
            args.seed, mode=args.mode, competitor=args.competitor, channels=channels
        )
    else:
        sys.exit("请用 --seed 或 --queries 指定检索词")
    if not queries:
        sys.exit("检索式为空")

    if args.seed and args.skip_done_seeds and core.serp_seed_done(args.seed):
        print(f"⏭ seed「{args.seed}」已采集过（data/serp_seed_log.json），跳过；"
              f"要重采去掉 --skip-done-seeds 或删日志")
        return

    cfg = load_config()
    serp = core.resolve_serp_config(cfg)

    print(f"共 {len(queries)} 条检索式（预计消耗 {serp['name']} {len(queries)} 次调用）：")
    for q in queries:
        print(f"  [{core.describe_query(q)}] {q}")

    if args.dry_run:
        print("dry-run：未调用 API")
        return

    if not serp["api_key"]:
        site = "serpbase.dev" if serp["provider"] == "serpbase" else "serper.dev"
        sys.exit(f"config.json 缺少 {serp['key_field']}，请去 {site} 注册")

    df = collect(queries, serp["api_key"], gl=args.gl, hl=args.hl, provider=serp["provider"])
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_excel(out, index=False)
    print(f"已保存 {len(df)} 条 → {out}")
    if args.seed:
        core.mark_serp_seed_done(args.seed, len(queries), len(df), str(out))
    # 社交渠道经过 site: 校验，报告站外噪音量（不影响已保存数据）
    if "on_channel" in df.columns and len(df):
        org = df[df["type"] == "organic"]
        off = int((~org["on_channel"].fillna(True).astype(bool)).sum())
        if off:
            print(f"提示：{off}/{len(org)} 条 organic 结果为站外结果（on_channel=False），评分时会自动剔除")
    telemetry.safe_emit("serp.call", len(queries), {"rows": len(df), "seed": args.seed or ""})


if __name__ == "__main__":
    main()
