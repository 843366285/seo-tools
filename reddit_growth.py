"""⑰ 社群增长模块（Reddit 为主 + Facebook 群组）：标题改写 / 活跃帖发现 /
回复·发布草稿 / 引用审计 / 引蜘蛛清单 / FB 群帖草稿。

方法论来源：站点运营方提供的《Reddit 双向反哺》SOP（2026-12 截图）：
  1) WordPress → Reddit 分发（草稿队列 + 人工发布，不做无人值守群发）
  2) Reddit → WordPress 反向嵌入（真实讨论 / 评价卡，见操作手册）
  3) 每日 20 分钟「精准截流」：site:reddit.com 找活跃帖 → 三段式高赞回复 → 只留品牌词
  4) AI 标题改写：把 SEO 标题改写成 Reddit 原生讨论体（GPT/DeepSeek 等现有模型均可）
  5) 版面作战手册（截图①）：每个 subreddit 有专属人群/打法/禁区，回复稿按版面注入
  6) 引蜘蛛闭环（截图④）：台账已发 Reddit 帖 → 内链/Embed + GSC 收录 + X/Pinterest 同步清单
  7) Facebook 群组（截图②）：群名录 + 群帖草稿（Promo Friday 等，人工发布）

边界（与全局铁律一致）：
  - 所有 AI 产物只落草稿 JSON（data/reddit/），不自动写回站点；发布一律默认干跑。
  - 真实提交 Reddit 必须显式 --submit，且需要自建 Reddit App 凭据
    （data/reddit-app.txt，已 gitignore）。该 API 路径**尚未实测**，首次务必单条小流量验证；
    --submit 仅限自用版面（r/fitfever / 本人主页），公共版一律人工复制。
  - SERP 只能拿到 Google 索引里的公开帖：票数 / 评论数 / 发布时间仅从 snippet 正则提取，
    解析不到的字段一律留 None，绝不编造（AGENTS §1 数据真实性红线）。

CLI 入口见 scripts/20_reddit_ops.py；Web 面板 / MCP 复用本模块的函数。
"""
import html as _html
import json
import re
import time
from datetime import date, timedelta
from pathlib import Path

import requests

import core

BASE_DIR = core.BASE_DIR
REDDIT_DIR = BASE_DIR / "data" / "reddit"
REDDIT_APP_FILE = BASE_DIR / "data" / "reddit-app.txt"

# --------------------------------------------------------------------------
# 每日截流检索式：站点运营方 SOP 中的 4 条 + 品牌/产品词变体。
# 只采 Google 索引内的公开帖（site: 限定），不需要 Reddit API。
# --------------------------------------------------------------------------
DEFAULT_PROSPECT_QUERIES = [
    'site:reddit.com "sports bra" "pads"',
    'site:reddit.com "high impact sports bra"',
    'site:reddit.com "ribbed leggings" OR "squat proof"',
    'site:reddit.com "zip workout jacket" thumbholes',
    'site:reddit.com "best sports bra for running without underwire"',
    'site:reddit.com "why do zip workout jackets bunch at the stomach"',
    'site:reddit.com r/ABraThatFits "size help" sports bra',
    'site:reddit.com fitfeverwear',
]

QUESTION_WORDS = (
    "why", "what", "which", "how", "best", "help", "recommend", "review",
    "size", "sizing", "fit", "worth", "vs", "should", "anyone", "experience",
)

# 站点产品相关性词表：Google 会放宽 site: 限定符，标题/摘要里一个产品词都没有的
# 帖子（例如泛生活话题）不进入截流清单。
RELEVANCE_TERMS = (
    "sports bra", "bra", "bralette", "legging", "yoga", "activewear",
    "workout", "gym", "running", "pad", "jacket", "shorts", "tank",
    "fitness", "squat", "sweat", "seamless", "ribbed", "athletic",
    "workout jacket", "sportswear",
)

