# AI-SEO工具（试运行）：落地实施指南

> 配套文档：《AI-SEO工具需求彻底分析.md》
> 本文回答：**作为技术方，我具体该怎么动手？**
> 日期：2026-11-11

---

## 〇、先想清楚：你到底要交付什么

要的不是一套庞大系统，而是**一个能跑通的最小闭环**。先交付这个，再谈扩展：

```
输入：一个产品/关键词
   ↓ 数据采集
中间：一份选题表 + 一篇文章
   ↓ AI 生成
输出：发布到网站 + 能查到收录/排名
   ↓ 验证
结果：能看到"这篇内容带来了流量/询盘"
```

**第一版交付物**：
1. 一个脚本/工具（能输入关键词 → 输出选题表 + 文章初稿）
2. 一份《标准说明书》初稿（参考 oyoyi SKILL.md）
3. 一篇发布上线的示范文章
4. 一份效果数据（收录时间、排名、流量）

**不要一上来就做**：多平台、自动化调度、SaaS 化、社媒矩阵。这些是后话。

---

## 一、第一步：锁定场景（本周内，1–2 天）

### 选哪个场景？
建议顺序：**Google SEO 文章线 → 社媒 → 评论 → 视频**

理由：
- 有现成网站（fitfeverwear.com / zjsouthhome.com）和历史 SEO 结果，可对照；
- 不涉及社媒平台 API 的麻烦和合规风险；
- 最容易验证"收录/排名/获客"这个闭环。

### 具体选哪个产品/关键词？
确认一个**最有把握、最有商业价值**的品类。例如：
- fitfeverwear 的泳装/运动服（如果续费和内容定位明确）
- 非洲平台的某个行业（如建材、日用）
- 或者一个正在主推的新品

**动作**：确认三个问题：
1. 第一个场景用哪个网站/产品？
2. 目标市场是哪个国家/语言？
3. 最想通过内容获得什么（询盘？品牌曝光？直接订单？）

---

## 二、第二步：确认数据源（3 大来源，按可行性排序）

### 数据源清单

| 数据源 | 拿什么 | 可行性 | 成本 |
|---|---|---|---|
| **Google Search Console API** | 自己网站的查询词、排名、收录 | ✅ 最准 | 免费（需站点验证） |
| **Google SERP 采集** | 竞品标题、PAA、SERP 特征 | ⚠️ 需工程化 | 免费~付费 |
| **SimilarWeb API** | 竞品流量、关键词、来源 | ✅ 有账户 | 付费（个人户有限） |
| **Reddit / 社媒** | 真实问题、痛点、语言 | ⚠️ 有限制 | 免费~付费 |

### Google SERP 采集的三条路（重点）

**路线 A：SerpApi（推荐，省心）**
- 网址：https://serpapi.com
- 优点：直接返回结构化 JSON（organic、PAA、related searches、SERP 特征）
- 成本：$50/月起，有免费试用
- 适合：快速验证，不想折腾反爬

**路线 B：Google Custom Search JSON API（免费额度小）**
- 免费 100 次/天，超了 $5/1000 次
- 限制：只能搜你配置的站点，不适合通用 SERP 研究
- 适合：只研究自己网站在 Google 的表现

**路线 C：自己爬 Google（免费但风险高）**
- 用 Playwright/Puppeteer + 代理池
- 风险：验证码、封 IP、法律灰色
- 适合：有工程能力且预算为零时
- **建议**：先别走这条，除非前两条都不可行

### 命令符（dorks）怎么用？
提到的"Google 命令符"可以这样工程化：
```
intitle:"swimwear manufacturer" site:reddit.com
"how to start a swimwear brand" site:quora.com
"swimwear tech pack" filetype:pdf
related:fitfeverwear.com
```
把关键词 + 命令符模板组合，批量丢给 SerpApi 或 Google，就能拿到"竞品标题、相关问题、内容格式"等原始数据。

---

## 三、第三步：写第一个脚本（SERP 采集 + 选题提取）

### 脚本 1：SERP 采集器（Python）

