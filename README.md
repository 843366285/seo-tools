# AI-SEO工具（试运行）

> 场景：fitfeverwear.com · 美国市场 · 英文内容
> 目标：Google 曝光（排名 → 展示 → 点击 → 自然流量 → 询盘）
> 方法论：评论驱动选题 · AI 结构化内容 · 数据回流

## 这是什么

一套最小可用的「数据驱动内容生产流水线」，跑通完整闭环：

```
种子关键词
   ↓ ① SERP 采集（dorks 展开 → Google 结果 + People Also Ask）
原始数据表（Excel，含检索式通道列）
   ↓ ② 选题评分（8 维加权 + 渠道列 + Step 6 回填列）
Top 10 选题
   ↓ ③ AI 生成内容（先定渠道：Google 长文 / FB 帖 / Reddit·Quora 回答）
文章初稿（Markdown）
   ↓ ④ 人工核查（事实 + 数据 + 合规）
发布 WordPress
   ↓ ⑤ 查收录 / 排名 / 展示
效果数据（Search Console）→ 回填 ② → 回灌选题
```

> 📖 **面向使用者的完整说明（含真实界面截图 + 操作流程图 + 海报）见 [docs/manual/操作手册.md](docs/manual/操作手册.md)。**

## 两种使用方式

### 方式一：桌面应用（推荐）

```
fitfeverwear-seo-tool/
├── start-desktop.bat   ← 双击它，打开桌面窗口（需已 pip install）
├── start.bat           ← 双击它，用浏览器打开（备选）
├── app.py              # Flask 后端 + Web UI
├── desktop.py          # pywebview 桌面启动器
├── core.py             # 核心逻辑（CLI 与桌面应用共用）
└── web/
    ├── templates/index.html
    └── static/style.css, app.js
```

**启动步骤：**

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 双击 start-desktop.bat（桌面窗口）或 start.bat（浏览器）
```

依赖建议装在**项目内虚拟环境**里——MCP 服务固定用它的解释器，不依赖全局 Python 装了什么：

```bash
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

首次使用需在「⚙ 配置」页填入 API Key（仅保存在本机 config.json）。

**文件下载**：⑦ 文件页点「下载」会弹系统「另存为」对话框，默认定位到下载目录（pywebview 的 `ALLOW_DOWNLOADS` 已在 `desktop.py` 中开启）。

### 方式二：命令行（给技术用）

```bash
# ① 采集 SERP —— 方式 A：给种子词，自动展开成 Google 检索式（dorks）
python scripts/01_serp_collector.py \
  --seed "swimwear manufacturer" --mode standard

# 深度模式：追加 how to / best / vs + 竞品同类页（9 次调用）
python scripts/01_serp_collector.py \
  --seed "swimwear manufacturer" --mode deep --competitor "competitor.com"

# 先看看会发起哪些检索式，不消耗额度
python scripts/01_serp_collector.py \
  --seed "swimwear manufacturer" --mode deep --competitor "competitor.com" --dry-run

# 多平台渠道：把 Facebook 群组帖 / Reddit / Quora 讨论一起采进来
# 默认渠道 google,reddit,quora；每加一个社交渠道多 1–2 条检索式
python scripts/01_serp_collector.py \
  --seed "swimwear manufacturer" --mode standard \
  --channels google,facebook,reddit,quora

# 只采 Facebook（群组优先，再全站兜底）
python scripts/01_serp_collector.py \
  --seed "swimwear manufacturer" --mode plain --channels facebook

# 方式 B：自己给检索式（每行/每个参数一条，优先于 --seed）
python scripts/01_serp_collector.py \
  --queries "swimwear manufacturer" "how to start a swimwear brand"

# ② 生成选题评分表（「渠道」列自动预填，打分列填 1–5，加权分/优先级自动算）
python scripts/02_topic_scorer.py \
  --input data/serp_raw.xlsx --output data/topics_scored.xlsx

# ③ 生成内容（--channel 决定文体：google 长文 / facebook 群组帖 / reddit·quora 回答）
python scripts/03_article_generator.py \
  --topic "how to start a swimwear brand" \
  --keyword "swimwear manufacturer"

# 同一选题写成 Facebook 群组帖（80–200 词、正文不带链接、结尾提问）
python scripts/03_article_generator.py \
  --topic "why small swimwear runs cost more per unit" \
  --keyword "small run swimwear manufacturer" --channel facebook \
  --output data/fb_post.md

# ④ 发布到 WordPress（先 draft）；带 --url 时自动附加 JSON-LD 结构化数据
python scripts/04_wp_publisher.py --file data/article.md --status draft
python scripts/04_wp_publisher.py --file data/article.md --status draft \
  --url "https://fitfeverwear.com/blog/your-article"

# ⑤ 查收录
python scripts/05_gsc_checker.py --url "https://fitfeverwear.com/your-article"

# ⑥ 发布前核查清单（检查项随 --channel 切换）；--ai 追加 AI 事实核查；--json 供程序消费
python scripts/06_review_checklist.py --file data/article.md \
  --keyword "swimwear manufacturer" --paa "Is swimwear manufacturing profitable?"
python scripts/06_review_checklist.py --file data/article.md --ai
python scripts/06_review_checklist.py --file data/fb_post.md --channel facebook
python scripts/06_review_checklist.py --file data/pdp.md --channel product --keyword "yoga leggings"

# ⑦ 网站技术检查（PSI/CWV/Schema/死链/P0 探针；属于工具 ⑥ 面板；PSI 需先配 psi_api_key）
python scripts/07_tech_check.py --url "https://fitfeverwear.com/"
# 站点体检：批量 + 列出所有 sitemap（默认不跑 PSI；--with-psi 才跑，需能访问 googleapis）
python scripts/07_tech_check.py --urls-file data/pages.txt --sitemaps

# ⑩ WooCommerce 产品审计（P0-5/7/8；需先填 wc_consumer_key / wc_consumer_secret）
python scripts/10_wc_product_audit.py
python scripts/10_wc_product_audit.py --status publish --brand fitfever,fitfeverwear

# ⑭ AI 建议层（Screaming Frog「边爬边问 ChatGPT」思路落地；默认只出建议稿，不写回）
python scripts/14_ai_suggest.py alt                  # 产品图缺 alt → AI 起草英文 alt
python scripts/14_ai_suggest.py meta --types post,page,product   # 缺 description → AI 起草 ≤155 字符
python scripts/14_ai_suggest.py inventory            # 老内容盘点：主题聚类 + 合并候选（只读）
# 人工核对草稿（data/ai_suggest/*.json）后才写回：
python scripts/14_ai_suggest.py alt --apply --draft data/ai_suggest/alt_20261206_1638.json
python scripts/14_ai_suggest.py meta --apply          # 走 Rank Math 专用端点 rankmath/v1/updateMeta
```

### 方式三：MCP（让 Claude Code / Codex / 妙手等 agent 直接调用工具）

一次性查询没必要开工具——把采集与审计能力包成 MCP 工具挂给 agent 就行。
入口是 `mcp-server/server.py`：它**不是独立命令行程序**，而是标准 stdio MCP 服务，
由客户端用「解释器 + 脚本路径」拉起，经 stdin/stdout 走 JSON-RPC。

工具清单（参数细节见 [mcp-server/README.md](mcp-server/README.md)）：
采集类 `serper_dorks` / `serper_search` / `serper_collect`（逻辑复用 `core.py`，与桌面工具同一套）；
GSC / 基线 / 评分 / 发布类 `gsc_page_funnel` / `gsc_check_index` / `site_baseline` / `topics_score` / `wp_publish_draft`；
AI 建议类（⑭，均只读出建议稿）`ai_alt_suggest` / `ai_meta_suggest` / `ai_content_inventory`。

**接入（团队成员同法）**：仓库根有模板 [`mcp.client.example.json`](mcp.client.example.json)，
复制成项目根 `.mcp.json`，把两处 `<你的项目路径>` 换成本机 clone 的实际路径即可
（解释器固定用项目内 venv，不依赖全局 Python）：

```json
{
  "mcpServers": {
    "fitfeverwear-serper": {
      "command": "<你的项目路径>/.venv/Scripts/python.exe",
      "args": ["<你的项目路径>/mcp-server/server.py"]
    }
  }
}
```

或用命令添加（路径同样换成本机的）：

```bash
# Claude Code（用项目内 venv 的解释器）
claude mcp add fitfeverwear-serper -- D:/fitfeverwear-seo-tool/.venv/Scripts/python.exe D:/fitfeverwear-seo-tool/mcp-server/server.py

# Codex CLI：编辑 ~/.codex/config.toml
# [mcp_servers.fitfeverwear-serper]
# command = "D:/fitfeverwear-seo-tool/.venv/Scripts/python.exe"
# args = ["D:/fitfeverwear-seo-tool/mcp-server/server.py"]
```

注意：`config.json` 与 `data/` 不入库，新人需自己复制 `config.example.json` 填 Key
（或设环境变量 `SERPER_API_KEY`）；配好 Serper 类工具即可用，GSC / WP 类还需各自凭据。
改完重启客户端，用 `claude mcp list` / `codex mcp list` 验证。

详见 [mcp-server/README.md](mcp-server/README.md)。

### 方式四：自动化流水线（定时任务，无需人工操作）

用 `scripts/run_pipeline.py` 把 ①②⑤ 串起来，配合妙手 automation 定时任务自动执行：

```
每周一 09:00 自动执行：
  ① SERP 采集（每个种子词 → Excel 原始数据）
  ② 选题评分（生成带公式的评分表，「渠道」列已预填，打分列留空待人工）
  ⑤ GSC 收录检查（对 data/published_urls.txt 里的 URL 逐个查收录）
  ⑤+ sitemap 提交（探测站点 sitemap，未提交则自动提交到 GSC）
  ⑤+ 效果回填（拉 Search Analytics 排名/展示/点击 → 回填评分表 M–R 列）
  → agent 读取报告 → 分析结果 → 推送桌面通知
  → 输出汇总报告 data/pipeline/YYYY-MM-DD/pipeline_report.md
```

③ AI 生成 / ④ 发布仍保留人工核查环节（工具不做自动发布）。

**配置种子词**：编辑 `data/pipeline_seeds.json`，每个种子词可单独设 `mode`（plain/standard/deep）和 `gl`/`hl`。

**维护已发布 URL**：在 `data/published_urls.txt` 里每行写一条已发布 URL，下次运行自动查收录。

**手动运行**：

```bash
python scripts/run_pipeline.py                    # 跑全部种子词
python scripts/run_pipeline.py --seed "xxx"       # 只跑指定种子词
python scripts/run_pipeline.py --skip-gsc         # 跳过 GSC 检查
```

**注册定时任务**（妙手 automation）：

```
paw automation create \
  --name "SEO 流水线周报" \
  --prompt "运行 run_pipeline.py → 读取报告 → 分析结果 → 给出行动建议" \
  --rrule "RRULE:FREQ=WEEKLY;BYDAY=MO;BYHOUR=9;BYMINUTE=0" \
  --project-path "D:/fitfeverwear-seo-tool" \
  --delivery-mode desk
```

运行后 agent 会自动执行脚本、读取报告、分析结果，并推送桌面通知。

## 目录结构

```
fitfeverwear-seo-tool/
├── README.md                      # 本文件
├── requirements.txt               # Python 依赖
├── .venv/                         # 项目虚拟环境（MCP 服务固定用它，不入库）
├── config.example.json            # 配置模板（复制为 config.json 填密钥）
├── mcp.client.example.json        # MCP 客户端接入模板（复制为 .mcp.json，把占位路径换成本机 clone 位置）
├── config_store.py                # 客户档案库：多客户配置读写 / 激活切换 / 导入导出
├── app.py                         # Flask 后端 + Web UI（桌面应用）
├── desktop.py                     # pywebview 桌面启动器
├── core.py                        # 核心逻辑（共用）
├── ai_suggest.py                  # ⑭ AI 建议层（alt / meta / 内容盘点，只出建议不写回）
├── start.bat                      # 一键启动（浏览器版）
├── start-desktop.bat              # 一键启动（桌面窗口版）
├── web/
│   ├── templates/index.html       # 前端页面
│   └── static/                    # CSS + JS
├── scripts/                       # CLI 脚本（与 core.py 等价）
│   ├── 01_serp_collector.py
│   ├── 02_topic_scorer.py
│   ├── 03_article_generator.py
│   ├── 04_wp_publisher.py        # 发布（复用 core.md_to_html，支持 --url 自动附 JSON-LD）
│   ├── 05_gsc_checker.py
│   ├── 06_review_checklist.py     # P1-② 发布前核查清单（可选 --ai 事实核查）
│   ├── 07_tech_check.py           # P1-④ 技术检查（PSI/CWV/Schema/死链/P0 探针，支持批量）
│   ├── 08_utm_tracker.py          # 站外投放 UTM 链接生成 + 台账登记
│   ├── 09_fb_publish.py           # FB 发帖（默认干跑，--publish 才发）
│   ├── 10_wc_product_audit.py     # WooCommerce 产品审计（P0-5/7/8，需 WC REST key）
│   ├── 14_ai_suggest.py           # ⑭ AI 建议层 CLI（alt / meta / inventory；--apply 才写回）
│   ├── google_oauth_setup.py      # Google 账户 OAuth 授权（个人账号通道，一次性）
│   └── run_pipeline.py            # 自动化流水线（①②⑤ 定时任务）
├── mcp-server/                    # MCP 服务：把采集 + AI 建议能力暴露给 Claude Code / Codex
│   ├── server.py                  #   serper_dorks / serper_search / serper_collect
│   │                              #   + ai_alt_suggest / ai_meta_suggest / ai_content_inventory（只读）
│   ├── smoke_test.py              #   不耗额度的握手冒烟测试
│   └── README.md                  #   客户端接入配置
├── templates/
│   ├── fitfeverwear-seo-content-SKILL.md       # 标准说明书（唯一事实来源，含场景矩阵）
│   └── fitfeverwear-product-page-template.md   # P1-⑤ 产品详情页模板（Gymshark 结构，B2B 适配）
└── data/                          # 输出目录（自动生成）
    ├── profiles/                  # 客户档案库：<name>.json + active.txt（当前客户）+ _trash/
    ├── backups/profiles/          # 自动备份：<name>-时间戳.json（每次保存/重命名前留旧内容，每档最多 20 份）
    ├── pipeline_seeds.json        # 自动化种子词配置
    ├── published_urls.txt         # 已发布 URL 列表（GSC 检查用）
    ├── ai_suggest/                # ⑭ AI 建议稿：alt_*.json / meta_*.json / inventory_*.json（人工核对后 --apply）
    └── pipeline/YYYY-MM-DD/       # 每次流水线运行输出
```

## 配置密钥

一台机器可管理多个客户，配置以「客户档案」为单位隔离。配置页顶部就是档案栏：下拉切换当前客户，「＋新建向导」引导填写，其余客户互不影响。

### 客户档案与一键生成（推荐）

- **新建向导**：填站点 URL（档案名默认取域名）→ 勾选本次要配的模块（①SERP / ③AI / ④WP / ⑤GSC / ⑥PSI / ⑦WC / ⑧FB）→ 只显示所需字段 → 可先「测试已填项」（不写盘、不消耗额度）→ 「生成配置」一键建好并可选直接启用；也可选「复制已有客户」预填同站点结构。
- **存放**：`data/profiles/<name>.json`，当前激活档案记录在 `active.txt`；根 `config.json` 始终镜像当前激活档案，所以 CLI 脚本（`scripts/*`）与 MCP 服务无需任何改动，切档案即换客户。
- **删除保护**：删除是软删除（进 `_trash/`，可恢复），且至少保留一个档案；删掉当前激活档案会自动切到另一个并同步 `config.json`。
- **交付客户**：「导出」得到该客户完整 JSON；客户单独安装一套工具后，用「导入」上传即可（或在向导里选「复制已有客户」）。导入文件含明文密钥，等同交付物，勿错发。
- **自动备份 / 恢复**：每次保存配置、重命名档案都会自动把旧内容存一份快照到 `data/backups/profiles/`（每个客户最多留最近 20 份）；配置页「备份历史」可查看列表、立即备份、下载，以及「恢复此版」（覆盖当前档案并启用，恢复前会再自动备份一次现状）。删除另有 `_trash/` 回收站兜底。
- **仓库外副本**：配置页「备份包」一键打出 zip（全部档案 + 备份快照 + README），下载后自存到网盘 / 移动硬盘；需要定时自动拷贝时用 `python scripts/backup_sync.py [--dir 目标目录]`（默认 `%USERPROFILE%\fitfeverwear-seo-backups`，可用环境变量 `FFW_BACKUP_DIR` 覆盖），它会在档案变化时写带时间戳的快照并保留 60 天。压缩包与同步目录都含明文密钥，只能放可信位置。
- **首次迁移**：老版本已有的 `config.json` 会在首次启动时自动迁为第一个档案，原有流程无感。

### 手动配置（单客户场景）

复制 `config.example.json` 为 `config.json`，填入：