# ---------------------------------------------------------------------------
# 版面作战手册（截图①「核心阵地清单」）：每个 subreddit 的人群 / 适配产品 /
# 打法 / 禁区都不同，回复草稿按 item["subreddit"] 自动注入对应规则。
# 键统一小写、不带 r/ 前缀；查不到版面时回落通用三段式（不硬套别版规则）。
# ---------------------------------------------------------------------------
SUBREDDIT_PLAYBOOKS = {
    "abrathatfits": {
        "name": "r/ABraThatFits",
        "audience": "重度尺码科学、大胸/特殊杯型女性",
        "products": "高强防震运动内衣（半固定胸垫、宽下围）",
        "tone": "严谨技术流",
        "must": [
            "必须写清楚下胸围/上胸围测量逻辑与尺码对照，切忌说「适合所有人」",
            "用该版术语（band/cup、snug underbust、encapsulation 与 compression 区别）",
        ],
        "never": ["均码就行", "弹性好就是合身", "适合所有人"],
        "queries": [
            'site:reddit.com/r/ABraThatFits "sports bra" size help',
            'site:reddit.com/r/ABraThatFits "high impact" recommendation',
        ],
    },
    "xxfitness": {
        "name": "r/xxfitness",
        "audience": "力量训练、HIIT、健身房女性综合社区",
        "products": "防震内衣、高腰透肉罗纹瑜伽裤",
        "tone": "实测体验流",
        "must": [
            "优先看每周置顶的 Daily Discussion 或穿搭求助帖",
            "客观对比面料支撑度与深蹲表现，给可验证的细节",
        ],
        "never": ["硬广", "报价", "无依据的「最适合」"],
        "queries": [
            'site:reddit.com/r/xxfitness "sports bra" recommendation',
            'site:reddit.com/r/xxfitness ribbed leggings sheer',
        ],
    },
    "running": {
        "name": "r/running",
        "audience": "路跑/越野跑者，极度在意防磨（Chafing）与排汗",
        "products": "HYDROCOOL 凉感防晒内衣、修身立领拉链外套",
        "tone": "功能痛点流",
        "must": [
            "强调长距离出汗不磨皮肤、晨跑立领防风与拇指扣实用性",
            "给具体使用场景（里程/天气），不泛泛说「很舒服」",
        ],
        "never": ["泛泛而谈", "压缩衣医疗效果暗示"],
        "queries": [
            'site:reddit.com/r/running "sports bra" chafing',
            'site:reddit.com/r/running zip jacket thumbholes',
        ],
    },
    "pilates": {
        "name": "r/pilates",
        "audience": "注重版型剪裁、舒适度与颜值搭配的练习者",
        "products": "高腰罗纹瑜伽裤、露背瑜伽背心、修身外套",
        "tone": "审美+潮流",
        "must": [
            "强调双层高腰、前屈不卷边、罗纹肌理与 Studio-to-Street 穿搭",
        ],
        "never": ["过度功能宣称", "与价值观无关的价格攀比"],
        "queries": [
            'site:reddit.com/r/pilates high waisted leggings',
            'site:reddit.com/r/pilates ribbed outfit',
        ],
    },
    "yoga": {
        "name": "r/yoga",
        "audience": "注重版型剪裁、舒适度与颜值搭配的练习者",
        "products": "高腰罗纹瑜伽裤、露背瑜伽背心、修身外套",
        "tone": "审美+潮流",
        "must": [
            "强调双层高腰、前屈不卷边、罗纹肌理与 Studio-to-Street 穿搭",
        ],
        "never": ["过度功能宣称", "与价值观无关的价格攀比"],
        "queries": [
            'site:reddit.com/r/yoga ribbed leggings',
            'site:reddit.com/r/yoga "sports bra" support',
        ],
    },
    "lululemon": {
        "name": "r/lululemon",
        "audience": "熟悉高端运动服饰剪裁、寻找高性价比平替的买家",
        "products": "修身立领拉链外套（Define 平替）、罗纹瑜伽裤",
        "tone": "极度克制",
        "must": [
            "严禁发帖拉踩，仅在有人专门发帖求 dupe/平替时回复",
            "只讲版型与面料的客观差异，不贬低原牌",
        ],
        "never": ["拉踩大牌", "主动发帖推平替", "群发同一段文字"],
        "queries": [
            'site:reddit.com/r/lululemon "Define jacket" dupe',
            'site:reddit.com/r/lululemon aligned leggings alternative',
        ],
    },
    "athleta": {
        "name": "r/Athleta",
        "audience": "熟悉高端运动服饰剪裁、寻找高性价比平替的买家",
        "products": "修身立领拉链外套（Define 平替）、罗纹瑜伽裤",
        "tone": "极度克制",
        "must": [
            "严禁发帖拉踩，仅在有人专门发帖求 dupe/平替时回复",
            "只讲版型与面料的客观差异，不贬低原牌",
        ],
        "never": ["拉踩大牌", "主动发帖推平替", "群发同一段文字"],
        "queries": [
            'site:reddit.com/r/Athleta leggings dupe',
            'site:reddit.com/r/Athleta "sports bra" recommendation',
        ],
    },
}


def _sub_key(name):
    """版面名归一化：小写、去掉 r/ 或 u_ 前缀，只取第一段路径。"""
    key = (name or "").strip().lower()
    if key.startswith(("r/", "u_")):
        key = key[2:]
    return key.split("/")[0]


def playbook_for(subreddit):
    """按 subreddit 名取手册（大小写/前后缀不敏感）；未知版面返回 None。"""
    return SUBREDDIT_PLAYBOOKS.get(_sub_key(subreddit))


def playbook_queries(subreddits=None):
    """按版面手册生成定向检索式。subreddits 为空 = 全部版面。"""
    keys = [_sub_key(k) for k in (subreddits or [])]
    keys = [k for k in keys if k] or list(SUBREDDIT_PLAYBOOKS)
    qs = []
    for k in keys:
        pb = SUBREDDIT_PLAYBOOKS.get(k)
        if pb:
            qs.extend(pb["queries"])
    return qs


def ensure_dir():
    REDDIT_DIR.mkdir(parents=True, exist_ok=True)
    return REDDIT_DIR


def save_json(kind, payload):
    """把结果落盘 data/reddit/<kind>_<YYYYmmdd_HHMM>.json，返回 Path。"""
    ensure_dir()
    ts = time.strftime("%Y%m%d_%H%M")
    path = REDDIT_DIR / f"{kind}_{ts}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    return path


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def list_outputs(kind="", limit=5):
    """列出 data/reddit 下最近的产物（新→旧），供面板/MCP 读取。"""
    if not REDDIT_DIR.exists():
        return []
    files = sorted(REDDIT_DIR.glob(f"{kind}*.json"), key=lambda p: p.name,
                   reverse=True)
    return [str(p) for p in files[:limit]]


# ---------- Reddit URL 解析 ----------

_RE_POST = re.compile(
    r"reddit\.com/r/(?P<sub>[\w-]+)/comments/(?P<pid>[\w]+)(?:/(?P<slug>[^/?#]+))?")
_RE_USER = re.compile(r"reddit\.com/(?:u|user)/(?P<user>[\w-]+)")


def parse_reddit_url(url):
    """把 Reddit URL 拆成 subreddit / post_id / slug；非 Reddit 链接返回空 dict。"""
    u = (url or "").strip()
    m = _RE_POST.search(u)
    if m:
        return {"subreddit": m.group("sub"), "post_id": m.group("pid"),
                "slug": (m.group("slug") or "").strip("/")}
    m = _RE_USER.search(u)
    if m:
        return {"subreddit": "", "post_id": "", "user": m.group("user")}
    return {}


# ---------- snippet 统计（只在能解析到时填写，解析不到留 None） ----------

_RE_POINTS = re.compile(r"(\d+(?:\.\d+)?)\s*([kK])?\s*(?:points?|upvotes?)", re.I)
_RE_COMMENTS = re.compile(r"(\d+(?:\.\d+)?)\s*([kK])?\s*comments?", re.I)
_RE_AGE = re.compile(
    r"(\d+)\s*(mo|month|months|yr|year|years|d|day|days|w|week|weeks|h|hour|hours)\s*ago",
    re.I)


def _num(raw, kilo):
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return None
    return int(v * 1000) if kilo else int(v)