```python
# serp_collector.py
import requests, json, pandas as pd

SERPAPI_KEY = "your_key"

def collect_serp(query, num=20):
    """采集 Google SERP 原始数据"""
    params = {
        "q": query,
        "num": num,
        "engine": "google",
        "api_key": SERPAPI_KEY,
    }
    data = requests.get("https://serpapi.com/search", params=params).json()
    rows = []
    for r in data.get("organic_results", []):
        rows.append({
            "query": query,
            "rank": r.get("position"),
            "title": r.get("title"),
            "url": r.get("link"),
            "snippet": r.get("snippet"),
        })
    # 提取 People Also Ask
    for paa in data.get("people_also_ask", []):
        rows.append({
            "query": query,
            "type": "PAA",
            "question": paa.get("question"),
        })
    return pd.DataFrame(rows)

# 批量跑一批命令符
queries = [
    'intitle:"swimwear manufacturer"',
    '"how to start a swimwear brand"',
    '"swimwear tech pack"',
]
df = pd.concat([collect_serp(q) for q in queries], ignore_index=True)
df.to_excel("serp_raw.xlsx", index=False)
```

**产出**：一份 `serp_raw.xlsx`，包含竞品标题、URL、摘要、PAA 问题。

### 脚本 2：选题评分器

参考 oyoyi SKILL.md 的 7 维评分，做一个简化版：

| 维度 | 权重 | 评分依据 |
|---|---|---|
| 受众相关 | 20% | 是否目标客户会搜 |
| 痛点强度 | 20% | 问题是否具体、是否有购买意图 |
| 商业距离 | 20% | 是否接近产品/服务 |
| 能力匹配 | 15% | 我们能否接住这个需求 |
| SEO/GEO 潜力 | 10% | 是否有问答、对比、清单类结构 |
| 证据强度 | 10% | 数据源是否可靠 |
| 差异化 | 5% | 竞品是否没写好 |

**产出**：一份带优先级（P1/P2/P3）的选题表。

---

## 四、第四步：AI 生成文章（按标准模板）

### 文章模板（写进标准说明书）

```markdown
# {标题：包含核心关键词，≤60字符}

## 引言（100字内）
- 点出读者的问题/场景
- 给出承诺：这篇文章能解决什么

## {H2：核心问题1}
- 定义 + 步骤/清单/对比表
- 内链到相关产品页

## {H2：核心问题2}
...

## FAQ（3–5 个，来自 PAA）
**Q: ...**
A: ...（简洁、可直接被 AI 引用）

## 结论 + CTA
- 总结要点
- 引导：联系我们 / 获取报价 / 下载样册
```

### 用 AI 生成（DeepSeek / Codex）

```python
# article_generator.py
import requests

def generate_article(topic, outline, keyword, product_info):
    prompt = f"""
你是一位跨境电商内容专家。请根据以下信息写一篇英文文章。

主题：{topic}
核心关键词：{keyword}
产品/服务信息：{product_info}
大纲：{outlines}

要求：
1. 标题含关键词，≤60字符
2. 结构：引言 + 3-4个H2 + FAQ + CTA
3. 面向 {target_market} 市场
4. 自然融入关键词，不堆砌
5. 包含可被引用的定义/步骤/对比表（利于 GEO）
6. 字数 1200-1800

直接输出 Markdown 正文。
"""
    # 调 DeepSeek API
    ...
```

**人机分工**：AI 出初稿 → 人工做 3 件事：
1. 检查事实（MOQ、价格、认证等不能编）
2. 补 1–2 句行业经验（增加独特性）
3. 调整 CTA（引导到具体的联系页面）

---

## 五、第五步：发布 + 验证（闭环的关键）

### 发布到 WordPress（REST API）

```python
# wp_publisher.py
import requests

WP_URL = "https://fitfeverwear.com/wp-json/wp/v2/posts"
WP_USER = "your_user"
WP_APP_PASSWORD = "your_app_password"  # 应用密码，不是登录密码

def publish(title, content, status="publish"):
    resp = requests.post(WP_URL, auth=(WP_USER, WP_APP_PASSWORD), json={
        "title": title,
        "content": content,
        "status": status,
        "categories": [category_id],
    })
    return resp.json()["link"]
```

> WordPress 需要先创建"应用密码"：后台 → 用户 → 个人资料 → 应用密码。

### 验证指标（用 Search Console API）

```python
# gsc_checker.py
from google.oauth2 import service_account
from googleapiclient.discovery import build

def check_indexed(url):
    """查询 URL 是否被收录"""
    creds = service_account.Credentials.from_service_account_file(
        "gsc_credentials.json",
        scopes=["https://www.googleapis.com/auth/webmasters.readonly"],
    )
    service = build("searchconsole", "v1", credentials=creds)
    resp = service.urlInspection().index().inspect(body={
        "inspectionUrl": url,
        "siteUrl": "sc-domain:fitfeverwear.com",
        "languageCode": "zh-cn",
    }).execute()
    return resp["inspectionResult"]["indexStatusResult"]["verdict"]
```

