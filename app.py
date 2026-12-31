#!/usr/bin/env python3
"""AI-SEO工具（试运行） - Flask 后端
提供 Web UI + REST API，供桌面应用（pywebview）和浏览器调用。
"""
import json
import logging
import os
import socket
import sys
import threading
import time
import uuid
from logging.handlers import RotatingFileHandler
from pathlib import Path

import requests
from flask import Flask, jsonify, render_template, request, send_from_directory

# 确保能 import 同目录的 core.py
sys.path.insert(0, str(Path(__file__).parent))
import config_store  # noqa: E402
import core  # noqa: E402
import ai_suggest  # noqa: E402
import reddit_growth  # noqa: E402
import action_queue  # noqa: E402
import review_board  # noqa: E402
import score_assist  # noqa: E402
import update_assist  # noqa: E402
import gen_assist  # noqa: E402
import runtime_paths  # noqa: E402
import updater  # noqa: E402

# BASE_DIR = 可写数据根（exe 旁 / 仓库根）；RESOURCE_DIR = 随包资源根（web/、templates/）
BASE_DIR = runtime_paths.data_dir()
RESOURCE_DIR = runtime_paths.resource_dir()
DATA_DIR = BASE_DIR / "data"
CONFIG_PATH = config_store.CONFIG_PATH
CONFIG_EXAMPLE = config_store.CONFIG_EXAMPLE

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
    template_folder=str(RESOURCE_DIR / "web" / "templates"),
    static_folder=str(RESOURCE_DIR / "web" / "static"),
)

# ---------- 运行日志 ----------
# 聚合到 data/logs/app.log，供「帮助 → 运行日志」查看与看门狗排障。
LOG_DIR = DATA_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)
LOG_FILE = LOG_DIR / "app.log"


def _setup_file_logging():
    try:
        handler = RotatingFileHandler(
            str(LOG_FILE), maxBytes=1024 * 1024, backupCount=3, encoding="utf-8"
        )
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
        )
        root = logging.getLogger()
        root.setLevel(logging.INFO)
        root.addHandler(handler)
    except Exception as e:  # 日志失败不能拖垮主服务
        print(f"[日志] 文件日志初始化失败：{e}", file=sys.stderr)


_setup_file_logging()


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
    """读取当前激活客户档案；首次运行自动迁移/初始化，并从 models.json 补全 AI Key"""
    first_run = config_store.initialize()
    cfg = config_store.load_active()
    if first_run and cfg:
        cfg = _seed_keys_from_models_json(cfg)
        config_store.save_profile(cfg, config_store.get_active_name())
    return cfg


def save_config(cfg):
    """写回当前激活档案（save_profile 会同步镜像到项目根 config.json）"""
    name = config_store.get_active_name()
    if not name:
        name = config_store.create_profile(config_store.DEFAULT_NAME, cfg)
        config_store.set_active(name)
        return
    config_store.save_profile(cfg, name)


# 允许通过 /api/config 写入的字段白名单
CONFIG_KEYS = [
    "serp_provider",
    "serper_api_key",
    "serpbase_api_key",
    "ai_provider",
    "deepseek_api_key",
    "u2_flash_api_key",
    "spark_x26_api_key",
    "custom_api_key",
    "deepseek_base_url",
    "deepseek_model",
    "wp_url",
    "wp_user",
    "wp_app_password",
    "gsc_site_url",
    "gsc_credentials_path",
    "psi_api_key",
    "gcp_sa_credentials",
    "wc_consumer_key",
    "wc_consumer_secret",
    "proxy",
]

SECRET_KEYS = (
    "serper_api_key",
    "serpbase_api_key",
    "deepseek_api_key",
    "u2_flash_api_key",
    "spark_x26_api_key",
    "custom_api_key",
    "wp_app_password",
    "psi_api_key",
    "gcp_sa_credentials",
    "wc_consumer_key",
    "wc_consumer_secret",
    "wc_consumer_key_rw",
    "wc_consumer_secret_rw",
)


def mask(secret):
    """脱敏显示"""
    if not secret:
        return ""
    s = str(secret)
    if len(s) <= 8:
        return "****"
    return s[:4] + "****" + s[-4:]


def _static_version() -> str:
    """静态资源版本戳 = 代码版本号 + app.js/style.css 的 mtime。

    仅用 local_version 会在「改了源码但未提交」时不变，浏览器继续跑旧 JS
    （曾导致配置页新加字段被旧脚本隐藏）。带上文件 mtime 后，改文件即换戳。
    """
    base = updater.local_version().get("short") or ""
    stamps = []
    static_dir = Path(app.static_folder)
    for name in ("app.js", "style.css"):
        try:
            stamps.append(str(int((static_dir / name).stat().st_mtime)))
        except OSError:
            continue
    return base + ("-" + "-".join(stamps) if stamps else "")


@app.route("/")
def index():
    # v= 版本戳：让静态资源带版本戳，热更新后浏览器/webview 不会继续用缓存的旧 JS
    return render_template("index.html", v=_static_version())


# ---------- 顶栏「🧭 流程图」：只读展示页 + 手册图片资源 ----------
MANUAL_DIR = RESOURCE_DIR / "docs" / "manual"


@app.route("/manual")
def manual_flow():
    """操作流程图独立页（顶栏按钮新窗口打开）。"""
    flow_png = MANUAL_DIR / "assets" / "08-flow.png"
    return render_template("flowchart.html", v=_static_version(),
                           flow_exists=flow_png.is_file())


@app.route("/manual/assets/<path:fname>")
def manual_asset(fname):
    """手册随包图片（只读区），防穿越。"""
    base = (MANUAL_DIR / "assets").resolve()
    target = (base / fname).resolve()
    if not str(target).startswith(str(base)) or not target.is_file():
        return jsonify({"error": "invalid filename"}), 404
    return send_from_directory(str(base), fname)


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


# ---------- License / 订阅（总后台 §9.5）----------
# 契约冻结：本期激活走本地邀请码服务（cloud.invitations.redeem），不新增远端激活接口；
# 也支持直接粘贴总后台签发的 token（离线交付场景）。状态缓存由 telemetry 维护。

def _license_status_payload():
    """GET /api/license/status 的数据体：只读缓存 + 档案配置，不触发联网。"""
    import telemetry

    cfg = load_config()
    conf = config_store.get_license_config(cfg)
    st = telemetry.load_state()
    payload = {
        "mode": conf["mode"],
        "plan": str(st.get("plan") or ""),
        "readonly": bool(st.get("readonly")),
        "expires_at": str(st.get("expires_at") or ""),
        "grace_until": str(st.get("grace_until") or ""),
        "quota": st.get("quota") or {},
        "license_id": str(st.get("license_id") or ""),
        "tenant_id": str(st.get("tenant_id") or ""),
        "domains": st.get("domains") or [],
        "verified_at": str(st.get("verified_at") or ""),
        "api_base": conf["api_base"],
        "activated": bool(conf["token"] or st.get("token")),
    }
    if conf["mode"] == "off":
        payload["reason"] = "local-only（未启用云端许可）"
    elif payload["readonly"]:
        payload["reason"] = "宽限期（只读）：可查看历史数据，不可运行新任务"
    return payload


@app.route("/api/license/status", methods=["GET"])
def license_status():
    return jsonify(_license_status_payload())


@app.route("/api/license/refresh", methods=["POST"])
def license_refresh():
    import telemetry

    cfg = load_config()
    conf = config_store.get_license_config(cfg)
    if conf["mode"] != "cloud":
        st = telemetry.LicenseStatus(mode="off", allowed=True, reason="local-only 放行")
        out = dict(st.__dict__)
        out.update(_license_status_payload())
        return jsonify({"ok": True, "status": out})
    st = telemetry.refresh(cfg=cfg)
    out = dict(st.__dict__)
    out.update(_license_status_payload())
    return jsonify({"ok": st.allowed, "status": out})


@app.route("/api/license/activate", methods=["POST"])
def license_activate():
    import telemetry

    data = request.get_json(force=True) or {}
    cfg = load_config()
    token = str(data.get("token") or "").strip()
    code = str(data.get("code") or "").strip()
    email = str(data.get("email") or "").strip()
    api_base = str(data.get("api_base") or "").strip().rstrip("/")

    if not token and not (code and email):
        return jsonify({"ok": False, "error": "请填写邀请码 + 邮箱，或直接粘贴许可 token"}), 400

    plan = ""
    expires_at = ""
    if code:
        try:
            from cloud import db as cloud_db
            from cloud.invitations import InvitationError, redeem

            dom = telemetry._domain_of(
                str(cfg.get("wp_url") or cfg.get("gsc_site_url") or ""))
            with cloud_db.connect() as conn:
                r = redeem(conn, code=code, email=email, name="",
                           domains=[dom] if dom else [],
                           instance_fp=telemetry.instance_fp(),
                           ip=request.remote_addr)
            token = r["token"]
            plan = (r.get("plan") or {}).get("code", "")
            expires_at = r.get("expires_at", "")
        except InvitationError as e:
            return jsonify({"ok": False, "error": e.message, "code": e.code}), e.http_status
        except Exception as e:  # noqa: BLE001 数据库不可达等
            return jsonify({"ok": False, "error": f"核销失败：{e}"}), 502

    updates = {"token": token, "mode": "cloud"}
    if api_base:
        updates["api_base"] = api_base
    config_store.set_license_fields(cfg, **updates)
    save_config(cfg)

    # best-effort：立刻在线校验并写缓存；服务不可达也不阻塞激活
    # （后续 watchdog / 任务 flush 时会按本地缓存裁决宽限）。
    st = telemetry.refresh(cfg=cfg)
    out = _license_status_payload()
    out.update({"ok": True, "plan": plan or out.get("plan", ""),
                "expires_at": expires_at or out.get("expires_at", ""),
                "allowed": st.allowed, "readonly": st.readonly, "reason": st.reason})
    return jsonify(out)