def parse_stat_snippet(snippet):
    """从 Google 结果的 snippet 里抽票数/评论数/发布时间。

    拿不到就返回 None（不猜）。age_days 会换算成天，便于判断「近期仍可回复」。
    """
    s = snippet or ""
    out = {"points": None, "comments": None, "age_hint": None, "age_days": None}
    m = _RE_POINTS.search(s)
    if m:
        out["points"] = _num(m.group(1), m.group(2))
    m = _RE_COMMENTS.search(s)
    if m:
        out["comments"] = _num(m.group(1), m.group(2))
    m = _RE_AGE.search(s)
    if m:
        n, unit = int(m.group(1)), m.group(2).lower()
        mult = {"h": 1 / 24, "hour": 1 / 24, "hours": 1 / 24,
                "d": 1, "day": 1, "days": 1,
                "w": 7, "week": 7, "weeks": 7,
                "mo": 30, "month": 30, "months": 30,
                "yr": 365, "year": 365, "years": 365}.get(unit, 1)
        out["age_days"] = int(n * mult)
        out["age_hint"] = f"{n} {unit} ago"
    return out


def is_question(title):
    t = (title or "").lower()
    return any(w in t for w in QUESTION_WORDS)


def score_prospect(row):
    """截流优先级打分（仅用可核验字段；None 不加不减）。

    comments 权重高于 points（能回复的活跃讨论更有价值）；
    近期帖（≤30 天）加 20，≤365 天加 10；问题型标题加 15。
    """
    score = 0.0
    if row.get("comments") is not None:
        score += row["comments"] * 1.0
    if row.get("points") is not None:
        score += row["points"] * 0.5
    days = row.get("age_days")
    if days is not None:
        if days <= 30:
            score += 20
        elif days <= 365:
            score += 10
    if row.get("question_type") == "question":
        score += 15
    return round(score, 1)


# ---------- 活跃帖发现 ----------

def is_relevant(row):
    """标题 + 摘要里是否出现产品相关词（用于滤掉被 Google 放宽匹配的无关帖）。"""
    blob = f"{row.get('title','')} {row.get('snippet','')}".lower()
    return any(t in blob for t in RELEVANCE_TERMS)


def run_prospects(cfg, queries=None, limit=40, gl="us", hl="en", proxies=None,
                  relevant_only=True, on_progress=None, max_age_days=0):
    """按内置/自定义检索式采集 Reddit 公开帖，输出按截流优先级排序的清单。

    relevant_only=True 时丢弃与站点产品无关的帖子（Google 会放宽 site: 匹配）。
    max_age_days>0 时：① 在每条检索式尾追加 after:YYYY-MM-DD（Google 时间算子，
    各 SERP 数据源通用，不依赖具体 provider 的 tbs 参数）；② 结果侧再把 snippet
    解析出超过窗口的帖剔掉。窗口内仍解析不到时间的帖保留（不猜，见 AGENTS §1）。
    返回 payload（不落盘；调用方用 save_json 保存）。
    """
    queries = [q.strip() for q in (queries or DEFAULT_PROSPECT_QUERIES)
               if q.strip()]
    max_age_days = int(max_age_days or 0)
    if max_age_days > 0:
        after = (date.today() - timedelta(days=max_age_days)).isoformat()
        queries = [f"{q} after:{after}" for q in queries]
    serp = core.resolve_serp_config(cfg)
    if not serp["api_key"]:
        raise RuntimeError(f"未配置 SERP API Key（{serp['name']}）")

    raw_rows, errors = [], []
    for i, q in enumerate(queries):
        if on_progress and len(queries) > 1:
            on_progress(int((i / len(queries)) * 70),
                        f"采集检索式 {i + 1}/{len(queries)}：{q[:60]}")
        try:
            data = core.serp_search(q, serp["api_key"], gl=gl, hl=hl,
                                    provider=serp["provider"])
        except Exception as e:
            errors.append({"query": q, "error": core.friendly_error(e)})
            continue
        for r in data.get("organic") or []:
            link = r.get("link") or ""
            if "reddit.com" not in link.lower():
                continue
            info = parse_reddit_url(link)
            if not info.get("post_id"):
                continue  # 只要具体帖子页（可回复），忽略用户页/版块页
            stats = parse_stat_snippet(r.get("snippet"))
            row = {
                "title": r.get("title") or "",
                "url": link,
                "subreddit": info.get("subreddit") or "",
                "post_id": info.get("post_id") or "",
                "snippet": (r.get("snippet") or "")[:400],
                "query": q,
                **stats,
                "question_type": "question" if is_question(r.get("title")) else "discussion",
            }
            row["relevant"] = is_relevant(row)
            row["score"] = score_prospect(row)
            raw_rows.append(row)

    # 同一帖可能被多条检索式命中：保留得分最高的一条
    dedup = {}
    for r in raw_rows:
        key = r["url"].split("?")[0].rstrip("/")
        if key not in dedup or r["score"] > dedup[key]["score"]:
            dedup[key] = r
    kept_all = list(dedup.values())
    if relevant_only:
        kept_all = [r for r in kept_all if r.get("relevant")]
    dropped_stale = 0
    if max_age_days > 0:
        fresh = [r for r in kept_all
                 if not (r.get("age_days") is not None
                         and r["age_days"] > max_age_days)]
        dropped_stale = len(kept_all) - len(fresh)
        kept_all = fresh
    items = sorted(kept_all, key=lambda x: x["score"], reverse=True)[:limit]
    for i, it in enumerate(items, 1):
        it["rank"] = i
    if on_progress:
        on_progress(90, f"去重后 {len(dedup)} 帖，取前 {len(items)}")
    return {
        "kind": "prospects",
        "generated_at": time.strftime("%Y-%m-%d %H:%M"),
        "queries": queries,
        "stats": {"raw": len(raw_rows), "unique": len(dedup),
                  "relevant": sum(1 for r in dedup.values() if r.get("relevant")),
                  "kept": len(items), "dropped_stale": dropped_stale,
                  "max_age_days": max_age_days or None,
                  "errors": len(errors)},
        "items": items,
        "errors": errors,
    }


# ---------- AI：Reddit 原生标题改写 ----------

