#!/usr/bin/env python3
"""AI-SEO工具（试运行） - Flask 后端
提供 Web UI + REST API，供桌面应用（pywebview）和浏览器调用。
"""
import json
import sys
from pathlib import Path

import requests
from flask import Flask, jsonify, render_template, request, send_from_directory

# 确保能 import 同目录的 core.py
sys.path.insert(0, str(Path(__file__).parent))
import core  # noqa: E402

BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
CONFIG_PATH = BASE_DIR / "config.json"
CONFIG_EXAMPLE = BASE_DIR / "config.example.json"

# WorkBuddy 等外部工具存放的模型配置，可作为 API Key 来源
WORKBUDDY_MODELS = Path.home() / ".workbuddy" / "models.json"

# 只从这里挑选本工具需要的模型，避免把无关密钥下发到前端
IMPORTABLE_MODELS = {"deepseek-v4-flash", "deepseek-v4-pro", "u2-flash", "spark-x2.6"}

DATA_DIR.mkdir(exist_ok=True)

app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "web" / "templates"),
    static_folder=str(BASE_DIR / "web" / "static"),
)


# ---------- 配置 ----------

def load_config():
    """读取配置；若不存在则从示例复制一份"""
    if not CONFIG_PATH.exists() and CONFIG_EXAMPLE.exists():
        cfg = json.loads(CONFIG_EXAMPLE.read_text(encoding="utf-8"))
        CONFIG_PATH.write_text(
            json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        return cfg
    if CONFIG_PATH.exists():
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    return {}


def save_config(cfg):
    CONFIG_PATH.write_text(
        json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8"
    )


# 允许通过 /api/config 写入的字段白名单
CONFIG_KEYS = [
    "serper_api_key",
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
]

SECRET_KEYS = (
    "serper_api_key",
    "deepseek_api_key",
    "u2_flash_api_key",
    "spark_x26_api_key",
    "wp_app_password",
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
    return render_template("index.html")


@app.route("/api/config", methods=["GET"])
def get_config():
    cfg = load_config()
    masked = dict(cfg)
    for k in SECRET_KEYS:
        masked[k] = mask(masked.get(k))
    # 下发给前端用于自动填充 Base URL / Model
    masked["providers"] = core.PROVIDERS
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
    # 未显式填写时，按所选服务商补齐默认接口地址与模型名
    preset = core.PROVIDERS.get(cfg.get("ai_provider") or core.DEFAULT_PROVIDER) or {}
    if preset:
        cfg.setdefault("deepseek_base_url", preset["base_url"])
        cfg.setdefault("deepseek_model", preset["model"])
    save_config(cfg)
    return jsonify({"ok": True})


# ---------- 外部模型配置导入 / 连通性测试 ----------

@app.route("/api/models-import", methods=["POST"])
def models_import():
    """从 ~/.workbuddy/models.json 读取本工具需要的模型配置（不下发无关密钥）"""
    if not WORKBUDDY_MODELS.exists():
        return jsonify({"ok": False, "error": f"找不到 {WORKBUDDY_MODELS}"}), 404
    try:
        items = json.loads(WORKBUDDY_MODELS.read_text(encoding="utf-8"))
    except Exception as e:
        return jsonify({"ok": False, "error": f"解析失败: {e}"}), 400
    if not isinstance(items, list):
        return jsonify({"ok": False, "error": "models.json 格式不正确（应为数组）"}), 400

    found = {}
    for it in items:
        if not isinstance(it, dict):
            continue
        mid = it.get("id")
        if mid in IMPORTABLE_MODELS:
            found[mid] = {
                "name": it.get("name") or mid,
                "vendor": it.get("vendor", ""),
                "url": it.get("url", ""),
                "apiKey": it.get("apiKey", ""),
            }
    if not found:
        return jsonify({"ok": False, "error": "models.json 里没有 u2-flash / spark-x2.6 / deepseek 系列模型"}), 404
    return jsonify({"ok": True, "file": str(WORKBUDDY_MODELS), "models": found})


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


# ---------- ① 数据采集 ----------

@app.route("/api/collect", methods=["POST"])
def collect():
    cfg = load_config()
    data = request.get_json(force=True)
    queries = [q.strip() for q in data.get("queries", "").split("\n") if q.strip()]
    if not queries:
        return jsonify({"error": "请输入至少一个关键词"}), 400
    api_key = cfg.get("serper_api_key")
    if not api_key:
        return jsonify({"error": "请先在「配置」页填写 Serper API Key"}), 400
    try:
        df = core.serp_collect(
            queries, api_key, gl=data.get("gl", "us"), hl=data.get("hl", "en")
        )
        out = DATA_DIR / "serp_raw.xlsx"
        df.to_excel(out, index=False)
        return jsonify({
            "ok": True,
            "rows": len(df),
            "queries": len(queries),
            "file": out.name,
            "preview": df.head(20).to_dict("records"),
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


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
        return jsonify({"error": str(e)}), 500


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
        )
        out = DATA_DIR / "article_draft.md"
        out.write_text(md, encoding="utf-8")
        return jsonify({"ok": True, "markdown": md, "file": out.name})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ---------- ④ 发布 ----------

@app.route("/api/publish", methods=["POST"])
def publish():
    cfg = load_config()
    data = request.get_json(force=True)
    if not cfg.get("wp_url") or not cfg.get("wp_user") or not cfg.get("wp_app_password"):
        return jsonify({"error": "请先在「配置」页填写 WordPress 信息"}), 400
    try:
        result = core.publish_article(
            title=data.get("title", ""),
            content_md=data.get("content_md", ""),
            wp_url=cfg.get("wp_url", ""),
            wp_user=cfg.get("wp_user", ""),
            wp_app_password=cfg.get("wp_app_password", ""),
            status=data.get("status", "draft"),
        )
        return jsonify({"ok": True, "id": result.get("id"), "link": result.get("link")})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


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
        )
        return jsonify({"ok": True, "result": result})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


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


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
