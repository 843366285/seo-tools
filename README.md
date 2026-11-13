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
   ↓ ② 选题评分（7 维加权 + Step 6 回填列）
Top 10 选题
   ↓ ③ AI 生成文章（按 SKILL.md 标准实时生成）
文章初稿（Markdown）
   ↓ ④ 人工核查（事实 + 数据 + 合规）
发布 WordPress
   ↓ ⑤ 查收录 / 排名 / 展示
效果数据（Search Console）→ 回填 ② → 回灌选题
```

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

# 方式 B：自己给检索式（每行/每个参数一条，优先于 --seed）
python scripts/01_serp_collector.py \
  --queries "swimwear manufacturer" "how to start a swimwear brand"

# ② 生成选题评分表（打开 Excel 填 D–J 列，K/L 自动算；M–R 列为 Step 6 回填列）
python scripts/02_topic_scorer.py \
  --input data/serp_raw.xlsx --output data/topics_scored.xlsx

# ③ 生成文章
python scripts/03_article_generator.py \
  --topic "how to start a swimwear brand" \
  --keyword "swimwear manufacturer"

# ④ 发布到 WordPress（先 draft）
python scripts/04_wp_publisher.py --file data/article.md --status draft

# ⑤ 查收录
python scripts/05_gsc_checker.py --url "https://fitfeverwear.com/your-article"
```

### 方式三：MCP（让 Claude Code / Codex 直接查 SERP）

一次性查询没必要开工具——把 ① 的采集能力包成 MCP 工具挂给 agent 就行。
三个工具：`serper_dorks`（展开检索式，不耗额度）、`serper_search`（查一次 SERP）、
`serper_collect`（批量采集，可写 Excel）。逻辑复用 `core.py`，与桌面工具同一套。

```bash
# Claude Code（用项目内 venv 的解释器）
claude mcp add fitfeverwear-serper -- D:/VibeCoding/HUDAN/fitfeverwear-seo-tool/.venv/Scripts/python.exe D:/VibeCoding/HUDAN/fitfeverwear-seo-tool/mcp-server/server.py

# Codex CLI：编辑 ~/.codex/config.toml
# [mcp_servers.fitfeverwear-serper]
# command = "D:/VibeCoding/HUDAN/fitfeverwear-seo-tool/.venv/Scripts/python.exe"
# args = ["D:/VibeCoding/HUDAN/fitfeverwear-seo-tool/mcp-server/server.py"]
```

详见 [mcp-server/README.md](mcp-server/README.md)。

## 目录结构

```
fitfeverwear-seo-tool/
├── README.md                      # 本文件
├── requirements.txt               # Python 依赖
├── .venv/                         # 项目虚拟环境（MCP 服务固定用它，不入库）
├── config.example.json            # 配置模板（复制为 config.json 填密钥）
├── app.py                         # Flask 后端 + Web UI（桌面应用）
├── desktop.py                     # pywebview 桌面启动器
├── core.py                        # 核心逻辑（共用）
├── start.bat                      # 一键启动（浏览器版）
├── start-desktop.bat              # 一键启动（桌面窗口版）
├── web/
│   ├── templates/index.html       # 前端页面
│   └── static/                    # CSS + JS
├── scripts/                       # CLI 脚本（与 core.py 等价）
│   ├── 01_serp_collector.py
│   ├── 02_topic_scorer.py
│   ├── 03_article_generator.py
│   ├── 04_wp_publisher.py
│   └── 05_gsc_checker.py
├── mcp-server/                    # MCP 服务：把 ① 采集能力暴露给 Claude Code / Codex
│   ├── server.py                  #   serper_dorks / serper_search / serper_collect
│   ├── smoke_test.py              #   不耗额度的握手冒烟测试
│   └── README.md                  #   客户端接入配置
├── templates/
│   └── fitfeverwear-seo-content-SKILL.md   # 标准说明书（唯一事实来源）
└── data/                          # 输出目录（自动生成）
```

## 配置密钥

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
| `proxy` | ——（可选，配置页可填） | 访问 Google 需代理时填，如 `http://127.0.0.1:7897`；留空走系统代理或直连 |

### AI 模型服务商（③ 文章生成）