TITLE_SYSTEM = """You are a community manager for fitfeverwear, a US-market women's performance activewear brand.
Rewrite our SEO/blog titles into natural, non-salesy Reddit post titles for our official brand profile or relevant subreddits.
Rules:
- 60-120 characters; sentence case; no ALL CAPS words; no emojis; no clickbait.
- Read like a real member sharing experience or asking a genuine question, not an ad.
- Keep the exact brand spelling "fitfeverwear" when you mention it; never invent a variant.
- Do NOT add links, prices, discounts, promo codes, or claims that are not in the source.
- Output ONLY JSON {"reddit_title": "...", "summary": "..."} where summary is a neutral 1-2 sentence recap of the source article (for writing a first comment later).
"""


def _page_context(url, proxies=None):
    """抓页面可见文本与 meta，给标题改写当上下文。失败抛异常由调用方处理。"""
    page = core._fetch_page_html(url, proxies=proxies)
    meta = core._extract_meta(page)
    text = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", page or "",
                  flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = _html.unescape(re.sub(r"\s+", " ", text)).strip()
    return {
        "title": _html.unescape(meta.get("title") or "").strip(),
        "description": _html.unescape(meta.get("description") or "").strip(),
        "text_head": text[:1200],
    }


def run_title_rewrites(cfg, urls, limit=0, sleep=0.3, proxies=None,
                       on_progress=None):
    """对给定 URL 逐条生成 Reddit 风格标题 + 摘要草稿（只出建议，不写回）。"""
    ai = core.resolve_ai_config(cfg)
    if not ai.get("api_key"):
        raise RuntimeError(f"未配置 AI API Key（{ai.get('name') or ai.get('provider')}）")
    items, errors = [], []
    _urls = list(urls)
    if limit > 0:
        _urls = _urls[:limit]
    for i, url in enumerate(_urls):
        if on_progress and len(_urls) > 1:
            on_progress(int((i / len(_urls)) * 80),
                        f"AI 改写标题：{i + 1}/{len(_urls)}")
        entry = {"url": url, "original_title": "", "reddit_title": "",
                 "summary": "", "status": "pending"}
        try:
            ctx = _page_context(url, proxies=proxies)
            entry["original_title"] = ctx["title"]
            user = (
                f"Original Title: {ctx['title']}\n"
                f"Description: {ctx['description']}\n"
                f"First paragraph: {ctx['text_head'][:600]}\n"
                "Output ONLY the rewritten Reddit title and summary.")
            content = core_ai_chat(cfg, TITLE_SYSTEM, user, temperature=0.4)
            data = extract_json_obj(content) or {}
            sug = (data.get("reddit_title") or "").strip().strip('"')
            summ = (data.get("summary") or "").strip()
            if sug:
                entry["reddit_title"] = sug
                entry["summary"] = summ
                entry["status"] = "ok"
            else:
                entry["status"] = "empty_response"
        except Exception as e:
            entry["status"] = "failed"
            entry["error"] = core.friendly_error(e)
            errors.append({"url": url, "error": entry["error"]})
        items.append(entry)
        if sleep:
            time.sleep(sleep)
    return {
        "kind": "reddit_titles",
        "generated_at": time.strftime("%Y-%m-%d %H:%M"),
        "stats": {"urls": len(_urls), "ok": sum(1 for x in items if x["status"] == "ok"),
                  "errors": len(errors)},
        "items": items,
        "errors": errors,
    }


