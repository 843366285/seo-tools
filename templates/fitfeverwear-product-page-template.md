# fitfeverwear 产品详情页（PDP）模板 · C 端版 v2

> 适用站点：`https://fitfeverwear.com`（WordPress + WooCommerce，美国市场，价格带 $39–$49）
> 品牌：**FitFever**（域名 fitfeverwear.com；GYMQUASAR 仅后台账户名，不用于前台）
> 产品线：SculptBack™ 反向交叉美背运动文胸 / CloudSkin™ 高腰瑜伽裤 / Matching Set 两件套
> 素材来源：`data/pdp-source/`（需求方提供的 AI 案例 + HIIT 面料指南）
>
> **三条硬规则**
> 1. 价格 / 成分 / 认证 / 交期 / 尺码：**宁可不写，不能编**。缺失用 `[confirm: ...]` 标出，不要猜。
> 2. **引证**：任何性能断言（"深蹲不透""回弹 90%"）必须给出来源（学术文献 / 官方文档 / 品牌实测），并在文末「引用来源」列出；无来源的断言不得写成事实。
> 3. C 端话术：**禁止** MOQ / Request a Quote / OEM / 询盘 / 报价 / wholesale 等 B2B 词（`06 --channel product` 会 fail）。

---

## 0. 发布前必填（缺任何一项都不要生成，先向需求方要）

| 字段 | 说明 |
|---|---|
| 🔴 产品名称 | 英文全称（含系列名，如 CloudSkin™） |
| 🔴 价格 | 美元定价；不写促销价除非已确认 |
| 🔴 颜色 | 逐个列出（如 Midnight Black / Sage Green / Mocha / Dusty Rose） |
| 🔴 尺码表 | S / M / L / XL **分开**，含腰围/臀围/内缝（inch + cm） |
| 🔴 成分 | 精确到百分比（如 75% Recycled Polyamide, 25% Elastane） |
| 🔴 主图 | 真实产品图 URL（**不得**用 `prod_loading.gif`） |
| 🔴 退货政策 | 天数与条件（用于「售后」段与退货政策结构化数据） |

---

## 1. SEO Meta（控制搜索结果摘要）

- **Meta Title**（≤ 60 字符，含品牌 FitFever）：
  `CloudSkin™ Buttery-Soft High-Waisted Yoga Leggings – No Front Seam | FitFever`
- **Meta Description**（≤ 160 字符，含核心词 + 卖点）：
  `Experience weightless, squat-proof comfort. Our high-waisted naked-feel yoga leggings feature a seamless front, no-roll tummy control & matching bra set.`

> 需要屏蔽摘要时用 `noindex`（单页）/ `max-snippet`（限制长度），见 GSC 文档「精选摘要和您的网站」。

---

## 2. H1 与首屏（10 秒抓住注意力）

- **H1**：`CloudSkin™ Buttery-Soft High-Waisted Yoga Leggings – Squat-Proof & No Front Seam`
  （套装页：`CloudSkin™ 2-Piece Matching Yoga Set – Criss-Cross Bra & High-Waisted Leggings`）
- **Sub-headline**（直击动作痛点，一句话）：
  `Weightless, second-skin softness meets squat-proof confidence — seamless front, stay-put high waistband, designed to pair with our SculptBack™ Criss-Cross Sports Bra.`
- **4 个核心卖点**（短句，可配图标）：
  1. Zero Front Seam – No Camel Toe
  2. 100% Squat-Proof Opacity
  3. Stay-Put High Waistband（4.5 in / 11.5 cm）
  4. Sweat-Wicking & Brushed Matte Finish

---

## 3. 面料与结构（E-E-A-T 核心区）

- **成分**：`75% Recycled Polyamide (Nylon), 25% Elastane (Spandex)`
- **结构亮点**：
  - 4-Way Recovery Elasticity（高 gauge 氨纶回弹）
  - Glute-Contouring V-Seam（后臀 V 形剪裁）
  - Gusseted Crotch & Flatlock Stitching（菱形裆片 + 平锁缝）
  - 腰头：`4.5-inch (11.5 cm) contoured waistband`
