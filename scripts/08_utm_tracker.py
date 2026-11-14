#!/usr/bin/env python3
"""⑧ 渠道投放台账：UTM 构造 + 投放登记

为什么先做这一步：归因的前提是每条外链都能认出「谁带来的量」。站点目前没有任何
分析代码，装 GA4 是外部动作；但 UTM 这层完全在我们手里——先把链接规范起来，
GA4 一到位就有数据可归，否则历史流量永远分不出渠道。

用法：
  # 生成带 UTM 的链接（只打印，不登记）
  python scripts/08_utm_tracker.py --url https://fitfeverwear.com/blog/x/ \
      --channel facebook-group --campaign fabric-moq

  # 生成并登记进台账
  python scripts/08_utm_tracker.py --url ... --channel reddit \
      --campaign swimwear-moq --topic "How to judge swimwear quality" --record

  # 看台账
  python scripts/08_utm_tracker.py --list
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import core  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description="渠道投放台账（UTM 构造）")
    parser.add_argument("--url", help="目标落地页 URL")
    parser.add_argument("--channel", choices=list(core.PLACEMENT_CHANNELS),
                        help="投放渠道")
    parser.add_argument("--campaign", help="投放批次名，例如 fabric-moq-11（成为 utm_campaign）")
    parser.add_argument("--content", default=None,
                        help="同一批次的不同版本，例如 group-post / first-comment")
    parser.add_argument("--topic", default="", help="内容标题（登记台账用）")
    parser.add_argument("--post-url", default="", help="发布后的帖子地址（可后补）")
    parser.add_argument("--status", default="草稿", choices=core.PLACEMENT_STATUS)
    parser.add_argument("--note", default="", help="备注")
    parser.add_argument("--record", action="store_true", help="把这一行写进 data/placements.xlsx")
    parser.add_argument("--list", action="store_true", help="打印现有台账")
    args = parser.parse_args()

    if args.list:
        rows = core.load_placements()
        if not rows:
            print(f"台账为空（或还没生成）：{core.PLACEMENT_PATH}")
            return
        print(f"{len(rows)} 条投放记录（{core.PLACEMENT_PATH}）\n")
        for i, r in enumerate(rows, start=1):
            print(f"[{i}] {r.get('日期','')} · {r.get('渠道','')} · {r.get('状态','')}"
                  f" · {r.get('内容标题','') or '(无标题)'}")
            print(f"    {r.get('带UTM链接','') or r.get('目标URL','')}")
            if r.get("帖子URL"):
                print(f"    帖子：{r['帖子URL']}")
        return

    if not (args.url and args.channel and args.campaign):
        parser.error("生成链接需要 --url / --channel / --campaign（或改用 --list）")

    try:
        if args.record:
            path, tagged, note = core.add_placement(
                args.topic, args.url, args.channel, args.campaign,
                content=args.content, post_url=args.post_url,
                status=args.status, note=args.note,
            )
        else:
            tagged, note = core.build_utm_url(args.url, args.channel, args.campaign,
                                             args.content)
            path = None
    except ValueError as e:
        sys.exit(f"✗ {e}")

    print(f"渠道：{core.PLACEMENT_CHANNELS[args.channel]['name']}")
    print(f"链接：{tagged}")
    if note:
        print(f"说明：{note}")
    if path:
        print(f"已登记 → {path}")


if __name__ == "__main__":
    main()