# ---------- 客户档案（多客户配置管理） ----------

def _profile_error(e):
    return jsonify({"ok": False, "error": str(e)}), 400


@app.route("/api/profiles", methods=["GET"])
def profiles_list():
    """档案列表 + 当前激活 + 本机 models.json 里可带出的 AI Key（本地使用）。"""
    return jsonify({
        "ok": True,
        "active": config_store.get_active_name(),
        "profiles": config_store.list_profiles(),
        "models_keys": _models_json_keys(),
    })


def _models_json_keys():
    """读取 ~/.workbuddy/models.json 里的 AI Key，供向导一键填充。

    只读 MODELS_JSON_KEY_MAP 涉及的 id，其他密钥不读取、不回显。
    """
    out = {}
    if not WORKBUDDY_MODELS.exists():
        return out
    try:
        items = json.loads(WORKBUDDY_MODELS.read_text(encoding="utf-8"))
    except Exception:
        return out
    if not isinstance(items, list):
        return out
    by_id = {}
    for it in items:
        if isinstance(it, dict) and it.get("id") and it.get("apiKey"):
            by_id.setdefault(it["id"], it["apiKey"])
    for mid, field in MODELS_JSON_KEY_MAP.items():
        if by_id.get(mid):
            out[field] = by_id[mid]
    return out


@app.route("/api/profiles/detail", methods=["GET"])
def profiles_detail():
    """单个档案的原始配置（用于向导「复制已有客户」）。"""
    name = (request.args.get("name") or "").strip()
    try:
        return jsonify({"ok": True, "name": name, "config": config_store.describe(name)})
    except config_store.ProfileError as e:
        return _profile_error(e)


@app.route("/api/profiles/export", methods=["GET"])
def profiles_export():
    """导出档案为 JSON 文件（交付给单独安装的客户 / 备份）。

    加 ?mask=1 时对密钥字段脱敏后再导出，供截图/外发场景使用；
    正式交付请用明文导出或「导出备份包」。
    """
    name = (request.args.get("name") or "").strip()
    try:
        text = config_store.export_profile(name)
    except config_store.ProfileError as e:
        return _profile_error(e)
    if request.args.get("mask") == "1":
        cfg = json.loads(text)
        for k in SECRET_KEYS:
            if cfg.get(k):
                cfg[k] = mask(cfg[k])
        text = json.dumps(cfg, indent=2, ensure_ascii=False)
    from flask import Response
    return Response(
        text,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{name}.json"'},
    )


@app.route("/api/profiles/backups", methods=["GET"])
def profiles_backups_list():
    """自动备份列表（?name= 过滤；新→旧）。"""
    name = (request.args.get("name") or "").strip()
    try:
        return jsonify({"ok": True, "backups": config_store.list_backups(name)})
    except config_store.ProfileError as e:
        return _profile_error(e)


@app.route("/api/profiles/backups/download", methods=["GET"])
def profiles_backup_download():
    """下载某份备份文件。"""
    f = (request.args.get("file") or "").strip()
    try:
        config_store.name_from_backup(f)  # 校验文件名合法、防路径穿越
        path = config_store.BACKUPS_DIR / Path(f).name
        text = path.read_text(encoding="utf-8")
    except config_store.ProfileError as e:
        return _profile_error(e)
    from flask import Response
    return Response(
        text,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{Path(f).name}"'},
    )


@app.route("/api/profiles/export-bundle", methods=["GET"])
def profiles_export_bundle():
    """把所有档案 + 自动备份打成 zip（含明文密钥，等同交付物）。"""
    import io
    import zipfile
    from datetime import datetime

    buf = io.BytesIO()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "README.txt",
            "fitfeverwear-seo-tool 配置备份包\n"
            f"生成时间：{stamp}\n"
            "内容：profiles/=客户档案与激活指针；backups/=自动备份快照。\n"
            "恢复方式：把 profiles/<name>.json 放回 data/profiles/，激活指针写入 active.txt；\n"
            "或在工具配置页用「导入」逐个上传。压缩包含明文密钥，请妥善保管。\n",
        )
        z.writestr("profiles/active.txt", config_store.get_active_name())
        for p in sorted(config_store.PROFILES_DIR.glob("*.json")):
            z.write(p, f"profiles/{p.name}")
        for p in sorted(config_store.BACKUPS_DIR.glob("*.json")):
            z.write(p, f"backups/{p.name}")
    buf.seek(0)
    from flask import Response
    return Response(
        buf.getvalue(),
        mimetype="application/zip",
        headers={"Content-Disposition": f'attachment; filename="ffw-config-backup-{stamp}.zip"'},
    )


@app.route("/api/profiles/backup", methods=["POST"])
def profiles_backup_now():
    """立即给某个档案（默认当前激活）存一份备份。"""
    body = request.get_json(force=True, silent=True) or {}
    name = (body.get("name") or "").strip() or config_store.get_active_name()
    try:
        fn = config_store.backup_profile(name)
    except config_store.ProfileError as e:
        return _profile_error(e)
    return jsonify({"ok": True, "file": fn})


@app.route("/api/profiles/restore", methods=["POST"])
def profiles_restore():
    """从备份恢复：{file, name?, activate?}。目标已存在时先自动备份现状。"""
    body = request.get_json(force=True, silent=True) or {}
    f = (body.get("file") or "").strip()
    name = (body.get("name") or "").strip()
    activate = bool(body.get("activate"))
    try:
        target = config_store.restore_backup(f, name=name, activate=activate)
    except config_store.ProfileError as e:
        return _profile_error(e)
    return jsonify({"ok": True, "name": target, "active": config_store.get_active_name()})


@app.route("/api/profiles/import", methods=["POST"])
def profiles_import():
    """导入档案：支持 multipart 文件上传或 JSON body {name?, data, activate?}。"""
    name = (request.form.get("name") or "").strip()
    activate = (request.form.get("activate") or "") in ("1", "true", "yes")
    if request.files.get("file"):
        raw = request.files["file"].read()
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception as e:
            return _profile_error(f"文件不是合法 JSON：{e}")
        if not name:
            fname = (request.files["file"].filename or "").rsplit(".", 1)[0]
            name = fname
    else:
        body = request.get_json(force=True, silent=True) or {}
        name = (body.get("name") or "").strip()
        activate = bool(body.get("activate"))
        data = body.get("data")
    try:
        saved = config_store.import_profile(data, name=name, activate=activate)
    except config_store.ProfileError as e:
        return _profile_error(e)
    return jsonify({"ok": True, "name": saved, "active": config_store.get_active_name()})


