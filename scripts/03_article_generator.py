#!/usr/bin/env python3
"""③ AI 文章生成器
按标准说明书（SKILL.md），调用 OpenAI 兼容 API 生成英文文章。
模型服务商由 config.json 的 ai_provider 决定（deepseek / u2-flash / spark-x2.6 / custom）。

写作原则与文章结构从 templates/fitfeverwear-seo-content-SKILL.md 读取，
不再硬编码——与 Web 面板 ③ 完全同源。
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import core  # noqa: E402
import telemetry  # noqa: E402


def load_config():
    cfg_path = Path(__file__).parent.parent / "config.json"
    if not cfg_path.exists():
        sys.exit("缺少 config.json，请复制 config.example.json 并填写密钥")
    return json.loads(cfg_path.read_text(encoding="utf-8"))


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
    parser.add_argument("--channel", default=core.DEFAULT_CHANNEL,
                        choices=list(core.CHANNEL_SPECS.keys()),
                        help="发布渠道：google 写长文；facebook/reddit/quora 写对应文体")
    args = parser.parse_args()

    core.ensure_license()

    cfg = load_config()
    if args.provider:
        cfg["ai_provider"] = args.provider
    ai = core.resolve_ai_config(cfg)
    if not ai["api_key"]:
        sys.exit(f"config.json 缺少 {ai['name']} 的 API Key，请先在「⚙ 配置」页填写")

    article = core.generate_article(
        args.topic,
        args.keyword,
        ai["api_key"],
        base_url=ai["base_url"],
        model=ai["model"],
        paa_list=args.paa,
        product_info=args.product_info,
        channel=args.channel,
    )
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(article, encoding="utf-8")
    print(f"已生成 → {out}（渠道：{core.CHANNEL_SPECS[args.channel]['name']}）")
    print("-" * 60)
    print(article[:600])
    telemetry.safe_emit("ai.article", 1, {"channel": args.channel})


if __name__ == "__main__":
    main()
