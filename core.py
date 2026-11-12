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

SCORE_COLS = [
    ("受众相关", 0.20),
    ("痛点强度", 0.20),
    ("商业距离", 0.20),
    ("能力匹配", 0.15),
    ("SEO/GEO潜力", 0.10),
    ("证据强度", 0.10),
    ("差异化", 0.05),
]


# ---------- SERP ----------

def serp_search(query, api_key, gl="us", hl="en", num=20):
    resp = requests.post(
        SERPER_URL,
        headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
        data=json.dumps({"q": query, "num": num, "gl": gl, "hl": hl}),
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()


def serp_collect(queries, api_key, gl="us", hl="en"):
    """批量采集 SERP，返回 DataFrame"""
    rows = []
    for q in queries:
        data = serp_search(q, api_key, gl=gl, hl=hl)
        for r in data.get("organic", []):
            rows.append({
                "query": q,
                "type": "organic",
                "position": r.get("position"),
                "title": r.get("title", ""),
                "url": r.get("link", ""),
                "snippet": r.get("snippet", ""),
            })
        for paa in data.get("peopleAlsoAsk", []):
            rows.append({
                "query": q,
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


def generate_article(topic, keyword, api_key, base_url="https://api.deepseek.com",
                     model="deepseek-chat", paa_list=None, product_info=None):
    paa_text = "\n".join(f"- {q}" for q in (paa_list or [])) or "None"
    product_text = product_info or "fitfeverwear swimwear/activewear products"

    user_prompt = f"""Write a 1200-1800 word SEO article for the US market.

Topic: {topic}
Target keyword: {keyword}
Product/service: {product_text}

People Also Ask (use these as FAQ):
{paa_text}

Required structure:
# Title (contains keyword, max 60 chars)
## Introduction (max 100 words, hook + promise)
## Section 1: core question 1 (definition + steps/list/comparison)
## Section 2: core question 2
## Section 3: core question 3
## FAQ (3-5 Q&A from the PAA list above, concise answers)
## Conclusion + CTA (guide reader to contact/quote)

Include internal link placeholders like [link to product page] where relevant.
Output Markdown only, no explanations."""

    resp = requests.post(
        f"{base_url}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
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

def check_index(url, site_url, credentials_path):
    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    creds = service_account.Credentials.from_service_account_file(
        credentials_path,
        scopes=["https://www.googleapis.com/auth/webmasters.readonly"],
    )
    service = build("searchconsole", "v1", credentials=creds)
    resp = (
        service.urlInspection()
        .index()
        .inspect(body={
            "inspectionUrl": url,
            "siteUrl": site_url,
            "languageCode": "en",
        })
        .execute()
    )
    return resp["inspectionResult"]["indexStatusResult"]
