#!/usr/bin/env python3
"""✅ 一键复核台：把散在各模块的「待人工处理」聚合成一屏。

设计原则（承接行动队列的分层）：
- 纯只读聚合：本模块不写任何数据；执行类动作仍走 action_queue 的白名单 op。
- 复用而非重写：行动队列直接调 action_queue.collect_actions()；效果快照从
  各评分表「已发布URL」列读取（绑定闭环写入的那几列）。
- 面向「一篇文章一张卡」组织：pages = 至少有一条 issue 的 URL（未收录 /
  更新队列 / 合并候选 / 基线 P0）；watched = 已绑定页面的效果快照。
"""
import json
from pathlib import Path

import pandas as pd

import action_queue
import core

DATA_DIR = core.BASE_DIR / "data"


def _latest_gsc_rows():
    """最近一次流水线目录的 gsc_report.json 行（无则 []）。"""
    d = action_queue.latest_pipeline_dir()
    p = d / "gsc_report.json" if d else None
    try:
        rows = json.loads(p.read_text(encoding="utf-8"))
        return rows if isinstance(rows, list) else []
    except Exception:
        return []


def _open_update_queue():
    try:
        items = core.load_update_queue()
    except Exception:
        return []
    return [x for x in items if not x.get("done")]


def _watched_pages():
    """已绑定页面的效果快照：从各评分表读有「已发布URL」的行。"""
    out = []
    try:
        cands = core.find_scored_candidates()
    except Exception:
        return out
    for p in cands:
        try:
            df = pd.read_excel(p)
        except Exception:
            continue
        if "已发布URL" not in df.columns:
            continue
        for i in range(len(df)):
            u = df.at[i, "已发布URL"]
            if not isinstance(u, str) or not u.strip():
                continue
            def _val(col):
                if col not in df.columns:
                    return None
                v = df.at[i, col]
                return None if (v is None or str(v) == "nan") else v
            out.append({
                "url": u.strip(),
                "topic": str(df.at[i, "topic"]).strip() if "topic" in df.columns and str(df.at[i, "topic"]) != "nan" else "",
                "file": str(p),
                "verdict": _val("收录?"),
                "position": _val("排名"),
                "impressions": _val("展示次数"),
                "clicks": _val("点击次数"),
                "perf_tip": _val("历史表现"),
                "adj": _val("表现修正"),
            })
    return out


def collect_board():
    """汇总复核台全部数据。异常一律降级为空，不阻塞页面打开。"""
    board = {
        "summary": {"p0": 0, "p1": 0, "info": 0,
                    "pending_bindings": 0, "open_updates": 0,
                    "drafts_total": 0, "watched_pages": 0, "issue_pages": 0},
        "actions": [],
        "pages": [],
        "watched": [],
        "update_queue": [],
        "drafts": {},
        "bindings_pending": {"total": 0, "urls": []},
    }
    try:
        board["actions"] = action_queue.collect_actions()
    except Exception:
        pass
    for a in board["actions"]:
        lv = a.get("level")
        if lv in ("p0", "p1", "info"):
            board["summary"][lv] += 1

    try:
        pend = core.pending_bind_urls(limit=12)
        board["bindings_pending"] = pend
        board["summary"]["pending_bindings"] = pend.get("total", 0)
    except Exception:
        pass

    try:
        ups = _open_update_queue()
        board["update_queue"] = [
            {"url": x.get("url", ""), "reason": x.get("reason", ""),
             "added": x.get("added", "")} for x in ups[:10]]
        board["summary"]["open_updates"] = len(ups)
    except Exception:
        pass

    # AI 草稿计数（⑨ 建议层 pending）
    draft_dir = DATA_DIR / "ai_suggest"
    for kind in ("meta", "alt", "inventory"):
        n, latest = 0, None
        if draft_dir.exists():
            files = [f for f in draft_dir.glob(f"{kind}_*.json")
                     if "applied" not in f.name and "manual_" not in f.name]
            n = len(files)
            if files:
                latest = max(files, key=lambda f: f.stat().st_mtime).name
        board["drafts"][kind] = {"count": n, "latest": latest}
    board["summary"]["drafts_total"] = sum(d["count"] for d in board["drafts"].values())

    # 待处理页面：未收录 / 更新队列 / 合并候选（URL 维度去重）
    issues = {}

    def _add_issue(url, source, label, detail=""):
        u = (url or "").strip()
        if not u:
            return
        g = issues.setdefault(core._canon_url(u), {
            "url": u, "issues": [], "sources": set()})
        g["issues"].append({"source": source, "label": label, "detail": detail})
        g["sources"].add(source)

    for row in _latest_gsc_rows():
        if row.get("status") not in ("ok", "cached"):
            continue
        label = core._verdict_label(row)
        if label != "已收录":
            _add_issue(row.get("url"), "index", label)
    for x in board["update_queue"]:
        _add_issue(x.get("url"), "update_queue", "旧文更新待处理", x.get("reason", ""))
    for a in board["actions"]:
        if a.get("source") != "inv_merge":
            continue
        pl = a.get("payload") or {}
        for it in pl.get("items") or []:
            _add_issue(it.get("url"), "merge", "近重复建议合并",
                       f"并入 {pl.get('merge_into', '')}")
    for g in issues.values():
        g["sources"] = sorted(g.pop("sources"))
    board["pages"] = sorted(issues.values(),
                            key=lambda g: (-len(g["issues"]), g["url"]))
    board["summary"]["issue_pages"] = len(board["pages"])

    try:
        board["watched"] = _watched_pages()
        board["summary"]["watched_pages"] = len(board["watched"])
    except Exception:
        pass
    return board


if __name__ == "__main__":
    b = collect_board()
    print(json.dumps(b["summary"], ensure_ascii=False))
    for a in b["actions"][:5]:
        print(f"[{a['level']:>4}] {a['title']}")
