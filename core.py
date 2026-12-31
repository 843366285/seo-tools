"""fitfeverwear SEO 工具 - 核心逻辑
供 CLI 脚本（scripts/）和桌面/Web 应用（app.py）共用。
"""
import base64
import html
import json
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlparse

import pandas as pd
import requests
import runtime_paths
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

SERPER_URL = "https://google.serper.dev/search"
SERPBASE_URL = "https://api.serpbase.dev/google/search"

# SERP 数据源：① 数据采集用哪家。改这个即改 ① 的调用方式与字段解析。
# serpbase —— $3 起 / 额度不过期；serper —— 2500 次免费额度。
SERP_PROVIDERS = {
    "serpbase": "SerpBase",
    "serper": "Serper.dev",
}
DEFAULT_SERP_PROVIDER = "serpbase"

# 标准说明书（唯一事实来源）：③ 生成时的写作原则与文章结构都从这里读。
# 改这个文件即改工具行为；文件缺失时回落到下方 DEFAULT_* 常量。
# BASE_DIR = 可写数据根（exe 旁 / 仓库根）；RESOURCE_DIR = 随包资源根（web、templates）。
BASE_DIR = runtime_paths.data_dir()
RESOURCE_DIR = runtime_paths.resource_dir()
SKILL_PATH = RESOURCE_DIR / "templates" / "fitfeverwear-seo-content-SKILL.md"

# 已发布 URL 登记表（④ 发布成功后自动追加，⑤ 与流水线读取）
PUBLISHED_URLS_PATH = BASE_DIR / "data" / "published_urls.txt"

SCORE_COLS = [
    ("受众相关", 0.20),
    ("痛点强度", 0.20),
    ("商业距离", 0.20),
    ("能力匹配", 0.15),
    ("SEO/GEO潜力", 0.05),
    ("证据强度", 0.10),
    ("差异化", 0.05),
    # 渠道适配：同一选题在 Google 是明确搜索意图，在 Facebook 群组可能只是闲聊。
    # 权重从 SEO/GEO 潜力里拆出 5%（两者本是同一件事的不同渠道形态）。
    ("渠道适配", 0.05),
]

# Step 6 回 Tracking：发布后 7 天 / 14 天回填，用于把结果反馈回选题评分
TRACKING_COLS = ["已发布URL", "收录?", "排名", "展示次数", "点击次数", "询盘数"]
# 历史表现两列：⑤+ 回填时写入「历史表现」标签与「表现修正」数值；优先级公式
# 引用表现修正（空 = 0），让「效果 → 选题」飞轮在评分决策里可见。
PERF_COLS = ["历史表现", "表现修正"]
TOPIC_BINDINGS_PATH = BASE_DIR / "data" / "topic_bindings.json"


def _canon_url(u):
    """URL 规范化（仅用于比较/去重）：小写 scheme+host、去 www.、去尾斜杠、去 fragment。

    存储一律保留原样——已发布清单（如 fitfeverwear.com/x/）与 WP 返回的
    link（www.fitfeverwear.com/x/）指向同一页但字符串不同，不规范化会让
    待绑定/已映射判断漏掉它们。
    """
    s = (u or "").strip()
    if not s:
        return ""
    try:
        p = urlparse(s)
    except Exception:
        return s
    host = (p.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = p.path.rstrip("/") or "/"
    return f"{p.scheme.lower()}://{host}{path}" + (f"?{p.query}" if p.query else "")


# ---------- AI 模型服务商 ----------
# 均为 OpenAI 兼容的 {base_url}/chat/completions 接口，Bearer 认证。
# key 指向 config.json 中存放该服务商 API Key 的字段名。
PROVIDERS = {
    "deepseek": {
        "name": "DeepSeek",
        "base_url": "https://api.deepseek.com",
        "model": "deepseek-flash",
        "key": "deepseek_api_key",
        "doc": "https://platform.deepseek.com/",
    },
    "u2-flash": {
        "name": "云知声 U2-Flash",
        "base_url": "https://maas-api.unisound.com/v1",
        "model": "u2-flash",
        "key": "u2_flash_api_key",
        "doc": "https://maas.unisound.com/",
    },
    "spark-x2.6": {
        "name": "讯飞星火 Spark X2.6",
        "base_url": "https://maas-api.cn-huabei-1.xf-yun.com/v2",
        "model": "spark-x2.6",
        "key": "spark_x26_api_key",
        "doc": "https://maas.xfyun.cn/modelSquare",
    },
    "custom": {
        "name": "自定义",
        "base_url": "",
        "model": "",
        "key": "custom_api_key",
        "doc": "",
    },
}

DEFAULT_PROVIDER = "deepseek"

# 各服务商可选的模型名。用于识别「切换服务商后残留在 config.json 里的别家模型」这类脏值。
PROVIDER_MODELS = {
    "deepseek": ("deepseek-flash", "deepseek-v4-pro"),
    "u2-flash": ("u2-flash",),
    "spark-x2.6": ("spark-x2.6",),
}

# 历史版本遗留的模型名 → 现行名称。旧 config.json 里的值会自动归一。
LEGACY_MODEL_ALIASES = {"deepseek-v4-flash": "deepseek-flash"}


def _norm_model(name):
    return LEGACY_MODEL_ALIASES.get(name, name)


def _normalize_model(provider, model):
    """把脏模型名归一成当前服务商可用的名字。

    - 旧版本遗留名（deepseek-v4-flash）先映射到现名；
    - 映射后若属于别家服务商，说明是切换服务商时漏写的脏值，回落到本服务商默认；
    - 不认识的名字视为用户显式填写的自定义模型，原样保留。
    """
    model = _norm_model(model)
    if provider == "custom" or not model:
        return model
    own = {_norm_model(m) for m in PROVIDER_MODELS.get(provider, ())}
    if model in own:
        return model
    for p, models in PROVIDER_MODELS.items():
        if p == provider:
            continue
        if model in {_norm_model(m) for m in models}:
            return PROVIDERS[provider]["model"]
    return model


def _normalize_base_url(provider, base_url):
    """别家服务商的接口地址视为脏值，回落到本服务商预设；自建网关地址原样保留。"""
    if provider == "custom" or not base_url:
        return base_url
    preset_base = PROVIDERS[provider]["base_url"]
    known = {p["base_url"] for p in PROVIDERS.values() if p["base_url"]}
    if base_url in known and base_url != preset_base:
        return preset_base
    return base_url


def resolve_ai_config(cfg):
    """按 ai_provider 解析实际调用的 key / base_url / model。

    cfg 中显式填写的 deepseek_base_url / deepseek_model 优先于预设，
    方便用户用自建网关或同名模型的自定义部署；但明显属于别家服务商的
    脏值会被自动纠正，避免「服务商已切换、模型名还留着上一家」。
    """
    provider = cfg.get("ai_provider") or DEFAULT_PROVIDER
    preset = PROVIDERS.get(provider)
    if preset is None:
        provider, preset = DEFAULT_PROVIDER, PROVIDERS[DEFAULT_PROVIDER]
    return {
        "provider": provider,
        "name": preset["name"],
        "api_key": cfg.get(preset["key"]) or cfg.get("deepseek_api_key") or "",
        "base_url": _normalize_base_url(
            provider, cfg.get("deepseek_base_url") or "") or preset["base_url"],
        "model": _normalize_model(
            provider, cfg.get("deepseek_model") or "") or preset["model"],
    }


# ---------- SERP ----------

def _norm_organic(items):
    """把不同数据源的 organic 结果统一成 position/title/link/snippet。"""
    out = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        out.append({
            "position": it.get("position"),
            "title": it.get("title") or "",
            "link": it.get("link") or it.get("url") or "",
            "snippet": it.get("snippet") or it.get("description") or "",
        })
    return out


def _norm_paa(items):
    """把不同数据源的 PAA 统一成 question/link/snippet。"""
    out = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        out.append({
            "question": it.get("question") or it.get("title") or "",
            "link": it.get("link") or it.get("url") or "",
            "snippet": it.get("snippet") or it.get("answer") or it.get("description") or "",
        })
    return out


def _serper_search(query, api_key, gl, hl, num):
    resp = requests.post(
        SERPER_URL,
        headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
        data=json.dumps({"q": query, "num": num, "gl": gl, "hl": hl}),
        timeout=30,
    )
    resp.raise_for_status()
    body = resp.json()
    return {
        "organic": _norm_organic(body.get("organic")),
        "peopleAlsoAsk": _norm_paa(body.get("peopleAlsoAsk")),
        "credits": body.get("credits"),
    }


def _serpbase_search(query, api_key, gl, hl, num):
    resp = requests.post(
        SERPBASE_URL,
        headers={"X-API-Key": api_key, "Content-Type": "application/json"},
        data=json.dumps({
            "q": query, "gl": gl, "hl": hl, "num": num, "device": "pc",
        }),
        timeout=30,
    )
    resp.raise_for_status()
    body = resp.json()
    status = body.get("status")
    # HTTP 200 不代表成功：SerpBase 用 status == 0 表示成功，失败的搜索不扣费
    if status is not None and status not in (0, "0"):
        raise RuntimeError(
            f"SerpBase 返回失败（status={status}）: "
            f"{body.get('message') or body.get('error') or '未知错误'}"
        )
    return {
        "organic": _norm_organic(
            body.get("organic") or body.get("organic_results")
        ),
        "peopleAlsoAsk": _norm_paa(
            body.get("peopleAlsoAsk")
            or body.get("people_also_ask")
            or body.get("questions")
        ),
        "credits": body.get("credits_charged"),
    }


def serp_search(query, api_key, gl="us", hl="en", num=20, provider=None):
    """调用所选 SERP 数据源，返回归一化结果。

    返回 {"organic": [...], "peopleAlsoAsk": [...], "credits": ...}
    下游（serp_collect）只认这个形状，新增数据源只需在此处适配。
    """
    provider = (provider or DEFAULT_SERP_PROVIDER).lower()
    if provider == "serper":
        return _serper_search(query, api_key, gl=gl, hl=hl, num=num)
    if provider == "serpbase":
        return _serpbase_search(query, api_key, gl=gl, hl=hl, num=num)
    raise ValueError(
        f"未知的 SERP 数据源: {provider}（可选: {', '.join(SERP_PROVIDERS)}）"
    )


SERP_SEED_LOG_PATH = BASE_DIR / "data" / "serp_seed_log.json"


def load_serp_seed_log():
    """读 SERP 采集日志：{"seeds": {seed: {done_at, queries, rows, file}}}。"""
    try:
        return json.loads(SERP_SEED_LOG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"seeds": {}, "updated_at": ""}


def _save_serp_seed_log(log):
    SERP_SEED_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    log["updated_at"] = time.strftime("%Y-%m-%d %H:%M")
    SERP_SEED_LOG_PATH.write_text(
        json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")


def mark_serp_seed_done(seed, queries=0, rows=0, file=""):
    """记录某 seed 已采集完成；增量模式据此跳过重复采集（省额度）。"""
    if not seed:
        return
    log = load_serp_seed_log()
    log.setdefault("seeds", {})[seed] = {
        "done_at": time.strftime("%Y-%m-%d %H:%M"),
        "queries": int(queries), "rows": int(rows), "file": str(file),
    }
    _save_serp_seed_log(log)


def serp_seed_done(seed):
    """该 seed 是否已采集过（日志口径）。"""
    return bool((load_serp_seed_log().get("seeds") or {}).get(seed))


def resolve_serp_config(cfg):
    """按配置选出 SERP 数据源与对应的 API Key。

    返回 {"provider", "name", "api_key", "key_field"}
    """
    provider = (cfg.get("serp_provider") or DEFAULT_SERP_PROVIDER).lower()
    if provider not in SERP_PROVIDERS:
        provider = DEFAULT_SERP_PROVIDER
    key_field = "serpbase_api_key" if provider == "serpbase" else "serper_api_key"
    return {
        "provider": provider,
        "name": SERP_PROVIDERS[provider],
        "api_key": (cfg.get(key_field) or "").strip(),
        "key_field": key_field,
    }


# ---------- Google 检索式（dorks） ----------
# 一条检索式 = 一次 SERP 调用。默认渠道下 standard 5 条、deep 9 条；
# 每多选一个社交渠道会多 2 条（Facebook）或 1 条（Reddit / Quora）。
DORK_MODES = {
    "plain": "基础（仅原词，1 次调用）",
    "standard": "标准（标题 + URL + 各渠道讨论帖）",
    "deep": "深度（+ 提问 / 购买 / 对比 + 竞品）",
}

# 渠道：决定去哪个平台捞内容。
# 当前 serpbase / serper 都只提供 Google SERP，所以「渠道」= 用 site: 限定符
# 把 Google 索引里该平台的公开内容捞出来（不需要额外平台 API）。
SERP_CHANNELS = {
    "google": "Google 通用",
    "facebook": "Facebook",
    "reddit": "Reddit",
    "quora": "Quora",
}
DEFAULT_CHANNELS = ["google", "reddit", "quora"]


def build_dork_queries(seed, mode="standard", competitor=None, channels=None):
    """把一个种子关键词展开成一组检索式（dorks）。

    mode:
      plain    —— 只用原始关键词（等价于从前的行为）
      standard —— 标题含词 / URL 含词 + 各渠道讨论帖
      deep     —— standard + how to / best / vs + related:竞品（需 competitor）

    channels: 渠道列表，取自 SERP_CHANNELS 的键。
      None（默认）—— 与旧版完全一致：Google + Reddit + Quora
      显式传入   —— 只展开指定渠道；plain 模式下也会展开社交渠道
                      （plain + 显式渠道 = 只要社交平台的原词检索）

    返回按出现顺序去重的字符串列表。
    """
    seed = (seed or "").strip().strip('"')
    if not seed:
        return []

    explicit = channels is not None
    chans = [str(c).strip().lower() for c in (channels or []) if str(c).strip()]
    if not explicit:
        chans = list(DEFAULT_CHANNELS)
    chans = [c for c in chans if c in SERP_CHANNELS] or ["google"]

    # plain 模式下社交渠道默认不展开（保持旧行为），显式指定时才展开
    social_ok = mode != "plain" or explicit

    queries = []

    if "google" in chans:
        queries.append(seed)
        if mode != "plain":
            queries.append(f'intitle:"{seed}"')
            queries.append(f'inurl:"{seed}"')

    # Facebook：先取群组帖（B2B 采购方多在群组里），再用全站检索兜底
    if "facebook" in chans and social_ok:
        queries.append(f'"{seed}" site:facebook.com/groups')
        queries.append(f'"{seed}" site:facebook.com')

    if "reddit" in chans and social_ok:
        queries.append(f'"{seed}" site:reddit.com')

    if "quora" in chans and social_ok:
        queries.append(f'"{seed}" site:quora.com')

    # 深度模式的扩展检索式放在最后，保持与旧版的顺序一致
    if "google" in chans and mode == "deep":
        queries.append(f'"how to {seed}"')
        queries.append(f'"best {seed}"')
        queries.append(f'"{seed} vs"')
        if competitor:
            queries.append(f"related:{(competitor or '').strip()}")

    seen, out = set(), []
    for item in queries:
        item = item.strip()
        if item and item.lower() not in seen:
            seen.add(item.lower())
            out.append(item)
    return out


def describe_platform(query):
    """判断一条检索式指向哪个平台（google / facebook / reddit / quora）。"""
    s = (query or "").lower()
    if "site:facebook.com" in s:
        return "facebook"
    if "site:reddit.com" in s:
        return "reddit"
    if "site:quora.com" in s:
        return "quora"
    return "google"


# 各渠道对应的域名，用于校验结果是否真的落在该平台
CHANNEL_DOMAINS = {
    "facebook": "facebook.com",
    "reddit": "reddit.com",
    "quora": "quora.com",
}


def is_on_channel(url, platform):
    """结果 URL 是否真的落在该渠道的域名上。

    搜索引擎会放宽 site: 限定符（实测 "x" site:facebook.com 会混进
    Alibaba / Reddit 等站外结果），所以必须逐条校验，否则站外噪音会被
    当成该平台的讨论帖进入选题池。
    """
    domain = CHANNEL_DOMAINS.get((platform or "google").lower())
    if not domain:
        return True  # google 渠道不限域名
    return domain in (url or "").lower()


def describe_query(query):
    """给一条检索式标一个中文「通道」名，便于看出数据来自哪条检索式。"""
    s = (query or "").strip()
    if s.startswith("related:"):
        return "竞品发现"
    if s.startswith("intitle:"):
        return "标题含词"
    if s.startswith("inurl:"):
        return "URL 含词"
    if "site:facebook.com/groups" in s:
        return "Facebook 群组"
    if "site:facebook.com" in s:
        return "Facebook 主页"
    if "site:reddit.com" in s:
        return "Reddit 讨论"
    if "site:quora.com" in s:
        return "Quora 讨论"
    if s.startswith('"how to '):
        return "信息型提问"
    if s.startswith('"best '):
        return "购买意图"
    if " vs" in s:
        return "对比检索"
    return "基础检索"


def serp_collect(queries, api_key, gl="us", hl="en", provider=None):
    """批量采集 SERP，返回 DataFrame（含 channel 通道名 / platform 平台列）"""
    rows = []
    for q in queries:
        platform = describe_platform(q)
        data = serp_search(q, api_key, gl=gl, hl=hl, provider=provider)
        for r in data.get("organic", []):
            rows.append({
                "query": q,
                "channel": describe_query(q),
                "platform": platform,
                "on_channel": is_on_channel(r.get("link", ""), platform),
                "type": "organic",
                "position": r.get("position"),
                "title": r.get("title", ""),
                "url": r.get("link", ""),
                "snippet": r.get("snippet", ""),
            })
        for paa in data.get("peopleAlsoAsk", []):
            rows.append({
                "query": q,
                "channel": describe_query(q),
                "platform": platform,
                "on_channel": True,
                "type": "PAA",
                "position": None,
                "title": paa.get("question", ""),
                "url": paa.get("link", ""),
                "snippet": paa.get("snippet", ""),
            })
        time.sleep(1)
    return pd.DataFrame(rows)


# ---------- 选题 ----------

def extract_topics(df):
    """从 SERP 原始数据提取候选选题

    社交渠道的 organic 结果会过滤掉 on_channel=False 的站外噪音
    （搜索引擎放宽 site: 限定符所致）；PAA 问句无论落在哪个域名都保留，
    因为它本身就是读者真实提出的问题。
    """
    platform_of = (
        (lambda r: r.get("platform") or "google") if "platform" in df.columns
        else (lambda r: "google")
    )

    def source_label(kind, platform, query):
        if (platform or "google") == "google":
            return f"PAA: {query}" if kind == "PAA" else f"竞品: {query}"
        name = SERP_CHANNELS.get(platform, platform)
        return f"{name} PAA: {query}" if kind == "PAA" else f"{name} 讨论: {query}"

    topics = []
    for _, r in df[df["type"] == "PAA"].iterrows():
        platform = platform_of(r)
        topics.append({
            "topic": r["title"],
            "source": source_label("PAA", platform, r["query"]),
            "source_url": r["url"],
            "channel": platform,
        })

    organic = df[df["type"] == "organic"]
    if "on_channel" in df.columns:
        # 老表没有该列时不做过滤，新表才剔除站外噪音
        organic = organic[organic["on_channel"].fillna(True).astype(bool)]
    for _, r in organic.iterrows():
        platform = platform_of(r)
        topics.append({
            "topic": r["title"],
            "source": source_label("organic", platform, r["query"]),
            "source_url": r["url"],
            "channel": platform,
        })
    out = pd.DataFrame(topics).drop_duplicates(subset=["topic"]).reset_index(drop=True)
    # 清洗 SERP 标题缺失时残留的噪声行：裸 URL、「Pin page」等占位文本
    def _clean(t):
        s = str(t or "").strip()
        if not s:
            return False
        low = s.lower()
        if low.startswith(("http://", "https://", "www.")):
            return False
        if low.rstrip("!") in {"pin page", "pinit", "pin it", "pinterest", "tweet", "share"}:
            return False
        return len(s) >= 6
    mask = out["topic"].map(_clean)
    dropped = int((~mask).sum())
    if dropped:
        print(f"提示：清洗掉 {dropped} 条噪声选题（裸 URL / 占位文本）")
    return out[mask].reset_index(drop=True)


def _band_formula(total_letter, row, adj_letter=None):
    """优先级公式：加权得分 + 表现修正（空单元格按 0）后分 P1/P2/P3。"""
    expr = f"{adj_letter}{row}+{total_letter}{row}" if adj_letter else f"{total_letter}{row}"
    return f'=IF({expr}>=4,"P1",IF({expr}>=3,"P2","P3"))'


def _rewrite_score_formulas(path):
    """（重）写评分表的「加权得分 / 优先级」公式列。

    pandas 全量重写（如 backfill_tracking）会把 openpyxl 写的公式抹成值/None，
    这里按表头列名动态定位并恢复；优先级公式引用「表现修正」列（缺列时退化为
    原公式）。评分区列名与 SCORE_COLS 不连续时跳过（返回 False），避免误伤
    被手工改过的表。
    """
    try:
        wb = load_workbook(path)
    except Exception:
        return False
    ws = wb.active
    header = {
        str(c.value).strip(): idx
        for idx, c in enumerate(ws[1], start=1)
        if c.value is not None
    }
    total_col = header.get("加权得分")
    band_col = header.get("优先级")
    if not (total_col and band_col):
        return False
    score_start = total_col - len(SCORE_COLS)
    if score_start < 1:
        return False
    names = [
        "" if ws.cell(row=1, column=c).value is None
        else str(ws.cell(row=1, column=c).value).strip()
        for c in range(score_start, total_col)
    ]
    if names != [n for n, _w in SCORE_COLS]:
        return False
    adj_col = header.get("表现修正")
    total_letter = get_column_letter(total_col)
    adj_letter = get_column_letter(adj_col) if adj_col else None
    for row in range(2, ws.max_row + 1):
        formula = "=" + "+".join(
            f"{w}*{get_column_letter(score_start + i)}{row}"
            for i, (_, w) in enumerate(SCORE_COLS)
        )
        ws.cell(row=row, column=total_col, value=formula).number_format = "0.00"
        ws.cell(row=row, column=band_col,
                value=_band_formula(total_letter, row, adj_letter))
    try:
        wb.save(path)
    except Exception:
        return False
    return True


def score_topics(input_path, output_path):
    """生成带公式的选题评分表

    「渠道」列从 SERP 来源平台派生（与 SERP_CHANNELS 的显示名一致），
    Excel 里可用下拉改；「渠道适配」据此人工打 1–5 分。
    """
    df = pd.read_excel(input_path)
    topics = extract_topics(df)

    if "channel" in topics.columns:
        topics["渠道"] = topics["channel"].map(
            lambda c: SERP_CHANNELS.get(str(c or "google").lower(), c)
        )
        topics = topics.drop(columns=["channel"])
    else:
        topics["渠道"] = None

    # 列位置全部动态计算：以后再加维度不用改这里
    score_start = len(topics.columns) + 1
    for name, _weight in SCORE_COLS:
        topics.insert(len(topics.columns), name, None)
    topics["加权得分"] = None
    topics["优先级"] = None
    for name in list(TRACKING_COLS) + PERF_COLS:
        topics[name] = None
    topics["备注"] = None

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    topics.to_excel(output_path, index=False)

    wb = load_workbook(output_path)
    ws = wb.active
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", start_color="D9E1F2")
        cell.alignment = Alignment(horizontal="center")

    score_end = score_start + len(SCORE_COLS) - 1
    total_col = score_end + 1
    band_col = total_col + 1
    last_row = max(ws.max_row, 2)

    # 渠道下拉 + 评分 1–5 校验：手填脏数据会让加权公式静默算错
    channel_col = get_column_letter(score_start - 1)
    dv_channel = DataValidation(
        type="list",
        formula1='"' + ",".join(SERP_CHANNELS.values()) + '"',
        allow_blank=True,
    )
    dv_channel.error = "只能选自：" + " / ".join(SERP_CHANNELS.values())
    ws.add_data_validation(dv_channel)
    dv_channel.add(f"{channel_col}2:{channel_col}{last_row}")

    dv_score = DataValidation(
        type="whole", operator="between", formula1="1", formula2="5", allow_blank=True
    )
    dv_score.error = "评分只能是 1–5 的整数"
    ws.add_data_validation(dv_score)
    dv_score.add(
        f"{get_column_letter(score_start)}2:{get_column_letter(score_end)}{last_row}"
    )

    for col in range(1, ws.max_column + 1):
        ws.column_dimensions[get_column_letter(col)].width = 18
    ws.column_dimensions["A"].width = 60  # 选题标题最长
    ws.column_dimensions["B"].width = 32
    ws.column_dimensions["C"].width = 26
    ws.column_dimensions[channel_col].width = 14
    # Step 6 回 Tracking / 历史表现列：发布后回填，不参与加权
    for i, _name in enumerate(list(TRACKING_COLS) + PERF_COLS):
        ws.column_dimensions[get_column_letter(band_col + 1 + i)].width = 14

    wb.save(output_path)
    _rewrite_score_formulas(output_path)
    return output_path


# ---------- 文章 ----------

SYSTEM_PROMPT = """You are an expert cross-border e-commerce content writer for the US market.
You write SEO-optimized, GEO-friendly English articles for fitfeverwear, a swimwear/activewear brand.

Rules:
1. Never fabricate prices, MOQ, certifications, or production details. If a number is
   genuinely needed but unknown, write a [confirm: ...] placeholder instead of guessing.
2. Use natural keyword placement, no stuffing.
3. Include FAQ from People Also Ask when provided.
4. Write in a helpful, expert tone.
5. Output Markdown only, no explanations."""

# SKILL.md 缺失时的兜底内容，与 SKILL.md 当前文本保持一致：
# 万一文件被删/改名，③ 仍能按同一套标准工作。
# 同步来源：SKILL.md 的 `## Operating principles`→`## Workflow`（含场景矩阵）与 `### Step 3`。
DEFAULT_PRINCIPLES = """1. Never fabricate prices, MOQ, certifications, lead times, or production claims. 拿不到依据的数字写 `[confirm: ...]` 占位，不猜；也不要把未核实的数字写成「most mills / typically / industry average」。
2. Use real SERP data (Serper.dev / Search Console) — never invent volumes or rankings.
3. Target questions the US audience actually searches (PAA, Reddit, Quora, competitors).
4. Write helpful, expert content — no keyword stuffing.
5. Every article must have: keyword in title, FAQ, internal link, CTA.
6. Verify indexing and rankings after publishing; record results.
7. **内容重心：产品质量标准与售后服务。** 这两项是品牌差异化的核心，但「一般搜索上没有具体表现」——要把它转译成读者真会搜、能判断的问题（例如「怎么判断泳装面料耐不耐氯」「泳装起球变形的售后标准是什么」），而不是空泛自夸。可信度段落优先写这类可核查的标准与流程。

## 场景矩阵（场景化内容标准）

> 需求方明确否定「通用型」标准说明书——原话「那不可能」「因为场景与特点不一样」。
> **所有产出（文章 / 详情页 / 播客脚本）都必须先落到一个具体场景，再按该场景的要点写。**
> 需求方会提供一版更完整的标准说明书；下表是当前可用的分叉框架，具体值待其补充，不得自行编造。

### 矩阵一：运动类型 → 功能侧重

| 运动类型 | 核心功能侧重 | 写作时必须回应的问题 | 证据/素材 |
|---|---|---|---|
| 瑜伽 | 延展、贴合、不卷边、裸感 | 长时间保持体式时是否移位、透薄、卷边 | [待补充] |
| 跑步 | 高支撑、防震、透气、低摩擦 | 高强度摆动下的支撑与摩擦控制 | [待补充] |
| 训练 / 综合 | 支撑、包裹、耐穿、快干 | 力量动作中的稳定与耐久 | [待补充] |
| 泳装 | 耐氯、抗 UV、贴合、速干 | 氯水 / 日晒后的色牢与变形 | [待补充] |

### 矩阵二：人群 → 内容角度

| 人群维度 | 分叉 | 注意 |
|---|---|---|
| 体型 / 比例 | 人体黄金比例、不同身材类型 | 具体版型/尺码承诺 [待需求方提供]，不得编造 |
| 颜色偏好 | 不同人群偏好的色系 | 用真实评论里的偏好描述，不臆造 |
| 场景动机 | 瑜伽爱好者 / 跑者 / 健身人群 / 泳者 | 与「矩阵一」交叉使用 |

### 矩阵三：运动特点 → 必写功能

| 运动特点 | 必须写到的功能 | 读者会搜的问题（示例） |
|---|---|---|
| 高支撑需求 | 支撑结构、底围、肩带 | "high support sports bra for running" |
| 大量出汗 | 透气、速干、排湿 | "breathable activewear for hot yoga" |
| 氯水 / 户外 | 面料成分、色牢、抗 UV | "chlorine resistant swimwear" |

> 搜索问题仅为示例；实际选题以 SERP / PAA 真实数据为准。

### 使用规则

1. 每篇内容必须命中至少一个场景组合（运动类型 × 人群 × 运动特点）。
2. **场景不同，功能侧重不同**——禁止用同一套功能描述覆盖所有场景。
3. 场景相关的具体参数（面料成分、支撑等级、色牢次数、尺码建议等）必须有真实依据；拿不到依据就写「怎么判断」，不写数字。
4. 需求方提供的标准说明书到位后，以需求方版本为准，本节同步更新。"""

DEFAULT_STRUCTURE = """- Tool: `scripts/03_article_generator.py`
- Length: 1200–1800 words
- Internal link placeholders: `[link to product page]`

**写作框架（三者结合：关键词 + 真实用户声音 + 产品）**

1. **开场（≤100 词）**：用数据或直接引用一条真实用户评论切入，禁止空泛定义。
2. **第 1 屏**：必须出现至少 1 条真实评论原句，并标注来源平台（Reddit / Quora / 什么值得买 / Mobile01 等）。
3. **第 2–4 节（H2）**：只讲读者的痛点、成因、判断标准；**这一部分不允许出现产品名**。
4. **第 5 节**：才允许引出 fitfeverwear，回答「我们如何解决第 2–4 节提出的问题」。
5. **FAQ**：问句必须使用 People Also Ask 原文，不得改写；答案 2–4 句。
6. **可信度段落**：给出可核查的流程 / 标准 / 事实，不编造数字。
7. **结尾 CTA**：指向真实联系或询盘页面。

**禁止**

- 关键词堆砌、同义反复、无信息量的填充段落
- "In today's fast-paced world" 式空泛开头
- 未经证实的 MOQ、价格、认证、交期（拿不到依据就写 `[confirm: ...]` 占位，不猜）
- 把未核实的数字泛化成行业常识（"most mills"、"typically"、"industry average"）

**播客（podcast）**

站点已有播客板块，需要整理。当前流水线只产出文章，播客不单独生成；但**选题与文章共用同一个选题池**——已评分的 P1 选题可延伸为播客脚本，素材直接复用文章里的真实评论与 FAQ。"""


# ---------- 数字纪律 ----------
# 完整规则在 SKILL.md「数字纪律」小节（随 principles 进系统提示词）。
# 但系统提示词很长，模型容易漏掉其中的约束；紧贴着写作指令再点一次最有效。
NUMBER_REMINDER = (
    "Numbers: only state MOQ / price / lead time / yardage / ratios you can actually "
    "confirm. If unsure, write [confirm: what to ask the factory] instead of guessing, "
    "and never generalise with 'most mills' / 'typically' / 'industry average'."
)

PENDING_RE = re.compile(r"\[confirm\b[^\]]*\]", re.I)
# 假设语境标记：「if your cut needs say 200 yards」这类数字是举例，不是断言，
# 核查时仍报出来，但要把话说清楚——人工只需确认它不是我们的真实数字。
CONDITIONAL_RE = re.compile(
    r"\b(?:if|suppose|supposing|imagine|say|e\.g\.|for example|for instance|roughly|about)\b",
    re.I,
)


# ---------- 渠道内容标准 ----------
# 同一选题投不同渠道是不同文体：Google 能读 1800 词，FB 群组只看两行。
# 字数区间、文体要求都在这里；完整写法见 SKILL.md「渠道内容标准」，
# 生成时会把 SKILL 里对应小节的原文一起塞进提示词（本表的 heading 用于定位）。
CHANNEL_SPECS = {
    "google": {
        "name": "Google 博客",
        "heading": "### Google 博客",
        "task": "Write a 1200-1800 word SEO article for the US market.",
        "words": (1200, 1800),
        "link_hint": "Include internal link placeholders like [link to product page] where relevant.",
    },
    "facebook": {
        "name": "Facebook 群组帖",
        "heading": "### Facebook 群组",
        "task": (
            "Write a Facebook group post (80-200 words) aimed at swimwear/activewear "
            "buyers and small brand owners in the US. It must read like a factory owner "
            "sharing one concrete, useful observation — not an advertisement."
        ),
        "words": (80, 200),
        "link_hint": (
            "Do NOT put any link in the post body (most groups delete posts with links). "
            "Add a final line in square brackets telling the author to put the link in the "
            "first comment: [put product link in first comment, only if asked]."
        ),
    },
    "facebook-page": {
        "name": "Facebook 主页帖",
        "heading": "### Facebook 主页",
        "task": (
            "Write a Facebook Page post (60-150 words) for people who already follow the "
            "page. One hook, one concrete fact worth knowing, one question at the end."
        ),
        "words": (60, 150),
        "link_hint": (
            "Include at most one link, and only if it directly supports the post. "
            "No link spam, no price lists."
        ),
    },
    "reddit": {
        "name": "Reddit 回答",
        "heading": "### Reddit",
        "task": (
            "Write a Reddit answer (150-400 words) to a buyer asking this question. "
            "Answer directly in the first sentence, then expand with concrete detail, "
            "then state when the advice does not apply."
        ),
        "words": (150, 400),
        "link_hint": (
            "Do not include links unless the question explicitly asks for a supplier. "
            "Include a disclosure line: Disclosure: I work with a swimwear factory."
        ),
    },
    "quora": {
        "name": "Quora 回答",
        "heading": "### Quora",
        "task": (
            "Write a Quora answer (150-350 words): conclusion first, then 2-4 points, "
            "then the conditions under which the conclusion changes."
        ),
        "words": (150, 350),
        "link_hint": (
            "At most one link, and only if it directly answers the question. "
            "Add one line of verifiable credentials if relevant."
        ),
    },
}
DEFAULT_CHANNEL = "google"

# 产品详情页（C 端 PDP）核查规格。
# 刻意不并入 CHANNEL_SPECS：③ 生成器复用「文章结构」提示词，套到 PDP 上会写出
# 章节式博客而不是商品介绍。product 只用于 ⑥ 发布前核查，生成走 PDP 模板 + 人工。
PRODUCT_CHANNEL = "product"
PRODUCT_CHECK_SPEC = {
    "name": "产品详情页（C 端 PDP）",
    "words": (300, 1500),
}


def load_channel_brief(channel):
    """从 SKILL.md「渠道内容标准」里取该渠道的写法定式（原文）。

    抽不到返回空串，调用方回落到 CHANNEL_SPECS 的通用说明。
    """
    spec = CHANNEL_SPECS.get((channel or DEFAULT_CHANNEL).lower())
    if not spec:
        return ""
    try:
        text = SKILL_PATH.read_text(encoding="utf-8")
    except OSError:
        return ""
    lines = text.splitlines()
    prefix = spec["heading"]
    start = next(
        (i for i, line in enumerate(lines) if line.strip().startswith(prefix)), None
    )
    if start is None:
        return ""
    out = []
    for line in lines[start + 1:]:
        stripped = line.strip()
        # 遇到同级或更高级标题即结束
        if stripped.startswith("###") or stripped.startswith("## "):
            break
        out.append(line)
    return "\n".join(out).strip()


def _extract_md_section(text, heading, stop_headings):
    """抽取 markdown 中某个标题下的正文，遇到 stop_headings 中任一标题即停。

    标题必须整行精确匹配；抽不到返回空串，由调用方回落到 DEFAULT_*。
    """
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip() == heading), None)
    if start is None:
        return ""
    out = []
    for line in lines[start + 1:]:
        stripped = line.strip()
        if stripped.startswith("#") and any(stripped.startswith(h) for h in stop_headings):
            break
        out.append(line)
    return "\n".join(out).strip()