| 密钥 | 获取地址 | 费用 |
|---|---|---|
| `serp_provider` | ——（配置页下拉） | 选哪家 SERP 数据源，见下节 |
| `serpbase_api_key` | https://serpbase.dev 注册（邮箱即可，免绑卡） | $3 / 10,000 次，额度永不过期 |
| `serper_api_key` | https://serper.dev 注册 | 免费 2500 次（够验证） |
| `deepseek_api_key` | https://platform.deepseek.com | 按量付费，很便宜 |
| `u2_flash_api_key` | 云知声 MaaS 平台（https://maas.unisound.com/） | 新用户有免费额度 |
| `spark_x26_api_key` | 讯飞星辰 MaaS 平台（https://maas.xfyun.cn/modelSquare） | 限时免费 / 限量免费额度 |
| `wp_user` / `wp_app_password` | WordPress 后台 → 用户 → 个人资料 → 应用密码 | 免费 |
| `gsc_credentials_path` | Google Cloud Console 创建服务账号 | 免费 |
| `google_account_email` | 登记的 Google 账户邮箱（GSC / GA4 后台属主账户） | 仅作标识；GSC 调用的实际身份由下面的 OAuth token 决定 |
| `google_oauth_client_path` | Google Cloud Console → 凭据 → 「OAuth 客户端 ID」（桌面应用）下载的 JSON 路径 | 免费；仅首次授权时需要 |
| `google_oauth_token_path` | OAuth token 存放路径（授权后自动生成） | 存在则 GSC 走该账户，否则回落服务账号 |
| `ga4_property_id` | Google Analytics 后台 → 管理 → 媒体资源设置里的 GA4 属性 ID（纯数字） | 免费；fitfeverwear 站为 `566401314`（供后续分析工具拉数） |
| `psi_api_key` | Google Cloud Console 建 API Key 并启用 PageSpeed Insights API | 免费（有配额）；Key 失效时自动用服务账号回落 |
| `gcp_sa_credentials` | GCP 服务账号 JSON 密钥路径（相对项目根，如 `data/gcp-sa-xxx.json`） | PSI 的 OAuth 回落通道；未装 google-auth 时该通道不可用 |
| `proxy` | ——（可选，配置页可填） | 访问 Google 需代理时填，如 `http://127.0.0.1:7897`；留空走系统代理或直连 |

### Google 账户与认证通道

Google API **不接受「邮箱 + 密码」直接认证**，工具链用两条通道：

| 通道 | 凭据 | 说明 |
|---|---|---|
| 服务账号（默认） | `gsc_credentials.json` | 无需人工，已跑通；需在 GSC 属性「设置 → 用户和权限」里把服务账号邮箱加为「用户」 |
| OAuth 个人账号（可选） | `data/google-oauth-token.json` | 站点收录 / 搜索分析 / 未来的 GA4 统一用登记账户；token 本地存储、gitignore、过期自动刷新 |

**当前状态（2026-12-03）：OAuth 通道已启用并实测通过** —— 客户端 “FitFeverwear SEO Tool”（Desktop app）+ token 均已就位，GSC / Indexing / GA4 Data 三条通道都以登记账户身份跑通（明细见经验 §108）。下面步骤仅在 token 丢失 / 过期 / 换账户时重跑：

```bash
# 1. 用登记账户登录 Google Cloud Console，创建「OAuth 客户端 ID」（类型：桌面应用），
#    下载 JSON 存为 data/google-oauth-client.json；
#    并确认已启用 Search Console API / Indexing API / Google Analytics Data API
# 2. 浏览器授权（会弹出 Google 登录页）：
.venv/Scripts/python.exe scripts/google_oauth_setup.py
# 3. 验证：
.venv/Scripts/python.exe scripts/05_gsc_checker.py --url https://www.fitfeverwear.com/
```

未授权、token 缺失或 scopes 不全时**自动回落服务账号**，功能不受影响；查看状态用 `--check`，换账户删掉 token 文件重跑即可。注意：OAuth 账户只拥有 `https://www.fitfeverwear.com/`（URL 前缀属性），`gsc_site_url` 已按此设置；服务账号（`517480735760-compute@developer.gserviceaccount.com`）本身已是该属性的 Owner，回落通道实测可用（`webmasters/v3/sites/{属性}/sitemaps` 200）。

### AI 模型服务商（③ 文章生成）

「⚙ 配置」页可下拉选择四家：

| `ai_provider` | 接口地址 | 模型 | Key 字段 |
|---|---|---|---|
| `deepseek` | `https://api.deepseek.com` | `deepseek-flash`（可切 `deepseek-v4-pro`） | `deepseek_api_key` |
| `u2-flash` | `https://maas-api.unisound.com/v1` | `u2-flash` | `u2_flash_api_key` |
| `spark-x2.6` | `https://maas-api.cn-huabei-1.xf-yun.com/v2` | `spark-x2.6` | `spark_x26_api_key` |
| `custom` | 手动填写 | 手动填写 | `custom_api_key` |

均为 OpenAI 兼容的 `/chat/completions` + Bearer 认证，所选服务商的 Key 互相独立保存，切换时无需重填。

**脏值自愈**：`config.json` 里只有一个共用的模型名 / 接口地址字段，历史上出现过「服务商已切成 A、模型名还留着 B 的」导致 ③ 生成报 `model_not_found` 的情况。现在后端会做归一：旧版本遗留名（如 `deepseek-v4-flash`）自动映射到现名；明显属于别家服务商的模型名 / 接口地址回落到当前服务商预设。用户自己填的自定义模型名和自建网关地址不受影响，原样保留。

选 `deepseek` 时，Model 输入框下方会出现 `deepseek-flash` / `deepseek-v4-pro` 两个快捷标签，点一下即可切换（也可直接在输入框手填其他模型名）。两个模型名均以 DeepSeek 官方文档为准。

**密钥来源**：首次生成 `config.json` 时，会自动从 `~/.workbuddy/models.json` 补全 `u2-flash` / `spark-x2.6` / `deepseek-v4-*` 的 Key（只读这几个 id，其他密钥不读取）；之后一律以 `config.json` 为准，手动清空不会被自动写回。

**测连通性**：每组配置都有「测试连接」按钮，用当前表单参数发一次最小请求验证「是否通」。AI 模型的结果弹窗显示（含服务商 / 模型 / 接口 / 模型回复）；SERP / WordPress / GSC 的结果以绿 ✓ / 红 ✗ 行内显示在按钮旁。SERP 测试会消耗 1 次搜索额度。

### SERP 数据源（① 数据采集）

「⚙ 配置」页可下拉选择两家，各自独立保存 Key，切换时无需重填：

| `serp_provider` | 接口 | 单价 | 免费额度 | 额度过期 |
|---|---|---|---|---|
| `serpbase`（默认） | `POST https://api.serpbase.dev/google/search` | ≈$0.30–0.50 / 千次 | 注册即送（100–500 次，以官网为准） | 永不过期 |
| `serper` | `POST https://google.serper.dev/search` | $1.00 / 千次 | 2,500 次 | 未明确 |

两家都是 `X-API-Key` 头 + POST JSON，返回结构高度相似。`core.serp_search()` 已把两者归一化（统一成 `organic` / `peopleAlsoAsk`），因此下游的 dorks 展开、Excel 落盘、通道标注、MCP 工具都无需区分数据源。SerpBase 用 `status == 0` 表示成功（HTTP 200 不代表成功），且失败的搜索不扣费——这一判断已在适配器里处理。

### 采集渠道（多平台）

`--channels` / ① 面板的「采集渠道」勾选，决定去哪个平台捞内容：

| 渠道 | 值 | 展开的检索式 | 默认 |
|---|---|---|---|
| Google 通用 | `google` | 原词 / `intitle:` / `inurl:` | ✅ 开 |
| Facebook | `facebook` | `"词" site:facebook.com/groups`、`"词" site:facebook.com` | ⬜ 关 |
| Reddit | `reddit` | `"词" site:reddit.com` | ✅ 开 |
| Quora | `quora` | `"词" site:quora.com` | ✅ 开 |

要点：

- **不需要 Facebook Graph API / Reddit API**——渠道靠 `site:` 限定符在 Google 索引里取公开内容，零额外平台成本。Facebook 优先取**群组帖**（B2B 采购方多在群组里发「looking for a manufacturer」这类询价），再用全站检索兜底。
- **搜索引擎会放宽 `site:`**：实测 `"swimwear manufacturer" site:facebook.com` 会混进 Alibaba、Reddit 等站外结果（19 条里 10 条站外）。因此每条 organic 结果都带 `on_channel` 校验列，`extract_topics()` 只保留 `on_channel=True` 的 organic 结果，站外噪音不会进入选题池；PAA 问句不受此限制（问题本身有效）。CLI 保存后会提示站外条数。
- **默认渠道 `google,reddit,quora` 与旧版行为完全一致**（standard 5 条 / deep 9 条）。`plain` 模式下只有显式指定渠道才会展开社交检索。
- 选题评分表的 `source` 列会标明来源渠道，例如 `Facebook 讨论: "swimwear manufacturer" site:facebook.com/groups`。

### 渠道内容标准（② 渠道列 / ③ 生成 / ⑥ 核查）

同一个选题投不同渠道是**完全不同的文体**：Google 上读者带搜索意图能读 1800 词，FB 群组里读者在刷信息流，两句话没说到自己就划走。标准全文写在 [SKILL.md](templates/fitfeverwear-seo-content-SKILL.md) 的「渠道内容标准」，工具按它切换三处行为：

| 渠道 | 字数 | 结构 | 链接 | ③ 生成 | ⑥ 核查重点 |
|---|---|---|---|---|---|
| `google` | 1200–1800 | H2 分节 + FAQ + CTA | 内链占位符 | 长文 | 标题、真实评论、章节结构、FAQ 来源 |
| `facebook` | 80–200 | 一条具体经验 + 结尾提问 | **正文不带**（放首条评论） | 群组帖 | 开场是否广告句、正文有无链接、结尾有无提问 |
| `reddit` | 150–400 | 直接给答案 → 展开 → 承认边界 | 除非被问，不带 | 回答 | 披露身份、链接 ≤1 |
| `quora` | 150–350 | 结论前置 + 分点 + 适用条件 | 最多 1 条 | 回答 | 链接 ≤1、结尾有适用条件 |

- **② 评分表**：新增「渠道」列（按采集来源自动预填，Excel 下拉可改）与「渠道适配」维度（5%，权重从 SEO/GEO 潜力的 5% 拆出）。渠道适配打分看读者状态——同一选题在 Google 有明确搜索意图、在 FB 群组可能没人关心。
- **③ 生成**：`--channel` / 面板下拉决定文体与字数；渠道的写法定式从 SKILL.md 实时读取，改文档即改行为。
- **⑥ 核查**：检查项随渠道切换，不适用的项标「—」（`skip`），不再拿博客标准去判一篇 FB 帖不合格。
- 评分表还加了 1–5 整数校验，避免手填脏数据让加权公式静默算错。

### 数字纪律（未核实数字留 `[confirm: ...]`）

真实生成那篇 FB 群组帖时，模型顺口写了「Most fabric mills won't dye less than 500–1,000 yards per color」——没人核实过的行业数字，发进采购群会被同行当场纠正，账号信誉一次就耗掉。标准写进 [SKILL.md](templates/fitfeverwear-seo-content-SKILL.md)「数字纪律」，工具侧三处配合：

- **③ 生成**：完整规则随系统提示词进（SKILL.md 是唯一来源），用户提示词末尾再压一行 `Numbers: ...`——系统提示词有 5600 字符，模型容易漏掉里面的细节，紧贴着写作指令重复一次的命中率明显更高。
- **占位格式**：拿不准就写 `[confirm: our fabric mill's dye-lot minimum per colour]`，带 `[confirm:` 前缀方便人搜；发布前补真实值或删句，**带占位的稿子不发**。
- **⑥ 核查**新增两项：「无编造价格/MOQ/认证/交期/行业数字」（能抓 `500–1,000 yards` 这类面料用量数字和 `most mills` + 数字这类泛化断言，处在 if/say 假设语境的会标注出来）与「数字无待补占位」（`[confirm: ...]` 未清空）。

效果是实测的：同一个选题，改前写出「Most fabric mills won't dye less than 500–1,000 yards per color」，改后变成「Ask any factory for their dye-lot minimum before you compare unit prices」——行业数字没了，判断方法留下了；仍保留的 `200 yards` 被标为「假设语境」，人只需确认它不是我们的真实数字。


**在线更新**：右上角「检查更新」会 `git fetch` 远端并对比版本。发现新提交时弹窗列出提交清单，点「立即更新」执行 `git merge --ff-only` 拉平代码，随后自动重启应用、页面自动刷新——不需要重新下载或重装。只做快进合并，本地有未推送提交或改动时会直接报错而不擅自处理；`config.json`、`data/`、凭据文件均在 `.gitignore` 中，更新不会覆盖配置与数据。**另有一层字节级更新保护**：合并前后对 `config.json`、GSC 凭据、`data/profiles/`（含 active.txt）、`data/published_urls.txt`、决策/采集登记等用户资产逐字节校验，一旦发现被合并改写或删除，自动从快照还原并在结果中标注（`config_guard.restored`）；正常更新时 `restored` 为空、配置零改动。重启由 `/api/health` 探针确认新进程接管（返回当前运行版本号）后再刷新页面；新进程拉起失败时旧进程会继续提供服务，不会出现「新的没起来、旧的也没了」的真空。`index.html` 引入的 `app.js` / `style.css` 会带上当前提交号（`?v=<commit>`），版本一变缓存即失效，热更新后不会继续读到旧的静态资源。

**有更新自动亮灯**：页面加载时静默检测一次（`silentUpdateCheck`，不弹窗打扰），远端有新提交时「检查更新」按钮自动点亮为琥珀色 + 脉冲光晕，文案变为「发现 N 个新提交」；无更新或检测失败（网络/Git 不可用）时按钮保持原样，静默忽略。手动点击按钮仍走完整检测并弹出更新详情（提交清单 + 立即更新）。按钮状态由 `renderUpdateButton(d)` 统一渲染，自动检测与手动检测共用同一套状态逻辑，避免检测后按钮状态不一致。

**更新目标始终是 `origin/main`**，与当前本地在哪条分支无关。

### 渠道投放：UTM / 台账 / 发帖干跑（⑧）

站外投放贴裸链，GA4 一律记成 Direct 或 Referral，事后分不清是哪个群、哪条帖带来的人。⑧ 面板把「用哪条链接」和「记没记住」做成两个固定动作：

| 渠道键 | `utm_source` | `utm_medium` | 用途 |
|---|---|---|---|
| `facebook` | facebook | group | FB 群组帖（链接放首条评论） |
| `facebook-page` | facebook | page | FB 主页帖 |
| `reddit` | reddit | social | subreddit 回答 |
| `quora` | quora | social | 问答回答 |
| `google` | — | — | 自然搜索，**不加 UTM**（返回原链 + 提示） |

- **UTM 构造**（`core.build_utm_url`）：`utm_campaign` 用选题 slug（小写、空格转 `-`、截断到 60 字符），同一条帖的不同位置用 `utm_content` 区分（`post` / `first-comment` / `answer`）。URL 上已有的 `utm_*` 会被清掉重写，其他参数（如 `?ref=`）原样保留。
- **为什么不给自然搜索链接打 UTM**：Google 排名页本身已经归在 GA4 的 Organic Search，再打 UTM 会被重新归到某个 campaign 下，Organic 数字凭空缩水——等于自己把数据搞坏。站内互链同理。
- **台账**（`data/placements.xlsx`）：日期 / 渠道 / 内容标题 / 目标 URL / 带 UTM 链接 / campaign / content / 帖子 URL / 状态 / 备注；渠道与状态是 Excel 下拉（草稿 / 待发 / 已发 / 失效）。发帖后回填帖子 URL 并把状态改成「已发」——F4 归因只能靠这张表。
- **发帖干跑**（`core.publish_verdict`）：返回 `ready` / `blockers` / `warnings`。规则与 ⑥ 核查同一套，只多做一件判定：**任一检查项 fail、或还有 `[confirm: ...]` 占位，就进 `blockers`，不许发**；其余问题进 `warnings` 由人判断。`scripts/09_fb_publish.py` **默认只判定不发**，加 `--publish` 才真发，且必须在 `config.json` 里配好 `fb_page_id` / `fb_page_token`。
- **群组帖不能自动发**：Meta 的 Groups API 已不再对第三方开放，自动化只覆盖主页帖；群组仍是手动发帖，链接用 ⑧ 生成后贴首条评论。

```bash
python scripts/08_utm_tracker.py --url https://fitfeverwear.com/blog/xxx/ --channel reddit \
  --campaign "Fabric MOQ 11" --record          # 生成 + 登记台账
python scripts/09_fb_publish.py --file data/post.md            # 干跑，只判定
python scripts/09_fb_publish.py --file data/post.md --publish  # 真发（需 Page token）
```

### GSC 页面漏斗（⑤）

⑤ 面板「生成页面漏斗（28 天）」/ `05_gsc_checker.py --funnel`：按 page 维度拉 impressions / clicks / CTR / 平均排名，并按 `FUNNEL_DIAGNOSIS` 给一句诊断（曝光无点击 / CTR 低于 1% / 排名在 20 名外 / 表现正常），结果落 `data/gsc_page_funnel.xlsx`。

表是空的时候先别怀疑代码：GSC 只返回有曝光的页面，接口对空结果给的是空数组。工具会回头再查一次 180 天总曝光——实测本站 180 天曝光 0、点击 0，说明站点还没拿到任何排名，等有曝光这张表自然会有行。

### 右上角「N 项待接入」按钮（点开弹窗看详情）

F3/F4 卡在三项外部输入上（FB 凭据、站点统计、询盘口径）。这些东西不该只写在文档里等人来问，所以页头右上角（「配置就绪」左边）常驻一个**黄底深字**按钮 `3 项待接入`（鼠标移上去变成深黄底 + 白字）：**每次打开站点自动弹一次详情**，同一轮里关掉就不再弹；想再看随时点按钮。弹窗里列三项的现状 / 影响 / 怎么接 / 依据，且三项按 key 分色（Facebook 蓝 / 统计 紫 / 询盘 橙：淡底 + 同色左边条 + 标题同色），状态标签用实色底白字；全部就绪时按钮自动消失，不占位置。

状态不是写死的文案，每项都有判定方式：

| 项 | 判定方式 | 本机实测（2026-11-14） |
|---|---|---|
| Facebook 主页自动发帖 | 读 `config.json` 的 `fb_page_id` / `fb_page_token` 是否都有值 | 缺配置 |
| 站点统计（GA4） | 抓首页 HTML，只认加载器（`gtm.js` / `gtag/js` / `G-` 测量 ID / `UA-`） | 无加载器，只有一条 `dns-prefetch` 提示 |
| 「询盘」判定口径 | 人工决策项，只能标 `pending` | 待定 |

