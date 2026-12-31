"""客户配置档案存储（多客户支持）。

把原本唯一的 ``config.json`` 升级成多客户档案库：

- 每个客户一份完整配置，存放在 ``data/profiles/<name>.json``
- ``data/profiles/active.txt`` 记录当前激活的档案名
- 保存时同步镜像到项目根 ``config.json``，CLI 脚本（scripts/）与 MCP 服务
  仍按老方式读 ``config.json``，无需改造即可继续使用

设计原则（对齐 docs/AGENTS.md 3.7「配置读取不静默吞异常」）：
档案缺失 / 名字非法 / JSON 损坏都明确抛 ProfileError，不静默回落。
"""
import json
import re
from datetime import datetime
from pathlib import Path

import runtime_paths

BASE_DIR = runtime_paths.data_dir()
RESOURCE_DIR = runtime_paths.resource_dir()
PROFILES_DIR = BASE_DIR / "data" / "profiles"
ACTIVE_FILE = PROFILES_DIR / "active.txt"
CONFIG_PATH = BASE_DIR / "config.json"
CONFIG_EXAMPLE = RESOURCE_DIR / "config.example.json"
BACKUPS_DIR = BASE_DIR / "data" / "backups" / "profiles"

DEFAULT_NAME = "default"
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_DOMAIN_RE = re.compile(r"(?:https?://)?(?:sc-domain:)?([A-Za-z0-9.-]+\.[A-Za-z]{2,})")
# 备份文件名：<name>-YYYYmmdd-HHMMSS[-序号].json（名字本身可含 - .）
_BACKUP_RE = re.compile(r"^(.+)-(\d{8}-\d{6}(?:-\d+)?)\.json$")

# 每个档案最多保留的自动备份份数
MAX_BACKUPS_PER_PROFILE = 20

# 列表型字段（导入清洗时保持 list，其余一律字符串化）
LIST_KEYS = {"wp_schema_types"}


class ProfileError(Exception):
    """档案操作错误：不存在 / 名字非法 / 数据损坏等。"""


# ---------- 基础工具 ----------

def _now():
    return datetime.now().isoformat(timespec="seconds")


def valid_name(name):
    return bool(NAME_RE.match(name or ""))


def _slugify(raw):
    """宽松转换：把域名 / URL / 任意文本转成候选档案名（不校验合法性）。"""
    s = (raw or "").strip().lower()
    s = s.replace("https://", "").replace("http://", "").replace("sc-domain:", "")
    s = s.strip("/")
    s = re.sub(r"[^a-z0-9._-]+", "-", s).strip("-.")
    return s


def normalize_name(raw):
    """严格校验用户输入的档案名；非法直接报错，不做静默改写。"""
    s = (raw or "").strip().lower()
    if not s:
        raise ProfileError("档案名不能为空")
    if not valid_name(s):
        raise ProfileError("档案名仅支持字母、数字、点、连字符，且需以字母或数字开头")
    return s


def _domain_of(url_or_site):
    m = _DOMAIN_RE.match((url_or_site or "").strip())
    if not m:
        return ""
    d = m.group(1).lower()
    return d[4:] if d.startswith("www.") else d


def suggest_name(site_url):
    """由站点 URL / sc-domain:xxx 推导默认档案名（如 fitfeverwear.com）。"""
    s = _slugify(_domain_of(site_url))
    if not valid_name(s):
        return ""
    return s


def profile_path(name):
    if not valid_name(name):
        raise ProfileError(f"非法档案名：{name!r}")
    return PROFILES_DIR / f"{name}.json"


def _read_json(path):
    p = Path(path)
    if not p.exists():
        raise ProfileError(f"找不到文件：{p}")
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ProfileError(f"JSON 解析失败：{p}：{e}") from e


def _write_json(path, obj):
    p = Path(path)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def _dedupe_name(name):
    """名字被占用时追加 -2 / -3 …"""
    if not profile_path(name).exists():
        return name
    i = 2
    while profile_path(f"{name}-{i}").exists():
        i += 1
    return f"{name}-{i}"


