#!/usr/bin/env python3
"""AI-SEO工具（试运行） - Flask 后端
提供 Web UI + REST API，供桌面应用（pywebview）和浏览器调用。
"""
import json
import socket
import sys
import time
from pathlib import Path

import requests
from flask import Flask, jsonify, render_template, request, send_from_directory

# 确保能 import 同目录的 core.py
sys.path.insert(0, str(Path(__file__).parent))
import core  # noqa: E402
import updater  # noqa: E402

BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
CONFIG_PATH = BASE_DIR / "config.json"
CONFIG_EXAMPLE = BASE_DIR / "config.example.json"

# WorkBuddy 等外部工具存放的模型配置，可作为 API Key 来源
WORKBUDDY_MODELS = Path.home() / ".workbuddy" / "models.json"

# models.json 的条目 id → config.json 字段。这里只用 models.json 取 API Key，
# 条目标签本身不重要：deepseek 两条记录共用同一把 Key，任取一条即可。
MODELS_JSON_KEY_MAP = {
    "u2-flash": "u2_flash_api_key",
    "spark-x2.6": "spark_x26_api_key",
    "deepseek-v4-flash": "deepseek_api_key",
}

DATA_DIR.mkdir(exist_ok=True)

app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "web" / "templates"),
    static_folder=str(BASE_DIR / "web" / "static"),
)


# ---------- 配置 ----------

def _seed_keys_from_models_json(cfg):
    """从 ~/.workbuddy/models.json 补全 config.json 里为空的 AI Key。

    仅在首次生成 config.json 时调用，之后一律以 config.json 为准，
    避免用户手动清空某个 Key 后又被自动写回。
    """
    if not WORKBUDDY_MODELS.exists():
        return cfg
    try:
        items = json.loads(WORKBUDDY_MODELS.read_text(encoding="utf-8"))
    except Exception:
        return cfg
    if not isinstance(items, list):
        return cfg
    by_id = {}
    for it in items:
        if isinstance(it, dict) and it.get("id") and it.get("apiKey"):
            by_id.setdefault(it["id"], it["apiKey"])
    filled = []
    for mid, field in MODELS_JSON_KEY_MAP.items():
        if not cfg.get(field) and by_id.get(mid):
            cfg[field] = by_id[mid]
            filled.append(mid)
    if filled:
        print(f"[配置] 已从 {WORKBUDDY_MODELS} 自动补全: {', '.join(filled)}")
    return cfg


def load_config():
    """读取配置；若不存在则从示例复制一份，并从 models.json 补全 AI Key"""
    first_run = not CONFIG_PATH.exists()
    if first_run and CONFIG_EXAMPLE.exists():
        cfg = json.loads(CONFIG_EXAMPLE.read_text(encoding="utf-8"))
    elif CONFIG_PATH.exists():
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    else:
        cfg = {}
    if first_run and cfg:
        cfg = _seed_keys_from_models_json(cfg)
        save_config(cfg)
    return cfg


def save_config(cfg):
    CONFIG_PATH.write_text(
        json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8"
    )


# 允许通过 /api/config 写入的字段白名单
CONFIG_KEYS = [
    "serp_provider",
    "serper_api_key",
    "serpbase_api_key",
    "ai_provider",
    "deepseek_api_key",
    "u2_flash_api_key",
    "spark_x26_api_key",
    "deepseek_base_url",
    "deepseek_model",
    "wp_url",
    "wp_user",
    "wp_app_password",
    "gsc_site_url",
    "gsc_credentials_path",
    "psi_api_key",
    "proxy",
]

SECRET_KEYS = (
    "serper_api_key",
    "serpbase_api_key",
    "deepseek_api_key",
    "u2_flash_api_key",
    "spark_x26_api_key",
    "wp_app_password",
    "psi_api_key",
)


def mask(secret):
    """脱敏显示"""
    if not secret:
        return ""
    s = str(secret)
    if len(s) <= 8:
        return "****"
    return s[:4] + "****" + s[-4:]


@app.route("/")
def index():
    # v= 当前版本号：让静态资源带版本戳，热更新后浏览器/webview 不会继续用缓存的旧 JS
    return render_template("index.html", v=updater.local_version().get("short") or "")


