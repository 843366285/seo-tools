"""🤖 AI 评分预填（② 选题评分的傻瓜化助手）。

定位：**只建议，不代劳**。对评分表 D–J 八个维度给出 1–5 分建议 + 一句理由，
草稿落 data/ai_suggest/score_<ts>.json；人工在 Web 面板核对后点「应用空白项」，
且只填空单元格——已有的人工分永不被覆盖。

用法（CLI）：
  python score_assist.py suggest --limit 20          # 给未评分行起草建议
  python score_assist.py apply --draft <path>        # 应用空白项（人工核对后）
  python score_assist.py list                        # 列出历史草稿
"""
import argparse
import json
import re
from datetime import datetime
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook

import ai_suggest
import core


DIM_CRITERIA = {
    "受众相关": "目标受众（运动女性）是否真正关心；泛话题给低分",
    "痛点强度": "问题是否具体、痛、值得专门写一篇",
    "商业距离": "离「了解产品/询盘」有多近；纯科普远，购买意图近",
    "能力匹配": "品牌能否用真实产品/工艺接住，不能接住的给低分",
    "SEO/GEO潜力": "有搜索量且 AI 检索可见；PAA/竞品词需具体",
    "证据强度": "有真实评论/数据可支撑；空口概念给低分",
    "差异化": "与竞品内容区分度；同质化选题给低分",
    "渠道适配": "在该选题所属渠道（Google/Facebook/Reddit/Quora）的适配度",
}


def _cols(df):
    def pick(*names):
        for n in names:
            if n in df.columns:
                return n
        return None
    return {
        "topic": pick("topic", "选题"),
        "channel": pick("渠道", "channel"),
        "keyword": pick("keyword", "关键词"),
    }


def read_rows(path):
    """读评分表行为 [{row, topic, channel, keyword, filled}]（row 为 Excel 行号）。"""
    df = pd.read_excel(path)
    c = _cols(df)
    rows = []
    if not c["topic"]:
        return rows
    for i, t in df[c["topic"]].items():
        topic = "" if t is None else str(t).strip()
        if not topic:
            continue
        ch = ""
        kw = ""
        if c["channel"]:
            v = df.at[i, c["channel"]]
            ch = "" if pd.isna(v) else str(v).strip()
        if c["keyword"]:
            v = df.at[i, c["keyword"]]
            kw = "" if pd.isna(v) else str(v).strip()
        filled = sum(
            1 for name, _w in core.SCORE_COLS
            if name in df.columns and not pd.isna(df.at[i, name])
        )
        rows.append({
            "row": int(i) + 2, "topic": topic,
            "channel": ch or "Google 通用", "keyword": kw,
            "filled": filled,
        })
    return rows


SYSTEM_PROMPT = (
    "You are a senior SEO editor for a US-market activewear brand (fitfeverwear.com, "
    "sports bras / yoga wear / seamless sets). Score each candidate topic on 8 "
    "dimensions from 1 to 5. Be calibrated: 5 means excellent/rare, 3 average, 1 poor. "
    "Reply with ONLY a JSON array, one object per input item: "
    '{"i": <input index>, "scores": {"受众相关": int, "痛点强度": int, "商业距离": int, '
    '"能力匹配": int, "SEO/GEO潜力": int, "证据强度": int, "差异化": int, "渠道适配": int}, '
    '"reason": "<=60 chars, specific to this topic, English>"}'
)


def _user_prompt(items):
    dims = "\n".join(
        f"- {name}（权重 {int(w*100)}%）：{DIM_CRITERIA[name]}"
        for name, w in core.SCORE_COLS)
    lines = "\n".join(
        f'{{"i": {n}, "topic": {json.dumps(it["topic"], ensure_ascii=False)}, '
        f'"channel": {json.dumps(it["channel"], ensure_ascii=False)}, '
        f'"keyword": {json.dumps(it["keyword"], ensure_ascii=False)}}}'
        for n, it in enumerate(items))
    return (f"评分维度与打分口径：\n{dims}\n\n"
            f"待评条目（JSON 行）：\n{lines}\n\n"
            "按 SYSTEM 要求输出 JSON 数组，不要输出任何其他文字。")