@app.route("/api/profiles", methods=["POST"])
def profiles_action():
    """档案操作：create / duplicate / rename / delete / activate。

    create 可携带 config（向导生成）与 activate=True（生成后直接启用）。
    """
    body = request.get_json(force=True) or {}
    action = (body.get("action") or "").lower()
    try:
        if action == "create":
            cfg = config_store.sanitize_config(body.get("config") or {})
            name = body.get("name") or config_store.suggest_name(
                cfg.get("wp_url") or cfg.get("gsc_site_url")
            ) or config_store.DEFAULT_NAME
            name = config_store.normalize_name(name)
            if config_store.profile_path(name).exists():
                raise config_store.ProfileError(f"档案已存在：{name}")
            config_store.save_profile(cfg, name)
            if body.get("activate"):
                config_store.set_active(name)
        elif action == "duplicate":
            source = (body.get("source") or "").strip()
            new_name = (body.get("name") or "").strip()
            name = config_store.duplicate_profile(source, new_name)
            if body.get("activate"):
                config_store.set_active(name)
        elif action == "rename":
            name = config_store.rename_profile(
                (body.get("name") or "").strip(), (body.get("new_name") or "").strip()
            )
        elif action == "delete":
            config_store.delete_profile((body.get("name") or "").strip())
            name = config_store.get_active_name()
        elif action == "activate":
            config_store.set_active((body.get("name") or "").strip())
            name = config_store.get_active_name()
        else:
            return _profile_error(f"未知的档案操作：{action}")
    except config_store.ProfileError as e:
        return _profile_error(e)
    return jsonify({"ok": True, "name": name, "active": config_store.get_active_name()})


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

    if cfg.get("demo_mode"):
        import pandas as pd
        src = DEMO_DIR / "serp_raw_private_label_swimwear.xlsx"
        df = pd.read_excel(src)
        out = DATA_DIR / "serp_raw_demo.xlsx"
        df.to_excel(out, index=False)
        return jsonify({
            "ok": True, "demo": True,
            "rows": int(len(df)), "queries": len(queries),
            "file": out.name, "expanded": expanded,
            "preview": df.head(20).to_dict("records"),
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


# ---------- 🤖 AI 评分预填（只出建议；apply 只写空白格） ----------

@app.route("/api/score-suggest", methods=["POST"])
def score_suggest_api():
    guard = _demo_guard()
    if guard:
        return guard
    cfg = load_config()
    ai = core.resolve_ai_config(cfg)
    if not ai["api_key"]:
        return jsonify({"error": f"请先在「配置」页填写 {ai['name']} API Key"}), 400
    data = request.get_json(force=True) or {}
    path = (data.get("file") or "").strip()
    try:
        payload = score_assist.suggest_scored_rows(
            cfg, path or None, limit=int(data.get("limit") or 20),
            only_empty=not bool(data.get("all")))
        draft = ai_suggest.save_draft("score", payload)
        return jsonify({"ok": True, "draft": str(draft), **payload})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


@app.route("/api/score-drafts", methods=["GET"])
def score_drafts_api():
    drafts = []
    for p in sorted((DATA_DIR / "ai_suggest").glob("score_*.json"),
                    key=lambda x: x.stat().st_mtime, reverse=True)[:20]:
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        drafts.append({"path": str(p), "name": p.name,
                      "suggested": d.get("suggested", 0),
                      "total": d.get("total_candidates", 0),
                      "generated_at": d.get("generated_at", ""),
                      "items": d.get("items", [])})
    return jsonify({"ok": True, "drafts": drafts})


@app.route("/api/score-suggest/apply", methods=["POST"])
def score_apply_api():
    guard = _demo_guard()
    if guard:
        return guard
    data = request.get_json(force=True) or {}
    draft = (data.get("draft") or "").strip()
    if not draft:
        return jsonify({"error": "缺少 draft"}), 400
    dp = Path(draft)
    if not dp.is_absolute():
        dp = BASE_DIR / draft
    if not dp.exists():
        return jsonify({"error": f"找不到草稿: {draft}"}), 404
    try:
        res = score_assist.apply_score_draft(str(dp), (data.get("file") or "").strip() or None)
        return jsonify({"ok": True, **res})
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


# ---------- 🚀 一键成稿（评分表候选 → AI 草稿 → 人工核对 → WP 草稿） ----------

@app.route("/api/gen-candidates", methods=["GET"])
def gen_candidates_api():
    try:
        return jsonify({"ok": True, "candidates": gen_assist.load_candidates(limit=100)})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


@app.route("/api/gen-drafts", methods=["POST"])
def gen_drafts_api():
    cfg = load_config()
    ai = core.resolve_ai_config(cfg)
    if not ai["api_key"]:
        return jsonify({"error": f"请先在「配置」页填写 {ai['name']} API Key"}), 400
    data = request.get_json(force=True) or {}
    rows = data.get("items")
    if not isinstance(rows, list) or not rows:
        return jsonify({"error": "缺少 items（勾选要成稿的选题行）"}), 400
    try:
        oks, errs = gen_assist.generate_drafts(cfg, rows[:20])
        return jsonify({"ok": True, "generated": len(oks), "failed": len(errs),
                        "drafts": oks, "errors": errs})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


@app.route("/api/gen-drafts/list", methods=["GET"])
def gen_drafts_list_api():
    return jsonify({"ok": True, "drafts": gen_assist.list_drafts()})


@app.route("/api/gen-draft/view", methods=["GET"])
def gen_draft_view_api():
    meta = (request.args.get("path") or "").strip()
    mp = Path(meta)
    if not mp.is_absolute():
        mp = BASE_DIR / meta
    if not mp.exists():
        return jsonify({"error": f"找不到草稿: {meta}"}), 404
    try:
        d = json.loads(mp.read_text(encoding="utf-8"))
        md = Path(d.get("md_path") or mp.with_suffix(".md")).read_text(encoding="utf-8")
        return jsonify({"ok": True, "topic": d.get("topic", ""), "keyword": d.get("keyword", ""),
                        "channel": d.get("channel", ""), "created_at": d.get("created_at", ""),
                        "chars": d.get("chars", 0), "markdown": md,
                        "source": f"{Path(d.get('source_file') or '').name}#{d.get('source_row')}"})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


@app.route("/api/gen-draft/publish", methods=["POST"])
def gen_draft_publish_api():
    """把成稿写为 WP 草稿（status=draft，绝不直接发布）。"""
    guard = _demo_guard()
    if guard:
        return guard
    cfg = load_config()
    data = request.get_json(force=True) or {}
    meta = (data.get("draft") or "").strip()
    if not meta:
        return jsonify({"error": "缺少 draft"}), 400
    try:
        return jsonify({"ok": True, **gen_assist.publish_draft(meta, cfg)})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


@app.route("/api/sync-published", methods=["POST"])
def sync_published_api():
    """从 sitemap 同步已发布 URL（只增不删）；可选回填评分表空白 URL 列。"""
    guard = _demo_guard()
    if guard:
        return guard
    data = request.get_json(force=True) or {}
    added, total = core.sync_published_urls_from_sitemap(timeout=20)
    backfill = {"written": None, "tables": None}
    if data.get("backfill"):
        try:
            n, tables = core.backfill_scored_urls_from_published()
            backfill = {"written": n, "tables": tables}
        except Exception as e:
            backfill = {"error": str(e)}
    return jsonify({"ok": True, "added": added, "total_now": total,
                    "backfill": backfill,
                    "hint": "评分表空白「已发布URL」列会按绑定>slug 幂等回填；如需可去⑦面板重新查看 pending"})


# ---------- ④ 发布 ----------

@app.route("/api/publish", methods=["POST"])
def publish():
    guard = _demo_guard()
    if guard:
        return guard
    cfg = load_config()
    data = request.get_json(force=True)
    if not cfg.get("wp_url") or not cfg.get("wp_user") or not cfg.get("wp_app_password"):
        return jsonify({"error": "请先在「配置」页填写 WordPress 信息"}), 400
    # 有 URL 时自动生成 JSON-LD（前端也可单独传入 jsonld_scripts）
    # 默认仅 FAQPage：Rank Math 已输出 Article/Breadcrumb，避免 RRT 重复项
    jsonld_scripts = data.get("jsonld_scripts") or None
    if not jsonld_scripts and data.get("url"):
        try:
            built = core.build_jsonld(
                data.get("title", ""), data.get("content_md", ""), data["url"],
                site_url=cfg.get("wp_url"),
                author_url=cfg.get("wp_author_url") or None,
                publisher_logo=cfg.get("wp_publisher_logo") or None,
                schema_types=data.get("schema_types") or cfg.get("wp_schema_types") or ["FAQPage"],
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
        # 正式发布后 best-effort 通知 GSC（探测 + 提交 sitemap），加速新页面被发现
        sitemap = None
        if (data.get("status") or "draft").lower() == "publish":
            try:
                sm = core.submit_site_sitemap_to_gsc(
                    cfg.get("gsc_site_url", ""),
                    str(BASE_DIR / cfg.get("gsc_credentials_path", "gsc_credentials.json")),
                    wp_url=cfg.get("wp_url", ""),
                    proxies=core.proxy_from_config(cfg),
                )
                sitemap = {k: v for k, v in sm.items() if k != "reason"} | (
                    {"reason": sm["reason"]} if sm.get("reason") else {})
            except Exception:
                sitemap = None
        return jsonify({"ok": True, "id": result.get("id"), "link": result.get("link"),
                        "jsonld": bool(jsonld_scripts), "sitemap": sitemap})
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


# ---------- 选题↔已发布URL 绑定（效果回填的数据前提） ----------

@app.route("/api/bindings", methods=["GET"])
def bindings():
    """已绑定清单 + 待绑定 URL（published_urls 中未映射且未忽略的）。"""
    return jsonify({
        "ok": True,
        "bindings": core._load_topic_bindings(),
        "pending": core.pending_bind_urls(),
        "ignores": core._load_bind_ignores(),
    })


@app.route("/api/bindings/bind", methods=["POST"])
def bind_topic_row():
    """把某 URL 绑定到评分表的某一行（人工确认一次，之后回填自动对齐）。

    body 二选一：
      {url, keyword}   —— 关键词在所有候选评分表中定位行；需唯一命中
      {url, file, row} —— 直接指定（前端多命中时列出候选，点选后走此模式）
    成功后立即把 URL 写进该行「已发布URL」列（openpyxl 原地改，不动公式）。
    """
    guard = _demo_guard()
    if guard:
        return guard
    data = request.get_json(force=True)
    url = (data.get("url") or "").strip()
    if not url:
        return jsonify({"error": "缺少 url"}), 400
    hits = None
    file_path = (data.get("file") or "").strip()
    row = data.get("row")
    if file_path and row:
        p = Path(file_path)
        if not p.is_absolute():
            p = BASE_DIR / p
        if not p.exists():
            return jsonify({"error": f"找不到评分表: {file_path}"}), 404
        try:
            import pandas as pd
            df = pd.read_excel(p)
            col = "topic" if "topic" in df.columns else "选题"
            topic = str(df.iloc[int(row) - 2][col]).strip()
        except Exception as e:
            return jsonify({"error": f"读取行失败: {core.friendly_error(e)}"}), 400
        hit = {"file": str(p), "row": int(row), "topic": topic}
    else:
        keyword = (data.get("keyword") or "").strip()
        if not keyword:
            return jsonify({"error": "需提供 keyword 或 file+row"}), 400
        hits = core.find_topic_rows(keyword)
        if not hits:
            return jsonify({"error": f"没有选题包含关键词「{keyword}」",
                            "candidates": []}), 404
        if len(hits) > 1:
            # 多命中：让使用者点选具体行（防误配）
            return jsonify({"error": f"关键词命中 {len(hits)} 行，请换更精确的关键词或从候选中指定",
                            "candidates": hits[:10]}), 409
        hit = hits[0]
    b = core.bind_topic(url, hit["topic"])
    written = core.write_url_cell(Path(hit["file"]), hit["row"], url)
    return jsonify({"ok": True, "binding": b, "written": written, "hit": hit})


@app.route("/api/bindings/unbind", methods=["POST"])
def unbind_topic_row():
    guard = _demo_guard()
    if guard:
        return guard
    data = request.get_json(force=True)
    url = (data.get("url") or "").strip()
    if not url:
        return jsonify({"error": "缺少 url"}), 400
    ok = core.unbind_topic(url)
    return jsonify({"ok": ok, "removed": url})


@app.route("/api/bindings/ignore", methods=["POST"])
def ignore_binding():
    """把「本就不需要绑」的 URL（功能页等）加入忽略名单，不再出现在待办里。"""
    guard = _demo_guard()
    if guard:
        return guard
    data = request.get_json(force=True)
    url = (data.get("url") or "").strip()
    reason = (data.get("reason") or "").strip()
    if not url:
        return jsonify({"error": "缺少 url"}), 400
    added = core.ignore_bind_url(url, reason)
    return jsonify({"ok": True, "added": added, "total": len(core._load_bind_ignores())})


@app.route("/api/bindings/unignore", methods=["POST"])
def unignore_binding():
    guard = _demo_guard()
    if guard:
        return guard
    data = request.get_json(force=True)
    url = (data.get("url") or "").strip()
    if not url:
        return jsonify({"error": "缺少 url"}), 400
    removed = core.unignore_bind_url(url)
    return jsonify({"ok": True, "removed": removed})


@app.route("/api/bindings/ignore-preview", methods=["GET"])
def ignore_preview():
    """待绑定 URL 的「可忽略」分类预览（只读建议，需人工勾选确认）。"""
    return jsonify({"ok": True, "items": core.suggest_bind_ignores()})


@app.route("/api/bindings/ignore-batch", methods=["POST"])
def ignore_batch():
    guard = _demo_guard()
    if guard:
        return guard
    data = request.get_json(force=True)
    items = data.get("items")
    if not isinstance(items, list) or not items:
        return jsonify({"error": "缺少 items"}), 400
    res = core.batch_ignore_bind_urls(items)
    return jsonify({"ok": True, "added": res["added"], "skipped": res["skipped"]})


@app.route("/api/bindings/suggest", methods=["GET"])
def binding_suggest():
    """按真实页面标题推荐评分表候选选题行（只读建议，仍走人工确认绑定）。"""
    url = (request.args.get("url") or "").strip()
    if not url:
        return jsonify({"error": "缺少 url"}), 400
    try:
        return jsonify({"ok": True, **core.suggest_topic_candidates(url)})
    except Exception as e:
        return jsonify({"ok": True, "title": "", "candidates": [], "error": str(e)})


@app.route("/api/review-board", methods=["GET"])
def review_board_api():
    """✅ 一键复核台：行动队列 + 待处理页面 + 关注页面效果快照 + 草稿计数（只读）。"""
    try:
        return jsonify({"ok": True, **review_board.collect_board()})
    except Exception as e:
        return jsonify({"ok": False, "error": core.friendly_error(e),
                        "summary": {}, "actions": [], "pages": [],
                        "watched": [], "update_queue": [], "drafts": {},
                        "bindings_pending": {"total": 0, "urls": []}}), 500


# ---------- ⑤+ 效果回填评分表 ----------

@app.route("/api/backfill", methods=["POST"])
def backfill():
    """把效果数据回填到评分表 M–R 列。

    输入：scored_file（评分表路径，默认 data/topics_scored.xlsx）
    流程：拉取 Search Analytics → 对已发布 URL 逐个查收录 → 回填
    """
    cfg = load_config()
    data = request.get_json(force=True)
    requested = data.get("scored_file")
    if requested:
        scored_file = Path(requested)
        if not scored_file.is_absolute():
            scored_file = BASE_DIR / scored_file
        targets = [scored_file] if scored_file.exists() else []
        default_used = True
    else:
        # 未指定 → 遍历全部候选评分表（排除备份/回填/MCP 派生）
        targets = core.find_scored_candidates()
        default_used = False
    if not targets:
        miss = str(scored_file) if default_used else "（无候选评分表）"
        return jsonify({"error": f"找不到评分表: {miss}"}), 400
    site_url, cred_path, proxies = _gsc_paths(cfg)
    try:
        # 历史 URL 对齐：published_urls.txt → 各表空白「已发布URL」行（幂等）
        n_filled, _ = core.backfill_scored_urls_from_published(targets[0])
        for t in targets[1:]:
            core.backfill_scored_urls_from_published(t)
        # 180 天窗口：多数页面 30 天内无数据，窗口太短会导致回填长期 0 条
        analytics = core.get_search_analytics(site_url, cred_path, proxies,
                                              days=180)
        import pandas as pd
        index_cache = {}          # url -> indexStatus，跨表复用
        files = []
        updated_total = 0
        for scored_file in targets:
            df = pd.read_excel(scored_file)
            urls = [
                str(v).strip() for v in df.get("已发布URL", []).dropna().tolist()
                if str(v).strip()
            ]
            for url in urls:
                if url in index_cache:
                    continue
                try:
                    r = core.check_index(url, site_url, cred_path, proxies)
                    index_cache[url] = r.get("indexStatus", {})
                except Exception:
                    continue
            out, info = core.backfill_tracking(scored_file, analytics, index_cache)
            files.append(str(out))
            updated_total += info.get("updated", 0)
        return jsonify({"ok": True, "files": files,
                        "file": files[0], "updated": updated_total,
                        "sheets": len(targets),
                        "analytics_count": len(analytics),
                        "index_count": len(index_cache),
                        "history_filled": n_filled})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


# ---------- ⑤+ 索引请求（Indexing API） ----------

@app.route("/api/request-indexing", methods=["POST"])
def request_indexing():
    """通知 Google 指定 URL 的状态变化（Indexing API）。

    body 可带 type：URL_UPDATED（默认，请求收录）或 URL_DELETED（通知已删除）。
    """
    cfg = load_config()
    data = request.get_json(force=True)
    url = (data.get("url") or "").strip()
    notify_type = (data.get("type") or "URL_UPDATED").strip().upper()
    if not url:
        return jsonify({"error": "缺少 URL"}), 400
    site_url, cred_path, proxies = _gsc_paths(cfg)
    try:
        result = core.request_indexing(url, cred_path, proxies, notify_type=notify_type)
        return jsonify({"ok": True, "url": url, "type": notify_type, "result": result})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


@app.route("/api/index-pending", methods=["GET"])
def index_pending():
    """最新 GSC 快照里「未收录」的 URL（供批量请求收录，只读）。"""
    out = []
    try:
        pipe = action_queue.latest_pipeline_dir()
        rep = pipe / "gsc_report.json" if pipe else None
        if rep and Path(rep).exists():
            rows = json.loads(Path(rep).read_text(encoding="utf-8"))
            for r in rows if isinstance(rows, list) else []:
                label = core._verdict_label(r)
                u = str(r.get("url") or "").strip()
                if u and label != "已收录":
                    out.append({"url": u, "verdict": label})
    except Exception:
        pass
    return jsonify({"ok": True, "urls": out[:30]})


@app.route("/api/request-indexing-batch", methods=["POST"])
def request_indexing_batch():
    """批量请求收录（逐条调用 Indexing API，返回每条结果；写操作带 demo 守卫）。"""
    guard = _demo_guard()
    if guard:
        return guard
    cfg = load_config()
    data = request.get_json(force=True) or {}
    urls = [str(u).strip() for u in (data.get("urls") or []) if str(u).strip()]
    notify_type = (data.get("type") or "URL_UPDATED").strip().upper()
    if not urls:
        return jsonify({"error": "缺少 urls"}), 400
    if len(urls) > 30:
        return jsonify({"error": "单次最多 30 条"}), 400
    site_url, cred_path, proxies = _gsc_paths(cfg)
    results = []
    for u in urls[:30]:
        try:
            core.request_indexing(u, cred_path, proxies, notify_type=notify_type)
            results.append({"url": u, "ok": True})
        except Exception as e:
            results.append({"url": u, "ok": False, "error": core.friendly_error(e)})
    ok = sum(1 for r in results if r["ok"])
    return jsonify({"ok": True, "total": len(results), "success": ok,
                    "failed": len(results) - ok, "results": results})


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
    """生成 JSON-LD 结构化数据（默认 FAQPage；站点 Rank Math 已覆盖 Article/Breadcrumb）。"""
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
        schema_types=data.get("schema_types") or cfg.get("wp_schema_types") or ["FAQPage"],
        author_url=cfg.get("wp_author_url") or None,
        publisher_logo=cfg.get("wp_publisher_logo") or None,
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
            sa_credentials=cfg.get("gcp_sa_credentials") or None,
        )
        return jsonify({"ok": True, "result": result})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


@app.route("/api/ai-alt-suggest", methods=["POST"])
def ai_alt_suggest_api():
    """产品图 alt 的 AI 建议稿（只出建议，不写回）。

    入参：limit（产品数，0=全部）、all_weak（true=连弱 alt 一起改）、status。
    """
    cfg = load_config()
    data = request.get_json(force=True, silent=True) or {}
    try:
        payload = ai_suggest.run_alt(
            cfg,
            status=data.get("status", "publish"),
            only_missing=not bool(data.get("all_weak")),
            limit=int(data.get("limit") or 0),
            proxies=core.proxy_from_config(cfg))
        path = ai_suggest.save_draft("alt", payload)
        return jsonify({"ok": True, "draft": str(path), "stats": payload["stats"],
                        "items": payload["items"], "errors": payload["errors"]})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


@app.route("/api/ai-meta-suggest", methods=["POST"])
def ai_meta_suggest_api():
    """meta description 的 AI 建议稿（只出建议，不写回）。

    入参：types（post,page,product）、limit、no_html（true=不抓线上 HTML 兜底）。
    """
    cfg = load_config()
    data = request.get_json(force=True, silent=True) or {}
    types = tuple(t.strip() for t in str(data.get("types") or
                                          "post,page,product").split(",") if t.strip())
    try:
        payload = ai_suggest.run_meta(
            cfg, types=types, limit=int(data.get("limit") or 0),
            check_html=not bool(data.get("no_html")),
            proxies=core.proxy_from_config(cfg))
        path = ai_suggest.save_draft("meta", payload)
        return jsonify({"ok": True, "draft": str(path), "stats": payload["stats"],
                        "items": payload["items"], "errors": payload["errors"]})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


def _latest_ai_draft(kind):
    """返回指定类型最新的 AI 建议草稿路径（排除 manual_*），无则 None。"""
    if kind not in ("alt", "meta"):
        return None
    drafts = sorted(ai_suggest.DRAFT_DIR.glob(f"{kind}_*.json"),
                    key=lambda p: p.stat().st_mtime, reverse=True)
    return drafts[0] if drafts else None


@app.route("/api/ai-draft", methods=["GET"])
def ai_draft_api():
    """读取最近一次 AI 建议草稿（只读，供面板展示与勾选写回）。"""
    kind = request.args.get("kind") or ""
    path = _latest_ai_draft(kind)
    if not path:
        return jsonify({"ok": False, "error": "还没有草稿，请先扫描并起草"}), 400
    try:
        payload = ai_suggest.load_draft(path)
        items = payload.get("items") or []
        slim = []
        for i, it in enumerate(items):
            row = {"index": i, "status": it.get("status")}
            if kind == "alt":
                row.update(product_id=it.get("product_id"),
                           product_name=it.get("product_name"),
                           image_id=it.get("image_id"), reason=it.get("reason"),
                           current_alt=it.get("current_alt"),
                           suggested_alt=it.get("suggested_alt"))
            else:
                row.update(type=it.get("type"), id=it.get("id"), url=it.get("url"),
                           reason=it.get("reason"),
                           current_description=it.get("current_description"),
                           suggested_description=it.get("suggested_description"))
            slim.append(row)
        return jsonify({"ok": True, "kind": kind, "draft": str(path), "items": slim})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


@app.route("/api/ai-apply", methods=["POST"])
def ai_apply_api():
    """按选中条目把草稿写回 WordPress（必须由人在面板逐条核对后确认调用）。"""
    guard = _demo_guard()
    if guard:
        return guard
    cfg = load_config()
    data = request.get_json(force=True, silent=True) or {}
    kind = data.get("kind") or ""
    try:
        indices = [int(i) for i in (data.get("indices") or [])]
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "indices 格式错误"}), 400
    path = _latest_ai_draft(kind)
    if not path or not indices:
        return jsonify({"ok": False, "error": "缺少草稿或未选中任何条目"}), 400
    try:
        payload = ai_suggest.load_draft(path)
        items = payload.get("items") or []
        chosen = [items[i] for i in indices if 0 <= i < len(items)]
        if not chosen:
            return jsonify({"ok": False, "error": "选中的条目无效"}), 400
        if kind == "alt":
            results = ai_suggest.apply_alt(cfg, chosen, dry_run=False)
        elif kind == "meta":
            results = ai_suggest.apply_meta(cfg, chosen, dry_run=False,
                                            proxies=core.proxy_from_config(cfg))
        else:
            return jsonify({"ok": False, "error": "kind 仅支持 alt / meta"}), 400
        payload["apply_results"] = results
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                        encoding="utf-8")
        # 已应用的状态名兼容历史值（applied / applied_verified / applied_verify_*）
        ok = sum(1 for r in results
                 if r.get("ok") and str(r.get("status") or "").startswith("applied"))
        warn = sum(1 for r in results
                   if not r.get("ok") and str(r.get("status") or "").startswith("applied"))
        bad = len(results) - ok - warn
        return jsonify({"ok": True, "stats": {"ok": ok, "warn": warn, "bad": bad},
                        "results": results})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