@app.route("/api/config", methods=["GET"])
def get_config():
    cfg = load_config()
    masked = dict(cfg)
    for k in SECRET_KEYS:
        masked[k] = mask(masked.get(k))
    # 当前版本号（用于界面展示与更新提示）
    masked["version"] = updater.local_version()
    # 下发给前端用于自动填充 Base URL / Model
    masked["providers"] = core.PROVIDERS
    masked["serp_providers"] = core.SERP_PROVIDERS
    masked["serp_provider"] = core.resolve_serp_config(cfg)["provider"]
    masked["provider_models"] = core.PROVIDER_MODELS
    masked["legacy_model_aliases"] = core.LEGACY_MODEL_ALIASES
    masked["ai_provider"] = cfg.get("ai_provider") or core.DEFAULT_PROVIDER
    masked["ai_resolved"] = {
        k: v for k, v in core.resolve_ai_config(cfg).items() if k != "api_key"
    }
    return jsonify(masked)


@app.route("/api/config", methods=["POST"])
def update_config():
    cfg = load_config()
    data = request.get_json(force=True)
    for k in CONFIG_KEYS:
        if k not in data:
            continue
        v = data[k]
        # 脱敏值原样回传表示未修改，跳过
        if k in cfg and v and "****" in str(v):
            continue
        cfg[k] = v if v else ""
    # 数据源只接受已知值，非法值回落到默认
    if cfg.get("serp_provider") not in core.SERP_PROVIDERS:
        cfg["serp_provider"] = core.DEFAULT_SERP_PROVIDER
    # 未显式填写时，按所选服务商补齐默认接口地址与模型名
    preset = core.PROVIDERS.get(cfg.get("ai_provider") or core.DEFAULT_PROVIDER) or {}
    if preset:
        cfg.setdefault("deepseek_base_url", preset["base_url"])
        cfg.setdefault("deepseek_model", preset["model"])
    save_config(cfg)
    return jsonify({"ok": True})


# ---------- 标准说明书 ----------

@app.route("/api/skill", methods=["GET"])
def skill():
    """返回 SKILL.md 内容与加载状态，供 ③ 面板确认「标准已接上」"""
    try:
        content = core.SKILL_PATH.read_text(encoding="utf-8")
    except OSError:
        return jsonify({
            "ok": False,
            "loaded": False,
            "path": "templates/fitfeverwear-seo-content-SKILL.md",
            "version": "",
            "content": "",
            "error": f"读不到标准文件：{core.SKILL_PATH}",
        })
    _, structure = core.load_skill_prompts()
    return jsonify({
        "ok": True,
        "loaded": bool(structure),
        "path": "templates/fitfeverwear-seo-content-SKILL.md",
        "version": core.skill_version(content),
        "content": content,
    })


# ---------- AI 连通性测试 ----------

@app.route("/api/test-ai", methods=["POST"])
def test_ai():
    """用当前表单（或已保存）的参数发一次最小请求，验证连通性"""
    cfg = load_config()
    data = request.get_json(force=True)

    provider = data.get("provider") or cfg.get("ai_provider") or core.DEFAULT_PROVIDER
    preset = core.PROVIDERS.get(provider) or core.PROVIDERS[core.DEFAULT_PROVIDER]

    api_key = (data.get("api_key") or "").strip()
    if "****" in api_key:
        api_key = ""
    if not api_key:
        api_key = cfg.get(preset["key"]) or cfg.get("deepseek_api_key") or ""

    base_url = (data.get("base_url") or "").strip() or cfg.get("deepseek_base_url") or preset["base_url"]
    model = (data.get("model") or "").strip() or cfg.get("deepseek_model") or preset["model"]

    if not api_key:
        return jsonify({"ok": False, "error": "缺少 API Key，请先填写或从 models.json 导入"}), 400
    if not base_url:
        return jsonify({"ok": False, "error": "缺少 Base URL"}), 400

    try:
        resp = requests.post(
            f"{base_url}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model": model,
                "messages": [{"role": "user", "content": "Hello, reply with one word."}],
            },
            timeout=30,
        )
        try:
            body = resp.json()
        except Exception:
            body = {}
        if resp.status_code != 200:
            msg = (body.get("error") or {}).get("message") if isinstance(body.get("error"), dict) else None
            msg = msg or body.get("error") or body.get("message") or resp.text[:300]
            return jsonify({"ok": False, "status": resp.status_code,
                            "error": f"HTTP {resp.status_code}: {msg}"}), 400
        choices = body.get("choices") or []
        reply = ""
        if choices:
            reply = ((choices[0].get("message") or {}).get("content") or "").strip()
        return jsonify({"ok": True, "provider": provider, "name": preset["name"],
                        "base_url": base_url, "model": model, "reply": reply})
    except requests.RequestException as e:
        return jsonify({"ok": False, "error": f"连接失败: {e}"}), 400