两个判定上的坑（都真实踩过）：

- `dns-prefetch` / `preconnect` 指向 `googletagmanager.com` 只是主题的预取提示，**不代表装了 GTM**。按域名 grep 会得出「已有统计」的相反结论，所以只匹配加载器脚本。
- `G-` 开头的 GA4 测量 ID 必须区分大小写匹配，否则会命中 `g-content` / `g-taxable` 这类 CSS 类名。

## 更新记录

### 2026-12-30 · 🧪 cloud/ 总后台批次 I：本地模拟部署（无 Docker 一键栈 + Superset 兼容 mock）

本机没有 Docker 也能把整套「API + 后台 + BI」点起来。新增 `cloud/deploy/superset/local/mock_server.py`：复用同一套 guest-token（HS256，密钥仍只来自 `SUPERSET_SECRET_KEY`）与 rls 租户隔离，只执行白名单内的**只读**图表 SQL（每日事件数 / 指标日汇总 / 配额日用量），渲染离线 HTML；首次启动自动播种演示仪表盘与三张图表，让 `/v1/bi/embed/<dashboard>` 换回的 iframe URL 可直接打开看到按租户过滤的数据。新增一键脚本 [run-local-stack.ps1](cloud/deploy/windows/run-local-stack.ps1)（双击 `start-local-stack.bat` 亦可）：按序起 mock(8088) → API(8070) → 后台(8099)，带健康检查、PID 日志、`-Stop/-Status/-Migrate`；顺带修正 `run-api.bat`/`run-admin.bat` 的根目录解析（原 `..\\..` 落在 cloud 内导致 `.venv` 与包路径都找不到）。实测端到端：临时开户 → API 签发 iframe URL → mock 返回 200 且只含该租户数据（无 token 401）。回归：全量单元测试 **94/94**（unittest 93 项含新增 [test_local_superset_mock.py](cloud/tests/api/test_local_superset_mock.py) 7 项 + e2e 1 套），admin smoke **60/60**（RBAC 18/18）；库内测试数据归零、内部租户基线已恢复。边界：mock 不是真 Superset，生产仍需 Docker compose（`CloudDomainCheck` 注册与 CLI 路径修复见批次 J）。

### 2026-12-31 · 🔧 cloud/ 总后台批次 J：CloudDomainCheck 注册落地 + 计划任务链路两个真实缺陷修复

把「待提权注册」推进落地并顺手修掉两个会在计划任务里暴雷的缺陷：①`CloudDomainCheck`（04:00）已注册并手动触发退出码 0；非管理员运行脚本不再硬拒绝，改为**跳过已存在任务**（覆盖既有任务会 Access denied，需管理员）。注：「标准用户可新建任务」这一结论在批次 K 复测中被推翻（同环境新建与 `schtasks /create` 均 Access denied），故自启改走 HKCU Run 键兜底（见下）。同时修掉 `$PSScriptRoot`/`$MyInvocation.MyCommand.Path` 在 Windows PowerShell 5.1 的 param 默认值阶段为空导致 `Split-Path` 报错的问题。②`check_custom_domain.py` 的 sys.path 注入误用 `parents[1]`（指向 cloud/ 内层），被计划任务按文件路径调用时必 `ModuleNotFoundError`、退出码 1；改为与其他脚本一致的 `parents[2]`，新增 [test_check_custom_domain_cli.py](cloud/tests/scripts/test_check_custom_domain_cli.py) 2/2（任意 cwd 可导入、`--all-pending` JSON/退出码）。另修复 `test_state_machine.py` 漏清无外键 `events` 导致后续 health_report 孤儿统计失败的问题。③新增 [ensure-pg.ps1](cloud/deploy/windows/ensure-pg.ps1) 作为计划任务动作的**默认前置守卫**（`register-tasks.ps1 -NoEnsurePg` 可关）：先 `pg_isready`，未运行则 `pg_ctl start` 再执行目标任务——本机 zip 版 PG 不自启，曾在机器重启后导致 Cloud\* 补跑全部 Result=1；停库场景实测 wrapper 自动拉起并成功执行（退出码 0）。既有三件套仍是旧直连动作，需管理员跑一次脚本迁移为包装形态（更彻底方案是把 PG 注册为系统服务自启；该缺口已由批次 O 的 `scripts/pg_ready.py` 入口守卫兜底）。回归：28 个脚本/模块全绿，unittest **96 项**（含新增 CLI 回归 2）+ e2e 1 套，admin smoke **60/60**；测试数据归零、内部租户基线恢复。

### 2026-12-31 · 🪜 cloud/ 总后台批次 K：PG 登录自启兜底（计划任务无权时回退 HKCU Run 键）

批次 J 的 ensure-pg 守卫只覆盖「任务触发时 PG 恰好没起」，机器重启后 PG 仍未自启；而把 PG 注册为系统服务需管理员。本批把「用户登录即拉起 PG」做成不依赖任务计划的形态：①[ensure-pg.ps1](cloud/deploy/windows/ensure-pg.ps1) 支持**不传 `-Script`**——确保 PG 就绪后直接退出 0（原来缺少参数直接 throw）。②[register-tasks.ps1](cloud/deploy/windows/register-tasks.ps1) 新增 `CloudPgAutostart`（`-SkipAutostart` 可关）：优先注册「登录触发」计划任务，捕获 `Access denied` 后**自动回退写 HKCU Run 键** `CloudPgAutostart`（当前用户可写，隐藏窗口执行 ensure-pg）。③实测权限复测：本机标准用户**连新建任务都被拒**（`Register-ScheduledTask` 与 `schtasks /create /sc ONLOGON` 均 Access denied，`IsAdmin=False`），所以脚本不再假设「标准用户可建任务」，改为能建则建、建不了降级；四个既有任务保持原样 `[跳过]`（注：该结论已在批次 O 再次复测修正——当前用户可新建/删除/覆盖自己的普通 daily/once 任务，仅三个早期提权注册遗留任务与 `ONLOGON` 不可）。④停库→模拟登录命令端到端：PG 自动拉起、退出码 0；本地栈三端点恢复（mock/API 200、admin 308 跳转正常）。落档：README、cloud/README、deploy/README、功能清单 §10.2、TODO、MEMORY、经验 §184。剩余边界不变：真实 Superset 需 Docker；既有三件套旧直连动作仍需管理员迁移。

### 2026-12-31 · 🔭 cloud/ 总后台批次 L：健康巡检新增「计划任务结果」检查（静默失败告警）

Cloud\* 任务若因 PG 未起等原因失败只会静默留在 LastTaskResult，没有任何告警出口。`health_report.py` 新增 `check_scheduled_tasks`（Windows，读 `schtasks /v /fo CSV` 的 Last Result 列）：默认巡检四项 Cloud\* 任务，任一非 0 即 error；非 Windows / schtasks 不可用时跳过（`ok=None`），可用 `--no-task-check` 关闭。新增单测 3 例（全过/单任务失败/不可读与非 Windows 跳过），本机实测读到 4 任务均 0。回归：26 个测试文件、unittest **101 项**全绿，各验证脚本 exit 0。

### 2026-12-31 · ✅ cloud/ 总后台批次 M（P0-8 验收）：§8 清单全过 + fitfeverwear 内部租户试养

按工单 §8 做正式**实测跑批**并落档 [docs/seo/总后台-P0-验收记录-20261231.md](docs/seo/总后台-P0-验收记录-20261231.md)。跑批结果：db 层 5 脚本（drift_check PASS：17 表 / 13 索引 / 5 CHECK / 2 函数 / 4 开关；跑批前发现 `billing.provider`/`signup.enabled` 两条种子被此前测试清掉，按 0001 迁移默认值补回后转绿）、API 13 模块 73 项 + e2e 20/20、dashboard/storage/health/privacy/seed 脚本全过、四计划任务 `LastResult=0`、PG 登录自启停库拉起闭环；admin smoke **60/60**（列表 20/20、add 17/17、数据抽查 4/4、写操作 1/1、RBAC 18/18）。P0-8 专项：`seed_internal_tenant.py` 幂等预置 `fitfeverwear` 内部租户 + pro 订阅（provider=none）+ owner，后台 `/tenant-detail/`、`/brand/`、`/bi/` 对该租户可访问，BI iframe URL 由 mock 按该租户 rls 渲染。全量回归：26 个测试文件 exit 0、unittest 合计 101 项。验收后基线恢复：tenants/users 1/1、licenses/subscriptions 0/1、孤儿事件 0、admin 口令还原 `check_password_hash` match=True。剩余门控：真实 Superset 需 Docker、Paddle/Stripe/S3/SMTP 为占位/降级、旧三件套任务动作迁移与 PG 服务化仍需管理员。

### 2026-12-31 · 🛟 cloud/ 总后台批次 N：后台引擎 pool_pre_ping（PG 重启不再瞬时 500）

验收跑批时实测到一个真实可靠性缺陷：PG 重启/维护后，后台 Flask-SQLAlchemy 连接池里留着已死连接，第一个请求直接 500（`server closed the connection unexpectedly`，admin 日志可见），虽随后自愈但运维窗口内会误报。修复：[cloud/admin/app.py](cloud/admin/app.py) 增加 `SQLALCHEMY_ENGINE_OPTIONS={"pool_pre_ping": True}`——取用连接先探活，坏连接丢弃重连；新增 [test_app_config.py](cloud/tests/admin/test_app_config.py) 锁住配置与连接池 `_pre_ping` 状态。实测闭环：起本地栈 → `/login` 预热池 → `pg_ctl stop/start` 重启 PG → 再请求 `/login` **200**（修复前同场景首请求 500）。全量回归：**27 个测试文件 exit 0、unittest 合计 102 项**（新增 1 项）；库内基线恢复 tenants/users 1/1、孤儿 dedup 已清。

### 2026-12-31 · 🛡️ cloud/ 总后台批次 O：计划任务 PG 就绪守卫（Python 兜底）+ 挂起修复 + 看板用例基线解耦

三件套遗留计划任务（`CloudPartitionMaintenance`/`CloudAggregateDaily`/`CloudBackupRestoreCheck`）是早期经提权注册的，当前标准用户 ACL **拒绝覆盖/删除**（只能导出 XML 备份），无法刷成 `ensure-pg.ps1` 包装动作；`ONLOGON` 触发任务同样不可创建。本批改为在 Python 侧兜底：新增 [pg_ready.py](cloud/scripts/pg_ready.py)——仅 Windows 生效，先 `pg_isready` 探测，未运行则 `pg_ctl start -w` 拉起后复查；非 Windows / 找不到二进制静默返回 False（绝不抛错阻断业务）。已接入 `partition_maintenance`、`aggregate_daily`、`backup_restore_check`、`check_custom_domain` 四个脚本入口（`parse_args` 之后、`connect` 之前）。**修复挂起缺陷**：`pg_ctl start` 会派生 postgres 服务进程，若用 `capture_output=True` 捕获输出，服务进程继承管道句柄会让 `subprocess.run` 一直等 EOF（实测停库运行 3 分钟超时）；改为 `stdout/stderr=DEVNULL`。实测：停库 → `python cloud/scripts/pg_ready.py` exit 0、5.1s 拉起且 `pg_isready` accepting；再跑 251ms；停库 → `partition_maintenance.py --dry-run` rc=0、5.5s 自动拉起后正常执行——遗留任务即使动作未迁移也能自愈。四脚本冒烟全 rc=0（聚合/分区/域名直接跑；备份完整 dump+restore `ok:true`，`--skip-dump` 用陈旧 dump 报计数不一致属预期语义）。新增 [test_pg_ready.py](cloud/tests/scripts/test_pg_ready.py) 5/5。附带修复 [test_service.py](cloud/tests/dashboard/test_service.py)：原用例断言全局绝对值（漏斗付费=1、转化 trial/paid=1），预置内部 dogfood 租户后必然误报；改为**造数前抓基线快照、按增量断言**，任何基线下可重复。回归：**28 个测试文件 exit 0、unittest 合计 107 项**；drift_check PASS；e2e 20/20；admin smoke 维持 **60/60**（本批未改 admin 运行时）。基线恢复 tenants/users 1/1、licenses/subscriptions 0/1、events/daily_metrics/ingest_dedup/quota_daily 全 0、孤儿 0、`sys_flags` 种子齐全。**权限口径修正**：本机标准用户可新建/删除/覆盖自己创建的普通（daily/once）任务，但不可覆盖/删除上述三个遗留任务、也不可创建 `ONLOGON` 任务；`register-tasks.ps1` 现为 `-Force` 刷新 + 失败告警保留原任务，HKCU Run 键继续承担登录自启。

### 2026-12-31 · 🕐 cloud/ 总后台批次 P：健康巡检新增时钟漂移检查（闭合工单 §10.4 验收③）

《P0 建库工单》§10.2 限制 9 / §10.4 验收增量③要求「部署验收含时钟检查」，此前无任何实现。本批在 [health_report.py](cloud/scripts/health_report.py) 新增 `check_clock`：用「往返中点」估计本机与数据库时钟偏差（`drift = |t1 - (db_now + rtt/2)|`），超过阈值（默认 5s，`--clock-drift-seconds` 可调）即 error，`--no-clock-check` 可关。事件时间戳、License `exp`、支付对账与 TLS 校验都依赖时钟一致。本机实测偏差 18.1ms（RTT 7.7ms）。新增单测 3 例（阈值内 / 数据库慢 30s 报警 / 读不到时钟报错），`test_build_report_shape` 期望集合加入 `clock`。回归：**28 个测试文件 exit 0、unittest 合计 110 项**（107+3）；drift_check PASS；基线恢复 tenants/users 1/1、licenses/subscriptions 0/1、events/daily_metrics/ingest_dedup/quota_daily 全 0、flags 齐全。附带修正工单 §10.3 一处过时结论（`pg_ctl -w` 挂起实为管道继承所致，守卫以 DEVNULL 方式实测 5.1s 正常返回）。落档：README、cloud/README、功能清单 §10.4 与硬门槛、TODO、MEMORY、经验 §190。

### 2026-12-31 · 🔐 cloud/ 总后台批次 T：developer 只读角色开放（P3 观察项收口）

`cloud/README.md` 的 P3 观察项「developer 后台角色开放」在本批落地。[roles.py](cloud/admin/roles.py) 权限矩阵新增 `developer`：`ROLE_MATRIX` 通配 `* = READ`（全部业务视图 can_list/can_show，随新视图自动扩），`SPECIAL_GRANTS` 另给 `DashboardView` 只读看板；**不含任何写动作**，也不给 `LicenseKeyView`/`BrandView`/`BIEmbedView`/`TenantDetailView`/`AuditView`。选择只读而非可写，是为了让开发/排查有全局可见性而不扩大变更面；F.A.B. 权限点模型（动作×视图类名）天然支持该粒度，`sync_roles` 幂等只增不减使新视图自动落入通配。新增 [test_roles_matrix.py](cloud/tests/admin/test_roles_matrix.py) 2 例：断言 developer 覆盖全部业务视图的只读权限、无 add/edit/delete、可看 DashboardView、不可访问 LicenseKeyView，且 `sync_roles` 二次调用 added=0。[smoke.py](cloud/tests/admin/smoke.py) RBAC 账号由四角色扩为五角色，新增 developer 7 条越权断言（用量/聚合/看板 200，发卡/签发/品牌页/公钥页 403）。实测 admin smoke **67/67**（RBAC 25/25）；全量回归 **cloud/tests 29 个测试文件 exit 0、unittest 合计 119 项**（根级 tests/smoke 7 + client 24 亦 exit 0，合计 150）；drift_check PASS；基线恢复 tenants/users 1/1、licenses/subscriptions 0/1、事件/dedup/branding 全 0、孤儿 0。落档：admin/README、cloud/README P3 行、功能清单 §6.2 与硬门槛、TODO、验收记录、MEMORY、经验 §194。

### 2026-12-31 · 🌐 cloud/ 总后台批次 S：私有部署自定义域名 DNS 自动校验落地

此前 [私有部署 README](cloud/deploy/private/README.md) 明确写着「自动 DNS 校验未实现，属已知边界」——底层能力（`branding.check_custom_domain` / `refresh_domain_status`、TXT `_ffverify.<domain>`）其实已具备，缺的是**写入流程的自动调用**。本批给 [whitelabel_apply.py](cloud/scripts/whitelabel_apply.py) 增加 `--verify-domain`：写入租户品牌/域名后立即做 DNS TXT 校验并回写 `domain_status`（审计 `tenant.domain`），退出码 verified=0 / pending=2（TXT 未配）/ failed=3（值不匹配或解析异常）；不带该参数时行为不变（域名保持 pending）。依赖 `dnspython` 显式补进 [requirements.txt](cloud/requirements.txt)。实测闭环：临时租户真实 DNS 跑 `example.com` → rc=2 + `detail: NXDOMAIN`；mock 命中 token → rc=0 且 `verified_custom_domain` 输出；`--verify-domain` 缺 `--tenant-id` 被 argparse 拒绝（rc=2）。新增单测 2 例（verified / pending）。回归：**28 个测试文件 exit 0、unittest 合计 117 项**（115+2）；drift_check PASS；基线 tenants/users 1/1、licenses/subs 0/1、事件/dedup 全 0。落档：private README/env 示例、cloud/README、TODO、功能清单 §6.6 与硬门槛、验收记录、MEMORY、经验 §193。

### 2026-12-31 · 📡 cloud/ 总后台批次 R：健康巡检新增登录自启检查（autostart）

