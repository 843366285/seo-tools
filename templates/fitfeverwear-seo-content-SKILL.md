---
name: fitfeverwear-seo-content
description: Research and produce SEO/GEO content for fitfeverwear, a US-market swimwear/activewear brand. Use when given a product, keyword, or topic to research, score, generate, publish, and verify. Do not fabricate business facts.
---

# fitfeverwear SEO Content Skill

> **本文件是工具的唯一标准来源**：③ 文章生成时会实时读取下面的
> `Operating principles`（含「场景矩阵」）与 `Step 3 — Article generation`，作为提示词的一部分。
> 改这里 = 改工具行为，不需要动代码。

## Purpose

Produce English content for the US market that ranks on Google and drives qualified traffic and leads for fitfeverwear.

## Default project context

- **Brand**: fitfeverwear
- **Market**: United States (English)
- **Goal**: Google exposure — rankings → impressions → clicks → traffic → leads
- **Site**: fitfeverwear.com — WordPress 站，定位为**承接 SEO 流量、以订单/询盘为目标**的内容站（不是品牌展示站）
- **Content forms**: articles (primary); podcast（站点已有播客板块，待整理）; images/videos later
- **产品详情页**：写 PDP 时套用 `templates/fitfeverwear-product-page-template.md`（参考 Gymshark 结构，按 B2B 询盘目标改造）
- **[待确认]** 具体产品线、MOQ、价格区间、认证、交付能力、主要竞品

## Operating principles

1. Never fabricate prices, MOQ, certifications, lead times, or production claims.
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
4. 需求方提供的标准说明书到位后，以需求方版本为准，本节同步更新。

## 渠道内容标准（Channel playbook）

> 同一个选题，投到不同渠道是**完全不同的文体**。Google 上读者带着搜索意图来，能读 1500 词；
> Facebook 群组里读者在刷信息流，只想看两句话有没有说到自己。
> **投错渠道 = 内容白写**，所以生成前必须先定渠道（`--channel` / ③ 面板下拉）。

### 渠道对照

| 渠道 | 读者状态 | 长度 | 结构 | 链接 | 允许出现产品名 |
|---|---|---|---|---|---|
| `google` Google 博客 | 带搜索意图，愿意读长文 | 1200–1800 词 | H2 分节 + FAQ + CTA | 正文内链占位符 | 第 5 节起 |
| `facebook` FB 群组帖 | 刷信息流，扫两行决定要不要看 | 80–200 词 | 一个具体问题 / 一条经验 | **正文不带链接**（放首条评论） | 可以，但要坦白身份 |
| `facebook-page` FB 主页帖 | 已关注，容忍度高一点 | 60–150 词 | 一句钩子 + 一个事实 + 一个提问 | 可带 1 条 | 可以 |
| `reddit` Reddit 回答 | 主动查证，反感营销腔 | 150–400 词 | 直接给答案 → 展开 → 承认边界 | 除非被问到，否则不带 | 只在披露身份后 |
| `quora` Quora 回答 | 在问答页找完整解释 | 150–350 词 | 结论前置 + 分点 + 适用条件 | 最多 1 条且必须直接相关 | 可以，需披露 |

渠道键（生成 `--channel`、核查、投放台账、UTM 全都用这一套）：`google` / `facebook`（群组）/ `facebook-page`（主页）/ `reddit` / `quora`。群组帖和主页帖是两个键，别只写 `facebook`——长度、链接策略、UTM medium 都不一样。

### Google 博客（`google`）

沿用 Step 3 的写作框架：关键词 + 真实评论 + 产品三者结合、1200–1800 词、H2 分节、FAQ 用 PAA 原文、结尾 CTA。

### Facebook 群组（`facebook`）

**为什么会有效**：B2B 采购方在群里直接发「looking for a manufacturer for a small run」这类询价，我们在群里的身份是**能回答的工厂**，不是投广告的品牌。

写法定式：

1. **第一句就是具体场景或具体问题**，不要「Are you looking for a swimwear manufacturer?」这种广告句，会立刻被划走。
   - 好：`A buyer asked us last week why a 300-piece run costs more per unit than a 3,000-piece run. The honest answer is fabric MOQ, not labour.`
   - 例子里的数字要换成本厂真实数据；拿不准就按「数字纪律」留 `[confirm: ...]`，不要顺手续写一个「行业普遍是 500–1,000 码起染」。
2. **中段给一条可验证的行业事实**（流程、常见坑、判断方法），不吹自己。
3. **结尾一个真问题**，把评论区带起来：`What's the smallest run you've managed to get quoted?`
4. **正文里不放链接**——大多数群规把带链接的帖子当广告删，链接放首条评论，且只在有人问的时候放。
5. 长度 80–200 词，短句，一段 1–3 行；不用 emoji 堆砌，标签不超过 2 个。