def suggest_scored_rows(cfg, scored_path=None, limit=20, only_empty=True):
    """对评分表未评分（或全部）行起草 AI 建议；返回草稿 payload（不落盘由调用方决定）。"""
    path = Path(scored_path) if scored_path else core.find_scored_file()
    if not path or not Path(path).exists():
        raise RuntimeError("找不到评分表")
    path = Path(path)
    rows = read_rows(path)
    todo = [r for r in rows if (not only_empty) or r["filled"] == 0]
    todo = todo[:max(1, int(limit))] if limit else todo
    items = []
    raw_by_i = {}
    # 每批最多 10 条，控制单次上下文
    for start in range(0, len(todo), 10):
        batch = todo[start:start + 10]
        text = ai_suggest.ai_chat(cfg, SYSTEM_PROMPT, _user_prompt(batch),
                                  temperature=0.2, timeout=120)
        arr = ai_suggest.extract_json(text, "array") or []
        for obj in arr:
            try:
                raw_by_i[int(obj["i"]) + start] = obj
            except Exception:
                continue
    for n, it in enumerate(todo):
        obj = raw_by_i.get(n)
        if not obj:
            continue
        scores, bad = {}, False
        for name, _w in core.SCORE_COLS:
            v = obj.get("scores", {}).get(name)
            try:
                iv = int(v)
            except (TypeError, ValueError):
                bad = True
                break
            if not 1 <= iv <= 5:
                bad = True
                break
            scores[name] = iv
        if bad:
            continue
        items.append({
            "row": it["row"], "topic": it["topic"],
            "scores": scores, "reason": str(obj.get("reason") or "")[:120],
        })
    return {
        "kind": "score", "file": str(path),
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "total_candidates": len(rows), "suggested": len(items), "items": items,
    }


def apply_score_draft(draft_path, scored_path=None):
    """把草稿里的建议分写入空白评分格；已有分数不动。返回统计。"""
    draft = json.loads(Path(draft_path).read_text(encoding="utf-8"))
    path = Path(scored_path) if scored_path else Path(draft.get("file") or "")
    if not path.exists():
        raise RuntimeError(f"找不到评分表: {path}")
    wb = load_workbook(path)
    ws = wb.active
    header = {str(c.value).strip(): idx for idx, c in enumerate(ws[1], start=1)}
    written = skipped = 0
    details = []
    for it in draft.get("items") or []:
        r = int(it.get("row") or 0)
        if r < 2 or r > ws.max_row:
            continue
        row_wrote = []
        for name, _w in core.SCORE_COLS:
            col = header.get(name)
            if not col:
                continue
            cell = ws.cell(row=r, column=col)
            cur = cell.value
            if cur is not None and str(cur).strip() != "":
                skipped += 1
                continue
            v = (it.get("scores") or {}).get(name)
            if v is None:
                continue
            cell.value = int(v)
            written += 1
            row_wrote.append(name)
        if row_wrote:
            details.append({"row": r, "topic": (it.get("topic") or "")[:80],
                            "dims": row_wrote})
    if written:
        try:
            wb.save(path)
        except Exception as e:
            raise RuntimeError(f"保存评分表失败: {e}")
    return {"written": written, "skipped": skipped, "details": details,
            "file": str(path)}


def main():
    ap = argparse.ArgumentParser(description="AI 评分预填（只出建议，apply 才写表）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("suggest")
    s.add_argument("--file", default="")
    s.add_argument("--limit", type=int, default=20)
    s.add_argument("--all", action="store_true", help="含已评分行重新建议")
    a = sub.add_parser("apply")
    a.add_argument("--draft", required=True)
    a.add_argument("--file", default="")
    l = sub.add_parser("list")
    args = ap.parse_args()

    if args.cmd == "list":
        drafts = sorted((core.BASE_DIR / "data" / "ai_suggest").glob("score_*.json"),
                        key=lambda p: p.stat().st_mtime, reverse=True)
        for p in drafts[:20]:
            d = json.loads(p.read_text(encoding="utf-8"))
            print(f"{p.name}  建议 {d.get('suggested', 0)}/{d.get('total_candidates', 0)} 行  "
                  f"{Path(d.get('file') or '').name}  {d.get('generated_at', '')}")
        return
    cfg = json.loads((core.BASE_DIR / "config.json").read_text(encoding="utf-8"))
    if args.cmd == "suggest":
        payload = suggest_scored_rows(cfg, args.file or None, args.limit,
                                      only_empty=not args.all)
        p = ai_suggest.save_draft("score", payload)
        print(f"已起草 {payload['suggested']}/{payload['total_candidates']} 行 → {p}")
        print("人工核对后在 Web 面板或 CLI apply 写入空白格。")
    elif args.cmd == "apply":
        r = apply_score_draft(args.draft, args.file or None)
        print(json.dumps({k: r[k] for k in ("written", "skipped", "file")},
                         ensure_ascii=False))
        for d in r["details"][:10]:
            print(f"  第 {d['row']} 行：{'/'.join(d['dims'])} ← {d['topic']}")


if __name__ == "__main__":
    main()
