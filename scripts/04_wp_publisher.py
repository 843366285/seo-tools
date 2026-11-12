#!/usr/bin/env python3
"""④ WordPress 发布器
通过 WordPress REST API 发布 Markdown 文章。

前置：WordPress 5.6+，后台生成「应用密码」
（用户 → 个人资料 → 应用密码 → 添加新密码）
"""
import argparse
import base64
import json
import re
import sys
from pathlib import Path

import requests


def md_to_html(md_text):
    """极简 Markdown → HTML（标题/段落/列表/链接/粗体）"""
    html = md_text
    html = re.sub(r"^### (.+)$", r"<h3>\1</h3>", html, flags=re.M)
    html = re.sub(r"^## (.+)$", r"<h2>\1</h2>", html, flags=re.M)
    html = re.sub(r"^# (.+)$", r"<h1>\1</h1>", html, flags=re.M)
    html = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", html)
    html = re.sub(r"\[(.+?)\]\((.+?)\)", r'<a href="\2">\1</a>', html)

    out = []
    for line in html.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith(("<h", "<ul", "<li")):
            out.append(line)
        elif stripped.startswith("- "):
            out.append(f"<li>{stripped[2:]}</li>")
        else:
            out.append(f"<p>{stripped}</p>")
    return "\n".join(out)


def load_config():
    cfg_path = Path(__file__).parent.parent / "config.json"
    if not cfg_path.exists():
        sys.exit("缺少 config.json")
    return json.loads(cfg_path.read_text(encoding="utf-8"))


def publish(title, content_html, cfg, status="draft", category_id=None):
    wp_url = cfg["wp_url"].rstrip("/") + "/wp-json/wp/v2/posts"
    creds = base64.b64encode(
        f"{cfg['wp_user']}:{cfg['wp_app_password']}".encode()
    ).decode()
    payload = {"title": title, "content": content_html, "status": status}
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
    args = parser.parse_args()

    cfg = load_config()
    if not cfg.get("wp_user") or not cfg.get("wp_app_password"):
        sys.exit("config.json 缺少 wp_user / wp_app_password")

    md = Path(args.file).read_text(encoding="utf-8")
    title = args.title or md.split("\n")[0].lstrip("# ").strip()
    content_html = md_to_html(md)

    result = publish(title, content_html, cfg, status=args.status, category_id=args.category_id)
    print(f"已发布：{result['link']}")
    print(f"状态：{result['status']}")


if __name__ == "__main__":
    main()