**要盯的 4 个数**：
1. **收录时间**：发布后几天被 Google 收录
2. **排名**：目标关键词排到第几页
3. **展示/点击**：Search Console 里的展示次数、点击率
4. **询盘**：网站表单/WhatsApp 的留资量

---

## 六、第六步：把经验写成《标准说明书》（核心资产）

这是最看重的"标准"。参考 `oyoyi-topic-research-SKILL.md`，写一份**你自己业务**的 Skill：

```markdown
---
name: ai-seo-content
description: 为跨境电商业务研究生成 SEO/GEO 内容。
---

# 跨境电商业内容 Skill

## 默认项目上下文
- 品牌：fitfeverwear / 非洲平台
- 市场：美国/欧洲 或 非洲
- 受众：...
- 能力：...

## 工作流
Step 1 — 数据采集（Google SERP + PAA + 竞品）
Step 2 — 选题评分（7 维）
Step 3 — 文章生成（按模板）
Step 4 — 质检（事实核查 + 原创性）
Step 5 — 发布（WordPress）
Step 6 — 验证（收录/排名/流量）

## 输出规范
- 标题 ≤60 字符
- 字数 1200–1800
- 必须含 FAQ（来自 PAA）
- 必须含 CTA
- 内链到产品页

## 质检清单
- [ ] 事实可验证
- [ ] 无关键词堆砌
- [ ] 无侵犯竞品内容
- [ ] CTA 明确
```

**这份文档就是"用工具规范 AI"的载体**——以后每次让 AI 做内容，都按这份标准来。

---

## 七、第七步：演示（拿到反馈）

### 演示方式
不要只讲文档。**演示一条完整链路**：
1. 输入一个关键词
2. 展示采集到的 SERP 数据（竞品、PAA）
3. 展示选题评分表
4. 展示 AI 生成的文章
5. 展示发布上线 + Search Console 收录数据

### 大概率会提的要求
- "能不能自动一点？" → 记录，放到 Phase 2
- "能不能做社媒？" → 记录，放到 Phase 3
- "能不能多平台？" → 记录，放到 Phase 4
- "能不能卖？" → 把标准说明书产品化

---

## 八、技术选型速查表

| 环节 | 推荐方案 | 备选 | 备注 |
|---|---|---|---|
| SERP 采集 | SerpApi | 自建爬虫 | 先买试用 |
| 趋势数据 | Google Trends (pytrends) | — | 免费 |
| 竞品流量 | SimilarWeb API | — | 已有账户 |
| 自己站点数据 | Google Search Console API | — | 需验证 |
| 社媒数据 | Reddit API | 爬取 | 合规注意 |
| AI 生成 | DeepSeek API | Codex CLI | 便宜 |
| 文章发布 | WordPress REST API | 手动 | 自动化 |
| 编排 | 先 Python 脚本 | n8n / Dify | 跑通再上 |
| 规范文档 | SKILL.md | — | 参考 oyoyi |

---

## 九、第一周行动清单（可直接照做）

- [ ] **Day 1**：确认第一个场景（网站/产品/市场）
- [ ] **Day 2**：注册 SerpApi 试用 + 跑通脚本 1（SERP 采集）
- [ ] **Day 3**：跑 10 个命令符查询，产出 `serp_raw.xlsx`
- [ ] **Day 4**：写选题评分表，产出 Top 10 选题
- [ ] **Day 5**：用 AI 生成第一篇文章 + 发布到 WordPress
- [ ] **Day 6–7**：查收录情况，整理效果数据，写《标准说明书》初稿

**第一周结束时的交付物**：
- 10 个关键词的 SERP 数据表
- Top 10 选题表
- 1 篇已发布文章
- 1 份标准说明书初稿
- 1 份效果数据（哪怕只是"已收录"）

---

## 十、避坑提醒

