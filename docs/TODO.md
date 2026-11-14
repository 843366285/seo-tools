# TODO.md · 待办与下一步

> 更新日期：2026-11-14

---

## 🔴 当前待办

### 关键词研究流水线（custom gift boxes）

- [ ] **填写评分表 D–J 列**（1–5 分），K/L 自动算出优先级
  - 文件：`D:/fitfeverwear-seo-tool/data/topics_scored_giftboxes.xlsx`
- [ ] **P1 选题交给 `03_article_generator` 生成初稿** → 人工核查
- [ ] **`04_wp_publisher` 发布**（先 draft，确认域名/服务器就绪后再 publish）
- [ ] **发布后用 `05_gsc_checker` 回填效果**，进入下一轮迭代

### F3 / F4 收尾（代码已就绪，等外部输入或实测）

> 底座已上线：UTM 构造（08）、发帖干跑（09）、投放台账（placements.xlsx）、GSC 页面漏斗（05 --funnel / ⑤ 面板）。工具右上角黄底按钮「N 项待接入」会实时反映这三项状态（配置键是否填、首页 HTML 里有没有统计加载器）：每次打开站点自动弹一次详情，点按钮也能随时再看，全部就绪后按钮自动消失。下面每一项都还缺一个外部输入或一次真实实测，做完才算闭环。

- [ ] **FB 主页 ID + Page Access Token**（需 `pages_manage_posts` 权限、要过 Meta 应用审核）→ 填 `config.json` 的 `fb_page_id` / `fb_page_token`（`config.example.json` 已列键名）
- [ ] **首次真实发帖实测**：`09_fb_publish.py --publish` 发一条非正式内容，确认 Graph 返回帖子 `id`、台账自动落行；发完回填帖子 URL、状态改「已发」
- [ ] **群组自动发帖可行性实测**：现在按「Meta Groups API 不再对第三方开放」当作只能手动发，token 到手后用同一 token 试一次群组接口——能发就补 `--target group`，不能发就把「群组手动发 + 链接放首条评论」写进操作流程（**这条目前是知识判断，没实测过**）
- [ ] **GA4 属性 ID + 站点装标签许可**：首页 HTML 实测无 `gtag` / GTM / `UA-`，归因链路从源头是断的，得先解决「有没有统计」再谈准不准
- [ ] **「询盘」判定口径**：CF7 提交 / 带特定主题词的邮件 / 人工在台账标记——三选一或组合，定了才能算「投放 → 询盘」闭环（CF7 没装 entries 存储，目前提交不落库）
- [ ] **投放与询盘的关联方式**：UTM `campaign` 跟询盘记录怎么对上（记录落地页？邮件里带来源？人工在台账标数？）
- [ ] **GSC 曝光突破 0**：180 天曝光 0 / 点击 0，页面漏斗会一直是空表；先推进收录（见下方「收录跟踪」）

### 前置条件

- [x] **fitfeverwear.com 域名续费**：已完成（wp-admin 已可用，Google 已抓取文章）
- [ ] **服务器切换**：确认是否已切换到位
- [x] **WordPress 凭据**：wp-admin 账号已拿到；工具用的「应用密码」待生成后填入
- [x] **Google Search Console 凭据**：已配置（gsc_credentials.json，URL 前缀属性）

---

## 🟠 新增方向（11-12 ~ 11-14 聊天记录）

> 详见 [seo/AI-SEO工具（试运行）需求彻底分析_媒体补充版.md](./seo/AI-SEO工具（试运行）需求彻底分析_媒体补充版.md) 第 10 节

