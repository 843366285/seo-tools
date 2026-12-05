#!/usr/bin/env python3
"""P1-② 发布前自动核查清单（对齐 SKILL.md Step 4）

规则版（确定性、免费）逐项检查：
  标题含关键词 / 字数 1200–1800 / 开场真实评论 / 第 2–4 节无产品名 /
  第 5 节引出产品 / 无编造价格·MOQ·认证·交期 / FAQ ≥3 且来自 PAA /
  内部链接占位符 / 结尾 CTA / 关键词密度 ≤3% / 命中场景

加 --ai 时追加 AI 深度事实核查（消耗 AI 额度）。
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import core


def load_config():
    cfg_path = Path(__file__).parent.parent / "config.json"
    if not cfg_path.exists():
        sys.exit("缺少 config.json")
    return json.loads(cfg_path.read_text(encoding="utf-8"))


STATUS_ICON = {"pass": "✅", "warn": "⚠️ ", "fail": "❌", "skip": "—"}


def main():
    parser = argparse.ArgumentParser(description="发布前核查清单")
    parser.add_argument("--file", required=True, help="Markdown 文件路径")
    parser.add_argument("--keyword", default=None, help="目标关键词")
    parser.add_argument("--title", default=None, help="标题（默认取文件首行）")
    parser.add_argument("--paa", default=None,
                        help="PAA 问句列表，每行一个（或 JSON 数组文件路径）")
    parser.add_argument("--ai", action="store_true",
                        help="追加 AI 深度事实核查（需配置 AI API Key）")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出（供程序消费）")
    parser.add_argument("--channel", default=core.DEFAULT_CHANNEL,
                        choices=list(core.CHANNEL_SPECS.keys()) + [core.PRODUCT_CHANNEL],
                        help="按发布渠道选择检查项集（默认 google 博客；product = C 端详情页）")
    args = parser.parse_args()

    md = Path(args.file).read_text(encoding="utf-8")
    title = args.title or md.split("\n")[0].lstrip("# ").strip()

    paa_list = None
    if args.paa:
        p = Path(args.paa)
        if p.exists():
            txt = p.read_text(encoding="utf-8").strip()
            try:
                paa_list = json.loads(txt)
            except ValueError:
                paa_list = [ln.strip() for ln in txt.split("\n") if ln.strip()]
        else:
            paa_list = [ln.strip() for ln in args.paa.split("\n") if ln.strip()]

    result = core.build_checklist(
        md, keyword=args.keyword, title=title, paa_list=paa_list,
        channel=args.channel,
    )

    if args.ai:
        cfg = load_config()
        ai = core.resolve_ai_config(cfg)
        if not ai["api_key"]:
            result["ai_error"] = f"缺少 {ai['name']} API Key，无法执行 AI 核查"
        else:
            try:
                result["ai_claims"] = core.ai_checklist(
                    md, ai["api_key"], ai["base_url"], ai["model"],
                    keyword=args.keyword,
                )
            except Exception as e:
                result["ai_error"] = core.friendly_error(e)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    s = result["summary"]
    print(f"核查清单：{title}（渠道：{result.get('channel_name', args.channel)}）")
    print(f"字数：{result['word_count']}　通过 {s['pass']}　警告 {s['warn']}　"
          f"不通过 {s['fail']}　不适用 {s.get('skip', 0)}")
    print("-" * 60)
    for c in result["checks"]:
        print(f"{STATUS_ICON.get(c['status'], '?')} {c['item']}")
        print(f"    {c['detail']}")

    if result.get("ai_error"):
        print("-" * 60)
        print(f"⚠️  AI 核查未执行：{result['ai_error']}")
    elif result.get("ai_claims") is not None:
        print("-" * 60)
        claims = result["ai_claims"]
        if not claims:
            print("AI 核查：未发现无法验证的事实性声明")
        else:
            print(f"AI 核查：发现 {len(claims)} 条需人工确认的声明")
            for c in claims:
                print(f"  · {c.get('claim', '')}")
                print(f"    原因：{c.get('why', '')}")

    # 退出码：有 fail 时返回 1，便于流水线拦截
    sys.exit(1 if s["fail"] else 0)


if __name__ == "__main__":
    main()
