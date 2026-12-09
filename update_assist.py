"""🔁 旧文更新工作台：AI 修订草稿（人工核对后才落为 WP 草稿）。

定位：**只起草，不自动上线**。流程：
  队列项（url+reason）→ 拉取 WP 原文 → AI 产出修订稿（Markdown）→ 人工核对
  → 「存为 WP 草稿」（PUT 回原条目，status=draft，不直接发布）→ 人工在后台再审再发。

用法（CLI）：
  python update_assist.py draft --url https://... [--reason "..."]
  python update_assist.py publish --draft data/update_drafts/xxx.json
  python update_assist.py list
"""
import argparse
import json
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlparse

import core

DRAFT_DIR = core.BASE_DIR / "data" / "update_drafts"


def _wp(cfg):
    url = (cfg.get("wp_url") or "").strip()
    user = (cfg.get("wp_user") or "").strip()
    pwd = (cfg.get("wp_app_password") or "").strip()
    if not (url and user and pwd):
        raise RuntimeError("请先在「配置」页填写 WordPress 信息")
    return url, user, pwd


def fetch_page(url, cfg):
    """按 slug 从 WP REST 查原文（posts/pages/product），返回 {type,id,title,link,html}。"""
    base, user, pwd = _wp(cfg)
    slug = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
    if not slug:
        raise RuntimeError(f"无法从 URL 解析 slug: {url}")
    for typ in ("posts", "pages", "product"):
        try:
            r = core.wp_request(
                "GET", base, user, pwd,
                f"/wp/v2/{typ}?slug={quote(slug)}&_fields=id,slug,title,link,content",
                proxies=None)
        except Exception:
            continue
        if isinstance(r, list) and r:
            it = r[0]
            return {
                "type": typ, "id": it.get("id"),
                "title": (it.get("title") or {}).get("rendered", ""),
                "link": it.get("link"), "html": (it.get("content") or {}).get("rendered", ""),
            }
    raise RuntimeError(f"WordPress 里找不到该页面: {url}")


SYSTEM_PROMPT = (
    "You are the editor of fitfeverwear.com, a US-market sports bra / yoga wear brand. "
    "Revise the article body to improve accuracy, structure and usefulness. Rules:\n"
    "- Keep the original topic and angle; do NOT invent numbers, certifications, prices, "
    "MOQ or testimonials. If unsure, write [confirm: ...] placeholder.\n"
    "- Output Markdown: keep/improve H2 sections, add at most 2 new H2 sections where "
    "clearly needed (e.g. care guide, sizing), and a FAQ section only if source questions exist.\n"
    "- Preserve any existing internal-link placeholders like [link to product page].\n"
    "- Length target 1200–1800 words.\n"
    "Reply with ONLY the revised Markdown, no preamble."
)


def build_update_draft(url, cfg, reason=""):
    """拉原文 + AI 修订 → 返回 payload（不落盘；调用方 save_draft）。"""
    page = fetch_page(url, cfg)
    ai = core.resolve_ai_config(cfg)
    if not ai["api_key"]:
        raise RuntimeError("未配置 AI API Key")
    prompt = (f"Revision request/reason: {reason or '（未提供，做常规刷新）'}\n\n"
              f"Original title: {page['title']}\n"
              f"URL: {page['link']}\n\n"
              f"Original content (HTML):\n{page['html'][:14000]}")
    import ai_suggest
    md = ai_suggest.ai_chat(cfg, SYSTEM_PROMPT, prompt, temperature=0.3, timeout=180)
    md = (md or "").strip()
    if md.startswith("```"):
        md = re.sub(r"^```[a-zA-Z]*\n|\n```$", "", md).strip()
    return {
        "kind": "update", "url": page["link"] or url,
        "source_type": page["type"], "source_id": page["id"],
        "title": page["title"], "reason": reason[:300],
        "original_html_len": len(page["html"]),
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "draft_md": md,
    }


def save_draft(payload):
    DRAFT_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M")
    name = re.sub(r"[^a-z0-9]+", "_", (payload.get("url") or "page").lower())[:60].strip("_")
    path = DRAFT_DIR / f"{name}_{ts}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path = path.with_suffix(".md")
    md_path.write_text(payload.get("draft_md") or "", encoding="utf-8")
    return {"path": str(path), "md_path": str(md_path)}


def list_drafts(limit=20):
    out = []
    for p in sorted(DRAFT_DIR.glob("*.json"), key=lambda x: x.stat().st_mtime,
                    reverse=True)[:limit]:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        out.append({"path": str(p), "name": p.name, "url": d.get("url", ""),
                    "title": d.get("title", ""), "created_at": d.get("created_at", ""),
                    "reason": d.get("reason", "")})
    return out


def publish_as_draft(draft_path, cfg):
    """把修订稿写回原 WP 条目（status=draft，绝不直接发布）。"""
    d = json.loads(Path(draft_path).read_text(encoding="utf-8"))
    base, user, pwd = _wp(cfg)
    typ = d.get("source_type") or "posts"
    pid = d.get("source_id")
    if not pid:
        raise RuntimeError("草稿缺少 source_id，无法回填")
    html = core.md_to_html(d.get("draft_md") or "", strip_h1=False)
    payload = {"content": html, "status": "draft"}
    # 普通凭据改不了管理员文章时，回落管理员应用密码（仅此处使用）
    try:
        r = core.wp_request("POST", base, user, pwd, f"/wp/v2/{typ}/{pid}",
                            payload, proxies=None)
    except RuntimeError as e:
        ac = None
        try:
            import ai_suggest
            ac = ai_suggest.admin_cfg(cfg)
        except Exception:
            ac = None
        if not ac:
            raise
        r = core.wp_request("POST", base, ac.get("wp_user"), ac.get("wp_app_password"),
                            f"/wp/v2/{typ}/{pid}", payload, proxies=None)
    return {"ok": True, "id": pid, "link": d.get("url"),
            "status": "draft", "wp_status": r.get("status")}


def main():
    ap = argparse.ArgumentParser(description="旧文更新 AI 修订草稿（不自动发布）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("draft")
    d.add_argument("--url", required=True)
    d.add_argument("--reason", default="")
    p = sub.add_parser("publish")
    p.add_argument("--draft", required=True)
    l = sub.add_parser("list")
    args = ap.parse_args()

    cfg = json.loads((core.BASE_DIR / "config.json").read_text(encoding="utf-8"))
    if args.cmd == "list":
        for it in list_drafts():
            print(f"{it['name']}  {it['created_at']}  {it['url']}")
        return
    if args.cmd == "draft":
        payload = build_update_draft(args.url, cfg, args.reason)
        s = save_draft(payload)
        print(f"已起草 → {s['path']}")
        print(f"预览 md → {s['md_path']}")
    elif args.cmd == "publish":
        print(json.dumps(publish_as_draft(args.draft, cfg), ensure_ascii=False))


if __name__ == "__main__":
    main()
