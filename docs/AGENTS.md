# AGENTS.md · AI 助手工作指南

> 本文件为 AI Agent（妙手 / Claude Code / Codex 等）提供项目上下文、技术约定与操作规范。
> 日期：2026-11-14

---

## 〇、铁律（每次改动必须遵守）

> **改动后自动记录**：每次对项目做出任何改动后，必须自动将改动内容记录到 `docs/` 下对应的文档中，进行提炼和总结，方便后续查阅。

### 记录路由表

| 改动类型 | 记录到 |
|---|---|
| 代码改动 | `AGENTS.md` 技术约定 / `docs/seo/经验与踩坑.md` |
| 配置改动 | `AGENTS.md` 对应章节 |
| 新增交付物 | `docs/README.md` 交付物索引 |
| 流程变更 | `docs/seo/关键词研究实操记录.md` |
| 待办变化 | `docs/TODO.md` 完成/待办状态 |
| 新经验/踩坑 | `docs/seo/经验与踩坑.md` |

### 记录原则

1. **提炼要点**，不堆砌日志
2. **注明日期**
3. **保持交叉引用链接正确**
4. **方便他人（或未来的自己）快速理解改动全貌**

---

## 一、项目结构

```
fitfeverwear-seo-tool/              # 仓库根 D:/fitfeverwear-seo-tool/
├── docs/                            # 所有文档（本文件在此目录下）
│   ├── README.md                    # 文档总览与入口导航
│   ├── AGENTS.md                    # 本文件：AI 助手工作指南
│   ├── TODO.md                      # 当前待办与下一步计划
│   └── seo/                         # SEO 相关文档
│       ├── 关键词研究实操记录.md     # custom gift boxes 完整实操
│       ├── 经验与踩坑.md            # 技术经验总结
│       ├── AI-SEO工具_一期POC需求确认单.md
│       ├── AI-SEO工具_落地实施指南.md
│       ├── AI-SEO工具需求彻底分析.md
│       ├── AI-SEO工具（试运行）需求彻底分析_媒体补充版.md
│       └── oyoyi-topic-research-SKILL.md
├── scripts/                         # CLI 脚本（01–09 + run_pipeline）
├── mcp-server/                      # MCP 服务（serper_dorks / serper_search / serper_collect）
├── templates/                       # 内容生成标准说明书
├── web/                             # Flask + Web UI
├── data/                            # 输出目录（Excel 数据，不入库）
├── app.py / desktop.py              # 浏览器版 / 桌面版入口
└── README.md                        # 工具链完整文档

# 注：原 HUDAN 工作区（D:/VibeCoding/HUDAN/）已只保留 output/ 交付物与历史截图，
#     文档与工具链现在都在本仓库内。
```

---

## 二、工具链概览

AI-SEO 工具链就是这个仓库（`D:/fitfeverwear-seo-tool/`），一条五步流水线：

| 步骤 | 脚本 | 功能 |
|---|---|---|
| ① | `scripts/01_serp_collector.py` | SERP 采集：种子词 → Google 检索式（dorks）→ 原始数据表 |
| ② | `scripts/02_topic_scorer.py` | 选题评分：7 维加权 → 优先级分档（P1/P2/P3） |
| ③ | `scripts/03_article_generator.py` | AI 生成文章初稿（按 SKILL.md 标准） |
| ④ | `scripts/04_wp_publisher.py` | 发布到 WordPress（默认 draft） |
| ⑤ | `scripts/05_gsc_checker.py` | 查收录 / 排名 / 展示（Search Console） |

**原则**：① ② 跑规模，③ ④ ⑤ 人工核查后推进。工具采集后不人工判断是常见错误。

**自动化**：`scripts/run_pipeline.py` 把 ①②⑤ 串起来，配合妙手 automation 定时任务（每周一 09:00）自动执行，运行后自动分析结果并推送通知。③④ 保留人工核查环节。详见 [工具链 README](../README.md) 方式四。

**妙手 automation 管理**（任务名「SEO 流水线周报」，ID `1Casq4el2mNJ6HTlgvtGT`）：

```bash
paw automation list                                          # 查看所有任务
paw automation get --id 1Casq4el2mNJ6HTlgvtGT               # 查看任务详情
paw automation pause --id 1Casq4el2mNJ6HTlgvtGT             # 暂停
paw automation resume --id 1Casq4el2mNJ6HTlgvtGT            # 恢复
paw automation delete --id 1Casq4el2mNJ6HTlgvtGT            # 删除
```

---

## 三、技术约定

### 3.1 docx 生成规范（docx-js / Node.js）

