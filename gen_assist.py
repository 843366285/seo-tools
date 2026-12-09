"""🚀 一键成稿：从评分表候选批量生成文章草稿（AI 起草，人工核查后才落 WP）。

定位：**只起草，不自动发布**。流程：
  评分表中「无已发布URL」的行 → 勾选 → AI 按渠道生成 Markdown → data/article_drafts/
  → 面板通读 → 「存为 WP 草稿」（publish_article status=draft，绝不直接发布）。

用法（CLI）：
  python gen_assist.py candidates            # 列出可成稿候选
  python gen_assist.py list                  # 历史成稿
"""
import argparse
import json
import re
from datetime import datetime
from pathlib import Path

import pandas as pd

import core

DRAFT_DIR = core.BASE_DIR / "data" / "article_drafts"


def _cols(df):
    def pick(*names):
        for n in names:
            if n in df.columns:
                return n
        return None
    return {
        "topic": pick("topic", "选题"),
        "keyword": pick("keyword", "关键词"),
        "channel": pick("渠道", "channel"),
        "url": pick("已发布URL", "已发布 URL"),
        "score": pick("加权得分", "加权得分"),
        "priority": pick("优先级"),
    }


def load_candidates(scored_path=None, limit=100):
    """列出「未发布（URL 列为空）」的选题行，按加权得分降序。"""
    path = Path(scored_path) if scored_path else core.find_scored_file()
    if not path or not Path(path).exists():
        raise RuntimeError("找不到评分表")
    df = pd.read_excel(path)
    c = _cols(df)
    if not c["topic"]:
        raise RuntimeError(f"{path.name} 缺少选题列")
    out = []
    for i, t in df[c["topic"]].items():
        topic = "" if t is None else str(t).strip()
        if not topic:
            continue
        url = ""
        if c["url"]:
            v = df.at[i, c["url"]]
            url = "" if pd.isna(v) else str(v).strip()
        if url:
            continue
        kw = ""
        if c["keyword"]:
            v = df.at[i, c["keyword"]]
            kw = "" if pd.isna(v) else str(v).strip()
        ch = core.DEFAULT_CHANNEL
        if c["channel"]:
            v = df.at[i, c["channel"]]
            ch = "" if pd.isna(v) else str(v).strip().lower() or core.DEFAULT_CHANNEL
        score = None
        if c["score"]:
            v = df.at[i, c["score"]]
            try:
                score = round(float(v), 2) if not pd.isna(v) else None
            except Exception:
                score = None
        pr = ""
        if c["priority"]:
            v = df.at[i, c["priority"]]
            pr = "" if pd.isna(v) else str(v).strip()
        out.append({
            "file": str(path), "row": int(i) + 2, "topic": topic,
            "keyword": kw, "channel": ch, "score": score, "priority": pr,
        })
    out.sort(key=lambda x: (x["score"] is None, -(x["score"] or 0)))
    return out[:max(1, int(limit))]


def _safe_slug(s, n=48):
    s = re.sub(r"[^a-z0-9]+", "_", (s or "").lower()).strip("_")
    return (s or "article")[:n]


def generate_drafts(cfg, rows):
    """逐条生成 Markdown 草稿；返回 (ok_items, errors)。"""
    ai = core.resolve_ai_config(cfg)
    if not ai["api_key"]:
        raise RuntimeError("未配置 AI API Key")
    DRAFT_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M")
    oks, errs = [], []
    for r in rows or []:
        try:
            topic = (r.get("topic") or "").strip()
            kw = (r.get("keyword") or "").strip() or topic
            if not topic:
                raise RuntimeError("缺少选题")
            md = core.generate_article(
                topic, kw, ai["api_key"], base_url=ai["base_url"],
                model=ai["model"], channel=(r.get("channel") or core.DEFAULT_CHANNEL))
            slug = _safe_slug(topic)
            stem = DRAFT_DIR / f"{slug}_{ts}"
            md_path = stem.with_suffix(".md")
            md_path.write_text(md or "", encoding="utf-8")
            meta = {
                "kind": "gen_draft", "topic": topic, "keyword": kw,
                "channel": r.get("channel") or core.DEFAULT_CHANNEL,
                "source_file": r.get("file", ""), "source_row": r.get("row"),
                "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "chars": len(md or ""), "md_path": str(md_path),
            }
            jpath = stem.with_suffix(".json")
            jpath.write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                             encoding="utf-8")
            oks.append({"meta": str(jpath), **meta})
        except Exception as e:
            errs.append({"row": r.get("row"), "topic": (r.get("topic") or "")[:60],
                         "error": core.friendly_error(e)})
    return oks, errs


def list_drafts(limit=30):
    out = []
    for p in sorted(DRAFT_DIR.glob("*.json"), key=lambda x: x.stat().st_mtime,
                    reverse=True)[:limit]:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        out.append({
            "meta": str(p), "name": p.stem.replace(".json", ""),
            "topic": d.get("topic", ""), "keyword": d.get("keyword", ""),
            "created_at": d.get("created_at", ""), "chars": d.get("chars", 0),
            "md_path": d.get("md_path", ""),
        })
    return out


def publish_draft(meta_path, cfg):
    """把草稿按原选题标题写为 WP 草稿（status=draft，绝不直接发布）。"""
    d = json.loads(Path(meta_path).read_text(encoding="utf-8"))
    md = Path(d["md_path"]).read_text(encoding="utf-8")
    return core.publish_article(
        d.get("topic") or d.get("keyword") or "Untitled",
        md, cfg.get("wp_url", ""), cfg.get("wp_user", ""),
        cfg.get("wp_app_password", ""), status="draft")


def main():
    ap = argparse.ArgumentParser(description="一键成稿（AI 起草 → 人工核查 → 草稿）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("candidates")
    sub.add_parser("list")
    args = ap.parse_args()
    if args.cmd == "list":
        for d in list_drafts():
            print(f"{d['name']}  {d['created_at']}  {d['chars']}字  {d['topic']}")
        return
    for c in load_candidates(limit=30):
        print(f"{c['priority']:>3} {str(c['score'] or '-'):>6}  "
              f"{c['channel']:<8} {c['topic'][:70]}")


if __name__ == "__main__":
    main()