@app.route("/api/ai-undo", methods=["POST"])
def ai_undo_api():
    """撤销：把选中条目的 current_* 快照写回站点（仅 alt / meta 支持）。

    草稿 items 里的 current_alt / current_description 就是应用前的线上值，
    这里把它们当作 suggested_* 再写回一次，等效于一键还原。
    """
    guard = _demo_guard()
    if guard:
        return guard
    cfg = load_config()
    data = request.get_json(force=True, silent=True) or {}
    kind = data.get("kind") or ""
    try:
        indices = [int(i) for i in (data.get("indices") or [])]
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "indices 格式错误"}), 400
    path = _latest_ai_draft(kind)
    if not path or not indices:
        return jsonify({"ok": False, "error": "缺少草稿或未选中任何条目"}), 400
    try:
        payload = ai_suggest.load_draft(path)
        items = payload.get("items") or []
        chosen = [items[i] for i in indices if 0 <= i < len(items)]
        if not chosen:
            return jsonify({"ok": False, "error": "选中的条目无效"}), 400
        if kind == "alt":
            skip = [it for it in chosen if not (it.get("current_alt") or "").strip()]
            undo_items = [{"image_id": it.get("image_id"),
                           "product_id": it.get("product_id"),
                           "src": it.get("src"),
                           "suggested_alt": (it.get("current_alt") or "").strip()}
                          for it in chosen if (it.get("current_alt") or "").strip()]
        elif kind == "meta":
            skip = [it for it in chosen if not (it.get("current_description") or "").strip()]
            undo_items = [dict(it, suggested_description=(it.get("current_description") or "").strip())
                          for it in chosen if (it.get("current_description") or "").strip()]
        else:
            return jsonify({"ok": False, "error": "kind 仅支持 alt / meta"}), 400
        if kind == "alt":
            results = ai_suggest.apply_alt(cfg, undo_items, dry_run=False)
        else:
            results = ai_suggest.apply_meta(cfg, undo_items, dry_run=False,
                                            proxies=core.proxy_from_config(cfg))
        # 空快照（原文本来就为空）明确告知，不静默丢弃
        skip_note = {"ok": False, "status": "skipped",
                     "error": "原文为空，无法还原（站点接口不接受空值）"}
        if kind == "alt":
            for it in skip:
                skip_note.update(image_id=it.get("image_id"), product_id=it.get("product_id"))
                results.append(dict(skip_note))
        else:
            for it in skip:
                skip_note.update(type=it.get("type"), id=it.get("id"), url=it.get("url"))
                results.append(dict(skip_note))
        payload["undo_results"] = results
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                        encoding="utf-8")
        ok = sum(1 for r in results
                 if r.get("ok") and str(r.get("status") or "").startswith("applied"))
        warn = sum(1 for r in results
                   if not r.get("ok") and str(r.get("status") or "").startswith("applied"))
        bad = len(results) - ok - warn
        return jsonify({"ok": True, "stats": {"ok": ok, "warn": warn, "bad": bad},
                        "results": results})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