# ---------- 初始化 / 迁移 ----------

def initialize():
    """确保档案库就绪。

    首次运行时把已有的 config.json（或 config.example.json）迁成第一个档案并激活；
    返回 True 表示本次是「新建默认档案」（供上层决定是否补全 AI Key）。
    """
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    if ACTIVE_FILE.exists():
        return False

    # 有档案但缺激活指针：激活排序最前的一个
    existing = sorted(p.stem for p in PROFILES_DIR.glob("*.json") if p.stem)
    if existing:
        ACTIVE_FILE.write_text(existing[0], encoding="utf-8")
        return False

    src = CONFIG_PATH if CONFIG_PATH.exists() else CONFIG_EXAMPLE
    cfg = {}
    if src.exists():
        try:
            cfg = _read_json(src)
        except ProfileError:
            cfg = {}
    name = suggest_name(cfg.get("wp_url") or cfg.get("gsc_site_url")) or DEFAULT_NAME
    name = _dedupe_name(name)
    save_profile(cfg, name)
    set_active(name)
    return True


# ---------- 读取 / 保存 ----------

def _backup_stamp():
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def name_from_backup(file):
    """从备份文件名解析出档案名。"""
    m = _BACKUP_RE.match(Path(file).name)
    if not m:
        raise ProfileError(f"备份文件名无法识别：{file}")
    name = m.group(1)
    if not valid_name(name):
        raise ProfileError(f"备份对应的档案名非法：{name!r}")
    return name


def backup_profile(name, cfg=None):
    """写一份带时间戳的备份；name 非法 / 档案不存在（且未给内容）时抛 ProfileError。"""
    name = normalize_name(name)
    if cfg is None:
        cfg = _read_json(profile_path(name))
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    fn = f"{name}-{_backup_stamp()}"
    while (BACKUPS_DIR / f"{fn}.json").exists():  # 同秒多次保存避免覆盖
        i = 2
        base = fn
        while (BACKUPS_DIR / f"{base}-{i}.json").exists():
            i += 1
        fn = f"{base}-{i}"
    _write_json(BACKUPS_DIR / f"{fn}.json", cfg)
    prune_backups(name)
    return f"{fn}.json"


