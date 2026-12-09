"""AI 建议层：把确定性审计出的问题，交给 LLM 起草「可回填」的建议文案。

灵感来源：Screaming Frog《How to Crawl with ChatGPT》——审计与 AI 判断合成一个动作，
但本站工具链的边界不同：
  - 只出建议，不自动写回（apply_* 必须显式调用，逐条记录结果）
  - 所有调用走 core.resolve_ai_config + 现有 ai_provider（OpenAI 兼容，不绑 OpenAI）
  - 服务端直连 API，天然没有原文里「目标站 CSP 拦截 api.openai.com」的问题
  - 纯文本类（alt 文案 / meta description）用现有模型；真·图片理解需要视觉模型，
    本模块只基于产品名、颜色、类目等文本上下文起草 alt（见 ALT_SYSTEM 约束）

三块功能（对应候选清单优先级）：
  1. alt    —— WC 产品图缺 alt / alt 太弱 → AI 起草英文 alt（存草稿，人工核后 --apply）
  2. meta   —— WP posts/pages/products 缺 Rank Math description → AI 起草 ≤155 字符描述
  3. inv    —— 已发布页内容盘点：标题/H1/描述/字数/Schema + GSC 数据 + AI 主题聚类

草稿统一落 data/ai_suggest/<kind>_<YYYYmmdd_HHMM>.json，供人工核查与回填追溯。
"""
import json
import re
import time
from pathlib import Path

import requests

import core

DRAFT_DIR = core.BASE_DIR / "data" / "ai_suggest"

# ---------- 通用 ----------

def ensure_draft_dir():
    DRAFT_DIR.mkdir(parents=True, exist_ok=True)
    return DRAFT_DIR


def save_draft(kind, payload):
    """把建议草稿落盘（幂等覆盖同名文件由调用方保证文件名带时间戳）。"""
    ensure_draft_dir()
    ts = time.strftime("%Y%m%d_%H%M")
    path = DRAFT_DIR / f"{kind}_{ts}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    return path


def load_draft(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _post_with_retry(url, **kw):
    """瞬时网络错误与 429/5xx 重试（共 3 次，退避 2s/6s），其余错误直接抛。"""
    last = None
    for i in range(3):
        try:
            resp = requests.post(url, **kw)
            if resp.status_code in (429, 500, 502, 503, 504) and i < 2:
                last = RuntimeError(f"HTTP {resp.status_code}: {resp.text[:200]}")
                time.sleep(2 if i == 0 else 6)
                continue
            return resp
        except (requests.exceptions.SSLError, requests.exceptions.Timeout,
                requests.exceptions.ConnectionError) as e:
            last = e
            if i < 2:
                time.sleep(2 if i == 0 else 6)
    raise last


def ai_chat(cfg, system_prompt, user_prompt, temperature=0.2, timeout=90):
    """统一的 chat/completions 调用；返回模型输出的原始文本。"""
    ac = core.resolve_ai_config(cfg)
    if not ac.get("api_key"):
        raise RuntimeError(
            f"未配置 AI API Key（当前服务商 {ac.get('name') or ac.get('provider')}）")
    body = {
        "model": ac["model"],
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
    }
    resp = _post_with_retry(
        f"{ac['base_url'].rstrip('/')}/chat/completions",
        headers={"Authorization": f"Bearer {ac['api_key']}",
                 "Content-Type": "application/json"},
        data=json.dumps(body), timeout=timeout,
    )
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"]


def extract_json(text, kind="object"):
    """从模型输出里抠出第一个完整 JSON（object/array），失败返回 None。"""
    if not text:
        return None
    opener, closer = ("{", "}") if kind == "object" else ("[", "]")
    start = text.find(opener)
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == opener:
                depth += 1
            elif ch == closer:
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except Exception:
                        break
        start = text.find(opener, start + 1)
    return None


def wp_auth_headers(cfg):
    """WP REST Basic Auth（应用密码）；缺凭据返回 None。"""
    url = (cfg.get("wp_url") or "").strip().rstrip("/")
    user = (cfg.get("wp_user") or "").strip()
    pwd = (cfg.get("wp_app_password") or "").strip()
    if not (url and user and pwd):
        return None
    import base64
    creds = base64.b64encode(f"{user}:{pwd}".encode()).decode()
    return {"Authorization": f"Basic {creds}", "Content-Type": "application/json"}, url


def wp_request(cfg, method, path, params=None, json_body=None, timeout=30):
    """WP REST 请求；返回 (status_code, json_or_text)。凭据缺失抛 RuntimeError。"""
    auth = wp_auth_headers(cfg)
    if auth is None:
        raise RuntimeError(
            "缺少 wp_url / wp_user / wp_app_password，无法调用 WordPress REST")
    headers, base = auth
    r = requests.request(method, f"{base}/wp-json/wp/v2/{path.lstrip('/')}",
                         headers=headers, params=params, json=json_body,
                         timeout=timeout)
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, r.text


def strip_html(html_text, limit=None):
    """粗提取可见文本（去 script/style/标签），用于给模型当上下文。"""
    s = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", html_text or "",
               flags=re.I | re.S)
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit] if limit else s