**禁止**：硬广（"We are a leading manufacturer with 20 years experience"）、报价单、群发同一段文字、编造客户名。**以群规为准**——多数采购群禁止自我推销，先贡献信息再谈合作。

### Facebook 主页（`facebook-page`）

面向已关注的人，可以更直接：一句钩子 + 一个事实 + 一个提问；60–150 词；可带 1 条站内或产品页链接；产品图/工段图比纯文字更有效。

### Reddit（`reddit`）

Reddit 用户**主动查证**且极度反感营销。写法定式：

1. **先直接回答**，第一段就把结论说完，不要铺垫。
2. 展开成 2–4 点，给可操作细节（怎么验厂、怎么算用量、怎么判断面料）。
3. **承认边界**：什么情况下这条建议不适用（小单、特殊工艺）。
4. **披露身份**：涉及自己业务时明说 `Disclosure: I work with a swimwear factory`，不披露一旦被发现账号就废了。
5. 150–400 词；不堆术语；**除非被问到，否则不贴链接**；选对 subreddit（先看该版规则与近期帖子）。
6. **三段式回复模板**（回复别人帖子时的固定结构，⑰ 工具按此出草稿）：① 通用专业建议（直接回答，不提品牌）；② 自然带一个 fitfeverwear 的具体细节（如 semi-fixed contoured pads / HYDROCOOL / contoured waist seams），仅当真正相关；③ 客观使用提醒（冷水机洗+晾干 / 修身款内搭厚衣服选大一码）。无链接、无价格、无「dm me」。
7. **Reddit 原生标题改写标准（F4）**：把 SEO 标题改写成讨论体——去掉「Best/Ultimate Guide/2026」式营销词，改成**问题句或经验陈述句**（`How do I stop…` / `What actually works for…` / 第一人称经历开头），≤ 110 字符，保留核心关键词但读起来像真人发帖。工具输出 JSON `{reddit_title, summary}`，人工采用前必须核对与原文事实一致。

### Quora（`quora`）

结论前置 + 分点 + 适用条件；150–350 词；最多 1 条链接且必须直接回答问题；可用一行资质说明（`I've worked in swimwear manufacturing since …`，只写真实信息）。

### 渠道选择规则

1. **来自哪个渠道的选题，优先投回哪个渠道**——`渠道` 列就是这个用途；但**不等于必须**，跨渠道复用前先判断读者状态是否一致。
2. **Google 选题 → Facebook**：只有在「能改写成一句具体问题 + 一条经验」时才发；长文能力的选题（如 how to choose a manufacturer）在群里发全文没人看。
3. **Facebook 群组里的询价帖 → 优先直接评论回复**，不要搬运成博客文章；这类帖子的价值是**线索**，不是选题。
4. **Reddit / Quora 选题 → 先看有没有现成的帖子在问**，有就在原帖回答（带流量），没有才考虑写成博客。

### 数字纪律（所有渠道通用）

社交渠道尤其危险：博客里一句可疑数字读者会划走，FB 群组里一句可疑数字会被同行的工厂当场纠正，账号信誉一次就耗掉。

1. **只写能确认的数字**：MOQ、单价、交期、面料用量、认证编号、良率——只有我们自己能拿出依据（报价单、工艺单、检测报告、真实订单）时才写具体值。
2. **拿不准就留占位**，不要凭印象填一个「差不多」的数字。占位格式固定：
   - `[confirm: typical dye-lot minimum per colour]`
   - `[confirm: our current swimwear MOQ]`
   占位符必须带 `[confirm:` 前缀，人一眼能搜到。
3. **禁止把未核实的数字泛化成行业常识**：「most mills」「typically」「industry average」+ 数字是最典型的编造形态——读者无从核对，我们也无从辩护。
   - 反例：`Most fabric mills won't dye less than 500–1,000 yards per color.`
   - 改法（有依据时写实值）：`Our mill dyes in 300-yard lots per colour.`
   - 改法（没依据时写判断方法或留占位）：`Ask any mill what the dye-lot minimum is per colour — it's usually what drives the price jump, not labour. [confirm: typical dye-lot minimum]`
4. **发布前必须清空所有 `[confirm: ...]`**——要么补上真实数字（去掉方括号），要么把整句删掉。带占位符的稿子不许发。
5. ⑥ 核查清单会报两类问题：「无编造价格/MOQ/认证/交期/行业数字」（含泛化断言）与「数字无待补占位」（`[confirm: ...]` 未处理），两条都要清零才算可发。

