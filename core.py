"""fitfeverwear SEO 工具 - 核心逻辑
供 CLI 脚本（scripts/）和桌面/Web 应用（app.py）共用。
"""
import base64
import json
import re
import time
from pathlib import Path

import pandas as pd
import requests
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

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
BASE_DIR = Path(__file__).resolve().parent
SKILL_PATH = BASE_DIR / "templates" / "fitfeverwear-seo-content-SKILL.md"

SCORE_COLS = [
    ("受众相关", 0.20),
    ("痛点强度", 0.20),
    ("商业距离", 0.20),
    ("能力匹配", 0.15),
    ("SEO/GEO潜力", 0.10),
    ("证据强度", 0.10),
    ("差异化", 0.05),
]

# Step 6 回 Tracking：发布后 7 天 / 14 天回填，用于把结果反馈回选题评分
TRACKING_COLS = ["已发布URL", "收录?", "排名", "展示次数", "点击次数", "询盘数"]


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
        "key": "deepseek_api_key",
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
# 一条检索式 = 一次 Serper 调用。别默认全量跑，standard 5 条、deep 9 条。
DORK_MODES = {
    "plain": "基础（仅原词，1 次调用）",
    "standard": "标准（标题 + URL + Reddit/Quora，5 次调用）",
    "deep": "深度（+ 提问/购买/对比 + 竞品，9 次调用）",
}


def build_dork_queries(seed, mode="standard", competitor=None):
    """把一个种子关键词展开成一组 Google 检索式（dorks）。

    mode:
      plain    —— 只用原始关键词（等价于从前的行为）
      standard —— 标题含词 / URL 含词 / Reddit / Quora 真实讨论
      deep     —— standard + how to / best / vs + related:竞品（需 competitor）
    返回按出现顺序去重的字符串列表。
    """
    seed = (seed or "").strip().strip('"')
    if not seed:
        return []

    standard = [
        f'intitle:"{seed}"',
        f'inurl:"{seed}"',
        f'"{seed}" site:reddit.com',
        f'"{seed}" site:quora.com',
    ]
    deep = [
        f'"how to {seed}"',
        f'"best {seed}"',
        f'"{seed} vs"',
    ]
    if competitor:
        deep.append(f"related:{(competitor or '').strip()}")

    if mode == "plain":
        queries = [seed]
    elif mode == "deep":
        queries = [seed] + standard + deep
    else:
        queries = [seed] + standard

    seen, out = set(), []
    for item in queries:
        item = item.strip()
        if item and item.lower() not in seen:
            seen.add(item.lower())
            out.append(item)
    return out


