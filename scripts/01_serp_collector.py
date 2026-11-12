#!/usr/bin/env python3
"""① SERP 采集器
采集 Google 搜索结果 + People Also Ask，输出 Excel 原始数据表。
数据源：Serper.dev（免费 2500 次）
"""
import argparse
import json
import sys
import time
from pathlib import Path

import pandas as pd
import requests

SERPER_URL = "https://google.serper.dev/search"


def load_config():
    cfg_path = Path(__file__).parent.parent / "config.json"
    if not cfg_path.exists():
        sys.exit("缺少 config.json，请复制 config.example.json 并填写密钥")
    return json.loads(cfg_path.read_text(encoding="utf-8"))


def search(query, api_key, gl="us", hl="en", num=20):
    resp = requests.post(
        SERPER_URL,
        headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
        data=json.dumps({"q": query, "num": num, "gl": gl, "hl": hl}),
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()


def collect(queries, api_key, gl="us", hl="en"):
    rows = []
    for q in queries:
        print(f"采集: {q}")
        data = search(q, api_key, gl=gl, hl=hl)
        for r in data.get("organic", []):
            rows.append({
                "query": q,
                "type": "organic",
                "position": r.get("position"),
                "title": r.get("title", ""),
                "url": r.get("link", ""),
                "snippet": r.get("snippet", ""),
            })
        for paa in data.get("peopleAlsoAsk", []):
            rows.append({
                "query": q,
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
    parser.add_argument("--queries", nargs="+", required=True, help="检索查询列表")
    parser.add_argument("--output", default="data/serp_raw.xlsx")
    parser.add_argument("--gl", default="us", help="Google 国家/地区代码")
    parser.add_argument("--hl", default="en", help="Google 语言代码")
    args = parser.parse_args()

    cfg = load_config()
    api_key = cfg.get("serper_api_key")
    if not api_key:
        sys.exit("config.json 缺少 serper_api_key，请去 https://serper.dev 注册")

    df = collect(args.queries, api_key, gl=args.gl, hl=args.hl)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    df.to_excel(out, index=False)
    print(f"已保存 {len(df)} 条 → {out}")


if __name__ == "__main__":
    main()