def load_skill_prompts():
    """从 SKILL.md 读取「写作原则」与「文章结构」，作为 ③ 生成时的标准。

    SKILL.md 是唯一事实来源：改它即改工具行为。
    返回 (principles, structure)；文件缺失或标题变动时回落到 DEFAULT_*
    （DEFAULT_* 内容与 SKILL.md 同步，缺失时行为一致）。
    """
    try:
        text = SKILL_PATH.read_text(encoding="utf-8")
    except OSError:
        return DEFAULT_PRINCIPLES, DEFAULT_STRUCTURE
    principles = _extract_md_section(text, "## Operating principles", ["## Workflow"])
    structure = _extract_md_section(
        text, "### Step 3 — Article generation", ["### Step 4", "## Output schema"]
    )
    return principles or DEFAULT_PRINCIPLES, structure or DEFAULT_STRUCTURE


def skill_version(text=None):
    """从 SKILL.md 末尾解析版本号（形如 `- v0.2 — 2026-11-12 ...`）"""
    if text is None:
        try:
            text = SKILL_PATH.read_text(encoding="utf-8")
        except OSError:
            return ""
    match = re.search(r"^-\s*(v[\d.]+)\s*[—-]", text, flags=re.M)
    return match.group(1) if match else ""


def generate_article(topic, keyword, api_key, base_url=None, model=None,
                     paa_list=None, product_info=None, channel=DEFAULT_CHANNEL):
    """按渠道生成内容：google 出长文，facebook / reddit / quora 出对应文体。

    channel 决定字数区间、结构、链接策略；具体写法定式从 SKILL.md 的
    「渠道内容标准」对应小节读取（改文档即改行为）。
    """
    channel = (channel or DEFAULT_CHANNEL).lower()
    spec = CHANNEL_SPECS.get(channel, CHANNEL_SPECS[DEFAULT_CHANNEL])
    principles, structure = load_skill_prompts()
    system_prompt = SYSTEM_PROMPT
    if principles:
        system_prompt += (
            "\n\n# Operating principles (from fitfeverwear-seo-content-SKILL.md)\n"
            + principles
        )
    if channel != DEFAULT_CHANNEL:
        system_prompt += (
            f"\n\n# Channel\nThis piece is for {spec['name']}, not a blog article. "
            "Follow the channel standard in the user message strictly; ignore any "
            "article-length or H2-structure expectation."
        )

    paa_text = "\n".join(f"- {q}" for q in (paa_list or [])) or "None"
    product_text = product_info or "fitfeverwear swimwear/activewear products"
    brief = "" if channel == DEFAULT_CHANNEL else load_channel_brief(channel)

    parts = [
        spec["task"],
        "",
        f"Topic: {topic}",
        f"Target keyword: {keyword}",
        f"Product/service: {product_text}",
        "",
    ]
    if channel == DEFAULT_CHANNEL:
        parts += ["People Also Ask (use these as FAQ):", paa_text, ""]
    else:
        parts += [
            "Real questions buyers ask in this channel (context only — do not dump them "
            "as a FAQ block):",
            paa_text,
            "",
        ]
    if brief:
        parts += ["# Channel standard", brief, ""]
    if channel == DEFAULT_CHANNEL:
        parts += ["# Required structure", structure or DEFAULT_STRUCTURE, ""]
    parts += [NUMBER_REMINDER, ""]
    parts += [spec["link_hint"], "Output Markdown only, no explanations."]
    user_prompt = "\n".join(parts)

    base_url = base_url or PROVIDERS[DEFAULT_PROVIDER]["base_url"]
    model = model or PROVIDERS[DEFAULT_PROVIDER]["model"]

    resp = requests.post(
        f"{base_url}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.7,
        },
        timeout=180,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


# ---------- 发布 ----------

def _md_inline(text):
    """行内 Markdown → HTML（图片/链接/粗斜体/行内码），先转义 HTML 特殊字符。"""
    text = html.escape(text or "")
    codes = []

    def _stash(m):
        codes.append(m.group(1))
        return f"\x00{len(codes) - 1}\x00"

    text = re.sub(r"`([^`]+)`", _stash, text)
    text = re.sub(r"!\[([^\]]*)\]\(([^)\s]+)\)", r'<img src="\2" alt="\1">', text)
    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", r'<a href="\2">\1</a>', text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"__([^_]+)__", r"<strong>\1</strong>", text)
    text = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", text)
    # 下划线斜体要求两侧非字母数字，避免把 snake_case 误判成斜体
    text = re.sub(r"(?<![A-Za-z0-9])_([^_]+)_(?![A-Za-z0-9])", r"<em>\1</em>", text)

    def _restore(m):
        return f"<code>{codes[int(m.group(1))]}</code>"

    return re.sub(r"\x00(\d+)\x00", _restore, text)


def _md_table_split(row):
    """拆分 GFM 表格行，去掉首尾竖线。"""
    r = (row or "").strip()
    if r.startswith("|"):
        r = r[1:]
    if r.endswith("|"):
        r = r[:-1]
    return [c.strip() for c in r.split("|")]


def _md_is_table_sep(line):
    """判断是否为 GFM 表格分隔行（如 |---|:--:|）。"""
    s = (line or "").strip()
    if not s or "-" not in s:
        return False
    return re.fullmatch(r"\|?[\s:|\-|]+\|?", s) is not None


def _md_is_block_start(line):
    """判断某行是否是新块的开始（用于段落合并时停止）。"""
    s = (line or "").strip()
    if not s:
        return True
    if s.startswith(("```", "#", ">", "|", "---", "***", "___")):
        return True
    if re.match(r"^[-*+]\s+", s) or re.match(r"^\d+[.)]\s+", s):
        return True
    return False


