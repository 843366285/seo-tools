#!/usr/bin/env python3
"""行动队列（Action Queue）：把散落在各模块的「下一步」聚合成驾驶舱的统一待办流。

背景：工具的提示分散在 pipeline 报告 ⚠ 段、⑨ AI 草稿、更新队列、⓿ 基线、
⑤ 收录报告等处，使用者要自己「找和记」。本模块只做一件事——实时聚合这些信号，
输出可排序、可执行/可跳转的动作卡片，让驾驶舱成为唯一入口。

设计边界（与铁律一致）：
- **纯只读聚合 + 本地状态**：不访问网络、不读凭据；动作执行（写站点类）由
  app.py 的 /api/actions/run 调度（queue_add / submit_sitemap），MCP 侧不加写工具；
- **id 稳定**：md5(source|key)，同一来源同一对象不变；执行成功后由 app 标记 done
  （data/action_state.json），done 过滤在聚合层统一处理；
- **不改 core 契约**：只读 core 的数据文件与公开函数（load_update_queue 等），
  评分/回填公式零改动。
"""
import hashlib
import json
import re
from pathlib import Path

import core

BASE_DIR = core.BASE_DIR
DATA_DIR = BASE_DIR / "data"

LEVEL_ORDER = {"p0": 0, "p1": 1, "info": 2}
SOURCE_ORDER = [
    "baseline_p0", "index_error", "index_not_indexed",
    "ai_meta_draft", "ai_alt_draft", "inv_merge", "update_queue",
    "sitemap_failed", "report_tip",
]
MAX_ACTIONS = 12

# 流水线报告 ⚠ 段小节 → 目标面板（与前端 TIP_TAB_RULES 同口径）
TIP_TAB_RULES = [
    (re.compile(r"评分|打分|填.*列", re.I), "scoring"),
    (re.compile(r"生成|初稿|文章", re.I), "generate"),
    (re.compile(r"发布|publish", re.I), "publish"),
    (re.compile(r"收录|sitemap", re.I), "index"),
    (re.compile(r"回填|效果", re.I), "files"),
]


# ---------------------------------------------------------------------------
# 已处理状态（data/action_state.json）
# ---------------------------------------------------------------------------

def state_path():
    return DATA_DIR / "action_state.json"