def first_h1(html_text):
    m = re.search(r"<h1\b[^>]*>(.*?)</h1>", html_text or "", flags=re.I | re.S)
    return strip_html(m.group(1))[:200] if m else ""


# ---------- 1. 图片 alt ----------

ALT_SYSTEM = """You write image alt text for a US-market women's activewear e-commerce site.
Rules:
- Write ONLY from the text context provided (product name, color options, category, view position). You cannot see the image, so never claim specific visual details beyond those.
- One short sentence, <= 120 characters, plain English, no "image of", no keyword lists, no marketing adjectives.
- Do NOT invent fabric composition, support level, body benefits, prices, discounts or certifications.
- If only the garment type is known, describe garment type + color (when given) + view/fit only if stated.
- Output ONLY a JSON object mapping image id (string) to alt text, e.g. {"123": "Ribbed high-waist yoga leggings in sage green, front view"}.
"""


def collect_product_images(cfg, status="publish", proxies=None):
    """拉取 WC 产品及其图片，展开成一行一张图（含产品上下文）。"""
    products = core.wc_list_products(cfg, proxies=proxies, status=status)
    rows = []
    for p in products:
        colors = []
        for attr in p.get("attributes") or []:
            if (attr.get("name") or "").lower() in ("color", "colour"):
                colors += [str(o) for o in (attr.get("options") or [])]
        cats = [c.get("name") for c in (p.get("categories") or []) if c.get("name")]
        for pos, im in enumerate(p.get("images") or [], start=1):
            rows.append({
                "product_id": p.get("id"),
                "product_name": p.get("name") or "",
                "product_slug": p.get("slug") or "",
                "product_categories": cats,
                "colors": colors,
                "image_id": im.get("id"),
                "src": im.get("src") or "",
                "alt": (im.get("alt") or "").strip(),
                "position": pos,
            })
    return rows


def alt_issue(row):
    """判定 alt 是否需要补/改；返回原因码或 None（None = 健康，不生成）。"""
    alt = row.get("alt") or ""
    if not alt:
        return "missing"
    if len(alt) < 6:
        return "too_short"
    if re.fullmatch(r"[\w\-.]+\.(jpg|jpeg|png|webp|avif)", alt, flags=re.I):
        return "filename_like"
    if alt.lower() in {"image", "photo", "img", "product", "product image"}:
        return "generic"
    return None


def suggest_alt_for_product(cfg, product_rows, sleep=0.3):
    """一个产品一次调用，返回 {image_id: alt}。product_rows 为同一产品的图片行。"""
    if not product_rows:
        return {}
    p = product_rows[0]
    lines = [f"Product: {p['product_name']} (slug: {p['product_slug']})"]
    if p.get("product_categories"):
        lines.append("Categories: " + ", ".join(p["product_categories"]))
    if p.get("colors"):
        lines.append("Colors: " + ", ".join(p["colors"]))
    lines.append("")
    for r in product_rows:
        if alt_issue(r):
            cur = r["alt"] or "(empty)"
            lines.append(
                f"- image id {r['image_id']} [position {r['position']}, current alt: {cur}]")
    if len(lines) <= 4:
        return {}
    user = ("Write alt text for the images listed below that need it.\n"
            "Return a JSON object mapping every listed image id to its new alt text. "
            "Do not include ids that were not listed.\n\n" + "\n".join(lines))
    content = ai_chat(cfg, ALT_SYSTEM, user, temperature=0.3)
    data = extract_json(content, "object") or {}
    out = {}
    for k, v in data.items():
        if isinstance(v, str) and v.strip():
            out[str(k)] = v.strip()
    if sleep:
        time.sleep(sleep)
    return out


