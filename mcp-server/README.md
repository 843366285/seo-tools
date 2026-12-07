# fitfeverwear Serper MCP Server

把工具 ① 数据采集的能力暴露成 MCP 工具，让 Claude Code / Codex CLI 这类 agent 也能直接查 Google SERP。
检索式展开（dorks）和采集逻辑直接复用 `../core.py`，**和桌面工具是同一套行为**，不会出现两边结果不一致。

## 工具列表

| 工具 | 作用 | 是否消耗额度 |
|---|---|---|
| `serper_dorks(seed, mode, competitor)` | 把种子词展开成 Google 检索式，返回通道名 + 条数 | 否 |
| `serper_search(query, gl, hl, num, provider)` | 查一次 SERP，返回自然结果 + People Also Ask | 1 次调用 |
| `serper_collect(seed/mode/competitor 或 queries, output, provider)` | 批量采集，返回全部结果，可选写 Excel | 每条检索式 1 次 |
| `gsc_page_funnel(days)` | GSC 页面级漏斗（曝光/点击/CTR/排名 + Top 查询），存 xlsx | 否 |
| `gsc_check_index(url)` | 单 URL 收录状态查询（URL Inspection） | 否 |
| `site_baseline(limit)` | 对 `published_urls.txt` 批量技术体检快照（不含 PSI） | 否 |
| `topics_score(seed/input_file/seeds_file)` | 本地选题评分：SERP 原始表 → 带公式评分表；`seeds_file` 支持多 seed 批量（与 CLI `--seeds-file` 同源） | 否 |
| `wp_publish_draft(title, content_md, status="draft")` | 发 WordPress（默认草稿；⚠ AI 内容需人工核查再公开）；正式发布时自动登记 + 回写评分表 + best-effort 提交 sitemap 到 GSC | 否 |
| `ai_alt_suggest(limit, all_weak)` | 扫 WC 产品图 alt，AI 起草英文替代文本，存草稿（只读） | AI 调用（仅对待补项） |
| `ai_meta_suggest(types, limit, no_html)` | 扫 WP 条目 Rank Math description，AI 起草 ≤155 字符描述，存草稿（只读） | AI 调用（仅对候选） |
| `ai_content_inventory(urls_file, limit)` | 已发布页盘点：标题/H1/描述/字数/Schema + GSC 漏斗 + AI 主题聚类与合并候选（只读） | AI 调用（分批） |

后五个工具（2026-12-05 新增）把 GSC / 基线 / 评分 / 发布接进了 MCP；AI 建议三件套（2026-12-06 新增）把「审计 → AI 修复稿」接进来，但**只出建议、不能写回**——写回（媒体库 alt / Rank Math description）统一走桌面或 CLI 的 `--apply`，且必须先人工核对草稿。只读类均可直接调用；
`wp_publish_draft` 默认建草稿，传 `status:"publish"` 会直接公开，调用方应先让人工核查内容。**草稿不登记 published_urls.txt**（对外不可抓取，登记只会让收录检查误报）；转 publish 后自动补登，或由流水线 sitemap 同步兜底。

`mode` 三档：`plain`（1 条）/ `standard`（5 条）/ `deep`（9 条，需竞品域名）。
**跑 `serper_collect` 前先调 `serper_dorks` 看 cost**，一条检索式 = 一次 Serper 调用。

## API Key

按顺序读取，不用重复填：

1. 环境变量 `SERPER_API_KEY` / `SERPBASE_API_KEY`
2. `../config.json` 的 `serp_provider` + 对应的 `serper_api_key` / `serpbase_api_key`（和桌面工具共用）

`serper_search` / `serper_collect` 另有一个可选的 `provider` 参数（`serpbase` / `serper`）：
**传了就按传的走，不传才回落到 `config.json` 的 `serp_provider`**。想在同一次会话里混用两家时用它。
Key 仍然只从上面两个来源读，且只读所选那家对应的那个字段——不会串用别家的 Key。

## 启动

```bash
python mcp-server/server.py
```

依赖：装在项目内 venv 里（已含 `mcp>=1.2,<2`）：

```bash
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

下面的示例都用这个 venv 的解释器（`.venv/Scripts/python.exe`），
避免依赖全局 Python 碰巧装了什么。

## 接入 Claude Code

命令行添加（路径换成本机 clone 位置）：

```bash
claude mcp add fitfeverwear-serper -- D:/fitfeverwear-seo-tool/.venv/Scripts/python.exe D:/fitfeverwear-seo-tool/mcp-server/server.py
```

或写进项目根目录的 `.mcp.json`——**直接复制仓库根 [`mcp.client.example.json`](../mcp.client.example.json)**，
把两处 `<你的项目路径>` 换成本机实际路径即可：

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

## 接入 Codex CLI

编辑 `~/.codex/config.toml`（Windows 是 `C:\Users\<你>\.codex\config.toml`，路径换成本机 clone 位置）：

```toml
[mcp_servers.fitfeverwear-serper]
command = "D:/fitfeverwear-seo-tool/.venv/Scripts/python.exe"
args = ["D:/fitfeverwear-seo-tool/mcp-server/server.py"]
```

或用命令行：

```bash
codex mcp add fitfeverwear-serper -- D:/fitfeverwear-seo-tool/.venv/Scripts/python.exe D:/fitfeverwear-seo-tool/mcp-server/server.py
```

改完重启客户端，用 `claude mcp list` / `codex mcp list` 确认已挂上。

## 冒烟测试

不调 API、不消耗额度，只验证握手和工具注册：

```bash
python mcp-server/smoke_test.py
```

## 适合 / 不适合

**适合交给 agent 的**：临时查一个词的 SERP、看某篇文章排第几、找几条真实用户评论当写作素材。

**仍建议走桌面工具的**：要重复跑、要落 Excel、要进 ② 评分、要回填 Step 6 —— 这些是流水线的活，一次性的查询才交给 agent。
