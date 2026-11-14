#!/usr/bin/env python3
"""④ WordPress 发布器
通过 WordPress REST API 发布 Markdown 文章。

前置：WordPress 5.6+，后台生成「应用密码」
（用户 → 个人资料 → 应用密码 → 添加新密码）
"""
import argparse
import base64
import json
import sys
from pathlib import Path

import requests

# 复用 core 的完整 Markdown → HTML（表格/引用/图片/有序列表/嵌套列表）
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import md_to_html


def load_config():
    cfg_path = Path(__file__).parent.parent / "config.json"
    if not cfg_path.exists():
        sys.exit("缺少 config.json")
    return json.loads(cfg_path.read_text(encoding="utf-8"))


def publish(title, content_html, cfg, status="draft", category_id=None,
            jsonld_scripts=None):
    """发布到 WordPress。jsonld_scripts 会拼在正文最前面。"""
    wp_url = cfg["wp_url"].rstrip("/") + "/wp-json/wp/v2/posts"
    creds = base64.b64encode(
        f"{cfg['wp_user']}:{cfg['wp_app_password']}".encode()
    ).decode()
    content = content_html
    if jsonld_scripts:
        content = "\n".join(jsonld_scripts) + "\n" + content
    payload = {"title": title, "content": content, "status": status}
    if category_id:
        payload["categories"] = [category_id]
    resp = requests.post(
        wp_url,
        headers={"Authorization": f"Basic {creds}", "Content-Type": "application/json"},
        json=payload,
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()


def main():
    parser = argparse.ArgumentParser(description="WordPress 发布器")
    parser.add_argument("--file", required=True, help="Markdown 文件路径")
    parser.add_argument("--title", default=None, help="标题（默认取文件首行）")
    parser.add_argument("--status", default="draft", choices=["draft", "publish"])
    parser.add_argument("--category-id", type=int, default=None)
    parser.add_argument("--url", default=None, help="文章前台 URL（用于生成 JSON-LD）")
    args = parser.parse_args()

    cfg = load_config()
    if not cfg.get("wp_user") or not cfg.get("wp_app_password"):
        sys.exit("config.json 缺少 wp_user / wp_app_password")

    md = Path(args.file).read_text(encoding="utf-8")
    title = args.title or md.split("\n")[0].lstrip("# ").strip()
    content_html = md_to_html(md, strip_h1=True)

    # 有 URL 时自动生成 Article/FAQ/Breadcrumb 结构化数据
    jsonld_scripts = None
    if args.url:
        from core import build_jsonld
        built = build_jsonld(title, md, args.url, site_url=cfg.get("wp_url"))
        jsonld_scripts = built.get("scripts")
        if jsonld_scripts:
            print(f"已附加 {len(jsonld_scripts)} 个 JSON-LD 脚本")

    result = publish(title, content_html, cfg, status=args.status,
                     category_id=args.category_id, jsonld_scripts=jsonld_scripts)
    print(f"已发布：{result['link']}")
    print(f"状态：{result['status']}")


if __name__ == "__main__":
    main()