def run_alt(cfg, status="publish", only_missing=True, limit=0, sleep=0.3,
            proxies=None, on_progress=None):
    """全量扫描 → 按产品分组生成 alt 建议。返回草稿 payload（不落盘）。"""
    if on_progress:
        on_progress(5, "抓取产品图…")
    rows = collect_product_images(cfg, status=status, proxies=proxies)
    if limit > 0:
        # limit 作用于产品数：先截产品再展开，避免只截图片
        pids = list(dict.fromkeys(r["product_id"] for r in rows))[:limit]
        rows = [r for r in rows if r["product_id"] in pids]

    issues = [r for r in rows if alt_issue(r) and
              (not only_missing or alt_issue(r) == "missing")]
    by_product = {}
    for r in issues:
        by_product.setdefault(r["product_id"], []).append(r)

    suggestions, errors = {}, []
    _groups = list(by_product.items())
    for gi, (pid, group) in enumerate(_groups):
        if on_progress and len(_groups) > 1:
            on_progress(20 + int((gi / len(_groups)) * 70),
                       f"AI 起草 alt：{gi + 1}/{len(_groups)} 个产品")
        try:
            got = suggest_alt_for_product(cfg, group, sleep=sleep)
        except Exception as e:
            errors.append({"product_id": pid, "error": core.friendly_error(e)})
            continue
        for r in group:
            key = str(r["image_id"])
            if key in got:
                suggestions[key] = {
                    "product_id": r["product_id"],
                    "product_name": r["product_name"],
                    "image_id": r["image_id"],
                    "src": r["src"],
                    "current_alt": r["alt"],
                    "reason": alt_issue(r),
                    "suggested_alt": got[key],
                    "status": "pending",
                }
    return {
        "kind": "alt",
        "generated_at": time.strftime("%Y-%m-%d %H:%M"),
        "status_filter": status,
        "only_missing": only_missing,
        "stats": {
            "products": len({r["product_id"] for r in rows}),
            "images": len(rows),
            "issues": len(issues),
            "suggestions": len(suggestions),
            "errors": len(errors),
        },
        "items": list(suggestions.values()),
        "errors": errors,
    }


def apply_alt(cfg, items, dry_run=True):
    """把建议写回媒体库 alt（POST /wp/v2/media/{id}）。逐条记录结果。"""
    results = []
    for it in items:
        media_id, alt = it.get("image_id"), (it.get("suggested_alt") or "").strip()
        row = {"image_id": media_id, "product_id": it.get("product_id"),
               "ok": False, "status": None, "error": ""}
        if not media_id or not alt:
            row["error"] = "缺 image_id 或 suggested_alt"
            results.append(row)
            continue
        if dry_run:
            row.update(ok=True, status="dry_run")
            results.append(row)
            continue
        try:
            code, body = wp_request(cfg, "POST", f"media/{media_id}",
                                    json_body={"alt_text": alt})
            row["status"] = code
            if code in (200, 201):
                row["ok"] = True
                it["status"] = "applied"
            else:
                row["error"] = (body if isinstance(body, str) else
                                json.dumps(body, ensure_ascii=False))[:300]
                it["status"] = "failed"
        except Exception as e:
            row["error"] = core.friendly_error(e)
            it["status"] = "failed"
        results.append(row)
    return results


# ---------- 2. meta description ----------

META_SYSTEM = """You write meta descriptions for a US-market women's activewear e-commerce site.
Rules:
- Plain text, one sentence (optionally a second short clause), 120-155 characters, no quotes, no HTML, no emoji.
- Reflect the page's actual topic from the provided title/excerpt. Never add facts that are not in the provided context.
- No numbers (MOQ, price, lead time, discounts, certifications) unless they appear in the provided context.
- Do not keyword-stuff; do not use exclamation marks; do not write "Welcome to...".
- If you mention the brand, copy its exact spelling/capitalization from the provided title or URL; never invent a variant (e.g. do not turn "fitfeverwear" into "FitFever Wear").
- Output ONLY JSON {"description": "..."}.
"""

WP_TYPE_PATHS = {"post": "posts", "page": "pages", "product": "product"}


