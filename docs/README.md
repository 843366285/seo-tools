# 文档中心 · fitfeverwear-seo-tool

> 跨境电商 + AI-SEO 工具链 · 关键词研究 · 内容生产流水线

---

## 项目概述

本仓库（`D:/fitfeverwear-seo-tool/`）就是 AI-SEO 工具链，文档集中在 `docs/`；非洲跨境电商平台的交付物仍在原工作区 `D:/VibeCoding/HUDAN/output/`。

| 主线 | 说明 | 核心交付物 |
|---|---|---|
| **AI-SEO 工具链** | 数据驱动的 SEO 内容生产流水线，覆盖 SERP 采集 → 选题评分 → AI 生成 → WordPress 发布 → GSC 收录验证 | [工具链 README](../README.md) |
| **非洲跨境电商平台** | 面向非洲市场的跨境电商平台功能需求文档（伊博语市场 V1.0 / 综合专业版 V2.0） | `D:/VibeCoding/HUDAN/output/非洲跨境电商平台_功能需求文档.docx` 等 |

---

## 文档导航

| 文档 | 用途 | 适合谁 |
|---|---|---|
| [README.md](./README.md) | 本文件，工作区总览与入口 | 所有人 |
| [AGENTS.md](./AGENTS.md) | AI 助手工作指南：项目结构、技术约定、操作规范 | AI Agent / 开发者 |
| [TODO.md](./TODO.md) | 当前待办与下一步计划 | 项目负责人 |
| [seo/关键词研究实操记录.md](./seo/关键词研究实操记录.md) | `custom gift boxes` 关键词研究完整实操记录与数据结论 | 运营 / SEO |
| [seo/经验与踩坑.md](./seo/经验与踩坑.md) | docx 生成、PDF 渲染、截图等技术经验总结 | 开发者 |
| [fitfeverwear-seo-tool/README.md](../README.md) | AI-SEO 工具链完整文档（安装、配置、使用、排障） | 开发者 / 运营 |

---

## 核心交付物索引

### 关键词研究

| 交付物 | 路径 |
|---|---|
| Google 关键词研究操作手册 V1.2（31 页，含 5 张实操截图） | `Google关键词研究操作手册.docx` |
| SERP 原始数据（51 条） | `D:/fitfeverwear-seo-tool/data/serp_raw_giftboxes.xlsx` |
| 选题评分表（46 条候选选题） | `D:/fitfeverwear-seo-tool/data/topics_scored_giftboxes.xlsx` |
| 自动化流水线脚本（①②⑤ 定时任务） | `D:/fitfeverwear-seo-tool/scripts/run_pipeline.py` |
| 工具链脚本集（01 采集 → 09 发帖 + run_pipeline） | `D:/fitfeverwear-seo-tool/scripts/` |
| 流水线运行报告（每次自动生成） | `D:/fitfeverwear-seo-tool/data/pipeline/YYYY-MM-DD/pipeline_report.md` |

### 产品详情页（PDP）

| 交付物 | 路径 |
|---|---|
| 产品详情页模板与填写指引（发需求方，含模板结构 + 信息清单 + 影响说明） | `fitfeverwear-产品详情页模板与填写指引.docx` |

### 跨境电商平台

| 交付物 | 路径 |
|---|---|
| 非洲跨境电商平台功能需求文档 V1.0 | `非洲跨境电商平台功能需求文档V1.0.docx` |
| 非洲跨境电商平台功能需求文档 V2.0（综合专业版） | `output/非洲跨境电商平台功能需求文档_综合专业版_V2.0.docx` |
| 跨境电商平台功能需求文档（伊博语市场 V1.0） | `output/跨境电商平台功能需求文档_非洲伊博语市场_V1.0.docx` |

---

## 快速开始

### 运行 AI-SEO 工具链

```bash
cd D:/fitfeverwear-seo-tool
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
# 复制配置模板并填入 API Key
copy config.example.json config.json
# 启动桌面应用
start-desktop.bat
```

详见 [fitfeverwear-seo-tool/README.md](../README.md)。

### 复现关键词研究流程

```bash
cd D:/fitfeverwear-seo-tool
# Step 1: SERP 采集
python scripts/01_serp_collector.py --seed "custom gift boxes" --mode standard --gl us --hl en --output data/serp_raw_giftboxes.xlsx
# Step 2: 选题评分
python scripts/02_topic_scorer.py --input data/serp_raw_giftboxes.xlsx --output data/topics_scored_giftboxes.xlsx
```

完整实操记录见 [seo/关键词研究实操记录.md](./seo/关键词研究实操记录.md)。