@app.route("/api/ai-content-inventory", methods=["POST"])
def ai_content_inventory_api():
    """内容盘点（只读）：主题聚类 + 合并候选 + GSC 漏斗。"""
    cfg = load_config()
    data = request.get_json(force=True, silent=True) or {}
    urls_file = Path(str(data.get("urls_file") or "data/published_urls.txt"))
    if not urls_file.is_absolute():
        urls_file = BASE_DIR / urls_file
    try:
        urls = [l.strip() for l in urls_file.read_text(encoding="utf-8").splitlines()
                if l.strip() and not l.strip().startswith("#")]
        payload = ai_suggest.run_inventory(
            cfg, urls, limit=int(data.get("limit") or 0),
            proxies=core.proxy_from_config(cfg))
        path = ai_suggest.save_draft("inventory", payload)
        return jsonify({"ok": True, "draft": str(path), "stats": payload["stats"],
                        "clusters": payload["clusters"],
                        "merge_candidates": payload["merge_candidates"],
                        "heuristic_dupes": payload["heuristic_dupes"],
                        "errors": payload["errors"]})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


# ---------- 更新队列（旧文更新闭环：inventory/回填诊断 → 待办清单） ----------

@app.get("/api/update-queue")
def api_update_queue():
    """读取旧文更新队列（data/update_queue.json，只读）。"""
    return jsonify(core.load_update_queue())


@app.post("/api/update-queue")
def api_update_queue_add():
    """加入更新队列：{items:[{url, reason}]} 或 {url, reason}。"""
    body = request.get_json(force=True, silent=True) or {}
    items = body.get("items")
    if not items and body.get("url"):
        items = [{"url": body.get("url"), "reason": body.get("reason") or ""}]
    try:
        result = core.add_to_update_queue(items)
        return jsonify({"ok": True, **result})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


@app.post("/api/update-queue/done")
def api_update_queue_done():
    """标记完成：{urls:[...]} 或 {url}。"""
    body = request.get_json(force=True, silent=True) or {}
    urls = body.get("urls") or ([body["url"]] if body.get("url") else [])
    try:
        return jsonify({"ok": True, **core.mark_queue_done(urls)})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


# ---------- 🔁 旧文更新工作台（AI 修订稿；人工核对后才落 WP 草稿） ----------

@app.route("/api/update-draft", methods=["POST"])
def update_draft_api():
    guard = _demo_guard()
    if guard:
        return guard
    cfg = load_config()
    ai = core.resolve_ai_config(cfg)
    if not ai["api_key"]:
        return jsonify({"error": f"请先在「配置」页填写 {ai['name']} API Key"}), 400
    data = request.get_json(force=True) or {}
    url = (data.get("url") or "").strip()
    if not url:
        return jsonify({"error": "缺少 url"}), 400
    try:
        payload = update_assist.build_update_draft(
            url, cfg, (data.get("reason") or "").strip())
        saved = update_assist.save_draft(payload)
        return jsonify({"ok": True, **saved, "draft": payload})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


@app.route("/api/update-drafts", methods=["GET"])
def update_drafts_api():
    return jsonify({"ok": True, "drafts": update_assist.list_drafts()})


@app.route("/api/update-draft/view", methods=["GET"])
def update_draft_view_api():
    """返回某修订稿的 Markdown 全文（供面板对比预览）。"""
    path = (request.args.get("path") or "").strip()
    dp = Path(path)
    if not dp.is_absolute():
        dp = BASE_DIR / path
    if not dp.exists():
        return jsonify({"error": f"找不到草稿: {path}"}), 404
    try:
        d = json.loads(dp.read_text(encoding="utf-8"))
        return jsonify({"ok": True, "title": d.get("title", ""), "url": d.get("url", ""),
                        "draft_md": d.get("draft_md", ""),
                        "original_html_len": d.get("original_html_len", 0),
                        "created_at": d.get("created_at", "")})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


@app.route("/api/update-draft/publish", methods=["POST"])
def update_draft_publish_api():
    """把修订稿写回原 WP 条目为 draft（不直接发布）。"""
    guard = _demo_guard()
    if guard:
        return guard
    cfg = load_config()
    data = request.get_json(force=True) or {}
    path = (data.get("draft") or "").strip()
    if not path:
        return jsonify({"error": "缺少 draft"}), 400
    dp = Path(path)
    if not dp.is_absolute():
        dp = BASE_DIR / path
    if not dp.exists():
        return jsonify({"error": f"找不到草稿: {path}"}), 404
    try:
        res = update_assist.publish_as_draft(str(dp), cfg)
        return jsonify(res)
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


