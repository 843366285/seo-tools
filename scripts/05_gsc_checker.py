#!/usr/bin/env python3
"""⑤ Google Search Console 收录查询
查询 URL 是否被 Google 收录、排名情况。

前置：Google Cloud Console 创建服务账号，下载 JSON 凭据，
     放到项目根目录（默认 gsc_credentials.json），
     并在 GSC 里把该服务账号邮箱加为属性用户。
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))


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
    if not creds_path.exists():
        sys.exit(f"缺少 GSC 凭据文件：{creds_path}")

    return core.check_index(
        url,
        cfg.get("gsc_site_url", "sc-domain:fitfeverwear.com"),
        str(creds_path),
        proxies=core.proxy_from_config(cfg),
    )


def main():
    parser = argparse.ArgumentParser(description="GSC 收录查询")
    parser.add_argument("--url", required=True, help="要查询的 URL")
    args = parser.parse_args()

    cfg = load_config()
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


if __name__ == "__main__":
    main()