def collect_wp_items(cfg, types=("post", "page", "product"), status="publish",
                     per_page=100, max_pages=20, proxies=None):
    """从 WP REST 拉内容条目（id/link/title/excerpt/meta）。缺字段不报错，留空。"""
    out, errors = [], []
    for typ in types:
        path = WP_TYPE_PATHS.get(typ)
        if not path:
            continue
        for page in range(1, max_pages + 1):
            try:
                code, body = wp_request(
                    cfg, "GET", path,
                    params={"per_page": per_page, "page": page, "status": status,
                            "_fields": "id,link,title,excerpt,meta,type"})
            except Exception as e:
                errors.append({"type": typ, "error": core.friendly_error(e)})
                break
            if code == 404:
                # 例如未启用 product 的 WP REST 端点：记一句，不中断其它类型
                errors.append({"type": typ, "error": f"端点不存在（HTTP 404）: wp/v2/{path}"})
                break
            if code != 200:
                errors.append({"type": typ,
                               "error": f"HTTP {code}: {str(body)[:200]}"})
                break
            if not isinstance(body, list) or not body:
                break
            for it in body:
                meta = it.get("meta") or {}
                out.append({
                    "type": typ,
                    "id": it.get("id"),
                    "url": it.get("link") or "",
                    "title": ((it.get("title") or {}).get("rendered")
                              if isinstance(it.get("title"), dict) else it.get("title")) or "",
                    "excerpt": strip_html(((it.get("excerpt") or {}).get("rendered")
                                          if isinstance(it.get("excerpt"), dict)
                                          else it.get("excerpt")) or "")[:600],
                    "rank_math_description": (meta.get("rank_math_description") or "").strip(),
                    "rank_math_title": (meta.get("rank_math_title") or "").strip(),
                })
            if len(body) < per_page:
                break
    return out, errors


def meta_issue(item, html_description=None):
    """判定 description 是否要补/改。html_description 是线上实际渲染值（如有）。"""
    cur = (item.get("rank_math_description") or html_description or "").strip()
    if not cur:
        return "missing"
    if len(cur) < 80:
        return "too_short"
    if len(cur) > 160:
        return "too_long"
    return None


def run_meta(cfg, types=("post", "page", "product"), limit=0, sleep=0.3,
             check_html=True, proxies=None, on_progress=None):
    """扫描 WP 条目 → 对缺/短的 description 逐条让 AI 起草。返回草稿 payload。"""
    if on_progress:
        on_progress(5, "扫描 WP 条目…")
    items, errors = collect_wp_items(cfg, types=list(types), proxies=proxies)
    if limit > 0:
        items = items[:limit]

    # 线上渲染值才是 Google 看到的；REST meta 缺失时按需抓 HTML
    candidates = []
    for it in items:
        desc = it["rank_math_description"]
        if not desc and check_html and it["url"]:
            try:
                html = core._fetch_page_html(it["url"], proxies=proxies)
                desc = (core._extract_meta(html).get("description") or "").strip()
            except Exception:
                desc = ""
        reason = meta_issue(it, desc)
        if reason:
            candidates.append((it, reason, desc))

    out_items = []
    _cands = list(candidates)
    for ci, (it, reason, cur_desc) in enumerate(_cands):
        if on_progress and len(_cands) > 1:
            on_progress(20 + int((ci / len(_cands)) * 70),
                       f"AI 起草 meta：{ci + 1}/{len(_cands)} 条")
        prompt_ctx = [
            f"URL: {it['url']}",
            f"Type: {it['type']}",
            f"Title: {it['title']}",
        ]
        if it.get("excerpt"):
            prompt_ctx.append(f"Excerpt: {it['excerpt'][:500]}")
        if cur_desc:
            prompt_ctx.append(f"Current description ({len(cur_desc)} chars): {cur_desc}")
        user = ("Write one meta description for this page.\n"
                "Return JSON {\"description\": \"...\"}.\n\n" + "\n".join(prompt_ctx))
        entry = {
            "type": it["type"], "id": it["id"], "url": it["url"],
            "title": it["title"], "current_description": cur_desc,
            "reason": reason, "suggested_description": "",
            "status": "pending",
        }
        try:
            content = ai_chat(cfg, META_SYSTEM, user, temperature=0.3)
            data = extract_json(content, "object") or {}
            sug = (data.get("description") or "").strip().strip('"')
            if sug:
                entry["suggested_description"] = sug
            else:
                entry["status"] = "empty_response"
        except Exception as e:
            entry["status"] = "failed"
            entry["error"] = core.friendly_error(e)
            errors.append({"url": it["url"], "error": entry["error"]})
        out_items.append(entry)
        if sleep:
            time.sleep(sleep)

    return {
        "kind": "meta",
        "generated_at": time.strftime("%Y-%m-%d %H:%M"),
        "types": list(types),
        "stats": {"scanned": len(items), "candidates": len(candidates),
                  "suggested": sum(1 for x in out_items if x["suggested_description"]),
                  "errors": len(errors)},
        "items": out_items,
        "errors": errors,
    }


