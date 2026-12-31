"""License 与埋点客户端（清单 §9.1~9.4、§2.6）。

配置（当前激活档案 config_store）：
- ``license_mode`` = ``off``（默认，零感知）| ``cloud``
- ``license_token``：签名许可（EdDSA JWT）
- ``cloud_api_base``：授权服务地址（默认 http://127.0.0.1:8070）

数据文件（均在本工具数据目录 runtime_paths.data_dir()）：
- ``license_state.json``：签名许可缓存（token / claims / 公钥 / grace_until / readonly / verified_at）
- ``telemetry_queue.jsonl``：离线事件队列（断网保留 ≤7 天，flush 成功才删行）

原则：
- **off 模式一切 no-op**（不联网、不读写许可文件、不拦任何流程）——回归红线；
- 所有函数对调用方「永不抛异常」（safe_*），仅 ``ensure_license`` 显式抛 LicenseRequired。
"""
from __future__ import annotations

import base64
import hashlib
import json
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional

import runtime_paths

# 数据文件落在 data/（已被 .gitignore 覆盖）；实例指纹在 data/runtime/instance.json，
# 与 runtime_paths.runtime_state_dir()（端口登记）同目录。
DATA_DIR = Path(runtime_paths.data_dir()) / "data"
STATE_PATH = DATA_DIR / "license_state.json"
QUEUE_PATH = DATA_DIR / "telemetry_queue.jsonl"

QUEUE_MAX_AGE_DAYS = 7          # 断网最长保留
DEFAULT_API_BASE = "http://127.0.0.1:8070"
HTTP_TIMEOUT = 5                # 在线 verify / flush 超时（秒）

_PLAN_RANK = {"trial": 1, "pro": 2, "agency": 3}

MODE_KEY = "license_mode"
TOKEN_KEY = "license_token"
API_BASE_KEY = "cloud_api_base"


class LicenseRequired(Exception):
    """cloud 模式下无有效许可（未激活 / 已过期且超宽限 / 版本不足）。"""

    def __init__(self, message: str, status: Optional["LicenseStatus"] = None):
        super().__init__(message)
        self.status = status


@dataclass
class LicenseStatus:
    mode: str                       # off | cloud
    allowed: bool
    plan: str = ""
    readonly: bool = False          # 宽限期：只读，可看历史、不可跑新任务
    grace_until: str = ""
    expires_at: str = ""
    quota: dict = field(default_factory=dict)
    offline: bool = False          # 由本地缓存裁决（未在线校验）
    reason: str = ""


# ---------- 配置 ----------

def _cfg(cfg: Optional[dict] = None) -> dict:
    if cfg is not None:
        return cfg or {}
    try:
        import config_store

        return config_store.load_active()
    except Exception:
        return {}


def get_license_mode(cfg: Optional[dict] = None) -> str:
    """off（默认）| cloud；非法值回落 off。"""
    mode = str(_cfg(cfg).get(MODE_KEY) or "off").strip().lower()
    return mode if mode in ("off", "cloud") else "off"


def set_license(cfg: dict, *, token: Optional[str] = None,
                mode: Optional[str] = None, api_base: Optional[str] = None) -> dict:
    """写入许可相关字段（传入 None 的键不动）。"""
    if token is not None:
        cfg[TOKEN_KEY] = token
    if mode is not None and mode in ("off", "cloud"):
        cfg[MODE_KEY] = mode
    if api_base is not None:
        cfg[API_BASE_KEY] = api_base
    return cfg


def get_api_base(cfg: Optional[dict] = None) -> str:
    return str(_cfg(cfg).get(API_BASE_KEY) or DEFAULT_API_BASE).rstrip("/")


# ---------- 许可缓存 ----------

def load_state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STATE_PATH)


def clear_state() -> None:
    try:
        STATE_PATH.unlink()
    except FileNotFoundError:
        pass


# ---------- 本地验签（离线裁决用） ----------

def _b64url_decode(seg: str) -> bytes:
    pad = "=" * (-len(seg) % 4)
    return base64.urlsafe_b64decode(seg + pad)


def local_verify(token: str, public_pem: str) -> dict:
    """用内置公钥验签（cryptography Ed25519）。返回 claims；失败抛 ValueError。"""
    from cryptography.hazmat.primitives.serialization import load_pem_public_key

    header_seg, payload_seg, sig_seg = token.split(".")
    signing_input = f"{header_seg}.{payload_seg}".encode("ascii")
    pub = load_pem_public_key(public_pem.encode("ascii"))
    pub.verify(_b64url_decode(sig_seg), signing_input)
    return json.loads(_b64url_decode(payload_seg))


# ---------- 在线交互（best-effort，永不抛错） ----------

def _post_json(url: str, payload: dict, headers: dict | None = None) -> tuple[int, dict]:
    import requests

    r = requests.post(url, json=payload, timeout=HTTP_TIMEOUT, headers=headers or {})
    try:
        body = r.json()
    except ValueError:
        body = {}
    return r.status_code, body


