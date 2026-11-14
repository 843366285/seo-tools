---
name: fitfeverwear-product-page
description: Product detail page (PDP) content template for fitfeverwear.com, adapted from Gymshark-style PDP structure for a B2B swimwear/activewear manufacturer. Use when writing or reviewing a product page. Do not fabricate prices, MOQ, certifications, or lead times.
---

# fitfeverwear 产品详情页模板

> **用途**：写产品详情页（PDP）时套用本模板。结构参考 Gymshark 等高转化 DTC 产品页，
> 但按 fitfeverwear 的 B2B 定位改造——访客是采购/品牌方，转化目标是**询盘**而非直接下单。
>
> **规则**：与 SKILL.md 一致——不编造价格、MOQ、认证、交期。拿不到依据的写「怎么判断」，
> 不写数字；确实需要数字的地方用 `[待需求方确认]` 占位。

## 与 Gymshark 的异同

| 维度 | Gymshark（DTC 参考） | fitfeverwear（B2B 适配） |
|---|---|---|
| 首屏转化 | Add to Bag | Request a Quote / 询盘表单 |
| 价格 | 直接标价 | `[待确认]` 或用「价格区间 + 询盘」 |
| MOQ | 无 | 必写（占位符） |
| 面料/工艺 | 产品故事 + 技术卖点 | 同结构，但强调**可核查的**成分与测试标准 |
| 尺码 | 模特数据 + 尺码表 | 尺码范围 + 定制尺码能力 |
| 信任元素 | 用户评价 | 评价 + **质检流程 / 测试报告 / 合作流程** |
| 配送 | 快递时效 | 打样 + 大货交期（占位符） |

## 模板结构

### 1. 首屏（Above the Fold）

```markdown
# [产品名] — [一句话定位，含核心关键词]

[主图 / 多图轮播]

颜色：[色卡]　尺码：[范围]　MOQ：[待需求方确认]

[Request a Quote]  [下载产品资料 PDF]
```

**要点**
- 标题含核心关键词，≤60 字符
- 一句话定位要落在**场景**上（参考 SKILL.md 场景矩阵），如「high-support sports bra for running」
- 主图 ≥3 张：正面 / 侧面 / 细节（面料、缝线、标签）

### 2. 产品故事（Product Story）

```markdown
## Designed for [场景]

[2–3 句：这个产品为哪个场景解决什么问题，落到具体动作，不空泛。]

- **[功能点 1]**：[具体描述，对应场景矩阵的「必写功能」]
- **[功能点 2]**：...
- **[功能点 3]**：...
```

**要点**
- 必须命中至少一个场景组合（运动类型 × 人群 × 运动特点）
- 功能描述要可核查：说「怎么判断」而不是「行业领先」

### 3. 面料与工艺（Fabric & Construction）

```markdown
## Fabric & Construction

| 项目 | 说明 |
|---|---|
| 成分 | [待需求方确认] |
| 克重 | [待需求方确认] |
| 弹性 | [待需求方确认] |
| 耐氯 | [测试标准或「怎么判断」] |
| 抗 UV | [测试标准或「怎么判断」] |
| 缝制工艺 | [待需求方确认] |

[补充：面料来源、染色工艺、环保认证（如有）]
```

**要点**
- 表格是 Gymshark 页面最有效的信息载体，采购方扫一眼就能对比
- 没有依据的数字一律占位，不写「约」「大概」等模糊值

### 4. 版型与尺码（Fit & Sizing）

```markdown
## Fit & Sizing

- **版型**：[修身 / 宽松 / 高腰 …]
- **尺码范围**：[XS–XXL / 定制]
- **模特数据**：[身高 / 体重 / 穿着尺码]（如有实拍）
- **定制**：[是否支持按客户尺码表打版]

[尺码表图片或表格]
```

### 5. 质量与认证（Quality & Compliance）★差异化核心

```markdown
## Quality & Compliance

**质检流程**
1. [来料检验]
2. [制程检验]
3. [成品检验]
4. [测试报告]

**可提供的文件**
- [面料测试报告]
- [色牢度 / 耐氯测试]
- [其他认证（如有）]

> 以上为可核查项，不写未经验证的「认证」名称。
```

**要点**
- SKILL.md 原则 7：内容重心是**产品质量标准与售后服务**
- 这一节是 B2B 采购最关心的部分，要写实、写细
- 拿不到文件的写「可应要求提供」，不要编造

### 6. 定制与打样（Customization & Sampling）

```markdown
## Customization & Sampling

| 项目 | 说明 |
|---|---|
| 定制范围 | [OEM / ODM / 私标 / 包装] |
| 打样周期 | [待需求方确认] |
| 打样费用 | [待需求方确认] |
| 大货交期 | [待需求方确认] |
| 起订量 | [待需求方确认] |
```

### 7. 合作流程（How to Work With Us）

```markdown
## How to Work With Us

1. 询盘 → 2. 沟通需求 → 3. 打样 → 4. 确认 → 5. 大货 → 6. 交付

[CTA: 提交询盘]
```

**要点**
- 让采购方知道下一步该做什么，降低决策成本
- 流程步骤要真实，不要编造「24 小时出样」之类

### 8. FAQ

```markdown
## FAQ

### What is your MOQ for [product type]?
[2–4 句，真实答案或「MOQ 按款式与工艺评估，询盘后提供」]

### Do you provide fabric test reports?
[2–4 句]

### Can you customize the fabric composition?
[2–4 句]

### How long does sampling take?
[2–4 句]
```

**要点**
- FAQ 问句来自真实 PAA / 采购常问问题
- 答案 2–4 句，不确定就指向询盘

### 9. 结尾 CTA

```markdown
## Ready to discuss [产品名]?

[Request a Quote]  [Contact Us]
```

## 结构化数据（配合工具 ⑥ 面板）

发布时用工具生成并附加：
- **Product** schema：name / image / description / brand / sku
- **BreadcrumbList**：Home / 产品分类 / 产品名
- **FAQPage**：上面的 FAQ

> 注意：B2B 产品页通常不标价格，Product schema 里 `offers` 可省略或写 `priceCurrency` + 询盘链接。

## 发布前核查（套用 ⑥ 核查清单）

- [ ] 标题含核心关键词，≤60 字符
- [ ] 命中场景组合（运动类型 × 人群 × 运动特点）
- [ ] 功能描述可核查，无「行业领先」类空话
- [ ] 价格/MOQ/交期/认证全部占位或真实，无编造
- [ ] 质检流程写实
- [ ] FAQ ≥3 条，来自真实 PAA
- [ ] 有内部链接（指向相关产品/分类页）
- [ ] CTA 指向真实询盘页面
- [ ] 结构化数据已生成

## Version

- v0.1 — 2026-11-14 初版，参考 Gymshark PDP 结构，按 B2B 询盘目标改造
