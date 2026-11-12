---
name: fitfeverwear-seo-content
description: Research and produce SEO/GEO content for fitfeverwear, a US-market swimwear/activewear brand. Use when given a product, keyword, or topic to research, score, generate, publish, and verify. Do not fabricate business facts.
---

# fitfeverwear SEO Content Skill

## Purpose

Produce English content for the US market that ranks on Google and drives qualified traffic and leads for fitfeverwear.

## Default project context

- **Brand**: fitfeverwear
- **Market**: United States (English)
- **Goal**: Google exposure — rankings → impressions → clicks → traffic → leads
- **Content forms**: articles (primary); images/videos later
- **[待确认]** 具体产品线、MOQ、价格区间、认证、交付能力、主要竞品

## Operating principles

1. Never fabricate prices, MOQ, certifications, lead times, or production claims.
2. Use real SERP data (Serper.dev / Search Console) — never invent volumes or rankings.
3. Target questions the US audience actually searches (PAA, Reddit, Quora, competitors).
4. Write helpful, expert content — no keyword stuffing.
5. Every article must have: keyword in title, FAQ, internal link, CTA.
6. Verify indexing and rankings after publishing; record results.

## Workflow

### Step 1 — Data collection

- Input: seed keyword / product
- Google dorks to use:
  - `"{keyword}"` (base)
  - `intitle:"{keyword}"`
  - `inurl:"{keyword}"`
  - `"{keyword}" site:reddit.com`
  - `"{keyword}" site:quora.com`
  - `"how to {keyword}"` / `"best {keyword}"` / `"{keyword} vs"`
  - `related:{competitor.com}`
- Tool: `scripts/01_serp_collector.py`
- Output: `data/serp_raw.xlsx` (organic results + PAA)

### Step 2 — Topic scoring

- Tool: `scripts/02_topic_scorer.py`
- Score each candidate 1–5 on 7 dimensions:
  - 受众相关 (20%)
  - 痛点强度 (20%)
  - 商业距离 (20%)
  - 能力匹配 (15%)
  - SEO/GEO 潜力 (10%)
  - 证据强度 (10%)
  - 差异化 (5%)
- Bands: P1 (≥4.0) / P2 (3.0–3.9) / P3 (<3.0)
- Only P1 topics go to generation.

### Step 3 — Article generation

- Tool: `scripts/03_article_generator.py`
- Structure:
  - Title (contains keyword, ≤60 chars)
  - Introduction (≤100 words, hook + promise)
  - 3–4 H2 sections (definition + steps/list/comparison)
  - FAQ (3–5 Q&A from PAA, concise answers)
  - Conclusion + CTA
- Length: 1200–1800 words
- Internal link placeholders: `[link to product page]`

### Step 4 — Human review (人工负责)

- Check facts: MOQ, price, certifications, lead times
- Add 1–2 sentences of real industry experience
- Confirm CTA points to a real contact page
- Never publish unchecked AI output

### Step 5 — Publish

- Tool: `scripts/04_wp_publisher.py`
- Status: `draft` first → `publish` after review
- Target: fitfeverwear.com (需先续费域名/换服务器)

### Step 6 — Verify

- Tool: `scripts/05_gsc_checker.py` (URL inspection)
- Track in a spreadsheet:
  - Indexed? (Yes/No)
  - Rank for target keyword
  - Impressions / Clicks (Search Console)
  - Leads (inquiries)
- Review results weekly; feed back into topic scoring.

## Output schema

| Field | Description |
|---|---|
| Topic ID | Unique identifier |
| Topic | Candidate topic/question |
| Source | SERP / PAA / Reddit / competitor |
| Keyword | Target keyword |
| Priority | P1 / P2 / P3 |
| Score | Weighted 0–5 |
| Article URL | Published URL |
| Indexed? | Yes / No |
| Rank | Position for target keyword |
| Impressions | Search Console |
| Clicks | Search Console |
| Leads | Inquiries |

## Reusable invocation

> "Research [keyword/product] for fitfeverwear US market. Collect SERP data, score topics, generate an article using the fitfeverwear SEO Content Skill, publish to WordPress, and check indexing. Do not fabricate business facts."

## Version

- v0.1 — 2026-11-11 初版，待确认业务细节后完善
