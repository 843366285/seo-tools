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


def load_config():
    cfg_path = Path(__file__).parent.parent / "config.json"
    if not cfg_path.exists():
        sys.exit("缺少 config.json")
    return json.loads(cfg_path.read_text(encoding="utf-8"))


def check_index(url, cfg):
    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    creds_path = (
        Path(__file__).parent.parent / cfg.get("gsc_credentials_path", "gsc_credentials.json")
    )
    if not creds_path.exists():
        sys.exit(f"缺少 GSC 凭据文件：{creds_path}")

    creds = service_account.Credentials.from_service_account_file(
        str(creds_path),
        scopes=["https://www.googleapis.com/auth/webmasters.readonly"],
    )
    service = build("searchconsole", "v1", credentials=creds)
    resp = (
        service.urlInspection()
        .index()
        .inspect(
            body={
                "inspectionUrl": url,
                "siteUrl": cfg.get("gsc_site_url", "sc-domain:fitfeverwear.com"),
                "languageCode": "en",
            }
        )
        .execute()
    )
    return resp["inspectionResult"]["indexStatusResult"]


def main():
    parser = argparse.ArgumentParser(description="GSC 收录查询")
    parser.add_argument("--url", required=True, help="要查询的 URL")
    args = parser.parse_args()

    cfg = load_config()
    result = check_index(args.url, cfg)

    print(f"URL: {args.url}")
    print(f"  收录判定: {result.get('verdict', 'N/A')}")
    print(f"  可索引性: {result.get('indexability', 'N/A')}")
    if result.get("coverageState"):
        print(f"  覆盖状态: {result['coverageState']}")
    if result.get("lastCrawlTime"):
        print(f"  上次抓取: {result['lastCrawlTime']}")


if __name__ == "__main__":
    main()
