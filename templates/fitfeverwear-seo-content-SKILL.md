---
name: fitfeverwear-seo-content
description: Research and produce SEO/GEO content for fitfeverwear, a US-market swimwear/activewear brand. Use when given a product, keyword, or topic to research, score, generate, publish, and verify. Do not fabricate business facts.
---

# fitfeverwear SEO Content Skill

> **本文件是工具的唯一标准来源**：③ 文章生成时会实时读取下面的
> `Operating principles` 与 `Step 3 — Article generation` 两节，作为提示词的一部分。
> 改这里 = 改工具行为，不需要动代码。

## Purpose

Produce English content for the US market that ranks on Google and drives qualified traffic and leads for fitfeverwear.

## Default project context

- **Brand**: fitfeverwear
- **Market**: United States (English)
- **Goal**: Google exposure — rankings → impressions → clicks → traffic → leads
- **Site**: fitfeverwear.com — WordPress 站，定位为**承接 SEO 流量、以订单/询盘为目标**的内容站（不是品牌展示站）
- **Content forms**: articles (primary); podcast（站点已有播客板块，待整理）; images/videos later
- **[待确认]** 具体产品线、MOQ、价格区间、认证、交付能力、主要竞品

## Operating principles

1. Never fabricate prices, MOQ, certifications, lead times, or production claims.
2. Use real SERP data (Serper.dev / Search Console) — never invent volumes or rankings.
3. Target questions the US audience actually searches (PAA, Reddit, Quora, competitors).
4. Write helpful, expert content — no keyword stuffing.
5. Every article must have: keyword in title, FAQ, internal link, CTA.
6. Verify indexing and rankings after publishing; record results.
7. **内容重心：产品质量标准与售后服务。** 这两项是品牌差异化的核心，但「一般搜索上没有具体表现」——要把它转译成读者真会搜、能判断的问题（例如「怎么判断泳装面料耐不耐氯」「泳装起球变形的售后标准是什么」），而不是空泛自夸。可信度段落优先写这类可核查的标准与流程。

## Workflow

### Step 1 — Data collection

- Input: seed keyword / product
- Google dorks to use（由工具按 `--mode dorks` 自动展开）:
  - `"{keyword}"` (base)
  - `intitle:"{keyword}"`
  - `inurl:"{keyword}"`
  - `"{keyword}" site:reddit.com`
  - `"{keyword}" site:quora.com`
  - `"how to {keyword}"` / `"best {keyword}"` / `"{keyword} vs"`
  - `related:{competitor.com}`
- Tool: `scripts/01_serp_collector.py`
- Output: `data/serp_raw.xlsx`（含 organic / PAA，以及 `source_channel` 标记来源通道）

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
- 未经证实的 MOQ、价格、认证、交期

**播客（podcast）**

站点已有播客板块，需要整理。当前流水线只产出文章，播客不单独生成；但**选题与文章共用同一个选题池**——已评分的 P1 选题可延伸为播客脚本，素材直接复用文章里的真实评论与 FAQ。

### Step 4 — Human review (人工负责)

生成后逐项确认（工具的「人工核查清单」与此一致）：

- [ ] 标题含目标关键词，≤60 字符
- [ ] 开场 100 词内有真实评论原句与来源
- [ ] 第 2–4 节未出现产品名
- [ ] 没有编造价格、MOQ、认证、交期
- [ ] FAQ 来自真实 PAA，不是 AI 编的
- [ ] 有内部链接占位符
- [ ] CTA 指向真实联系页面
- [ ] 关键词自然，无堆砌
- [ ] 字数 1200–1800
- [ ] 补充 1–2 句真实行业经验

Never publish unchecked AI output.

### Step 5 — Publish

- Tool: `scripts/04_wp_publisher.py`
- Status: `draft` first → `publish` after review
- Target: fitfeverwear.com（域名续费中、服务器待切换；就绪前一律先发 draft）

### Step 6 — Verify

- Tool: `scripts/05_gsc_checker.py`（URL inspection，批量/定时由 ⑤ 面板触发）
- 每篇发布后 **7 天、14 天** 各查一次，结果回填到 Output schema 表
- Review results weekly; **feed back into topic scoring**（无转化的选题降级，有排名的选题加同集群选题）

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

- v0.3 — 2026-11-13 补站点定位（承接 SEO 流量、以订单为目标）、内容重心（产品质量标准与售后服务）、播客形式；域名状态改为「续费中」
- v0.2 — 2026-11-12 写作框架升级为「关键词 + 真实评论 + 产品」三者结合；本文件改为工具运行时读取
- v0.1 — 2026-11-11 初版，待确认业务细节后完善