「⚙ 配置」页可下拉选择四家：

| `ai_provider` | 接口地址 | 模型 | Key 字段 |
|---|---|---|---|
| `deepseek` | `https://api.deepseek.com` | `deepseek-flash`（可切 `deepseek-v4-pro`） | `deepseek_api_key` |
| `u2-flash` | `https://maas-api.unisound.com/v1` | `u2-flash` | `u2_flash_api_key` |
| `spark-x2.6` | `https://maas-api.cn-huabei-1.xf-yun.com/v2` | `spark-x2.6` | `spark_x26_api_key` |
| `custom` | 手动填写 | 手动填写 | `deepseek_api_key` |

均为 OpenAI 兼容的 `/chat/completions` + Bearer 认证，所选服务商的 Key 互相独立保存，切换时无需重填。

**脏值自愈**：`config.json` 里只有一个共用的模型名 / 接口地址字段，历史上出现过「服务商已切成 A、模型名还留着 B 的」导致 ③ 生成报 `model_not_found` 的情况。现在后端会做归一：旧版本遗留名（如 `deepseek-v4-flash`）自动映射到现名；明显属于别家服务商的模型名 / 接口地址回落到当前服务商预设。用户自己填的自定义模型名和自建网关地址不受影响，原样保留。

选 `deepseek` 时，Model 输入框下方会出现 `deepseek-flash` / `deepseek-v4-pro` 两个快捷标签，点一下即可切换（也可直接在输入框手填其他模型名）。两个模型名均以 DeepSeek 官方文档为准。

**密钥来源**：首次生成 `config.json` 时，会自动从 `~/.workbuddy/models.json` 补全 `u2-flash` / `spark-x2.6` / `deepseek-v4-*` 的 Key（只读这几个 id，其他密钥不读取）；之后一律以 `config.json` 为准，手动清空不会被自动写回。

**测连通性**：点「测试连接」会用当前表单参数发一次最小请求，弹窗告知「连接成功」（含服务商 / 模型 / 接口 / 模型回复）或「连接失败」（含 HTTP 状态与报错原因）。

### SERP 数据源（① 数据采集）

「⚙ 配置」页可下拉选择两家，各自独立保存 Key，切换时无需重填：

| `serp_provider` | 接口 | 单价 | 免费额度 | 额度过期 |
|---|---|---|---|---|
| `serpbase`（默认） | `POST https://api.serpbase.dev/google/search` | ≈$0.30–0.50 / 千次 | 注册即送（100–500 次，以官网为准） | 永不过期 |
| `serper` | `POST https://google.serper.dev/search` | $1.00 / 千次 | 2,500 次 | 未明确 |

两家都是 `X-API-Key` 头 + POST JSON，返回结构高度相似。`core.serp_search()` 已把两者归一化（统一成 `organic` / `peopleAlsoAsk`），因此下游的 dorks 展开、Excel 落盘、通道标注、MCP 工具都无需区分数据源。SerpBase 用 `status == 0` 表示成功（HTTP 200 不代表成功），且失败的搜索不扣费——这一判断已在适配器里处理。

**在线更新**：右上角「检查更新」会 `git fetch` 远端并对比版本。发现新提交时弹窗列出提交清单，点「立即更新」执行 `git merge --ff-only` 拉平代码，随后自动重启应用、页面自动刷新——不需要重新下载或重装。只做快进合并，本地有未推送提交或改动时会直接报错而不擅自处理；`config.json`、`data/`、凭据文件均在 `.gitignore` 中，更新不会覆盖配置与数据。重启由 `/api/health` 探针确认新进程接管（返回当前运行版本号）后再刷新页面；新进程拉起失败时旧进程会继续提供服务，不会出现「新的没起来、旧的也没了」的真空。`index.html` 引入的 `app.js` / `style.css` 会带上当前提交号（`?v=<commit>`），版本一变缓存即失效，热更新后不会继续读到旧的静态资源。

**更新目标始终是 `origin/main`**，与当前本地在哪条分支无关。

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

**关键提醒**：`.bat` 文件必须保持 CRLF 换行。VS Code 默认 LF，保存后脚本会直接失效。