- [x] **结构化数据 / Schema / Rich Results**：✅ P1 已实现（2026-11-14）—— Article / FAQPage / BreadcrumbList 自动生成，发布时自动附加到正文；工具 ⑦ 面板可预览与复制
- [x] **产品详情页内容文章化**：✅ P1 已出模板（2026-11-14）—— `templates/fitfeverwear-product-page-template.md`，参考 Gymshark PDP 结构按 B2B 询盘目标改造；实际页面内容待需求方填充
- [x] **场景化内容标准**：✅ 已进 SKILL.md v0.4（2026-11-14）—— 场景矩阵（运动类型 × 人群 × 运动特点），所有产出必须先落场景
- [ ] **播客板块整理** + **博客功能确认**
- [x] **网站技术检查**：✅ P1 已实现（2026-11-14）—— PSI 四分类 + CWV 五项 + JSON-LD 提取 + 内链 404；工具 ⑦ 面板 + CLI `07_tech_check.py`；PSI API Key 已创建并填入配置页第 5 组，**实测通过**（2026-11-14）
- [ ] **数据服务化方案**：按条数订阅 + 月费 399（长期）
- [~] **多渠道架构**（截图实证）：① 采集支持 `engine` / `channels` 参数（google / baidu / bing / naver / facebook / instagram / tiktok），评分表增加「渠道」维度——SerpApi 已支持 200+ 平台 API（含百度/必应/Facebook/Instagram/TikTok），需求方明确「主要 Google SEO FB REDDIT 这些？」，策略为「一个验证通了 再搞另一个」
  - **F1 数据源 ✅（2026-11-14）**：`core.build_dork_queries(channels=...)` 支持 google / facebook / reddit / quora 四渠道，用 `site:` 限定符在 Google 索引里取公开帖，零额外平台额度；FB 群组优先。每条结果带 `platform` / `on_channel`，站外噪音不进选题池。CLI `--channels` + Web ① 面板勾选 + MCP 参数三层同步；实测采到 9 条 FB 群组真实询价帖。**不涉及** Graph API / Reddit API。
  - **F2 评分维度与内容标准 ✅（2026-11-14）**：评分表新增「渠道」列（按来源平台预填 + 下拉校验）与「渠道适配」维度（8 维权重 20/20/20/15/5/10/5/5，从 SEO/GEO 潜力拆 5%）；SKILL.md 新增「渠道内容标准」（Google 博客 / FB 群组·主页 / Reddit / Quora 五份写法 + 4 条渠道选择规则）；③ 生成器 `--channel` 按渠道换文体与字数；⑥ 核查清单按渠道换检查项（不适用项返回 `skip`）。**验证**：真实生成 168 词 FB 群组帖，FB 渠道核查 0 不通过。补丁：SKILL v0.9「数字纪律」——未核实数字留 `[confirm: ...]` 占位，⑥ 新增「行业数字/泛化断言」与「数字无待补占位」两项检查。
  - **F3 进行中（2026-11-14）**：Facebook 主页自动发帖。不依赖凭据的部分已做完——`core.publish_verdict()` 发布前判定（任一检查项 fail 或残留 `[confirm: ...]` 即拦下）、`scripts/09_fb_publish.py` 默认干跑 / 加 `--publish` 才真发、发完写投放台账。**阻塞**：缺 FB 主页 ID + 具 `pages_manage_posts` 权限的 Page Access Token（要过 Meta 应用审核）。另外群组帖无法自动化——Meta Groups API 已不对第三方开放，群组只能手动发（待 token 实测确认）。收尾项见「当前待办 → F3 / F4 收尾」。
  - **F3/F4 共用底座 ✅（2026-11-14）**：UTM 构造（渠道 → source/medium，`google` 自然搜索不加且返回原链）+ 投放台账 `data/placements.xlsx`（渠道/状态 Excel 下拉）+ `scripts/08_utm_tracker.py` + Web ⑧「渠道投放」面板（生成 / 复制 / 登记 / 查台账 / FB 干跑）。
  - **F4 进行中（2026-11-14）**：GSC 页面漏斗（`05_gsc_checker.py --funnel` / ⑤ 面板按钮，按页面给 impressions / clicks / CTR / 排名 + 一句诊断；空结果时回头查 180 天总量以区分「没数据」与「代码坏」）。已实测：站点首页 HTML 无任何 GA4 / GTM / UA 标签，CF7 表单无 entries 存储（询盘只存在于邮箱），GSC 180 天曝光 0。**阻塞**：GA4 属性 ID + 安装许可；「询盘」判定口径（表单 / 邮件主题 / 人工标记）。收尾项见「当前待办 → F3 / F4 收尾」。