# ---------- 配置项连通性测试（SERP / WordPress / GSC / PSI） ----------

@app.route("/api/test-config", methods=["POST"])
def test_config():
    """验证某项配置是否可用。target: serp | wordpress | gsc | psi

    优先用当前表单传入的值，缺失或脱敏（含 ****）时回落到已保存配置，
    与 /api/test-ai 的行为保持一致。
    """
    cfg = load_config()
    data = request.get_json(force=True)
    target = (data.get("target") or "").lower()

    if target == "serp":
        provider = (data.get("provider") or core.resolve_serp_config(cfg)["provider"]).lower()
        key_field = "serpbase_api_key" if provider == "serpbase" else "serper_api_key"
        api_key = (data.get("api_key") or "").strip()
        if "****" in api_key:
            api_key = ""
        if not api_key:
            api_key = cfg.get(key_field) or ""
        result = core.test_serp(provider, api_key)
    elif target == "wordpress":
        wp_url = (data.get("wp_url") or cfg.get("wp_url") or "").strip()
        wp_user = (data.get("wp_user") or cfg.get("wp_user") or "").strip()
        wp_pwd = (data.get("wp_app_password") or "").strip()
        if "****" in wp_pwd:
            wp_pwd = ""
        if not wp_pwd:
            wp_pwd = cfg.get("wp_app_password") or ""
        result = core.test_wordpress(wp_url, wp_user, wp_pwd)
    elif target == "gsc":
        site_url = (data.get("gsc_site_url") or cfg.get("gsc_site_url") or "").strip()
        cred_path = (
            data.get("gsc_credentials_path")
            or cfg.get("gsc_credentials_path")
            or "gsc_credentials.json"
        ).strip()
        result = core.test_gsc(site_url, cred_path, core.proxy_from_config(cfg))
    elif target == "psi":
        api_key = (data.get("api_key") or "").strip()
        if "****" in api_key:
            api_key = ""
        if not api_key:
            api_key = cfg.get("psi_api_key") or ""
        result = core.test_psi(api_key, proxies=core.proxy_from_config(cfg))
    else:
        return jsonify({"ok": False, "error": "未知的配置项"}), 400

    return jsonify(result), (200 if result.get("ok") else 400)


# ---------- 在线更新 ----------

@app.route("/api/health", methods=["GET"])
def health():
    """轻量探针：返回当前运行中的版本号，供更新后轮询确认新代码已生效"""
    return jsonify({"ok": True, "version": updater.local_version()})


@app.route("/api/update", methods=["GET"])
def update_check():
    """检查远端是否有新版本（只读，不改动本地文件）"""
    return jsonify(updater.check_update())


@app.route("/api/update", methods=["POST"])
def update_apply():
    """拉取远端最新代码，成功后由新进程接管并热重启"""
    result = updater.apply_update()
    if not result.get("ok"):
        return jsonify(result), 400
    updater.restart(delay=3)
    return jsonify(result)


# ---------- ① 数据采集 ----------