批次 Q 暴露「Run 键被抹掉却无人知晓」——登录自启是「重启后自动恢复」（工单 §10.4 验收①）的唯一用户级载体，却不在任何巡检里。本批给 [health_report.py](cloud/scripts/health_report.py) 增加第 12 项 `autostart`：Windows 下用 `winreg` 读 `HKCU\...\Run` 的 `CloudPgAutostart`/`CloudLocalStack`，任一缺失即 error（提示可用 `register-tasks.ps1` / `run-local-stack.ps1 -Autostart` 补登）；非 Windows / 不可读时跳过（`ok=None`），`--no-autostart-check` 可关。新增单测 5 例（全在 / 缺失 / 不可读 / 非 Windows / 真实注册表读取），本机实测两个自启项均读到（`detail：2 个登录自启均已登记`）。回归：**28 个测试文件 exit 0、unittest 合计 115 项**（110+5）；drift_check 补种子后 PASS。落档：README、cloud/README、TODO、功能清单 §10.4 与硬门槛、工单 §10.4、验收记录、MEMORY、经验 §192。

### 2026-12-31 · 🔄 cloud/ 总后台批次 Q：本地栈登录自启（闭合工单 §10.4 验收①）+ 修复 New-Item -Force 清空 Run 键

工单 §10.4 验收增量①「Windows 重启后服务自动恢复」此前只落到 PG 一侧（`CloudPgAutostart`），mock BI / API / 后台三件套仍需手工启动。本批给 [run-local-stack.ps1](cloud/deploy/windows/run-local-stack.ps1) 增加 `-Autostart` / `-NoAutostart`（HKCU Run 键 `CloudLocalStack`，隐藏窗口执行本脚本）与 `-Status` 的 `autostart registered=<bool>`；启动循环加**幂等守卫**（已在运行的服务跳过，PID 不变）。排查中发现一个会破坏用户机器的缺陷：脚本原来无条件执行 `New-Item -Path $RunKey -Force`，而 **`-Force` 在键已存在时会把整个 Run 键连同其中所有值重建清空**——每次运行（含只读的 `-Status`）都会抹掉 `CloudPgAutostart`/`CloudLocalStack`，这正是「登记后 Status 恒为 False」的真因（对照实测：直接 `Set-ItemProperty` 写入可跨进程持久，排除沙箱回滚）。修复为仅 `Test-Path` 不存在时建键，并已把被误删的 `CloudPgAutostart` 按 `register-tasks.ps1` 原格式恢复。验证闭环：`-Autostart` → **独立进程** `-Status` 读到 `registered=True`、`reg query` 双值并存 → `-NoAutostart` 移除（查无该值）→ 重新登记再读 True。本批未改 Python，回归维持 **28 个测试文件 exit 0、unittest 110 项**。落档：README、cloud/README、TODO、功能清单 §10.1、工单 §10.4、验收记录、MEMORY、经验 §191。

### 2026-12-30 · ⏰ cloud/ 总后台批次 H：域名批量校验计划任务 + 租户侧 BI 嵌入签发 API

在批次 G 基础上继续收口两项可本地落地的能力。**§6.6**：`scripts/check_custom_domain.py` 新增 `--all-pending` 批量模式（遍历所有未 verified 的自定义域名，逐个 `refresh_domain_status` 回写并审计，退出码 0 全绿 / 2 仍有 pending / 3 出现 failed），`register-tasks.ps1` 增加 `CloudDomainCheck` 04:00 任务（当时未注册，已由批次 J 落地）。**§6.7**：新增共享模块 `cloud/bi/embed.py`（基址 / 白名单 / iframe URL 拼装，后台页与 API 共用），新增租户侧端点 **`GET /v1/bi/embed/<dashboard>`**——License Bearer 鉴权，RLS 强制绑定该 License 的 `tenant_id`（不接受客户端传租户），仪表盘必须在 `sys_flags superset.dashboards` 白名单内；错误码 `missing_license` 401 / `bi_secret_missing` 503 / `bi_not_configured` 409 / `dashboard_not_found` 404。实测：起 API 8070 + 环境密钥，真实 License 换回带 `guest_token` 的 iframe URL，载荷 rls 含 `tenant_id = '<uuid>'`；无 Auth 401。回归：全量单元测试 **87/87**（新增 test_bi_embed_api 5）；admin smoke **60/60**；`/bi/` 与 `/bi/embed/<uuid>` 重构后仍 200。修复一处隐藏缺陷：`configured_dashboards` 原用 `json.loads(row[0])`，但 psycopg 对 jsonb 列直接返回 Python 对象，导致已配置清单恒为空（后台页此前未触发该路径）。剩余边界：真实 Superset 服务仍需 Docker（`CloudDomainCheck` 已由批次 J 注册）。

### 2026-12-30 · ✉️ cloud/ 总后台批次 G：邮箱验证投递 + Google OAuth + 域名校验/平台品牌页（实现型缺口收口）

在批次 F 基础上补齐 [功能清单](../docs/seo/总后台-功能实现清单.md) 剩余实现型缺口。**§8.1 邮箱验证**：迁移 `0007_signup_verify`（一次性 `signup_tokens`）+ [cloud/notifications.py](cloud/notifications.py)（Log/SMTP 可插拔后端，`SMTP_HOST` 即启用、失败降级）+ `signup.verify_email` 开关——开启后注册只落 token 并发激活链接，`GET /v1/signup/verify?token=` 消费后才开 trial 账户（重放 409、过期 410、非法 400/404、发信失败 502）。**Google OAuth**：[cloud/oauth.py](cloud/oauth.py) 用 `google-auth` 验签 id_token（aud/email_verified），`GOOGLE_OAUTH_CLIENT_ID` 未配置仍回 501；邮箱路径与邀请码路径共用 `open_account`。**§6.6 补充**：迁移 `0008_add_verify_token`，换域名即换发 TXT 令牌并重置 pending；`branding.check_custom_domain/refresh_domain_status` + CLI `scripts/check_custom_domain.py`（`_ffverify.<domain>` DNS TXT 持有证明，退出码 0/2/3）；后台新增「系统/平台品牌」页 `/brand/`（超管/ops 编辑 `brand.*`，support/finance 403）。回归：全量单元测试 **82/82**（新增 test_signup_verify 7、test_oauth 4、test_domain_verify 5）；admin smoke **60/60**（列表 20、add 17、数据抽查 4、写操作 1、RBAC 18，含 `/brand/` 权限四用例）；实测 `/brand/` POST 写入并还原。关键坑：`interval '%(ttl)s hours'` 占位符类型推断失败须改 `make_interval(hours => %(ttl)s)`；F.A.B. 模板没有 `csrf_token()` 全局，需 `flask_wtf.csrf.generate_csrf` 手动传；`flags` 缓存是进程级全局，测试模块间会串味（tearDown 必须复位开关并 rollback）。剩余边界不变：真实 Superset/compose、公网自定义域名、真实 Paddle/Stripe/S3 需外部环境。

### 2026-12-30 · 🏷️ cloud/ 总后台批次 F：白标/私有部署 + Superset BI 嵌入集成（P3 收口）

完成清单 §6.6、§6.7，非 P3 与 P3 条目全部勾完。**§6.6 白标**：迁移 `0006_whitelabel` + [cloud/branding.py](cloud/branding.py)（平台 `sys_flags brand.*` + 租户级 `tenant_branding` 合并 effective，域名未 verified 不对外）、公开 `GET /v1/brand`、后台「白标品牌」视图（ops 写/support 只读/finance 无）、私有部署套件 `cloud/deploy/private/`（env 样例、README、`scripts/whitelabel_apply.py`）。**§6.7 BI**：[cloud/bi/guest_token.py](cloud/bi/guest_token.py)（HS256 guest JWT，密钥仅环境读取且 ≥32 字节）+ `/bi/`、`/bi/embed/<dashboard>?tenant_id=` iframe 承载页（rls 注入 tenant 过滤）；本机实跑只读角色 `setup_bi_reader.py`——`bi_ro` 仅 4 张表 SELECT，INSERT/UPDATE/DELETE 均 `InsufficientPrivilege`；Superset 栈/配置/文档在 `cloud/deploy/superset/`（真实服务需 Docker，本机未运行，属已知边界）。回归：`test_branding` 5/5、`test_bi_token` 6/6、admin smoke **56/56**（列表 20、add 17、数据抽查 4、写操作 1、RBAC 14）；运行时登录实测 `/bi/`、embed 200 且 token 载荷正确。导航见 [cloud/README.md](cloud/README.md)。

### 2026-12-29 · 🧾 cloud/ 总后台 P2 批次 E：订阅支付闭环 + 席位/租户/审计 + 自助门户（回归全绿）

在既有 `cloud/` 子工程完成 [功能清单](../docs/seo/总后台-功能实现清单.md) §2.5/§3.3/§4/§5.5/§6.3~6.5/§8.1，并修复一处后台首页缺陷。**支付**：`PaymentProvider` 接口 + Paddle/Stripe adapter（HMAC 验签原始 body、金额 bigint 分）、`/v1/billing/webhook/<provider>`（off→409、验签失败→401、未知订阅记日志回 200）、`state_machine.roll_period`、dunning 扫描与对账 CLI（`renewal_sweep.py`/`reconcile_billing.py --fix`）、退款与纯手动激活/延期服务、后台订阅 actions（手工激活 / 升级为 Pro）。**运营**：额度预警 `quota.warning`（阈值 flag、派生 event_id 幂等）、成员三角色（至少一名 owner 不变量）、租户档案页 `/tenant-detail/<uuid>`（含 profile 平移）、审计导出 CSV/JSON + 全表写操作审计钩子。**自助门户**：`signup.enabled` 开关 + `POST /v1/signup`（邮箱或邀请码必填其一；Google OAuth 预留 501），两种模式共用 `open_account` 唯一开户原子流程。回归红线全绿：api 测试 billing 11/11、signup 7/7、change_plan 3/3、members 2/2、tenants 3/3、device_limit 4/4、quota_alert 4/4；admin smoke **54/54**（列表 19、add 16、数据抽查 4、写操作 1、RBAC 14）；dashboard service/view、db 脚本、storage 11/11、health 7/7、privacy 2/2、seed 1/1 全过；库内合成数据归零。关键坑：F.A.B. BaseView 菜单 `default_view` 必须指向**无参**路由，否则首页 `BuildError` 500（TenantDetail/AuditExport 已补 index 路由）；邀请码有效期判定须用 PG `now()`，Python 时钟亚毫秒偏差会偶发误判 expired。**§10.2 调度注册经授权提权完成**：Windows 任务计划三件套已注册并核验 `Ready`——`CloudPartitionMaintenance` 01:30 / `CloudAggregateDaily` 02:00（--recheck-days 3）/ `CloudBackupRestoreCheck` 03:00；注册中发现并修复 `register-tasks.ps1` 两处缺陷（`-Root` 默认只上溯两级致 `.venv`/`cloud\scripts` 错位；`New-ScheduledTaskAction -Argument` 内联反引号写法被解析成模块加载报错，改显式 `$arg`）。导航与验收命令见 [cloud/README.md](cloud/README.md)。

### 2026-12-28 · 🖥 cloud/admin 总管理后台骨架（Flask-AppBuilder 集成 POC）

落地「用活跃开源项目省后台 UI/RBAC 工作量」的第一步：新增 [cloud/admin/](cloud/admin/)，基于 **Flask-AppBuilder 5.3.1**（BSD-3，**依赖集成、不 fork 源码**，跟随上游迭代）+ AuthDB 平台账号体系；`modelviews.py` 从 PG 反射 schema v1（automap，零 ORM 手写），把租户/客户账号/订阅/支付单据/回调流水/License 台账/邀请码/审计日志等 13 张表接成菜单分组后台（运营数据 / 订阅与支付 / 授权与试用 / 系统）。`fab_init.py` 以 cloud_migrator 建 `ab_*` 元数据并创建管理员（仅首次），应用运行仍走 cloud_app 最小权限。实测登录 + 全列表页 **19/19 通过**（[cloud/tests/admin/smoke.py](cloud/tests/admin/smoke.py)）。已知限制：F.A.B. 内置转换器不识别 UUID/JSONB/INET/CITEXT（列表可展示，搜索/写表单待 P1 补自定义转换）；写操作尚未按平台五角色裁剪。方案与坑见 [cloud/admin/README.md](cloud/admin/README.md)。

### 2026-12-28 · ☁️ cloud/ 数据底座运维闭环：分区归档 / 聚合对账 / Webhook 状态机 / 备份演练（P0-3~P0-7）

在 P0-2 schema v1 之上补齐四项领域能力与三个可调度运维脚本，五个 `cloud/tests/db/*` 验证全绿（均可重复运行自清理）：**分区与归档** `partition_maintenance.py`（建次月分区、`DETACH` 归档为 Python 流式 csv.gz、行数回读校验、超期 dedup 清理；有 default 分区时自动降级普通 DETACH）；**聚合对账** `aggregate_daily.py`（同事务 DELETE+INSERT 重跑安全、FULL OUTER JOIN 比对、outcome T+3 重算、`--twice` 自检）；**计费域** `billing/webhook.py` + `state_machine.py`（`subscription_events` 幂等登记 → `invoice.paid`/`payment_failed`/retry/cancel 状态机，License `GREATEST` 防叠加、宽限期链路，全程审计）；**开关读取层** `flags.py`（`sys_flags` TTL 缓存 + 默认值兜底）；**备份恢复演练** `backup_restore_check.py`（pg_dump → 临时库 restore → smoke → DROP，报告含 RTO；实测 53KB dump / restore 0.53s / 16 表计数一致）。导航与账号授权见 [cloud/README.md](cloud/README.md)。剩余：P0-8 验收、`contract/v1-openapi.yaml` 冻结、任务计划程序调度注册。

### 2026-12-28 · 🔐 cloud/ 总后台 P1 批次 A「授权闭环」落地（e2e 20/20）

在既有 `cloud/` 子工程上完成 [功能清单](../docs/seo/总后台-功能实现清单.md) A2 段全部条目：契约冻结 [contract/v1-openapi.yaml](cloud/contract/v1-openapi.yaml)；License 域（Ed25519 JWT 签发/校验/吊销 + 域名白名单 + 台账宽限）；`quota_daily` 实时账本与 `/v1` Flask API；plans 种子迁移；邀请码服务（生成/核销开户/防滥用/归因）。端到端实测 [e2e_license_quota.py](cloud/tests/api/e2e_license_quota.py) **20/20 通过且可重复**（签发→verify 白名单 403/宽限 readonly/超宽限/吊销→ingest 幂等重放→额度 used/left→打满 left=0→邀请码四类防滥用）。导航与验收命令见 [cloud/README.md](cloud/README.md)。

### 2026-12-28 · ☁️ cloud/ 总后台数据底座落地（P0-1 收尾 + P0-2 schema v1）

新增 `cloud/` 子工程（总后台云端数据底座，不触碰 core/app/MCP/打包），对应 [总后台-P0-建库工单](docs/seo/总后台-P0-建库工单-20261227.md)：本机 PostgreSQL 16.16（zip binaries，全 D 盘）就绪并建 `cloud_dev` 库；数据库账号三档最小权限（`postgres` 运维 / `cloud_migrator` 迁移 DDL / `cloud_app` 仅 DML，已实测越权建表被拒）；Alembic + `0001_schema_v1`（工单 §2 全量 DDL，17 表含 events 月分区父表与 default 兜底、`ingest_dedup` 全局幂等、`sys_flags` 种子开关），`sql/00~07` 人读基准同步入库。验证全过：全新空库升级成功、`tests/db/drift_check.py` 零漂移、并发 100 次同 event_id 重放 events/dedup 各 1 行、未建分区事件落 `events_default`、downgrade→upgrade 循环可重复。导航见 [cloud/README.md](cloud/README.md)。

### 2026-12-09 · 🏷 v1.2.0 发版：Reddit 增长 + URL 绑定闭环 + 复核台工作台

本版汇总四项能力。Git 用户点右上角「检查更新」即可快进升级；exe 用户请重新下载。

- **⑰ Reddit/FB 社群增长**：截流候选 / AI 标题改写 / 回复与首帖草稿 / 引用审计 / 引蜘蛛清单 / FB 群帖；Web「🚀 Reddit 增长」Tab + CLI `scripts/20_reddit_ops.py`；MCP 扩至 18 工具（`reddit_*` ×3、`fb_group_*` ×2）。产物只落 `data/reddit/`，发布一律人工。
- **选题↔URL 绑定闭环**：`_canon_url` 规范化 + 绑定/解绑/忽略/智能推荐；评分表新增「历史表现/表现修正」反哺优先级；`request_indexing` 支持 `URL_DELETED`；批量收录/未收录清单接口。修复 www./非 www. 异体导致回填长期 0 条。
- **复核台 + 行动队列 + AI 三助手**：✅ 复核台（七类待办聚合）、🎯 行动队列、AI 评分预填（只填空）、一键成稿 / 旧文更新（只落 WP 草稿）；顶栏 🎮 示例模式 / 🧭 流程图按钮与只读 `/manual` 页；AI 网关 429/5xx 退避重试。
- **打包与手册**：`docs/manual/` 入库并随 exe（`.gitignore` 例外 + spec `datas`），操作手册 md/Word、MCP 手册（18 工具）、首次搭建指南齐备；海报压缩至 256 色（约 472KB）。

### 2026-12-09 · 🚀 新增《首次搭建指南》：工具 + MCP-Server 一次搭好（小白向）

新增 `docs/首次搭建指南.md` + `docs/首次搭建指南.docx`（7 页，含面板截图）：面向第一次接触的同学，六步走完「前置检查 → 建 venv → 填最小密钥集 → 启动面板 → 接入 Claude Code/Codex/妙手（含 .mcp.json 模板改写、smoke_test SMOKE OK、对话实测一句）→ 第一次真实使用」+ 自检清单 + 常见问题；Web 顶栏「❓ 帮助中心」列表首位新增「🚀 首次搭建指南」，引导语改为「① 搭建指南 → ② 配置向导 → ③ 操作手册」；`docs/manual/操作手册.md` 顶部加指引；MCP 手册 docx 第二章插入同款高亮提示（XML 解包改写 + pack `--original` validated=true，Word 导出 PDF 11 页）。