def core_ai_chat(cfg, system_prompt, user_prompt, temperature=0.3, timeout=90):
    """OpenAI 兼容 chat/completions；凭据解析走 core.resolve_ai_config。"""
    ac = core.resolve_ai_config(cfg)
    if not ac.get("api_key"):
        raise RuntimeError(
            f"未配置 AI API Key（当前服务商 {ac.get('name') or ac.get('provider')}）")
    resp = requests.post(
        f"{ac['base_url'].rstrip('/')}/chat/completions",
        headers={"Authorization": f"Bearer {ac['api_key']}",
                 "Content-Type": "application/json"},
        data=json.dumps({
            "model": ac["model"],
            "messages": [{"role": "system", "content": system_prompt},
                         {"role": "user", "content": user_prompt}],
            "temperature": temperature,
        }),
        timeout=timeout,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def extract_json_obj(text):
    """从模型输出里抠出第一个完整 JSON object，失败返回 None。"""
    if not text:
        return None
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except Exception:
                        break
        start = text.find("{", start + 1)
    return None


# ---------- AI：三段式回复草稿 ----------

REPLY_SYSTEM = """You are a fitfeverwear product specialist replying to a Reddit post as a helpful community member (not an ad).
Write a 3-paragraph reply:
1) General professional advice that directly answers the question in the post (no brand).
2) Naturally mention ONE fitfeverwear product detail that solves the specific pain point, only if genuinely relevant; use our exact fabric/tech terms from the context (semi-fixed contoured pads / HYDROCOOL / contoured waist seams).
3) An honest usage caveat (care instruction / fit tip / who should size up) to remove ad smell.
Rules: 120-260 words total; first-person experience tone; no links; no prices; keep the exact brand spelling "fitfeverwear".
Output ONLY JSON {"reply": "..."}.
"""

POST_SYSTEM = """You draft the first-post copy for the fitfeverwear Reddit brand profile (or a relevant subreddit where self-promotion is allowed).
Given the article title and summary, write a short native Reddit post: an honest experience-driven opener, 2-4 sentences, then one clear sentence that the full guide is on our site, plus the disclosure line "I'm part of the fitfeverwear team."
Rules: body MUST NOT contain links (the link belongs to the URL field); <= 220 words; no emojis; no ALL CAPS.
Output ONLY JSON {"post_title": "...", "post_body": "..."}.
"""


# ---------- 社交稿合规 lint（截图③「只留品牌词、不留外链」的机械兜底） ----------
# 模型偶尔会漏出链接/价格/私信引导，发布前用代码拦一道，不靠自觉。
SOCIAL_LINK_RE = re.compile(r"(https?://|www\.|\.com\b|\.net\b|\.shop\b|\.co\b|\.io\b)", re.I)
SOCIAL_PRICE_RE = re.compile(r"(\$\s?\d|\b\d+(?:\.\d+)?\s?(?:usd|dollars?)\b)", re.I)
SOCIAL_DM_RE = re.compile(r"\b(dm|pm|message)\s+me\b", re.I)
BRAND_TYPOS_RE = re.compile(r"\bfit[a-z]{0,12}fever[a-z]{0,8}\b", re.I)


def lint_social_copy(text, min_words=120, max_words=260, product_name="fitfeverwear"):
    """通用社交稿检查：链接痕迹 / 价格 / 私信引导 / 字数 / 品牌拼写。

    只报确定性错误（命中即 issue），不做文风判断；任一项命中 ok=False。
    """
    t = text or ""
    issues = []
    if SOCIAL_LINK_RE.search(t):
        issues.append("含链接痕迹（http/www/.com 等）——社交稿一律不留外链")
    if SOCIAL_PRICE_RE.search(t):
        issues.append("含价格/美元符号——易被判广告")
    if SOCIAL_DM_RE.search(t):
        issues.append("含 dm/message me 引导——社区反感")
    wc = len(t.split())
    if wc < min_words:
        issues.append(f"字数 {wc} < 下限 {min_words}")
    if wc > max_words:
        issues.append(f"字数 {wc} > 上限 {max_words}")
    if product_name.lower() in t.lower():
        typos = [w for w in BRAND_TYPOS_RE.findall(t)
                 if w.lower() != product_name.lower()]
        if typos:
            issues.append("品牌拼写异常：" + ", ".join(sorted(set(typos))))
    return {"ok": not issues, "issues": issues, "word_count": wc}


def lint_reply(reply):
    """Reddit 三段式回复的合规定义：120-260 词。"""
    return lint_social_copy(reply, min_words=120, max_words=260)


def _playbook_block(subreddit):
    """把版面手册拼成 prompt 片段；未知版面返回空串（回落通用规则）。"""
    pb = playbook_for(subreddit)
    if not pb:
        return ""
    return ("\n\nSubreddit playbook (follow it strictly):\n"
            f"- audience: {pb['audience']}\n"
            f"- tone: {pb['tone']}\n"
            f"- must-do: {'；'.join(pb['must'])}\n"
            f"- never: {'；'.join(pb['never'])}")


def reply_draft(cfg, item, sleep=0.0, proxies=None):
    """对单个候选帖生成三段式回复草稿（返回 reply 文本；失败返回 ""）。"""
    ctx = [
        f"Post title: {item.get('title', '')}",
        f"Subreddit: r/{item.get('subreddit', '')}",
        f"Post excerpt: {(item.get('snippet') or '')[:300]}",
    ]
    user = ("Write the reply as specified.\n\n" + "\n".join(ctx)
           + _playbook_block(item.get("subreddit")))
    content = core_ai_chat(cfg, REPLY_SYSTEM, user, temperature=0.4)
    data = extract_json_obj(content) or {}
    reply = (data.get("reply") or "").strip()
    if sleep:
        time.sleep(sleep)
    return reply


def run_reply_drafts(cfg, items, top_n=3, sleep=0.3, on_progress=None):
    """对候选清单前 N 条生成回复草稿。"""
    out = []
    picked = [it for it in (items or []) if it.get("url")][:top_n]
    for i, it in enumerate(picked):
        if on_progress:
            on_progress(int((i / max(1, len(picked))) * 90),
                        f"起草回复：{i + 1}/{len(picked)}")
        reply = ""
        err = ""
        try:
            reply = reply_draft(cfg, it, sleep=sleep)
        except Exception as e:
            err = core.friendly_error(e)
        out.append({"url": it.get("url"), "title": it.get("title"),
                    "subreddit": it.get("subreddit"), "reply": reply,
                    "lint": lint_reply(reply) if reply else None,
                    "error": err})
    return {"kind": "reddit_replies",
            "generated_at": time.strftime("%Y-%m-%d %H:%M"),
            "stats": {"total": len(out),
                      "ok": sum(1 for x in out if not x["error"]),
                      "lint_failed": sum(1 for x in out
                                        if x.get("lint") and not x["lint"]["ok"])},
            "items": out}


# ---------- 发布草稿器（默认干跑） ----------

DISCLOSURE = "I'm part of the fitfeverwear team."


def build_post_draft(cfg, source, subreddit="", mode="link", campaign="",
                     proxies=None):
    """把一篇文章（URL 或本地 md 文件）转成 Reddit 首帖草稿。

    只生成草稿字典，不提交；--register 才写台账。真实提交走 submit_reddit_post。
    """
    if source.startswith("http"):
        ctx = _page_context(source, proxies=proxies)
        title, desc, body_src = ctx["title"], ctx["description"], ctx["text_head"]
    else:
        p = Path(source)
        if not p.is_absolute():
            p = BASE_DIR / p
        text = p.read_text(encoding="utf-8")
        title = text.splitlines()[0].lstrip("# ").strip() if text else ""
        desc = ""
        body_src = text[:1200]

    user = (f"Article title: {title}\nSummary/excerpt: {desc}\n"
            f"Body head: {body_src[:600]}\n"
            "Draft the Reddit first post (link goes in the URL field, not the body).")
    content = core_ai_chat(cfg, POST_SYSTEM, user, temperature=0.4)
    data = extract_json_obj(content) or {}
    post_title = (data.get("post_title") or "").strip() or title
    post_body = (data.get("post_body") or "").strip()

    utm_url, utm_note = "", ""
    if source.startswith("http") and campaign:
        try:
            utm_url, utm_note = core.build_utm_url(source, "reddit", campaign,
                                                   content="post")
        except Exception as e:
            utm_note = core.friendly_error(e)

    return {
        "kind": "reddit_post_draft",
        "channel": "reddit",
        "source": source,
        "subreddit": subreddit or "",
        "mode": "link" if mode == "link" and source.startswith("http") else "text",
        "post_title": post_title,
        "post_body": post_body,
        "disclosure": DISCLOSURE if DISCLOSURE.lower() not in post_body.lower() else "",
        "link": utm_url,
        "campaign": campaign,
        "utm_note": utm_note,
        "created_at": time.strftime("%Y-%m-%d %H:%M"),
        "note": "默认干跑：未提交 Reddit；人工复制发布后可 --register 记台账。",
    }


def register_post_draft(draft, status="待发"):
    """把草稿登记进 ⑧ 投放台账（placements.xlsx）。

    text self post 没有 UTM 目标链接（add_placement 对空 URL 有专门分支），
    链接列留空、发布后回补 post_url；不要把本地文件路径塞进 build_utm_url。
    """
    src = draft.get("source") or ""
    topic = (draft.get("post_title") or src or "reddit-post")[:80]
    link = draft.get("link") or ""
    note = draft.get("note", "")
    if not link:
        note = (note + " text self post：目标列无 URL，未打 UTM；"
                "发布后请把帖子 URL 回填到「帖子URL」列").strip()
    return core.add_placement(
        topic, link, "reddit",
        draft.get("campaign") or "reddit-organic",
        content="post", note=note,
        status=status, post_url="")


# ---------- Reddit API（未实测；需自建 App 凭据） ----------

# 账号事实（2026-12-08 实测）：品牌号是 Dry-Psychology-6595，r/fitfever 为其自有版面；
# u/fitfeverwear 这个用户名不存在。--submit 只允许自用版面，公共版一律人工复制。
REDDIT_ACCOUNT = "Dry-Psychology-6595"
REDDIT_OWN_VENUES = ("fitfever", "u_Dry-Psychology-6595")


class RedditApiError(RuntimeError):
    pass


def load_reddit_app(path=None):
    """读 data/reddit-app.txt（gitignore）：client_id / client_secret / username / password。"""
    p = Path(path) if path else REDDIT_APP_FILE
    if not p.exists():
        return None
    vals = {}
    for line in p.read_text(encoding="utf-8").splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            vals[k.strip().lower()] = v.strip()
    need = ["client_id", "client_secret", "username", "password"]
    if not all(vals.get(k) for k in need):
        return None
    return vals


def _reddit_headers(token):
    return {"Authorization": f"Bearer {token}",
            "User-Agent": f"fitfeverwear-seo-tool/0.1 (by /u/{REDDIT_ACCOUNT})"}


def is_own_venue(subreddit):
    """目标版面是否为本工具的自用版面（大小写/u_ 前缀不敏感）。"""
    key = (subreddit or "").strip().lower()
    return any(key == v.lower() or key == v.lower().replace("u_", "")
               for v in REDDIT_OWN_VENUES)


def reddit_token(app):
    resp = requests.post(
        "https://www.reddit.com/api/v1/access_token",
        auth=(app["client_id"], app["client_secret"]),
        data={"grant_type": "password", "username": app["username"],
              "password": app["password"]},
        headers={"User-Agent": _reddit_headers("")["User-Agent"]},
        timeout=30,
    )
    if resp.status_code != 200:
        raise RedditApiError(f"Reddit 取 token 失败 HTTP {resp.status_code}: "
                             f"{resp.text[:200]}")
    body = resp.json()
    token = body.get("access_token")
    if not token:
        raise RedditApiError(f"Reddit 未返回 access_token: {str(body)[:200]}")
    return token


def submit_reddit_post(app, subreddit, title, mode="link", link="", body="",
                       allow_public=False):
    """真实发帖（link/text）。⚠️ 尚未实测：首次请单条、小流量、自用版面验证。

    安全边界：默认只允许自用版面（r/fitfever / 本人主页）；发公共版必须显式
    allow_public=True，且仍强烈建议人工复制发布（见操作手册 §四红线）。
    """
    if not is_own_venue(subreddit) and not allow_public:
        raise RedditApiError(
            f"安全边界：--submit 仅限自用版面 {REDDIT_OWN_VENUES}；"
            "公共版请人工复制发布，或显式传 allow_public=True")
    token = reddit_token(app)
    params = {"api_type": "json", "sr": subreddit, "title": title,
              "resubmit": False, "sendreplies": True}
    if mode == "link":
        params["kind"] = "link"
        params["url"] = link
    else:
        params["kind"] = "self"
        params["text"] = body
    resp = requests.post("https://oauth.reddit.com/api/submit",
                         headers=_reddit_headers(token), data=params, timeout=30)
    try:
        out = resp.json()
    except ValueError:
        out = {"raw": resp.text[:300]}
    if resp.status_code != 200:
        raise RedditApiError(f"发帖失败 HTTP {resp.status_code}: {str(out)[:300]}")
    return out


# ---------- 引用审计（SKILL 第 1 屏真实来源引用落实情况） ----------

_SOCIAL_MARKERS = ("reddit.com", "r/", "u/", "reddit user", "reddit",
                   "instagram", "pinterest", "quora")


def audit_citations(urls, proxies=None):
    """检查已发布文章正文里是否有真实社媒来源引用（含是否落在第 1 屏）。

    只做「有没有标记」的启发式检查，不对内容真实性下结论。
    """
    rows = []
    for u in urls:
        row = {"url": u, "ok": False, "has_marker": False,
               "first_screen": False, "markers": [], "error": ""}
        try:
            page = core._fetch_page_html(u, proxies=proxies)
            text = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", page or "",
                          flags=re.I | re.S)
            text = _html.unescape(re.sub(r"\s+", " ",
                                         re.sub(r"<[^>]+>", " ", text))).strip()
            low = text.lower()
            found = [m for m in _SOCIAL_MARKERS if m in low]
            row["has_marker"] = bool(found)
            row["markers"] = found
            row["first_screen"] = bool(found) and any(
                m in low[:900] for m in found)
            row["ok"] = True
        except Exception as e:
            row["error"] = core.friendly_error(e)
        rows.append(row)
    covered = sum(1 for r in rows if r["has_marker"])
    first = sum(1 for r in rows if r["first_screen"])
    return {
        "kind": "citation_audit",
        "generated_at": time.strftime("%Y-%m-%d %H:%M"),
        "stats": {"urls": len(rows), "ok": sum(1 for r in rows if r["ok"]),
                  "with_marker": covered, "first_screen": first},
        "items": rows,
    }