def rankmath_update_meta(cfg, object_type, object_id, meta, timeout=30):
    """调 Rank Math 专用端点写 SEO meta。

    为什么不用 /wp/v2/posts/{id} 的 meta：本站实测该端点的 meta 只暴露
    footnotes，Rank Math 的 rank_math_* 未注册进 REST（读了也是空，写同样不生效）。
    Rank Math 自己注册了 POST /rankmath/v1/updateMeta，参数 objectType/objectID/meta。
    """
    auth = wp_auth_headers(cfg)
    if auth is None:
        raise RuntimeError("缺少 wp_url / wp_user / wp_app_password")
    headers, base = auth
    # 权限回调只放行 objectType ∈ {post, term, user}：page/product 一律 403，
    # 但 Rank Math 自己的编辑器对这些对象同样以 'post' 提交（内部 get_post 解析真实类型）。
    ot = {"page": "post", "product": "post"}.get(object_type, object_type)
    r = requests.post(f"{base}/wp-json/rankmath/v1/updateMeta",
                      headers=headers, timeout=timeout,
                      json={"objectType": ot, "objectID": int(object_id),
                            "meta": meta})
    try:
        body = r.json()
    except ValueError:
        body = r.text
    return r.status_code, body


ADMIN_CRED_FILE = core.BASE_DIR / "data" / "wp-admin-app.txt"


def admin_cfg(cfg):
    """返回以管理员身份操作的 cfg 副本（仅用于写回），没有凭据则返回 None。

    为什么单独存：普通 wp_user/wp_app_password（AISEOTools）通常只能编辑自己的文章，
    改不了管理员的页面/产品；管理员应用密码单独放 data/（已 gitignore），
    常规功能继续用低权限账户，只有 --admin 写回时才用它。
    """
    if not ADMIN_CRED_FILE.exists():
        return None
    user = pwd = ""
    for line in ADMIN_CRED_FILE.read_text(encoding="utf-8").splitlines():
        if line.startswith("wp_user:"):
            user = line.split(":", 1)[1].strip()
        elif line.startswith("wp_app_password:"):
            pwd = line.split(":", 1)[1].strip()
    if not (user and pwd):
        return None
    c = dict(cfg)
    c["wp_user"] = user
    c["wp_app_password"] = pwd
    return c


def _verify_description(cfg, url, expected, proxies=None):
    """回读线上 description 并与期望值比对。

    注意：写入后前端 HTML 可能被 LiteSpeed 缓存挡住（实测会滞后），
    所以用一个带时间戳的查询参数换取未缓存的渲染；比对失败不否定写入，
    但要在结果里标出来，提示人工去后台清缓存再复核。
    """
    sep = "&" if "?" in url else "?"
    bust = f"{url}{sep}ai_verify={int(time.time() * 1000)}"
    try:
        import html as _html
        html_text = core._fetch_page_html(bust, proxies=proxies)
        got = _html.unescape(core._extract_meta(html_text).get("description") or "").strip()
        return got == _html.unescape(expected).strip(), got
    except Exception as e:
        return None, core.friendly_error(e)