# ---------- 🎯 行动队列（统一待办流：聚合各模块「下一步」） ----------
# 列表为只读聚合；run 仅两个低风险本地/幂等操作（queue_add、submit_sitemap）；
# AI 草稿写回、发布等动作仍走原有面板入口（人工核对铁律不变）。

@app.route("/api/actions", methods=["GET"])
def api_actions():
    """当前待处理动作列表（按优先级排序，已处理的不再出现）。"""
    try:
        return jsonify({"ok": True, "actions": action_queue.collect_actions()})
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500


@app.route("/api/actions/run", methods=["POST"])
def api_action_run():
    """执行一个动作（op=queue_add | submit_sitemap），成功后自动标记完成。"""
    guard = _demo_guard()
    if guard:
        return guard
    cfg = load_config()
    body = request.get_json(force=True, silent=True) or {}
    aid = str(body.get("id") or "")
    act = next((a for a in action_queue.collect_actions() if a["id"] == aid), None)
    if not act:
        return jsonify({"ok": False, "error": "动作不存在或已完成"}), 400
    op = (act.get("payload") or {}).get("op")
    try:
        if op == "queue_add":
            result = core.add_to_update_queue(act["payload"].get("items") or [])
        elif op == "submit_sitemap":
            site_url, cred_path, proxies = _gsc_paths(cfg)
            if not core.gsc_creds_available(cred_path):
                return jsonify({"ok": False, "error":
                                "缺少 GSC 凭据（OAuth token 或服务账号文件均不存在），"
                                "请先在配置页完成 GSC 授权"}), 400
            result = core.submit_site_sitemap_to_gsc(
                site_url, cred_path, wp_url=cfg.get("wp_url"), proxies=proxies)
        else:
            return jsonify({"ok": False, "error": f"不支持的动作类型：{op}"}), 400
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500
    action_queue.mark_done(aid)
    return jsonify({"ok": True, "result": result})


@app.route("/api/actions/done", methods=["POST"])
def api_action_done():
    """把动作标记为已处理（用户主动「不再显示」，不执行任何操作）。"""
    body = request.get_json(force=True, silent=True) or {}
    aid = str(body.get("id") or "")
    if not aid:
        return jsonify({"ok": False, "error": "缺少动作 id"}), 400
    action_queue.mark_done(aid)
    return jsonify({"ok": True})


@app.route("/api/wc-audit", methods=["POST"])
def wc_audit():
    """WooCommerce 产品审计：slug/描述/主图/属性/尺码/品牌 + 重复 slug。

    需要 config.json 填 wc_consumer_key / wc_consumer_secret；缺失时给出明确提示。
    """
    cfg = load_config()
    data = request.get_json(force=True)
    status = data.get("status") or "any"
    brand = (data.get("brand") or "").strip()
    try:
        limit = int(data.get("limit") or 0)
    except (TypeError, ValueError):
        limit = 0
    try:
        products = core.wc_list_products(
            cfg, proxies=core.proxy_from_config(cfg), status=status)
    except Exception as e:
        return jsonify({"error": core.friendly_error(e)}), 500
    if brand:
        products = [p for p in products
                    if brand.lower() in (p.get("name") or "").lower()]
    if limit > 0:
        products = products[:limit]
    out = core.wc_audit_products(products, brand_allow=cfg.get("wc_brand"))
    return jsonify({"ok": True, "status": status, **out})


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


@app.route("/api/dashboard", methods=["GET"])
def dashboard():
    """总览驾驶舱：通道就绪度 + 最近产出 + 下一步建议（状态机）。"""
    cfg = load_config()

    def _has(*keys):
        return all(str(cfg.get(k) or "").strip() for k in keys)

    serp_ready = bool(str(cfg.get("serp_provider") or "").strip()) and (
        str(cfg.get("serper_api_key") or "").strip()
        or str(cfg.get("serpbase_api_key") or "").strip())
    channels = [
        {"name": "SERP 数据源（①采集）", "ready": bool(serp_ready)},
        {"name": "AI 模型（③生成 / ⑨建议）", "ready": _has("ai_provider")},
        {"name": "WordPress（④发布）", "ready": _has("wp_url", "wp_user", "wp_app_password")},
        {"name": "GSC（⑤收录）", "ready": bool(str(cfg.get("gsc_credentials_path") or "").strip()
                                          or cfg.get("google_oauth_token_path"))},
        {"name": "WooCommerce（⑩审计）", "ready": _has("wc_consumer_key", "wc_consumer_secret")},
    ]

    data_dir = DATA_DIR
    artifacts = {"pipelines": [], "latest_report": None, "scored": [],
                 "drafts": {}, "published_count": 0}
    pipe_root = data_dir / "pipeline"
    if pipe_root.exists():
        dirs = sorted((d for d in pipe_root.glob("*") if d.is_dir()), reverse=True)[:5]
        artifacts["pipelines"] = [d.name for d in dirs]
        if dirs and (dirs[0] / "pipeline_report.md").exists():
            artifacts["latest_report"] = str(dirs[0] / "pipeline_report.md")
    try:
        scored = core.find_scored_candidates()
    except Exception:
        scored = []
    artifacts["scored"] = [{"file": str(p), "mtime": p.stat().st_mtime}
                           for p in scored[:5]]
    draft_dir = data_dir / "ai_suggest"
    if draft_dir.exists():
        for kind in ("alt", "meta", "inventory"):
            artifacts["drafts"][kind] = len(list(draft_dir.glob(f"{kind}_*.json")))
    pu = data_dir / "published_urls.txt"
    if pu.exists():
        artifacts["published_count"] = sum(
            1 for l in pu.read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.lstrip().startswith("#"))

    actions = []
    if not serp_ready:
        actions.append({"label": "配置 SERP 数据源，开始第一次采集", "tab": "config",
                        "reason": "采集必备，最少只需 provider + 任一 Key"})
    else:
        actions.append({"label": "① 采集新一批关键词的 SERP", "tab": "collect",
                        "reason": "数据源已就绪"})
    if not _has("ai_provider"):
        actions.append({"label": "配置 AI 模型（③生成 / ⑨建议需要）", "tab": "config",
                        "reason": "缺 ai_provider"})
    if any(artifacts["drafts"].values()):
        n = sum(artifacts["drafts"].values())
        actions.append({"label": f"核对并应用 {n} 份 AI 草稿", "tab": "ai",
                        "reason": "面板内逐条勾选即可写回"})
    if artifacts["latest_report"]:
        actions.append({"label": f"查看流水线报告（{artifacts['pipelines'][0]}）",
                        "tab": "files", "reason": "收录 / 回填结果"})
    if artifacts["published_count"]:
        actions.append({"label": "⑤ 收录检查与效果回填", "tab": "index",
                        "reason": f"已登记 {artifacts['published_count']} 个 URL"})

    counts = {"ready": 0, "missing": 0, "pending": 0, "unknown": 0, "deferred": 0}
    try:
        counts = core.setup_status(cfg).get("counts", counts)
    except Exception:
        pass
    return jsonify({"ok": True, "channels": channels, "artifacts": artifacts,
                    "actions": actions[:4], "setup_counts": counts})


@app.route("/api/review-tips", methods=["GET"])
def review_tips():
    """从最近一次流水线报告提取「需要人工处理」清单（总控台复盘提示）。

    定位与解析统一走 action_queue（行动队列共用同一份逻辑，避免两处漂移）。
    """
    report = action_queue.latest_report_path()
    if not report:
        return jsonify({"ok": True, "report": None, "tips": []})
    tips = action_queue.parse_report_tips(report)
    return jsonify({"ok": True, "report": str(report), "tips": tips})


# ---------- 示例模式（免密钥体验：只读演示，写站点操作一律拒绝） ----------
DEMO_DIR = DATA_DIR / "pipeline" / "manual-demo"


@app.route("/api/demo", methods=["GET"])
def demo_state():
    return jsonify({"ok": True, "demo": bool(load_config().get("demo_mode"))})


@app.route("/api/demo", methods=["POST"])
def demo_toggle():
    cfg = load_config()
    on = bool((request.get_json(force=True, silent=True) or {}).get("on"))
    cfg["demo_mode"] = on
    save_config(cfg)
    return jsonify({"ok": True, "demo": on})


def _demo_guard():
    """示例模式下写站点类操作一律拒绝（防止演示误写真实数据）。"""
    if load_config().get("demo_mode"):
        return jsonify({"ok": False, "error": "示例模式已开启：为避免误写真实站点，写回/发布类操作已停用。请先在顶部退出示例模式。"}), 403
    return None


# ---------- GSC OAuth 浏览器授权（免手工 CLI / credentials.json） ----------
# 流程：配置页点「浏览器授权」→ 后端用 data/google-oauth-client.json 生成
# 授权 URL（redirect 回本机 5000）→ 用户在新窗口登录 Google 并允许 →
# callback 用 code 换 token → 写入 data/google-oauth-token.json。
# 无 request 上下文时的回落值；Web 流程一律用 _gsc_redirect_uri() 动态构造
GSC_OAUTH_REDIRECT = "http://127.0.0.1:5000/api/gsc/oauth/callback"


def _gsc_redirect_uri():
    """回调地址跟随实际监听端口。

    桌面版在 5000 被占时会自动顺延（如 5001），固定端口的回调会让授权
    回跳断掉。Google 对 installed（桌面）客户端的 loopback 重定向允许端口
    可变（http://127.0.0.1:<port>/...），因此按 request.host_url 构造即可；
    若未来改用 web 类型 OAuth 客户端，需在 Cloud Console 精确注册每个回调。
    """
    return request.host_url.rstrip("/") + "/api/gsc/oauth/callback"