def _md_render_list(items, ordered):
    """把 [(indent, text)] 渲染成支持嵌套的 <ul>/<ol>。"""
    tag = "ol" if ordered else "ul"
    if not items:
        return ""
    base = min(ind for ind, _ in items)
    levels = [max(0, (ind - base) // 2) for ind, _ in items]

    def build(pos, level):
        parts = [f"<{tag}>"]
        open_li = False  # 最后一个 <li> 是否尚未闭合
        while pos < len(items):
            lv = levels[pos]
            if lv < level:
                break
            if lv > level:
                # 嵌套子列表：挂进当前 <li> 内部，再闭合它
                sub, pos = build(pos, lv)
                parts[-1] += sub + "</li>"
                open_li = False
                continue
            if open_li:
                parts[-1] += "</li>"
            parts.append(f"<li>{_md_inline(items[pos][1])}")
            open_li = True
            pos += 1
        if open_li:
            parts[-1] += "</li>"
        parts.append(f"</{tag}>")
        return "".join(parts), pos

    out, _ = build(0, levels[0])
    return out


def md_to_html(md_text, strip_h1=False):
    """Markdown → HTML。

    支持：标题（H1–H6）、粗体/斜体、链接、图片、有序/无序列表（含嵌套）、
    引用块、GFM 表格、围栏代码块、行内代码、分隔线。
    strip_h1=True 时去掉首个 H1（WordPress 标题已单独提供 H1，避免重复）。
    """
    if not md_text:
        return ""
    lines = md_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks = []
    i, n = 0, len(lines)
    seen_content = False

    while i < n:
        stripped = lines[i].strip()

        if not stripped:
            i += 1
            continue

        # 围栏代码块
        if stripped.startswith("```"):
            i += 1
            code_lines = []
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1  # 跳过结尾 ```
            code = "\n".join(code_lines)
            blocks.append(f"<pre><code>{html.escape(code)}</code></pre>")
            seen_content = True
            continue

        # GFM 表格
        if "|" in stripped and i + 1 < n and _md_is_table_sep(lines[i + 1]):
            header = _md_table_split(stripped)
            i += 2
            rows = []
            while i < n and lines[i].strip() and "|" in lines[i]:
                rows.append(_md_table_split(lines[i]))
                i += 1
            thead = "".join(f"<th>{_md_inline(c)}</th>" for c in header)
            tbody = "".join(
                "<tr>" + "".join(f"<td>{_md_inline(c)}</td>" for c in r) + "</tr>"
                for r in rows
            )
            blocks.append(
                f"<table>\n<thead>\n<tr>{thead}</tr>\n</thead>\n"
                f"<tbody>\n{tbody}\n</tbody>\n</table>"
            )
            seen_content = True
            continue

        # 标题
        m = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if m:
            level = len(m.group(1))
            text = m.group(2).strip()
            if strip_h1 and level == 1 and not seen_content:
                i += 1
                continue
            seen_content = True
            blocks.append(f"<h{level}>{_md_inline(text)}</h{level}>")
            i += 1
            continue

        # 分隔线
        if (re.fullmatch(r"(\*\s*){3,}", stripped)
                or re.fullmatch(r"(-\s*){3,}", stripped)
                or re.fullmatch(r"(_\s*){3,}", stripped)):
            blocks.append("<hr>")
            i += 1
            seen_content = True
            continue

        # 引用块
        if stripped.startswith(">"):
            quotes = []
            while i < n and lines[i].strip().startswith(">"):
                quotes.append(lines[i].strip()[1:].strip())
                i += 1
            blocks.append(f"<blockquote><p>{_md_inline(' '.join(quotes))}</p></blockquote>")
            seen_content = True
            continue

        # 无序列表
        if re.match(r"^\s*[-*+]\s+", lines[i]):
            items = []
            while i < n:
                mm = re.match(r"^(\s*)([-*+])\s+(.*)$", lines[i])
                if not mm:
                    break
                items.append((len(mm.group(1)), mm.group(3)))
                i += 1
            blocks.append(_md_render_list(items, ordered=False))
            seen_content = True
            continue

        # 有序列表
        if re.match(r"^\s*\d+[.)]\s+", lines[i]):
            items = []
            while i < n:
                mm = re.match(r"^(\s*)(\d+[.)])\s+(.*)$", lines[i])
                if not mm:
                    break
                items.append((len(mm.group(1)), mm.group(3)))
                i += 1
            blocks.append(_md_render_list(items, ordered=True))
            seen_content = True
            continue

        # 段落（合并连续非空、非块起始行）
        para = [stripped]
        i += 1
        while i < n and lines[i].strip() and not _md_is_block_start(lines[i]):
            para.append(lines[i].strip())
            i += 1
        blocks.append(f"<p>{_md_inline(' '.join(para))}</p>")
        seen_content = True

    return "\n".join(blocks)


def publish_article(title, content_md, wp_url, wp_user, wp_app_password,
                   status="draft", category_id=None, jsonld_scripts=None):
    """发布文章到 WordPress。

    content_md 经增强版 md_to_html 转换（去掉首个 H1，WordPress 标题已提供 H1）；
    jsonld_scripts 不为空时把结构化数据脚本拼到正文开头一并提交。
    """
    wp_endpoint = wp_url.rstrip("/") + "/wp-json/wp/v2/posts"
    creds = base64.b64encode(f"{wp_user}:{wp_app_password}".encode()).decode()
    content_html = md_to_html(content_md, strip_h1=True)
    if jsonld_scripts:
        content_html = "\n".join(jsonld_scripts) + "\n" + content_html
    payload = {"title": title, "content": content_html, "status": status}
    if category_id:
        payload["categories"] = [category_id]
    resp = requests.post(
        wp_endpoint,
        headers={"Authorization": f"Basic {creds}", "Content-Type": "application/json"},
        json=payload,
        timeout=30,
    )
    resp.raise_for_status()
    result = resp.json()
    # 仅在「正式发布」时登记：草稿对外不可抓取，登记进 published_urls.txt
    # 会让收录检查长期误报「未收录」。转 publish 后由 sitemap 同步兜底补登记。
    if (status or "").lower() == "publish":
        register_published_url(result.get("link"))
        # 回写评分表对应选题行的「已发布URL」列（按标题/slug 匹配）；
        # 这是「发布 → 效果回填」闭环缺失的一环，失败不阻断发布。
        write_url_to_scored(result.get("link"), title=title)
    return result


def wp_request(method, wp_url, wp_user, wp_app_password, path, payload=None,
               proxies=None, timeout=30):
    """WordPress REST 通用请求（Basic 应用密码）。供页面发布等复用，避免各脚本自拼。"""
    base = (wp_url or "").rstrip("/")
    if not base or not wp_user or not wp_app_password:
        raise RuntimeError("缺少 wp_url / wp_user / wp_app_password")
    creds = base64.b64encode(f"{wp_user}:{wp_app_password}".encode()).decode()
    url = base + "/wp-json" + path
    resp = requests.request(
        method, url,
        headers={"Authorization": f"Basic {creds}", "Content-Type": "application/json"},
        json=payload, proxies=proxies, timeout=timeout,
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"WP REST {method} {path} HTTP {resp.status_code}: "
                           f"{resp.text[:300]}")
    try:
        return resp.json()
    except ValueError:
        return {}


def publish_page(title, content_md, wp_url, wp_user, wp_app_password,
                 slug=None, status="draft", parent_id=None,
                 rankmath_meta=None, proxies=None):
    """发布 WordPress **页面**（type=page；与文章同属 posts 端点体系）。

    - slug：自定义路径前缀（如 wear-tester-program → /wear-tester-program/）；
      不传则交给 WP 按标题生成。
    - rankmath_meta：{"seo_title": ..., "description": ...}，走 Rank Math
      updateMeta 端点（objectType 统一 'post'，见 ai_suggest.rankmath_update_meta）——
      ⚠️ 历史方案文档写的 /pages/wear-tester-program/ 带 pages 段，实际 WP 页面
      根级路径是 /wear-tester-program/；若运营方坚持带 pages 层级需另做自定义路径。
    返回 {"id","link","slug","status"}。
    """
    html = md_to_html(content_md, strip_h1=True)
    payload = {"title": title, "content": html, "status": status}
    if slug:
        payload["slug"] = slug
    if parent_id:
        payload["parent"] = int(parent_id)
    result = wp_request("POST", wp_url, wp_user, wp_app_password,
                        "/wp/v2/pages", payload, proxies=proxies)
    link = result.get("link")
    # 与 publish_article 同口径：仅正式发布才登记，草稿转 publish 时由 sitemap 兜底
    if (status or "").lower() == "publish" and link:
        register_published_url(link)
        write_url_to_scored(link, title=title)
    if rankmath_meta:
        try:
            from ai_suggest import rankmath_update_meta, admin_cfg
            mcfg = dict({"wp_url": wp_url, "wp_user": wp_user,
                         "wp_app_password": wp_app_password})
            acfg = admin_cfg(mcfg)
            if acfg:   # 页面可能属管理员；有管理员凭据优先用它
                mcfg = acfg
            code, body = rankmath_update_meta(
                mcfg, "page", result.get("id"), rankmath_meta)
            if code != 200:
                result["_rankmath_error"] = f"HTTP {code}: {str(body)[:200]}"
        except Exception as e:
            # meta 写失败不阻断页面本身
            result["_rankmath_error"] = friendly_error(e)
    return {"id": result.get("id"), "link": link,
            "slug": result.get("slug") or slug, "status": result.get("status"),
            "rankmath_error": result.get("_rankmath_error", "")}


def register_published_url(url):
    """把已发布 URL 追加到 data/published_urls.txt（自动去重）。

    返回 True 表示新登记，False 表示已存在或 URL 为空。
    """
    url = (url or "").strip()
    if not url:
        return False
    PUBLISHED_URLS_PATH.parent.mkdir(parents=True, exist_ok=True)
    existing = []
    if PUBLISHED_URLS_PATH.exists():
        existing = [
            line.strip()
            for line in PUBLISHED_URLS_PATH.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
    if url in existing:
        return False
    with PUBLISHED_URLS_PATH.open("a", encoding="utf-8") as f:
        f.write(url + "\n")
    return True


def sync_published_urls_from_sitemap(site_url=None, timeout=15):
    """从站点 sitemap 同步 URL 到 data/published_urls.txt（只增不删、保留注释）。

    覆盖「WP 新增页面但没人执行发布动作」的场景：收录检查 / 基线名单不再依赖人工维护。
    返回 (added, total_now)；拿不到 sitemap 时返回 (0, None)。
    """
    import xml.etree.ElementTree as ET

    site = (site_url or FT_SITE_URL).rstrip("/") + "/"
    try:
        r = requests.get(site + "sitemap_index.xml", timeout=timeout,
                         headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        root = ET.fromstring(r.text)
    except Exception:
        return 0, None

    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    submaps = [
        e.text.strip() for e in root.findall(".//sm:loc", ns)
        if e.text and e.text.strip().endswith(".xml")
    ]
    urls = []
    for sm in submaps[:50]:
        try:
            rr = requests.get(sm, timeout=timeout,
                              headers={"User-Agent": "Mozilla/5.0"})
            rr.raise_for_status()
            rroot = ET.fromstring(rr.text)
            urls += [e.text.strip() for e in rroot.findall(".//sm:loc", ns) if e.text]
        except Exception:
            continue
    if not urls:
        return 0, None

    PUBLISHED_URLS_PATH.parent.mkdir(parents=True, exist_ok=True)
    old_lines = PUBLISHED_URLS_PATH.read_text(encoding="utf-8").splitlines() \
        if PUBLISHED_URLS_PATH.exists() else []
    existing = {l.strip() for l in old_lines if l.strip()}
    added = [u for u in dict.fromkeys(urls) if u not in existing]  # 去重且保序
    if not added:
        return 0, len(existing)
    with PUBLISHED_URLS_PATH.open("a", encoding="utf-8") as f:
        f.write("\n".join(added) + "\n")
    return len(added), len(existing) + len(added)


def _slugify(text):
    """归一化为可比较 slug：小写、去协议/域名前缀、非字母数字中文转连字符。"""
    s = (text or "").strip().lower()
    s = re.sub(r"^https?://(www\.)?", "", s)
    s = re.sub(r"\.(com|net|org|io|co)(/|$)", r"\2", s)
    s = re.sub(r"[^a-z0-9一-鿿]+", "-", s).strip("-")
    return s


def find_scored_candidates(exclude=("bak", "backfilled", "_mcp")):
    """列出全部评分表 xlsx（按 mtime 倒序，排除备份/回填/MCP 派生文件）。

    多 seed / 多内容线并存时回写与回填要逐张处理，不能只认“最新一张”。
    """
    return sorted(
        (
            p for p in (BASE_DIR / "data").glob("**/topics_scored*.xlsx")
            if not any(t in p.name.lower() for t in exclude)
        ),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )


def find_scored_file(exclude=("bak", "backfilled", "_mcp")):
    """定位最新评分表 xlsx（排除备份/回填/MCP 衍生）。找不到返回 None。"""
    cands = find_scored_candidates(exclude)
    return cands[0] if cands else None


# ---------- 选题↔已发布URL 显式绑定 ----------
# 背景：评分表选题来自 SERP 候选（含竞品页标题/PAA 问句），与人工发布的文章
# slug/标题天然不同源——2026-12 全库 719 行实测 slug 精确/模糊匹配均≈0。因此
# 「历史文章没有 URL 映射 → 效果回填长期 0 条」不是 bug 而是缺一个显式绑定：
# 由人确认一次「这篇文章对应表里哪一行」（Web 面板输入关键词即可定位），之后
# 回填 / 写回自动按 binding 对齐。

def _load_topic_bindings():
    try:
        items = json.loads(TOPIC_BINDINGS_PATH.read_text(encoding="utf-8"))
        return items if isinstance(items, list) else []
    except Exception:
        return []


def _save_topic_bindings(items):
    TOPIC_BINDINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    TOPIC_BINDINGS_PATH.write_text(
        json.dumps(items[-500:], ensure_ascii=False, indent=2), encoding="utf-8"
    )


def bind_topic(url, topic, bound_at=None):
    """登记 URL↔选题 绑定（人工确认；同一 URL 重复绑定视为覆盖更新）。"""
    url = (url or "").strip()
    topic = (topic or "").strip()
    if not url or not topic:
        return None
    items = [b for b in _load_topic_bindings()
             if _canon_url(b.get("url")) != _canon_url(url)]
    b = {
        "url": url,
        "topic": topic,
        "topic_slug": _slugify(topic),
        "bound_at": bound_at or datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    items.append(b)
    _save_topic_bindings(items)
    return b


def unbind_topic(url):
    """解除某 URL 的绑定（www/http 等等异体一并解除）。返回是否真的删掉了。"""
    items = _load_topic_bindings()
    cu = _canon_url(url)
    rest = [b for b in items if _canon_url(b.get("url")) != cu]
    if len(rest) == len(items):
        return False
    _save_topic_bindings(rest)
    return True


def get_topic_binding(url):
    cu = _canon_url(url)
    return next((b for b in _load_topic_bindings()
                 if _canon_url(b.get("url")) == cu), None)


# ---------- 绑定忽略清单（功能页等「本就不需要绑」的 URL） ----------
BINDING_IGNORES_PATH = BASE_DIR / "data" / "binding_ignores.json"
URL_TITLES_CACHE_PATH = BASE_DIR / "data" / "url_titles_cache.json"


def _load_bind_ignores():
    try:
        items = json.loads(BINDING_IGNORES_PATH.read_text(encoding="utf-8"))
        return items if isinstance(items, list) else []
    except Exception:
        return []


def ignore_bind_url(url, reason=""):
    """把某 URL 加入待绑定忽略名单（canon 去重）。返回是否新增。"""
    cu = _canon_url(url)
    if not cu:
        return False
    items = _load_bind_ignores()
    if any(_canon_url(x.get("url")) == cu for x in items if isinstance(x, dict)):
        return False
    items.append({"url": (url or "").strip(), "reason": reason,
                  "ignored_at": datetime.now().strftime("%Y-%m-%d %H:%M")})
    BINDING_IGNORES_PATH.parent.mkdir(parents=True, exist_ok=True)
    BINDING_IGNORES_PATH.write_text(
        json.dumps(items[-500:], ensure_ascii=False, indent=2), encoding="utf-8")
    return True


def unignore_bind_url(url):
    cu = _canon_url(url)
    items = _load_bind_ignores()
    rest = [x for x in items if _canon_url(x.get("url")) != cu]
    if len(rest) == len(items):
        return False
    BINDING_IGNORES_PATH.write_text(
        json.dumps(rest, ensure_ascii=False, indent=2), encoding="utf-8")
    return True


# ---------- 傻瓜式辅助：待绑定噪音的一键分类 + 绑定候选智能推荐 ----------
# 设计原则：只「建议」不「代劳」——分类结果在面板逐条预览、人工勾选确认；
# 推荐候选仍走原有「人工点确认才写表」的绑定入口。工具不做不可逆猜测。

BIND_IGNORE_KINDS = (
    {
        "kind": "功能页",
        "slugs": frozenset({
            "about-us", "contact-us", "faq", "order-tracking", "privacy-policy",
            "quality-assurance", "refund-and-returns-policy", "sale-events",
            "shipping-policy", "size-guides", "terms-of-payment", "terms-of-service",
            "wear-tester-program",
        }),
    },
    {
        "kind": "聚合/分类页",
        "prefixes": ("/journal/", "/series/", "/shop/", "/category/", "/product-category/"),
    },
)


def classify_bind_url(url):
    """保守判断某已发布 URL 是否属于「本就不需要绑定」的功能/聚合页。

    命中返回分类名（功能页 / 聚合/分类页），否则 None（不敢猜，留给人）。
    """
    cu = _canon_url(url)
    if not cu:
        return None
    path = urlparse(cu).path.rstrip("/")
    slug = path.rsplit("/", 1)[-1] if path else ""
    for rule in BIND_IGNORE_KINDS:
        if slug and slug in rule.get("slugs", frozenset()):
            return rule["kind"]
        if any(path.startswith(p) for p in rule.get("prefixes", ())):
            return rule["kind"]
    return None


def suggest_bind_ignores(limit=200):
    """当前 pending URL 中可一键忽略的分类预览（不改数据，纯只读建议）。"""
    out = []
    for u in pending_bind_urls(limit=limit)["urls"]:
        kind = classify_bind_url(u)
        if kind:
            out.append({"url": u, "kind": kind})
    return out


def batch_ignore_bind_urls(items):
    """批量写入忽略清单。items: [{"url":..., "reason":...}]，返回 (added, skipped)。"""
    added, skipped = [], []
    for it in items or []:
        url = (it or {}).get("url") or ""
        reason = (it or {}).get("reason") or "批量忽略"
        if ignore_bind_url(url, reason):
            added.append(url)
        else:
            skipped.append(url)
    return {"added": added, "skipped": skipped}


_BIND_STOPWORDS = frozenset(
    "a an the of for to and in on with how what why when which is are be your you "
    "it its at from by as vs".split())


def _bind_tokens(text):
    return [t for t in re.split(r"[^a-z0-9]+", (text or "").lower())
            if len(t) > 2 and t not in _BIND_STOPWORDS]


def _load_url_titles():
    """published URL → {title, slug} 索引（canon）；缓存缺失/损坏时返回空。"""
    try:
        items = json.loads(URL_TITLES_CACHE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}
    out = {}
    for it in items if isinstance(items, list) else []:
        cu = _canon_url(it.get("link") or it.get("url") or "")
        if cu:
            out[cu] = {"title": str(it.get("title") or ""), "slug": it.get("slug") or ""}
    return out


def suggest_topic_candidates(url, limit=3):
    """按已缓存的真实页面标题，给待绑定 URL 推荐评分表选题行（只读建议）。

    标题 token 与选题 token 的重合度排序；返回 top-N。仍需人工在面板确认后才写表。
    """
    cu = _canon_url(url)
    info = _load_url_titles().get(cu, {})
    title = info.get("title", "")
    toks = set(_bind_tokens(title)) or set(_bind_tokens(info.get("slug")))
    if not toks:
        return {"title": title, "candidates": []}
    hits = []
    for p in find_scored_candidates():
        try:
            df = pd.read_excel(p)
        except Exception:
            continue
        col = ("topic" if "topic" in df.columns
               else ("选题" if "选题" in df.columns else None))
        if not col:
            continue
        for i, t in df[col].items():
            s = "" if t is None else str(t).strip()
            if not s:
                continue
            stoks = set(_bind_tokens(s))
            overlap = len(toks & stoks)
            if overlap >= 2:
                hits.append({
                    "file": str(p), "row": int(i) + 2, "topic": s,
                    "overlap": overlap, "score": round(overlap / max(1, len(stoks)), 2),
                })
    hits.sort(key=lambda x: (-x["overlap"], -x["score"]))
    seen, out = set(), []
    for h in hits:
        key = (h["file"], h["row"])
        if key in seen:
            continue
        seen.add(key)
        out.append(h)
        if len(out) >= limit:
            break
    return {"title": title, "candidates": out}


def find_topic_rows(keyword, exclude=("bak", "backfilled", "_mcp")):
    """在所有候选评分表中查找「topic 含关键词」的行，供绑定接口定位。

    返回 [{file, row, topic}]；row 为 Excel 行号（1 起含表头，即 pandas index+2）。
    """
    kw = (keyword or "").strip().lower()
    hits = []
    if not kw:
        return hits
    for p in find_scored_candidates(exclude):
        try:
            df = pd.read_excel(p)
        except Exception:
            continue
        col = ("topic" if "topic" in df.columns
               else ("选题" if "选题" in df.columns else None))
        if not col:
            continue
        for i, t in df[col].items():
            s = "" if t is None else str(t).strip()
            if s and kw in s.lower():
                hits.append({"file": str(p), "row": int(i) + 2, "topic": s})
    return hits


def mapped_published_urls(exclude=("bak", "backfilled", "_mcp")):
    """已出现在任一候选评分表「已发布URL」列的 URL 集合（含 binding 登记过的）。

    返回规范化后的 URL（_canon_url），调用方比较时应同样规范化。
    """
    out = {_canon_url(b.get("url")) for b in _load_topic_bindings() if b.get("url")}
    for p in find_scored_candidates(exclude):
        try:
            df = pd.read_excel(p)
        except Exception:
            continue
        if "已发布URL" not in df.columns:
            continue
        for v in df["已发布URL"].dropna().tolist():
            cu = _canon_url(str(v))
            if cu:
                out.add(cu)
    return out


def pending_bind_urls(published_path=None, limit=20):
    """published_urls 中尚未映射到任何评分表行的 URL（待人工绑定）。

    返回 {"total": n, "urls": [...]}；urls 最多 limit 条（面板展示用）。
    """
    pub = Path(published_path) if published_path else PUBLISHED_URLS_PATH
    if not pub.exists():
        return {"total": 0, "urls": []}
    urls = [
        l.strip() for l in pub.read_text(encoding="utf-8").splitlines()
        if l.strip() and not l.strip().startswith("#")
    ]
    mapped = mapped_published_urls()
    ignored = {x.get("url") for x in _load_bind_ignores() if isinstance(x, dict)}
    ignored_c = {_canon_url(x) for x in ignored}
    pend = [u for u in urls
            if _canon_url(u) not in mapped and _canon_url(u) not in ignored_c]
    return {"total": len(pend), "urls": pend[:limit]}


def write_url_cell(scored_path, row, url):
    """把 URL 写进指定评分表指定行（openpyxl 原地改，不碰公式列）。"""
    try:
        wb = load_workbook(scored_path)
    except Exception:
        return False
    ws = wb.active
    header = {
        str(c.value).strip(): idx
        for idx, c in enumerate(ws[1], start=1)
        if c.value is not None
    }
    url_col = header.get("已发布URL")
    if not url_col:
        return False
    ws.cell(row=int(row), column=url_col).value = (url or "").strip()
    try:
        wb.save(scored_path)
        return True
    except Exception:
        return False


def _write_url_into_sheet(path, url, target_title, url_slug):
    """在单张评分表里匹配并写入「已发布URL」列。返回 True/False。"""
    try:
        wb = load_workbook(path)
    except Exception:
        return False
    ws = wb.active
    header = {
        str(c.value).strip(): idx
        for idx, c in enumerate(ws[1], start=1)
        if c.value is not None
    }
    topic_col = header.get("topic") or header.get("选题") or 1
    url_col = header.get("已发布URL", 15)

    def row_text(row, col):
        v = ws.cell(row=row, column=col).value
        return "" if v is None else str(v).strip()

    matched_row = None
    for r in range(2, ws.max_row + 1):
        existing = row_text(r, url_col)
        if existing:
            if _canon_url(existing) == _canon_url(url):
                return True                  # 幂等：该表已登记过
            continue                         # 该行已被别的 URL 占用
        topic = row_text(r, topic_col)
        if not topic:
            continue
        if target_title and topic.lower() == (target_title or "").lower():
            matched_row = r
            break
        if url_slug and _slugify(topic) == url_slug:
            matched_row = matched_row or r

    if matched_row is None:
        return False
    ws.cell(row=matched_row, column=url_col).value = url
    try:
        wb.save(path)
    except Exception:
        return False
    return True


def write_url_to_scored(url, title=None, scored_path=None):
    """把已发布 URL 回写到评分表对应选题行的「已发布URL」列。

    多 seed / 多内容线并存时会**遍历全部候选评分表**，在第一张命中的表写入
    （优先级：显式绑定 > 标题精确 > slug(URL 路径)==slug(选题)）；行内已有相同
    URL 视为幂等。全部无匹配静默跳过（返回 False）——回写失败不能阻断发布。
    返回 (是否写入, 评分表路径或 None)。
    """
    url = (url or "").strip()
    if not url:
        return False, None
    targets = [Path(scored_path)] if scored_path else find_scored_candidates()
    target_title = (title or "").strip()
    binding = get_topic_binding(url)
    if binding:
        # 显式绑定优先：用绑定的完整选题文本做精确匹配（见 bind_topic）
        target_title = binding["topic"]
    path_part = urlparse(url).path.rstrip("/")
    url_slug = path_part.rsplit("/", 1)[-1] if path_part else ""

    for path in targets:
        if not path.exists():
            continue
        if _write_url_into_sheet(path, url, target_title, url_slug):
            return True, str(path)
    return False, None


def _fill_sheet_from_urls(path, urls):
    """把 URL 列表填进单张评分表的空白「已发布URL」行。返回匹配数。

    逐 URL 对齐顺序：显式绑定（topic_slug 相等）> slug(选题)==slug(URL)。
    """
    try:
        wb = load_workbook(path)
    except Exception:
        return 0
    ws = wb.active
    header = {
        str(c.value).strip(): idx
        for idx, c in enumerate(ws[1], start=1)
        if c.value is not None
    }
    topic_col = header.get("topic") or header.get("选题") or 1
    url_col = header.get("已发布URL", 15)

    def row_text(row, col):
        v = ws.cell(row=row, column=col).value
        return "" if v is None else str(v).strip()

    matched = 0
    for url in urls:
        path_part = urlparse(url).path.rstrip("/")
        url_slug = path_part.rsplit("/", 1)[-1] if path_part else ""
        if not url_slug:
            continue
        b = get_topic_binding(url)
        bound_slug = _slugify(b["topic"]) if b else ""
        for r in range(2, ws.max_row + 1):
            if row_text(r, url_col):
                continue
            topic = row_text(r, topic_col)
            if not topic:
                continue
            t_slug = _slugify(topic)
            if (bound_slug and t_slug == bound_slug) or t_slug == url_slug:
                ws.cell(row=r, column=url_col).value = url
                matched += 1
                break
    if matched:
        try:
            wb.save(path)
        except Exception:
            return 0
    return matched


def backfill_scored_urls_from_published(scored_path=None, published_path=None):
    """把 published_urls.txt 的 URL 按 slug 对齐到评分表空白「已发布URL」行。

    解决「历史文章没有 URL 映射 → 效果回填长期 0 条」：只填空行、不覆盖已有值，
    匹配规则与 write_url_to_scored 一致（slug(选题) == slug(URL 路径末段)）。
    不指定 scored_path 时**遍历全部候选评分表**（多内容线并存）。
    返回 (匹配总数, 实际处理的评分表数量)。
    """
    pub = Path(published_path) if published_path else PUBLISHED_URLS_PATH
    if not pub.exists():
        return 0, 0
    urls = [
        l.strip() for l in pub.read_text(encoding="utf-8").splitlines()
        if l.strip() and not l.strip().startswith("#")
    ]
    if not urls:
        return 0, 0
    targets = [Path(scored_path)] if scored_path else find_scored_candidates()

    total, processed = 0, 0
    for path in targets:
        if not path.exists():
            continue
        n = _fill_sheet_from_urls(path, urls)
        total += n
        processed += 1
    return total, processed


# ---------- 质量与结构化（P1） ----------

def extract_faq(md_text):
    """从 ## FAQ 小节提取 (question, answer) 列表。

    兼容三种写法：### Q / **Q** / 问句独立成行。
    """
    m = re.search(r"^##\s+FAQ\b.*$", md_text or "", flags=re.M | re.I)
    if not m:
        return []
    rest = md_text[m.end():]
    m2 = re.search(r"^##\s+", rest, flags=re.M)
    section = rest[:m2.start()] if m2 else rest

    pairs = []
    for block in re.split(r"\n\s*\n", section):
        block = block.strip()
        if not block:
            continue
        first = block.split("\n", 1)[0].strip()
        q, a = None, ""
        if first.startswith("#"):
            q = first.lstrip("# ").strip()
            a = block.split("\n", 1)[1].strip() if "\n" in block else ""
        elif first.startswith("**") and first.endswith("**"):
            q = first.strip("*").strip()
            a = block.split("\n", 1)[1].strip() if "\n" in block else ""
        elif first.endswith("?"):
            q = first
            a = block.split("\n", 1)[1].strip() if "\n" in block else ""
        if q:
            pairs.append({"question": q, "answer": re.sub(r"\s+", " ", a).strip()})
    return pairs


def build_checklist(md_text, keyword=None, title=None, paa_list=None,
                    product_name="fitfeverwear", channel=DEFAULT_CHANNEL):
    """规则引擎核查清单（确定性、免费），对齐 SKILL.md Step 4 / 渠道内容标准。

    channel 决定检查项集：google 查博客结构、FAQ、内链占位符；
    facebook / reddit / quora 各按自己的文体查（见 CHANNEL_SPECS）。

    返回 {"checks": [{item, status, detail}], "summary": {...}, "word_count": n}
    status: pass / warn / fail / skip（skip = 本渠道不适用）
    """
    channel = (channel or DEFAULT_CHANNEL).lower()
    is_product = channel == PRODUCT_CHANNEL
    spec = (PRODUCT_CHECK_SPEC if is_product
             else CHANNEL_SPECS.get(channel, CHANNEL_SPECS[DEFAULT_CHANNEL]))
    is_blog = channel == DEFAULT_CHANNEL
    text = (md_text or "").strip()
    checks = []

    def add(item, status, detail):
        checks.append({"item": item, "status": status, "detail": detail})

    def skip(item, detail="本渠道不适用"):
        checks.append({"item": item, "status": "skip", "detail": detail})

    plain = re.sub(r"[#*`>|\[\]()]", " ", text)
    words = re.findall(r"[A-Za-z0-9']+", plain)
    words_lower = [w.lower() for w in words]
    word_count = len(words)

    # 1. 标题（社交渠道没有 H1，改查开场句）
    first_line = next((l.strip() for l in text.splitlines() if l.strip()), "")
    m = re.match(r"^#\s+(.*)$", first_line)
    title_text = title or (m.group(1).strip() if m else first_line.lstrip("# ").strip())
    if is_blog:
        if keyword:
            ok = keyword.lower() in (title_text or "").lower()
            add("标题含目标关键词", "pass" if ok else "fail",
                f"标题「{title_text}」{'含' if ok else '不含'}关键词「{keyword}」")
        else:
            add("标题含目标关键词", "warn", "未提供关键词，无法检查")
        add("标题 ≤60 字符", "pass" if len(title_text) <= 60 else "warn",
            f"{len(title_text)} 字符")
    elif is_product:
        # 详情页标题就是产品名，关键词可选；长度上限比博客宽（产品名普遍较长）
        if keyword:
            ok = keyword.lower() in (title_text or "").lower()
            add("标题含目标关键词", "pass" if ok else "warn",
                f"标题「{title_text}」{'含' if ok else '不含'}关键词「{keyword}」")
        else:
            add("标题含目标关键词", "skip", "未提供关键词，无法检查")
        add("标题 ≤80 字符", "pass" if len(title_text) <= 80 else "warn",
            f"{len(title_text)} 字符")
    else:
        # 社交渠道读者扫两行决定去留，开场句必须具体、不能是广告句
        ad_openers = ("are you looking", "we are a leading", "we are the leading",
                      "looking for a reliable", "welcome to")
        low_first = first_line.lower()
        if any(k in low_first[:120] for k in ad_openers):
            add("开场句不是广告句", "fail", "开场出现典型广告句，社交渠道会被直接划走")
        else:
            add("开场句不是广告句", "pass", "未检测到广告式开场")
        n_first = len(re.findall(r"[A-Za-z0-9']+", first_line))
        add("开场句 ≤40 词", "pass" if n_first <= 40 else "warn", f"{n_first} 词")

    # 2. 字数（按渠道区间）
    w_min, w_max = spec["words"]
    add(f"字数 {w_min}–{w_max}",
        "pass" if w_min <= word_count <= w_max else "warn",
        f"{word_count} 词（{spec['name']}）")

    # 3. 开场真实评论（博客专用：用真实用户声音切入）
    if is_blog:
        first_100 = " ".join(words_lower[:100])
        has_quote = bool(re.search(r'[“"”]', text))
        has_source = any(k in first_100 for k in
                         ("reddit", "quora", "review", "customer", "buyer", "thread",
                          "comment", "said"))
        if has_quote and has_source:
            add("开场 100 词内有真实评论原句与来源", "pass", "检测到引号与来源平台提及")
        else:
            add("开场 100 词内有真实评论原句与来源", "warn",
                f"引号：{'有' if has_quote else '无'}；来源平台：{'有' if has_source else '无'}"
                "（需人工确认）")
    elif is_product:
        # 详情页开场要立刻说清「谁在什么场景穿」，不能是通用广告句
        first_120 = " ".join(words_lower[:120])
        scene = [w for w in ("yoga", "run", "running", "gym", "train", "training",
                            "swim", "swimming", "studio", "pilates", "hike", "hiking",
                            "cycle", "dance")
                 if re.search(r"\b" + w + r"\b", first_120)]
        people = [w for w in ("beginner", "plus", "high waist", "low impact",
                             "medium impact", "long sleeve", "strapless")
                  if re.search(r"\b" + w + r"\b", first_120)]
        add("开场点明场景或人群", "pass" if (scene or people) else "warn",
            "命中：" + "、".join((scene + people)[:4]) if (scene or people)
            else "开场 120 词内未点明运动场景或人群")
    else:
        skip("开场 100 词内有真实评论原句与来源")

    # 4. 章节结构：第 2–4 节不出现产品名，第 5 节引出（仅博客）
    prod = product_name.lower()
    if is_blog:
        h2_parts = re.split(r"^##\s+", text, flags=re.M)
        sections = h2_parts[1:]
        early = [idx for idx, s in enumerate(sections[:3], start=2) if prod in s.lower()]
        if early:
            add("第 2–4 节未出现产品名", "warn",
                f"第 {early[0]} 节出现了产品名「{product_name}」")
        else:
            add("第 2–4 节未出现产品名", "pass",
                f"前 {min(3, len(sections))} 个 H2 小节未出现产品名")
        if len(sections) >= 4:
            has_prod = prod in sections[3].lower()
            add("第 5 节引出产品", "pass" if has_prod else "warn",
                "第 5 个 H2 小节" + ("出现" if has_prod else "未出现") + "产品名")
        else:
            add("第 5 节引出产品", "warn", f"只有 {len(sections)} 个 H2 小节，不足 5 个")
    elif is_product:
        # 详情页要分段落、有结构（P1-3），但不能是博客式 H2 递进
        h2s = re.findall(r"^##\s+(.+)$", text, flags=re.M)
        add("有 ≥3 个分段小标题", "pass" if len(h2s) >= 3 else "warn",
            f"{len(h2s)} 个 H2 小标题" + ("" if len(h2s) >= 3 else "，段落结构偏弱"))
    else:
        skip("第 2–4 节未出现产品名")
        skip("第 5 节引出产品")

    # 5. 编造风险（数字 + 敏感词）
    risk_patterns = [
        (r"\$\s?\d", "价格"),
        (r"\bMOQ\b", "MOQ"),
        (r"\b(ISO|CE|OEKO-TEX|GOTS|GRS)\b", "认证"),
        (r"\b\d+\s?(business\s+)?(days?|weeks?|months?)\b", "交期"),
        (r"\b(lead time|delivery time|shipping time)\b", "交期"),
        (r"\b(100\s?%|guaranteed?|guarantee)\b", "绝对化用语"),
        # 面料用量/起染量这类数字最容易被顺口编出来（"500–1,000 yards per color"）
        (r"\b\d[\d,]*\s*(?:[–—−-]\s*\d[\d,]*\s*)?(?:yards?|yds?|metres?|meters?)\b",
         "面料用量/起染量"),
        # 把没核实的数字包装成行业常识：前后 60 字符内出现 hedge 词即算
        (r"\b(?:most|typically|usually|generally|average|industry[- ]standard)\b"
         r"[^.]{0,60}?\d"
         r"|\b\d[^.]{0,60}?\b(?:most|typically|usually|generally|industry[- ]standard)\b",
         "泛化行业断言"),
    ]
    if is_product:
        # C 端详情页本来就有价格，起订量/交期/面料米数是 B2B 采购向，不该出现
        risk_patterns = [p for p in risk_patterns
                         if p[1] not in ("价格", "交期", "面料用量/起染量")]

    hits = []
    for pat, label in risk_patterns:
        for mm in re.finditer(pat, text, flags=re.I):
            prefix = text[max(0, mm.start() - 60):mm.start()]
            hint = "（假设语境）" if CONDITIONAL_RE.search(prefix) else ""
            hits.append(f"{label}{hint}: {mm.group(0).strip()[:40]}")
            if len(hits) >= 6:
                break
        if len(hits) >= 6:
            break
    if hits:
        add("无编造价格/MOQ/认证/交期/行业数字", "warn",
            "检测到需人工确认的表述 " + "；".join(hits[:5]))
    else:
        add("无编造价格/MOQ/认证/交期/行业数字", "pass",
            "未检测到价格/MOQ/认证/交期/泛化行业断言")

    # 5b. 待确认占位：拿不准的数字必须留痕，不能凭空写死，也不能带着占位发布
    # product 渠道的 PDP 模板本身就带大量 [confirm: ...]，与「无占位符与示例
    # 文本」完全同源——那边已统一拦截，这里再报一遍只是双重告警（P1-7）
    if is_product:
        skip("数字无待补占位", "product 渠道由「无占位符与示例文本」统一拦截")
    else:
        pending = PENDING_RE.findall(text)
        if pending:
            add("数字无待补占位", "warn",
                f"{len(pending)} 处待确认，发布前必须处理：" +
                "；".join(p.strip() for p in pending[:3]))
        else:
            add("数字无待补占位", "pass", "无 [confirm: ...] 待补项")

    # 6. FAQ（仅博客；社交帖子不堆 FAQ）
    if is_blog:
        faqs = extract_faq(text)
        add("FAQ ≥3 个问句", "pass" if len(faqs) >= 3 else "warn",
            f"解析到 {len(faqs)} 个 Q&A")
        if paa_list:
            paa_norm = {re.sub(r"\s+", " ", p).strip().lower() for p in paa_list}
            faq_norm = {re.sub(r"\s+", " ", q["question"]).strip().lower() for q in faqs}
            matched = len(paa_norm & faq_norm)
            add("FAQ 来自真实 PAA", "pass" if matched else "warn",
                f"{matched}/{len(paa_norm)} 条与 PAA 列表匹配" if matched
                else "FAQ 问句与 PAA 列表无完全匹配（需人工核对）")
    elif is_product:
        faqs = extract_faq(text)
        add("FAQ ≥2 个问句", "pass" if len(faqs) >= 2 else "warn",
            f"解析到 {len(faqs)} 个 Q&A")
        care = [w for w in ("size", "wash", "washable", "return", "shipping",
                            "fabric", "fit")
                if any(re.search(r"\b" + w + r"\b", q["question"], flags=re.I)
                       for q in faqs)]
        add("FAQ 覆盖尺码/面料/售后", "pass" if care else "warn",
            "命中：" + "、".join(care[:3]) if care
            else "FAQ 未覆盖尺码/洗涤/退换等高频问题")
    else:
        skip("FAQ ≥3 个问句")
        skip("FAQ 来自真实 PAA")

    # 7. 链接策略（博客放内链占位符；FB 正文不能带链接；Reddit/Quora 最多 1 条）
    n_placeholder = text.count("[link to ")
    n_bare = len(re.findall(r"https?://", text)) - n_placeholder
    if is_blog:
        add("有内部链接占位符", "pass" if n_placeholder else "fail",
            f"{n_placeholder} 处" if n_placeholder else "未发现 [link to ...] 占位符")
    elif channel == "facebook":
        add("正文不带链接", "pass" if n_bare <= 0 else "fail",
            "正文无链接（链接放首条评论）" if n_bare <= 0
            else f"正文出现 {n_bare} 条链接，群组容易当广告删帖")
    elif is_product:
        # 详情页要有指向分类/系列的内链，占位符不算
        n_link = n_placeholder + n_bare
        add("有内链（分类/系列）", "pass" if n_link >= 1 else "warn",
            f"{n_link} 条链接" if n_link else "未发现内链，建议链到分类或系列页")
    else:
        add("链接 ≤1 条", "pass" if n_bare <= 1 else "warn", f"正文 {n_bare} 条链接")

    # 8. 结尾动作（博客要 CTA；社交渠道看互动/披露）
    tail = " ".join(words_lower[-200:])
    if is_blog:
        cta_words = ("contact", "quote", "inquiry", "email", "call", "message",
                     "reach out", "get in touch")
        hit_cta = any(w in tail for w in cta_words)
        add("结尾有 CTA", "pass" if hit_cta else "warn",
            "检测到联系/询盘引导" if hit_cta else "结尾 200 词内未检测到 CTA 用语")
    elif channel in ("facebook", "facebook-page"):
        # 群组帖的“CTA”是把评论区带起来：结尾应该有真问题
        tail_text = text[-260:]
        add("结尾有互动问题", "pass" if "?" in tail_text else "warn",
            "结尾有问句，能带起评论" if "?" in tail_text
            else "结尾没有提问，群组里很难有互动")
    elif channel == "reddit":
        disclosed = bool(re.search(r"\bdisclos(e|ure)\b", text, flags=re.I))
        add("披露了身份", "pass" if disclosed else "fail",
            "有 Disclosure 行" if disclosed else "没披露身份，被发现账号就废了")
        skip("结尾有互动问题", "Reddit 不要求提问，但不要硬 CTA")
    elif is_product:
        # C 端详情页结尾是「买」或「看系列」，不是「联系我们报价」
        buy = ("add to cart", "buy", "shop", "collection", "选购", "加入购物车",
               "立即购买", "order")
        hit_buy = any(w in tail for w in buy)
        add("结尾是购买向 CTA", "pass" if hit_buy else "warn",
            "检测到购买/系列引导" if hit_buy
            else "结尾 200 词内未检测到购买向引导")
    else:
        add("结尾有适用条件", "pass" if any(
            k in tail for k in ("depends", "if you", "unless", "however", "but if")
        ) else "warn", "Quora 答完要说清什么情况下结论会变")

    # 9. 关键词密度
    if keyword and word_count:
        kw_count = len(re.findall(r"\b" + re.escape(keyword.lower()) + r"\b",
                                  " ".join(words_lower)))
        density = kw_count / word_count * 100
        add("关键词自然无堆砌", "pass" if density <= 3 else "warn",
            f"密度 {density:.1f}%（{kw_count}/{word_count} 词）")

    # 10. 场景命中（运动类型）
    scenario_words = ("yoga", "running", "run", "training", "swim", "swimming",
                      "gym", "studio", "pool", "workout", "pilates", "cycle")
    hit = [w for w in scenario_words
           if re.search(r"\b" + w + r"\b", " ".join(words_lower))]
    add("命中场景（运动类型）", "pass" if hit else "warn",
        "命中：" + "、".join(hit[:5]) if hit else "未检测到运动类型关键词")

    # 11. PDP 专属（仅 product 渠道）：拦 B2B 残留与占位内容，兜住定位冲突
    if is_product:
        b2b = re.findall(r"\bMOQ\b|request\s+a\s+quote|minimum\s+order|"
                         r"bulk\s+order|\bOEM\b|\bODM\b|factory\s+price|"
                         r"询盘|报价", text, flags=re.I)
        add("无 B2B 话术残留", "pass" if not b2b else "fail",
            "未检测到 MOQ/询盘/OEM 等 B2B 表述" if not b2b
            else f"检测到 {len(b2b)} 处 B2B 表述："
                 + "、".join(sorted({b.strip() for b in b2b})[:4]))

        ph = re.findall(r"lorem\s+ipsum|\[link to|\[confirm:|\[todo|"
                        r"占位|待补充", text, flags=re.I)
        add("无占位符与示例文本", "pass" if not ph else "fail",
            "未检测到 Lorem ipsum / 占位符" if not ph
            else f"检测到 {len(ph)} 处占位内容，发布前必须替换："
                 + "、".join(sorted({p.strip() for p in ph})[:3]))

        def _has(words):
            return [w for w in words if re.search(re.escape(w), text, flags=re.I)]

        size_hit = _has(("size", "sizing", "measurement", "inch", "cm",
                        "bust", "waist", "hip", "尺码", "尺寸"))
        add("有尺码/版型信息", "pass" if size_hit else "warn",
            "命中：" + "、".join(size_hit[:4]) if size_hit
            else "未检测到尺码或尺寸说明")

        fabric_hit = _has(("fabric", "material", "nylon", "polyester", "spandex",
                          "elastane", "cotton", "recycled", "面料", "成分", "氨纶"))
        add("有面料/成分说明", "pass" if fabric_hit else "warn",
            "命中：" + "、".join(fabric_hit[:4]) if fabric_hit
            else "未检测到面料或成分说明")

        policy_hit = _has(("return", "refund", "exchange", "warranty",
                          "退换", "退货", "售后"))
        add("提及退换/售后政策", "pass" if policy_hit else "warn",
            "命中：" + "、".join(policy_hit[:3]) if policy_hit
            else "未提及退换或售后，建议补充（P1-7）")

    summary = {
        "pass": sum(1 for c in checks if c["status"] == "pass"),
        "warn": sum(1 for c in checks if c["status"] == "warn"),
        "fail": sum(1 for c in checks if c["status"] == "fail"),
        "skip": sum(1 for c in checks if c["status"] == "skip"),
    }
    return {"checks": checks, "summary": summary, "word_count": word_count,
            "channel": channel, "channel_name": spec["name"]}


def ai_checklist(md_text, api_key, base_url, model, keyword=None):
    """AI 深度核查：让模型列出无法自动验证的事实性声明（可选，消耗额度）。"""
    prompt = (
        "You are a fact-check editor for a US-market swimwear/activewear brand.\n"
        "Review the article below and list factual claims that cannot be verified from "
        "the text itself (numbers, statistics, certifications, prices, MOQ, lead times, "
        "superlatives, medical/performance claims, and industry generalisations such as "
        "'most mills' / 'typically' / 'the average factory' paired with a number).\n"
        "Output ONLY a JSON array: [{\"claim\": \"...\", \"why\": \"...\"}]. "
        "If none, output [].\n\n"
        f"Target keyword: {keyword or 'n/a'}\n\n"
        f"Article:\n{(md_text or '')[:8000]}"
    )
    resp = requests.post(
        f"{base_url}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={"model": model, "messages": [{"role": "user", "content": prompt}],
              "temperature": 0.2},
        timeout=120,
    )
    resp.raise_for_status()
    content = resp.json()["choices"][0]["message"]["content"]
    m = re.search(r"\[.*\]", content, flags=re.S)
    if not m:
        return {"items": [], "raw": content[:500]}
    try:
        items = json.loads(m.group(0))
    except Exception:
        return {"items": [], "raw": content[:500]}
    return {"items": items if isinstance(items, list) else [], "raw": ""}


def _first_paragraph(md_text):
    for line in (md_text or "").splitlines():
        s = line.strip()
        if s and not s.startswith(("#", "|", ">", "-", "*", "!", "[")):
            return s
    return ""


def build_jsonld(title, md_text, url, site_url=None, date_published=None,
                 date_modified=None, image=None, author=None, schema_types=None,
                 author_url=None, publisher_logo=None):
    """生成 JSON-LD 结构化数据（Article + FAQPage + BreadcrumbList）。

    返回 {"items": [{type, data}], "scripts": ["<script type=\"application/ld+json\">..."]}

    author_url/publisher_logo 用于补全 Article 的 author/publisher Organization：
    Google Rich Results Test 对缺 url 的 author、缺 url/logo 的 publisher 会报
    「非严重问题」（publisher 会被当作 LocalBusiness 候选校验）。
    """
    site_url = (site_url or "").rstrip("/")
    schema_types = schema_types or ["Article", "FAQPage", "BreadcrumbList"]
    out = []

    if "Article" in schema_types:
        org_name = author or "fitfeverwear"
        org_url = author_url or site_url or None
        article = {
            "@context": "https://schema.org",
            "@type": "Article",
            "headline": title,
            "mainEntityOfPage": {"@type": "WebPage", "@id": url},
            "url": url,
            "author": {"@type": "Organization", "name": org_name, **({"url": org_url} if org_url else {})},
            "publisher": {"@type": "Organization", "name": org_name, **({"url": org_url} if org_url else {})},
            "datePublished": date_published or date.today().isoformat(),
        }
        if publisher_logo:
            article["publisher"]["logo"] = {"@type": "ImageObject", "url": publisher_logo}
        if date_modified:
            article["dateModified"] = date_modified
        if image:
            article["image"] = [image]
        desc = _first_paragraph(md_text)
        if desc:
            article["description"] = desc[:200]
        out.append(("Article", article))

    faqs = extract_faq(md_text)
    if "FAQPage" in schema_types and faqs:
        out.append(("FAQPage", {
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "mainEntity": [
                {"@type": "Question", "name": q["question"],
                 "acceptedAnswer": {"@type": "Answer", "text": q["answer"]}}
                for q in faqs
            ],
        }))

    if "BreadcrumbList" in schema_types and site_url:
        parts = [p for p in urlparse(url).path.split("/") if p]
        items = [{"@type": "ListItem", "position": 1,
                  "name": "Home", "item": site_url + "/"}]
        accum = site_url
        pos = 2
        for p in parts:
            accum += "/" + p
            name = p.replace("-", " ").replace("_", " ").title()
            items.append({"@type": "ListItem", "position": pos,
                          "name": name, "item": accum})
            pos += 1
        out.append(("BreadcrumbList", {
            "@context": "https://schema.org",
            "@type": "BreadcrumbList",
            "itemListElement": items,
        }))

    scripts = [
        f'<script type="application/ld+json">'
        f'{json.dumps(obj, ensure_ascii=False, indent=2)}</script>'
        for _, obj in out
    ]
    return {
        "items": [{"type": t, "data": obj} for t, obj in out],
        "scripts": scripts,
    }


# ---------- 网站技术检查（PSI / CWV / Schema / 内链） ----------

PSI_API = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
PSI_CATEGORY_LABELS = {
    "performance": "性能",
    "accessibility": "无障碍",
    "best-practices": "最佳实践",
    "seo": "SEO",
}
# (好的阈值, 需改进阈值, 单位) —— 与 Google CWV 标准一致
CWV_METRICS = {
    "largest-contentful-paint": ("LCP", 2500, 4000, "ms"),
    "cumulative-layout-shift": ("CLS", 0.1, 0.25, ""),
    "interaction-to-next-paint": ("INP", 200, 500, "ms"),
    "first-contentful-paint": ("FCP", 1800, 3000, "ms"),
    "server-response-time": ("TTFB", 800, 1800, "ms"),
}


def _psi_payload(resp, url):
    """把 runPagespeed 响应整理成工具链契约结构（scores / audits / finalUrl）。"""
    lr = resp.json().get("lighthouseResult") or {}
    cats = lr.get("categories") or {}
    # scores 以英文分类键（performance / accessibility / best-practices / seo）为键、
    # 数值分数为值 —— 与 CLI（07_tech_check.py）和 Web UI（app.js）的消费方式一致。
    scores = {}
    for key, label in PSI_CATEGORY_LABELS.items():
        c = cats.get(key) or {}
        if c.get("score") is not None:
            scores[key] = round(c["score"] * 100)
    return {"scores": scores, "audits": lr.get("audits") or {},
            "finalUrl": lr.get("finalUrl", url)}


def _resolve_sa_path(sa_credentials):
    """配置里的服务账号路径按项目根解析（相对路径友好）。"""
    p = Path(sa_credentials)
    return p if p.is_absolute() else BASE_DIR / p


def _psi_sa_token(sa_credentials, proxies=None):
    """用 GCP 服务账号 JSON 换 OAuth token（openid scope，PSI 实测可用）。

    API Key 失效（项目未启用 PSI / key 属于别的项目）时的回落通道。
    google-auth 延迟 import：没装该依赖的环境不受影响（回落不可用而已）。
    """
    from google.oauth2 import service_account
    from google.auth.transport.requests import Request

    session = requests.Session()
    if proxies:
        session.proxies.update(proxies)
    creds = service_account.Credentials.from_service_account_file(
        str(_resolve_sa_path(sa_credentials)), scopes=["openid"]
    )
    creds.refresh(Request(session=session))
    return creds.token


def _run_psi(url, api_key, strategy="mobile", proxies=None, sa_credentials=None):
    """调 PageSpeed Insights。优先 API Key；Key 失败（如 403 未启用）时
    用服务账号 OAuth token 回落（需 config 配 gcp_sa_credentials）。"""
    params = {
        "url": url,
        "strategy": strategy,
        "category": ["PERFORMANCE", "ACCESSIBILITY", "BEST_PRACTICES", "SEO"],
    }
    key_err = None
    if api_key:
        try:
            resp = requests.get(PSI_API, params={**params, "key": api_key},
                                timeout=120, proxies=proxies)
            resp.raise_for_status()
            return _psi_payload(resp, url)
        except Exception as e:
            key_err = e
    if sa_credentials and _resolve_sa_path(sa_credentials).exists():
        try:
            token = _psi_sa_token(sa_credentials, proxies)
            resp = requests.get(PSI_API, params=params, timeout=120,
                                proxies=proxies,
                                headers={"Authorization": f"Bearer {token}"})
            resp.raise_for_status()
            return _psi_payload(resp, url)
        except Exception as e:
            raise RuntimeError(
                f"API Key 不可用（{key_err or '未配置'}）；"
                f"服务账号回落也失败: {e}"
            )
    if key_err:
        raise key_err
    raise RuntimeError("未提供 PSI 凭据（api_key / sa_credentials 均为空）")


def _parse_cwv(psi):
    audits = (psi or {}).get("audits") or {}
    out = {}
    for audit_id, (label, good, ni, unit) in CWV_METRICS.items():
        a = audits.get(audit_id)
        if not a or a.get("numericValue") is None:
            continue
        val = a["numericValue"]
        rating = "good" if val <= good else ("needs-improvement" if val <= ni else "poor")
        out[label] = {
            "value": round(val, 3) if unit == "" else round(val, 1),
            "display": a.get("displayValue", ""),
            "good": good,
            "needs_improvement": ni,
            "rating": rating,
            "unit": unit,
        }
    return out


def _iter_jsonld_objects(data):
    """递归展开 JSON-LD（含 @graph / 数组）。"""
    if isinstance(data, list):
        for item in data:
            yield from _iter_jsonld_objects(item)
    elif isinstance(data, dict):
        yield data
        for g in (data.get("@graph") or []):
            yield from _iter_jsonld_objects(g)


def _extract_schema(html_text):
    scripts = re.findall(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html_text or "", flags=re.S | re.I,
    )
    types, parse_errors = [], 0
    for s in scripts:
        s = s.strip()
        if not s:
            continue
        try:
            data = json.loads(s)
        except Exception:
            parse_errors += 1
            continue
        for obj in _iter_jsonld_objects(data):
            t = obj.get("@type")
            if isinstance(t, list):
                types.extend(t)
            elif t:
                types.append(t)
    return {"count": len(scripts), "types": sorted(set(types)),
            "parse_errors": parse_errors}


def _extract_meta(html_text):
    """抽 title / meta description / canonical / og 标签（T3 meta 检查）。"""
    out = {"title": None, "description": None, "canonical": None,
           "og_title": None, "og_description": None, "og_image": None}

    def attr(tag, key):
        m = re.search(key + r"\s*=\s*[\"']([^\"']*)[\"']", tag, flags=re.I)
        return m.group(1).strip() if m else None

    mt = re.search(r"<title[^>]*>(.*?)</title>", html_text or "",
                   flags=re.I | re.S)
    out["title"] = re.sub(r"\s+", " ", mt.group(1)).strip() if mt else None

    mc = re.search(r"<link[^>]+rel=[\"']canonical[\"'][^>]*>",
                   html_text or "", flags=re.I)
    if mc:
        out["canonical"] = attr(mc.group(0), "href")

    for tag in re.findall(r"<meta\b[^>]*>", html_text or "", flags=re.I):
        nm, prop = attr(tag, "name"), attr(tag, "property")
        content = attr(tag, "content")
        if nm == "description":
            out["description"] = content
        elif prop == "og:title":
            out["og_title"] = content
        elif prop == "og:description":
            out["og_description"] = content
        elif prop == "og:image":
            out["og_image"] = content
    return out


def _check_links(html_text, base_url, proxies=None, max_links=20):
    """抽内链做 404 检查（默认最多 20 条，HEAD 不支持时回退 GET）。"""
    base = urlparse(base_url)
    seen, internal = set(), []
    for href in re.findall(r'href=["\']([^"\']+)["\']', html_text or "", flags=re.I):
        if href.startswith(("mailto:", "tel:", "javascript:", "#", "data:")):
            continue
        full = urljoin(base_url, href)
        p = urlparse(full)
        if p.netloc and p.netloc != base.netloc:
            continue
        if full in seen:
            continue
        seen.add(full)
        internal.append(full)
        if len(internal) >= max_links:
            break

    broken = []
    for u in internal:
        try:
            r = requests.head(u, timeout=10, proxies=proxies, allow_redirects=True,
                              headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code in (405, 501):
                r = requests.get(u, timeout=10, proxies=proxies, allow_redirects=True,
                                 headers={"User-Agent": "Mozilla/5.0"})
            if r.status_code >= 400:
                broken.append({"url": u, "status": r.status_code})
        except Exception as e:
            broken.append({"url": u, "status": "error", "error": str(e)[:120]})
    return broken


# ---------- 站点级 HTML 探针（P0 地基核查） ----------

_IMG_TAG_RE = re.compile(r"<\s*img\b[^>]*>", re.I)
_TAG_ATTR_RE_TMPL = r"\b{attr}\s*=\s*[\"']([^\"']*)[\"']"
# 只保留明确的加载占位图特征：blank/spacer/sprite 在主题里常是布局 spacer
# 或装饰图标，lazy/spinner 又会命中正常懒加载大图，误报率高（P1-4）
_LOADING_SRC_HINTS = ("prod_loading", "loading", "placeholder")
_ATTR_URL_RE = re.compile(
    r"\b(?:src|href|data-src|data-lazy-src|poster)\s*=\s*[\"'](https?://[^\"']+)[\"']",
    re.I)


def _tag_attr(tag_text, name):
    """从单个标签字符串里取属性值（容错引号与大小写）。"""
    m = re.search(_TAG_ATTR_RE_TMPL.format(attr=name), tag_text, flags=re.I)
    return m.group(1) if m else None


def scan_html_issues(html_text):
    """站点级 HTML 探针：纯确定性判断，不发外部请求。

    对应《fitfeverwear 网站改进优化方案》P0 项：
      - placeholder_images：src 指向加载占位图、真图在 data-src（P0-2 懒加载失效，
        列表/分类页会显示 prod_loading.gif）
      - lazy_attrs：带懒加载属性的 img 数量（用来判断修复是否真的生效）
      - mixed_content：页面内的 http:// 资源（P0-6，表单提交会 mixed content blocked）

    返回 {"placeholder_images": [{src, data_src}], "lazy_attrs": n,
          "mixed_content": [url]}
    """
    html = html_text or ""
    placeholder_images = []
    lazy_attrs = 0
    seen = set()
    mixed_content = []

    for tag in _IMG_TAG_RE.findall(html):
        src = _tag_attr(tag, "src") or ""
        data_src = _tag_attr(tag, "data-src") or _tag_attr(tag, "data-lazy-src") or ""
        cls = (_tag_attr(tag, "class") or "").lower()
        if data_src or "lazy" in cls:
            lazy_attrs += 1
        low_src = src.lower()
        if data_src and low_src and any(h in low_src for h in _LOADING_SRC_HINTS):
            placeholder_images.append({"src": src[:200], "data_src": data_src[:200]})

    for m in _ATTR_URL_RE.finditer(html):
        u = m.group(1)
        if u.lower().startswith("http://") and u not in seen:
            seen.add(u)
            mixed_content.append(u[:200])

    return {"placeholder_images": placeholder_images, "lazy_attrs": lazy_attrs,
            "mixed_content": mixed_content}


_PRODUCT_ID_KEYS = ("sku", "mpn", "gtin", "gtin8", "gtin12", "gtin13", "gtin14")


def _as_offers(v):
    """把 offers 归一成 Offer 列表（Rank Math 可能是单个 Offer / {Offer: ..} / 数组）。"""
    if isinstance(v, dict):
        if "@type" in v or "price" in v:
            return [v]
        return [o for o in v.values() if isinstance(o, dict)]
    if isinstance(v, list):
        out = []
        for o in v:
            if isinstance(o, dict):
                if "@type" in o or "price" in o:
                    out.append(o)
                else:
                    out.extend([x for x in o.values() if isinstance(x, dict)])
        return out
    return []


def scan_product_schema(html_text):
    """Product 结构化资料核查（对齐 GSC「產品摘要」报告口径）。

    只解析页面 JSON-LD，不发外部请求。返回 issues 列表 [{"item", "detail"}]：
    - 致命：Product 缺 offers/review/aggregateRating 三选一、缺 brand、缺 sku/gtin；
    - 改善项：offers 齐全但缺 review / aggregateRating（GSC 非致命缺失，靠真实评价积累）；
    - 归档页 ItemList 内嵌 Product 未降级 Thing（H-78 回归信号）。
    页面不含 Product 且无此类 ItemList 条目时返回 None；空列表 = 齐全。
    """
    scripts = re.findall(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html_text or "", flags=re.S | re.I,
    )
    products = []
    itemlist_bare_products = 0
    for s in scripts:
        s = s.strip()
        if not s:
            continue
        try:
            data = json.loads(s)
        except Exception:
            continue
        for obj in _iter_jsonld_objects(data):
            t = obj.get("@type")
            types = t if isinstance(t, list) else ([t] if t else [])
            if "Product" in types:
                products.append(obj)
            if "ItemList" in types:
                for li in (obj.get("itemListElement") or []):
                    it = li.get("item") if isinstance(li, dict) else None
                    itypes = it.get("@type") if isinstance(it, dict) else None
                    itypes = itypes if isinstance(itypes, list) else ([itypes] if itypes else [])
                    if "Product" in itypes:
                        itemlist_bare_products += 1
    if not products and not itemlist_bare_products:
        return None

    issues = []

    def add(item, detail):
        issues.append({"item": item, "detail": detail})

    for p in products:
        offers = _as_offers(p.get("offers"))
        if not offers and not (p.get("review") or p.get("aggregateRating")):
            add("缺 offers/review/aggregateRating",
                "GSC 富媒体三选一，当前 Product 三者皆无")
        elif offers and not (p.get("review") and p.get("aggregateRating")):
            missing = [k for k in ("review", "aggregateRating") if not p.get(k)]
            add("缺 " + " / ".join(missing) + "（改善项）",
                "GSC 產品摘要列为非致命缺失：需真實評價累積後由 Rank Math 自動輸出，不可虛構")
        if not p.get("brand"):
            add("缺 brand", "商家清单（Merchant Listing）要求品牌名")
        if not any(p.get(k) for k in _PRODUCT_ID_KEYS):
            add("缺 sku/mpn/gtin", "产品摘要（Product Snippets）要求至少一个标识符")
        if offers:
            for key, label in (("price", "offer 缺 price"),
                               ("availability", "offer 缺 availability"),
                               ("shippingDetails", "offer 缺 shippingDetails"),
                               ("hasMerchantReturnPolicy", "offer 缺 hasMerchantReturnPolicy")):
                n = sum(1 for o in offers if not o.get(key))
                if n:
                    add(label, f"{n}/{len(offers)} 个 offer 缺失")
        elif p.get("offers"):
            add("offers 结构异常", "offers 无法解析成 Offer 列表")
    if itemlist_bare_products:
        add("ItemList 内嵌 Product 未降级为 Thing（H-78 回归）",
            "%d 个归档条目会被 GSC 判「必须指定 offers/review/aggregateRating」"
            % itemlist_bare_products)
    return issues


def tech_check(url, psi_api_key=None, proxies=None, strategy="mobile",
               check_links=True, max_links=20, fetch_timeout=30,
               sa_credentials=None):
    """网站技术检查：PSI 分数 + CWV + 页面 Schema + 内链 404。

    没有 psi_api_key 且没有 sa_credentials 时跳过 PSI（其余照做）；
    两者任一存在即尝试 PSI，API Key 失败时自动用服务账号回落。
    """
    result = {"url": url, "psi": None, "cwv": None, "schema": None,
              "html_issues": None, "product_schema": None, "meta": None,
              "broken_links": [], "errors": []}

    try:
        html_text = _fetch_page_html(url, proxies, fetch_timeout)
    except Exception as e:
        result["errors"].append(f"页面抓取失败: {e}")
        return result

    result["schema"] = _extract_schema(html_text)
    result["meta"] = _extract_meta(html_text)
    result["html_issues"] = scan_html_issues(html_text)
    result["product_schema"] = scan_product_schema(html_text)

    if check_links:
        result["broken_links"] = _check_links(html_text, url, proxies, max_links)

    if psi_api_key or sa_credentials:
        try:
            psi = _run_psi(url, psi_api_key, strategy, proxies,
                           sa_credentials=sa_credentials)
            result["psi"] = psi
            result["cwv"] = _parse_cwv(psi)
        except Exception as e:
            result["errors"].append(f"PSI 失败: {e}")
    else:
        # 注意措辞：没传凭据可能是真没配，也可能是调用方（如批量模式）故意不跑
        result["errors"].append("本次未跑 PSI（未配置 psi_api_key / gcp_sa_credentials；其余检查正常）")

    return result


def _fetch_page_html(url, proxies=None, timeout=30, tries=3):
    """抓页面 HTML：瞬时 SSL/超时自动重试；配了代理仍失败时回落直连一次。

    本站直连通常可达，代理软件抖动会导致 SSLError/Timeout；重试 + 直连兜底
    避免把「网络抖动」误报成「页面有问题」。HTTP 错误码（404/5xx）不重试。
    """
    last = None
    for i in range(tries):
        try:
            resp = requests.get(url, timeout=timeout, proxies=proxies,
                                headers={"User-Agent": "Mozilla/5.0"})
            resp.raise_for_status()
            return resp.text
        except (requests.exceptions.SSLError, requests.exceptions.Timeout,
                requests.exceptions.ConnectionError) as e:
            last = e
            if i < tries - 1:
                time.sleep(1.0 * (2 ** i))
    if proxies:
        try:
            resp = requests.get(url, timeout=timeout, proxies=None,
                                headers={"User-Agent": "Mozilla/5.0"})
            resp.raise_for_status()
            return resp.text
        except Exception:
            pass
    raise last


# ---------- 收录 ----------

def proxy_from_config(cfg):
    """从配置读代理，返回 requests 可用的 proxies dict；留空返回 None（走系统代理/直连）。"""
    raw = (cfg or {}).get("proxy", "").strip()
    if not raw:
        return None
    if "://" not in raw:
        raw = "http://" + raw
    return {"http": raw, "https": raw}


def friendly_error(e):
    """把代理类错误翻译成可操作的中文提示（用于 CLI / API 错误展示）。"""
    msg = str(e)
    if (isinstance(e, requests.exceptions.ProxyError)
            or "Unable to connect to proxy" in msg
            or "ProxyError" in msg):
        return (
            f"{msg}\n\n"
            "提示：config.json 里 proxy 指向的端口连不上（代理软件没启动？）。\n"
            "Google 相关功能（收录检查 / sitemap 提交 / 效果数据）必须能访问 Google，"
            "请启动代理软件（Clash 等，默认 7897 端口）后重试；"
            "若网络本身可直连 Google，把 proxy 留空即可。"
        )
    return msg


# ---------- Google 账户 OAuth 通道（个人账号） ----------
# Google API 不接受「邮箱 + 密码」直连：要么服务账号（SA），要么 OAuth 用户授权。
# scripts/google_oauth_setup.py 一次性授权后生成 data/google-oauth-token.json；
# 存在且 scopes 齐全则 GSC 相关调用优先用它（个人账号身份），否则回落 SA，
# 行为与从前一致（无 token 时完全走原路径）。
OAUTH_TOKEN_DEFAULT = BASE_DIR / "data" / "google-oauth-token.json"


def load_google_account(path=None):
    """读取本地登记的 Google 账户凭据（data/google-admin.txt：首行邮箱、次行密码）。

    仅供人工核对或浏览器自动化等场景使用；密码不写 config、不入库（data/ 已被 .gitignore）。
    """
    p = Path(path) if path else BASE_DIR / "data" / "google-admin.txt"
    if not p.exists():
        return None
    lines = [l.strip() for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    if not lines:
        return None
    return {
        "email": lines[0],
        "password": lines[1] if len(lines) > 1 else "",
        "path": str(p),
    }


def _refresh_token_with_retry(creds, proxies=None, tries=3):
    """google-auth token refresh 带重试。

    本机经代理访问 oauth2.googleapis.com 时偶发 UNEXPECTED_EOF / Read timed out，
    逐 URL 循环里一条抖动就整行失败。只对网络类异常（含 google 封装的
    TransportError）重试；凭据类错误（401/403）直接抛出。
    """
    from google.auth.transport.requests import Request
    try:
        from google.auth import exceptions as ga_exc
    except ImportError:  # pragma: no cover
        ga_exc = None
    network_errs = [requests.exceptions.SSLError,
                    requests.exceptions.ConnectionError,
                    requests.exceptions.Timeout]
    if ga_exc is not None:
        network_errs.append(ga_exc.TransportError)
    last = None
    for i in range(tries):
        refresh = requests.Session()
        if proxies:
            refresh.proxies.update(proxies)
        try:
            creds.refresh(Request(session=refresh))
            return creds
        except Exception as e:
            if not isinstance(e, tuple(network_errs)):
                raise
            last = e
            if i < tries - 1:
                time.sleep(1.0 * (2 ** i))
    raise last


def _oauth_credentials(scopes, proxies=None, token_path=None):
    """加载本地 OAuth token（过期自动 refresh）；不可用时返回 None（调用方回落 SA）。

    scopes 不全的 token 视为不可用——少一个 scope 对应接口会直接 403，
    不如回落到服务账号，保持可用性。
    """
    token_file = Path(token_path) if token_path else OAUTH_TOKEN_DEFAULT
    if not token_file.exists():
        return None
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials

        creds = Credentials.from_authorized_user_file(str(token_file))
        missing = [s for s in scopes if s not in (creds.scopes or [])]
        if missing:
            return None
        if not creds.valid:
            _refresh_token_with_retry(creds, proxies)
        return creds
    except Exception:
        return None


def _oauth_token_exists():
    """token 文件是否存在（不做网络校验），供存在性判断用。"""
    return OAUTH_TOKEN_DEFAULT.exists()


def gsc_creds_available(credentials_path=None):
    """GSC 凭据是否可用：本地 OAuth token 或（给定的）服务账号文件任一存在。

    统一各入口的存在性判断——只用浏览器授权（无 SA JSON）的客户也必须放行，
    否则「发布后自动提交 sitemap」「流水线 ⑤」会被误判为缺凭据而中断。
    """
    if _oauth_token_exists():
        return True
    if credentials_path and Path(credentials_path).exists():
        return True
    return False


def _gsc_session(credentials_path, proxies=None, use_oauth=True):
    """构造 Search Console 调用用的凭据 + requests session。

    googleapiclient 默认用 httplib2 直连，在需要翻墙的网络里连不上 Google；
    这里改用 google-auth 签 token + requests 发请求，代理（含系统代理）才能生效。

    认证优先级：本地 OAuth token（个人账号，data/google-oauth-token.json）
    → 服务账号 JSON（credentials_path）。
    """
    if use_oauth:
        oauth_creds = _oauth_credentials(
            ["https://www.googleapis.com/auth/webmasters"], proxies
        )
        if oauth_creds is not None:
            session = requests.Session()
            if proxies:
                session.proxies.update(proxies)
            return oauth_creds, session

    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    creds = service_account.Credentials.from_service_account_file(
        credentials_path,
        # 完整权限：提交/删除 sitemap 需要 webmasters（readonly 只能读）
        scopes=["https://www.googleapis.com/auth/webmasters"],
    )
    if not creds.valid:
        _refresh_token_with_retry(creds, proxies)
    session = requests.Session()
    if proxies:
        session.proxies.update(proxies)
    return creds, session


def _gsc_request_with_retry(session, method, url, tries=3, backoff=1.0, **kwargs):
    """Search Console API 调用：对瞬时网络错误（SSL/连接/超时）自动重试。

    本机经 Clash 访问 Google 时偶发 UNEXPECTED_EOF / Read timed out，
    逐 URL 循环里一条抖动就整行失败。HTTP 错误码照常抛出，不重试。
    """
    kwargs.setdefault("timeout", 30)
    last = None
    for i in range(tries):
        try:
            return session.request(method, url, **kwargs)
        except (requests.exceptions.SSLError, requests.exceptions.ConnectionError,
                requests.exceptions.Timeout) as e:
            last = e
            if i < tries - 1:
                time.sleep(backoff * (2 ** i))
    raise last


def _normalize_site_url(site_url):
    """把 GSC 属性标识归一化为 API 要求的格式。

    URL 前缀属性在 Search Console API 里必须以 / 结尾（https://example.com/），
    漏掉结尾斜杠会返回 403；sc-domain: 域名属性保持原样。
    """
    url = (site_url or "").strip()
    if not url or url.startswith("sc-domain:"):
        return url
    if url.startswith("http") and not url.endswith("/"):
        return url + "/"
    return url


def check_index(url, site_url, credentials_path, proxies=None):
    site_url = _normalize_site_url(site_url)
    creds, session = _gsc_session(credentials_path, proxies)
    resp = _gsc_request_with_retry(
        session, "POST",
        "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect",
        headers={"Authorization": f"Bearer {creds.token}"},
        json={"inspectionUrl": url, "siteUrl": site_url, "languageCode": "en"},
    )
    if resp.status_code in (403, 404):
        try:
            detail = resp.json().get("error", {}).get("message", "")
        except Exception:
            detail = ""
        raise RuntimeError(
            f"Search Console 拒绝访问（HTTP {resp.status_code}）："
            f"当前凭据（服务账号或 OAuth 账户）没有属性 {site_url} 的权限，"
            f"或检查的 URL 不属于该属性。"
            + (f" Google 返回：{detail}" if detail else "")
            + " 请到 GSC 该属性的「设置 → 用户和权限」里把对应账号"
              "（服务账号邮箱 / OAuth 账户邮箱）加为「用户」"
              "（阅读权限即可），并确认该属性已完成所有权验证。"
        )
    resp.raise_for_status()
    inspection = resp.json()["inspectionResult"]
    return {
        "indexStatus": inspection["indexStatusResult"],
        "inspectionLink": inspection.get("inspectionResultLink", ""),
    }


# ---------- 站点地图（sitemap） ----------

def _gsc_api_base(site_url):
    """构造 Search Console API 的站点前缀（URL 需整体 percent-encode）。"""
    return (
        "https://www.googleapis.com/webmasters/v3/sites/"
        f"{requests.utils.quote(site_url, safe='')}"
    )


def list_sitemaps(site_url, credentials_path, proxies=None):
    """列出 GSC 已提交的 sitemap。"""
    site_url = _normalize_site_url(site_url)
    creds, session = _gsc_session(credentials_path, proxies)
    resp = session.get(
        f"{_gsc_api_base(site_url)}/sitemaps",
        headers={"Authorization": f"Bearer {creds.token}"},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json().get("sitemap", [])


def submit_sitemap(feedpath, site_url, credentials_path, proxies=None):
    """向 GSC 提交 sitemap（feedpath 为 sitemap 完整 URL，如 https://example.com/sitemap.xml）。

    GSC sitemaps API 提交用 PUT（不是 POST）。
    """
    site_url = _normalize_site_url(site_url)
    creds, session = _gsc_session(credentials_path, proxies)
    resp = session.put(
        f"{_gsc_api_base(site_url)}/sitemaps/{requests.utils.quote(feedpath, safe='')}",
        headers={"Authorization": f"Bearer {creds.token}"},
        timeout=30,
    )
    resp.raise_for_status()
    # GSC 提交成功时可能返回空 body，不要强解析
    try:
        return resp.json()
    except ValueError:
        return {"feedpath": feedpath, "status": resp.status_code}


def submit_site_sitemap_to_gsc(site_url, credentials_path, wp_url=None, proxies=None):
    """一键 best-effort：探测站点 sitemap → 未提交则提交到 GSC。

    供发布入口（Web / MCP / CLI）在文章公开后调用，加速新页面被发现；
    凭据缺失或网络抖动时返回 error 状态，不抛异常、不阻断主流程。
    返回 {"status": "ok"|"skip"|"error", "feedpath": ..., "submitted": bool, "reason": ...}
    """
    if not site_url:
        return {"status": "error", "reason": "config 缺少 gsc_site_url"}
    if not gsc_creds_available(credentials_path):
        return {"status": "error",
                "reason": "缺少 GSC 凭据：既没有 OAuth token"
                          "（data/google-oauth-token.json）也没有服务账号文件"}
    try:
        feedpath = discover_sitemaps(wp_url or "", proxies)
        if not feedpath:
            return {"status": "error", "reason": "未探测到站点 sitemap"}
        existing = [s.get("path") for s in list_sitemaps(site_url, str(credentials_path), proxies)]
        if feedpath in existing:
            return {"status": "skip", "feedpath": feedpath, "submitted": False,
                    "reason": "sitemap 已在 GSC 提交过"}
        submit_sitemap(feedpath, site_url, str(credentials_path), proxies)
        return {"status": "ok", "feedpath": feedpath, "submitted": True}
    except Exception as e:
        return {"status": "error", "feedpath": locals().get("feedpath"),
                "reason": friendly_error(e)}


def discover_sitemaps(wp_url, proxies=None):
    """探测 WordPress 站点常见的 sitemap 地址，返回第一个可用的完整 URL。

    先直连（自有站点通常直连可达且更快），直连失败再用代理兜底——
    避免「代理没开 → 连自己的站点都探测失败」。
    """
    candidates = ["/sitemap.xml", "/sitemap_index.xml", "/wp-sitemap.xml"]
    base = (wp_url or "").rstrip("/")
    if not base:
        return None
    for path in candidates:
        for px in (None, proxies):
            try:
                r = requests.get(base + path, timeout=15, proxies=px)
            except requests.RequestException:
                continue
            if r.status_code == 200 and "sitemap" in r.text.lower():
                return base + path
    return None


def discover_sitemaps_all(wp_url, proxies=None):
    """列出站点所有可用的 sitemap 地址（P0-9）。

    WP 核心的 wp-sitemap.xml 与插件生成的 sitemap.xml 可能同时存在，
    GSC 只应提交其中一个——所以要先看全，而不是拿到第一个就用。

    返回 [{"path": "/wp-sitemap.xml", "url": "https://..."}, ...]，顺序即探测顺序。
    """
    candidates = ["/sitemap.xml", "/sitemap_index.xml", "/wp-sitemap.xml"]
    base = (wp_url or "").rstrip("/")
    found = []
    if not base:
        return found
    for path in candidates:
        for px in (None, proxies):
            try:
                r = requests.get(base + path, timeout=15, proxies=px)
            except requests.RequestException:
                continue
            if r.status_code == 200 and "sitemap" in r.text.lower():
                found.append({"path": path, "url": base + path})
                break
    return found


def fetch_sitemap_urls(sitemap_url, proxies=None, timeout=30, max_urls=300,
                       _depth=0):
    """抓 sitemap（含 sitemap index）里的 <loc> URL 列表。

    用于 07 的 --from-sitemaps / --expand-sitemaps：体检一次覆盖全站，
    不用手写页面清单（T1）。
    """
    try:
        r = requests.get(sitemap_url, timeout=timeout, proxies=proxies,
                         headers={"User-Agent": "Mozilla/5.0"})
    except requests.RequestException:
        return []
    if r.status_code != 200:
        return []
    xml = r.text or ""
    locs = [m.strip() for m in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml,
                                          flags=re.I)]
    if not locs:
        return []
    if "<sitemapindex" in xml.lower() and _depth < 2:
        out = []
        for sub in locs[:10]:
            out.extend(fetch_sitemap_urls(sub, proxies, timeout, max_urls,
                                           _depth + 1))
    else:
        out = locs
    seen, res = set(), []
    for u in out:
        if u not in seen:
            seen.add(u)
            res.append(u)
        if len(res) >= max_urls:
            break
    return res


def check_urls_status(urls, proxies=None, timeout=15):
    """批量取状态码；返回非 2xx（T2 sitemap 健康检查）。

    用 allow_redirects=False 探测：4xx/5xx 记 kind="error"；3xx 记
    kind="redirect" + location——能发现 sitemap 里的 http→https、
    带/不带 www 等规范跳转残留（allow_redirects=True 会把它们
    静默吃掉，看不出来）。
    """
    bad = []
    ua = {"User-Agent": "Mozilla/5.0"}
    for u in urls:
        status, loc = None, ""
        try:
            r = requests.head(u, timeout=timeout, proxies=proxies,
                              allow_redirects=False, headers=ua)
            status, loc = r.status_code, r.headers.get("Location", "")
        except requests.RequestException:
            pass
        if status in (None, 405, 501):
            # HEAD 不被支持/失败 → 回退 GET（同样不跟随跳转）
            try:
                r = requests.get(u, timeout=timeout, proxies=proxies,
                                 allow_redirects=False, headers=ua)
                status, loc = r.status_code, r.headers.get("Location", "")
            except requests.RequestException as e:
                bad.append({"url": u, "status": None, "kind": "error",
                            "error": str(e)[:120]})
                continue
        if status >= 400:
            bad.append({"url": u, "status": status, "kind": "error"})
        elif 300 <= status < 400:
            bad.append({"url": u, "status": status, "kind": "redirect",
                        "location": (loc or "")[:200]})
    return bad


# ---------- WooCommerce 产品审计（P0-5 / P0-7 / P0-8） ----------

class WCCredentialError(Exception):
    """WooCommerce REST 凭据缺失或无效。"""


def wc_credentials(cfg):
    """从 config.json 取 WC REST 凭据（wc_consumer_key / wc_consumer_secret）。"""
    key = (cfg or {}).get("wc_consumer_key", "").strip()
    sec = (cfg or {}).get("wc_consumer_secret", "").strip()
    if not key or not sec:
        raise WCCredentialError(
            "config.json 缺少 wc_consumer_key / wc_consumer_secret。"
            "在 WooCommerce → 设置 → 高级 → REST API 创建 key 后填入。")
    return key, sec


def wc_request(path, cfg, proxies=None, params=None, method="GET",
               json_body=None, timeout=30):
    """WooCommerce REST API（v3）请求，Basic Auth。"""
    base = (cfg or {}).get("wp_url", "").rstrip("/")
    if not base:
        raise WCCredentialError("config.json 缺少 wp_url")
    key, sec = wc_credentials(cfg)
    creds = base64.b64encode(f"{key}:{sec}".encode()).decode()
    try:
        r = requests.request(
            method, f"{base}/wp-json/wc/v3/{path.lstrip('/')}",
            headers={"Authorization": f"Basic {creds}"},
            params=params, json=json_body, timeout=timeout, proxies=proxies)
    except requests.RequestException as e:
        raise WCCredentialError(f"WC API 请求失败: {e}")
    if r.status_code == 401:
        raise WCCredentialError("WC REST 认证失败（401）：key/secret 不对，或该 key 没有读权限")
    if r.status_code == 404:
        raise WCCredentialError("WC REST 返回 404：WooCommerce 未启用，或 REST API 被关闭/被安全插件拦了")
    r.raise_for_status()
    return r.json()


def wc_list_products(cfg, proxies=None, status="any", per_page=100, max_pages=50):
    """分页拉取产品。status: any / publish / draft / pending / private。"""
    out, page = [], 1
    while page <= max_pages:
        data = wc_request("products", cfg, proxies=proxies,
                          params={"per_page": per_page, "page": page, "status": status})
        if not isinstance(data, list) or not data:
            break
        out.extend(data)
        if len(data) < per_page:
            break
        page += 1
    return out


_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def wc_audit_product(p, brand_allow=None):
    """单个产品的 P0 审计，返回 [{level, item, detail}]（level: fail / warn）。

    只报确定性高的问题：占位符、中文 slug、占位主图判 fail；
    属性未拆分、描述过短、缺 alt 判 warn（需要人工确认）。
    """
    issues = []

    def add(level, item, detail):
        issues.append({"level": level, "item": item, "detail": detail})

    name = p.get("name") or ""
    slug = p.get("slug") or ""
    desc = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", p.get("description") or "")).strip()
    short = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", p.get("short_description") or "")).strip()

    if _CJK_RE.search(slug):
        add("fail", "slug 含中文", f"/product/{slug}/")
    elif slug and re.fullmatch(r"[a-z0-9]{6,}", slug):
        # 名称里找不到任何能对上 slug 的词，或者名称本身就是这串乱码（如 125fdhgdf）
        name_words = re.findall(r"[a-z]+", name.lower())
        if not any(w in slug for w in name_words) or (name or "").lower() == slug.lower():
            add("warn", "slug 疑似随机串", f"/product/{slug}/（与名称无关联）")

    ph = re.findall(r"lorem\s+ipsum|\[link to|\[confirm:|\[todo|占位|待补充",
                    desc + " " + short, flags=re.I)
    if ph:
        add("fail", "描述含占位符", "、".join(sorted({x.strip() for x in ph})[:3]))
    if len(desc) < 200:
        add("warn", "描述过短", f"{len(desc)} 字符（建议 ≥200）")

    imgs = p.get("images") or []
    if not imgs:
        add("warn", "无主图", "产品没有图片")
    for im in imgs[:1]:
        src = im.get("src") or ""
        if any(h in src.lower() for h in ("prod_loading", "placeholder", "loading", "spinner")):
            add("fail", "主图是占位图", src[:160])
        if not (im.get("alt") or "").strip():
            add("warn", "主图缺 alt", src[:120])

    for attr in p.get("attributes") or []:
        aname = (attr.get("name") or "").lower()
        opts = [str(o) for o in (attr.get("options") or [])]
        if aname in ("color", "colour", "颜色"):
            # 单色产品（variable 只有尺寸变体）是正常形态，不算「未拆分」；
            # 只在缺颜色、或单值里塞了复合色（如 "Blue and white"）时提示。
            # 若标题/slug 已明确标注 color-block / two-tone / multi-color，则该复合色
            # 是有意设计而非漏拆，不再告警（以产品名作为人工确认依据）。
            is_designed_multicolor = bool(re.search(
                r"color[\s\-]?block|two[\s\-]?tone|multi[\s\-]?colou?r|拼色|撞色",
                f"{name} {slug}", re.I))
            if not opts:
                add("warn", "颜色属性未拆分", f"{attr.get('name')} = 空")
            elif (not is_designed_multicolor and len(opts) == 1 and
                  re.search(r"\s+(?:and|&)\s+|[,\/\|]", opts[0] or "", re.I)):
                add("warn", "颜色属性未拆分",
                    f"{attr.get('name')} = {opts[0]}（复合色建议拆成多个颜色选项）")
        if aname in ("size", "sizes", "尺码") and len(opts) == 1 and \
                re.search(r"[A-Z]{2,}", opts[0] or ""):
            add("warn", "尺码属性未拆分", f"{attr.get('name')} = {opts[0]}")
        if aname in ("brand", "brands", "品牌"):
            allow = [b.lower() for b in (brand_allow or [])]
            bad = [o for o in opts
                   if o.lower() not in allow and "fitfever" not in o.lower()]
            if bad:
                add("warn", "品牌属性非 fitfever", "、".join(bad[:4]))
    return issues


def wc_audit_products(products, brand_allow=None):
    """批量审计并检测重复 slug。"""
    rows, seen = [], {}
    for p in products:
        slug = p.get("slug") or ""
        if slug:
            seen.setdefault(slug, []).append(p.get("id"))
        rows.append({
            "id": p.get("id"), "name": p.get("name"), "slug": slug,
            "status": p.get("status"), "permalink": p.get("permalink"),
            "issues": wc_audit_product(p, brand_allow=brand_allow),
        })
    duplicates = [{"slug": s, "ids": ids} for s, ids in seen.items() if len(ids) > 1]
    return {
        "products": rows,
        "duplicates": duplicates,
        "summary": {
            "total": len(rows),
            "with_issues": sum(1 for r in rows if r["issues"]),
            "fail": sum(1 for r in rows for i in r["issues"] if i["level"] == "fail"),
            "warn": sum(1 for r in rows for i in r["issues"] if i["level"] == "warn"),
        },
    }


# ---------- 效果数据（Search Analytics） ----------

def get_search_analytics(site_url, credentials_path, proxies=None,
                         days=28, dimensions=None, row_limit=500):
    """拉取 Search Analytics（默认按 page 维度），返回 {url: {clicks, impressions, ctr, position}}。

    注意：只包含「已有一定展示/点击」的 URL；从未展示的 URL 不会出现在结果里。
    """
    site_url = _normalize_site_url(site_url)
    creds, session = _gsc_session(credentials_path, proxies)
    end = date.today()
    start = end - timedelta(days=days - 1)
    resp = _gsc_request_with_retry(
        session, "POST",
        f"{_gsc_api_base(site_url)}/searchAnalytics/query",
        headers={"Authorization": f"Bearer {creds.token}"},
        json={
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
            "dimensions": dimensions or ["page"],
            "rowLimit": row_limit,
        },
    )
    resp.raise_for_status()
    out = {}
    for r in resp.json().get("rows", []):
        keys = r.get("keys") or []
        if not keys:
            continue
        out[keys[0]] = {
            "clicks": r.get("clicks", 0),
            "impressions": r.get("impressions", 0),
            "ctr": r.get("ctr", 0),
            "position": r.get("position", 0),
        }
    return out


def _verdict_label(status):
    """把 GSC indexStatus 转成中文收录标签。

    以 coverageState 为准——verdict=PASS 只表示「可编入索引」，
    不代表已收录（Crawled/Discovered 状态 verdict 同样是 PASS）。
    匹配大小写不敏感（GSC 会返回 "Submitted and indexed" 等写法）。
    """
    v = (status or {}).get("verdict", "")
    cov = (status or {}).get("coverageState", "").lower()
    if "duplicate" in cov:
        return "重复未收录"
    if "not indexed" in cov:
        if "crawled" in cov:
            return "已抓取未收录"
        if "discovered" in cov:
            return "已发现未抓取"
        return "未收录"
    if "indexed" in cov:
        return "已收录"
    if v:
        return str(v)
    return "未知"


# ---------- 更新队列（旧文更新闭环） ----------

def update_queue_path():
    return BASE_DIR / "data" / "update_queue.json"


def load_update_queue():
    """读取旧文更新队列（data/update_queue.json）。"""
    try:
        data = json.loads(update_queue_path().read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def add_to_update_queue(items):
    """把页面加入更新队列（按 url 去重；已在队则合并 reason）。

    items: [{"url": ..., "reason": ...}]；返回 {"added", "total"}。
    用途：⑨ inventory 合并候选 / ⑤+ 备注诊断的下一步动作，统一落到这里。
    """
    queue = load_update_queue()
    by_url = {str(x.get("url")): x for x in queue if x.get("url")}
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    added = 0
    for it in items or []:
        url = str((it or {}).get("url") or "").strip()
        reason = str((it or {}).get("reason") or "").strip()[:200]
        if not url:
            continue
        if url in by_url:
            prev = str(by_url[url].get("reason") or "")
            if reason and reason not in prev:
                by_url[url]["reason"] = (prev + "；" + reason).strip("；")
            by_url[url]["updated"] = now
        else:
            by_url[url] = {"url": url, "reason": reason, "added": now,
                           "updated": now, "done": False}
            added += 1
    out = update_queue_path()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(list(by_url.values()), ensure_ascii=False, indent=2),
                   encoding="utf-8")
    return {"added": added, "total": len(by_url)}


def mark_queue_done(urls):
    """标记队列中若干 URL 已完成（更新后调用）。"""
    targets = set(str(u) for u in (urls or []) if u)
    queue = load_update_queue()
    done = 0
    for x in queue:
        if x.get("url") in targets and not x.get("done"):
            x["done"] = True
            x["done_at"] = datetime.now().strftime("%Y-%m-%d %H:%M")
            done += 1
    out = update_queue_path()
    out.write_text(json.dumps(queue, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"done": done, "total": len(queue)}


def _performance_tip(position, impressions, clicks):
    """效果数据 → (一句话行动提示, 优先级修正值)。

    目的：让⑤+ 回填的效果数据反哺选题决策——SEO 在评分表「历史表现」列直接
    看到「该重写 / 可延展 / 需补深度」的下一步动作；同时把同一信号量化为
    「表现修正」（写入单独列，供优先级公式引用）。修正规则与提示同口径、互斥：
      点击≥30              → +1.0（已验证选题方向）
      展示≥500 且 CTR<1%   → -0.5（高曝光低点击）
      排名>20 且 展示≥500   → -0.5（有展示但排名靠后）
    无有效信号时返回 ("", None)——空修正不改变原评分档位。
    """
    if impressions <= 0:
        return "", None
    ctr = clicks / impressions * 100
    if clicks >= 30:
        return (f"历史表现良好（{impressions}展/{clicks}点，CTR {ctr:.2f}%），可做主题延展",
                1.0)
    if impressions >= 500 and ctr < 1:
        return f"高曝光低点击（CTR {ctr:.2f}%），建议重写标题/meta 或换切入角度", -0.5
    if position > 20 and impressions >= 500:
        return f"有展示但排名靠后（{position}），可补内容深度/内链", -0.5
    return "", None


def backfill_tracking(scored_path, analytics, index_status=None, output_path=None):
    """把效果数据回填到评分表的 Tracking + 历史表现列。

    analytics: {url: {clicks, impressions, ctr, position}}（get_search_analytics 的结果）
    index_status: {url: {verdict, coverageState, lastCrawlTime}}（check_index 的结果，可选）
    「询盘数」列留空，由营销人工填写。
    写入：收录?/排名/展示次数/点击次数/历史表现/表现修正；提示同时追加到备注列。
    结尾调用 _rewrite_score_formulas 恢复被 pandas 全量重写抹掉的公式列
    （加权得分 / 优先级，后者消费「表现修正」）。
    返回 (输出路径, {"updated": n})
    """
    scored_path = Path(scored_path)
    df = pd.read_excel(scored_path)
    if "已发布URL" not in df.columns:
        return scored_path, {"updated": 0, "reason": "评分表缺少「已发布URL」列"}
    # 确保效果列存在（简化评分表可能还没有这些列，缺失时补齐而不是留空）
    # 备注列也统一 object：新表空列会被 pandas 推断成 float64，写中文会 TypeError
    for col in (list(TRACKING_COLS) + list(PERF_COLS) + ["备注"]):
        if col not in df.columns:
            df[col] = None
        df[col] = df[col].astype(object)
    updated = 0
    # 效果数据的 key 可能是不带 www 的清单原文，表内 URL 可能是 www 异体——统一规范化后查
    analytics_c = ({_canon_url(k): v for k, v in analytics.items()}
                    if isinstance(analytics, dict) else {})
    index_c = ({_canon_url(k): v for k, v in index_status.items()}
               if isinstance(index_status, dict) else {})
    for i in range(len(df)):
        url = df.at[i, "已发布URL"]
        if not isinstance(url, str) or not url.strip():
            continue
        url = url.strip()
        cu = _canon_url(url)
        stat = analytics_c.get(cu)
        idx = index_c.get(cu)
        if stat is None and idx is None:
            continue
        tip, delta = "", None
        if idx is not None:
            df.at[i, "收录?"] = _verdict_label(idx)
        if stat is not None:
            pos = round(float(stat.get("position", 0) or 0), 1)
            imp = int(stat.get("impressions", 0) or 0)
            clk = int(stat.get("clicks", 0) or 0)
            df.at[i, "排名"] = pos
            df.at[i, "展示次数"] = imp
            df.at[i, "点击次数"] = clk
            tip, delta = _performance_tip(pos, imp, clk)
            if tip:
                df.at[i, "历史表现"] = tip
                if "备注" in df.columns:
                    prev = df.at[i, "备注"]
                    base = "" if (prev is None or str(prev) == "nan") else str(prev).strip()
                    df.at[i, "备注"] = f"{base}；{tip}" if base else tip
            if delta is not None:
                df.at[i, "表现修正"] = delta
        updated += 1
    out = Path(output_path) if output_path else scored_path
    df.to_excel(out, index=False)
    _rewrite_score_formulas(out)
    return out, {"updated": updated}


# ---------- 索引请求（Indexing API） ----------

def request_indexing(url, credentials_path, proxies=None, notify_type="URL_UPDATED"):
    """调用 Indexing API 通知 Google 指定 URL 的状态变化。

    notify_type 支持两种：
    - URL_UPDATED：请求收录/更新（默认，保持原有行为）；
    - URL_DELETED：通知该 URL 已从站点删除，用于加速索引移除
      （适用于页面已下线、需从 Google 索引清掉的场景）。

    需要凭据含 https://www.googleapis.com/auth/indexing scope；
    若凭据无此权限，给出可操作的提示。
    """
    if notify_type not in ("URL_UPDATED", "URL_DELETED"):
        raise ValueError(f"不支持的 notify_type：{notify_type}（仅支持 URL_UPDATED / URL_DELETED）")
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    cred_file = Path(credentials_path)
    if not cred_file.is_absolute():
        cred_file = BASE_DIR / cred_file
    scopes = [
        "https://www.googleapis.com/auth/indexing",
        "https://www.googleapis.com/auth/webmasters.readonly",
    ]
    # 优先 OAuth（个人账号）；没有可用 token 再走服务账号
    creds = _oauth_credentials(scopes, proxies)
    if creds is None:
        try:
            creds = service_account.Credentials.from_service_account_file(
                str(cred_file), scopes=scopes
            )
            if not creds.valid:
                refresh = requests.Session()
                if proxies:
                    refresh.proxies.update(proxies)
                creds.refresh(Request(session=refresh))
        except Exception as e:
            raise RuntimeError(
                f"凭据无 Indexing API 权限：{e}。请到 GCP 控制台启用 Indexing API，"
                "并在 GSC 属性的「设置 → 用户和权限」里把对应账号加为「用户」。"
            )
    session = requests.Session()
    if proxies:
        session.proxies.update(proxies)
    resp = session.post(
        "https://indexing.googleapis.com/v3/urlNotifications:publish",
        headers={"Authorization": f"Bearer {creds.token}", "Content-Type": "application/json"},
        json={"url": url, "type": notify_type},
        timeout=30,
    )
    if resp.status_code == 403:
        raise RuntimeError(
            "Indexing API 返回 403：当前凭据权限不足。需要两步：\n"
            "1. GCP 控制台启用 Indexing API"
            "（https://console.cloud.google.com/apis/library/indexing.googleapis.com）；\n"
            "2. GSC 该属性的「设置 → 用户和权限」里把对应账号（服务账号 / OAuth 账户）"
            "加为 Owner 或 Full user（Readonly 不够，Indexing API 只接受完全权限）。"
        )
    resp.raise_for_status()
    try:
        return resp.json()
    except Exception:
        return {"ok": True}


# ---------- 配置连通性测试 ----------
# 供「⚙ 配置」页每项配置的「测试连接」按钮调用：用当前表单值（或已保存值）
# 发一次最小请求，验证该项配置是否真的可用。统一返回 {"ok": bool, "message": str, ...}。

def test_serp(provider, api_key, query="test", num=1):
    """发一次最小搜索请求，验证 SERP 数据源连通性与 Key 有效性。

    注意：这是一次真实调用，会消耗 1 次搜索额度（SerpBase 失败不扣费）。
    """
    provider = (provider or DEFAULT_SERP_PROVIDER).lower()
    if provider not in SERP_PROVIDERS:
        return {"ok": False, "error": f"未知的数据源: {provider}"}
    if not api_key:
        return {"ok": False, "error": "缺少 API Key，请先填写"}
    try:
        data = serp_search(query, api_key, provider=provider, num=num)
    except requests.RequestException as e:
        return {"ok": False, "error": f"连接失败: {e}"}
    except Exception as e:
        return {"ok": False, "error": str(e)}
    organic = len(data.get("organic") or [])
    paa = len(data.get("peopleAlsoAsk") or [])
    return {
        "ok": True,
        "provider": provider,
        "name": SERP_PROVIDERS[provider],
        "organic": organic,
        "paa": paa,
        "message": f"连接成功，返回 {organic} 条自然结果、{paa} 条 PAA",
    }


def test_wordpress(wp_url, wp_user, wp_app_password):
    """验证 WordPress 站点可达且应用密码有效（只读请求，不发布任何内容）。"""
    if not wp_url or not wp_user or not wp_app_password:
        return {"ok": False, "error": "请先填写站点 URL、用户名与应用密码"}
    base = wp_url.rstrip("/")
    try:
        r = requests.get(f"{base}/wp-json", timeout=15)
    except requests.RequestException as e:
        return {"ok": False, "error": f"无法连接站点: {e}"}
    if r.status_code != 200:
        return {"ok": False, "error": f"站点返回 HTTP {r.status_code}"}
    creds = base64.b64encode(f"{wp_user}:{wp_app_password}".encode()).decode()
    try:
        r2 = requests.get(
            f"{base}/wp-json/wp/v2/posts?per_page=1",
            headers={"Authorization": f"Basic {creds}"},
            timeout=15,
        )
    except requests.RequestException as e:
        return {"ok": False, "error": f"接口请求失败: {e}"}
    if r2.status_code == 401:
        return {"ok": False, "error": "认证失败：用户名或应用密码不正确"}
    if r2.status_code != 200:
        return {"ok": False, "error": f"接口返回 HTTP {r2.status_code}: {r2.text[:200]}"}
    return {"ok": True, "url": base, "message": "站点可达，凭据有效"}


def test_gsc(site_url, credentials_path, proxies=None):
    """验证 Search Console 凭据文件有效且能访问 API。"""
    site_url = _normalize_site_url(site_url)
    has_oauth = _oauth_token_exists()
    if not credentials_path and not has_oauth:
        return {"ok": False, "error": "未填写凭据文件路径，也没有 OAuth token"}
    cred_file = (
        Path(credentials_path) if credentials_path
        else BASE_DIR / "gsc_credentials.json"
    )
    if not cred_file.is_absolute():
        cred_file = BASE_DIR / cred_file
    if not cred_file.exists() and not has_oauth:
        return {"ok": False, "error": f"找不到凭据文件: {cred_file}"}
    if not site_url:
        return {"ok": False, "error": "未填写站点 URL"}
    try:
        creds, session = _gsc_session(str(cred_file), proxies)
        resp = session.get(
            "https://searchconsole.googleapis.com/webmasters/v3/sites",
            headers={"Authorization": f"Bearer {creds.token}"},
            timeout=30,
        )
        resp.raise_for_status()
        site_list = [s.get("siteUrl") for s in resp.json().get("siteEntry", [])]
    except Exception as e:
        return {"ok": False, "error": str(e)}
    matched = site_url in site_list
    if matched:
        msg = "凭据有效，已匹配所填站点"
    elif site_list:
        msg = f"凭据有效，但账号下未找到所填站点（共 {len(site_list)} 个站点）"
    else:
        try:
            email = json.loads(cred_file.read_text(encoding="utf-8")).get("client_email", "")
        except Exception:
            email = ""
        hint = f"，请到 GSC 属性设置里把 {email} 加为「用户」" if email else ""
        msg = f"凭据有效，但账号下暂无已授权站点{hint}"
    return {"ok": True, "message": msg, "matched": matched, "sites": site_list}


def test_psi(api_key, url="https://example.com", strategy="mobile", proxies=None):
    """发一次最小 PSI 请求，验证 Google API Key 有效且已启用 PageSpeed Insights API。

    探测目标用轻量页面 example.com（Lighthouse 跑得快，不针对用户站点）；
    每次调用消耗 1 次 PSI 配额。
    """
    if not api_key:
        return {"ok": False, "error": "请先填写 Google API Key"}
    try:
        resp = requests.get(
            PSI_API,
            params={"url": url, "key": api_key, "strategy": strategy},
            timeout=60,
            proxies=proxies,
        )
        try:
            body = resp.json()
        except Exception:
            body = {}
        err = body.get("error") or {}
        msg = err.get("message") or ""
        if resp.status_code == 200:
            return {"ok": True, "message": "Key 有效，PageSpeed Insights API 已启用"}
        if resp.status_code == 403 and ("has not been used" in msg or "API_NOT_ENABLED" in msg):
            return {"ok": False, "error": (
                "该项目未启用 PageSpeed Insights API：请到 Google Cloud Console → "
                "API 和服务 → 库，搜索并启用 PageSpeed Insights API（刚启用需等几分钟生效）"
            )}
        if resp.status_code in (400, 401):
            return {"ok": False, "error": f"API Key 无效（HTTP {resp.status_code}: {msg[:150]}）"}
        if resp.status_code == 429 or "quota" in msg.lower():
            return {"ok": False, "error": "PSI 配额已用尽或请求过于频繁，请稍后再试"}
        return {"ok": False, "error": f"HTTP {resp.status_code}: {(msg or resp.text)[:200]}"}
    except requests.RequestException as e:
        return {"ok": False, "error": friendly_error(e)}


# ---------- 渠道投放：UTM + 台账（F3/F4 的无阻塞部分） ----------
# 归因的前提是「每条外链都能被认出是谁带的量」。GA4 还没装（站点无任何分析代码），
# 但 UTM 这一层完全在我们手里：先把链接规范起来，装好 GA4 当天就有数据可归。
#
# 关键纪律：**站内自然搜索链接不许标 UTM**。给 Google 自然流量加 utm_source
# 会把 GA4 里的 Organic Search 劈成两半（一半变成 Referral），等于自毁数据。
PLACEMENT_CHANNELS = {
    "facebook-group": {
        "name": "Facebook 群组", "utm_source": "facebook", "utm_medium": "group",
        "channel": "facebook",
        "note": "群组帖正文不放链接，链接放首条评论——但评论里那条链接也要带 UTM。",
    },
    "facebook-page": {
        "name": "Facebook 主页", "utm_source": "facebook", "utm_medium": "page",
        "channel": "facebook-page",
        "note": "主页帖可带 1 条链接，直接用带 UTM 的版本。",
    },
    "reddit": {
        "name": "Reddit", "utm_source": "reddit", "utm_medium": "social",
        "channel": "reddit",
        "note": "除非被问到否则不贴链接；贴的时候用带 UTM 的版本。",
    },
    "quora": {
        "name": "Quora", "utm_source": "quora", "utm_medium": "social",
        "channel": "quora",
        "note": "最多 1 条链接，且必须直接回答问题。",
    },
    "google": {
        "name": "Google 博客（自然搜索）", "utm_source": None, "utm_medium": None,
        "channel": "google",
        "note": "自然搜索不标 UTM：标了会把 Organic Search 拆成 Referral，数据反而失真。",
    },
}

PLACEMENT_PATH = BASE_DIR / "data" / "placements.xlsx"
PLACEMENT_COLS = [
    "日期", "渠道", "内容标题", "目标URL", "带UTM链接", "campaign",
    "content", "帖子URL", "状态", "备注",
]
PLACEMENT_STATUS = ["草稿", "待发", "已发", "失效"]


def utm_slug(text, max_len=60):
    """把中文/英文标题压成 UTM 可用的 slug（小写、连字符、去重连字符）。"""
    s = str(text or "").strip().lower()
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "-", s)
    return s.strip("-")[:max_len]


def build_utm_url(base_url, channel, campaign, content=None):
    """给投放链接打 UTM。返回 (tagged_url, note)。

    重复打标不会叠加：已有的 utm_* 会被移除后重建。
    非社交渠道（google 自然搜索）原样返回并给出说明。
    """
    from urllib.parse import parse_qsl, urlsplit, urlunsplit, urlencode

    spec = PLACEMENT_CHANNELS.get((channel or "").strip().lower())
    if spec is None:
        raise ValueError(
            f"未知渠道「{channel}」，可选：" + " / ".join(PLACEMENT_CHANNELS)
        )
    if not spec["utm_source"]:
        return base_url, spec["note"]

    url = str(base_url or "").strip()
    if not url:
        raise ValueError("目标 URL 不能为空")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise ValueError("目标 URL 必须是 http/https 完整地址")

    q = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
         if not k.lower().startswith("utm_")]
    q += [("utm_source", spec["utm_source"]), ("utm_medium", spec["utm_medium"])]
    slug = utm_slug(campaign)
    if not slug:
        raise ValueError("campaign 不能为空（它会成为 utm_campaign，用来区分一次投放）")
    q.append(("utm_campaign", slug))
    if content:
        q.append(("utm_content", utm_slug(content)))
    tagged = urlunsplit((parts.scheme, parts.netloc, parts.path,
                         urlencode(q, doseq=True), parts.fragment))
    return tagged, spec["note"]


def _ensure_placement_sheet(path=None):
    from openpyxl import Workbook

    path = Path(path or PLACEMENT_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return path
    wb = Workbook()
    ws = wb.active
    ws.title = "投放台账"
    ws.append(PLACEMENT_COLS)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="2F5597")
        cell.alignment = Alignment(vertical="center")
    widths = [12, 16, 46, 44, 52, 22, 18, 44, 10, 30]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"

    ch_names = [v["name"] for v in PLACEMENT_CHANNELS.values()]
    dv_ch = DataValidation(type="list", formula1='"' + ",".join(ch_names) + '"',
                           allow_blank=True)
    dv_ch.error = "只能选自台账支持的渠道：" + " / ".join(ch_names)
    ws.add_data_validation(dv_ch)
    dv_ch.add("B2:B1000")

    dv_st = DataValidation(type="list", formula1='"' + ",".join(PLACEMENT_STATUS) + '"',
                           allow_blank=True)
    dv_st.error = "状态只能选：" + " / ".join(PLACEMENT_STATUS)
    ws.add_data_validation(dv_st)
    dv_st.add("I2:I1000")
    wb.save(path)
    return path


def add_placement(topic, target_url, channel, campaign, content=None,
                  post_url="", status="草稿", note="", path=None):
    """往台账追加一行（UTM 链接自动生成并留档）。返回 (path, tagged_url, note)。"""
    spec = PLACEMENT_CHANNELS.get((channel or "").strip().lower())
    if spec is None:
        raise ValueError(f"未知渠道「{channel}」")
    if str(target_url or "").strip():
        tagged, umt_note = build_utm_url(target_url, channel, campaign, content)
    else:
        # 主页帖/群组帖可能只在正文或首条评论里放链接，登记时允许先空着
        tagged, umt_note = "", "未填目标 URL，链接列留空；补链接后用同一 campaign 重跑即可"
    path = _ensure_placement_sheet(path)
    wb = load_workbook(path)
    ws = wb.active
    ws.append([
        date.today().isoformat(), spec["name"], topic or "", target_url or "",
        tagged, utm_slug(campaign), utm_slug(content) if content else "",
        post_url or "", status if status in PLACEMENT_STATUS else "草稿", note or "",
    ])
    wb.save(path)
    return path, tagged, umt_note


def load_placements(path=None):
    """读台账，返回 [dict]（空表返回 []）。"""
    path = Path(path or PLACEMENT_PATH)
    if not path.exists():
        return []
    wb = load_workbook(path, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        return []
    header = [str(c) if c is not None else "" for c in rows[0]]
    out = []
    for r in rows[1:]:
        if not any(v not in (None, "") for v in r):
            continue
        out.append({h: ("" if v is None else v) for h, v in zip(header, r)})
    return out


def publish_verdict(text, channel=DEFAULT_CHANNEL, keyword=None, paa_list=None,
                    product_name="fitfeverwear"):
    """发布前判定（F3 干跑）：能不能发、卡在哪。

    与 ⑥ 核查清单同一套规则，只多做一件事——把「不许发」的条件挑出来：
    任一 fail、或还有 [confirm: ...] 占位，就不许发。
    六成内容风险是人判断的，所以这里只拦确定性错误，其余给警告。
    """
    chk = build_checklist(text, keyword=keyword, paa_list=paa_list,
                          product_name=product_name, channel=channel)
    blockers = [f"{c['item']}：{c['detail']}"
                for c in chk["checks"] if c["status"] == "fail"]
    pending = PENDING_RE.findall(text or "")
    if pending:
        blockers.append(
            f"{len(pending)} 处 [confirm: ...] 未处理：" +
            "；".join(p.strip() for p in pending[:3])
        )
    warnings = [f"{c['item']}：{c['detail']}"
                for c in chk["checks"] if c["status"] == "warn"]
    return {
        "ready": not blockers,
        "blockers": blockers,
        "warnings": warnings,
        "checks": chk["checks"],
        "summary": chk["summary"],
        "word_count": chk["word_count"],
        "channel": chk["channel"],
        "channel_name": chk["channel_name"],
    }


# ---------- GSC 页面漏斗 ----------

FUNNEL_DIAGNOSIS = [
    # (条件, 诊断) 按顺序命中第一条；只说下一步该改什么，不堆术语
    (lambda i, c, ctr, pos: i >= 100 and c == 0, "有曝光没点击 → 先改标题与 meta description"),
    (lambda i, c, ctr, pos: i >= 200 and ctr < 0.01, "CTR <1% → 摘要没说服力，或标题与查询意图不匹配"),
    (lambda i, c, ctr, pos: pos > 20 and i > 0, "平均排名 >20 → 内容深度/内链不足，先补已收录页"),
    (lambda i, c, ctr, pos: c > 0 and pos <= 10, "表现正常 → 保持更新，考虑加内链放大"),
    (lambda i, c, ctr, pos: c == 0 and i == 0, "无数据 → 未收录或没有展示"),
]


def gsc_impression_totals(site_url, credentials_path, proxies=None, days=180):
    """属性在窗口内的总曝光/点击（不带维度）。

    用途：GSC 的 searchAnalytics 只返回**有展示**的行，空结果有两种解释——
    代码/凭据错了，或者站点压根还没拿到任何展示。多问一次总量就能区分，
    否则「漏斗没数据」会被误当成 bug 去查。
    """
    site_url = _normalize_site_url(site_url)
    creds, session = _gsc_session(credentials_path, proxies)
    end = date.today()
    start = end - timedelta(days=days - 1)
    resp = session.post(
        f"{_gsc_api_base(site_url)}/searchAnalytics/query",
        headers={"Authorization": f"Bearer {creds.token}"},
        json={"startDate": start.isoformat(), "endDate": end.isoformat(),
              "dimensions": [], "rowLimit": 10},
        timeout=30,
    )
    resp.raise_for_status()
    rows = resp.json().get("rows") or []
    if not rows:
        return {"clicks": 0, "impressions": 0, "days": days}
    r = rows[0]
    return {"clicks": r.get("clicks", 0),
            "impressions": r.get("impressions", 0), "days": days}


def get_page_funnel(site_url, credentials_path, proxies=None, days=28,
                    row_limit=1000):
    """页面级漏斗：每个页面的曝光/点击/CTR/排名 + 带来的 Top 查询。

    比 get_search_analytics 多拉一次 page+query 维度，用来回答「这个页面靠什么词进流量」。
    """
    site_url = _normalize_site_url(site_url)
    page_rows = get_search_analytics(site_url, credentials_path, proxies,
                                     days=days, dimensions=["page"],
                                     row_limit=row_limit)
    creds, session = _gsc_session(credentials_path, proxies)
    end = date.today()
    start = end - timedelta(days=days - 1)
    resp = session.post(
        f"{_gsc_api_base(site_url)}/searchAnalytics/query",
        headers={"Authorization": f"Bearer {creds.token}"},
        json={
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
            "dimensions": ["page", "query"],
            "rowLimit": row_limit,
        },
        timeout=30,
    )
    resp.raise_for_status()
    queries = {}
    for r in resp.json().get("rows", []):
        keys = r.get("keys") or []
        if len(keys) < 2:
            continue
        queries.setdefault(keys[0], []).append({
            "query": keys[1],
            "clicks": r.get("clicks", 0),
            "impressions": r.get("impressions", 0),
            "position": r.get("position", 0),
        })

    out = []
    for url, m in page_rows.items():
        i = int(m.get("impressions", 0) or 0)
        c = int(m.get("clicks", 0) or 0)
        ctr = float(m.get("ctr", 0) or 0)
        pos = float(m.get("position", 0) or 0)
        diag = next((d for cond, d in FUNNEL_DIAGNOSIS if cond(i, c, ctr, pos)), "")
        top = sorted(queries.get(url, []),
                     key=lambda q: (-q["impressions"], -q["clicks"]))[:5]
        out.append({
            "url": url, "clicks": c, "impressions": i,
            "ctr": round(ctr * 100, 2), "position": round(pos, 1),
            "diagnosis": diag,
            "top_queries": [q["query"] for q in top],
        })
    out.sort(key=lambda r: (-r["clicks"], -r["impressions"]))
    return out


def save_page_funnel(rows, output_path=None, days=28):
    """把页面漏斗写成 xlsx（人工看的一张表，别只留在控制台）。"""
    from openpyxl import Workbook

    output_path = Path(output_path or (BASE_DIR / "data" / "gsc_page_funnel.xlsx"))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "页面漏斗"
    head = ["页面", "点击", "曝光", "CTR%", "平均排名", "判断", "Top 查询"]
    ws.append(head)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="2F5597")
    for r in rows:
        ws.append([r["url"], r["clicks"], r["impressions"], r["ctr"],
                   r["position"], r["diagnosis"], " | ".join(r["top_queries"])])
    widths = [62, 8, 8, 8, 10, 40, 70]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    ws.append([])
    ws.append([f"窗口：最近 {days} 天 · 数据源：GSC Search Analytics · "
               f"生成时间：{date.today().isoformat()}"])
    wb.save(output_path)
    return output_path


# ---------- 待接入项（站点顶部横幅） ----------
#
# F3/F4 还剩三个外部输入没到位。这些不是代码问题，但使用者打开工具就该
# 一眼看到「现在能做什么、卡在哪、怎么解」，而不是靠口头交代。
# 状态四档，别混用：
#   ready   —— 已就绪，功能可用
#   missing —— 缺配置 / 站点缺东西，有明确做法
#   pending —— 需要人定口径，没有技术接入动作
#   unknown —— 实测失败，不许假装知道

# 只认「真正会加载脚本」的特征。不要写成 googletagmanager\.com —— 很多 WordPress 主题/插件
# 会输出 <link rel='dns-prefetch' href='//www.googletagmanager.com'>（预取提示，
# 不代表装了任何统计），只匹配域名会把预取当成 GTM。G- 开头的测量 ID 要区分大小写，
# 否则会命中 grid 类名里的 g-content / g-taxable。
ANALYTICS_TAG_RES = [
    re.compile(r"googletagmanager\.com/(?:gtm\.js|gtag/js)"),
    re.compile(r"google-analytics\.com/(?:analytics\.js|ga\.js)"),
    re.compile(r"\bgtag\s*\(\s*['\"]config"),
    re.compile(r"\bG-[A-Z0-9]{6,12}\b"),   # GA4 测量 ID（区分大小写）
    re.compile(r"\bUA-\d{4,}-\d+\b"),      # 老 Universal Analytics
    re.compile(r"\b_gaq\.push\b"),
]
ANALYTICS_HINT_RE = re.compile(
    r"(dns-prefetch|preconnect)[^>]*googletagmanager\.com|(dns-prefetch|preconnect)[^>]*google-analytics\.com",
    re.I,
)
FT_SITE_URL = "https://fitfeverwear.com"

_ANALYTICS_CACHE = {"at": 0.0, "value": None}
_ANALYTICS_TTL = 1800  # 30 分钟，够用又不至于每次开页都去打站点


def probe_analytics_tag(site_url=FT_SITE_URL, timeout=8, use_cache=True):
    """实测首页 HTML 里有没有统计标签（GA4 / GTM / 老 UA）。

    为什么要实测而不是查配置：标签装在 WordPress 里，config.json 写个 GA4 ID
    不代表站点真装了；反过来装了也不一定填了 ID。
    判定只认加载器（gtm.js / gtag/js / analytics.js / 测量 ID），
    预取提示（dns-prefetch）不算——这个坑 2026-11-14 真实踩过。
    """
    now = time.time()
    if use_cache and _ANALYTICS_CACHE["value"] and now - _ANALYTICS_CACHE["at"] < _ANALYTICS_TTL:
        return _ANALYTICS_CACHE["value"]
    checked = time.strftime("%Y-%m-%d %H:%M")
    result = {"has_tag": None, "hits": [], "has_prefetch_hint": False,
              "checked_at": checked, "url": site_url,
              "status_code": None, "evidence": ""}
    try:
        resp = requests.get(
            site_url, timeout=timeout,
            headers={"User-Agent": "Mozilla/5.0 (compatible; fitfeverwear-seo-tool)"},
        )
        html = resp.text or ""
    except Exception as e:
        result["evidence"] = f"站点打不开，没能实测（{type(e).__name__}）"
    else:
        hits = sorted({m.group(0) for rx in ANALYTICS_TAG_RES for m in rx.finditer(html)})
        has_hint = bool(ANALYTICS_HINT_RE.search(html))
        result["has_tag"] = bool(hits)
        result["hits"] = hits
        result["has_prefetch_hint"] = has_hint
        result["status_code"] = resp.status_code
        if hits:
            result["evidence"] = f"首页 HTML 命中 {', '.join(hits)}"
        elif has_hint:
            # 这个情况必须说清楚，否则一 grep 域名就以为装好了
            result["evidence"] = (
                "首页 HTML 只有 dns-prefetch 指向 googletagmanager.com，没有加载器脚本——"
                f"预取提示不等于装了统计（HTTP {resp.status_code}）"
            )
        else:
            result["evidence"] = (
                "首页 HTML 里没有 gtag / GTM / UA 加载器，也没有测量 ID"
                f"（HTTP {resp.status_code}，{len(html)} 字节）"
            )
    if use_cache:
        _ANALYTICS_CACHE.update({"at": now, "value": result})
    return result


def _load_setup_decisions():
    """读 data/setup_decisions.json：需求方对三项待接入的决策登记。

    结构：{"analytics": "deferred", "inquiry": "accepted", "note": "..."}
    deferred＝已决策暂缓（不阻塞）；accepted＝维持现状（不阻塞）。
    文件不存在/未登记的项按原逻辑走（GA4 无标签仍报 missing，询盘仍 pending）。
    """
    path = BASE_DIR / "data" / "setup_decisions.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def setup_status(cfg=None, site_url=FT_SITE_URL, use_cache=True):
    """三项待接入的真实状态，给站点顶部横幅用。

    只报告能验证的事：配置键有没有、站点 HTML 里有没有标签。
    口径那项没法自动验证，就老实标 pending，附三个可选做法。
    """
    cfg = cfg or {}
    items = []

    # 1. Facebook 主页自动发帖
    page_id = str(cfg.get("fb_page_id") or "").strip()
    token = str(cfg.get("fb_page_token") or "").strip()
    fb_ready = bool(page_id and token)
    missing_keys = [k for k, v in (("fb_page_id", page_id), ("fb_page_token", token)) if not v]
    items.append({
        "key": "facebook",
        "title": "Facebook 主页自动发帖",
        "state": "ready" if fb_ready else "missing",
        "state_text": "已就绪" if fb_ready else "缺配置",
        "blocker": "配置已齐全" if fb_ready else f"config.json 里缺 {' / '.join(missing_keys)}",
        "impact": ("可一键发到主页（稿件仍需人工确认）" if fb_ready
                   else "发帖脚本只能干跑：能判断「这条能不能发」，但发不出去；群组帖本来也只能手动发"),
        "how": [
            "Meta 开发者后台建应用 → 申请 pages_manage_posts 权限（要过审核）",
            "换长期 Page Access Token，连同主页 ID 填进 ⚙ 配置页",
            "群组帖无法自动化：Meta Groups API 已不对第三方开放，链接用 ⑧ 生成后贴首条评论",
        ],
        "evidence": "读取 config.json 两个键，" + ("都已填写" if fb_ready else "有空白"),
    })

    # 2. 站点统计（GA4）
    decisions = _load_setup_decisions()
    probe = probe_analytics_tag(site_url=site_url, use_cache=use_cache)
    has_tag = probe.get("has_tag")
    if decisions.get("analytics") in ("deferred", "accepted"):
        ga_state, ga_text = "deferred", "已决策暂缓"
        ga_blocker = f"已登记决策：{decisions.get('note') or 'GA4 暂不做'}"
        ga_impact = "现有流程不受影响（从未接线），仅缺转化归因层；将来重启 FB 投放前再补"
    elif has_tag is True:
        ga_state, ga_text = "ready", "已就绪"
        ga_blocker = "站点已有统计标签"
        ga_impact = "UTM 带来的流量可以归因；要自动拉数还需 GA4 属性 ID + 服务账号权限"
    elif has_tag is False:
        ga_state, ga_text = "missing", "缺配置"
        ga_blocker = "站点上没有任何统计标签（GA4 / GTM / UA 全无）"
        ga_impact = "UTM 能生成、能登记，但点进来的人没有统计可记——F4 归因拿不到数据"
    else:
        ga_state, ga_text = "unknown", "未能实测"
        ga_blocker = "站点打不开，这次没测成"
        ga_impact = "统计标签有无暂时未知，别当成「已经没问题」"
    items.append({
        "key": "analytics",
        "title": "站点统计（GA4）",
        "state": ga_state,
        "state_text": ga_text,
        "blocker": ga_blocker,
        "impact": ga_impact,
        "how": [
            "GA4 后台建媒体资源 → 拿 G-XXXXXXX → 用 gtag 或 GTM 装到 WordPress 头部",
            "要自动拉数还要：属性 ID + 服务账号（Google Analytics Data API）",
            "装好后本横幅会自动转绿（实测首页 HTML，不看配置怎么写）",
        ],
        "evidence": f"{probe.get('evidence', '')}（实测时间 {probe.get('checked_at', '—')}）",
    })

    # 3. 询盘口径
    inq_decision = decisions.get("inquiry")
    if inq_decision in ("deferred", "accepted"):
        inq_state, inq_text = "deferred", "维持现状"
        inq_blocker = (
            f"需求方已决定：{decisions.get('note') or '询盘口径暂缓'}"
            if inq_decision == "deferred"
            else "需求方已决定：口径与投放关联不调整（维持现状）"
        )
        inq_impact = "「投放 → 询盘」自动闭环暂缺，UTM 与询盘靠人工台账对应；属已知缺口而非缺陷"
    else:
        inq_state, inq_text = "pending", "待定口径"
        inq_blocker = "还没定「什么算一条询盘」"
        inq_impact = "「投放 → 询盘」闭环最后一段接不上：知道来了多少人，不知道哪些人真的询了价"
    items.append({
        "key": "inquiry",
        "title": "「询盘」判定口径",
        "state": inq_state,
        "state_text": inq_text,
        "blocker": inq_blocker,
        "impact": inq_impact,
        "how": [
            "表单提交：CF7 目前没装 entries 存储，提交不落库，要装插件或接 webhook",
            "邮件主题词：按主题前缀（如 Inquiry-）归集，需要邮箱 IMAP 权限",
            "人工标记：投放台账里自己数——最省事，但只能事后补",
        ],
        "evidence": "Contact Form 7 在用、无 entries 存储插件；询盘目前只存在于邮箱",
    })

    counts = {"ready": 0, "missing": 0, "pending": 0, "unknown": 0, "deferred": 0}
    for it in items:
        counts[it["state"]] = counts.get(it["state"], 0) + 1
    return {
        "items": items,
        "counts": counts,
        "blockers": counts["missing"] + counts["pending"] + counts["unknown"],
        "deferred": counts["deferred"],
        "checked_at": time.strftime("%Y-%m-%d %H:%M"),
    }


# ---------------------------------------------------------------------------
# License 准入（总后台 §9.3 / §2.6）
# ---------------------------------------------------------------------------

class LicenseRequired(Exception):
    """cloud 模式下无有效许可：未激活 / 已过期且超宽限 / 套餐低于所需。

    仅在 license_mode=cloud 时可能抛出；off（默认）永不触发。
    """

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def ensure_license(plan_required=None, *, cfg=None, warn_only=False):
    """任务入口 guard（§9.3）：不动任何业务函数契约，只在任务入口包一层。

    - ``license_mode=off``（默认）直接放行，零感知、零联网；
    - ``cloud`` 在线校验，失败按本地缓存裁决宽限；
    - 无有效许可时抛 ``LicenseRequired``（``warn_only=True`` 则只返回状态）。
    """
    import telemetry

    if telemetry.get_license_mode(cfg) != "cloud":
        return telemetry.LicenseStatus(mode="off", allowed=True, reason="local-only 放行")
    status = telemetry.refresh(cfg=cfg)
    if not status.allowed and not warn_only:
        raise LicenseRequired(status.reason or "许可无效", status)
    return status