## Workflow

### Step 1 — Data collection

- Input: seed keyword / product
- **采集渠道**（`--channels` / ① 面板勾选，默认 `google,reddit,quora`）:
  - `google` —— 原词 + `intitle:` + `inurl:`（通用检索，默认开）
  - `facebook` —— `"{keyword}" site:facebook.com/groups` 优先（B2B 采购方多在群组询价）+ `site:facebook.com` 兜底（默认关，需显式勾选）
  - `reddit` —— `"{keyword}" site:reddit.com`（默认开）
  - `quora` —— `"{keyword}" site:quora.com`（默认开）
- Google dorks to use（由工具按 `--mode` 自动展开）:
  - `"{keyword}"`（base）
  - `intitle:"{keyword}"`
  - `inurl:"{keyword}"`
  - `"{keyword}" site:reddit.com` / `site:quora.com` / `site:facebook.com`
  - `"how to {keyword}"` / `"best {keyword}"` / `"{keyword} vs"`（deep）
  - `related:{competitor.com}`（deep）
- Tool: `scripts/01_serp_collector.py`
- Output: `data/serp_raw.xlsx`（含 organic / PAA，`platform` 标来源渠道，`on_channel` 标该 URL 是否真在渠道域内）
- **站外噪音必须过滤**：Google 会放宽 `site:` 限定符（实测 19 条里 10 条站外），`extract_topics()` 已自动丢弃 `on_channel=False` 的 organic 结果；PAA 不过滤（问题本身有效）。选题时若手工看原始表，认 `on_channel=True` 的行。

### Step 2 — Topic scoring

- Tool: `scripts/02_topic_scorer.py`
- Score each candidate 1–5 on 8 dimensions:
  - 受众相关 (20%)
  - 痛点强度 (20%)
  - 商业距离 (20%)
  - 能力匹配 (15%)
  - SEO/GEO 潜力 (5%)
  - 证据强度 (10%)
  - 差异化 (5%)
  - 渠道适配 (5%) ——「渠道」列决定它的主场：Google 上是明确搜索意图，FB 群里可能只是闲聊
  评分表的「渠道」列按来源平台预填，可直接改；8 个维度都填 1–5，总分自动加权。
- Bands: P1 (≥4.0) / P2 (3.0–3.9) / P3 (<3.0)
- Only P1 topics go to generation.

### Step 3 — Article generation

- Tool: `scripts/03_article_generator.py`
- Length: 1200–1800 words（Google 博客渠道；Facebook / Reddit / Quora 按「渠道内容标准」的区间）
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
- 未经证实的 MOQ、价格、认证、交期（拿不到依据时按「数字纪律」写 `[confirm: ...]`，不许猜）
- 把未核实的数字泛化成行业常识（"most mills"、"typically"、"industry average"）

**播客（podcast）**

站点已有播客板块，需要整理。当前流水线只产出文章，播客不单独生成；但**选题与文章共用同一个选题池**——已评分的 P1 选题可延伸为播客脚本，素材直接复用文章里的真实评论与 FAQ。

### Step 4 — Human review (人工负责)

生成后逐项确认（工具的「人工核查清单」与此一致，可在 ⑥ 面板自动跑；检查项随渠道切换，不适用项标「—」）。

**所有渠道都要过**

- [ ] 没有编造价格、MOQ、认证、交期，也没有把未核实数字写成行业常识
- [ ] 所有 `[confirm: ...]` 已处理（补真实值或删句），带占位的稿子不发
- [ ] 命中场景：运动类型 × 人群 × 运动特点至少一个组合

**Google 博客**

- [ ] 标题含目标关键词，≤60 字符
- [ ] 开场 100 词内有真实评论原句与来源
- [ ] 第 2–4 节未出现产品名
- [ ] FAQ 来自真实 PAA，不是 AI 编的
- [ ] 有内部链接占位符
- [ ] CTA 指向真实联系页面
- [ ] 关键词自然，无堆砌
- [ ] 字数 1200–1800
- [ ] 补充 1–2 句真实行业经验

**Facebook / Reddit / Quora**

- [ ] 开场第一句是具体场景或具体问题，不是广告句
- [ ] 字数在渠道区间内（FB 80–200 / Reddit 150–400 / Quora 150–350）
- [ ] 正文没带链接（FB 放首条评论；Reddit / Quora 至多 1 条且直接相关）
- [ ] 结尾有真问题（FB）或说清适用条件（Reddit / Quora）
- [ ] Reddit 已写披露行
- [ ] 读过群规 / 版规，确认允许这类内容

