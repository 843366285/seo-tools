#!/usr/bin/env python3
"""⑨ Facebook 主页发帖（F3：先做干跑，凭据到位后一条命令真发）

背景与限制（务必先读）：
- Meta 的 Graph API **只能发到 Page，不能发到 Group**（Groups API 已于 2024-04 关闭，
  第三方应用不能再读写群组内容）。群组帖仍然只能人工粘贴——那也仍是价值最高的渠道。
- 需要 config.json 里的 `fb_page_id` 与 `fb_page_token`（Page Access Token，60 天过期）。
- 默认永远是干跑：不加 `--publish` 不会碰网络。干跑会跑 ⑥ 同一套核查清单，
  任一「不通过」或存在 `[confirm: ...]` 占位就拒绝发布。

用法：
  python scripts/09_fb_publish.py --file data/article.md --keyword "swimwear manufacturer"
  python scripts/09_fb_publish.py --file data/article.md --keyword ... --publish
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import core  # noqa: E402

GRAPH = "https://graph.facebook.com/v21.0"


def load_config():
    cfg_path = Path(__file__).parent.parent / "config.json"
    if not cfg_path.exists():
        return {}
    return json.loads(cfg_path.read_text(encoding="utf-8"))


def print_verdict(v):
    icon = {"pass": "✅", "warn": "⚠️ ", "fail": "❌", "skip": "—"}
    print(f"渠道：{v['channel_name']} · {v['word_count']} 词 · "
          f"通过 {v['summary']['pass']} 警告 {v['summary']['warn']} "
          f"不通过 {v['summary']['fail']} 不适用 {v['summary']['skip']}")
    for c in v["checks"]:
        if c["status"] in ("fail", "warn"):
            print(f"  {icon[c['status']]} {c['item']} — {c['detail']}")


def main():
    parser = argparse.ArgumentParser(description="Facebook 主页发帖（默认干跑）")
    parser.add_argument("--file", required=True, help="帖子正文（Markdown/纯文本）")
    parser.add_argument("--keyword", default=None, help="目标关键词（用于关键词密度检查）")
    parser.add_argument("--channel", default="facebook-page",
                        choices=list(core.PLACEMENT_CHANNELS),
                        help="受众判定用哪个渠道标准（默认 facebook-page）")
    parser.add_argument("--publish", action="store_true",
                        help="真的发出去（不加则只干跑）")
    args = parser.parse_args()

    md_path = Path(args.file)
    if not md_path.exists():
        sys.exit(f"✗ 找不到文件：{md_path}")
    text = md_path.read_text(encoding="utf-8")

    verdict = core.publish_verdict(text, channel=core.PLACEMENT_CHANNELS[args.channel]["channel"],
                                   keyword=args.keyword)
    print_verdict(verdict)
    if not verdict["ready"]:
        print("\n✗ 不可发布：")
        for b in verdict["blockers"]:
            print(f"  - {b}")
        print("\n群组/主页帖里带这些内容发出去等于自曝短板，先改稿。")
        sys.exit(1)
    print("\n✓ 干跑通过（确定性错误 0 项）")

    if not args.publish:
        print("未加 --publish，未发送任何请求。")
        return

    cfg = load_config()
    page_id = str(cfg.get("fb_page_id") or "").strip()
    token = str(cfg.get("fb_page_token") or "").strip()
    if not (page_id and token):
        sys.exit("✗ 缺少 fb_page_id / fb_page_token，无法发布。\n"
                 "  取法：Meta for Developers 创建 App → 绑定 Page → 生成 Page Access Token\n"
                 "  （需 pages_manage_posts 权限；token 60 天过期，到期需重新生成）")
    if core.PENDING_RE.search(text):
        sys.exit("✗ 正文里还有 [confirm: ...] 占位，拒绝发布")

    proxies = core.proxy_from_config(cfg)
    resp = core.requests.post(
        f"{GRAPH}/{page_id}/feed",
        data={"message": text, "access_token": token},
        proxies=proxies, timeout=60,
    )
    try:
        body = resp.json()
    except Exception:
        body = {"raw": resp.text[:300]}
    if resp.status_code == 200 and "error" not in body:
        post_id = body.get("id")
        print(f"✓ 已发布（post id：{post_id}）")
        if post_id:
            print(f"  https://www.facebook.com/{post_id}")
        # 台账留痕：帖子URL 后补，先记一条
        try:
            core.add_placement(
                md_path.stem, "", "facebook-page",
                time.strftime("fb-page-%Y%m%d"),
                note="由 09_fb_publish 发布", status="已发",
                post_url=f"https://www.facebook.com/{post_id}" if post_id else "",
            )
        except Exception as e:  # 台账失败不该掩盖发布成功
            print(f"  （台账未写入：{e}）")
        return
    print(f"✗ 发布失败 HTTP {resp.status_code}")
    print(f"  {json.dumps(body, ensure_ascii=False)[:500]}")
    print("  常见原因：token 过期 / 缺 pages_manage_posts / Page 不属于该 App")
    sys.exit(1)


if __name__ == "__main__":
    main()