### 2026-12-09 · 🔌 MCP-Server 手册完善（18 工具 + Reddit/FB + Web 协同）

`docs/MCP-Server安装与使用手册.docx` 更新重排（版本 2026-12-09）：工具清单由 **13 → 18**，补齐 `reddit_prospects / reddit_title_suggest / reddit_spider_checklist / fb_group_roster / fb_group_draft` 五个增长工具；新增「使用示例（含 Reddit/Facebook 增长）」与「与 Web 面板协同（复核台/行动队列、绑定智能推荐与一键忽略、AI 评分预填、批量请求收录、旧文更新工作台、一键成稿、站点清单同步、🧭 流程图按钮、每日晨会 automation、demo 边界）」两章；排障补充 PSI 超时、AI 429 退避、demo 403。复用旧手册 3 张截图 + 流水线图，共 4 图 11 页，office_tool pack validated=true，旧文件备份 `data/backups/`。

### 2026-12-09 · 📄 操作手册同步输出 Word 版（docs/fitfeverwear-seo-tool-操作手册.docx）

按需求把最新操作手册落成 **Word 排版版**：`docs/fitfeverwear-seo-tool-操作手册.docx`（封面海报 + 自动目录 + 8 张界面截图/流程图 + 安全边界表 + 逐 Tab 操作 + 排障 + 速查，共 13 页）。源内容以 `docs/manual/操作手册.md` 为准，docx 由 docx-js 一次性生成并过格式校验（office_tool pack validated=true），旧文件备份在 `data/backups/`。帮助中心条目同步改为「Word 版 docx」；MCP-Server 手册内容与本次改动无关，未改动。

### 2026-12-09 · 🧭 顶栏新增「流程图」按钮（一键打开流程图页）

顶栏右侧新增 **🧭 流程图** 按钮：点击在新窗口打开 `/manual` 只读展示页，大图呈现五步流水线 + 效果回填飞轮 + 智能化支撑，页内可跳转下载完整操作手册与封面海报。配套新增只读路由 `GET /manual`、`GET /manual/assets/<图片>`（防路径穿越），帮助中心手册列表同步置顶最新 md 手册。

### 2026-12-09 · 📖 操作手册 v1（截图 + 流程图 + AI 海报）

新增 [docs/manual/操作手册.md](docs/manual/操作手册.md)：按「启动 → 总览/复核台 → ①采集 → ②评分（AI 预填）→ ③生成（一键成稿）→ ④发布 → ⑤收录（批量请求）→ ⑦文件（同步/绑定/忽略）→ ⑨AI（alt/meta/旧文更新）→ 每日 automation」组织，嵌入 **9 张真实界面截图**（`docs/manual/assets/`）、一张**操作流程图**（五步流水线 + 效果回填飞轮 + 智能化支撑，另附 mermaid 源码）与一张 **AI 生成封面海报**；含安全边界、排障表、数据文件/API 速查。

### 2026-12-09 · 🚀 递活化：一键成稿 + 站点清单同步

把「人找活」进一步变成「工具递活」，两处新入口：

1. **🚀 一键成稿**（③ 文章生成面板）：自动列出评分表里还没发布过的选题（当前未评分时按行序，建议先跑一次 AI 评分预填），勾选批量生成 Google 长文草稿到 `data/article_drafts/`；通读核对后一键「存为 WP 草稿」，**不直接发布**。
2. **🔄 站点清单同步**（⑦ 文件面板）：从 Rank Math sitemap 一键拉取全部已发布 URL 到 `published_urls.txt`（只增不删），并可幂等回填评分表空白的「已发布URL」列——不用再手工维护清单。

### 2026-12-09 · 🧠 智能化三件套：AI 评分预填 / 批量请求收录 / 旧文更新工作台

把剩下三处「要人逐项操作」的手工活降级为「AI 起草 + 人工点头」，全程只建议、不代劳：

1. **🤖 AI 评分预填**（② 选题评分面板新卡片）：对未评分行按 8 维口径起草 1–5 分 + 理由，草稿落 `data/ai_suggest/`；核对后一键「应用空白项」——**只填空单元格，已有分数永不覆盖**。
2. **📮 批量请求收录**（⑤ 收录检查面板新卡片）：自动列出最新 GSC 快照里未收录的 URL，勾选即批量提交 Indexing API；逐条回报结果，单次上限 30，配额有限按需使用。
3. **🔁 旧文更新工作台**（⑨ AI 建议面板新卡片）：从更新队列取页 → 拉取 WP 原文 → AI 修订稿 → 通读核对 → 「存为 WP 草稿」（写回原条目，status=draft）→ 后台终审再发；**绝不自动发布**。

另：AI 网关 429/5xx 现在会自动退避重试（2s/6s ×3），自动化场景下更稳。

### 2026-12-09 · 🧰 傻瓜化二轮：待绑定噪音一键忽略 + 绑定智能推荐

在复核台/忽略机制基础上再砍两步操作门槛：

1. **待绑定噪音一键忽略**：进入「⑦ 文件」时自动把疑似功能页 / 聚合分类页的待绑定 URL 按组列出（默认全选），确认后一键写入忽略名单；可整组或逐条取消，之后随时在「已忽略」区恢复。实测当前 46 条待绑定中 19 条属这两类。
2. **绑定智能推荐**：待绑定行不输关键词直接点「绑定」，会按该页真实标题（WP REST 缓存）给出评分表候选选题行 top3（含所在表格、行号、重合词数），点一下即完成绑定确认——工具只推荐，写表永远由人工点头。

### 2026-12-09 · ✅ 一键复核台 + 待绑定「忽略」机制

**背景**：行动队列解决了「有哪些事」，但「哪些页面要处理」仍散在收录报告、旧文更新队列、近重复合并候选三处；同时绑定待办里大量功能页/聚合页本就不需要绑，噪音盖过真信号。本次做两件事：

1. **✅ 复核台（新增 Tab）**：一屏聚合——汇总计数（P0/P1/提示、待处理页面、待绑定 URL、旧文更新、AI 草稿、关注页面）、行动队列（与总览共用渲染）、**待处理页面卡片**（按 URL 归并未收录 / 旧文更新 / 合并候选，同一页面的多条问题叠在一张卡里）、**关注页面效果快照**（已绑定选题行的排名/展示/点击/历史表现/表现修正）。纯只读，数据来自既有接口与评分表，不新造数据源。
2. **待绑定「忽略」**：「⑦ 文件 → 📎 效果回填」每个待绑定 URL 增加「忽略」按钮（如 about/policy 等功能页），忽略后不再计入待办；下方「已忽略」区可随时「恢复」。显式动作、可撤销，工具不自动猜分类。

另已创建「每日 SEO 晨会摘要」automation（ID `F-TBqPtD6ye6DtPyz7ORf`，每天 09:05，只读汇总行动队列/复核台/最新流水线报告，在桌面收件箱打开；首次运行 2026-12-10 09:05）。

### 2026-12-09 · 📎 首批绑定已代操作完成（10 条）

已按语义匹配完成首批「选题↔URL」绑定（清单 `data/topic_bindings_manifest_20261209.json`，含置信度可复核）：sports_bra 表 3 条、yoga_leggings 表 3 条、seamless_yoga_set 表 4 条，覆盖跑步支撑、大胸高强度、高腰 leggings、喇叭裤、无缝套装等主题。其余 46 个 URL 多为功能页（about/policy 等无需绑定）或弱匹配/同主题争行，保留在面板待办里。⑤+ 全量回填已跑通：10 行的收录/排名/展示/点击已入表（新页面数据尚小，「表现修正」按设计为空，随数据积累自动生效）；另修复 URL 异体比较问题（www./非 www. 写法此前被判为不同链接）。

### 2026-12-09 · 📎 效果回填闭环（选题↔URL 绑定 + 历史表现列）

**背景**：产品化审计指出「⑤+ 已把 GSC 效果回写评分表，但②评分公式没消费这些信号」。动手前先查数据前提，发现真问题更大：评分表选题来自 SERP 候选（混着竞品标题和 PAA 问句），与人工发布的文章标题/路径天然不同源——全库 719 行历史映射命中为 0，效果永远回填不到选题行。本次补齐闭环两端：

1. **显式绑定（数据前提）**：「⑦ 生成的文件」页新增「📎 效果回填」卡片——待绑定 URL 输入对应选题关键词即可一键绑定（关键词命中多行时会列出候选让你点选，避免误配）；绑定记录可查看/解绑，存 `data/topic_bindings.json`。绑定后每次效果回填自动对齐到该选题行；未绑定的 URL 会持续出现在待办列表里提醒。
2. **历史表现进评分（消费层）**：评分表新增「历史表现」「表现修正」两列。每次⑤+回填按同一口径写入：点击≥30 → +1（已验证，可做主题延展）；高曝光低点击 / 有展示但排名靠后 → -0.5；无有效信号则留空（不影响原评分）。优先级公式改为 `IF(表现修正+加权得分>=4,"P1",…)`，空修正即原档位——不改变现有人工打分与加权口径。
3. **顺带修复**：回填程序原先会把评分表的「加权得分/优先级」公式抹掉（Excel 全量重写所致），现在回填后自动恢复公式。

> 说明：已发布的 56 个 URL 目前都还没绑定（一次性人工动作，在卡片里几分钟完成）；绑定 + 下次回填后，飞轮才真正开始转动。

### 2026-12-09 · 🎯 行动队列（驾驶舱统一待办流）

**背景**：工具功能已齐，但「下一步做什么」散落在流水线报告、⑨ AI 草稿、更新队列、基线、收录报告等多处，使用者要自己找和记。本次把它们聚合成驾驶舱「🎯 行动队列」卡片：

1. **七类信号自动聚合**：⑨ meta/alt 草稿待处理、⑨ inventory 合并候选、旧文更新队列、⓿ 技术基线 P0 / 缺 description、⑤ 收录检查失败 / 未收录、sitemap 提交失败、流水线报告 ⚠ 待办——按 P0 > P1 > 提示排序，最多 12 条。
2. **能自动的执行，要人工的直达**：「⚡ 执行」目前开放两个低风险操作（合并候选入更新队列、重新提交 sitemap），执行前弹确认、完成后自动从队列消失；其余事项「去处理 →」一键跳到对应面板。AI 草稿写回仍要求在 ⑨ 面板逐条核对后应用（人工核查铁律不变）。
3. **「不再显示」手动隐藏**：状态存 `data/action_state.json`；动作 id 按内容生成，同一件事持续存在、处理完才消失。

### 2026-12-07 · 产品化审计 + P0 稳定性修复（OAuth 端口 / 看门狗双实例 / 凭据回落 / 敏感字段脱敏）

**背景**：以高级产品 + 高级开发 + 高级 SEO 三视角做全量审计（报告见 `docs/产品化审计-2026-12-07.md`），并落地其中 4 项 P0 修复：

1. **GSC OAuth 回调端口动态化**：`redirect_uri` 由固定 5000 改为按 `request.host_url` 构造（`_gsc_redirect_uri()`）。桌面版 5000 被占时自动顺延（如 5001），此前授权回跳必败；Google 对 installed（桌面）客户端的 loopback 重定向允许端口可变，故无需 Console 逐端口注册。实测非默认端口启动后授权 URL 的 `redirect_uri` 正确跟随。
2. **端口登记机制，消除看门狗双实例**：新增 `runtime_paths.write_port_state/read_port_state/clear_port_state/pid_alive`（状态文件 `data/runtime/port.json`）；`app.py` 支持 `--port` 并在启动时登记，`desktop.py` 顺延时登记真实端口，`watchdog.py` 目标端口解析顺序为 `--port > 登记(PID 存活) > 5000`，拉起时带 `--port`。修复了「桌面版顺延 5001 + watchdog 死盯 5000 → 反复拉起第二个实例同写 data/」的组合缺陷；`pid_alive` 在 Windows 用 OpenProcess/GetExitCodeProcess 实现（`os.kill(pid,0)` 语义不可靠）。
3. **GSC 凭据可用性统一**：新增 `core.gsc_creds_available()`（OAuth token 或 SA 文件任一存在即放行），替换 `submit_site_sitemap_to_gsc` / `run_pipeline`（⑤、⑤+ sitemap、⑤+ 回填三处）/ `05_gsc_checker` / MCP `gsc_page_funnel`/`gsc_check_index` 里「只认 SA 文件」的判断——只用浏览器授权的客户不再被误判缺凭据。
4. **敏感字段脱敏扩充**：`SECRET_KEYS` 增加 `gcp_sa_credentials`、`wc_consumer_key_rw`、`wc_consumer_secret_rw`；`/api/profiles/export?mask=1` 支持脱敏导出。
5. **自动化周报修复**：automation「SEO 流水线周报」的 prompt/projectPath 从已删除的 `D:\VibeCoding\HUDAN\...` 改为当前项目路径（经 `paw automation update`），并新增「读取 data/update_queue.json 输出待办」步骤。

同批完成原审计 P1 项：

6. **exe 随包手册/版本（v1.1.0 已实际打包验证）**：打包 spec 的 datas 增加 `docs/*.docx`（exe 内「帮助中心」可下载手册）与 `build_info.json`（version/commit/built，`updater.local_version()` 在非 git 环境读取，健康检查 API 显示 v1.1.0）；窗口标题与启动脚本去掉「试运行」。打包过程修掉两个真实缺陷：① spec 里 `Path(__file__)` 在 PyInstaller 执行 spec 时未定义 → 改用注入的 `SPECPATH`；② `updater.local_version()` 误用不存在的 `runtime_paths.RESOURCE_DIR` 属性（被 except 吞掉、版本恒空）→ 改 `runtime_paths.resource_dir()`。构建命令 `.venv\Scripts\python.exe -m PyInstaller fitfeverwear-seo-tool.spec --noconfirm`，产物约 63MB；干净目录实测 `/api/health` 返回 v1.1.0、`/api/download?name=docs/…手册.docx` 200、窗口正常打开。
7. **启动脚本提示**：未找到妙手运行时 Python 时提示「将使用系统 Python 自动装依赖；对外分发建议用打包 exe」。
8. **冒烟测试**：新增 [tests/smoke.py](tests/smoke.py)（标准库 unittest，7 用例），打包前 `python tests/smoke.py`；实测 7/7 通过。
9. **配置模板对齐**：[config.example.json](config.example.json) 补齐实际使用的字段（wp_author_url / wp_publisher_logo / google_oauth_* / ga4_* / fb_* / wc_*_rw / demo_mode）。
10. **SEO 效果反哺**：⑤+ 回填时把效果诊断写入评分表「备注」列（`core._performance_tip`：表现良好 / 高曝光低点击 / 排名靠后三档，不参与评分公式）；新增**旧文更新队列**（`data/update_queue.json` + `/api/update-queue` + 面板⑨盘点结果「＋更新队列」按钮 + 周报告知），打通「效果数据 → 更新待办」闭环。
11. **GSC OAuth Web 授权终验 + PKCE 修复**：浏览器授权回跳成功但回调报 `invalid_grant: Missing code verifier`——`Flow.authorization_url()` 自动带了 `code_challenge`，回调端却另起 Flow 实例且没回传 verifier。修法：start 显式生成 PKCE verifier/challenge（S256，按 state 暂存内存，无需 secret_key），callback `fetch_token(code=code, code_verifier=...)`；同时把 scopes 由仅 `webmasters` 补齐为 `webmasters/indexing/analytics.readonly`（否则请求收录 / GA4 报表会 403）。真实账户走完整浏览器授权成功，token 三项 scope 齐全并带 refresh_token，GSC URL Inspection 复测首页 `Submitted and indexed`。

**验证**：compileall 全过；doctor 全绿（FB 预期 WARN）；5099 非默认端口起服 → `/api/health` 200、OAuth `redirect_uri` 跟随 5099、`/api/config` 高敏字段全部 `****`；watchdog `--once` 读登记端口判定健康；`find_free_port` 在 5000 占用时返回 5001；`gsc_creds_available` 双向用例通过；更新队列 API 全链路（入队/去重合并/完成标记）实测；OAuth 浏览器授权全流程实测成功（PKCE 修复后）；smoke 7/7。测试实例与临时文件已清理，未触碰既有 5000 服务。

### 2026-12-06 · ⑭ AI 建议层：alt / meta description / 老内容盘点（只出建议，不自动写回）

**来源**：Screaming Frog《How to Crawl with ChatGPT》——把「审计」与「AI 判断」合成一个动作；本工具此前只报告问题（缺 alt、描述过短），本次补上 AI 修复稿层。**实现**：新增 `ai_suggest.py` + CLI `scripts/14_ai_suggest.py`，三个子命令：`alt`（WC 产品图按产品分组起草英文 alt）、`meta`（WP posts/pages/products 缺/短 Rank Math description 起草 ≤155 字符）、`inventory`（已发布页标题/H1/描述/字数/Schema + GSC 漏斗 + AI 主题聚类与合并候选）。草稿统一落 `data/ai_suggest/`，默认干跑；写回必须显式 `--apply`（alt 走 `POST /wp/v2/media/{id}`；description 走 Rank Math 专用端点 `POST /rankmath/v1/updateMeta`）。**关键发现**：本站 `/wp-json/wp/v2/*` 的 `meta` 只暴露 footnotes，`rank_math_*` 未注册进 REST，所以「读」必须以线上渲染的 `<meta name=description>` 为准、「写」必须走 Rank Math 自己的端点——照抄通用 REST meta 写法会静默无效。另外原文在目标站浏览器里 `fetch` OpenAI 会被站点 CSP 拦截，本工具服务端直连无此问题。**MCP/API**：`server.py` 增 `ai_alt_suggest` / `ai_meta_suggest` / `ai_content_inventory`（只读）；`app.py` 增对应三个 POST 接口。**实测**：全站 54 张产品图 alt 已齐（0 待补）；54 个内容条目中 27 条 description 候选（多为产品页超长）；55 个已发布 URL 全部抓取成功，得 14 个主题簇与 2 组保守合并候选。**边界**：AI 不做视觉理解，alt 仅基于产品名/颜色/类目等文本上下文，涉及图片实拍的细节仍需人工确认。

