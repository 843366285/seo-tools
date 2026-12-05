#!/usr/bin/env python3
"""Google 账户 OAuth 授权（站点收录 / 搜索分析 / 未来的 GA4 统一走这个账户）

背景：Google API 不接受「Gmail + 密码」直接认证。工具链默认走服务账号
（gsc_credentials.json）；本脚本把个人 Google 账户通过 OAuth 用户授权接进来，
token 存本地（data/google-oauth-token.json，已被 .gitignore 覆盖），之后
GSC 收录查询 / sitemap / Search Analytics / 请求收录都会优先用这个账户。

首次使用（一次性）：
1. 用该 Google 账户登录 Google Cloud Console（https://console.cloud.google.com）：
   「API 和服务 → 凭据 → 创建凭据 → OAuth 客户端 ID」，应用类型选「桌面应用」，
   下载 JSON 保存为 data/google-oauth-client.json。
   （若 OAuth 同意屏幕未配置：先填应用名称 / 用户支持邮箱，并在「测试」里把
    该账户加为测试用户，否则授权页会提示未验证。）
2. 在「API 和服务 → 库」确认已启用：
   Search Console API / Indexing API / Google Analytics Data API。
3. 运行本脚本 → 浏览器弹出授权页 → 用该账户登录并点「允许」。
4. 验证：.venv/Scripts/python.exe scripts/05_gsc_checker.py --url https://www.fitfeverwear.com/

重新授权 / 换账户：删除 data/google-oauth-token.json 再跑一次本脚本。
查看状态（不发起授权）：加 --check。
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

BASE = Path(__file__).parent.parent
CONFIG_PATH = BASE / "config.json"

# 一次授权覆盖全部 Google 通道；少一个 scope，对应功能会 403
SCOPES = [
    "https://www.googleapis.com/auth/webmasters",          # GSC 完整（含 sitemap 提交）
    "https://www.googleapis.com/auth/indexing",            # 请求编入索引
    "https://www.googleapis.com/auth/analytics.readonly",  # GA4 / UA 报表只读
]

CLIENT_HINT = """缺少 OAuth 客户端文件：{path}

请先用该 Google 账户（{email}）完成一次性配置：
1. 打开 https://console.cloud.google.com/apis/credentials
2. 「创建凭据 → OAuth 客户端 ID」，应用类型选「桌面应用」→ 创建
3. 下载 JSON，保存为 {path}
4. 若提示需要配置 OAuth 同意屏幕：填应用名称 / 用户支持邮箱，
   并在「测试用户」里加入 {email}
5. 再到「API 和服务 → 库」确认已启用：
   Search Console API / Indexing API / Google Analytics Data API
"""


def _load_cfg():
    if not CONFIG_PATH.exists():
        return {}
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _resolve(cfg, arg_value, key, default):
    """命令行参数优先，其次 config，最后默认值；相对路径按项目根解析。"""
    val = arg_value or cfg.get(key) or default
    p = Path(val)
    return p if p.is_absolute() else BASE / p


def main():
    parser = argparse.ArgumentParser(description="Google 账户 OAuth 授权（个人账号通道）")
    parser.add_argument("--client", default=None, help="OAuth 客户端 JSON 路径（默认读 config）")
    parser.add_argument("--output", default=None, help="token 输出路径（默认读 config）")
    parser.add_argument("--check", action="store_true", help="只检查 token 状态，不发起授权")
    args = parser.parse_args()

    cfg = _load_cfg()
    client_path = _resolve(cfg, args.client, "google_oauth_client_path",
                           "data/google-oauth-client.json")
    token_path = _resolve(cfg, args.output, "google_oauth_token_path",
                          "data/google-oauth-token.json")
    email = cfg.get("google_account_email", "")

    if args.check:
        if not token_path.exists():
            print(f"未授权：{token_path} 不存在。去掉 --check 运行即可发起授权。")
            return
        try:
            from google.oauth2.credentials import Credentials
            creds = Credentials.from_authorized_user_file(str(token_path))
        except Exception as e:
            print(f"token 读取失败：{e}")
            return
        usable = bool(creds.refresh_token) and bool(
            set(SCOPES) <= set(creds.scopes or [])
        )
        print(f"token 文件：{token_path}")
        print(f"  scopes: {creds.scopes}")
        print(f"  expiry: {getattr(creds, 'expiry', None)}")
        print(f"  状态：{'可用' if usable else '异常（scopes 不全或已吊销，建议删除后重新授权）'}")
        return

    if not client_path.exists():
        sys.exit(CLIENT_HINT.format(
            path=client_path,
            email=email or "(config 未填 google_account_email)",
        ))

    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file(str(client_path), SCOPES)
    print("即将打开浏览器进行 Google 授权，请使用登记的账户登录并点「允许」……")
    creds = flow.run_local_server(port=0)

    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(creds.to_json(), encoding="utf-8")

    print(f"\n✅ 授权成功，token 已保存：{token_path}")
    print(f"   账户：{email or '(以浏览器授权页为准)'}")
    print("   之后 GSC 收录 / sitemap / Search Analytics / 请求收录将优先使用该账户，")
    print("   服务账号作为回落通道保留。")
    print("\n   验证：")
    print("   .venv/Scripts/python.exe scripts/05_gsc_checker.py --url https://www.fitfeverwear.com/")


if __name__ == "__main__":
    main()
