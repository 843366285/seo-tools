#!/usr/bin/env python3
"""③ AI 文章生成器
按标准模板，调用 OpenAI 兼容 API 生成英文文章。
模型服务商由 config.json 的 ai_provider 决定（deepseek / u2-flash / spark-x2.6 / custom）。
"""
import argparse
import json
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).parent.parent))
import core  # noqa: E402

SYSTEM_PROMPT = """You are an expert cross-border e-commerce content writer for the US market.
You write SEO-optimized, GEO-friendly English articles for fitfeverwear, a swimwear/activewear brand.

Rules:
1. Never fabricate prices, MOQ, certifications, or production details.
2. Use natural keyword placement, no stuffing.
3. Include FAQ from People Also Ask when provided.
4. Write in a helpful, expert tone.
5. Output Markdown only, no explanations."""


def load_config():
    cfg_path = Path(__file__).parent.parent / "config.json"
    if not cfg_path.exists():
        sys.exit("缺少 config.json，请复制 config.example.json 并填写密钥")
    return json.loads(cfg_path.read_text(encoding="utf-8"))


def generate(topic, keyword, api_key, base_url, model, paa_list=None, product_info=None):
    paa_text = "\n".join(f"- {q}" for q in (paa_list or [])) or "None"
    product_text = product_info or "fitfeverwear swimwear/activewear products"

    user_prompt = f"""Write a 1200-1800 word SEO article for the US market.

Topic: {topic}
Target keyword: {keyword}
Product/service: {product_text}

People Also Ask (use these as FAQ):
{paa_text}

Required structure:
# Title (contains keyword, max 60 chars)
## Introduction (max 100 words, hook + promise)
## Section 1: core question 1 (definition + steps/list/comparison)
## Section 2: core question 2
## Section 3: core question 3
## FAQ (3-5 Q&A from the PAA list above, concise answers)
## Conclusion + CTA (guide reader to contact/quote)

Include internal link placeholders like [link to product page] where relevant.
Output Markdown only, no explanations."""

    resp = requests.post(
        f"{base_url}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.7,
        },
        timeout=120,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def main():
    parser = argparse.ArgumentParser(description="AI 文章生成器")
    parser.add_argument("--topic", required=True, help="文章主题")
    parser.add_argument("--keyword", required=True, help="目标关键词")
    parser.add_argument("--paa", nargs="*", help="People Also Ask 问题列表")
    parser.add_argument("--product-info", default=None, help="产品/服务描述")
    parser.add_argument("--provider", default=None,
                        choices=["deepseek", "u2-flash", "spark-x2.6", "custom"],
                        help="覆盖 config.json 里的 ai_provider")
    parser.add_argument("--output", default="data/article.md")
    args = parser.parse_args()

    cfg = load_config()
    if args.provider:
        cfg["ai_provider"] = args.provider
    ai = core.resolve_ai_config(cfg)
    if not ai["api_key"]:
        sys.exit(f"config.json 缺少 {ai['name']} 的 API Key，请先在「⚙ 配置」页填写")

    article = generate(
        args.topic,
        args.keyword,
        ai["api_key"],
        ai["base_url"],
        ai["model"],
        paa_list=args.paa,
        product_info=args.product_info,
    )
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(article, encoding="utf-8")
    print(f"已生成 → {out}")
    print("-" * 60)
    print(article[:600])


if __name__ == "__main__":
    main()
