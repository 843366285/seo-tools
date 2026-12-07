#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""doctor —— 一键环境自检（新手排障第一站）。

用法：
    python scripts/doctor.py              # 静态检查：环境 / 依赖 / 配置 / 数据
    python scripts/doctor.py --network    # 追加连通实测（WP、GSC 等，免费快速项）
    python scripts/doctor.py --print-missing   # 只输出缺失的依赖包名（空格分隔，供启动器用）

退出码：0=无缺失；1=有缺失或错误。输出末尾固定给一句「下一步该干嘛」。
"""
from __future__ import annotations

import json
import sys
import importlib.util
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
REQ_FILE = BASE_DIR / "requirements.txt"
CONFIG_FILE = BASE_DIR / "config.json"
CONFIG_EXAMPLE = BASE_DIR / "config.example.json"

# 顶层 import 名 ← requirements 里的发行包名
IMPORT_TO_PACKAGE = {
    "pandas": "pandas",
    "openpyxl": "openpyxl",
    "requests": "requests",
    "dotenv": "python-dotenv",
    "googleapiclient": "google-api-python-client",
    "google": "google-auth",
    "flask": "flask",
    "webview": "pywebview",
    "mcp": "mcp",
}

OK, WARN, BAD = "OK ", "WARN", "BAD"


def _line(status: str, name: str, detail: str = "") -> None:
    print(f"[{status}] {name}" + (f" —— {detail}" if detail else ""))


def check_python() -> bool:
    ver = sys.version_info
    good = ver >= (3, 10)
    _line(OK if good else BAD, f"Python {ver.major}.{ver.minor}.{ver.micro}",
          "" if good else "需要 3.10 或以上")
    return good


def missing_packages() -> list[str]:
    """对比 requirements.txt 与当前解释器已装包，返回缺失发行包名。"""
    pkgs = []
    if not REQ_FILE.exists():
        return pkgs
    for raw in REQ_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name = line.split(">")[0].split("<")[0].split("=")[0].split("[")[0].strip()
        # 找它的顶层 import 名
        mod = next((m for m, p in IMPORT_TO_PACKAGE.items() if p == name), None)
        if mod is None:
            # 兜底：尝试常见同名导入
            mod = name.replace("-", "_")
        if importlib.util.find_spec(mod) is None:
            pkgs.append(name)
    return pkgs


def check_deps(auto_install_hint: bool = True) -> list[str]:
    missing = missing_packages()
    if missing:
        _line(BAD, f"依赖缺失 {len(missing)} 个", " ".join(missing))
        if auto_install_hint:
            print(f"       修复：pip install {' '.join(missing)}")
    else:
        _line(OK, "依赖完整", "requirements.txt 全部已装")
    return missing


def check_config() -> dict:
    """配置存在性与各通道关键字段填写情况，返回摘要字典。"""
    summary = {"exists": False, "channels": []}
    if not CONFIG_FILE.exists():
        _line(WARN, "config.json 不存在",
              f"复制模板：copy {CONFIG_EXAMPLE.name} config.json")
        return summary
    summary["exists"] = True
    try:
        cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except Exception as e:
        _line(BAD, "config.json 解析失败", str(e))
        return summary

    def has(*keys):
        return all(str(cfg.get(k) or "").strip() for k in keys)

    serp_ready = bool(str(cfg.get("serp_provider") or "").strip()) and (
        str(cfg.get("serper_api_key") or "").strip()
        or str(cfg.get("serpbase_api_key") or "").strip())
    channels = [
        ("SERP 数据源（①采集必备）",
         serp_ready,
         "最少只需 provider + 任一 Key"),
        ("AI 模型（③⑭）", has("ai_provider"),
         "provider 必填；Key 按所选服务商"),
        ("WordPress（④⑤⑨）", has("wp_url", "wp_user", "wp_app_password"),
         "wp-admin → 个人资料 → 应用程序密码"),
        ("GSC 收录（⑤）", bool(str(cfg.get("gsc_credentials_path") or "").strip()
                            or cfg.get("google_oauth_token_path")),
         "二选一：服务账号 JSON 或 OAuth token"),
        ("WooCommerce 审计（⑩）", has("wc_consumer_key", "wc_consumer_secret"), ""),
        ("PageSpeed（⑦ PSI）", has("psi_api_key"), "可留空：只用本地探针"),
        ("Facebook 发帖（⑧）", has("fb_page_id", "fb_page_token"), "可留空"),
    ]
    for name, ready, hint in channels:
        summary["channels"].append({"name": name, "ready": bool(ready), "hint": hint})
        _line(OK if ready else WARN, name, hint if not ready else "已就绪")
    return summary


def check_data() -> None:
    pu = BASE_DIR / "data" / "published_urls.txt"
    n = 0
    if pu.exists():
        n = sum(1 for l in pu.read_text(encoding="utf-8").splitlines()
                if l.strip() and not l.lstrip().startswith("#"))
    _line(OK if n else WARN, f"已发布 URL 清单（⑤收录检查用）共 {n} 条",
          "发布文章后自动登记" if n else "④发布后自动登记，或手动维护")
    drafts = list((BASE_DIR / "data" / "ai_suggest").glob("*.json")) \
        if (BASE_DIR / "data" / "ai_suggest").exists() else []
    _line(OK, f"AI 建议草稿 {len(drafts)} 份")


def _run_with_timeout(fn, timeout_s: int = 40):
    """在 daemon 线程跑 fn，超时返回 (False, 'TIMEOUT')；异常返回 (False, str)。"""
    import threading
    box = {}
    def _target():
        try:
            box["val"] = fn()
        except Exception as e:
            box["err"] = str(e)
    t = threading.Thread(target=_target, daemon=True)
    t.start()
    t.join(timeout_s)
    if t.is_alive():
        return False, f"超过 {timeout_s}s 未响应"
    if "err" in box:
        return False, box["err"]
    return True, box.get("val")


def check_network() -> None:
    """免费/快速的连通实测，单项失败不影响其它项。"""
    sys.path.insert(0, str(BASE_DIR))
    try:
        import core
        cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8")) if CONFIG_FILE.exists() else {}
        # WordPress 只读探测
        if cfg.get("wp_url") and cfg.get("wp_user") and cfg.get("wp_app_password"):
            ok, val = _run_with_timeout(
                lambda: core.test_wordpress(cfg["wp_url"], cfg["wp_user"],
                                            cfg["wp_app_password"]))
            if not ok:
                _line(WARN, "WordPress REST 连通", f"跳过（{val}）")
            elif isinstance(val, dict):
                good = bool(val.get("ok"))
                _line(OK if good else BAD, "WordPress REST 连通",
                      "" if good else json.dumps(val, ensure_ascii=False)[:160])
            else:
                _line(OK if val else BAD, "WordPress REST 连通", str(val)[:160])
        else:
            _line(WARN, "WordPress REST 连通", "未配置，跳过实测")
        # GSC 属性可达性
        site = str(cfg.get("gsc_site_url") or "").strip()
        cred = str(cfg.get("gsc_credentials_path") or "").strip()
        if site and cred:
            ok, val = _run_with_timeout(lambda: core.test_gsc(site, cred))
            if not ok:
                _line(WARN, "GSC 属性可达", f"超时或失败（{str(val)[:120]}），可稍后单独排查")
            else:
                _line(OK if val else BAD, f"GSC 属性可达 {site}",
                      "" if val else "当前凭据无权访问该属性，见 docs/GSC凭据重建操作指南.docx")
        else:
            _line(WARN, "GSC 属性可达", "未配置 gsc_site_url / gsc_credentials_path，跳过实测")
    except Exception as e:
        _line(BAD, "网络实测模块加载失败", str(e))


def main() -> int:
    args = set(sys.argv[1:])
    if "--print-missing" in args:
        print(" ".join(missing_packages()))
        return 0 if not missing_packages() else 1

    print("=" * 64)
    print("  fitfeverwear-seo-tool 环境自检（doctor）")
    print("=" * 64)
    py_ok = check_python()
    missing = check_deps()
    cfg_summary = check_config()
    check_data()
    if "--network" in args:
        print("-" * 64)
        check_network()

    print("-" * 64)
    blockers = []
    if not py_ok:
        blockers.append("升级 Python 到 3.10+")
    if missing:
        blockers.append(f"安装缺失依赖：pip install {' '.join(missing)}")
    if not cfg_summary["exists"]:
        blockers.append(f"创建 config.json（模板 {CONFIG_EXAMPLE.name}）")
    elif not any(c["ready"] and c["name"].startswith("SERP") for c in cfg_summary["channels"]):
        blockers.append("至少配置 SERP 数据源（provider + 任一 Key）即可开始采集")

    if blockers:
        print("下一步：")
        for b in blockers:
            print(f"  1) {b}")
        print("完成后再跑一次 doctor 确认全绿。")
        return 1
    print("结论：环境就绪。最小可用路径：① 数据采集 → ② 评分 → ③ 生成（需 AI Key）→ ④ 发布。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