def _gsc_oauth_client_path(cfg):
    p = Path(str(cfg.get("gsc_oauth_client_path")
                 or cfg.get("google_oauth_client_path")
                 or "data/google-oauth-client.json"))
    if not p.is_absolute():
        p = BASE_DIR / p
    return p


# 一次授权覆盖全部 Google 通道；少一个 scope，对应功能会 403（与
# scripts/google_oauth_setup.py 的 SCOPES 保持一致）。
GSC_OAUTH_SCOPES = [
    "https://www.googleapis.com/auth/webmasters",          # GSC 完整（含 sitemap 提交）
    "https://www.googleapis.com/auth/indexing",            # 请求编入索引
    "https://www.googleapis.com/auth/analytics.readonly",  # GA4 / UA 报表只读
]

# PKCE code_verifier 暂存：state -> (时间戳, verifier)。OAuth state 本身
# 由 Google 原样回传，用它做键即可，不需要 Flask session（避免配置
# secret_key）。仅驻内存，重启即清空，重新点「浏览器授权」即可。
_GSC_PKCE_VERIFIERS = {}
_GSC_PKCE_TTL = 1800  # 秒，过期清理防内存缓慢增长


def _pkce_new_verifier():
    """生成 PKCE code_verifier / code_challenge（S256，base64url 去填充）。"""
    import base64
    import hashlib
    import secrets

    verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode("ascii")
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest()
    ).rstrip(b"=").decode("ascii")
    return verifier, challenge


def _pkce_pop_verifier(state):
    if not state:
        return ""
    now = time.time()
    for k in [k for k, (ts, _) in _GSC_PKCE_VERIFIERS.items() if now - ts > _GSC_PKCE_TTL]:
        _GSC_PKCE_VERIFIERS.pop(k, None)
    entry = _GSC_PKCE_VERIFIERS.pop(state, None)
    return entry[1] if entry else ""


@app.route("/api/gsc/oauth/start", methods=["POST"])
def gsc_oauth_start():
    cfg = load_config()
    client = _gsc_oauth_client_path(cfg)
    if not client.exists():
        return jsonify({"ok": False, "error": (
            f"未找到 OAuth 客户端凭据 {client.name}。请到 Google Cloud → API 和服务 → 凭据 "
            "→ 创建 OAuth 客户端 ID（类型选「桌面应用」）→ 下载 JSON 放入该文件；"
            "随后再点「浏览器授权」。")}), 400
    try:
        from google_auth_oauthlib.flow import Flow

        verifier, challenge = _pkce_new_verifier()
        flow = Flow.from_client_secrets_file(
            str(client),
            scopes=GSC_OAUTH_SCOPES,
            redirect_uri=_gsc_redirect_uri())
        url, state = flow.authorization_url(
            access_type="offline", prompt="consent",
            include_granted_scopes="true",
            code_challenge=challenge,
            code_challenge_method="S256")
        _GSC_PKCE_VERIFIERS[state] = (time.time(), verifier)
        return jsonify({"ok": True, "url": url})
    except Exception as e:
        return jsonify({"ok": False, "error": core.friendly_error(e)}), 500


@app.route("/api/gsc/oauth/callback")
def gsc_oauth_callback():
    from html import escape as _esc

    code = request.args.get("code")
    err = request.args.get("error")
    page = lambda ok, msg: (
        f"<!doctype html><meta charset='utf-8'><body style='font-family:sans-serif;"
        f"max-width:560px;margin:60px auto;text-align:center'>"
        f"<h3>{'✓ 授权成功' if ok else '✗ 授权失败'}</h3><p>{_esc(msg)}</p>"
        f"<p style='color:#888'>可以关闭此页面，回到工具窗口。</p></body>")
    if err or not code:
        return page(False, err or "未收到授权码"), 400
    try:
        cfg = load_config()
        client = _gsc_oauth_client_path(cfg)
        from google_auth_oauthlib.flow import Flow

        # 回传同一 code_verifier，否则 Google 报 invalid_grant: Missing code verifier
        verifier = _pkce_pop_verifier(request.args.get("state"))
        flow = Flow.from_client_secrets_file(
            str(client),
            scopes=GSC_OAUTH_SCOPES,
            redirect_uri=_gsc_redirect_uri())
        flow.fetch_token(code=code, code_verifier=verifier)
        creds = flow.credentials
        out = DATA_DIR / "google-oauth-token.json"
        out.write_text(creds.to_json(), encoding="utf-8")
        return page(True, f"token 已保存到 {out}")
    except Exception as e:
        return page(False, core.friendly_error(e)), 500


# ---------- 长任务 Job（进度轮询） ----------
# Web 端的生成/AI 建议调用从「同步阻塞」改为「提交 job + 前端轮询」，
# 避免几十秒内按钮只有「运行中…」的黑盒体验。job 存内存，重启即失效（仅用于展示进度）。
JOBS = {}
JOB_TTL = 3600  # 秒


def _job_new(label):
    jid = uuid.uuid4().hex[:12]
    JOBS[jid] = {"id": jid, "label": label, "state": "running",
                 "progress": 0, "message": "排队中…",
                 "result": None, "error": None, "ts": time.time()}
    return jid


def _job_update(jid, progress=None, message=None, state=None,
                result=None, error=None):
    j = JOBS.get(jid)
    if not j:
        return
    if progress is not None:
        j["progress"] = max(0, min(100, int(progress)))
    if message is not None:
        j["message"] = message
    if state:
        j["state"] = state
    if result is not None:
        j["result"] = result
    if error is not None:
        j["error"] = error


def _job_cleanup():
    now = time.time()
    for jid in [k for k, v in JOBS.items()
                if now - v.get("ts", 0) > JOB_TTL]:
        JOBS.pop(jid, None)


def _job_run(jid, fn):
    def work():
        try:
            res = fn(lambda p, m: _job_update(jid, p, m))
            _job_update(jid, 100, "完成", state="done", result=res)
        except Exception as e:
            _job_update(jid, state="failed", error=core.friendly_error(e))

    threading.Thread(target=work, daemon=True).start()


@app.route("/api/job/<jid>", methods=["GET"])
def job_status(jid):
    _job_cleanup()
    j = JOBS.get(jid)
    if not j:
        return jsonify({"ok": False, "error": "任务不存在或已过期"}), 404
    return jsonify({"ok": True, **{k: j[k] for k in
                                  ("id", "label", "state", "progress",
                                   "message", "result", "error")}})


@app.route("/api/generate-async", methods=["POST"])
def generate_async():
    cfg = load_config()
    data = request.get_json(force=True, silent=True) or {}
    jid = _job_new("文章生成")

    def fn(on_progress):
        if cfg.get("demo_mode"):
            on_progress(60, "示例模式：使用预置文章")
            md = (
                "# Example Article (Demo Mode)\n\n"
                "This is a sample draft shown because **demo mode** is ON. "
                "No AI call was made and nothing was written to any site.\n\n"
                "## What you would get normally\n\n"
                "- A 1200–1800 word English article for the Google blog channel, "
                "with H2 sections, FAQ and CTA;\n"
                "- Or a short post / answer for Facebook / Reddit / Quora channels.\n\n"
                "Exit demo mode (top banner) and configure an AI provider to generate real articles.")
            return {"ok": True, "markdown": md, "file": None,
                    "channel": data.get("channel") or core.DEFAULT_CHANNEL,
                    "demo": True}
        ai = core.resolve_ai_config(cfg)
        if not ai["api_key"]:
            raise RuntimeError(f"请先在「配置」页填写 {ai['name']} API Key")
        on_progress(10, "AI 正在生成文章…")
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
        on_progress(90, "保存草稿…")
        out = DATA_DIR / "article_draft.md"
        out.write_text(md, encoding="utf-8")
        return {"ok": True, "markdown": md, "file": out.name,
                "channel": data.get("channel") or core.DEFAULT_CHANNEL}

    _job_run(jid, fn)
    return jsonify({"ok": True, "job_id": jid})


@app.route("/api/ai-alt-suggest-async", methods=["POST"])
def ai_alt_suggest_async():
    cfg = load_config()
    data = request.get_json(force=True, silent=True) or {}
    jid = _job_new("alt 建议")

    def fn(on_progress):
        if cfg.get("demo_mode"):
            on_progress(60, "示例模式：无预置 alt 数据，返回空汇总")
            return {"ok": True, "demo": True, "draft": None,
                    "stats": {"products": 0, "images": 0, "issues": 0,
                              "suggestions": 0, "errors": 0},
                    "items": [], "errors": []}
        payload = ai_suggest.run_alt(
            cfg, status=data.get("status", "publish"),
            only_missing=not bool(data.get("all_weak")),
            limit=int(data.get("limit") or 0),
            proxies=core.proxy_from_config(cfg),
            on_progress=on_progress)
        path = ai_suggest.save_draft("alt", payload)
        return {"ok": True, "draft": str(path), "stats": payload["stats"],
                "items": payload["items"], "errors": payload["errors"]}

    _job_run(jid, fn)
    return jsonify({"ok": True, "job_id": jid})


@app.route("/api/ai-meta-suggest-async", methods=["POST"])
def ai_meta_suggest_async():
    cfg = load_config()
    data = request.get_json(force=True, silent=True) or {}
    types = tuple(t.strip() for t in str(data.get("types") or
                                          "post,page,product").split(",") if t.strip())
    jid = _job_new("meta 建议")

    def fn(on_progress):
        if cfg.get("demo_mode"):
            on_progress(60, "示例模式：载入预置草稿")
            p = DEMO_DIR / "meta_demo_draft.json"
            payload = json.loads(p.read_text(encoding="utf-8"))
            return {"ok": True, "demo": True, "draft": str(p),
                    "stats": payload["stats"], "items": payload["items"],
                    "errors": payload.get("errors") or []}
        payload = ai_suggest.run_meta(
            cfg, types=types, limit=int(data.get("limit") or 0),
            check_html=not bool(data.get("no_html")),
            proxies=core.proxy_from_config(cfg),
            on_progress=on_progress)
        path = ai_suggest.save_draft("meta", payload)
        return {"ok": True, "draft": str(path), "stats": payload["stats"],
                "items": payload["items"], "errors": payload["errors"]}

    _job_run(jid, fn)
    return jsonify({"ok": True, "job_id": jid})