1. **别一上来做全平台**。曾说"都做"，但技术伙伴已提醒"是时间成本精力"。先用一个场景证明价值。
2. **别忽视合规**。AI 生成内容不能编造价格/认证；评论营销有平台风险；爬 Google 有封 IP 风险。
3. **别只交付文档**。反感"空谈"（"啥都没有 人家听你在那里空谈 谈判的筹码立马下降 50%"）。交付能跑的东西。
4. **别把 AI 当产品**。世界观是"AI 也是工具，要被规范"。你的价值在于**标准和工作流**，不是模型本身。
5. **别忽略经验**。关键是"什么内容能获客"，这是 AI 替代不了的。选题判断和事实核查由对方负责，工程化由你负责。
6. **社媒先放一放**。说过"社媒我没想好"，别强行推。SEO 线跑通后，自然会回头要。

---

## 十一、接下来我可以帮你做的

如果你确认第一个场景（比如 fitfeverwear 的泳装品类），我可以直接帮你：

1. **写 SERP 采集脚本**（Python，含命令符模板）
2. **写选题评分表**（Excel 模板 + 评分逻辑）
3. **写文章生成 prompt**（按标准模板）
4. **写 WordPress 发布脚本**
5. **起草《标准说明书》**（参考 oyoyi 结构，填入你的业务）

告诉我场景和网站，我们就可以开始写第一行代码。

---

## 十二、补充：结构化数据与详情页内容（11-14 新增）

> 来源：11-14 聊天记录（媒体补充版第 10 节）。这是当前工具链尚未覆盖的两块，按下面步骤补。

### 12.1 结构化数据（Schema / Rich Results）

**目标**：让 Google 更好地理解页面内容，争取富媒体摘要（文章、商品、FAQ、面包屑等）。

**步骤**：

1. **选类型**：打开 Google 结构化数据搜索库（search-gallery），按页面类型选：
   - 文章页 → `Article` / `BlogPosting`
   - 产品页 → `Product` + `Offer`（商品摘要是重点）
   - FAQ 区块 → `FAQPage`
   - 导航 → `BreadcrumbList`
   - 不需要全量，选 2~3 种最相关的即可（需求方原话：「用一部分就可以」）。
2. **标注方式**：WordPress 用 Rank Math（已有 MCP 通道 `tiroam-rank-math`）或 WPCode 注入 JSON-LD，别手写进主题模板。
3. **验证**：用 Rich Results Test（https://search.google.com/test/rich-results）贴 URL，确认无报错；再到 GSC「增强功能」看收录情况。
4. **注意**：文章类型会影响搜索结果里的标题链接（title-link），加 Schema 后复查 SERP 展示效果。

### 12.2 产品详情页内容文章化

**目标**：把详情页下方的产品介绍从「参数罗列」改写成「文章式段落」。

**步骤**：

1. **参考竞品**：gymshark 产品页（https://row.gymshark.com/products/gymshark-softsense-leggings-leggings-brown-aw26）——看它怎么分段落、怎么把功能写成场景。
2. **结构模板**（可复用）：
   - 场景开场：这件产品为哪种运动 / 身材 / 需求设计
   - 痛点回应：逐条回应真实痛点
   - 功能细节：分小段（支撑 / 面料 / 剪裁 / 细节），每段一个信息点
   - 质量与售后：可核查的标准（呼应「产品质量标准与售后服务」）
   - 结尾 CTA
3. **与文章共用素材**：详情页和文章用同一个选题池、同一批真实评论，保持口径一致。
4. **样式**：详情页的样式与段落由需求方确认后再改（「样式与段落」「这样样式可以改？」），先出对照稿。

### 12.3 场景化内容（标准说明书升级方向）

需求方明确否定「通用型」标准说明书（「那不可能」「因为场景与特点不一样」）。升级方向：

- 按**运动类型**分叉：瑜伽 / 跑步 / 训练 / 泳装，功能侧重与人群痛点不同；
- 按**人群**分叉：人体黄金比例、颜色偏好、吸引的人群；
- 按**运动特点**分叉：需要注意的功能（支撑 / 防震 / 透气 / 耐氯等）。

操作上：**已在 SKILL v0.4 加入「场景矩阵」小节**（三个矩阵 + 使用规则，位于 Operating principles 与 Workflow 之间，③ 生成时自动读入，无需改代码）；需求方会提供一版更好的标准说明书（「标准说明书我有更好的」），到位后以需求方版本为准。

### 12.4 播客与博客

- **博客**：文章线依赖博客功能，确认 WP 已启用文章 / 分类 / 标签；
- **播客**：站点已有播客板块，需要整理（SKILL v0.3 已提及）；播客不单独生成，从 P1 选题延伸脚本，素材复用文章的真实评论与 FAQ。