def apply_meta(cfg, items, dry_run=True, also_title=False, proxies=None):
    """写回 Rank Math description（走 /rankmath/v1/updateMeta）。"""
    results = []
    for it in items:
        typ, pid = it.get("type"), it.get("id")
        desc = (it.get("suggested_description") or "").strip()
        row = {"type": typ, "id": pid, "url": it.get("url"),
               "ok": False, "status": None, "error": ""}
        if not (typ and pid and desc):
            row["error"] = "缺 type/id/suggested_description"
            results.append(row)
            continue
        if dry_run:
            row.update(ok=True, status="dry_run")
            results.append(row)
            continue
        meta_body = {"rank_math_description": desc}
        if also_title and (it.get("suggested_title") or "").strip():
            meta_body["rank_math_title"] = it["suggested_title"].strip()
        try:
            code, body = rankmath_update_meta(cfg, typ, pid, meta_body)
            row["status"] = code
            if code == 403:
                row["error"] = ("权限不足（403）：当前 WP 应用密码账户无权编辑该对象"
                                "（多为管理员所有的页面/产品）。需提升该账户权限或换用管理员凭据。")
                it["status"] = "failed"
            elif code in (200, 201):
                if isinstance(body, dict) and body.get("success") is False:
                    row["error"] = json.dumps(body, ensure_ascii=False)[:300]
                    it["status"] = "failed"
                else:
                    # 以线上渲染值复核（缓存感知）
                    verified, got = _verify_description(
                        cfg, it.get("url") or "", desc, proxies=proxies)
                    row["ok"] = bool(verified)
                    row["verified_value"] = (got or "")[:200]
                    if verified is None:
                        row["error"] = f"回读失败：{got}"
                        it["status"] = "applied_verify_unknown"
                    elif verified:
                        it["status"] = "applied"
                    else:
                        row["error"] = ("回读不一致（可能是 LiteSpeed 缓存未刷新，"
                                        "建议后台清缓存后再核对）")
                        it["status"] = "applied_verify_mismatch"
            else:
                row["error"] = (body if isinstance(body, str) else
                                json.dumps(body, ensure_ascii=False))[:300]
                it["status"] = "failed"
        except Exception as e:
            row["error"] = core.friendly_error(e)
            it["status"] = "failed"
        results.append(row)
    return results


def export_manual_table(kind, items):
    """把建议稿导成便于人工批量操作的 Markdown / CSV（复制粘贴用）。"""
    ensure_draft_dir()
    ts = time.strftime("%Y%m%d_%H%M")
    md = DRAFT_DIR / f"manual_{kind}_{ts}.md"
    csv_path = DRAFT_DIR / f"manual_{kind}_{ts}.csv"

    def row_cells(it):
        if kind == "meta":
            return [str(it.get("type", "")), str(it.get("id", "")),
                    it.get("url", ""), (it.get("current_description") or "").replace("\n", " "),
                    it.get("suggested_description") or ""]
        return [str(it.get("product_id", "")), str(it.get("image_id", "")),
                it.get("product_name", ""), it.get("src", ""),
                it.get("current_alt", "") or "", it.get("suggested_alt") or ""]

    header = (["type", "id", "url", "现描述", "建议描述"] if kind == "meta"
              else ["product_id", "image_id", "产品名", "图片 src", "现 alt", "建议 alt"])
    import csv as _csv
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        w = _csv.writer(f)
        w.writerow(header)
        for it in items:
            w.writerow(row_cells(it))
    lines = ["| " + " | ".join(header) + " |",
             "|" + "---|" * len(header)]
    for it in items:
        cells = [str(c).replace("|", "\\|").replace("\n", " ") for c in row_cells(it)]
        lines.append("| " + " | ".join(cells) + " |")
    md.write_text("\n".join(lines), encoding="utf-8")
    return {"markdown": str(md), "csv": str(csv_path), "rows": len(items)}


# ---------- 3. 老内容盘点 ----------

INV_CLUSTER_SYSTEM = """You are an SEO content auditor for a US-market women's activewear e-commerce site.
Given a list of URLs with titles and H1s, group them into topic clusters and flag consolidation opportunities.
Output ONLY JSON:
{"clusters": [{"topic": "...", "urls": ["..."], "primary": "...", "note": "..."}],
 "merge_candidates": [{"keep": "...", "merge_into": "...", "reason": "..."}]}
Rules:
- primary = the most comprehensive / highest-intent URL in the cluster, or "" if unclear.
- merge_candidates only for near-duplicate topics that risk cannibalising each other; keep it conservative.
- Use the URL list exactly as provided.
"""


def collect_facts(cfg, urls, proxies=None, with_gsc=True):
    """逐 URL 抓事实：title/h1/描述/正文字数/Schema 类型。失败留 error 不中断。"""
    rows = []
    for u in urls:
        row = {"url": u, "error": ""}
        try:
            html = core._fetch_page_html(u, proxies=proxies)
            meta = core._extract_meta(html)
            schema = core._extract_schema(html)
            row.update({
                "title": meta.get("title") or "",
                "h1": first_h1(html),
                "description": meta.get("description") or "",
                "schema_types": schema.get("types") if isinstance(schema, dict) else [],
                "text_len": len(strip_html(html)),
            })
        except Exception as e:
            row["error"] = core.friendly_error(e)
        rows.append(row)
    if with_gsc:
        gsc = load_gsc_funnel()
        for r in rows:
            g = gsc.get(r["url"])
            if g:
                r["impressions"] = g.get("impressions")
                r["clicks"] = g.get("clicks")
    return rows