**同日续（写回实测 + 前端）**：单条探针验证了 `rankmath/v1/updateMeta` 可写——AISEOTools 自己发布的文章写入→回读→复原全部成功；但**管理员所有的页面/产品一律 403**（空参数只报 400 校验，说明卡点是对象归属权限）。另外直改 postmeta 不触发 LiteSpeed 清缓存，写后线上 HTML 会滞后，工具复核已改用带 `?ai_verify=` 的 URL。据此：`apply_meta` 增加权限错误分类与缓存感知回读；Web 端新增「⑭ AI 建议」面板（alt / meta / inventory 三张只读卡）；CLI 增加 `export --kind meta|alt` 导 Markdown+CSV 供人工批量粘贴。批量回填需先提升 AISEOTools 权限或换管理员凭据。

**2026-12-07 续（面板内草稿应用）**：⑭ 面板新增「草稿应用」区，写回不再必须开 CLI——扫描后（或点「载入最近草稿」）表格列出每条 before→after、默认全选，运营逐条核对后点「应用选中到 WordPress」，弹确认框（类型+条数+不可撤销提示）确认后逐条写回并展示结果徽章（✅ 回读一致 / ⚠️ 待缓存刷新复核 / ❌ 失败原因）；后端新增 `GET /api/ai-draft?kind=alt|meta` 与 `POST /api/ai-apply {kind, indices}`（按草稿数组下标过滤，底层仍走 `ai_suggest.apply_alt/apply_meta`）。MCP 三个 ai_* 工具保持只读，不暴露写回。实测：失败路径（无效媒体 ID）与成功统计路径均通过。

**2026-12-07 回填完成**：后续排查发现 403 的真凶是 `updateMeta` 的 `objectType` 白名单只认 `post|term|user`（页面/产品传自己类型必被拒，与账户权限无关），改为统一按 `post` 提交后，用管理员应用密码（`data/wp-admin-app.txt`，CLI `--admin`）把 **27 条 meta description 全部写入，0 失败**；其中 26 条经线上渲染值复核一致（checkout 页因 WooCommerce 空车重定向无法在线复核）。随后手动清空 LSCache，线上生效。复核逻辑同时修正为 HTML 实体反转义 + `?ai_verify=` 绕缓存。

### 2026-12-05 · 更新保护升级：配置字节级校验 + 自动还原（updater guard）

**需求**：每次在线更新不能把已有工具的配置覆盖掉，否则使用的人要重新配置一遍。**实现**：`updater.py` 新增更新保护——合并前对受保护文件（`config.json`、`gsc_credentials.json`、`data/profiles/*.json` + `active.txt`、`data/published_urls.txt`、`data/setup_decisions.json`、`data/serp_seed_log.json`）做字节快照，`merge --ff-only` 后逐字节比对：被改写或删除的自动从快照写回，返回体新增 `config_guard: {protected, restored, missing}`；若有文件既被改又无法还原则附 `warning`。**验证**：函数级三场景（改写→还原、删除→还原、无改动→不动）全过；控制流模拟「合并冲掉 config.json」→ 更新完成且配置自动还原、`restored=["config.json"]`。此前提：`.gitignore` 已排除这些路径、启动器不复制文件、ff-only 合并不触碰未跟踪/忽略文件，本次是在约定之上再加一道硬防线，防未来忽略规则被破坏时配置被冲。

### 2026-12-03 · 修复「待接入项」自动弹窗顶掉向导等正在填写的弹窗

**问题**：页面加载后 `loadSetupStatus` 若发现有未就绪外部输入，会自动弹「待接入项」；异步返回较晚时会把用户已打开的配置向导 / 备份历史等弹窗内容直接替换。**修复**：自动弹出前检查 `#modal-mask` 是否已打开，已有弹窗则跳过本轮（刷新后再提示）。**回归**：完整重跑「向导填站点→生成并启用→编辑保存触发自动备份→从备份恢复→删除测试档案」。另澄清：此前一次「未激活创建改了 config.json」的告警是旧 Flask 进程未退出 + 残留激活状态造成的假阳性，清理端口占用并校准状态后代码行为正确，非代码缺陷。

### 2026-12-03 · 配置备份加「仓库外」层：备份包 + 定时同步脚本

**需求**：仓库内自动备份之外，再要一层独立副本。**实现**：① 新增 `GET /api/profiles/export-bundle`——把全部档案、active.txt、自动备份快照打成 zip（附 README 说明恢复方式）；配置页加「备份包」按钮，确认后直接下载。② 新增 `scripts/backup_sync.py`——镜像 `data/profiles` 与 `data/backups` 到指定目录（`--dir` / `FFW_BACKUP_DIR` / 默认 `%USERPROFILE%\fitfeverwear-seo-backups`），档案内容变化时写带时间戳的 snapshots，默认保留 60 天，支持 `--dry-run`；可接 Windows 任务计划或妙手 automation 定时执行。**验证**：zip 内容清单与文件名正确；同步脚本 dry-run / 首次 / 重复运行（跳过无变化）、快照生成与清理逻辑实测通过；界面按钮点通。压缩包含明文密钥，已在文档标注仅可存放可信位置。

### 2026-12-03 · 配置自动备份与一键恢复

**需求**：密钥丢失事故暴露「改坏了找不回」，要求给配置加自动备份。**实现**：`config_store.py` 新增 `backup_profile / prune_backups / list_backups / restore_backup`（`data/backups/profiles/<name>-<时间戳>.json`，每档最多 20 份）；`save_profile` 覆盖前、`rename_profile` 改名前自动留旧内容快照；新增 `/api/profiles/backups`（列表）、`/backups/download`（下载）、`/backup`（立即备份）、`/restore`（恢复，目标已存在先自动备份）；配置页新增「备份历史」按钮（列表 / 立即备份 / 恢复此版 / 下载）。**验证**：脚本层测试（自动备份内容为覆盖前旧值、25 次备份裁剪到 20、恢复后镜像一致、非法/穿越文件名被拒）；接口 curl 全过；浏览器实际点通「立即备份」「恢复此版」。另发现多会话并发写同一档案会导致覆盖，已在 AGENTS §3.9 记入并发写风险（备份机制可兼作找回手段）。

### 2026-12-03 · 客户档案 + 配置向导（P1+P2）：多客户一键生成配置

**需求**：配置原来只能人工逐字段填，开发很多客户太慢；且两种形态并存——同一台机器管多个客户，以及交付给客户单独装一套。要求「客户输入必要信息即可一键生成相应配置」。

**实现**：新增 `config_store.py`（档案 CRUD、激活指针、导入导出、旧配置迁移、软删除回收站）；`app.py` 读写全部委托档案库，新增 `/api/profiles` 系列接口（列表 / 详情 / 导出 / 导入 / create·duplicate·rename·delete·activate）；配置页新增档案栏与分步向导（模块按需显隐、生成前连通性测试、从本机 models.json 带出 AI Key、复制已有客户预填）。核心机制：**只有激活档案才镜像到根 `config.json`**，因此创建未启用档案、CLI/MCP 读取互不干扰，切换激活即整体换客户。

**验证**：后端接口逐个 curl 通过（创建/复制/重命名/删除/激活/导出/导入/非法名校验 400）；镜像行为端到端复测（未激活创建不改 `config.json`、切换激活同步、删除激活档案自动回落并恢复镜像）；前端经浏览器实际打开确认档案栏、向导字段与 AI 服务商顺序正确；`py_compile` 与 `node --check` 均通过。

### 2026-11-14 · 右上角「待接入项」按钮（把 F3/F4 的外部输入摆到界面上）

**需求**：F3/F4 的阻塞项（FB 凭据、GA4、询盘口径）此前只存在于对话和 TODO.md 里，用工具的人打开界面看不到任何提示，容易以为「渠道投放」已经全通了。要求是在界面上直接看到具体卡在哪，且颜色要醒目。

**实现**：`core.setup_status()` 生成三项状态（`ready` / `missing` / `pending` / `unknown`），`core.probe_analytics_tag()` 实测首页 HTML 判定统计标签（30 分钟缓存，`?refresh=1` 强制重测）；新增 `GET /api/setup-status`；页头右上角加按钮（阴影加亮，扫一眼能看到），点开是加宽弹窗，每项含现状 / 影响 / 接入步骤 / 依据，弹窗内可点「重新检查」；全部就绪时按钮隐藏。

**验证**：接口返回 3 项、`blockers: 3`；按钮与弹窗各截图确认；弹窗可滚动、关闭后不会把加宽样式留给其它弹窗（`closeModal` 里回收 `wide` / `scroll`）。

**修正的一个结论**：此前记录的是「首页 HTML 里没有任何 GA4 / GTM / UA 标签」——更准确的说法是**没有任何加载器脚本**，但页面里确实有一条 `<link rel='dns-prefetch' href='//www.googletagmanager.com'>`。第一版探针按域名匹配，把这条预取提示判成了「已就绪」，正是这次做这块时发现的；现在只认加载器与测量 ID，并把「有预取提示但没有加载器」单独作为一条证据说明。

### 2026-11-14 · 待接入按钮改黄底 + 每次打开站点自动弹一次

**需求**：按钮要黄底醒目；鼠标移上去字体变白色；并且**每次重新打开站点就自动弹窗一次**，另外点击按钮也要能弹窗（怕自动弹一次不够，用户错过就找不回来）。

**实现**：按钮常态 `#facc15` 黄底 + `#713f12` 深字（白字配亮黄几乎看不见），hover 时底色加深到 `#ca8a04`、字色 `#fff`；`loadSetupStatus()` 拿到结果后若仍有未就绪项就 `openSetupModal()` 一次（本轮内不重复弹），按钮 click 事件保留。

**验证**：打开站点截图确认自动弹窗；hover 后取计算样式确认 `rgb(202,138,4)` 底 + `rgb(255,255,255)` 字；刷新页面确认再次自动弹；点按钮确认能再次打开。

### 2026-11-14 · 待接入三项各配一色

**需求**：三项卡在一起时都是「缺配置 / 待定口径」，卡片长得一模一样，看不出谁是谁；要求三项颜色不一样、更显眼，或者加淡一点的背景。

**实现**：按 item 的 `key` 上色——`facebook` 蓝（`#eff6ff` 底 + `#2563eb` 左边条 + `#1d4ed8` 标题）、`analytics` 紫（`#f5f3ff` / `#7c3aed` / `#6d28d9`）、`inquiry` 橙（`#fff7ed` / `#ea580c` / `#c2410c`）；状态标签改实色底白字（ready 绿 / missing 琥珀 / pending 橙 / unknown 灰）；任一项转 `ready` 时整卡转绿（状态优先于 key 配色）。

**验证**：本地截图确认三项分色明显、标签白字可读；`node --check` 通过。

### 2026-11-14 · F3/F4 非阻塞部分：UTM / 投放台账 / 发帖干跑 / 页面漏斗

**需求**：F3（自动发帖）与 F4（GA4 归因）都卡在外部凭据上，但两件事里有一半不依赖凭据——判断「这条帖该贴哪条链接」「能不能发」「哪一页有曝光没点击」。先把这半边做成能用的东西，凭据到位后只需接上最后一环。

**实测到的三个事实**（都是量出来的，不是推测）：

- 站点首页 HTML 里**没有任何 GA4 / GTM / UA 加载器脚本**（只有一条 `dns-prefetch` 预取提示，容易被 grep 误判成已装）——归因链路从源头就没有，装不装工具都拿不到数据。
- 询盘只存在于邮箱：Contact Form 7 在，但没装 entries 存储插件，表单提交不落库。
- GSC 属性对得上、接口通，但 **180 天曝光 0 / 点击 0**——站点还没拿到任何搜索曝光，所以页面漏斗必然是空表。

**实现**：

- **`core.py`**：`PLACEMENT_CHANNELS`（渠道 → source/medium/说明，含 `google` 的「不加 UTM」例外）、`utm_slug` / `build_utm_url`（清旧 `utm_*`、保留其他参数）、`_ensure_placement_sheet` / `add_placement` / `load_placements`（台账 + 两列下拉 + 冻结首行）、`publish_verdict`（`ready` 要求 0 fail 且 0 个 `[confirm: ...]`）、`FUNNEL_DIAGNOSIS` / `gsc_impression_totals` / `get_page_funnel` / `save_page_funnel`；`CHANNEL_SPECS` 增加 `facebook-page`（60–150 词、可带 1 条链接）。
- **脚本**：新增 `08_utm_tracker.py`（生成 + 可选登记 + `--list`）、`09_fb_publish.py`（默认干跑、`--publish` 才发、发前拦占位符、发后写台账）；`05_gsc_checker.py` 增加 `--funnel / --days / --output`，空结果时报 180 天总量并说明不是代码问题。
- **Web**：新增 ⑧「渠道投放」页（UTM 构造 + 复制 + 登记、台账表、FB 干跑判定），⑤ 加「生成页面漏斗」按钮，③⑥ 渠道下拉补 `facebook-page`；新增四条 API：`/api/utm`、`/api/placements`（GET/POST）、`/api/verify-publish`、`/api/funnel`。
- **SKILL.md v0.10**：Step 5 增加投放链接纪律（站外必带 UTM、自然搜索与站内互链不加、每条投放登记台账），Step 6 增加页面漏斗；渠道对照表把群组与主页拆成两个渠道键。

**验证**：UTM 生成的 `utm_campaign` 归一正确（`Fabric MOQ 11` → `fabric-moq-11`）、`?ref=` 保留、`google` 返回原链并附说明；干跑对含 `[confirm: ...]` 的 FB 帖返回 `ready: False` 且列出 1 处未处理占位，清空后转 `ready: True`；无 token 时 `--publish` 直接拒绝；页面漏斗空态返回 `count: 0` + 180 天总量；⑧/⑤ 面板截图确认 UTM 结果、台账表、干跑判定、漏斗空态渲染正常，台账已重置为空表 ✅

**待办（等凭据/口径）**：F3 需要 FB 主页 ID + 具有 `pages_manage_posts` 的 Page Access Token；F4 需要 GA4 属性 ID 与安装许可（站点当前无任何统计标签），以及「询盘」的判定口径（表单 / 邮件主题 / 人工标记）。

### 2026-11-14 · F2 补丁：数字纪律（未核实数字留 `[confirm: ...]`）

**需求**：F2 验证时真实生成的一篇 FB 群组帖里出现了「Most fabric mills won't dye less than 500–1,000 yards per color」——没有依据的行业数字。这类句子在博客里只是可疑，在采购群里是**会被同行当面纠正**的错误，所以需要机制层拦截，而不只靠人读到才发现。

**实现**：SKILL.md v0.9 新增「数字纪律」（只写能确认的数字 / 拿不准留 `[confirm: ...]` / 禁止把未核实数字泛化成 `most mills` 式行业常识 / 发布前清零占位），并同步 Step 2 维度表（8 维）与 Step 3–4 的禁止项、核查项；`core.py` 在生成提示词末尾注入 `NUMBER_REMINDER`，核查清单新增「泛化行业断言 + 面料用量数字」检测与「数字无待补占位」一项，`ai_checklist` 的核查提示同步加入泛化断言。

**验证**：旧稿（含 500–1,000 yards）→ 三项命中；改后（留占位）→ 仅报 `[confirm: ...]` 待补；真实重跑同一选题 → 行业数字消失、改写为判断方法，`200 yards` 标为「假设语境」；四渠道提示词各注入 `NUMBER_REMINDER` 一次，Google 侧任务行 / PAA-as-FAQ / `# Required structure` 均未变 ✅

### 2026-11-14 · F2 渠道维度（评分表渠道列 + 渠道内容标准）

**需求**：F1 把 Facebook / Reddit / Quora 的内容采进来了，但下游还是只认 Google——评分表没有渠道概念，生成器只会写 1200–1800 词长文，核查清单拿博客标准去判 FB 帖。F2 把渠道打通到「评分 → 生成 → 核查」三处。

**实现**：

- **评分表渠道列**（`core.score_topics`）：`extract_topics` 输出新增 `channel`，落表时映射成 `渠道` 列（Google 通用 / Facebook / Reddit / Quora），带 Excel 下拉校验；评分列加 1–5 整数校验；列位置改为动态计算（`score_start = len(columns) + 1`），以后再加维度不用改代码。顺手修了 A 列宽度 8 的老 bug（选题标题最长，应为 60）。
- **渠道适配维度**（`core.SCORE_COLS`）：新增 8 个维度、权重 20/20/20/15/5/10/5/5（`SEO/GEO 潜力` 10%→5%，拆出 `渠道适配` 5%）。理由：渠道适配本质是 SEO/GEO 潜力在不同渠道形态下的拆分，不动商业距离这类核心维度的权重。
- **渠道内容标准**（SKILL.md 新增章节）：Google 博客 / Facebook 群组 / Facebook 主页 / Reddit / Quora 五份写法，含字数、结构、链接策略、披露要求、禁止项，以及「来自哪个渠道的选题优先投回哪个渠道」等 4 条选择规则。
- **生成器按渠道切换**（`core.generate_article(channel=)`）：`CHANNEL_SPECS` 定义每渠道的 task / 字数 / 链接提示；非 Google 渠道额外把 SKILL 对应小节原文塞进提示词，并且不再注入 H2 结构与 FAQ 要求。CLI `--channel`、`/api/generate` 的 `channel`、③ 面板下拉三处同步。
- **核查清单按渠道切换**（`core.build_checklist(channel=)`）：博客查标题/真实评论/H2 结构/FAQ/内链/CTA；FB 查「开场不是广告句、字数 80–200、正文不带链接、结尾有提问」；Reddit 查披露行；Quora 查适用条件。不适用的项返回 `skip`，前端渲染成「—」并单独计数。
- **`02_topic_scorer.py` 去重**：删掉脚本里那份过期的评分实现（还是 F1 之前的 `extract_topics`，没有渠道、没有 `on_channel` 过滤），改为直接调用 `core.score_topics`，与 Web ② 面板同源。

