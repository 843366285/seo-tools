#!/usr/bin/env python3
"""P1-④ 网站技术检查（PSI / CWV / Schema / 死链）

对指定 URL 检查：
  - PageSpeed Insights 四个分类分数（需 psi_api_key）
  - Core Web Vitals 五项指标与评级
  - 页面内 JSON-LD 结构化数据提取与类型统计
  - 页面内链接 404 检查（默认最多 20 条）

没有 psi_api_key 时跳过 PSI，其余照做。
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


def main():
    parser = argparse.ArgumentParser(description="网站技术检查")
    parser.add_argument("--url", required=True, help="要检查的 URL")
    parser.add_argument("--strategy", default="mobile", choices=["mobile", "desktop"])
    parser.add_argument("--no-links", action="store_true", help="跳过死链检查")
    parser.add_argument("--max-links", type=int, default=20)
    parser.add_argument("--json", action="store_true", help="以 JSON 输出")
    args = parser.parse_args()

    cfg = load_config()
    psi_key = cfg.get("psi_api_key") or ""

    try:
        result = core.tech_check(
            args.url,
            psi_api_key=psi_key or None,
            proxies=core.proxy_from_config(cfg),
            strategy=args.strategy,
            check_links=not args.no_links,
            max_links=args.max_links,
        )
    except Exception as e:
        sys.exit(core.friendly_error(e))

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    print(f"技术检查：{result['url']}")
    print("=" * 60)

    if result.get("errors"):
        for err in result["errors"]:
            print(f"⚠️  {err}")

    psi = result.get("psi")
    if psi:
        scores = psi.get("scores") or {}
        print("PageSpeed Insights")
        for cat, label in core.PSI_CATEGORY_LABELS.items():
            v = scores.get(cat)
            if v is not None:
                print(f"  {label:<8} {v:>5.0f}")
        print(f"  策略：{'移动端' if args.strategy == 'mobile' else '桌面端'}")
    else:
        print("PageSpeed Insights：未执行（缺少 psi_api_key 或请求失败）")

    cwv = result.get("cwv")
    if cwv:
        print("-" * 60)
        print("Core Web Vitals")
        for key, m in cwv.items():
            rating = m.get("rating", "")
            icon = {"good": "✅", "needs-improvement": "⚠️ ", "poor": "❌"}.get(rating, "•")
            val = m.get("value")
            unit = m.get("unit", "ms")
            print(f"  {icon} {key:<6} {val:>8} {unit}　{rating}")

    schema = result.get("schema")
    if schema is not None:
        print("-" * 60)
        print("结构化数据（JSON-LD）")
        print(f"  共 {schema.get('count', 0)} 个对象：{', '.join(schema.get('types', [])) or '无'}")
        if schema.get("parse_errors"):
            print(f"  ⚠️  解析失败 {schema['parse_errors']} 处")

    links = result.get("broken_links") or []
    print("-" * 60)
    print(f"死链检查：{len(links)} 条失效")
    for lk in links:
        print(f"  ❌ {lk.get('url')} → {lk.get('status')}")


if __name__ == "__main__":
    main()