@app.route("/api/collect", methods=["POST"])
def collect():
    """① 数据采集。

    输入二选一：
      - seed + mode (+competitor) + channels：自动展开成检索式（dorks）
      - queries：自定义检索式，每行一条（优先于 seed）
    channels 可选 google / facebook / reddit / quora；不传时与旧版一致。
    dry_run=true 时只返回展开后的检索式，不调用搜索接口。
    """
    cfg = load_config()
    data = request.get_json(force=True)
    mode = data.get("mode", "plain")
    competitor = (data.get("competitor") or "").strip()
    queries = [q.strip() for q in data.get("queries", "").split("\n") if q.strip()]

    channels = data.get("channels")
    if isinstance(channels, str):
        channels = [c.strip() for c in channels.split(",") if c.strip()]
    if not channels:
        channels = None

    if not queries and data.get("seed"):
        queries = core.build_dork_queries(
            data["seed"], mode=mode, competitor=competitor, channels=channels
        )
    if not queries:
        return jsonify({"error": "请输入种子关键词或自定义检索式"}), 400

    expanded = [
        {"query": q, "channel": core.describe_query(q), "platform": core.describe_platform(q)}
        for q in queries
    ]

    if data.get("dry_run"):
        return jsonify({
            "ok": True,
            "dry_run": True,
            "queries": len(queries),
            "cost": len(queries),
            "expanded": expanded,
        })

    serp = core.resolve_serp_config(cfg)
    if not serp["api_key"]:
        return jsonify({
            "error": f"请先在「配置」页填写 {serp['name']} API Key",
            "need_key": True,
            "provider": serp["provider"],
        }), 400
    try:
        df = core.serp_collect(
            queries, serp["api_key"],
            gl=data.get("gl", "us"), hl=data.get("hl", "en"),
            provider=serp["provider"],
        )
        out = DATA_DIR / "serp_raw.xlsx"
        df.to_excel(out, index=False)
        return jsonify({
            "ok": True,
            "rows": len(df),
            "queries": len(queries),
            "file": out.name,
            "expanded": expanded,
            "preview": df.head(20).to_dict("records"),
        })
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


# ---------- ② 选题评分 ----------

@app.route("/api/scoring", methods=["POST"])
def scoring():
    data = request.get_json(force=True)
    input_path = data.get("input") or str(DATA_DIR / "serp_raw.xlsx")
    if not Path(input_path).exists():
        return jsonify({"error": f"找不到文件: {input_path}"}), 400
    try:
        out = core.score_topics(input_path, str(DATA_DIR / "topics_scored.xlsx"))
        return jsonify({"ok": True, "file": out.name})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


# ---------- ③ 文章生成 ----------

@app.route("/api/generate", methods=["POST"])
def generate():
    cfg = load_config()
    data = request.get_json(force=True)
    ai = core.resolve_ai_config(cfg)
    if not ai["api_key"]:
        return jsonify({"error": f"请先在「配置」页填写 {ai['name']} API Key"}), 400
    try:
        md = core.generate_article(
            topic=data.get("topic", ""),
            keyword=data.get("keyword", ""),
            api_key=ai["api_key"],
            base_url=ai["base_url"],
            model=ai["model"],
            paa_list=data.get("paa_list", []),
            product_info=data.get("product_info"),
            channel=data.get("channel") or core.DEFAULT_CHANNEL,
        )
        out = DATA_DIR / "article_draft.md"
        out.write_text(md, encoding="utf-8")
        return jsonify({
            "ok": True,
            "markdown": md,
            "file": out.name,
            "channel": data.get("channel") or core.DEFAULT_CHANNEL,
        })
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


# ---------- ④ 发布 ----------

@app.route("/api/publish", methods=["POST"])
def publish():
    cfg = load_config()
    data = request.get_json(force=True)
    if not cfg.get("wp_url") or not cfg.get("wp_user") or not cfg.get("wp_app_password"):
        return jsonify({"error": "请先在「配置」页填写 WordPress 信息"}), 400
    # 有 URL 时自动生成 JSON-LD（前端也可单独传入 jsonld_scripts）
    jsonld_scripts = data.get("jsonld_scripts") or None
    if not jsonld_scripts and data.get("url"):
        try:
            built = core.build_jsonld(
                data.get("title", ""), data.get("content_md", ""), data["url"],
                site_url=cfg.get("wp_url"),
            )
            jsonld_scripts = built.get("scripts") or None
        except Exception:
            jsonld_scripts = None
    try:
        result = core.publish_article(
            title=data.get("title", ""),
            content_md=data.get("content_md", ""),
            wp_url=cfg.get("wp_url", ""),
            wp_user=cfg.get("wp_user", ""),
            wp_app_password=cfg.get("wp_app_password", ""),
            status=data.get("status", "draft"),
            jsonld_scripts=jsonld_scripts,
        )
        return jsonify({"ok": True, "id": result.get("id"), "link": result.get("link"),
                        "jsonld": bool(jsonld_scripts)})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