def prune_backups(name):
    """只保留每个档案最近 MAX_BACKUPS_PER_PROFILE 份。"""
    files = sorted(
        BACKUPS_DIR.glob(f"{normalize_name(name)}-*.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for p in files[MAX_BACKUPS_PER_PROFILE:]:
        p.unlink()


def list_backups(name=""):
    """备份列表（新→旧）；name 为空返回全部。"""
    out = []
    for p in sorted(BACKUPS_DIR.glob("*.json")):
        try:
            nm = name_from_backup(p.name)
        except ProfileError:
            continue
        if name and nm != normalize_name(name):
            continue
        st = p.stat()
        out.append({
            "file": p.name,
            "name": nm,
            "size": st.st_size,
            "created_at": datetime.fromtimestamp(st.st_mtime).isoformat(timespec="seconds"),
            "active": get_active_name() == nm,
        })
    out.sort(key=lambda x: x["created_at"], reverse=True)
    return out


def restore_backup(file, name="", activate=False):
    """从备份恢复。目标已存在时先自动备份现状，再写入并（可选）启用。"""
    if not file or Path(file).name != file or not file.endswith(".json"):
        raise ProfileError("备份文件名非法")
    cfg = _read_json(BACKUPS_DIR / file)
    if not isinstance(cfg, dict):
        raise ProfileError("备份内容不是 JSON 对象")
    target = normalize_name(name) if name else name_from_backup(file)
    save_profile(sanitize_config(cfg), target)  # 目标已存在时 save_profile 会先自动备份
    if activate:
        set_active(target)
    return target


def get_active_name():
    if not ACTIVE_FILE.exists():
        return ""
    return ACTIVE_FILE.read_text(encoding="utf-8").strip()


def set_active(name):
    if not profile_path(name).exists():
        raise ProfileError(f"档案不存在：{name}")
    ACTIVE_FILE.write_text(name, encoding="utf-8")
    # 切换激活即同步镜像，保证 CLI / MCP 读到的是新当前客户
    _write_json(CONFIG_PATH, _read_json(profile_path(name)))


def load_active():
    """读取当前激活档案；无激活指针时回落旧 config.json（兼容）。"""
    name = get_active_name()
    if name:
        return _read_json(profile_path(name))
    if CONFIG_PATH.exists():
        return _read_json(CONFIG_PATH)
    raise ProfileError("尚未初始化任何客户档案")


def save_active(cfg):
    name = get_active_name()
    if not name:
        raise ProfileError("没有激活的客户档案，无法保存")
    save_profile(cfg, name)


def save_profile(cfg, name):
    """写入档案；仅当它就是当前激活档案（或尚无激活）时才镜像到 config.json。

    这样「创建但未启用」的档案不会把 config.json 冲掉，CLI / MCP 始终读到
    当前客户；切换激活时再由 set_active() 同步镜像。
    覆盖已有档案前，先把旧内容存一份自动备份（data/backups/profiles/）。
    """
    path = profile_path(name)
    if path.exists():
        backup_profile(name)
    _write_json(path, cfg)
    if not get_active_name() or get_active_name() == name:
        _write_json(CONFIG_PATH, cfg)


# ---------- 列举 / 摘要 ----------

def list_profiles():
    active = get_active_name()
    out = []
    for p in sorted(PROFILES_DIR.glob("*.json")):
        item = {
            "name": p.stem,
            "active": p.stem == active,
            "updated_at": datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds"),
            "broken": False,
            "wp_url": "",
            "serp_provider": "",
            "ai_provider": "",
            "modules": [],
        }
        try:
            cfg = _read_json(p)
        except ProfileError:
            item["broken"] = True
            out.append(item)
            continue
        item["wp_url"] = cfg.get("wp_url") or ""
        item["serp_provider"] = cfg.get("serp_provider") or ""
        item["ai_provider"] = cfg.get("ai_provider") or ""
        item["modules"] = _module_summary(cfg)
        out.append(item)
    return out


def _module_summary(cfg):
    """哪些模块已配好（用于切换器/列表展示）。"""
    mods = []
    serp = (cfg.get("serp_provider") or "").lower()
    if serp == "serpbase" and cfg.get("serpbase_api_key"):
        mods.append("①")
    elif serp == "serper" and cfg.get("serper_api_key"):
        mods.append("①")
    ai_keys = ("deepseek_api_key", "u2_flash_api_key", "spark_x26_api_key", "custom_api_key")
    if any(cfg.get(k) for k in ai_keys):
        mods.append("③")
    if cfg.get("wp_user") and cfg.get("wp_app_password"):
        mods.append("④")
    if cfg.get("gsc_site_url") and (cfg.get("gsc_credentials_path") or cfg.get("google_oauth_token_path")):
        mods.append("⑤")
    if cfg.get("psi_api_key") or cfg.get("gcp_sa_credentials"):
        mods.append("⑥")
    if cfg.get("wc_consumer_key") and cfg.get("wc_consumer_secret"):
        mods.append("⑦")
    if cfg.get("fb_page_id") and cfg.get("fb_page_token"):
        mods.append("FB")
    return mods


def describe(name):
    """单个档案详情（原始配置，本地使用）。"""
    return _read_json(profile_path(name))


# ---------- CRUD ----------

def create_profile(name, cfg=None):
    name = normalize_name(name)
    if profile_path(name).exists():
        raise ProfileError(f"档案已存在：{name}")
    save_profile(cfg or {}, name)
    return name


def duplicate_profile(source, new_name=""):
    src_cfg = _read_json(profile_path(source))
    name = _dedupe_name(normalize_name(new_name) if new_name else normalize_name(source))
    save_profile(dict(src_cfg), name)
    return name


def rename_profile(old, new):
    old_path = profile_path(old)
    new_name = normalize_name(new)
    if old == new_name:
        return new_name
    new_path = profile_path(new_name)
    if new_path.exists():
        raise ProfileError(f"档案已存在：{new_name}")
    backup_profile(old)  # 旧名即将消失，留一份快照
    old_path.replace(new_path)
    if get_active_name() == old:
        set_active(new_name)
    return new_name


def delete_profile(name):
    """删除档案：文件移入 _trash/（可恢复），而不是彻底抹掉。"""
    name = normalize_name(name)
    path = profile_path(name)
    remaining = [p.stem for p in PROFILES_DIR.glob("*.json") if p.stem != name]
    if not remaining:
        raise ProfileError("至少需要保留一个客户档案")
    trash = PROFILES_DIR / "_trash"
    trash.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path.replace(trash / f"{name}-{stamp}.json")
    if get_active_name() == name:
        set_active(sorted(remaining)[0])
    return get_active_name()


# ---------- 导入 / 导出 ----------

def export_profile(name):
    cfg = _read_json(profile_path(name))
    return json.dumps(cfg, indent=2, ensure_ascii=False)


def sanitize_config(data):
    """导入清洗：非对象报错；列表字段保持 list，其余字符串化，None 转空串。"""
    if not isinstance(data, dict):
        raise ProfileError("配置文件内容必须是 JSON 对象")
    cfg = {}
    for k, v in data.items():
        if not isinstance(k, str) or not k:
            continue
        if k in LIST_KEYS:
            cfg[k] = v if isinstance(v, list) else ([v] if v else [])
        elif isinstance(v, (dict, list)):
            cfg[k] = json.dumps(v, ensure_ascii=False)
        else:
            cfg[k] = "" if v is None else str(v)
    return cfg


def import_profile(data, name="", activate=False):
    """导入外部配置。name 为空时尝试从 wp_url 推导。"""
    cfg = sanitize_config(data)
    if not name:
        name = suggest_name(cfg.get("wp_url") or cfg.get("gsc_site_url")) or DEFAULT_NAME
    name = normalize_name(name)
    save_profile(cfg, name)
    if activate:
        set_active(name)
    return name


# ---------- License / 订阅字段（总后台 §9.1）----------
# profile 新增三个键：license_mode(off|cloud，默认 off)、license_token(签名许可 JWT)、
# cloud_api_base(授权服务地址，默认 http://127.0.0.1:8070)。运行时逻辑见 telemetry.py。

LICENSE_MODE_KEY = "license_mode"
LICENSE_TOKEN_KEY = "license_token"
CLOUD_API_BASE_KEY = "cloud_api_base"
DEFAULT_CLOUD_API_BASE = "http://127.0.0.1:8070"


def get_license_config(cfg=None):
    """读取许可相关字段；``cfg=None`` 时读当前激活档案。非法 mode 回落 off。"""
    cfg = load_active() if cfg is None else (cfg or {})
    mode = str(cfg.get(LICENSE_MODE_KEY) or "off").strip().lower()
    return {
        "mode": mode if mode in ("off", "cloud") else "off",
        "token": cfg.get(LICENSE_TOKEN_KEY) or "",
        "api_base": cfg.get(CLOUD_API_BASE_KEY) or DEFAULT_CLOUD_API_BASE,
    }


def set_license_fields(cfg, *, token=None, mode=None, api_base=None):
    """写许可字段（None 的键保持不变）；保存由调用方 save_profile/save_active 完成。"""
    if token is not None:
        cfg[LICENSE_TOKEN_KEY] = token
    if mode is not None and mode in ("off", "cloud"):
        cfg[LICENSE_MODE_KEY] = mode
    if api_base is not None:
        cfg[CLOUD_API_BASE_KEY] = api_base
    return cfg