def describe_query(query):
    """给一条检索式标一个中文「通道」名，便于看出数据来自哪条检索式。"""
    s = (query or "").strip()
    if s.startswith("related:"):
        return "竞品发现"
    if s.startswith("intitle:"):
        return "标题含词"
    if s.startswith("inurl:"):
        return "URL 含词"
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
    """批量采集 SERP，返回 DataFrame（含 channel 列标明检索式通道）"""
    rows = []
    for q in queries:
        data = serp_search(q, api_key, gl=gl, hl=hl, provider=provider)
        for r in data.get("organic", []):
            rows.append({
                "query": q,
                "channel": describe_query(q),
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
    """从 SERP 原始数据提取候选选题"""
    topics = []
    for _, r in df[df["type"] == "PAA"].iterrows():
        topics.append({
            "topic": r["title"],
            "source": f"PAA: {r['query']}",
            "source_url": r["url"],
        })
    for _, r in df[df["type"] == "organic"].iterrows():
        topics.append({
            "topic": r["title"],
            "source": f"竞品: {r['query']}",
            "source_url": r["url"],
        })
    return pd.DataFrame(topics).drop_duplicates(subset=["topic"]).reset_index(drop=True)


def score_topics(input_path, output_path):
    """生成带公式的选题评分表"""
    df = pd.read_excel(input_path)
    topics = extract_topics(df)

    start_col = len(topics.columns)  # 在现有列之后追加评分列
    for i, (name, _weight) in enumerate(SCORE_COLS):
        topics.insert(start_col + i, name, None)
    topics["加权得分"] = None
    topics["优先级"] = None
    for name in TRACKING_COLS:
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

    score_start = 4
    score_end = 4 + len(SCORE_COLS) - 1
    total_col = score_end + 1
    band_col = total_col + 1

    for row in range(2, ws.max_row + 1):
        formula = "=" + "+".join(
            f"{w}*{get_column_letter(score_start + i)}{row}"
            for i, (_, w) in enumerate(SCORE_COLS)
        )
        ws.cell(row=row, column=total_col, value=formula).number_format = "0.00"
        band = (
            f'=IF({get_column_letter(total_col)}{row}>=4,"P1",'
            f'IF({get_column_letter(total_col)}{row}>=3,"P2","P3"))'
        )
        ws.cell(row=row, column=band_col, value=band)

    for col in range(1, ws.max_column + 1):
        ws.column_dimensions[get_column_letter(col)].width = 18
    ws.column_dimensions["A"].width = 8
    ws.column_dimensions["B"].width = 50
    ws.column_dimensions["C"].width = 30
    # Step 6 回 Tracking 列：发布后回填，不参与加权
    for i, _name in enumerate(TRACKING_COLS):
        ws.column_dimensions[get_column_letter(band_col + 1 + i)].width = 14

    wb.save(output_path)
    return output_path


# ---------- 文章 ----------

SYSTEM_PROMPT = """You are an expert cross-border e-commerce content writer for the US market.
You write SEO-optimized, GEO-friendly English articles for fitfeverwear, a swimwear/activewear brand.

Rules:
1. Never fabricate prices, MOQ, certifications, or production details.
2. Use natural keyword placement, no stuffing.
3. Include FAQ from People Also Ask when provided.
4. Write in a helpful, expert tone.
5. Output Markdown only, no explanations."""

# SKILL.md 缺失时的兜底内容，与 SKILL.md 当前文本保持一致：
# 万一文件被删/改名，③ 仍能按同一套标准工作。
DEFAULT_PRINCIPLES = """1. Never fabricate prices, MOQ, certifications, lead times, or production claims.
2. Use real SERP data (Serper.dev / Search Console) — never invent volumes or rankings.
3. Target questions the US audience actually searches (PAA, Reddit, Quora, competitors).
4. Write helpful, expert content — no keyword stuffing.
5. Every article must have: keyword in title, FAQ, internal link, CTA.
6. Verify indexing and rankings after publishing; record results."""

DEFAULT_STRUCTURE = """- Title (contains keyword, ≤60 chars)
- Introduction (≤100 words, hook + promise)
- 3–4 H2 sections (definition + steps/list/comparison)
- FAQ (3–5 Q&A from PAA, concise answers)
- Conclusion + CTA"""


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
    返回 (principles, structure)；文件缺失或标题变动时为 ("", "")。
    """
    try:
        text = SKILL_PATH.read_text(encoding="utf-8")
    except OSError:
        return "", ""
    principles = _extract_md_section(text, "## Operating principles", ["## Workflow"])
    structure = _extract_md_section(
        text, "### Step 3 — Article generation", ["### Step 4", "## Output schema"]
    )
    return principles, structure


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
                     paa_list=None, product_info=None):
    principles, structure = load_skill_prompts()
    system_prompt = SYSTEM_PROMPT
    if principles:
        system_prompt += (
            "\n\n# Operating principles (from fitfeverwear-seo-content-SKILL.md)\n"
            + principles
        )

    paa_text = "\n".join(f"- {q}" for q in (paa_list or [])) or "None"
    product_text = product_info or "fitfeverwear swimwear/activewear products"

    user_prompt = f"""Write a 1200-1800 word SEO article for the US market.

Topic: {topic}
Target keyword: {keyword}
Product/service: {product_text}

People Also Ask (use these as FAQ):
{paa_text}

# Required structure
{structure or DEFAULT_STRUCTURE}

Include internal link placeholders like [link to product page] where relevant.
Output Markdown only, no explanations."""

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

def md_to_html(md_text):
    """极简 Markdown → HTML"""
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


def publish_article(title, content_md, wp_url, wp_user, wp_app_password,
                    status="draft", category_id=None):
    wp_endpoint = wp_url.rstrip("/") + "/wp-json/wp/v2/posts"
    creds = base64.b64encode(f"{wp_user}:{wp_app_password}".encode()).decode()
    payload = {"title": title, "content": md_to_html(content_md), "status": status}
    if category_id:
        payload["categories"] = [category_id]
    resp = requests.post(
        wp_endpoint,
        headers={"Authorization": f"Basic {creds}", "Content-Type": "application/json"},
        json=payload,
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()


# ---------- 收录 ----------

def proxy_from_config(cfg):
    """从配置读代理，返回 requests 可用的 proxies dict；留空返回 None（走系统代理/直连）。"""
    raw = (cfg or {}).get("proxy", "").strip()
    if not raw:
        return None
    if "://" not in raw:
        raw = "http://" + raw
    return {"http": raw, "https": raw}


def _gsc_session(credentials_path, proxies=None):
    """构造 Search Console 调用用的凭据 + requests session。

    googleapiclient 默认用 httplib2 直连，在需要翻墙的网络里连不上 Google；
    这里改用 google-auth 签 token + requests 发请求，代理（含系统代理）才能生效。
    """
    from google.auth.transport.requests import Request
    from google.oauth2 import service_account

    creds = service_account.Credentials.from_service_account_file(
        credentials_path,
        scopes=["https://www.googleapis.com/auth/webmasters.readonly"],
    )
    if not creds.valid:
        refresh = requests.Session()
        if proxies:
            refresh.proxies.update(proxies)
        creds.refresh(Request(session=refresh))
    session = requests.Session()
    if proxies:
        session.proxies.update(proxies)
    return creds, session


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
    resp = session.post(
        "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect",
        headers={"Authorization": f"Bearer {creds.token}"},
        json={"inspectionUrl": url, "siteUrl": site_url, "languageCode": "en"},
        timeout=30,
    )
    if resp.status_code in (403, 404):
        try:
            detail = resp.json().get("error", {}).get("message", "")
        except Exception:
            detail = ""
        raise RuntimeError(
            f"Search Console 拒绝访问（HTTP {resp.status_code}）："
            f"服务账号没有属性 {site_url} 的权限，或检查的 URL 不属于该属性。"
            + (f" Google 返回：{detail}" if detail else "")
            + " 请到 GSC 该属性的「设置 → 用户和权限」里把服务账号邮箱加为「用户」"
              "（阅读权限即可），并确认该属性已完成所有权验证。"
        )
    resp.raise_for_status()
    inspection = resp.json()["inspectionResult"]
    return {
        "indexStatus": inspection["indexStatusResult"],
        "inspectionLink": inspection.get("inspectionResultLink", ""),
    }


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
    if not credentials_path:
        return {"ok": False, "error": "未填写凭据文件路径"}
    cred_file = Path(credentials_path)
    if not cred_file.is_absolute():
        cred_file = BASE_DIR / cred_file
    if not cred_file.exists():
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