# ---------- ⑤ 收录检查 ----------

@app.route("/api/check-index", methods=["POST"])
def check_index():
    cfg = load_config()
    data = request.get_json(force=True)
    try:
        result = core.check_index(
            url=data.get("url", ""),
            site_url=cfg.get("gsc_site_url", ""),
            credentials_path=str(BASE_DIR / cfg.get("gsc_credentials_path", "gsc_credentials.json")),
            proxies=core.proxy_from_config(cfg),
        )
        return jsonify({"ok": True, "result": result})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


# ---------- ⑤+ 站点地图（sitemap） ----------

def _gsc_paths(cfg):
    """返回 (site_url, credentials_path, proxies) 三元组，供 GSC 相关路由复用。"""
    return (
        cfg.get("gsc_site_url", ""),
        str(BASE_DIR / cfg.get("gsc_credentials_path", "gsc_credentials.json")),
        core.proxy_from_config(cfg),
    )


@app.route("/api/sitemaps", methods=["GET"])
def list_sitemaps():
    """列出 GSC 已提交的 sitemap。"""
    cfg = load_config()
    site_url, cred_path, proxies = _gsc_paths(cfg)
    try:
        items = core.list_sitemaps(site_url, cred_path, proxies)
        return jsonify({"ok": True, "count": len(items), "sitemaps": items})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


@app.route("/api/sitemaps/discover", methods=["GET"])
def discover_sitemaps():
    """探测 WordPress 站点可用的 sitemap 地址。"""
    cfg = load_config()
    try:
        found = core.discover_sitemaps(cfg.get("wp_url", ""), core.proxy_from_config(cfg))
        return jsonify({"ok": True, "sitemap": found})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


@app.route("/api/sitemaps/submit", methods=["POST"])
def submit_sitemap():
    """提交 sitemap 到 GSC。feedpath 缺省时自动探测站点 sitemap。"""
    cfg = load_config()
    data = request.get_json(force=True)
    feedpath = (data.get("feedpath") or "").strip()
    if not feedpath:
        feedpath = core.discover_sitemaps(cfg.get("wp_url", ""), core.proxy_from_config(cfg))
    if not feedpath:
        return jsonify({"error": "未提供 sitemap 地址，且自动探测失败（站点无 /sitemap.xml 等）"}), 400
    site_url, cred_path, proxies = _gsc_paths(cfg)
    try:
        core.submit_sitemap(feedpath, site_url, cred_path, proxies)
        return jsonify({"ok": True, "feedpath": feedpath})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


# ---------- ⑤+ 效果数据（Search Analytics） ----------

@app.route("/api/analytics", methods=["POST"])
def analytics():
    """拉取 Search Analytics（按 page 维度），返回 {url: 效果数据}。"""
    cfg = load_config()
    data = request.get_json(force=True)
    site_url, cred_path, proxies = _gsc_paths(cfg)
    try:
        rows = core.get_search_analytics(
            site_url, cred_path, proxies,
            days=int(data.get("days", 28)),
            dimensions=data.get("dimensions") or ["page"],
            row_limit=int(data.get("row_limit", 500)),
        )
        return jsonify({"ok": True, "count": len(rows), "rows": rows})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


# ---------- ⑤+ 效果回填评分表 ----------

@app.route("/api/backfill", methods=["POST"])
def backfill():
    """把效果数据回填到评分表 M–R 列。

    输入：scored_file（评分表路径，默认 data/topics_scored.xlsx）
    流程：拉取 Search Analytics → 对已发布 URL 逐个查收录 → 回填
    """
    cfg = load_config()
    data = request.get_json(force=True)
    scored_file = Path(data.get("scored_file") or str(DATA_DIR / "topics_scored.xlsx"))
    if not scored_file.is_absolute():
        scored_file = BASE_DIR / scored_file
    if not scored_file.exists():
        return jsonify({"error": f"找不到评分表: {scored_file}"}), 400
    site_url, cred_path, proxies = _gsc_paths(cfg)
    try:
        analytics = core.get_search_analytics(site_url, cred_path, proxies)
        # 对评分表里已登记 URL 逐个查收录状态
        import pandas as pd
        df = pd.read_excel(scored_file)
        index_status = {}
        for v in df.get("已发布URL", []).dropna().tolist():
            url = str(v).strip()
            if not url:
                continue
            try:
                r = core.check_index(url, site_url, cred_path, proxies)
                index_status[url] = r.get("indexStatus", {})
            except Exception:
                continue
        out, info = core.backfill_tracking(scored_file, analytics, index_status)
        return jsonify({"ok": True, "file": str(out), **info,
                        "analytics_count": len(analytics),
                        "index_count": len(index_status)})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