def _load_state():
    try:
        data = json.loads(state_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_state(state):
    # 上限保护：只保留最近 500 条，避免文件无限增长
    items = sorted(state.items(), key=lambda kv: str(kv[1].get("done_at", "")),
                   reverse=True)[:500]
    out = dict(items)
    state_path().parent.mkdir(parents=True, exist_ok=True)
    state_path().write_text(json.dumps(out, ensure_ascii=False, indent=2),
                            encoding="utf-8")


def mark_done(action_id):
    """把动作标记为已处理（执行成功或用户主动隐藏）。"""
    state = _load_state()
    state[action_id] = {"done_at": core.datetime.now().strftime("%Y-%m-%d %H:%M")}
    _save_state(state)


def is_done(action_id):
    return action_id in _load_state()


def _mkid(source, key):
    return hashlib.md5(f"{source}|{key}".encode("utf-8")).hexdigest()[:12]


# ---------------------------------------------------------------------------
# 公共解析：流水线报告定位 + ⚠ 段提取（app.review_tips 复用，单一来源）
# ---------------------------------------------------------------------------

def latest_pipeline_dir():
    """最近一次真实流水线输出目录（data/pipeline/<date>），无则 None。

    排除 manual-demo 演示目录（按名字典序它会排在日期目录之前），
    按修改时间取最新，避免把演示数据当成真实产出。
    """
    root = DATA_DIR / "pipeline"
    if not root.exists():
        return None
    dirs = [d for d in root.glob("*")
            if d.is_dir() and not d.name.startswith("manual")]
    if not dirs:
        return None
    return max(dirs, key=lambda d: d.stat().st_mtime)


def latest_report_path():
    d = latest_pipeline_dir()
    if not d:
        return None
    rp = d / "pipeline_report.md"
    return rp if rp.exists() else None


def parse_report_tips(report_path):
    """从流水线报告提取「⚠ 需要人工处理」清单（≤6 条，去重保序）。"""
    txt = Path(report_path).read_text(encoding="utf-8")
    section = ""
    raw = []
    for line in txt.splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        if "需要人工处理" not in section and not section.startswith("⚠"):
            continue
        s = line.strip()
        if not s:
            continue
        if s[0].isdigit() and "." in s[:4]:
            raw.append(s.split(".", 1)[1].strip())
        elif s.startswith(("-", "*")):
            raw.append(s.lstrip("-* ").strip())
    seen, tips = set(), []
    for t in raw:
        if t and t not in seen and len(tips) < 6:
            seen.add(t)
            tips.append(t)
    return tips


def report_section_status(report_path, heading_keyword):
    """读报告某 ## 小节，返回 (has_section, failed, first_error_line)。

    failed 判定：小节内出现以 ❌ 开头的行（与 generate_report 的写法一致）。
    """
    txt = Path(report_path).read_text(encoding="utf-8")
    lines = txt.splitlines()
    start = None
    for i, line in enumerate(lines):
        if line.startswith("## ") and heading_keyword in line:
            start = i + 1
            break
    if start is None:
        return False, False, ""
    failed, err = False, ""
    for line in lines[start:]:
        if line.startswith("## "):
            break
        s = line.strip()
        if s.startswith("❌"):
            failed = True
            if not err:
                err = s.lstrip("❌ ").strip()
    return True, failed, err


# ---------------------------------------------------------------------------
# 数据源读取
# ---------------------------------------------------------------------------

def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _latest_ai_draft(kind):
    """最新一份 AI 建议草稿（排除 manual_* 导出表与 *applied* 应用记录）。"""
    d = DATA_DIR / "ai_suggest"
    if not d.exists():
        return None
    files = [p for p in d.glob(f"{kind}_*.json")
             if not p.name.startswith("manual_") and "applied" not in p.name.lower()]
    if not files:
        return None
    return max(files, key=lambda p: p.stat().st_mtime)


def _action(source, level, title, detail="", impact="", op="jump", tab=None,
            payload=None):
    key = source + "|" + (payload or {}).get("key", "") if payload else source
    return {
        "id": _mkid(source, key),
        "source": source,
        "level": level,
        "title": title,
        "detail": detail,
        "impact": impact,
        "op": op,
        "tab": tab,
        "payload": payload,
    }


# ---------------------------------------------------------------------------
# 聚合主函数
# ---------------------------------------------------------------------------

def collect_actions():
    """扫描全部本地信号，返回按优先级排序、过滤已处理的动作列表。"""
    acts = []

    # ---- 1) ⑨ AI 草稿（meta / alt 有 pending 条目）----
    for kind, label, impact in (
        ("meta", "meta description", "写回会修改站点 meta description（可在 ⑨ 面板逐条撤销）"),
        ("alt", "图片 alt", "写回会修改媒体库 alt_text（全站引用同一图的页面会一起变）"),
    ):
        path = _latest_ai_draft(kind)
        if not path:
            continue
        payload = _read_json(path)
        items = (payload or {}).get("items") or []
        pending = sum(1 for it in items
                      if str(it.get("status") or "").startswith("pending"))
        if not pending:
            continue
        stats = (payload or {}).get("stats") or {}
        scanned = stats.get("scanned", len(items))
        acts.append(_action(
            f"ai_{kind}_draft", "p1",
            f"核对并应用 AI {label} 草稿（{pending} 条待处理）",
            detail=f"草稿 {path.name}：扫描 {scanned} 个条目，{pending} 条建议待人工核对。",
            impact=impact,
            op="jump", tab="ai",
            payload={"key": path.name},
        ))

    # ---- 2) ⑨ inventory 合并候选 → 一键入队（本地操作，不自动改站）----
    inv = _latest_ai_draft("inventory")
    if inv:
        payload = _read_json(inv)
        cands = (payload or {}).get("merge_candidates") or []
        dupes = (payload or {}).get("heuristic_dupes") or []
        n = len(cands) + len(dupes)
        if n:
            items, preview = [], []
            for c in cands:
                keep, merge_into = c.get("keep", ""), c.get("merge_into", "")
                reason = (f"合并候选（方向待人工定夺）：并入目标 {keep}；"
                          f"待处理页 {merge_into}；{c.get('reason', '')}")
                items.append({"url": merge_into, "reason": reason[:200]})
                preview.append(f"{merge_into} → 并入 {keep}")
            for d in dupes:
                a, b = d.get("a", ""), d.get("b", "")
                items.append({"url": b, "reason": (
                    f"近重复候选（相似度 {d.get('title_similarity', '')}）："
                    f"与 {a} 主题重合，建议合并或差异化")})
                preview.append(f"{b} ≈ {a}")
            acts.append(_action(
                "inv_merge", "p1",
                f"合并候选入队（{n} 组近重复内容）",
                detail="；".join(preview[:2]) + ("…" if len(preview) > 2 else ""),
                impact="仅写入更新队列，不会自动改动站点；合并与否在 ⑨ 面板或人工定夺。",
                op="run",
                payload={"key": inv.name, "op": "queue_add", "items": items},
            ))

    # ---- 3) 旧文更新队列待处理 ----
    queue = core.load_update_queue()
    pending_q = [x for x in queue if not x.get("done")]
    if pending_q:
        preview = "；".join(
            f"{x.get('url', '')}（{x.get('reason', '')[:40]}）" for x in pending_q[:3])
        acts.append(_action(
            "update_queue", "p1",
            f"旧文更新队列有 {len(pending_q)} 条待处理",
            detail=preview + ("…" if len(pending_q) > 3 else ""),
            impact="队列只是待办清单；具体重写/合并动作仍需人工核查后执行。",
            op="jump", tab="ai",
            payload={"key": "pending"},
        ))

    # ---- 4) ⓿ 站点基线 P0 / 缺 description ----
    pipe_dir = latest_pipeline_dir()
    if pipe_dir:
        sb = _read_json(pipe_dir / "site_baseline.json")
        if isinstance(sb, list) and sb:
            p0 = sum(int(x.get("p0_count") or 0) for x in sb)
            no_desc = sum(1 for x in sb if not x.get("has_description"))
            if p0:
                acts.append(_action(
                    "baseline_p0", "p0",
                    f"技术基线发现 {p0} 处 P0 问题",
                    detail=f"来源 site_baseline.json（{pipe_dir.name}）；到 ⑥ 面板可逐页体检定位。",
                    impact="占位图 / 混合内容 / 死链类问题，直接影响收录与体验。",
                    op="jump", tab="quality",
                    payload={"key": pipe_dir.name},
                ))
            if no_desc:
                acts.append(_action(
                    "baseline_nodesc", "p1",
                    f"{no_desc} 个页面缺 meta description",
                    detail=f"来源 site_baseline.json（{pipe_dir.name}）；可用 ⑨ AI 建议批量起草。",
                    impact="缺描述会降低搜索点击率，建议补齐。",
                    op="jump", tab="ai",
                    payload={"key": pipe_dir.name},
                ))

    # ---- 5) ⑤ 收录报告（失败 / 未收录）----
    if pipe_dir:
        rep = _read_json(pipe_dir / "gsc_report.json")
        if isinstance(rep, list) and rep:
            ok_rows = [r for r in rep if r.get("status") == "ok"]
            err_rows = [r for r in rep if r.get("status") == "error"]
            not_indexed = []
            for r in ok_rows:
                cov = str(r.get("coverageState") or "").lower()
                if "indexed" in cov and "not indexed" not in cov:
                    continue
                if cov:
                    not_indexed.append(r)
            if ok_rows and not_indexed:
                preview = "；".join(
                    f"{r.get('url', '')}（{r.get('coverageState') or '未收录'}）"
                    for r in not_indexed[:3])
                acts.append(_action(
                    "index_not_indexed", "p1",
                    f"{len(not_indexed)} 个已发布 URL 尚未收录",
                    detail=preview + ("…" if len(not_indexed) > 3 else ""),
                    impact="Indexing API 不支持普通文章，需在 GSC 界面人工提交；"
                           "若属死链/重复/noindex 先修站点。",
                    op="jump", tab="index",
                    payload={"key": pipe_dir.name},
                ))
            elif err_rows and not ok_rows:
                acts.append(_action(
                    "index_error", "p0",
                    f"上次收录检查失败（{len(err_rows)} 条错误，0 条成功）",
                    detail=(err_rows[0].get("reason") or "")[:160],
                    impact="多为代理/凭据问题：检查 config proxy 与 GSC OAuth/SA 状态后重试。",
                    op="jump", tab="index",
                    payload={"key": pipe_dir.name},
                ))

    # ---- 6) 流水线报告：sitemap 提交失败 → 一键重提 ----
    report = latest_report_path()
    if report:
        has_sec, failed, err = report_section_status(report, "sitemap 提交")
        if has_sec and failed:
            acts.append(_action(
                "sitemap_failed", "p1",
                "重新提交 sitemap 到 GSC",
                detail=(err or "上次提交失败")[:160],
                impact="幂等操作：已提交过会跳过；失败多为网络/凭据问题。",
                op="run",
                payload={"key": report.parent.name, "op": "submit_sitemap"},
            ))

    # ---- 7) 流水线报告 ⚠ 段 → info 级提示动作 ----
    if report:
        for tip in parse_report_tips(report)[:4]:
            tab = ""
            for rx, name in TIP_TAB_RULES:
                if rx.search(tip):
                    tab = name
                    break
            acts.append(_action(
                "report_tip", "info",
                tip,
                detail=f"来自 {report.parent.name}/pipeline_report.md 的「需要人工处理」清单。",
                op="jump", tab=tab or "files",
                payload={"key": tip},
            ))

    # ---- 排序 + 已处理过滤 + 截断 ----
    def _sort_key(a):
        return (LEVEL_ORDER.get(a["level"], 9),
                SOURCE_ORDER.index(a["source"]) if a["source"] in SOURCE_ORDER else 99)
    acts.sort(key=_sort_key)
    out = []
    for a in acts:
        if is_done(a["id"]):
            continue
        out.append(a)
        if len(out) >= MAX_ACTIONS:
            break
    return out


if __name__ == "__main__":
    # 手动查看当前队列：python action_queue.py [--all]
    import sys
    all_flag = "--all" in sys.argv
    if all_flag:
        state = _load_state()
        print(f"(--all：显示全部 {len(SOURCE_ORDER)} 类来源，含已处理)")
    items = collect_actions()
    print(f"行动队列：{len(items)} 条待处理")
    for a in items:
        print(f"[{a['level']:>4}] {a['source']:<18} {a['op']:<4} "
              f"{(a['tab'] or '-'):<8} {a['title']}")
        if a["detail"]:
            print(f"       {a['detail']}")