@app.route("/api/scored-latest", methods=["GET"])
def scored_latest():
    """最新评分表预览：选题/渠道/关键词（解析自来源）/按已填维度重算的得分与优先级。

    用途：②面板展示已评分选题，一键把某行填入③生成（不必手抄 topic/keyword）。
    """
    f = core.find_scored_file()
    if not f:
        return jsonify({"ok": True, "file": None, "rows": []})
    import pandas as pd
    df = pd.read_excel(f)
    rows = []
    for i, r in df.iterrows():
        topic = str(r.get("topic") or "").strip()
        if not topic:
            continue
        src = str(r.get("source") or "")
        kw = src.split(":", 1)[-1].strip() if ":" in src else ""
        filled = 0
        total = 0.0
        complete = True
        for name, w in core.SCORE_COLS:
            v = r.get(name)
            if isinstance(v, (int, float)) and not pd.isna(v):
                filled += 1
                total += float(w) * float(v)
            else:
                complete = False
        rows.append({
            "i": int(i), "topic": topic,
            "channel": str(r.get("渠道") or "").strip(),
            "keyword": kw,
            "score": round(total, 2) if complete else None,
            "band": ("P1" if total >= 4 else "P2" if total >= 3 else "P3") if complete else None,
            "filled": filled, "total": len(core.SCORE_COLS),
        })
    return jsonify({"ok": True, "file": str(f), "rows": rows})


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
    if not name:
        return jsonify({"error": "invalid filename"}), 400
    # 随包手册等文档放在 docs/（只读资源区）；其余一律从可写数据区 data/ 取
    if name.startswith("docs/"):
        base = RESOURCE_DIR.resolve()
        target = (base / name).resolve()
        if not str(target).startswith(str(base)):
            return jsonify({"error": "invalid filename"}), 400
        return send_from_directory(str(base), name, as_attachment=True)
    if "/" in name or "\\" in name or ".." in name:
        return jsonify({"error": "invalid filename"}), 400
    return send_from_directory(str(DATA_DIR), name, as_attachment=True)


@app.route("/api/logs", methods=["GET"])
def api_logs():
    """聚合运行日志尾部（app.log / watchdog.log），供「帮助 → 运行日志」查看排障。"""
    try:
        n = min(max(int(request.args.get("n", 80) or 80), 10), 500)
    except ValueError:
        n = 80
    out = {}
    for label, p in (("app", LOG_FILE), ("watchdog", LOG_DIR / "watchdog.log")):
        entry = {"file": str(p)}
        try:
            if p.exists():
                lines = p.read_text(encoding="utf-8", errors="replace").splitlines()[-n:]
            else:
                lines = []
        except Exception as e:
            lines = []
            entry["error"] = str(e)
        entry["lines"] = lines
        out[label] = entry
    return jsonify(out)


# ---------- ⑰ Reddit 增长（清单/草稿，一律不自动写回站点/发帖） ----------

def _reddit_read_lines(rel):
    p = Path(rel)
    if not p.is_absolute():
        p = DATA_DIR.parent / p
    return [l.strip() for l in p.read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.strip().startswith("#")]


@app.route("/api/reddit/latest", methods=["GET"])
def reddit_latest():
    """列出 data/reddit 下最近产物（新→旧），供面板直接展示。"""
    def brief(kind):
        out = []
        for f in reddit_growth.list_outputs(kind, limit=5):
            try:
                d = json.loads(Path(f).read_text(encoding="utf-8"))
            except Exception:
                continue
            stats = d.get("stats") or {}
            out.append({"file": Path(f).name, "path": str(f),
                        "generated_at": d.get("generated_at", ""),
                        "kind": d.get("kind", ""), "stats": stats,
                        "items": (d.get("items") or [])[:30]})
        return out
    journal_urls = []
    try:
        pu = _reddit_read_lines("data/published_urls.txt")
        journal_urls = [u for u in pu if "/journal/" in u][:5]
    except OSError:
        pass
    return jsonify({"ok": True, "prospects": brief("prospects_"),
                    "titles": brief("reddit_titles_"), "replies": brief("reddit_replies_"),
                    "audits": brief("citation_audit_"),
                    "post_drafts": brief("reddit_post_draft_"),
                    "journal_urls": journal_urls})


@app.route("/api/reddit/prospects", methods=["POST"])
def reddit_prospects_api():
    cfg = load_config()
    data = request.get_json(force=True, silent=True) or {}
    jid = _job_new("Reddit 候选帖采集")

    def fn(on_progress):
        if cfg.get("demo_mode"):
            return {"ok": True, "demo": True, "draft": None,
                    "stats": {"raw": 0, "unique": 0, "relevant": 0,
                              "kept": 0, "errors": 0},
                    "items": []}
        qlist = None
        if data.get("queries_file"):
            qlist = _reddit_read_lines(data["queries_file"])
        payload = reddit_growth.run_prospects(
            cfg, queries=qlist, limit=int(data.get("limit") or 30),
            proxies=core.proxy_from_config(cfg), on_progress=on_progress)
        path = reddit_growth.save_json("prospects", payload)
        return {"ok": True, "draft": str(path), "stats": payload["stats"],
                "items": payload["items"][:30], "errors": payload["errors"]}

    _job_run(jid, fn)
    return jsonify({"ok": True, "job_id": jid})


@app.route("/api/reddit/titles", methods=["POST"])
def reddit_titles_api():
    cfg = load_config()
    data = request.get_json(force=True, silent=True) or {}
    jid = _job_new("Reddit 标题改写")

    def fn(on_progress):
        if cfg.get("demo_mode"):
            return {"ok": True, "demo": True, "draft": None,
                    "stats": {"urls": 0, "ok": 0, "errors": 0}, "items": []}
        urls = []
        if data.get("urls"):
            # 面板传入多行 textarea：每行一条 URL（忽略空行与 # 注释）
            urls = [l.strip() for l in str(data["urls"]).splitlines()
                    if l.strip() and not l.strip().startswith("#")]
        elif data.get("urls_file"):
            urls = _reddit_read_lines(data["urls_file"])
        else:
            urls = _reddit_read_lines("data/published_urls.txt")
        payload = reddit_growth.run_title_rewrites(
            cfg, urls, limit=int(data.get("limit") or 0),
            proxies=core.proxy_from_config(cfg), on_progress=on_progress)
        path = reddit_growth.save_json("reddit_titles", payload)
        return {"ok": True, "draft": str(path), "stats": payload["stats"],
                "items": payload["items"], "errors": payload["errors"]}

    _job_run(jid, fn)
    return jsonify({"ok": True, "job_id": jid})


@app.route("/api/reddit/reply", methods=["POST"])
def reddit_reply_api():
    cfg = load_config()
    data = request.get_json(force=True, silent=True) or {}
    src = data.get("prospects_file") or ""
    p = Path(src)
    if not p.is_absolute():
        p = DATA_DIR.parent / src
    jid = _job_new("Reddit 回复草稿")

    def fn(on_progress):
        if cfg.get("demo_mode"):
            return {"ok": True, "demo": True, "draft": None, "items": []}
        d = json.loads(p.read_text(encoding="utf-8"))
        payload = reddit_growth.run_reply_drafts(
            cfg, d.get("items") or [], top_n=int(data.get("top") or 3))
        path = reddit_growth.save_json("reddit_replies", payload)
        return {"ok": True, "draft": str(path), "items": payload["items"]}

    _job_run(jid, fn)
    return jsonify({"ok": True, "job_id": jid})


@app.route("/api/reddit/post-draft", methods=["POST"])
def reddit_post_draft_api():
    cfg = load_config()
    data = request.get_json(force=True, silent=True) or {}
    jid = _job_new("Reddit 首帖草稿")

    def fn(on_progress):
        if cfg.get("demo_mode"):
            return {"ok": True, "demo": True, "draft": None, "post": {}}
        draft = reddit_growth.build_post_draft(
            cfg, data.get("source", ""), subreddit=data.get("subreddit", ""),
            mode=data.get("mode") or "link", campaign=data.get("campaign", ""),
            proxies=core.proxy_from_config(cfg))
        if data.get("register"):
            try:
                reddit_growth.register_post_draft(draft, status="待发")
                draft["registered"] = True
            except Exception as e:
                draft["registered"] = False
                draft["register_error"] = core.friendly_error(e)
        path = reddit_growth.save_json("reddit_post_draft", draft)
        return {"ok": True, "draft": str(path), "post": draft}

    _job_run(jid, fn)
    return jsonify({"ok": True, "job_id": jid})


@app.route("/api/reddit/audit", methods=["POST"])
def reddit_audit_api():
    cfg = load_config()
    data = request.get_json(force=True, silent=True) or {}
    urls = _reddit_read_lines(data.get("urls_file") or "data/published_urls.txt")
    jid = _job_new("引用审计")

    def fn(on_progress):
        payload = reddit_growth.audit_citations(
            urls, proxies=core.proxy_from_config(cfg))
        path = reddit_growth.save_json("citation_audit", payload)
        return {"ok": True, "draft": str(path), "stats": payload["stats"],
                "items": payload["items"]}

    _job_run(jid, fn)
    return jsonify({"ok": True, "job_id": jid})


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
    import argparse

    ap = argparse.ArgumentParser(description="AI-SEO工具 Web 服务")
    ap.add_argument("--port", type=int, default=5000,
                    help="监听端口（默认 5000；被占用建议改用 desktop.py 自动顺延）")
    args = ap.parse_args()
    port = args.port
    _wait_port_free(port)
    runtime_paths.write_port_state(port, os.getpid())
    try:
        app.run(host="127.0.0.1", port=port, debug=False)
    finally:
        runtime_paths.clear_port_state()