**验证**：

- 评分表：新旧数据各跑一遍，`渠道` 列正确（Google 通用 / Facebook / Reddit），站外 organic 不进表，公式 `=0.2*E2+…+0.05*L2`，两个 dataValidation 生效 ✅
- 提示词：四渠道逐一捕获请求体，Google 与旧版逐字一致；FB/Reddit/Quora 带渠道标准且不含 `# Required structure` ✅
- 核查：同一篇 FB 帖在 google 渠道下 2 项不通过（标题、内链），切到 facebook 渠道后 0 不通过 / 5 不适用 ✅
- **真实生成**：`--channel facebook` 生成 168 词群组帖，开头是具体场景、正文无链接、结尾两个提问，⑥ 核查 7 通过 / 1 警告 / 0 不通过 ✅
- API：`/api/checklist` 带 `channel` 返回 `channel_name` 与 `skip` 计数；`/api/scoring` 正常出表 ✅
- 前端：`node --check` 通过；②③⑥ 三个面板截图确认下拉与维度表渲染正常 ✅

### 2026-11-14 · F1 采集渠道（Facebook / Reddit / Quora）

**需求**：Google 单点闭环打通后，选题池需要更多真实采购意图来源。先做**数据源**：把 Facebook 群组帖、Reddit、Quora 的公开讨论一起采进来。

**实现**：

- **`core.build_dork_queries()` 支持 `channels`**：新增 `SERP_CHANNELS`（google / facebook / reddit / quora）与 `DEFAULT_CHANNELS = ["google", "reddit", "quora"]`。Facebook 展开两条——`site:facebook.com/groups` 优先（B2B 询价多在群组）+ `site:facebook.com` 兜底。不传 `channels` 时行为与旧版逐条一致。
- **`on_channel` 域名校验**：`CHANNEL_DOMAINS` + `is_on_channel()`，每条 organic 结果落盘时标 `platform` 与 `on_channel`；`extract_topics()` 丢弃 `on_channel=False` 的 organic 行（PAA 保留）。原因见「经验与踩坑」第 13 节。
- **`describe_platform()`**：把检索式翻译成人话（`Facebook 群组` / `Facebook 主页` / `Reddit 讨论` …），① 面板的检索式预览表因此多了一列「平台」。
- **CLI / Web / MCP 三层同步**：`01_serp_collector.py --channels`、`/api/collect` 的 `channels`、`serper_dorks` / `serper_collect` 的 `channels` 参数；`run_pipeline.py` 从 seed 配置读渠道。
- **Web UI**：① 面板新增「采集渠道」勾选组，切换渠道即时清空旧预览并重算调用次数。

**验证**：

- 默认行为回归：`standard` 仍 5 条、`deep` 仍 9 条且顺序与旧版一致 ✅
- 真实采集：`--channels google,facebook` 2 次调用采到 9 条 FB 群组帖，含真实采购意图（`Local manufacturer for swimwear needed?`、`I'm looking for a manufacturer for a small run of swimwear`、`any swim wear producing factory?`、`Who manufactures high-quality boardshorts and swimwear?`）✅
- 噪音过滤：`site:facebook.com` 宽检索命中 19 条，其中 10 条站外（Alibaba / reddit / google.com/goto），过滤后剩 9 条纯 FB ✅
- 旧数据兼容：无 `platform` / `on_channel` 列的旧 Excel 走 fallback，不报错 ✅
- 前端：`node --check` 通过，预览表「平台」列渲染正常 ✅

### 2026-11-14 · P1 内容质量（核查清单 + JSON-LD + 技术检查 + 详情页模板）

**需求**：P0 合上 Google 闭环后，继续做内容质量——Markdown 渲染增强、发布前自动核查、结构化数据、技术体检、详情页内容模板。

**实现**：

- **md_to_html 增强**（`core.md_to_html`）：从正则替换重写为块级解析，支持 H1–H6、粗斜体、链接、图片、有序/无序列表（含嵌套）、引用块、GFM 表格、围栏代码块、行内代码、分隔线；`strip_h1=True` 去掉首个 H1（WordPress 标题已提供 H1）。`04_wp_publisher.py` 改为复用 core 版本，删掉重复的极简实现。
- **自动核查清单**（`core.build_checklist` / `core.ai_checklist`，CLI `scripts/06_review_checklist.py`）：规则版逐项核查 SKILL.md Step 4（标题关键词、字数 1200–1800、开场真实评论、第 2–4 节无产品名、第 5 节引出产品、无编造价格/MOQ/认证/交期、FAQ ≥3 且来自 PAA、内部链接占位符、结尾 CTA、关键词密度 ≤3%、场景命中）；`--channel facebook/reddit/quora` 切到各平台文体；`--channel product` 切到 C 端详情页检查项（无 B2B 话术残留 / 无占位符 / 尺码 / 面料 / 退换 / FAQ / 购买向 CTA，且 PDP 下不再把价格当风险）；`--ai` 追加 AI 深度事实核查。
- **结构化数据**（`core.build_jsonld`）：自动生成 Article / FAQPage / BreadcrumbList，发布时拼在正文开头提交给 WordPress；FAQ 从 `## FAQ` 小节提取。
- **技术检查**（`core.tech_check` / `core.scan_html_issues` / `core.scan_product_schema`，CLI `scripts/07_tech_check.py`）：PSI 四分类分数 + CWV 五项（LCP/CLS/INP/FCP/TTFB）+ 页面 JSON-LD 提取 + Product schema 核查（致命：三选一/brand/sku·gtin/offer 级四件套；改善项：缺 review/aggregateRating，即 GSC 非致命缺失；归档页 ItemList 嵌套 Product 回归检测）+ 内链 404（含 3xx 跳转标注）+ 站点级 P0 探针（占位图 / 懒加载属性 / 混合内容）。PSI 优先用 `psi_api_key`，Key 失败（如项目未启用 API）时自动用 `gcp_sa_credentials` 服务账号 OAuth 回落；两者皆空才跳过。`--strategy mobile|desktop`、`--urls-file` 批量体检（默认不跑 PSI）、`--sitemaps` 列出全部可用 sitemap、代理不可用时自动回落直连；有 P0 问题退出码 1。
- **WooCommerce 产品审计**（`core.wc_list_products` / `wc_audit_products`，CLI `scripts/10_wc_product_audit.py`）：用 WC REST API v3 分页拉全部产品，逐个体检——fail：slug 含中文、描述含 Lorem ipsum / `[link to` / `[confirm:` 占位、主图是加载占位图；warn：slug 疑似随机串、描述过短、无主图、主图缺 alt、颜色/尺码属性未拆分（如 `Green`、`LMSXL`）、品牌属性非 fitfever、重复 slug。前置：`config.json` 填 `wc_consumer_key` / `wc_consumer_secret`（与 wp 应用密码是两套，在 WooCommerce → 设置 → 高级 → REST API 创建）。
- **详情页模板**（`templates/fitfeverwear-product-page-template.md`）：参考 Gymshark PDP 结构（首屏 / 产品故事 / 面料工艺 / 版型尺码 / 质量认证 / 定制打样 / 合作流程 / FAQ / CTA），按 B2B 询盘目标改造。
- **Web API**（`app.py`）：新增 `/api/checklist`、`/api/jsonld`、`/api/tech-check`；`/api/publish` 支持 `url` 自动生成 JSON-LD 并返回 `jsonld` 标志。
- **Web UI**：新增 ⑥「质量与技术检查」面板（核查清单 / JSON-LD 预览复制 / 技术检查）。
- **配置**：`config.example.json` 与配置白名单新增 `psi_api_key`（Google API Key，需启用 PageSpeed Insights API）、`gcp_sa_credentials`（GCP 服务账号 JSON 路径，PSI OAuth 回落通道）、`wc_consumer_key` / `wc_consumer_secret`（WooCommerce REST API，用于产品审计）。

**验证**：

- md_to_html：14 项断言全过（嵌套列表闭合已修复）✅
- 核查清单：CLI + API 双路跑通，12 通过 / 1 警告 / 0 不通过 ✅
- JSON-LD：生成 3 个对象（Article/FAQPage/BreadcrumbList），FAQ 3 条正确提取 ✅
- 技术检查：真实站点 `fitfeverwear.com` 跑通 Schema + 死链 + PSI 四分类/CWV（SA OAuth 回落）✅
- 发布链路：`/api/publish` 带 `url` 时自动调用 `build_jsonld` 并附加 ✅
- 前端：`node --check` 语法通过，⑥ 面板控件渲染正常 ✅

### 2026-11-14 · P0 Google 闭环（sitemap 提交 + 效果回填 + 索引请求）

**需求**：把 Google 闭环真正合上——sitemap 提交到 GSC、⑤ 扩展效果数据（排名/展示/点击）、效果自动回填评分表 M–R 列、发布后自动登记 URL、CLI③ 接入 SKILL.md、索引请求自动化。

**实现**：

- **sitemap 提交**（`core.list_sitemaps` / `submit_sitemap`）：探测站点 sitemap（直连优先、代理兜底）→ 查 GSC 已提交列表 → 未提交则 PUT 提交。提交用完整 `webmasters` scope（readonly 只能读），容忍空响应体。
- **效果数据**（`core.get_search_analytics`）：Search Analytics API 按 page 维度拉近 28 天排名/展示/点击/CTR。
- **回填评分表**（`core.backfill_tracking` + `_verdict_label`）：把效果数据写回评分表 M–R 列（已发布URL/收录?/排名/展示次数/点击次数），「询盘数」留空人工填。收录标签以 `coverageState` 为准、大小写不敏感（`verdict=PASS` 不代表已收录）。
- **发布自动登记**（`core.register_published_url`）：④ 发布成功后自动把 URL 追加到 `data/published_urls.txt`（去重）。
- **CLI③ 接入 SKILL.md**（`scripts/03_article_generator.py`）：删除硬编码 SYSTEM_PROMPT，改调 `core.generate_article`，与 Web 面板完全同源。
- **索引请求**（`core.request_indexing`）：Indexing API 通知 URL 状态变化，`notify_type=URL_UPDATED`（请求收录，默认）/ `URL_DELETED`（通知已删除，用于加速索引移除）；Web 端点 `/api/request-indexing` 透传 body `type` 字段；403 时给出 GCP + GSC 两步授权提示。
- **流水线**（`scripts/run_pipeline.py`）：新增 ⑤+ sitemap 提交与 ⑤+ 效果回填两个步骤，报告新增对应小节；`--skip-sitemap` / `--skip-backfill` 可跳过。
- **Web API**（`app.py`）：新增 `/api/sitemaps`、`/api/sitemaps/discover`、`/api/sitemaps/submit`、`/api/analytics`、`/api/backfill`、`/api/request-indexing`。
- **错误提示**（`core.friendly_error`）：代理类错误翻译成可操作中文提示，CLI 与 Web API 共用。

**验证**：

- sitemap：真实提交 `https://fitfeverwear.com/sitemap.xml` 成功，流水线复跑显示「已存在」✅
- 收录检查：真实 URL `https://fitfeverwear.com/` 返回 `Submitted and indexed` → 标签「已收录」✅
- 回填逻辑：mock + 真实数据组合验证，列补齐修复后通过 ✅
- Search Analytics：API 调通（站点暂无展示数据，返回 0 条属正常）✅
- Indexing API：代码逻辑验证通过；真实调用 403，**待人工授权**（GCP 启用 API + GSC 加 Owner/Full user）⚠

**注意**：Google 相关功能必须能访问 Google，需代理可用；`friendly_error` 会在代理不可用时给出提示。

### 2026-11-14 · 检查更新自动亮灯（有更新一眼可见）

**需求**：右上角「检查更新」按钮要在打开页面时自动检测是否有更新；有更新就亮起来，用户不用手动点也知道；无更新则保持原样。

**实现**：

- `web/static/app.js`：
  - 新增 `silentUpdateCheck()`——页面加载时静默调用 `/api/update`，只更新按钮亮灯状态、不弹窗；网络/Git 不可用时静默忽略，保持按钮原样。
  - 新增 `renderUpdateButton(d)`——统一渲染按钮状态：`behind > 0` 时加 `.has-update` class、文案改为「发现 N 个新提交」；否则移除 class、恢复「检查更新」。自动检测与手动检测共用此函数，避免状态不一致。
  - `checkUpdate()`：检测完成后调用 `renderUpdateButton(d)` 同步亮灯；检测失败（异常）时恢复原样。原来 finally 里强制重置文案会覆盖亮灯，已移除。
  - 初始化处调用 `silentUpdateCheck()`。
- `web/static/style.css`：新增
  ```css
  .btn-ghost.has-update {
    background: #fbbf24;
    border-color: #f59e0b;
    color: #1f2937;
    font-weight: 700;
    animation: update-pulse 1.6s ease-in-out infinite;
  }
  @keyframes update-pulse {
    0%, 100% { box-shadow: 0 0 0 0 rgba(251, 191, 36, .55); }
    50% { box-shadow: 0 0 0 8px rgba(251, 191, 36, 0); }
  }
  ```
  琥珀色 + 脉冲光晕，在深蓝顶栏上醒目；hover 时略变亮。

**验证**：`node --check` 语法通过；本地起 `python app.py` + 浏览器实测——注入 mock 响应（`behind: 2`）后调用 `silentUpdateCheck()`，按钮自动亮灯「发现 2 个新提交」且无弹窗；点击按钮亮灯 + 弹出更新详情（原有逻辑完好）；无更新 / 网络失败时保持原样。截图确认视觉效果。验证用的临时服务与浏览器标签页已清理。

**注意**：真实亮灯需本机网络能访问 GitHub（`git fetch`）；静态资源带 `?v=<commit>` 版本戳，提交后缓存自动失效。

### 2026-11-14 · 头部吸顶（滚动时浮动固定）

**需求**：页面向下滚动时，顶部「品牌栏 + 标签页」整块吸附在窗口顶部，不随内容滚走。

**实现**：

- `web/templates/index.html`：用 `<div class="header-wrap">` 把 `.topbar` 和 `.tabs` 整体包一层（两者合并为一个sticky 单元，避免分别吸顶时标签页需要动态计算顶栏高度）。
- `web/static/style.css`：新增
  ```css
  .header-wrap {
    position: sticky;
    top: 0;
    z-index: 100;
    box-shadow: 0 2px 8px rgba(0,0,0,.08);
  }
  ```
  阴影只在吸顶后体现"浮起"感，不需要可删掉 `box-shadow` 一行。

**验证**：本地起 `python app.py`，切到「⚙ 配置」页（内容足够长），`window.scrollTo(0, 400)` 后 `.header-wrap` 的 `getBoundingClientRect().top === 0`，截图确认顶栏 + 标签页固定、内容从下方穿过。验证用的临时服务与浏览器标签页已清理。

**注意**：已打开的桌面窗口需重启应用（或刷新页面）才能看到效果；静态资源带 `?v=<commit>` 版本戳，提交后缓存自动失效。

### 2026-11-14 · 配置页改造：测试按钮 + 区块化 + 彩色标识

**需求**：配置页每组配置都要能单独验证「是否通」，且区块边界清晰、一眼可辨。

**实现**：

- **每组配置加「测试连接」按钮**：SERP 数据源 / WordPress / Google Search Console 三组各加按钮（AI 模型原有，保持不动）。点击后用当前表单值（脱敏值或空则回落已保存配置）发一次最小请求，结果以绿 ✓ / 红 ✗ 行内显示在按钮旁，无需弹窗。
  - SERP：发 1 次真实搜索（消耗 1 次额度），返回自然结果与 PAA 条数。
  - WordPress：先探站点 `/wp-json` 可达，再用应用密码发只读请求 `GET /wp-json/wp/v2/posts?per_page=1` 校验凭据；401 单独提示「用户名或应用密码不正确」。
  - GSC：加载凭据文件并调 `sites().list()`，校验凭据有效性与所填站点是否匹配。
  - 后端新增 `POST /api/test-config`（`target`: `serp` | `wordpress` | `gsc`），核心逻辑在 `core.py` 的 `test_serp` / `test_wordpress` / `test_gsc`。
- **区块化**：各组配置各自包进 `.config-group`，加 1px 圆角边框 + 浅灰底，标题下加分隔线，区块间留 18px 间距；「保存配置」按钮留在框外底部。
- **彩色标识**：每组一个主题色（SERP 蓝 / AI 紫 / WordPress 青 / GSC 橙 / PSI 绿），左侧 3px 彩色竖条 + 标题前圆形序号徽标（1–5）+ 右侧用途标签（数据采集 / 文章生成 / 发布 / 收录检查 / 技术检查）。
- **用途提示**：每组「测试连接」按钮下方加一行说明该配置主要用于哪一步，如「此配置主要用于「③ 文章生成」」，与 AI 测试弹窗的「该模型已可用于「③ 文章生成」」表述一致，配置人一眼知道这个 Key 是为哪一步服务的。

**验证**：Python / JS 语法检查通过；用 Flask 测试客户端实测所有错误分支（空 Key、缺字段、凭据文件不存在、未知 target）与成功分支（mock 验证 SERP / WP / GSC 解析逻辑）；真实浏览器渲染确认区块框、彩色标识与用途提示效果。临时服务与浏览器标签页已清理。

**注意**：已打开的桌面窗口需重启应用（或刷新页面）才能看到效果；静态资源带 `?v=<commit>` 版本戳，提交后缓存自动失效。

### 2026-11-14 · PageSpeed Insights 配置补「测试连接」

**需求**：配置页 5 组配置里只有 PSI（⑤ 技术检查）没有测试按钮，补齐保持一致；PSI 最常见的失败是「Key 有效但项目未启用 PageSpeed Insights API」（403 `has not been used`），需要一键验证。

**实现**：