# ---------------------------------------------------------------------------
# 引蜘蛛闭环（截图④）：台账「已发」的 Reddit 帖 → 三件套行动清单
#   ① 站内文章内链 / Reddit 原生 Embed（配对按关键词重合度，拿不准就不配）
#   ② GSC 请求收录该文（Indexing API 实际仅 JobPosting/VideoObject 可用，
#      普通页走人工清单：只出 URL + 操作路径，工具不代提交）
#   ③ X / Pinterest 同步文案草稿
# 完成后回台账备注加 [spider-done]，下次运行自动跳过（redo=True 强制重来）。
# ---------------------------------------------------------------------------

_SPIDER_STOP = {
    "the", "and", "for", "with", "that", "this", "from", "your", "you",
    "are", "what", "how", "best", "does", "have", "has", "was", "were",
    "will", "can", "should", "about", "into", "after", "before", "under",
    "over", "when", "which", "their", "they", "them", "then", "than",
    "more", "most", "other", "some", "like", "just", "also", "but", "not",
    "all", "any", "out", "our", "https", "www", "com",
}

SPIDER_INDEXING_NOTE = (
    "可用 core.request_indexing 走 Indexing API 提交 URL_UPDATED（实测普通文章也会被受理，"
    "返回 urlNotificationMetadata；是否加速收录以 GSC 索引状态为准，Google 对该 API 的承诺"
    "主要面向 JobPosting/VideoObject）。检查现状用 core.check_index（urlInspection/index:inspect）。"
    "人工兜底入口是 GSC「网址检查 → 请求编入索引」（inspect_links 一键直达）。")