- `ImageRun` 必须传 `type: "png"`，且 `altText` 三者（title / description / name）齐全
- 表格必须同时设 `columnWidths` 与每个 cell 的 `width`（DXA，**禁用 PERCENTAGE**）
- 底纹用 `ShadingType.CLEAR`（不是 SOLID）
- 中文引号必须用 U+201C/U+201D（`“”`），**绝不能写成 ASCII `"`** —— 会截断 JS 字符串导致语法错误
- 目录编号用 `numbering` config（`LevelFormat.DECIMAL`），文本里不要再手写"1. "前缀
- 校验：解包后 `pack --original` 触发校验器（`validated: true, repaired: 0` 为通过）

### 3.2 中文引号批量修复

当出现 `SyntaxError: missing ) after argument list`，十有八九是中文语境引号被写成了 ASCII。

**解法**：写状态机脚本逐行识别——`before` 为语法字符（`(` `[` `{` `,` `:` `=` 空格）→ 字符串定界符（保留）；`after` 跳过空格后为 `,)]};` 或行尾 → 定界闭；其余 → 文本引号，按出现顺序配对替换为 `“` / `”`。

### 3.3 PDF 导出（WPS Office COM）

本机无 LibreOffice 时，用 WPS Office COM 导出 PDF：

```powershell
$word = New-Object -ComObject Word.Application   # 实际为 WPS 12.1.0
$word.Visible = $false
$doc = $word.Documents.Open($docx)
$doc.SaveAs2($pdf, 17)                          # 17 = PDF
```

- 中文文件名会因编码问题报 "does not exist"，**复制成英文副本再操作**
- `CopyAsPicture` 不可用（剪贴板无图 + RPC 0x800706BE），导出 PDF 是可靠路径
- 结束时 ReleaseComObject 可能报 RPC 错误，无碍（PDF 已生成）

### 3.4 PDF 渲染为图片（WinRT，用于逐页目检）

- 必须用 **Windows PowerShell 5.1**（`powershell.exe`），pwsh 7 不支持 WinRT 类型语法
- 顶部需 `Add-Type -AssemblyName System.Runtime.WindowsRuntime`
- `PdfDocument` 用 **`LoadFromFileAsync`**（不是 `FromFileAsync`）
- `DataReader` 用 `New-Object` 构造，且需先 `$stream.GetInputStreamAt(0)`
- `System.WindowsRuntimeSystemExtensions.AsTask` 有两个重载：`IAsyncAction` 版**非泛型**，`IAsyncOperation<T>` 版才是泛型方法定义，用 `IsGenericMethodDefinition` 区分

### 3.5 截图规范（paw browser-action）

- JSON 参数，PowerShell 用**单引号**包裹
- 数据表类长页面：用 `viewport` + `deviceScaleFactor: 2` 触发重绘
- 图片过高的处理：在 HTML 里做"节选 + 底部说明"，而不是截全表再塞进文档
- PDF 查看器主视图 canvas 截图全黑时，先切 viewport 触发重绘

### 3.6 图片尺寸控制（docx 内）

A4 内容区：宽 6.27 英寸 × 高 9.69 英寸。图片宽度设 **560 px**，按原图比例换算高度，图片+图题控制在 850 px 内可单页放下。

---

## 四、工作流程规范

### 4.1 关键词研究 SOP（七步）

```
种子词 → 联想词 → 相关搜索 → 筛选维度 → 清洗分类 → 评估定级 → 布局验证
```

### 4.2 工具链使用原则

1. **人工定方向，工具跑规模** —— 工具负责批量采集与结构化，人工负责判断与决策
2. **先 draft 后 publish** —— 域名/服务器/凭据未就绪前一律先发草稿
3. **AI 生成内容必须人工核查** —— 不编造价格、MOQ、认证等事实
4. **每月复跑** Step ②–④，滚动更新词库

### 4.3 文件组织约定

- 交付物统一放 `output/`
- 实操截图放 `_shot/`
- 工具链数据放 `D:/fitfeverwear-seo-tool/data/`
- 技术经验沉淀到 `docs/seo/经验与踩坑.md`
- 待办事项记录在 `TODO.md`

---

## 五、常见陷阱速查

| 陷阱 | 症状 | 解法 |
|---|---|---|
| 中文引号写成 ASCII | `SyntaxError: missing ) after argument list` | 状态机脚本批量替换为 U+201C/U+201D |
| docx 表格宽度用 PERCENTAGE | 表格渲染异常 | 改用 DXA，同时设 columnWidths + cell width |
| WPS COM 打开中文文件名 | "does not exist" | 复制成英文副本再操作 |
| pwsh 7 跑 WinRT | 类型语法错误 | 改用 Windows PowerShell 5.1 |
| PDF canvas 截图全黑 | 截出来是黑屏 | 先切 viewport 触发重绘 |
| 图片塞不进 A4 | 图片跨页 | 宽度设 560 px，控制总高 ≤ 850 px |