- `web/templates/index.html`：PSI 分组加「测试连接」按钮 + 行内绿 ✓ / 红 ✗ 状态位。
- `web/static/app.js`：复用通用 `testConfig("psi", ...)`，读当前表单 Key（脱敏或空由后端回落已保存配置）。
- `app.py`：`/api/test-config` 新增 `target: psi` 分支，走配置里的代理（`core.proxy_from_config`）。
- `core.py`：新增 `test_psi()`——用轻量页面 `example.com` 发 1 次最小 PSI 请求（消耗 1 次配额）；403 + `has not been used` 提示「到 Google Cloud Console 启用 PageSpeed Insights API」，400/401 提示 Key 无效，429 提示配额，代理类错误走 `friendly_error`。

**验证**：Python / JS 语法检查；Flask 测试客户端 mock `requests.get` 实测各分支（成功 / 403 未启用 / 400 Key 无效 / 429 配额 / 代理异常 / 空 Key 回落已保存配置）。

### 2026-11-14 · ⑥ 质量与技术检查卡片间距

**需求**：⑥ 标签页三张卡片（核查清单 / JSON-LD / 技术检查）上下紧贴在一起，太挤；参考配置页分组间距留白。

**实现**：`web/static/style.css` 新增

```css
.panel .card { margin-bottom: 18px; }
.panel .card:last-child { margin-bottom: 0; }
```

间距值与配置页 `.config-group`（18px）一致；`:last-child` 清零避免面板底部多出空白；其余单卡片标签页不受影响。

**验证**：本地起 `python app.py`，浏览器打开 ⑥ 标签页，`getComputedStyle` 实测三张卡片下边距为 `18px / 18px / 0px`，截图确认卡片间留白与配置页一致；临时服务与浏览器标签页已清理。

## 分支工作流

仓库分两条线：**`main` 是稳定线，`dev` 是开发测试线**。

| 分支 | 角色 | 谁推 |
|---|---|---|
| `main` | 稳定版，也是「检查更新」拉取的目标 | 只在 dev 验证通过后，由明确指令合并推送 |
| `dev` | 日常开发、试验新功能 | 开发过程中随手推 |

**开发**：本地 checkout 留在 `dev`，改动 → 自测 → 提交 → `git push origin dev`。

**发布**（需明确指令后才执行）：

```bash
git checkout main
git merge dev        # dev 是 main 的直接后继，快进即可
git push origin main
git checkout dev     # 切回开发线
```

**注意**：当 `dev` 领先 `main` 时，在 `dev` 上点「检查更新」会提示「无法直接更新（本地有未推送的提交或改动）」——这是预期行为，不是故障，发布合并后即恢复。

## 关键说明

- **数据源**：默认 SerpBase（$3 起、额度不过期），可下拉切换 Serper.dev；两家返回已归一化
- **AI**：默认 DeepSeek（便宜），可在配置页下拉切换 u2-flash / spark-x2.6 / 任意 OpenAI 兼容 API
- **发布**：默认 WordPress REST API；若站点不是 WordPress，需调整
- **标准**：`templates/fitfeverwear-seo-content-SKILL.md` 是唯一事实来源。③ 生成时后端实时读取其中的 `## Operating principles`（写作原则，注入 system prompt）与 `### Step 3 — Article generation`（文章结构，注入 user prompt）；改文件即改生成行为，无需改代码。文件缺失或标题不匹配时回落到 `core.py` 里的 `DEFAULT_PRINCIPLES` / `DEFAULT_STRUCTURE`，③ 面板顶部的状态条会显示「标准已加载 vX.X」或「标准未接上」。③ 面板的「预览标准」可查看当前生效的完整文件。
- **安全**：API Key 仅保存在本机 `config.json`，不上传，且已被 `.gitignore` 忽略

## ⚠️ 前置条件

**fitfeverwear.com 域名正在续费、服务器待切换**（2026-11-12 进展：已确认续费，wp-admin 凭据已发出）。

发布前需要落实：

1. **域名 + 服务器**：续费完成、服务器切换到位
2. **WordPress 凭据**：后台 → 用户 → 个人资料 → 应用密码，填进「⚙ 配置」页的 `wp_user` / `wp_app_password`
3. **Google Search Console 凭据**：见下节 4 步
4. 以上就绪前一律先发 `draft`，不要 `publish`

### Google Search Console 凭据（4 步，免费）

1. **Google Cloud Console** 建项目 → 启用 **Search Console API**
2. **IAM → 服务账号 → 创建密钥（JSON）**，下载后放到项目根目录并改名 `gsc_credentials.json`
3. 记下服务账号邮箱（形如 `xxx@xxx.iam.gserviceaccount.com`）
4. **Google Search Console → 设置 → 用户和权限**，把那个邮箱加为属性用户

该文件已在 `.gitignore` 中，不会传到 GitHub。

**属性类型**：`gsc_site_url` 填 `https://fitfeverwear.com/` 表示「URL 前缀」属性（用 HTML 标签或 HTML 文件验证所有权，**API 支持**）；填 `sc-domain:fitfeverwear.com` 表示「域名」属性（用 DNS TXT 验证）。两者互斥，只能选一种，且必须与 GSC 里实际添加的属性一致，否则接口会返回 403。

**结尾斜杠**：URL 前缀属性在 Search Console API 里必须写成 `https://fitfeverwear.com/`（结尾带 `/`），漏掉结尾斜杠会返回 403。工具会自动补全结尾斜杠，配置里写不带斜杠的 `https://fitfeverwear.com` 也能正常工作。

**代理（需翻墙时必填）**：Search Console API 在直连 Google 被阻断的网络里会超时（表现为 `WinError 10060`）。工具已改用 `requests` 发请求以支持代理，在「⚙ 配置」页 GSC 分组里的「代理」填 `http://127.0.0.1:7897`（clash-verge 混合端口）即可；留空则走系统代理或直连。若服务账号邮箱未被加为属性用户，接口会返回 403，此时「测试连接」会提示完整的邮箱地址。

## 🔧 GSC 排查记录（代理 / 权限 / 验证）

⑤ 收录检查报错时先对照这节，都是实际踩过的。

### 报错对照表

| 报错 | 真正的原因 | 处理 |
|---|---|---|
| `HTTPSConnectionPool ... Read timed out (read timeout=30)` / `[WinError 10060]` | 直连 Google 被网络阻断，而 `googleapiclient` 默认用的 `httplib2` **不读代理**（要 PySocks 才支持，通常没装） | 填「代理」字段；工具已改用 `requests` 发请求 |
| HTTP 403 `PERMISSION_DENIED: You do not own this site` | 服务账号邮箱没被加为该属性的用户；或属性类型 / 结尾斜杠不匹配 | 到该属性「设置 → 用户和权限」把服务账号邮箱加为「用户」；属性类型必须与 `gsc_site_url` 一致 |
| 「凭据有效，但账号下暂无已授权站点」 | 服务账号名下没有任何已授权属性（`GET /webmasters/v3/sites` 返回空列表） | 先在 GSC 添加属性并完成所有权验证，再加服务账号 |
| HTTP 404（接口路径） | URL Inspection 的正确路径是 `v1/urlInspection/index:inspect`（**冒号**），写成 `webmasters/v3/urlInspection/index/inspect` 会 404 | 用工具即可，已修正 |
| HTTP 404（提交 sitemap） | sitemaps 提交用 **PUT** 不是 POST | 用工具即可，已修正 |
| HTTP 403（提交 sitemap） | 缺完整 `webmasters` scope（readonly 只能读） | 工具已用完整 scope；仍 403 则服务账号权限不足 |
| `Expecting value: line 1 column 1` | GSC 提交 sitemap 成功时返回**空 body** | 工具已容忍空响应 |
| HTTP 403（Indexing API） | 未启用 Indexing API，或服务账号不是 Owner/Full user | 见下「Indexing API 授权」 |
| 代理端口连不上 / 超时 | clash 没开，或端口不是 7897 | 确认 `127.0.0.1:7897` 在监听 |

### 网络诊断怎么做

`httplib2` 与 `requests` 对代理的态度不同，这是排查的核心：

1. **看系统代理有没有被识别**：`python -c "import urllib.request as u; print(u.getproxies())"`。返回空 `{}` 说明没设系统代理，此时只能靠配置里显式填 `proxy`。
2. **测代理是否真的通**：用 `requests` 带 `proxies={"http":"http://127.0.0.1:7897","https":"http://127.0.0.1:7897"}` 请求 `https://searchconsole.googleapis.com/webmasters/v3/sites`，返回 200 即通。
3. **排除 IPv6 嫌疑**：把 `socket.getaddrinfo` 改成只返回 IPv4 后 `httplib2` 照样超时——不是 IPv6 的锅，纯粹是代理没生效。

### 属性验证：两种方式互斥

| 方式 | 怎么做 | 适用 |
|---|---|---|
| HTML 标签 | 把 `<meta name="google-site-verification" content="...">` 插进首页 `<head>`（WordPress 可用 WPCode 插件的 Header 框） | URL 前缀属性 |
| HTML 文件 | 把 Google 给的 `googleXXXXXXXX.html` 传到**站点根目录**（hPanel → 文件管理器 → `public_html`），浏览器能直接打开 `https://域名/googleXXXXXXXX.html` 即算就位 | URL 前缀属性 |
| DNS TXT | 在域名 DNS 里加一条 TXT 记录 | 域名属性 |

**别混用**：HTML 标签和 HTML 文件是两种并列的验证方式，二选一即可，不需要都做。Google 给的 `.html` 文件里那行 `google-site-verification: googleXXXX` **不是 meta 标签**，别粘进 WPCode 的 Header 框——那是文件法专用的。

### 代理的生效优先级

```
config.json 的 proxy（显式，最优先）
  → 系统代理（requests 的 trust_env 读注册表 / 环境变量）
    → 直连
```

填了 `proxy` 就一定走它；留空则看系统代理；两者都没有就直连（需要翻墙的网络里会超时）。

### 已知限制

- **只有 GSC 走代理**。① SERP（SerpBase / Serper）和 ③ AI 生成目前仍是直连，在需要翻墙的网络里这两步同样可能失败。DeepSeek / 讯飞 / 云知声是国内接口一般不受影响，SerpBase / Serper 是境外接口受影响较大。后续若要支持，把 `core.proxy_from_config(cfg)` 传给对应的 `requests` 调用即可。

## 注意事项

- 不要编造价格、MOQ、认证等事实（需人工核查）
- AI 生成内容必须人工核查后再发布
- 遵守 Google 内容政策，避免薄内容/关键词堆砌
- 评论营销、社媒自动化有平台合规风险，先不碰

## 后续迭代方向

**数据源扩展**

- **GA4**（Google Analytics Data API）—— 流量、来源、落地页、转化漏斗
- **WooCommerce 订单数据** —— 哪些产品真正产生销售和利润
- **多平台 SERP**（SerpApi：Facebook / Instagram / TikTok / 百度 / 必应）

**报告与运营**

- 周报 / 月报自动化（GSC + GA4 + 订单，自然周 / 月各一份）
- 数据回流（GA4 + GSC → 淘汰无转化选题）
- 网站技术健康监控（PSI / CWV / 404 / Schema）

**其他**

- 数据服务化（按条数订阅、配额计费）
- 评论驱动选题（接入 Reddit / 什么值得买 / 小红书评论）
- 多站点 / 多品牌配置
- 打包成单个 `.exe`（PyInstaller）

## ⚠️ 打不开？先看这里

| 现象 | 原因 | 解决 |
|---|---|---|
| 双击没反应 / 报「不是内部或外部命令」 | `.bat` 是 **LF 换行**，cmd.exe 需要 **CRLF**，多行 `for` 块会被拆碎 | 用 VS Code 右下角把换行符改为 `CRLF` 再保存；或执行 `python -c "p='start-desktop.bat';d=open(p,'rb').read();open(p,'wb').write(d.replace(b'\r\n',b'\n').replace(b'\n',b'\r\n'))"` |
| `No module named 'flask'` | 机器上有多个 Python，启动器用了没装依赖的那个 | 启动器已自动寻找带依赖的 Python；仍报错则手动 `%PYEXE% -m pip install -r requirements.txt` |
| 窗口空白 / 一直转圈 | 端口被占，Flask 没起来 | 启动器已自动避让端口；仍失败就关掉占用 5000 端口的程序 |
| `No module named 'webview'` | 缺依赖 | 启动器会自动安装 |
| ⑦ 文件页点「下载」毫无反应（不弹框、不报错、不下文件） | pywebview 6.x 默认 `ALLOW_DOWNLOADS=False`，桌面内核（WebView2）会把下载请求直接取消 | 已在 `desktop.py` 中开启 `webview.settings['ALLOW_DOWNLOADS'] = True`；点下载会弹系统「另存为」对话框，默认定位到下载目录。浏览器版（start.bat）不受此限制，下载始终正常 |

**关键提醒**：`.bat` 文件必须保持 CRLF 换行。VS Code 默认 LF，保存后脚本会直接失效。

## ④ ⑤ 发布 / 收录 排障（实战积累）

### WordPress 应用密码（④ 报 401）

- **格式**：24 位纯字母数字，6 组 4 位（`XXXX XXXX XXXX XXXX XXXX XXXX`），**不含特殊字符**。
  密码里出现 `@`、`#` 之类，说明一定不是 WP 生成的应用密码。
- **生成位置**：wp-admin → 用户 → 个人资料 → 应用程序密码。
  「名称」只是给自己看的标签；真正的密码由 WP 生成，**只显示一次**，关掉页面就看不到。
- **最常见踩坑**：把密码填进了「新的应用程序密码名称」输入框，然后拿名称当密码用 → 必然 401。
- **401 错误码怎么读**：

  | 错误码 | 含义 |
  |---|---|
  | `incorrect_password` | 用户名对，但应用密码不对（填错 / 复制漏字） |
  | `rest_not_logged_in` | 凭据整体无效，或该用户还没启用应用密码 |
  | `invalid_username` | 登录名不存在（WP 登录名不区分大小写，但用户名要真实存在） |

- 认证方式是 **HTTP Basic**：`Authorization: Basic base64(wp_user : wp_app_password)`。

### Search Console 接口（⑤ 报 404 / 403）

- **正确端点**：`https://searchconsole.googleapis.com/v1/urlInspection/index:inspect`（`v1/` + **冒号**）。
  旧地址 `.../webmasters/v3/urlInspection/index/inspect` 已停用，调用返回 **404**。
- **站点列表**：`https://searchconsole.googleapis.com/webmasters/v3/sites`。
- **403 的两种原因**（工具会把 Google 原话一起显示出来）：
  1. 服务账号没有该属性权限 → GSC「设置 → 用户和权限」加为「用户」（阅读权限即可）；
  2. 检查的 URL 不属于该属性 → 十有八九是**文章 URL 填错了**（比如把接口地址填了进去），换成真实文章链接。
- **代理**：`google-api-python-client` 默认的 `httplib2` 不读代理，工具已改用 `google-auth` 签 token + `requests` 发请求，代理才生效。

### 收录状态怎么读

工具会把 `coverageState` 转成中文标签回填到评分表「收录?」列（判定大小写不敏感）：

| `coverageState` | 工具标签 | 含义 | 该怎么办 |
|---|---|---|---|
| `URL is unknown to Google` | 未知 | Google 还没爬过这个 URL | 等；或去 GSC 点「请求编入索引」 |
| `Crawled - currently not indexed` | 已抓取未收录 | 爬过了，但还没决定收录 | 等 Google 重新评估；长期如此就查内容质量 / 重复度 / 内链 |
| `Discovered - currently not indexed` | 已发现未抓取 | 发现了但还没爬 | 等；检查 robots.txt / 内链 |
| `Submitted and indexed` | 已收录 | 已收录 | 无需处理 |
| `Indexed, not submitted` | 已收录 | 已收录但不在 sitemap 里 | 正常 |
| `Duplicate without user-selected canonical` | 重复未收录 | 有重复页面 | 检查 canonical |

`verdict` 取 `PASS` / `NEUTRAL` / `FAIL`，配合 `coverageState` 一起看。

### 加快 Google 收录

- **最直接**：GSC「请求编入索引」。⑤ 的结果里有一个「在 Search Console 中打开」链接，点进去点按钮即可（有配额限制，别重复点）。
- **IndexNow 别指望加速 Google**：IndexNow 由 Bing / Yandex 主导，Google 并未正式采用它做收录。
  想覆盖 Bing 可以装（Rank Math / Yoast / AIOSEO / SEOPress 均内置），但对 Google 收录帮助有限。
- **确保文章进了 sitemap**：WordPress 默认 `wp-sitemap-posts-post-1.xml`，发布后自动收录。工具也会自动探测并提交站点 sitemap 到 GSC。

### Indexing API 授权（请求收录自动化）

工具可调用 Indexing API 自动请求 Google 收录指定 URL（`POST /api/request-indexing`，CLI 见 `core.request_indexing`）。它比 GSC 读取权限更严：

1. **GCP 控制台启用 Indexing API**：https://console.cloud.google.com/apis/library/indexing.googleapis.com
2. **GSC 属性「设置 → 用户和权限」**：把服务账号加为 **Owner 或 Full user**（Readonly 不够，Indexing API 只接受完全权限）

未授权时调用会返回 403，工具会给出这两步的可操作提示。Indexing API 有配额（每天 200 次提交），别对同一 URL 重复请求。

### 改了代码却不生效

- `debug=False` 的 Flask **不会热重载**，改完 `core.py` / `app.py` 必须重启应用（关掉窗口重开 `start.bat`）。
- Windows 上**多个 app.py 能同时监听 5000 端口**（`SO_REUSEADDR`），请求随机分发，可能命中还装着旧代码的进程，
  造成「明明改了却没生效」的假象。排查：`netstat -ano | findstr :5000`，只保留一个监听者。

### 本机 git push 走代理

直连 GitHub 不通（DNS 被污染 / 连接被重置）时临时走代理：

```bash
git -c http.proxy=http://127.0.0.1:7897 push origin dev
```

不建议直接改全局 `git config`，代理端口一变就失效。