def online_verify(token: str, domain: str = "",
                  *, cfg: Optional[dict] = None) -> tuple[bool, dict, str]:
    """POST /v1/license/verify（契约冻结：Authorization: Bearer <license_jwt>）。

    返回 (ok, 响应体, 错误说明)。
    """
    base = get_api_base(cfg)
    try:
        code, body = _post_json(
            f"{base}/v1/license/verify",
            {"domain": domain},
            headers={"Authorization": f"Bearer {token}"},
        )
    except Exception as e:  # noqa: BLE001 网络不可达/超时等
        return False, {}, f"网络不可达：{e.__class__.__name__}"
    if code == 200 and body.get("ok"):
        return True, body, ""
    return False, body, f"verify 拒绝（HTTP {code}）：{body.get('error', {}).get('code', 'unknown')}"


def refresh(*, cfg: Optional[dict] = None) -> LicenseStatus:
    """在线刷新许可缓存（cloud 模式）；失败时回退本地缓存裁决。

    返回状态永不抛异常；调用方按需自行决定是否拦截。
    """
    cfg = _cfg(cfg)
    state = load_state()
    token = str(cfg.get(TOKEN_KEY) or state.get("token") or "")
    domain = str(cfg.get("wp_url") or cfg.get("gsc_site_url") or "")
    ok, body, err = online_verify(token, _domain_of(domain), cfg=cfg) if token else (False, {}, "未激活（无 license_token）")

    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if ok:
        state.update({
            "token": token,
            "claims": body.get("claims", {}),
            "license_id": body.get("license_id", ""),
            "tenant_id": body.get("tenant_id", ""),
            "plan": (body.get("plan") or {}).get("code", ""),
            "domains": body.get("domains", []),
            "expires_at": body.get("expires_at", ""),
            "quota": body.get("quota", {}),
            "readonly": bool(body.get("readonly")),
            "grace_until": body.get("grace_until") or "",
            "verified_at": now_iso,
        })
        save_state(state)
        readonly = state["readonly"]
        return LicenseStatus(
            mode="cloud", allowed=True, plan=state["plan"], readonly=readonly,
            grace_until=state["grace_until"], expires_at=state["expires_at"],
            quota=state["quota"], offline=False,
            reason="宽限期（只读）" if readonly else "",
        )
    return _offline_status(state, err)


def _offline_status(state: dict, err: str) -> LicenseStatus:
    """离线（或在线被拒）时按缓存裁决：宽限期内放行（只读），否则拒绝。"""
    if not state:
        return LicenseStatus(mode="cloud", allowed=False, offline=True,
                             reason=err or "无许可缓存")
    grace = state.get("grace_until") or ""
    still_in_grace = bool(grace) and grace > datetime.now(timezone.utc).isoformat(timespec="seconds")
    if still_in_grace:
        return LicenseStatus(
            mode="cloud", allowed=True, plan=str(state.get("plan") or ""),
            readonly=True, grace_until=grace, expires_at=str(state.get("expires_at") or ""),
            quota=state.get("quota") or {}, offline=True,
            reason=f"离线宽限（在线校验失败：{err}）",
        )
    return LicenseStatus(
        mode="cloud", allowed=False, plan=str(state.get("plan") or ""),
        grace_until=grace, expires_at=str(state.get("expires_at") or ""),
        quota=state.get("quota") or {}, offline=True, reason=err or "离线且超宽限",
    )


def _domain_of(url_or_site: str) -> str:
    s = (url_or_site or "").strip().lower()
    s = s.replace("https://", "").replace("http://", "").replace("sc-domain:", "").strip("/")
    import re

    m = re.match(r"(?:www\.)?([a-z0-9.-]+\.[a-z]{2,})", s)
    return (m.group(1)[4:] if m and m.group(1).startswith("www.") else m.group(1)) if m else ""


# ---------- guard ----------

def check_license(plan_required: Optional[str] = None,
                  *, cfg: Optional[dict] = None) -> LicenseStatus:
    """cloud 模式下的准入裁决；off 直接放行。抛 LicenseRequired 表示应拦截。"""
    cfg = _cfg(cfg)
    if get_license_mode(cfg) != "cloud":
        return LicenseStatus(mode="off", allowed=True, reason="local-only 放行")
    st = refresh(cfg=cfg)
    if not st.allowed:
        raise LicenseRequired(st.reason or "许可无效", st)
    if plan_required and _PLAN_RANK.get(st.plan, 0) < _PLAN_RANK.get(plan_required, 0):
        raise LicenseRequired(
            f"当前套餐 {st.plan or '未知'} 低于所需 {plan_required}", st)
    return st


# ---------- 埋点队列 ----------