工具自动化：⑥ 面板「发布前核查清单」（规则版）或 CLI `06_review_checklist.py --ai`（追加 AI 事实核查）。

Never publish unchecked AI output.

### Step 5 — Publish

- Tool: `scripts/04_wp_publisher.py`（带 `--url` 自动生成 JSON-LD）
- Status: `draft` first → `publish` after review
- 发布时自动附加 **FAQPage** 结构化数据（Rank Math 已输出 Article / BreadcrumbList / Organization，重复注入会被 RRT 报「Articles: 2 valid items」；⑥ 面板可预览，`--schema all` 可恢复旧行为）
- Target: fitfeverwear.com（域名续费中、服务器待切换；就绪前一律先发 draft）
- **站外投放链接一律带 UTM**：⑧ 面板或 `scripts/08_utm_tracker.py` 生成，别手敲。`utm_source/medium` 按渠道固定（`facebook`/`group`、`facebook`/`page`、`reddit`/`social`、`quora`/`social`）；`utm_campaign` 用选题 slug；同一条帖的不同位置用 `utm_content` 区分（`post` / `first-comment` / `answer`），否则看不出是正文还是首条评论带来的点击。
- **自然搜索与站内互链不加 UTM**：给已经在 Google 排名的页面打 UTM，GA4 会把该渠道的流量从 Organic Search 拆成 Referral，等于自己把数据搞坏。
- **每条投放都要登记台账**（`data/placements.xlsx`）：发帖后回填帖子 URL、状态改「已发」。不登记的投放等于没投——后面判断「哪条帖真的带来人」只能靠这张表。

### Step 6 — Verify

- Tool: `scripts/05_gsc_checker.py`（URL inspection，批量/定时由 ⑤ 面板触发）
- 每篇发布后 **7 天、14 天** 各查一次，结果回填到 Output schema 表
- 技术体检：⑥ 面板「网站技术检查」或 CLI `07_tech_check.py`（PSI / CWV / Schema / 死链）
- 页面漏斗：⑤「生成页面漏斗（28 天）」或 `05_gsc_checker.py --funnel`，按页面看 impressions → clicks → CTR → position 并给一句诊断（曝光无点击 / CTR 过低 / 排名在 20 名外 / 表现正常）；空表时先看 180 天总曝光，为 0 说明站点还没拿到曝光，不是接口坏了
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

- v0.11 — 2026-12-08 Reddit 渠道标准增补：**F4 原生标题改写标准**（SEO 标题→讨论体，≤110 字符，工具输出 `{reddit_title, summary}` JSON）与**三段式回复模板**（通用建议→一个真实细节→使用提醒，无链接无价格）；由 ⑰ Reddit 增长工具（`reddit_growth.py` / `scripts/20_reddit_ops.py`）承接
- v0.10 — 2026-11-14 Step 5 增加投放链接纪律（站外必带 UTM、自然搜索与站内互链不加、投放登记台账）；Step 6 增加页面漏斗；渠道对照表补渠道键说明（`facebook` / `facebook-page` 分列）
- v0.9 — 2026-11-14 新增「数字纪律」（所有渠道通用）：只写能确认的数字，拿不准留 `[confirm: ...]`，禁止把未核实数字泛化成行业常识；Step 4 增加占位符清零检查
- v0.8 — 2026-11-14 新增「渠道内容标准」（Google 博客 / Facebook 群组·主页 / Reddit / Quora）；③ 生成器与 ⑥ 核查按渠道切换；评分表加「渠道」列与「渠道适配」维度
- v0.7 — 2026-11-14 Step 1 增加采集渠道（google / facebook / reddit / quora），Facebook 群组优先；明确 `site:` 会被放宽，选题只认 `on_channel=True`
- v0.6 — 2026-11-14 面板编号调整为 ⑥「质量与技术检查」/ ⑦「文件」，编号连续
- v0.5 — 2026-11-14 接入工具 P1 能力：Step 4 自动核查清单、Step 5 发布自动附 JSON-LD、Step 6 技术体检；新增产品详情页模板引用
- v0.4 — 2026-11-14 新增「场景矩阵」：内容必须先落场景（运动类型 × 人群 × 运动特点），否定通用型标准说明书；Step 4 增加场景命中核查
- v0.3 — 2026-11-13 补站点定位（承接 SEO 流量、以订单为目标）、内容重心（产品质量标准与售后服务）、播客形式；域名状态改为「续费中」
- v0.2 — 2026-11-12 写作框架升级为「关键词 + 真实评论 + 产品」三者结合；本文件改为工具运行时读取
- v0.1 — 2026-11-11 初版，待确认业务细节后完善