# ---------- ⑤+ 索引请求（Indexing API） ----------

@app.route("/api/request-indexing", methods=["POST"])
def request_indexing():
    """请求 Google 收录指定 URL（Indexing API，type=URL_UPDATED）。"""
    cfg = load_config()
    data = request.get_json(force=True)
    url = (data.get("url") or "").strip()
    if not url:
        return jsonify({"error": "缺少 URL"}), 400
    site_url, cred_path, proxies = _gsc_paths(cfg)
    try:
        result = core.request_indexing(url, cred_path, proxies)
        return jsonify({"ok": True, "url": url, "result": result})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


# ---------- ⑥ 质量与技术检查（P1） ----------

@app.route("/api/checklist", methods=["POST"])
def checklist():
    """自动核查清单（规则版）；ai=true 时追加 AI 事实核查。

    输入：markdown / keyword / title / paa_list / ai
    """
    cfg = load_config()
    data = request.get_json(force=True)
    md_text = data.get("markdown", "")
    if not md_text.strip():
        return jsonify({"error": "缺少文章内容"}), 400
    paa = [str(p).strip() for p in data.get("paa_list", []) if str(p).strip()]
    result = core.build_checklist(
        md_text,
        keyword=data.get("keyword") or None,
        title=data.get("title") or None,
        paa_list=paa or None,
        channel=data.get("channel") or core.DEFAULT_CHANNEL,
    )
    if data.get("ai"):
        ai = core.resolve_ai_config(cfg)
        if not ai["api_key"]:
            result["ai_error"] = f"请先在「配置」页填写 {ai['name']} API Key"
        else:
            try:
                result["ai_claims"] = core.ai_checklist(
                    md_text, ai["api_key"], ai["base_url"], ai["model"],
                    keyword=data.get("keyword") or None,
                )
            except Exception as e:
                result["ai_error"] = core.friendly_error(e)
    return jsonify({"ok": True, **result})


@app.route("/api/jsonld", methods=["POST"])
def jsonld():
    """生成 JSON-LD 结构化数据（Article / FAQPage / BreadcrumbList）。"""
    cfg = load_config()
    data = request.get_json(force=True)
    md_text = data.get("markdown", "")
    title = (data.get("title") or "").strip()
    url = (data.get("url") or "").strip()
    if not md_text.strip() or not title or not url:
        return jsonify({"error": "缺少 title / url / markdown"}), 400
    built = core.build_jsonld(
        title, md_text, url,
        site_url=data.get("site_url") or cfg.get("wp_url"),
        image=data.get("image") or None,
        author=data.get("author") or None,
        schema_types=data.get("schema_types") or None,
    )
    return jsonify({"ok": True, "items": built["items"], "scripts": built["scripts"]})


@app.route("/api/tech-check", methods=["POST"])
def tech_check():
    """网站技术检查：PSI/CWV + Schema 提取 + 死链。

    PSI 需要 psi_api_key（Google API Key，需启用 PageSpeed Insights API）；
    缺失时只做 Schema 与死链检查。
    """
    cfg = load_config()
    data = request.get_json(force=True)
    url = (data.get("url") or "").strip()
    if not url:
        return jsonify({"error": "缺少 URL"}), 400
    psi_key = (data.get("psi_api_key") or "").strip()
    if "****" in psi_key:
        psi_key = ""
    if not psi_key:
        psi_key = cfg.get("psi_api_key") or ""
    try:
        result = core.tech_check(
            url,
            psi_api_key=psi_key or None,
            proxies=core.proxy_from_config(cfg),
            strategy=data.get("strategy", "mobile"),
            check_links=data.get("check_links", True),
            max_links=int(data.get("max_links", 20)),
        )
        return jsonify({"ok": True, "result": result})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


# ---------- ⑧ 渠道投放（UTM / 台账 / 干跑） ----------