- **🔍 引证（每条断言一行来源）**：
  - 断言：`高弹面料在大幅拉伸后快速回弹` → 来源：`[confirm: 需品牌实测或面料厂数据]`
  - 断言：`合成纤维比纯棉降低心率漂移 8.4%` → 来源：`IJSPP 服装热湿舒适性研究（见 data/pdp-source/hiit-fabric-guide-and-yoga-template.txt）`
  - 断言：`高冲击运动乳房位移可达 15 cm` → 来源：`University of Portsmouth 乳腺健康研究（同上）`

> 没有来源的性能断言，要么标 `[confirm: ...]`，要么删掉。

---

## 4. 场景与对比表（方便 AI 抽取 + 提升转化）

| 维度 | 普通低弹运动服 | FitFever 瑜伽系列 |
|---|---|---|
| 前裆与腰部 | 有缝线摩擦、腰头下滑卷边 | 无前裆缝 + 加宽包裹高腰 |
| 拉伸回弹 | 膝臀易变形起包 | 高弹锦氨混纺，反复穿洗不易松垮 |
| 遮盖透视 | 深蹲可能微透 | 高密针织，深蹲/下犬式不透 |
| 训练适配 | 倒立/器械易移位 | 垫上瑜伽、流瑜伽、普拉提器械均适配 |

---

## 5. 尺码与合身

- **尺码表**（🔴 待需求方提供真实数据，勿编）：

  | 尺码 | 腰围 (in/cm) | 臀围 (in/cm) | 内缝 (in/cm) |
  |---|---|---|---|
  | S | `[confirm]` | `[confirm]` | `[confirm]` |
  | M | `[confirm]` | `[confirm]` | `[confirm]` |
  | L | `[confirm]` | `[confirm]` | `[confirm]` |
  | XL | `[confirm]` | `[confirm]` | `[confirm]` |

- **合身建议**：`Runs True to Size`；介于两码之间、喜欢更宽松的选大一码。
- **模特参考**：`[confirm: 身高/体重/所穿尺码]`（如放模特图，写真实数据）

---

## 6. 细节工艺（配细节图，4 条）

1. 一片式无前裆缝剪裁 —— 开髋、盘腿、深蹲更自在
2. 高弹加宽腰头 —— 卷腹、前屈、扭转时不卷边
3. 细腻亲肤触感 —— 顺滑贴肤 + 透气排汗
4. 平整缝线工艺 —— 减少与瑜伽垫/器械摩擦

---

## 7. FAQ（≥ 3 条，覆盖尺码 / 面料 / 售后；建议配 FAQPage Schema）

- **Q1: Are these leggings truly squat-proof, even in lighter colors?**
  A: `Yes. High-density interlock weave maintains full opacity under tension...`（性能断言需引证，见第 3 节）
- **Q2: 瑜伽裤是不是越紧越好？**（中文场景，可按需替换为英文）
  A: 不是。过紧会限制腹式呼吸与动作幅度；以「贴身有包裹感、呼吸顺畅、脱下无明显勒痕」为佳。
- **Q3: 退货/换货政策是什么？**
  A: `[confirm: 需填真实退货政策，与第 8 节一致]`

---

## 8. 售后与保障

- 退货政策：`[confirm: 天数与条件]`
- 联系：`sale@fitfeverwear.com` ｜ `+1 504-315-5113` ｜ Moorpark, CA
- 服务承诺：Free Shipping / Money Guarantee / Online Support / Free In Store Returns（以后台实际为准）

---

## 9. CTA（购买向）

- `Add to Cart` / `Shop the Matching Set`
- 套装优惠：`[confirm: 是否有 bundle 折扣]`（素材里提到 15%，需确认）

---

## 10. 内部备注（不发布）

- 目标关键词：`[confirm]`
- 内链目标（分类页 / 相关文）：`[confirm]`
- 发布前核查：`python scripts/06_review_checklist.py --file <本文件> --channel product --keyword "<主词>"`

---

## 附：素材对照

| 素材 | 内容 | 用途 |
|---|---|---|
| `data/pdp-source/sculptback-crisscross-bra-and-leggings.txt` | SculptBack™ 文胸 + CloudSkin™ 瑜伽裤英文 PDP（Meta/H1/卖点/面料/FAQ Q1） | 第 1–5 节主素材 |
| `data/pdp-source/hiit-fabric-guide-and-yoga-template.txt` | HIIT 面料指南（含 IJSPP / Portsmouth 引证）+ 瑜伽 PDP 中文模板 | 引证来源、第 3/4 节 |
