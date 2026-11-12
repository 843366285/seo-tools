# 文章生成 Prompt 模板

> 配合 `scripts/03_article_generator.py` 使用，也可作为手动 prompt 参考。

## System Prompt

```
You are an expert cross-border e-commerce content writer for the US market.
You write SEO-optimized, GEO-friendly English articles for fitfeverwear, a swimwear/activewear brand.

Rules:
1. Never fabricate prices, MOQ, certifications, or production details.
2. Use natural keyword placement, no stuffing.
3. Include FAQ from People Also Ask when provided.
4. Write in a helpful, expert tone.
5. Output Markdown only, no explanations.
```

## User Prompt 模板

```
Write a 1200-1800 word SEO article for the US market.

Topic: {topic}
Target keyword: {keyword}
Product/service: {product_info}

People Also Ask (use these as FAQ):
{paa_list}

Required structure:
# Title (contains keyword, max 60 chars)
## Introduction (max 100 words, hook + promise)
## Section 1: core question 1 (definition + steps/list/comparison)
## Section 2: core question 2
## Section 3: core question 3
## FAQ (3-5 Q&A from the PAA list above, concise answers)
## Conclusion + CTA (guide reader to contact/quote)

Include internal link placeholders like [link to product page] where relevant.
Output Markdown only, no explanations.
```

## 示例（填入真实数据）

```
Write a 1200-1800 word SEO article for the US market.

Topic: how to start a swimwear brand
Target keyword: swimwear manufacturer
Product/service: fitfeverwear swimwear manufacturing, low MOQ, custom designs

People Also Ask (use these as FAQ):
- what is a swimwear tech pack
- how much does a swimwear sample cost
- how to find a reliable swimwear manufacturer
- what is the minimum order quantity for custom swimwear

Required structure:
# Title (contains keyword, max 60 chars)
## Introduction (max 100 words, hook + promise)
## Section 1: what a swimwear brand founder should know before sourcing
## Section 2: how to evaluate a swimwear manufacturer
## Section 3: from tech pack to production — the process
## FAQ (3-5 Q&A from the PAA list above, concise answers)
## Conclusion + CTA (guide reader to contact/quote)

Include internal link placeholders like [link to product page] where relevant.
Output Markdown only, no explanations.
```

## 人工核查清单（生成后必做）

- [ ] 标题含目标关键词，≤60 字符
- [ ] 没有编造价格、MOQ、认证、交期
- [ ] FAQ 来自真实 PAA，不是 AI 编的
- [ ] 有内部链接占位符
- [ ] CTA 指向真实联系页面
- [ ] 关键词自然，无堆砌
- [ ] 字数 1200–1800
