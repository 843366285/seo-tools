"""⑩ WooCommerce 产品审计：批量核查产品数据硬伤（P0-5 / P0-7 / P0-8）。

对应《fitfeverwear 改进与工具链结合方案》6.1：几十个产品手查不现实，
用 WC REST API 批量拉下来做确定性检查。

检查项（core.wc_audit_product）：
  fail  slug 含中文 / 描述含 Lorem ipsum 或 [link to / [confirm: 占位 / 主图是加载占位图
  warn  slug 疑似随机串 / 描述过短 / 无主图 / 主图缺 alt / 颜色·尺码属性未拆分 /
        品牌属性非 fitfever / 重复 slug

前置：config.json 里填 wc_consumer_key / wc_consumer_secret
      （WooCommerce → 设置 → 高级 → REST API → 添加密钥）。

用法：
  python scripts/10_wc_product_audit.py
  python scripts/10_wc_product_audit.py --status publish --limit 50
  python scripts/10_wc_product_audit.py --brand fitfever,fitfeverwear --json
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import core  # noqa: E402


def load_cfg():
    try:
        return json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    except Exception as e:
        print(f"读取 config.json 失败: {e}", file=sys.stderr)
        sys.exit(2)


def main():
    p = argparse.ArgumentParser(description="WooCommerce 产品审计（P0-5/7/8）")
    p.add_argument("--status", default="any",
                   choices=["any", "publish", "draft", "pending", "private"],
                   help="按状态筛选（默认 any，连草稿一起查）")
    p.add_argument("--limit", type=int, default=0, help="只查前 N 个（0 = 全部）")
    p.add_argument("--brand", default="",
                   help="允许的品牌值，逗号分隔（用于识别 Aldo/Coach 这类 demo 残留）")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    args = p.parse_args()

    cfg = load_cfg()
    brand_allow = [b.strip() for b in args.brand.split(",") if b.strip()]
    proxies = core.proxy_from_config(cfg)

    try:
        products = core.wc_list_products(cfg, proxies=proxies, status=args.status)
    except core.WCCredentialError as e:
        # 与 07_tech_check 一致：自有站点优先直连；代理没启动时回落重试。
        if proxies and "请求失败" in str(e):
            try:
                products = core.wc_list_products(cfg, proxies=None, status=args.status)
                print("代理不可用，已回落直连", file=sys.stderr)
            except core.WCCredentialError as e2:
                print(f"无法拉取产品（直连亦失败）：{e2}", file=sys.stderr)
                sys.exit(2)
        else:
            print(f"无法拉取产品：{e}", file=sys.stderr)
            sys.exit(2)

    if args.limit:
        products = products[:args.limit]

    result = core.wc_audit_products(products, brand_allow=brand_allow or None)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"共 {result['summary']['total']} 个产品，"
              f"有问题 {result['summary']['with_issues']} 个"
              f"（fail {result['summary']['fail']} / warn {result['summary']['warn']}）\n")
        print("{:<6} {:<46} {:<28} {:<9} {}".format(
            "ID", "名称", "slug", "状态", "问题"))
        for r in result["products"]:
            mark = " ".join(f"[{i['level']}]{i['item']}" for i in r["issues"])
            print("{:<6} {:<46} {:<28} {:<9} {}".format(
                str(r["id"]), (r["name"] or "")[:44], (r["slug"] or "")[:26],
                r["status"] or "", mark[:110]))

        if result["duplicates"]:
            print("\n重复 slug：")
            for d in result["duplicates"]:
                print(f"  - /product/{d['slug']}/  出现在 id {d['ids']}")

        bad = [r for r in result["products"] if r["issues"]]
        if bad:
            print("\n明细：")
            for r in bad:
                print(f"\n== #{r['id']} {r['name']} ==")
                for i in r["issues"]:
                    print(f"  [{i['level']}] {i['item']}: {i['detail']}")

    sys.exit(1 if result["summary"]["fail"] else 0)


if __name__ == "__main__":
    main()