def load_gsc_funnel(path=None):
    """读 data/gsc_page_funnel.xlsx → {url: {impressions, clicks, ctr, position}}。"""
    p = Path(path) if path else core.BASE_DIR / "data" / "gsc_page_funnel.xlsx"
    if not p.exists():
        return {}
    try:
        import openpyxl
        wb = openpyxl.load_workbook(p, read_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return {}
        header = [str(c).strip() if c else "" for c in rows[0]]
        idx = {name: i for i, name in enumerate(header)}
        out = {}
        for r in rows[1:]:
            url = r[idx["页面"]] if "页面" in idx else None
            if not url:
                continue
            out[str(url).strip()] = {
                "clicks": r[idx.get("点击", 1)],
                "impressions": r[idx.get("曝光", 2)],
                "ctr": r[idx.get("CTR%", 3)],
                "position": r[idx.get("平均排名", 4)],
                "top_queries": r[idx.get("Top 查询", 6)],
            }
        return out
    except Exception:
        return {}


def run_inventory(cfg, urls, limit=0, sleep=0.3, proxies=None):
    """内容盘点：事实表 + AI 主题聚类。返回草稿 payload（只读，无 apply）。"""
    if limit > 0:
        urls = urls[:limit]
    rows = collect_facts(cfg, urls, proxies=proxies)
    ok_rows = [r for r in rows if not r["error"]]

    clusters, merge, errors = [], [], []
    if ok_rows:
        # 分批聚类，避免单条 prompt 过长
        batch = 40
        for i in range(0, len(ok_rows), batch):
            chunk = ok_rows[i:i + batch]
            listing = "\n".join(
                f"- {r['url']} | title: {r.get('title','')} | h1: {r.get('h1','')}"
                for r in chunk)
            user = ("Cluster these pages by topic. Be conservative with merges.\n\n"
                    + listing)
            try:
                content = ai_chat(cfg, INV_CLUSTER_SYSTEM, user, temperature=0.2)
                data = extract_json(content, "object") or {}
                clusters += data.get("clusters") or []
                merge += data.get("merge_candidates") or []
            except Exception as e:
                errors.append({"batch_start": i, "error": core.friendly_error(e)})
            if sleep:
                time.sleep(sleep)

    # 启发式近重复：剥掉品牌后缀/停用词后按 Jaccard 比较，避免全站品牌词误报
    stop = {"fitfeverwear", "sportswear", "fitfever", "women", "womens", "woman",
            "shop", "store", "home", "page", "the", "and", "for", "with", "you"}

    def _tokens(title):
        t = re.sub(r"&[a-z]+;", " ", title or "")
        # 去掉标题尾部站点名（如 " - fitfeverwear Sportswear"）
        t = re.split(r"\s*[|\-–—]\s*", t)[0]
        return {w for w in re.findall(r"[a-z0-9]+", t.lower())
                if len(w) > 2 and w not in stop}

    norm = {r["url"]: _tokens(r.get("title")) for r in ok_rows}
    dupe_pairs = []
    seen = set()
    for a in ok_rows:
        for b in ok_rows:
            if a["url"] >= b["url"]:
                continue
            wa, wb = norm[a["url"]], norm[b["url"]]
            if len(wa) < 2 or len(wb) < 2:
                continue
            jaccard = len(wa & wb) / len(wa | wb)
            if jaccard >= 0.6:
                key = tuple(sorted([a["url"], b["url"]]))
                if key in seen:
                    continue
                seen.add(key)
                dupe_pairs.append({"a": a["url"], "b": b["url"],
                                   "title_similarity": round(jaccard, 2)})
    return {
        "kind": "inventory",
        "generated_at": time.strftime("%Y-%m-%d %H:%M"),
        "stats": {"urls": len(urls), "ok": len(ok_rows),
                  "failed": len(rows) - len(ok_rows),
                  "clusters": len(clusters), "merge_candidates": len(merge),
                  "heuristic_dupes": len(dupe_pairs)},
        "facts": rows,
        "clusters": clusters,
        "merge_candidates": merge,
        "heuristic_dupes": dupe_pairs,
        "errors": errors,
    }