def _kw_tokens(text):
    """关键词 token：连字符也拆开（"Wear-Tester" → wear + tester），
    否则 topic 的复合词与 URL slug 的 split('-') 词元永远不相交、配对必然跑偏。"""
    return {w for w in re.findall(r"[a-z0-9']+", (text or "").lower())
            if len(w) >= 4 and w not in _SPIDER_STOP}


def match_article(topic, urls):
    """给 Reddit 选题配一篇站内已发布文章（比对 URL slug 的关键词重合度）。

    返回 (url, score)；score=0 表示没配上（宁可不配，不乱指路）。
    """
    tk = _kw_tokens(topic)
    best, best_score = None, 0
    for u in urls or []:
        seg = str(u).split("?")[0].rstrip("/").rsplit("/", 1)[-1]
        score = len(tk & {t for t in seg.split("-") if len(t) >= 4})
        if score > best_score:
            best, best_score = u, score
    return best, best_score


def reddit_embed_block(post_url):
    """WordPress Gutenberg 的 Reddit 原生 Embed 块代码（粘贴到文章编辑器）。"""
    return (
        f'<!-- wp:embed {{"url":"{post_url}","type":"rich","providerNameSlug":"reddit","responsive":true}} -->\n'
        '<figure class="wp-block-embed is-type-rich is-provider-reddit wp-block-embed-reddit">\n'
        f'<div class="wp-block-embed__wrapper">\n{post_url}\n</div>\n'
        "</figure>\n"
        "<!-- /wp:embed -->")


def _read_published_urls(urls_file=""):
    p = Path(urls_file) if urls_file else core.PUBLISHED_URLS_PATH
    if not p.is_absolute():
        p = BASE_DIR / p
    if not p.exists():
        return []
    return [l.strip() for l in p.read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.strip().startswith("#")]


def build_spider_checklist(placements=None, urls_file="", redo=False):
    """扫台账：状态=已发 的 Reddit 行 → 每条生成引蜘蛛三件套清单。

    placements 留空则读 data/placements.xlsx（core.load_placements）。
    备注含 [spider-done] 的行默认跳过；redo=True 全部重出。
    """
    rows = placements if placements is not None else core.load_placements()
    urls = _read_published_urls(urls_file)
    items, seen, skipped = [], set(), 0
    for r in rows:
        if str(r.get("渠道", "")).strip() != "Reddit":
            continue
        if str(r.get("状态", "")).strip() != "已发":
            continue
        post_url = str(r.get("帖子URL", "") or "").strip()
        note = str(r.get("备注", "") or "")
        if not post_url or post_url in seen or ("[spider-done]" in note and not redo):
            skipped += 1
            continue
        seen.add(post_url)
        topic = str(r.get("内容标题", "") or post_url).strip()
        article, score = match_article(topic, urls)
        sub = parse_reddit_url(post_url).get("subreddit") or ""
        t = topic[:80]
        items.append({
            "reddit_post": post_url,
            "topic": topic,
            "posted_on": str(r.get("日期", "") or ""),
            "matched_article": article,
            "match_score": score,
            "actions": {
                "where": "已匹配文章的尺码选择器上方 / 评论区上方，或第 1 屏来源引用处（手册 §二）",
                "wp_embed_block": reddit_embed_block(post_url),
                "internal_link_plain": post_url,
                "cache_verify_url": (
                    f"{article}?ai_verify={int(time.time() * 1000)}" if article else ""),
                "gsc_request_indexing": {
                    "urls": [article] if article else [],
                    "inspect_links": _gsc_inspect_links([article] if article else []),
                    "how": SPIDER_INDEXING_NOTE,
                },
                "x_copy": [
                    f"r/{sub} 里关于「{t}」的讨论值得一看：{post_url}",
                    (f"我们把 Reddit 上「{t}」的真实讨论整理成了选购指南：{article}"
                     f"（原帖：{post_url}）") if article else "",
                ],
                "pinterest": {
                    "pin_title": t,
                    "pin_description": (
                        f"来自 Reddit r/{sub} 的真实讨论：「{t}」。"
                        + (f"完整选购指南在站内：{article}" if article else "")),
                    "destination_link": article or "",
                    "source_link": post_url,
                    "note": "图钉用文章特色图；来源链接放 Reddit 原帖以加速爬虫发现（截图④口径）。",
                },
                "mark_done": "完成后回台账该行备注追加 [spider-done]，下次运行自动跳过",
            },
        })
    return {
        "kind": "spider_checklist",
        "generated_at": time.strftime("%Y-%m-%d %H:%M"),
        "stats": {"items": len(items), "skipped": skipped,
                  "articles_matched": sum(1 for i in items if i["matched_article"])},
        "items": items,
    }


def _gsc_site_url():
    """从 config.json 读 GSC 资源前缀（如 https://www.fitfeverwear.com/）。"""
    try:
        cfg = json.loads((BASE_DIR / "config.json").read_text(encoding="utf-8"))
        return str(cfg.get("gsc_site_url") or "").strip().rstrip("/")
    except (OSError, json.JSONDecodeError):
        return ""