- [x] **站点地图提交**（截图实证）：GSC 已提交站点地图 **0 行**，sitemap 插件装了但未提交 → **工具已自动提交** `https://fitfeverwear.com/sitemap.xml` 到 GSC（2026-11-14 流水线验证「已存在」）
- [~] **收录跟踪**（截图实证）：文章已被 Google 抓取（lastCrawlTime 2026-11-14T01:16:40Z）但 `Crawled - currently not indexed`，请求编入索引后仍未收录 → 工具已支持自动查收录 + 效果回填；持续跟踪 + 排查未收录原因

---

## 🟡 迭代计划

### 短期（本周）

1. 完成 custom gift boxes 评分 → 生成 → 发布 → 收录验证闭环
2. 把实操经验回填到 `docs/seo/经验与踩坑.md`

### 中期（本月）

1. 每月复跑 Step ②–④，滚动更新词库
2. 扩展关键词研究到更多品类（fitfeverwear 泳装/运动服）
3. 验证"评论驱动选题"可行性（Reddit / Quora 评论接入）
4. 补网站侧短板：结构化数据 + 详情页内容 + 场景化标准

### 长期（后续方向）

| 方向 | 说明 |
|---|---|
| GA4 接入 | Google Analytics Data API —— 流量、来源、转化漏斗 |
| WooCommerce 订单数据 | 哪些产品真正产生销售和利润 |
| 多平台 SERP | Facebook / Instagram / TikTok / 百度 / 必应 |
| 报告自动化 | 周报 / 月报（GSC + GA4 + 订单） |
| 数据服务化 | 按条数订阅、配额计费 |
| 打包 exe | PyInstaller 单文件分发 |

---

## ✅ 已完成

- [x] Google 关键词研究操作手册 V1.2（31 页，含 5 张实操截图；对齐工具链 8 脚本 + 8 标签）
- [x] custom gift boxes SERP 采集（51 条数据）
- [x] custom gift boxes 选题评分表（46 条候选选题）
- [x] 非洲跨境电商平台功能需求文档 V1.0 / V2.0
- [x] 右上角「待接入项」按钮（2026-11-14）：`/api/setup-status` + `core.setup_status()`，页头右上角黄底深字按钮（hover 变深黄底白字，「N 项待接入」），每次打开站点自动弹一次、点击也能弹窗，内容含 F3/F4 三项外部输入（现状 / 影响 / 怎么接 / 依据），全部就绪自动隐藏；GA4 一项实测首页 HTML（只认加载器，`dns-prefetch` 不算）
- [x] AI-SEO 工具链五步流水线（采集 → 评分 → 生成 → 发布 → 收录检查）
- [x] 自动化流水线脚本 `run_pipeline.py`（①②⑤ 自动执行）
- [x] 妙手 automation 定时任务注册（每周一 09:00，任务名「SEO 流水线周报」，ID `1Casq4el2mNJ6HTlgvtGT`）
- [x] 流水线试跑（2026-11-14）：3 个种子词全部跑通，共采集 158 条数据、生成 139 条候选选题
- [x] serpbase / serper 双数据源配置（配置页可切换）
- [x] 站点 sitemap 插件安装（WP 后台自动维护）
- [x] Google 站点验证（DNS 方式）+ GSC 属性配置
- [x] **P0 Google 闭环**（2026-11-14）：sitemap 自动提交 GSC + Search Analytics 效果数据回填评分表 M–R 列 + 发布后自动登记 URL + CLI③ 接入 SKILL.md + Indexing API 请求收录（代码全部完成；sitemap 提交 / 真实 URL 收录检查 / 回填逻辑已用真实数据验证；Indexing API 授权与实测完成（2026-11-14）：GCP 已启用 + GSC 服务账号 Owner，收录请求提交成功）
- [x] **P1 内容质量**（2026-11-14）：
  - ① md_to_html 增强（表格/引用/图片/有序列表/嵌套列表/代码块）
  - ② 自动核查清单（规则版 + 可选 AI 事实核查），对齐 SKILL Step 4，CLI `06_review_checklist.py`
  - ③ JSON-LD 结构化数据（Article / FAQPage / BreadcrumbList），发布自动附加
  - ④ 网站技术检查（PSI / CWV / Schema / 死链），CLI `07_tech_check.py`
  - ⑤ 详情页内容模板（参考 Gymshark，B2B 适配）
  - 工具新增 ⑦「质量与结构化」面板（核查 / JSON-LD / 技术检查）