@app.route("/api/utm", methods=["POST"])
def utm():
    """生成带 UTM 的投放链接（不写台账）。"""
    data = request.get_json(force=True)
    try:
        tagged, note = core.build_utm_url(
            data.get("url", ""), data.get("channel", ""), data.get("campaign", ""),
            content=data.get("content") or None,
        )
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    spec = core.PLACEMENT_CHANNELS.get(str(data.get("channel", "")).lower(), {})
    return jsonify({"ok": True, "url": tagged, "note": note,
                    "channel_name": spec.get("name", "")})


@app.route("/api/placements", methods=["GET"])
def placements_list():
    rows = core.load_placements()
    return jsonify({"ok": True, "count": len(rows), "rows": rows,
                    "path": str(core.PLACEMENT_PATH)})


@app.route("/api/placements", methods=["POST"])
def placements_add():
    """生成 UTM 并登记进投放台账。"""
    data = request.get_json(force=True)
    try:
        path, tagged, note = core.add_placement(
            data.get("topic", ""), data.get("url", ""), data.get("channel", ""),
            data.get("campaign", ""), content=data.get("content") or None,
            post_url=data.get("post_url", ""),
            status=data.get("status") or "草稿",
            note=data.get("note", ""),
        )
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500
    return jsonify({"ok": True, "url": tagged, "note": note, "path": str(path)})


@app.route("/api/verify-publish", methods=["POST"])
def verify_publish():
    """F3 干跑：按渠道判定这篇稿子能不能发（不碰网络）。"""
    data = request.get_json(force=True)
    text = data.get("markdown", "")
    if not text.strip():
        return jsonify({"error": "缺少帖子正文"}), 400
    paa = [str(p).strip() for p in data.get("paa_list", []) if str(p).strip()]
    result = core.publish_verdict(
        text, channel=data.get("channel") or core.DEFAULT_CHANNEL,
        keyword=data.get("keyword") or None, paa_list=paa or None,
    )
    return jsonify({"ok": True, **result})


# ---------- ⑤+ 页面漏斗 ----------

@app.route("/api/funnel", methods=["POST"])
def funnel():
    """页面级漏斗（GSC）：曝光/点击/CTR/排名 + 判断 + Top 查询。"""
    cfg = load_config()
    data = request.get_json(force=True)
    site_url, cred_path, proxies = _gsc_paths(cfg)
    days = int(data.get("days", 28))
    try:
        rows = core.get_page_funnel(site_url, cred_path, proxies, days=days)
        out = core.save_page_funnel(rows, days=days) if rows else None
        totals = None if rows else core.gsc_impression_totals(
            site_url, cred_path, proxies, days=180)
        return jsonify({"ok": True, "count": len(rows), "rows": rows,
                        "file": str(out) if out else "", "days": days,
                        "totals_180d": totals})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


@app.route("/api/setup-status", methods=["GET"])
def setup_status():
    """三项待接入的真实状态（站点顶部横幅）。

    统计标签是实测首页 HTML（带 30 分钟缓存）；?refresh=1 强制重测。
    """
    refresh = request.args.get("refresh") in ("1", "true", "yes")
    try:
        return jsonify({"ok": True, **core.setup_status(load_config(), use_cache=not refresh)})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


# ---------- 文件 ----------

@app.route("/api/files", methods=["GET"])
def list_files():
    items = []
    for p in sorted(DATA_DIR.glob("*")):
        if p.is_file():
            items.append({
                "name": p.name,
                "size": p.stat().st_size,
                "mtime": p.stat().st_mtime,
            })
    return jsonify(items)


@app.route("/api/download", methods=["GET"])
def download():
    name = request.args.get("name", "")
    if not name or "/" in name or "\\" in name:
        return jsonify({"error": "invalid filename"}), 400
    return send_from_directory(str(DATA_DIR), name, as_attachment=True)


def _wait_port_free(port, host="127.0.0.1", timeout=20):
    """热重启时旧进程可能还没释放端口，稍等片刻再绑定。"""
    deadline = time.time() + timeout
    while time.time() < deadline:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex((host, port)) != 0:
                return True
        time.sleep(0.3)
    return False


if __name__ == "__main__":
    _wait_port_free(5000)
    app.run(host="127.0.0.1", port=5000, debug=False)