def emit(metric: str, value: float = 1, meta: Optional[dict] = None,
         *, cfg: Optional[dict] = None) -> bool:
    """入队一条事件（cloud 模式 + 有 tenant 标识时）。off/no-op 返回 False。"""
    cfg = _cfg(cfg)
    if get_license_mode(cfg) != "cloud":
        return False
    state = load_state()
    tenant_id = str(state.get("tenant_id") or "")
    if not tenant_id:
        return False
    QUEUE_PATH.parent.mkdir(parents=True, exist_ok=True)
    row = {
        "event_id": str(uuid.uuid4()),
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "tenant_id": tenant_id,
        "license_id": str(state.get("license_id") or ""),
        "site_domain": _domain_of(str(cfg.get("wp_url") or cfg.get("gsc_site_url") or "")),
        "category": "lifecycle",
        "metric": metric,
        "value": value,
        "meta": meta or {},
    }
    with QUEUE_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return True


def safe_emit(metric: str, value: float = 1, meta: Optional[dict] = None,
              *, cfg: Optional[dict] = None) -> bool:
    """emit 的永不抛错包装（供任务脚本一行式接入）。"""
    try:
        return emit(metric, value, meta, cfg=cfg)
    except Exception:
        return False


def _drop_expired(rows: list[dict]) -> list[dict]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=QUEUE_MAX_AGE_DAYS)
    kept = []
    for r in rows:
        try:
            ts = datetime.fromisoformat(str(r["ts"]))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            if ts >= cutoff:
                kept.append(r)
        except Exception:
            continue
    return kept


def flush(*, cfg: Optional[dict] = None, batch: int = 500) -> tuple[int, int]:
    """把队列 POST /v1/ingest（≤batch 条，Bearer 认证），成功才删行。

    返回 (sent, remaining)。网络失败/被拒一律保留（等下次 watchdog/任务触发）；
    超龄行直接丢弃。
    """
    cfg = _cfg(cfg)
    if get_license_mode(cfg) != "cloud":
        return 0, 0
    state = load_state()
    token = str(cfg.get(TOKEN_KEY) or state.get("token") or "")
    if not QUEUE_PATH.exists():
        return 0, 0
    try:
        raw = [ln for ln in QUEUE_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
    except Exception:
        return 0, 0
    rows = _drop_expired([json.loads(ln) for ln in raw if ln.strip()])
    if not rows:
        try:
            QUEUE_PATH.write_text("", encoding="utf-8")
        except Exception:
            pass
        return 0, 0
    take = rows[:batch]
    events = [{
        "event_id": r["event_id"],
        "ts": r["ts"],
        "category": r.get("category") or "lifecycle",
        "metric": r["metric"],
        "value": r["value"],
        "site_domain": r.get("site_domain") or "",
        "meta": r.get("meta") or {},
    } for r in take]
    payload = {"instance_fp": instance_fp(), "events": events}
    headers = {"Authorization": f"Bearer {token}"}
    try:
        import requests

        resp = requests.post(
            f"{get_api_base(cfg)}/v1/ingest", json=payload, headers=headers,
            timeout=HTTP_TIMEOUT,
        )
        code = resp.status_code
        body = resp.json() if code == 200 else {}
    except Exception:
        return 0, len(rows)
    rejected = body.get("rejected") or []
    if code == 200 and not rejected:
        done_ids = {r["event_id"] for r in take}
        remaining_rows = [r for r in rows if r["event_id"] not in done_ids]
        _rewrite_queue(remaining_rows)
        return len(take), len(remaining_rows)
    return 0, len(rows)


def instance_fp() -> str:
    """本机实例指纹（持久化于数据目录，重装不变；用于同时在线实例识别）。"""
    fp_file = DATA_DIR / "runtime" / "instance.json"
    try:
        if fp_file.exists():
            return str(json.loads(fp_file.read_text(encoding="utf-8")).get("instance_fp") or "")
    except Exception:
        pass
    fp = hashlib.sha256(uuid.getnode().to_bytes(6, "big")).hexdigest()[:16]
    try:
        fp_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = fp_file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"instance_fp": fp}), encoding="utf-8")
        tmp.replace(fp_file)
    except Exception:
        pass
    return fp


def _rewrite_queue(rows: list[dict]) -> None:
    try:
        QUEUE_PATH.write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
            encoding="utf-8",
        )
    except Exception:
        pass


# ---------- 任务装饰器 ----------

def licensed_task(metric: str, plan_required: Optional[str] = None):
    """任务装饰器：进入前 guard（抛 LicenseRequired 拦截），结束后 emit 结果事件。

    用法::

        @licensed_task("pipeline.done")
        def main(): ...

    被装饰函数抛出 LicenseRequired 时直接向上传播（新任务被拦）。
    """

    def deco(fn: Callable):
        def wrapper(*args, **kwargs):
            status = check_license(plan_required)  # 可能抛 LicenseRequired
            started = time.time()
            outcome, err = "ok", ""
            try:
                return fn(*args, **kwargs)
            except Exception as e:  # noqa: BLE001
                outcome, err = "fail", e.__class__.__name__
                raise
            finally:
                safe_emit(metric, 1, {
                    "outcome": outcome, "error": err,
                    "duration_s": round(time.time() - started, 1),
                    "plan": status.plan,
                })

        wrapper.__wrapped_fn__ = fn
        wrapper.__name__ = getattr(fn, "__name__", "wrapped")
        return wrapper

    return deco
