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
    result = resp.json()
    # 发布成功后登记到已发布清单，供 ⑤ 收录检查 / 流水线基线使用
    # （与 core.publish_article、Web ⑤ 面板口径一致；之前 CLI 路径漏了这步）
    try:
        import core
        # 与 core.publish_article / Web 面板口径一致：仅正式发布才登记，
        # 草稿对外不可抓取，登记只会让收录检查长期误报。
        if (status or "").lower() == "publish":
            if core.register_published_url(result.get("link")):
                print(f"已登记 published_urls.txt：{result.get('link')}")
            written, scored = core.write_url_to_scored(
                result.get("link"), title=locals().get("title")
            )
            if written:
                print(f"已回写评分表「已发布URL」列：{scored}")
        else:
            print("草稿未登记（转 publish 后自动补登）")
    except Exception as e:
        print(f"⚠ 登记/回写失败（不影响发布）：{e}")
    return result


def main():
    parser = argparse.ArgumentParser(description="WordPress 发布器")
    parser.add_argument("--file", required=True, help="Markdown 文件路径")
    parser.add_argument("--title", default=None, help="标题（默认取文件首行）")
    parser.add_argument("--status", default="draft", choices=["draft", "publish"])
    parser.add_argument("--category-id", type=int, default=None)
    parser.add_argument("--url", default=None, help="文章前台 URL（用于生成 JSON-LD）")
    parser.add_argument("--schema", default=None, choices=["faq", "all", "none"],
                        help="注入的 JSON-LD 类型：faq=仅 FAQPage（默认，Rank Math 已输出 Article/Breadcrumb，避免重复）；"
                             "all=Article+FAQ+Breadcrumb（旧行为）；none=不注入")
    args = parser.parse_args()

    cfg = load_config()
    if not cfg.get("wp_user") or not cfg.get("wp_app_password"):
        sys.exit("config.json 缺少 wp_user / wp_app_password")

    md = Path(args.file).read_text(encoding="utf-8")
    title = args.title or md.split("\n")[0].lstrip("# ").strip()
    content_html = md_to_html(md, strip_h1=True)

    # 有 URL 时自动生成结构化数据。
    # 默认仅注入 FAQPage：站点装了 Rank Math，已输出 Article(BlogPosting)/BreadcrumbList/
    # Organization/WebSite，再注入 Article/Breadcrumb 会导致 RRT 报「Articles: 2 valid items」。
    jsonld_scripts = None
    if args.url:
        from core import build_jsonld
        mode = args.schema or "faq"
        schema_types = {"faq": ["FAQPage"], "all": None, "none": []}[mode]
        built = build_jsonld(title, md, args.url, site_url=cfg.get("wp_url"),
                             author_url=cfg.get("wp_author_url") or None,
                             publisher_logo=cfg.get("wp_publisher_logo") or None,
                             schema_types=schema_types)
        jsonld_scripts = built.get("scripts")
        if jsonld_scripts:
            print(f"已附加 {len(jsonld_scripts)} 个 JSON-LD 脚本（模式 {mode}）")

    result = publish(title, content_html, cfg, status=args.status,
                     category_id=args.category_id, jsonld_scripts=jsonld_scripts)
    print(f"已发布：{result['link']}")
    print(f"状态：{result['status']}")


if __name__ == "__main__":
    main()