def _gsc_inspect_links(urls):
    """GSC 检查直达链接：点开即「请求编入索引」界面，把人工动作压到一次点击。

    Indexing API 不支持普通文章，只能人工在 GSC 界面提交；这里给出直链减少找路成本。
    """
    site = _gsc_site_url()
    if not site:
        return []
    from urllib.parse import quote
    resource = quote(site + "/", safe="")
    return [
        "https://search.google.com/search-console/inspect?resource_id="
        + resource + "&q=" + quote(u, safe="")
        for u in urls if u
    ]


# ---------------------------------------------------------------------------
# Facebook 群组（截图②）：群名录 + 群帖草稿（一律人工发布，工具只出稿）
# ---------------------------------------------------------------------------
FB_GROUPS_FILE = BASE_DIR / "data" / "facebook_groups.json"

DEFAULT_FB_GROUPS = {
    "updated_at": "2026-12-08",
    "source": ("需求方截图②「Facebook 兴趣群组」（2026-12-08 尝试在线核实："
               "本机网络对 facebook.com 连接重置，群存在性/活跃度未逐一验证）；"
               "入群前人工确认群仍活跃、群规允许，再发"),
    "groups": [
        {"name": "Running Moms", "niche": "跑步/宝妈", "promo_day": "",
         "strategy": "日常打卡互动为主，聊跑步装备痛点（防磨/支撑）"},
        {"name": "Pilates Lovers", "niche": "普拉提练习者", "promo_day": "",
         "strategy": "版型/舒适/Studio-to-Street 穿搭分享"},
        {"name": "Plus Size Fitness", "niche": "大码健身女性", "promo_day": "",
         "strategy": "包容性尺码、支撑实测，表达尊重"},
        {"name": "Fuller Bust Fitness", "niche": "大胸健身女性", "promo_day": "",
         "strategy": "高强支撑、尺码对照经验"},
        {"name": "Promo Friday（各群指定推广贴）", "niche": "品牌推广位",
         "promo_day": "Friday",
         "strategy": "仅在该群允许品牌推广的指定日发布群友专属折扣码；非推广日不发含品牌内容"},
    ],
}

FB_GROUP_SYSTEM = """You are a community manager for fitfeverwear, a US-market women's performance activewear brand.
Write a Facebook GROUP post for the group "{group_name}" ({niche}). Group strategy: {strategy}
Rules:
- 80-200 words; first sentence = one concrete scenario or question, never an ad opener.
- Middle: one genuinely useful detail (fit tip / fabric tech / sizing honesty), first-person experience tone.
- End with one real question to invite comments.
- NO links in the body (most groups delete link posts); link guidance goes in first_comment only.
- Brand spelling exactly "fitfeverwear"; if brand-side, disclose honestly.
- No emojis, no ALL CAPS, no price list, no discount codes unless the group's promo day applies.
Output ONLY JSON {{"post_body": "...", "first_comment": "..."}}.
"""


def ensure_fb_groups_file():
    """群名录不存在时用内置默认落盘（data/ 已 gitignore）。"""
    if not FB_GROUPS_FILE.exists():
        FB_GROUPS_FILE.parent.mkdir(parents=True, exist_ok=True)
        FB_GROUPS_FILE.write_text(
            json.dumps(DEFAULT_FB_GROUPS, ensure_ascii=False, indent=2),
            encoding="utf-8")
    return FB_GROUPS_FILE


def load_fb_groups():
    try:
        return json.loads(ensure_fb_groups_file().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return dict(DEFAULT_FB_GROUPS)


def pick_fb_group(name):
    """按群名精确/包含匹配；找不到返回 None。"""
    groups = load_fb_groups().get("groups") or []
    key = (name or "").strip().lower()
    for g in groups:
        if str(g.get("name", "")).lower() == key:
            return g
    for g in groups:
        if key and key in str(g.get("name", "")).lower():
            return g
    return None


def _source_context(source, proxies=None):
    """文章 URL → 页面上下文；本地文件 → 文本头。"""
    if source.startswith("http"):
        ctx = _page_context(source, proxies=proxies)
        return ctx["title"], ctx["description"], ctx["text_head"]
    p = Path(source)
    if not p.is_absolute():
        p = BASE_DIR / p
    text = p.read_text(encoding="utf-8")
    title = text.splitlines()[0].lstrip("# ").strip() if text else ""
    return title, "", text[:1200]


def fb_group_draft(cfg, group_name, source, proxies=None):
    """生成一篇 FB 群组帖草稿（只出稿，不落台账）。

    source = 文章 URL / 本地 md / 直接一句主题。
    """
    g = pick_fb_group(group_name)
    if not g:
        raise ValueError(
            f"群名录里没有「{group_name}」；先跑 fb-list 查看，或先补录 data/facebook_groups.json")
    title, desc, body = _source_context(source, proxies=proxies)
    system = FB_GROUP_SYSTEM.format(
        group_name=g["name"], niche=g.get("niche", ""),
        strategy=g.get("strategy", ""))
    user = (f"Topic/article title: {title}\nSummary/excerpt: {desc}\n"
            f"Body head: {body[:500]}\nDraft the group post as specified.")
    content = core_ai_chat(cfg, system, user, temperature=0.4)
    data = extract_json_obj(content) or {}
    pb = (data.get("post_body") or "").strip()
    promo = bool(g.get("promo_day"))
    return {
        "kind": "fb_group_draft",
        "channel": "facebook-group",
        "group": g["name"],
        "promo_day": g.get("promo_day") or "",
        "source": source,
        "post_body": pb,
        "first_comment": (data.get("first_comment") or "").strip(),
        "lint": lint_social_copy(pb, min_words=80, max_words=200),
        "created_at": time.strftime("%Y-%m-%d %H:%M"),
        "note": ("仅草稿：人工核查后复制到对应群；正文不带链接，链接只放首条评论且仅在有人问时。"
                 + (f" 该群推广日={g['promo_day']}，折扣码须人工确认群规允许后才放。"
                    if promo else "")),
    }


def register_fb_draft(draft, campaign="fb-group-organic", status="待发"):
    """把 FB 群帖草稿登记进 ⑧ 投放台账（渠道 facebook-group）。"""
    src = draft.get("source") or ""
    topic = (draft.get("post_body") or draft.get("group") or "fb-group-post")[:80]
    return core.add_placement(
        topic, src if src.startswith("http") else "", "facebook-group",
        campaign, content="post", note=draft.get("note", ""),
        status=status, post_url="")
