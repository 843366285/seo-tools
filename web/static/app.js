// AI-SEO 工具 - 前端逻辑
const $ = (id) => document.getElementById(id);
const api = async (url, opts) => {
  const res = await fetch(url, opts);
  let data = null;
  try { data = await res.json(); } catch (e) { data = null; }
  if (!res.ok || (data && data.error)) {
    const err = new Error((data && data.error) || `请求失败 (${res.status})`);
    err.payload = data;   // 供需要额外字段（如 candidates）的调用方使用
    throw err;
  }
  return data;
};
const post = (url, body) =>
  api(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });

// ---------- SERP 数据源（① 数据采集用哪家） ----------
// 名单由后端 /api/config 下发；默认值保证前端单独打开时也能用
let SERP_PROVIDERS = { serpbase: "SerpBase", serper: "Serper.dev" };
let SERP_PROVIDER_NAME = "Google SERP";

const SERP_HINTS = {
  serpbase: "SerpBase：$3 / 10,000 次，额度永不过期，邮箱注册免绑卡。",
  serper: "Serper.dev：注册即送 2,500 次免费额度。",
};

// 切换数据源：显示对应的 Key 输入框，并同步 ① 面板标签
function syncSerpUI(provider) {
  document.querySelectorAll(".serp-key-field").forEach((el) => {
    el.classList.toggle("on", el.dataset.serpProvider === provider);
  });
  const hint = $("cfg-serp-hint");
  if (hint) hint.textContent = SERP_HINTS[provider] || "";
  SERP_PROVIDER_NAME = SERP_PROVIDERS[provider] || "Google SERP";
  const tag = $("serp-tag");
  if (tag) tag.textContent = SERP_PROVIDER_NAME;
}

// ---------- 标签页切换 ----------
document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    $("tab-" + btn.dataset.tab).classList.add("active");
    if (btn.dataset.tab === "files") { loadFiles(); loadBindings(); }
    if (btn.dataset.tab === "review") loadReviewBoard();
    if (btn.dataset.tab === "placements") loadPlacements();
    if (btn.dataset.tab === "dash") loadDashboard();
    if (btn.dataset.tab === "scoring") loadScoredTable();
    if (btn.dataset.tab === "reddit" && window.loadReddit) window.loadReddit();
  });
});

// ---------- 配置状态 ----------
async function checkConfig() {
  const el = $("config-status");
  try {
    const cfg = await api("/api/config");
    const preset = (cfg.providers || {})[cfg.ai_provider] || {};
    const aiKeyName = preset.key || "deepseek_api_key";
    const need = [];
    const serpProv = cfg.serp_provider || "serpbase";
    const serpKey = serpProv === "serpbase" ? cfg.serpbase_api_key : cfg.serper_api_key;
    if (!serpKey) need.push(SERP_PROVIDERS[serpProv] || "SERP 数据源");
    if (!cfg[aiKeyName] && !cfg.deepseek_api_key) need.push(preset.name || "AI 模型");
    if (!cfg.wp_user) need.push("WordPress");
    if (need.length === 0) {
      el.innerHTML = '<span class="dot"></span>配置就绪';
      el.classList.add("ok");
    } else {
      el.innerHTML = `<span class="dot"></span>待配置: ${need.join("、")}`;
      el.classList.add("err");
    }
  } catch (e) {
    el.innerHTML = '<span class="dot"></span>配置读取失败';
    el.classList.add("err");
  }
}

// ---------- 顶栏「订阅 / 许可」胶囊（总后台 §9.5）----------
function _licQuotaRows(quota) {
  const entries = Object.entries(quota || {});
  if (!entries.length) {
    return '<p class="hint">暂无额度信息（激活并联网校验后展示）。</p>';
  }
  return '<table class="tbl"><thead><tr><th>额度项</th><th>上限</th></tr></thead><tbody>' +
    entries.map(([k, v]) =>
      `<tr><td>${k}</td><td>${v === null || v === -1 ? "不限" : v}</td></tr>`).join("") +
    "</tbody></table>";
}

function _licStatusLine(st) {
  if (st.mode !== "cloud") {
    return "当前为 <b>本地模式</b>（未启用云端许可），全部功能离线可用。";
  }
  if (!st.activated) return "尚未激活云端许可：输码或粘贴 token 即可激活。";
  const bits = [`套餐 <b>${st.plan || "—"}</b>`];
  if (st.expires_at) bits.push(`到期 ${String(st.expires_at).slice(0, 10)}`);
  if (st.grace_until) bits.push(`宽限至 ${String(st.grace_until).slice(0, 10)}`);
  if (st.tenant_id) bits.push(`租户 ${String(st.tenant_id).slice(0, 8)}…`);
  if (st.domains && st.domains.length) bits.push(`域名 ${st.domains.join("、")}`);
  let line = bits.join(" · ");
  if (st.readonly) line += ' · <span class="err">宽限期（只读）：可看历史，不可跑新任务</span>';
  return line;
}

function renderLicenseModal(st) {
  const canRefresh = st.mode === "cloud";
  const body = `
    <p>${_licStatusLine(st)}</p>
    ${st.mode === "cloud" && st.activated ? _licQuotaRows(st.quota) : ""}
    ${canRefresh ? '<button id="lic-refresh" type="button">立即联网校验</button>' : ""}
    <details class="lic-activate" ${!st.activated ? "open" : ""}>
      <summary>激活 / 切换许可</summary>
      <label>邀请码 <input id="lic-code" type="text" placeholder="INV-XXXX-XXXX"></label>
      <label>邮箱 <input id="lic-email" type="text" placeholder="you@example.com"></label>
      <button id="lic-act-code" type="button">输码激活</button>
      <hr>
      <label>或粘贴许可 token <input id="lic-token" type="text" placeholder="eyJ…（总后台签发）"></label>
      <button id="lic-act-token" type="button">token 激活</button>
      <label>授权服务地址（可选）<input id="lic-apibase" type="text" placeholder="${st.api_base || "http://127.0.0.1:8070"}"></label>
    </details>
    <p class="hint">激活后可在「帮助中心 → 运行日志」查看细节；离线时按本地缓存的宽限期裁决。</p>`;
  showModal("订阅与许可", body, true, {
    okLabel: "关闭", cancelLabel: null,
    onOk: () => closeModal(),
  });
  $("lic-act-code").onclick = () => _licActivate({
    code: $("lic-code").value.trim(), email: $("lic-email").value.trim(),
  });
  $("lic-act-token").onclick = () => _licActivate({ token: $("lic-token").value.trim() });
  if (canRefresh) {
    $("lic-refresh").onclick = async () => {
      try {
        const r = await post("/api/license/refresh", {});
        await loadLicenseStatus();
        _setLicenseBanner(r.status || r);
        renderLicenseModal(r.status || r);
      } catch (e) {
        alert(`校验失败：${e.message}`);
      }
    };
  }
}

async function _licActivate(payload) {
  const baseEl = $("lic-apibase");
  if (baseEl && baseEl.value.trim()) payload.api_base = baseEl.value.trim();
  try {
    if ((!payload.code || !payload.email) && !payload.token) {
      alert("请填写邀请码与邮箱，或粘贴许可 token");
      return;
    }
    const st = await post("/api/license/activate", payload);
    await loadLicenseStatus();
    renderLicenseModal(st);
  } catch (e) {
    alert(`激活失败：${e.message}`);
  }
}

function _setLicenseBanner(st) {
  const b = $("license-banner");
  if (!b || !st) return;
  let msg = "";
  if (st.mode === "cloud") {
    if (st.readonly) {
      const g = String(st.grace_until || "").slice(0, 10);
      msg = `⚠️ <b>许可宽限期（只读）</b>：宽限至 ${g || "—"}，可查看历史数据，不可运行新任务。`;
    } else if (!st.activated) {
      msg = '⚠️ <b>未激活云端许可</b>：点击顶栏「许可状态」胶囊输码或粘贴 token 激活。';
    }
  }
  if (msg) { b.innerHTML = msg; b.hidden = false; } else { b.hidden = true; }
}

async function loadLicenseStatus() {
  const box = $("license-status");
  if (!box) return;
  try {
    const st = await api("/api/license/status");
    const txt = $("license-text");
    box.hidden = false;
    box.classList.remove("ok", "err");
    _setLicenseBanner(st);
    if (st.mode !== "cloud") {
      txt.textContent = "本地模式（未启用许可）";
      box.title = "默认离线运行；多点位/额度管控可在总后台激活";
      return;
    }
    if (!st.activated) {
      txt.textContent = "云端许可：未激活";
      box.classList.add("err");
      box.title = "点击激活";
      return;
    }
    const end = st.expires_at ? " · 至 " + String(st.expires_at).slice(0, 10) : "";
    txt.textContent = `订阅：${st.plan || "已激活"}${end}`;
    box.classList.add(st.readonly ? "err" : "ok");
    box.title = st.reason || "许可有效";
  } catch (e) {
    box.hidden = false;
    $("license-text").textContent = "许可状态读取失败";
    box.classList.add("err");
  }
}

if ($("license-status")) {
  $("license-status").addEventListener("click", () => {
    api("/api/license/status").then(renderLicenseModal).catch((e) => {
      showModal("订阅与许可", `<p>许可状态读取失败：${e.message}</p>`, false);
    });
  });
}

// ---------- 配置页 ----------
// 预设由后端 /api/config 下发，保持前后端一致
let PROVIDER_PRESETS = {};

const CONFIG_MAP = {
  serp_provider: "cfg-serp-provider",
  serper_api_key: "cfg-serper",
  serpbase_api_key: "cfg-serpbase",
  deepseek_api_key: "cfg-key-deepseek",
  u2_flash_api_key: "cfg-key-u2-flash",
  spark_x26_api_key: "cfg-key-spark-x2.6",
  custom_api_key: "cfg-key-custom",
  deepseek_base_url: "cfg-ds-base",
  deepseek_model: "cfg-ds-model",
  wp_url: "cfg-wp-url",
  wp_user: "cfg-wp-user",
  wp_app_password: "cfg-wp-pwd",
  gsc_site_url: "cfg-gsc-site",
  gsc_credentials_path: "cfg-gsc-cred",
  psi_api_key: "cfg-psi-key",
  proxy: "cfg-proxy",
};

// 服务商 → 对应的 API Key 输入框
const KEY_FIELD = {
  deepseek: "cfg-key-deepseek",
  "u2-flash": "cfg-key-u2-flash",
  "spark-x2.6": "cfg-key-spark-x2.6",
  custom: "cfg-key-custom",
};

// 各服务商可选模型（后端下发，多于 2 个用快捷标签切换）
let PROVIDER_MODELS = {
  deepseek: ["deepseek-flash", "deepseek-v4-pro"],
  "u2-flash": ["u2-flash"],
  "spark-x2.6": ["spark-x2.6"],
};

// 历史版本遗留的模型名 → 现名（后端下发）
let LEGACY_ALIASES = { "deepseek-v4-flash": "deepseek-flash" };

// 判断模型名是否属于别家服务商（切换服务商后残留的脏值）
function isForeignModel(provider, model) {
  if (!model || provider === "custom") return false;
  const norm = (m) => (LEGACY_ALIASES[m] || m);
  const m = norm(model);
  const own = (PROVIDER_MODELS[provider] || []).map(norm);
  if (own.includes(m)) return false;
  return Object.entries(PROVIDER_MODELS)
    .filter(([p]) => p !== provider)
    .some(([, ms]) => ms.map(norm).includes(m));
}

function renderModelChips(provider) {
  const box = $("model-chips");
  const list = PROVIDER_MODELS[provider] || [];
  const current = $("cfg-ds-model").value.trim();
  box.innerHTML = "";
  if (list.length < 2) return;
  for (const m of list) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = m;
    b.className = m === current ? "active" : "";
    b.addEventListener("click", () => {
      $("cfg-ds-model").value = m;
      renderModelChips(provider);
      updateAiHint();
    });
    box.appendChild(b);
  }
}

function updateAiHint() {
  const preset = PROVIDER_PRESETS[$("cfg-provider").value];
  const base = $("cfg-ds-base").value.trim();
  const model = $("cfg-ds-model").value.trim();
  const hint = $("cfg-ai-hint");
  if (!preset) {
    hint.textContent = "自定义接口：请手动填写 Base URL 与 Model。";
    return;
  }
  hint.textContent = preset.doc
    ? `将调用 ${base}/chat/completions · 模型 ${model} · 文档 ${preset.doc}`
    : `将调用 ${base}/chat/completions · 模型 ${model}`;
}

// 切换服务商：显示对应 Key 输入框，并按预设填充 Base URL / Model
function syncProviderUI(provider, opts = {}) {
  const presets = PROVIDER_PRESETS;
  const preset = presets[provider];
  // 只处理 AI 模型的 Key 框（带 data-provider）；SERP 数据源的框由 syncSerpUI 管
  document.querySelectorAll(".key-field[data-provider]").forEach((el) => {
    el.classList.toggle("on", el.dataset.provider === provider);
  });
  const baseEl = $("cfg-ds-base");
  const modelEl = $("cfg-ds-model");
  if (preset) {
    const knownBases = Object.values(presets).map((p) => p.base_url).filter(Boolean);
    const base = baseEl.value.trim();
    const model = modelEl.value.trim();
    const force = !!opts.force;
    // 接口地址：空、或明显是别家的 → 用预设
    if (force || !base || (knownBases.includes(base) && base !== preset.base_url)) {
      baseEl.value = preset.base_url || "";
    }
    // 模型名：空、或是别家服务商的残留脏值 → 用预设；用户自填的自定义名保留
    if (force || !model || isForeignModel(provider, model)) {
      modelEl.value = preset.model || "";
    }
  }
  renderModelChips(provider);
  updateAiHint();
}

async function loadConfig() {
  try {
    const cfg = await api("/api/config");
    PROVIDER_PRESETS = cfg.providers || {};
    for (const [k, id] of Object.entries(CONFIG_MAP)) {
      if (cfg[k]) $(id).value = cfg[k];
    }
    $("cfg-provider").value = cfg.ai_provider || "deepseek";
    if (cfg.serp_providers) SERP_PROVIDERS = cfg.serp_providers;
    syncSerpUI(cfg.serp_provider || "serpbase");
    if (cfg.provider_models) PROVIDER_MODELS = cfg.provider_models;
    if (cfg.legacy_model_aliases) LEGACY_ALIASES = cfg.legacy_model_aliases;
    syncProviderUI($("cfg-provider").value);
    renderVersion(cfg.version);
  } catch (e) { /* ignore */ }
}

function renderVersion(v) {
  const el = $("ver-footer");
  if (!el) return;
  el.textContent = v && v.short
    ? `版本 v${v.short} · ${v.date || ""}`
    : "版本未知";
}

$("cfg-provider").addEventListener("change", () => {
  syncProviderUI($("cfg-provider").value, { force: true });
});

$("cfg-serp-provider").addEventListener("change", (e) => {
  syncSerpUI(e.target.value);
});

// ---------- ③ 标准说明书（SKILL.md）状态与预览 ----------
let SKILL_CONTENT = "";

async function loadSkillStatus() {
  const el = $("skill-status");
  if (!el) return;
  el.classList.remove("ok", "err");
  try {
    const r = await api("/api/skill");
    SKILL_CONTENT = r.content || "";
    if (r.ok && r.loaded) {
      el.classList.add("ok");
      el.innerHTML =
        `<span class="dot"></span>标准已加载：${escapeHtml(r.path)} ${escapeHtml(r.version)}`;
    } else {
      el.classList.add("err");
      el.innerHTML =
        `<span class="dot"></span>标准未接上：${escapeHtml(r.error || "读不到标准文件")}`;
    }
  } catch (e) {
    el.classList.add("err");
    el.innerHTML = `<span class="dot"></span>标准状态查询失败：${escapeHtml(e.message)}`;
  }
}

$("btn-skill-preview").addEventListener("click", () => {
  if (!SKILL_CONTENT) {
    showModal(
      "标准说明书",
      `<p>尚未读到标准内容，请确认 templates/fitfeverwear-seo-content-SKILL.md 是否存在。</p>`,
      false
    );
    return;
  }
  showModal(
    "标准说明书（SKILL.md）",
    `<div class="skill-md"><pre>${escapeHtml(SKILL_CONTENT)}</pre></div>`,
    false,
    { okLabel: "关闭", cancelLabel: null }
  );
});

function collectConfigBody() {
  return {
    serp_provider: $("cfg-serp-provider").value,
    serper_api_key: $("cfg-serper").value.trim(),
    serpbase_api_key: $("cfg-serpbase").value.trim(),
    ai_provider: $("cfg-provider").value,
    deepseek_api_key: $("cfg-key-deepseek").value.trim(),
    u2_flash_api_key: $("cfg-key-u2-flash").value.trim(),
    spark_x26_api_key: $("cfg-key-spark-x2.6").value.trim(),
    custom_api_key: $("cfg-key-custom").value.trim(),
    deepseek_base_url: $("cfg-ds-base").value.trim(),
    deepseek_model: $("cfg-ds-model").value.trim(),
    wp_url: $("cfg-wp-url").value.trim(),
    wp_user: $("cfg-wp-user").value.trim(),
    wp_app_password: $("cfg-wp-pwd").value.trim(),
    gsc_site_url: $("cfg-gsc-site").value.trim(),
    gsc_credentials_path: $("cfg-gsc-cred").value.trim(),
    psi_api_key: $("cfg-psi-key").value.trim(),
    proxy: $("cfg-proxy").value.trim(),
  };
}

async function saveConfig() {
  const msg = $("config-msg");
  try {
    await post("/api/config", collectConfigBody());
    msg.textContent = "✓ 已保存";
    msg.className = "msg-ok";
    checkConfig();
    return true;
  } catch (e) {
    msg.textContent = "✗ " + e.message;
    msg.className = "msg-err";
    return false;
  }
}

$("btn-save-config").addEventListener("click", saveConfig);

// 测试当前表单里的 AI 接口能否连通，结果用弹窗提示
$("btn-test-ai").addEventListener("click", async () => {
  const btn = $("btn-test-ai");
  const provider = $("cfg-provider").value;
  btn.disabled = true;
  btn.textContent = "测试中…";
  try {
    const data = await post("/api/test-ai", {
      provider: provider,
      api_key: ($(KEY_FIELD[provider]) || $("cfg-key-deepseek")).value.trim(),
      base_url: $("cfg-ds-base").value.trim(),
      model: $("cfg-ds-model").value.trim(),
    });
    showModal("✓ 连接成功", `
      <p><b>服务商：</b>${escapeHtml(data.name)}</p>
      <p><b>模型：</b>${escapeHtml(data.model)}</p>
      <p><b>接口：</b>${escapeHtml(data.base_url)}/chat/completions</p>
      ${data.reply ? `<p><b>模型回复：</b>“${escapeHtml(data.reply)}”</p>` : ""}
      <p class="hint">该模型已可用于「③ 文章生成」。</p>
    `, true);
  } catch (e) {
    showModal("✗ 连接失败", `
      <p>${escapeHtml(e.message)}</p>
      <p class="hint">常见原因：API Key 填错或已失效、模型名不存在、当日免费额度用尽、网络受限。</p>
    `, false);
  } finally {
    btn.disabled = false;
    btn.textContent = "测试连接";
  }
});

// 通用配置连通性测试：点击按钮 → 调 /api/test-config → 状态位显示"是否通"
async function testConfig(target, btnId, statusId, body) {
  const btn = $(btnId);
  const status = $(statusId);
  btn.disabled = true;
  btn.textContent = "测试中…";
  status.className = "test-status";
  status.textContent = "";
  try {
    const data = await post("/api/test-config", Object.assign({ target }, body));
    status.className = "test-status ok";
    status.textContent = "✓ " + (data.message || "连接成功");
  } catch (e) {
    status.className = "test-status err";
    status.textContent = "✗ " + e.message;
  } finally {
    btn.disabled = false;
    btn.textContent = "测试连接";
  }
}

$("btn-test-serp").addEventListener("click", () => {
  const provider = $("cfg-serp-provider").value;
  const keyField = provider === "serpbase" ? "cfg-serpbase" : "cfg-serper";
  testConfig("serp", "btn-test-serp", "serp-test-status", {
    provider,
    api_key: ($(keyField) || $("cfg-serpbase")).value.trim(),
  });
});

$("btn-test-wp").addEventListener("click", () => {
  testConfig("wordpress", "btn-test-wp", "wp-test-status", {
    wp_url: $("cfg-wp-url").value.trim(),
    wp_user: $("cfg-wp-user").value.trim(),
    wp_app_password: $("cfg-wp-pwd").value.trim(),
  });
});

$("btn-test-gsc").addEventListener("click", () => {
  testConfig("gsc", "btn-test-gsc", "gsc-test-status", {
    gsc_site_url: $("cfg-gsc-site").value.trim(),
    gsc_credentials_path: $("cfg-gsc-cred").value.trim(),
  });
});

$("btn-gsc-oauth").addEventListener("click", async () => {
  const st = $("gsc-oauth-status");
  st.textContent = "正在获取授权链接…";
  try {
    const d = await post("/api/gsc/oauth/start", {});
    window.open(d.url, "_blank");
    st.textContent = "已打开 Google 授权页，完成后自动保存 token";
  } catch (e) {
    st.textContent = "✗ " + e.message;
  }
});

$("btn-test-psi").addEventListener("click", () => {
  testConfig("psi", "btn-test-psi", "psi-test-status", {
    api_key: $("cfg-psi-key").value.trim(),
  });
});

// ---------- 客户档案 ----------
// 每个客户一份独立配置（data/profiles/*.json），切换后下方表单与所有功能都用所选档案。
let PROFILES = [];
let MODELS_KEYS = {};

function profileMsg(text, ok) {
  const el = $("profile-msg");
  el.textContent = text || "";
  el.className = text ? (ok ? "msg-ok" : "msg-err") : "";
}

async function loadProfiles() {
  try {
    const d = await api("/api/profiles");
    PROFILES = d.profiles || [];
    MODELS_KEYS = d.models_keys || {};
    const active = d.active || "";
    $("profile-select").innerHTML = PROFILES.map((p) =>
      `<option value="${escapeHtml(p.name)}"${p.name === active ? " selected" : ""}>${escapeHtml(p.name)}${p.broken ? "（损坏）" : ""}</option>`
    ).join("");
    $("profile-list").innerHTML = PROFILES.map((p) =>
      `<span class="profile-chip${p.active ? " on" : ""}${p.broken ? " broken" : ""}" title="${escapeHtml(p.wp_url || "")}">${escapeHtml(p.name)}<em>${escapeHtml((p.modules || []).join(" ") || "未配置")}</em></span>`
    ).join("");
    profileMsg("");
  } catch (e) {
    profileMsg("档案列表获取失败：" + e.message, false);
  }
}

// 档案变动后：刷新列表 + 重新拉取当前档案填充主表单
async function refreshProfileContext() {
  await loadProfiles();
  await loadConfig();
  checkConfig();
}

$("profile-select").addEventListener("change", async () => {
  const name = $("profile-select").value;
  if (!name) return;
  try {
    await post("/api/profiles", { action: "activate", name });
    await refreshProfileContext();
    profileMsg("已切换到 " + name, true);
  } catch (e) {
    profileMsg(e.message, false);
  }
});

// 通用「输入名称」弹窗（webview 里没有原生 prompt，用模态框代替）
function askInput(title, placeholder, value, onOk) {
  showModal(title, `<label>${escapeHtml(title)}<input id="ask-input" value="${escapeHtml(value || "")}" placeholder="${escapeHtml(placeholder)}"></label>`, true, {
    onOk: () => {
      const v = $("ask-input").value.trim();
      closeModal();
      if (v) onOk(v);
    },
  });
}

$("btn-dup-profile").addEventListener("click", () => {
  const cur = $("profile-select").value;
  if (!cur) return;
  askInput("复制客户档案", "新档案名，留空自动命名", "", async (n) => {
    try {
      const r = await post("/api/profiles", { action: "duplicate", source: cur, name: n, activate: true });
      await refreshProfileContext();
      profileMsg("已复制为 " + r.name + " 并启用", true);
    } catch (e) { profileMsg(e.message, false); }
  });
});

$("btn-rename-profile").addEventListener("click", () => {
  const cur = $("profile-select").value;
  if (!cur) return;
  askInput("重命名档案", "新名称（字母/数字/./-）", cur, async (n) => {
    try {
      const r = await post("/api/profiles", { action: "rename", name: cur, new_name: n });
      await refreshProfileContext();
      profileMsg("已重命名为 " + r.name, true);
    } catch (e) { profileMsg(e.message, false); }
  });
});

$("btn-del-profile").addEventListener("click", () => {
  const cur = $("profile-select").value;
  if (!cur) return;
  showModal(
    "删除客户档案",
    `<p>确定删除档案 <b>${escapeHtml(cur)}</b>？该客户的全部密钥将一并删除，不可恢复。</p>`,
    false,
    {
      okLabel: "删除", cancelLabel: "取消",
      onOk: async () => {
        closeModal();
        try {
          await post("/api/profiles", { action: "delete", name: cur });
          await refreshProfileContext();
          profileMsg("已删除 " + cur, true);
        } catch (e) { profileMsg(e.message, false); }
      },
    }
  );
});

$("btn-export-profile").addEventListener("click", () => {
  const cur = $("profile-select").value;
  if (!cur) return;
  const a = document.createElement("a");
  a.href = "/api/profiles/export?name=" + encodeURIComponent(cur);
  a.download = cur + ".json";
  document.body.appendChild(a);
  a.click();
  a.remove();
});

// ---------- 自动备份 / 恢复 ----------
// 每次保存配置、重命名档案都会自动留快照（data/backups/profiles/，每档最多 20 份）。
async function openBackups() {
  const cur = $("profile-select").value;
  if (!cur) return;
  let d;
  try {
    d = await api("/api/profiles/backups?name=" + encodeURIComponent(cur));
  } catch (e) {
    profileMsg("备份列表获取失败：" + e.message, false);
    return;
  }
  const list = d.backups || [];
  const rows = list.length
    ? list.map((b) => `
      <div class="bk-row">
        <span class="bk-time">${escapeHtml(b.created_at)}</span>
        <span class="bk-size">${(b.size / 1024).toFixed(1)} KB</span>
        ${b.active ? '<span class="bk-cur">当前</span>' : ""}
        <button type="button" class="bk-restore" data-file="${escapeHtml(b.file)}">恢复此版</button>
        <a class="bk-dl" href="/api/profiles/backups/download?file=${encodeURIComponent(b.file)}" download>下载</a>
      </div>`).join("")
    : '<p class="hint">暂无备份；保存配置或重命名后会自动生成。</p>';
  showModal(
    "备份历史 · " + cur,
    `<p class="hint">每次保存配置、重命名档案都会自动留一份快照（每个客户最多保留最近 20 份）。<br>「恢复此版」会用该快照覆盖当前档案并立即启用；恢复前会把现内容再自动备份一次。</p>
     ${rows}
     <p style="margin-top:8px"><button type="button" id="bk-now">立即备份当前配置</button></p>`,
    false,
    { cancelLabel: "关闭" }
  );
  $("modal-body").classList.add("scroll");
  $("bk-now").addEventListener("click", async () => {
    try {
      const r = await post("/api/profiles/backup", { name: cur });
      closeModal();
      profileMsg("已备份：" + r.file, true);
      openBackups();
    } catch (e) {
      closeModal();
      profileMsg(e.message, false);
    }
  });
}

$("btn-backups-profile").addEventListener("click", openBackups);

// 一键导出「全部档案 + 自动备份」压缩包（仓库外保存用；含明文密钥）
$("btn-bundle-profile").addEventListener("click", () => {
  showModal(
    "导出配置备份包",
    `<p>将把 <b>全部客户档案</b> 与 <b>自动备份快照</b> 打包为一个 zip（含明文密钥），可保存到网盘 / 移动硬盘等仓库外位置。<br>确定导出？</p>`,
    false,
    {
      okLabel: "导出 zip",
      cancelLabel: "取消",
      onOk: () => {
        closeModal();
        const a = document.createElement("a");
        a.href = "/api/profiles/export-bundle";
        a.download = "ffw-config-backup.zip";
        document.body.appendChild(a);
        a.click();
        a.remove();
        profileMsg("已导出备份压缩包，请保存到仓库外的存储介质", true);
      },
    }
  );
});

// 备份列表里的「恢复此版」（事件委托，因为弹窗内容每次重渲染）
document.addEventListener("click", (e) => {
  const btn = e.target.closest && e.target.closest(".bk-restore");
  if (!btn) return;
  const file = btn.getAttribute("data-file");
  const cur = $("profile-select").value;
  showModal(
    "恢复备份",
    `<p>将用快照 <b>${escapeHtml(file)}</b> 覆盖档案 <b>${escapeHtml(cur)}</b> 并立即启用；当前内容会先自动备份一份。确定？</p>`,
    false,
    {
      okLabel: "恢复",
      cancelLabel: "取消",
      onOk: async () => {
        closeModal();
        try {
          await post("/api/profiles/restore", { file, name: cur, activate: true });
          await refreshProfileContext();
          profileMsg("已恢复到 " + file, true);
        } catch (err) {
          profileMsg(err.message, false);
        }
      },
    }
  );
});

$("btn-import-profile").addEventListener("click", () => $("import-file").click());
$("import-file").addEventListener("change", async (e) => {
  const f = e.target.files && e.target.files[0];
  e.target.value = "";
  if (!f) return;
  try {
    const data = JSON.parse(await f.text());
    const r = await post("/api/profiles/import", {
      name: f.name.replace(/\.json$/i, ""),
      data,
      activate: true,
    });
    await refreshProfileContext();
    profileMsg("已导入并启用 " + r.name, true);
  } catch (err) {
    profileMsg("导入失败：" + err.message, false);
  }
});

// ---------- 新建客户向导 ----------
const WIZ_MODS = [
  ["serp", "① SERP 数据采集"],
  ["ai", "③ AI 文章生成"],
  ["wp", "④ WordPress 发布"],
  ["gsc", "⑤ Google 收录检查"],
  ["psi", "⑥ PSI 技术检查"],
  ["wc", "⑦ WooCommerce 审计"],
  ["fb", "⑧ Facebook 发帖（暂不可用：缺 Page Token）"],
];

function wizDomain(site) {
  return (site || "")
    .replace(/^https?:\/\//i, "")
    .replace(/^sc-domain:/i, "")
    .replace(/^www\./, "")
    .split("/")[0]
    .trim()
    .toLowerCase();
}

function wizOn(key) {
  const cb = $("wiz-mod-" + key);
  return !!(cb && cb.checked);
}

function openWizard() {
  const srcOpts = ['<option value="">不复制，从零开始</option>']
    .concat(PROFILES.filter((p) => !p.broken)
      .map((p) => `<option value="${escapeHtml(p.name)}">${escapeHtml(p.name)}</option>`))
    .join("");
  const mods = WIZ_MODS.map(([k, label]) =>
    `<label class="wiz-mod"><input type="checkbox" id="wiz-mod-${k}"${["serp", "ai", "wp", "gsc"].includes(k) ? " checked" : ""}> ${label}</label>`
  ).join("");
  showModal(
    "新建客户配置向导",
    `<p class="hint">只需站点 + 所选模块的凭据，其余留空后续再补。带 <span class="req">*</span> 的建议填写。</p>
     <label>站点 URL <span class="req">*</span><input id="wiz-site" placeholder="https://acme.com"></label>
     <label>档案名（默认取域名）<input id="wiz-name" placeholder="acme.com"></label>
     <label>复制已有客户（可选）<select id="wiz-clone">${srcOpts}</select></label>
     <div class="wiz-mods">${mods}</div>
     <div id="wiz-derived" class="hint"></div>
     <div id="wiz-fields"></div>
     <label>代理（可选，所有模块共用）<input id="wiz-proxy" placeholder="http://127.0.0.1:7897，留空走系统代理"></label>
     <div id="wiz-tests"></div>
     <div class="row">
       <button id="wiz-test" type="button">测试已填项</button>
       <button id="wiz-generate" type="button" class="primary">生成配置</button>
     </div>`,
    true,
    { hideOk: true, cancelLabel: "关闭" }
  );
  $("modal-mask").querySelector(".modal").classList.add("wide");
  $("modal-body").classList.add("scroll");
  $("modal-title").className = "";

  $("wiz-site").addEventListener("input", () => {
    const site = $("wiz-site").value.trim();
    const d = wizDomain(site);
    const nameEl = $("wiz-name");
    if (!nameEl.value || nameEl.dataset.auto === "1") {
      nameEl.value = d;
      nameEl.dataset.auto = "1";
    }
    $("wiz-derived").textContent = d
      ? `将生成：wp_url=${site || "…"} · gsc_site_url=sc-domain:${d}`
      : "";
  });

  WIZ_MODS.forEach(([k]) => {
    $("wiz-mod-" + k).addEventListener("change", renderWizFields);
  });

  $("wiz-clone").addEventListener("change", async () => {
    const src = $("wiz-clone").value;
    if (!src) { renderWizFields(); return; }
    try {
      const d = await api("/api/profiles/detail?name=" + encodeURIComponent(src));
      prefillWizard(d.config || {});
    } catch (e) {
      console.warn("读取源档案失败：", e.message);
    }
  });

  $("wiz-test").addEventListener("click", () => wizRunTests());
  $("wiz-generate").addEventListener("click", wizGenerate);

  renderWizFields();
}

function renderWizFields() {
  let h = "";
  if (wizOn("serp")) {
    h += `<div class="wiz-sec"><h4>① SERP 数据源</h4>
      <label>数据源<select id="wiz-serp-provider">
        <option value="serpbase">SerpBase</option>
        <option value="serper">Serper.dev</option>
      </select></label>
      <label>API Key<input id="wiz-serp-key" type="password" placeholder="对应数据源的 Key"></label></div>`;
  }
  if (wizOn("ai")) {
    // 后端 jsonify 会按字母排序，这里固定展示顺序（自定义排最后）
    const order = ["deepseek", "u2-flash", "spark-x2.6", "custom"];
    const keys = [
      ...order.filter((k) => PROVIDER_PRESETS[k]),
      ...Object.keys(PROVIDER_PRESETS).filter((k) => !order.includes(k)),
    ];
    const opts = keys
      .map((k) => `<option value="${k}">${escapeHtml(PROVIDER_PRESETS[k].name || k)}</option>`)
      .join("");
    h += `<div class="wiz-sec"><h4>③ AI 模型</h4>
      <label>服务商<select id="wiz-ai-provider">${opts}</select></label>
      <label>API Key<input id="wiz-ai-key" type="password" placeholder="所选服务商的 Key"></label>
      <label>Base URL<input id="wiz-ai-base" placeholder="选择服务商后自动填入"></label>
      <label>Model<input id="wiz-ai-model" placeholder="选择服务商后自动填入"></label>
      <p class="hint" id="wiz-seed-hint"></p>
      <button id="wiz-seed" type="button">从本机 models.json 带出 Key</button></div>`;
  }
  if (wizOn("wp")) {
    h += `<div class="wiz-sec"><h4>④ WordPress</h4>
      <label>用户名<input id="wiz-wp-user" placeholder="WordPress 用户名"></label>
      <label>应用密码<input id="wiz-wp-pwd" type="password" placeholder="用户 → 个人资料 → 应用密码"></label></div>`;
  }
  if (wizOn("gsc")) {
    h += `<div class="wiz-sec"><h4>⑤ Google Search Console</h4>
      <label>服务账号凭据（可选，相对项目根）<input id="wiz-gsc-cred" placeholder="留空可稍后在配置页用浏览器授权"></label>
      <p class="hint">站点 URL 已由顶部域名自动生成。<b>个人 Google 账户</b>无需凭据文件：安装后在「⚙ 配置」→ GSC 点「🌐 浏览器授权」即可。</p></div>`;
  }
  if (wizOn("psi")) {
    h += `<div class="wiz-sec"><h4>⑥ PageSpeed Insights</h4>
      <label>Google API Key<input id="wiz-psi-key" type="password" placeholder="需启用 PageSpeed Insights API"></label></div>`;
  }
  if (wizOn("wc")) {
    h += `<div class="wiz-sec"><h4>⑦ WooCommerce</h4>
      <label>Consumer Key<input id="wiz-wc-key" type="password" placeholder="WooCommerce → 设置 → 高级 → REST API"></label>
      <label>Consumer Secret<input id="wiz-wc-secret" type="password"></label></div>`;
  }
  if (wizOn("fb")) {
    h += `<div class="wiz-sec"><h4>⑧ Facebook</h4>
      <label>Page ID<input id="wiz-fb-id" placeholder="主页 ID"></label>
      <label>Page Access Token<input id="wiz-fb-token" type="password" placeholder="60 天有效"></label></div>`;
  }
  $("wiz-fields").innerHTML = h;

  const provEl = $("wiz-ai-provider");
  if (provEl) {
    provEl.addEventListener("change", syncWizAi);
    syncWizAi();
  }
  const seedBtn = $("wiz-seed");
  if (seedBtn) {
    seedBtn.addEventListener("click", () => {
      const p = $("wiz-ai-provider").value;
      const fld = (PROVIDER_PRESETS[p] || {}).key || "deepseek_api_key";
      const v = MODELS_KEYS[fld];
      if (v) {
        $("wiz-ai-key").value = v;
        $("wiz-seed-hint").textContent = "已填入 " + fld;
      } else {
        $("wiz-seed-hint").textContent = "本机 models.json 里没有该服务商的 Key";
      }
    });
  }
}

function syncWizAi() {
  const p = $("wiz-ai-provider").value;
  const preset = PROVIDER_PRESETS[p] || {};
  const baseEl = $("wiz-ai-base");
  const modelEl = $("wiz-ai-model");
  if (preset.base_url !== undefined && !baseEl.value.trim()) baseEl.value = preset.base_url || "";
  if (preset.model !== undefined && !modelEl.value.trim()) modelEl.value = preset.model || "";
}

function prefillWizard(cfg) {
  const site = cfg.wp_url || (cfg.gsc_site_url || "").replace(/^sc-domain:/, "");
  $("wiz-site").value = site || "";
  $("wiz-site").dispatchEvent(new Event("input"));

  const on = {
    serp: !!(cfg.serpbase_api_key || cfg.serper_api_key),
    ai: !!(cfg.deepseek_api_key || cfg.u2_flash_api_key || cfg.spark_x26_api_key),
    wp: !!cfg.wp_user,
    gsc: !!cfg.gsc_site_url,
    psi: !!(cfg.psi_api_key || cfg.gcp_sa_credentials),
    wc: !!cfg.wc_consumer_key,
    fb: !!cfg.fb_page_id,
  };
  WIZ_MODS.forEach(([k]) => {
    const cb = $("wiz-mod-" + k);
    if (cb) cb.checked = !!on[k];
  });
  renderWizFields();

  if (on.serp) {
    $("wiz-serp-provider").value = cfg.serp_provider || "serpbase";
    $("wiz-serp-key").value = cfg.serpbase_api_key || cfg.serper_api_key || "";
  }
  if (on.ai) {
    const prov = cfg.ai_provider || "deepseek";
    $("wiz-ai-provider").value = PROVIDER_PRESETS[prov] ? prov : "custom";
    syncWizAi();
    const fld = (PROVIDER_PRESETS[$("wiz-ai-provider").value] || {}).key || "deepseek_api_key";
    $("wiz-ai-key").value = cfg[fld] || cfg.deepseek_api_key || "";
    if (cfg.deepseek_base_url) $("wiz-ai-base").value = cfg.deepseek_base_url;
    if (cfg.deepseek_model) $("wiz-ai-model").value = cfg.deepseek_model;
  }
  if (on.wp) {
    $("wiz-wp-user").value = cfg.wp_user || "";
    if (cfg.wp_app_password) $("wiz-wp-pwd").value = cfg.wp_app_password;
  }
  if (on.gsc && cfg.gsc_credentials_path) $("wiz-gsc-cred").value = cfg.gsc_credentials_path;
  if (on.psi && cfg.psi_api_key) $("wiz-psi-key").value = cfg.psi_api_key;
  if (on.wc) {
    $("wiz-wc-key").value = cfg.wc_consumer_key || "";
    $("wiz-wc-secret").value = cfg.wc_consumer_secret || "";
  }
  if (on.fb) {
    $("wiz-fb-id").value = cfg.fb_page_id || "";
    $("wiz-fb-token").value = cfg.fb_page_token || "";
  }
  if (cfg.proxy) $("wiz-proxy").value = cfg.proxy;
}

function wizCollect() {
  const site = $("wiz-site").value.trim();
  const d = wizDomain(site);
  const cfg = {};
  if (site) cfg.wp_url = site;
  if (d) cfg.gsc_site_url = "sc-domain:" + d;

  if (wizOn("serp")) {
    cfg.serp_provider = $("wiz-serp-provider").value;
    const k = $("wiz-serp-key").value.trim();
    if (k) {
      if (cfg.serp_provider === "serper") cfg.serper_api_key = k;
      else cfg.serpbase_api_key = k;
    }
  }
  if (wizOn("ai")) {
    const p = $("wiz-ai-provider").value;
    cfg.ai_provider = p;
    const fld = (PROVIDER_PRESETS[p] || {}).key || "deepseek_api_key";
    const k = $("wiz-ai-key").value.trim();
    if (k) cfg[fld] = k;
    if ($("wiz-ai-base").value.trim()) cfg.deepseek_base_url = $("wiz-ai-base").value.trim();
    if ($("wiz-ai-model").value.trim()) cfg.deepseek_model = $("wiz-ai-model").value.trim();
  }
  if (wizOn("wp")) {
    if ($("wiz-wp-user").value.trim()) cfg.wp_user = $("wiz-wp-user").value.trim();
    if ($("wiz-wp-pwd").value.trim()) cfg.wp_app_password = $("wiz-wp-pwd").value.trim();
  }
  if (wizOn("gsc")) {
    const c = $("wiz-gsc-cred").value.trim();
    if (c) cfg.gsc_credentials_path = c;
  }
  if (wizOn("psi")) {
    const k = $("wiz-psi-key").value.trim();
    if (k) cfg.psi_api_key = k;
  }
  if (wizOn("wc")) {
    if ($("wiz-wc-key").value.trim()) cfg.wc_consumer_key = $("wiz-wc-key").value.trim();
    if ($("wiz-wc-secret").value.trim()) cfg.wc_consumer_secret = $("wiz-wc-secret").value.trim();
  }
  if (wizOn("fb")) {
    if ($("wiz-fb-id").value.trim()) cfg.fb_page_id = $("wiz-fb-id").value.trim();
    if ($("wiz-fb-token").value.trim()) cfg.fb_page_token = $("wiz-fb-token").value.trim();
  }
  const proxy = $("wiz-proxy").value.trim();
  if (proxy) cfg.proxy = proxy;
  return cfg;
}

async function wizRunTests() {
  const cfg = wizCollect();
  const box = $("wiz-tests");
  box.innerHTML = '<p class="hint">测试中…（每项约数秒，请稍候）</p>';
  const rows = [];

  async function run(label, fn) {
    try {
      const r = await fn();
      rows.push(`<div class="trow ok">✓ ${escapeHtml(label)}：${escapeHtml(r.message || "连接成功")}</div>`);
    } catch (e) {
      rows.push(`<div class="trow err">✗ ${escapeHtml(label)}：${escapeHtml(e.message)}</div>`);
    }
  }

  if (wizOn("serp") && (cfg.serpbase_api_key || cfg.serper_api_key)) {
    await run("SERP", () => post("/api/test-config", {
      target: "serp", provider: cfg.serp_provider,
      api_key: cfg.serp_provider === "serper" ? cfg.serper_api_key : cfg.serpbase_api_key,
    }));
  }
  if (wizOn("ai") && (cfg.deepseek_api_key || cfg.u2_flash_api_key || cfg.spark_x26_api_key)) {
    const p = cfg.ai_provider || "deepseek";
    const fld = (PROVIDER_PRESETS[p] || {}).key || "deepseek_api_key";
    await run("AI 模型", () => post("/api/test-ai", {
      provider: p, api_key: cfg[fld],
      base_url: cfg.deepseek_base_url || "", model: cfg.deepseek_model || "",
    }));
  }
  if (wizOn("wp") && cfg.wp_user && cfg.wp_app_password) {
    await run("WordPress", () => post("/api/test-config", {
      target: "wordpress", wp_url: cfg.wp_url, wp_user: cfg.wp_user, wp_app_password: cfg.wp_app_password,
    }));
  }
  if (wizOn("gsc") && cfg.gsc_site_url && cfg.gsc_credentials_path) {
    await run("GSC", () => post("/api/test-config", {
      target: "gsc", gsc_site_url: cfg.gsc_site_url, gsc_credentials_path: cfg.gsc_credentials_path,
    }));
  }
  if (wizOn("psi") && cfg.psi_api_key) {
    await run("PSI", () => post("/api/test-config", { target: "psi", api_key: cfg.psi_api_key }));
  }

  box.innerHTML = rows.length
    ? `<div class="wiz-test-box">${rows.join("")}<p class="hint">失败的项仍可先保存，之后再到配置页补填。</p></div>`
    : '<p class="hint">没有可测试的已填项。</p>';
}

async function wizGenerate() {
  const cfg = wizCollect();
  const name = ($("wiz-name").value.trim() || wizDomain(cfg.wp_url) || "default");
  const btn = $("wiz-generate");
  btn.disabled = true;
  btn.textContent = "生成中…";
  try {
    const r = await post("/api/profiles", { action: "create", name, config: cfg, activate: true });
    closeModal();
    await refreshProfileContext();
    profileMsg("已生成并启用档案 " + r.name, true);
  } catch (e) {
    btn.disabled = false;
    btn.textContent = "生成配置";
    $("wiz-tests").innerHTML = `<p class="msg-err">生成失败：${escapeHtml(e.message)}</p>`;
  }
}

$("btn-wizard").addEventListener("click", openWizard);

// ---------- ① 数据采集 ----------
function selectedChannels() {
  return [...document.querySelectorAll(".collect-channel:checked")].map((el) => el.value);
}

function collectPayload(dryRun) {
  const custom = $("collect-queries").value.trim();
  const payload = {
    queries: custom,
    gl: $("collect-gl").value.trim() || "us",
    hl: $("collect-hl").value.trim() || "en",
    channels: selectedChannels(),
    dry_run: dryRun,
  };
  // 自定义检索式优先；没有才用种子词 + 模式展开
  if (!custom) {
    payload.seed = $("collect-seed").value.trim();
    payload.mode = $("collect-mode").value;
    payload.competitor = $("collect-competitor").value.trim();
  }
  return payload;
}

function renderCollectPlan(expanded) {
  const plan = $("collect-plan");
  if (!expanded || !expanded.length) {
    plan.innerHTML = "";
    return;
  }
  let html = `<p class="hint">将发起 ${expanded.length} 条检索式（消耗 ${SERP_PROVIDER_NAME} ${expanded.length} 次调用）：</p>`;
  html += `<table class="mini"><tr><th>通道</th><th>平台</th><th>检索式</th></tr>`;
  for (const item of expanded) {
    html += `<tr><td>${escapeHtml(item.channel)}</td><td>${escapeHtml(item.platform || "google")}</td><td><code>${escapeHtml(item.query)}</code></td></tr>`;
  }
  plan.innerHTML = html + "</table>";
}

// 渠道改动后清掉旧的检索式预览，避免与当前选择不一致
[...document.querySelectorAll(".collect-channel")].forEach((el) => {
  el.addEventListener("change", () => {
    $("collect-plan").innerHTML = "";
  });
});

$("collect-mode").addEventListener("change", () => {
  const deep = $("collect-mode").value === "deep";
  $("collect-competitor-wrap").classList.toggle("hidden", !deep);
});

$("btn-collect-preview").addEventListener("click", async () => {
  const btn = $("btn-collect-preview");
  const result = $("collect-result");
  btn.disabled = true;
  result.innerHTML = "";
  try {
    const data = await post("/api/collect", collectPayload(true));
    renderCollectPlan(data.expanded);
    result.innerHTML = `<p class="msg-ok">✓ 已展开 ${data.queries} 条检索式（dry-run，未调用 API）</p>`;
  } catch (e) {
    result.innerHTML = `<p class="msg-err">✗ ${e.message}</p>`;
  } finally {
    btn.disabled = false;
  }
});

$("btn-collect").addEventListener("click", async () => {
  const btn = $("btn-collect");
  const result = $("collect-result");
  btn.disabled = true;
  btn.textContent = "采集中…";
  result.innerHTML = "";
  try {
    const data = await post("/api/collect", collectPayload(false));
    renderCollectPlan(data.expanded);
    let html = `<p class="msg-ok">✓ 采集完成：${data.queries} 个关键词，共 ${data.rows} 条结果 → ${data.file}</p>`;
    if (data.preview && data.preview.length) {
      html += "<table><tr><th>通道</th><th>类型</th><th>位置</th><th>标题</th><th>检索式</th></tr>";
      for (const r of data.preview) {
        html += `<tr><td>${escapeHtml(r.channel || "")}</td><td>${r.type}</td><td>${r.position ?? "-"}</td><td>${escapeHtml(r.title)}</td><td>${escapeHtml(r.query)}</td></tr>`;
      }
      html += "</table>";
    }
    result.innerHTML = html;
    loadFiles();
  } catch (e) {
    result.innerHTML = `<p class="msg-err">✗ ${e.message}</p>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "开始采集";
  }
});

// ---------- ② 选题评分 ----------
$("btn-scoring").addEventListener("click", async () => {
  const btn = $("btn-scoring");
  const result = $("scoring-result");
  btn.disabled = true;
  btn.textContent = "生成中…";
  try {
    const data = await post("/api/scoring", {});
    result.innerHTML = `<p class="msg-ok">✓ 评分表已生成 → ${data.file}</p>
      <p class="hint">打开 Excel 填写评分列（1–5 分），加权得分与优先级自动计算。</p>`;
    $("scoring-file").innerHTML = `<a href="/api/download?name=${data.file}" target="_blank">${data.file}</a>`;
    loadFiles();
  } catch (e) {
    result.innerHTML = `<p class="msg-err">✗ ${e.message}</p>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "生成评分表";
  }
});

// ---------- ② 已评分选题 → ③ 一键填入 ----------
const CHANNEL_VALUE = { "Google 通用": "google", "Facebook": "facebook", "Reddit": "reddit", "Quora": "quora" };
async function loadScoredTable() {
  const box = $("scored-table-box");
  try {
    const d = await api("/api/scored-latest");
    if (!d.file) {
      $("scored-file-tag").textContent = "未找到评分表";
      box.innerHTML = '<p class="hint">暂无评分表。先点上方「生成评分表」，在 Excel 填完 8 个维度分后回到本页。</p>';
      return;
    }
    $("scored-file-tag").textContent = String(d.file).split(/[\\/]/).pop();
    if (!d.rows.length) {
      box.innerHTML = '<p class="hint">评分表里还没有可展示的行（需先在 Excel 填写评分）。</p>';
      return;
    }
    const rows = d.rows.map((r) => `
      <tr>
        <td>${escapeHtml(r.topic)}</td>
        <td>${escapeHtml(r.channel || "-")}</td>
        <td class="k">${escapeHtml(r.keyword || "-")}</td>
        <td>${r.score != null
          ? `<span class="badge ${r.band === "P1" ? "badge-ok" : r.band === "P2" ? "badge-warn" : "badge-bad"}">${r.band} ${r.score}</span>`
          : `<span class="hint">${r.filled}/${r.total} 分</span>`}</td>
        <td><button class="small fill-gen" data-topic="${escapeHtml(r.topic)}" data-kw="${escapeHtml(r.keyword || "")}" data-ch="${CHANNEL_VALUE[r.channel] || "google"}">填入③</button></td>
      </tr>`).join("");
    box.innerHTML = `<table class="draft"><thead><tr><th>选题</th><th>渠道</th><th>关键词(来源解析)</th><th>得分/优先级</th><th>操作</th></tr></thead><tbody>${rows}</tbody></table>`;
    box.querySelectorAll("button.fill-gen").forEach((b) => b.addEventListener("click", () => {
      $("gen-channel").value = b.dataset.ch;
      $("gen-topic").value = b.dataset.topic;
      if (b.dataset.kw) $("gen-keyword").value = b.dataset.kw;
      const tip = $("gen-fill-hint");
      tip.textContent = `✓ 已从②带入：${b.dataset.topic}`;
      tip.hidden = false;
      setTimeout(() => { tip.hidden = true; }, 4000);
      document.querySelector('.tab[data-tab="generate"]').click();
    }));
  } catch (e) {
    box.innerHTML = `<p class="msg-err">评分表读取失败：${escapeHtml(e.message)}</p>`;
  }
}

// ---------- ③ 文章生成 ----------
let lastArticle = null;
let lastChannel = "google";
$("btn-generate").addEventListener("click", async () => {
  const btn = $("btn-generate");
  const result = $("generate-result");
  btn.disabled = true;
  btn.textContent = "生成中…";
  $("gen-output").textContent = "";
  try {
    const paa = $("gen-paa").value.split("\n").map((s) => s.trim()).filter(Boolean);
    const channel = $("gen-channel").value;
    const channelName = $("gen-channel").selectedOptions[0].textContent.split(" —— ")[0];
    const data = await postJob("/api/generate-async", {
      topic: $("gen-topic").value.trim(),
      keyword: $("gen-keyword").value.trim(),
      paa_list: paa,
      product_info: $("gen-product").value.trim() || undefined,
      channel,
    }, btn, "生成中…");
    lastArticle = data.markdown;
    lastChannel = channel;
    $("chk-channel").value = channel; // ⑥ 核查跟随本次渠道
    $("gen-output").textContent = data.markdown;
    result.querySelector("pre").style.display = "block";
    $("gen-file").innerHTML = `<a href="/api/download?name=${data.file}" target="_blank">${data.file}</a>`;
    result.insertAdjacentHTML("afterbegin",
      `<p class="msg-ok">✓ 生成完成（${channelName}）→ ${data.file}（请人工核查后再发布）</p>`);
    loadFiles();
  } catch (e) {
    result.insertAdjacentHTML("afterbegin", `<p class="msg-err">✗ ${e.message}</p>`);
  } finally {
    btn.disabled = false;
    btn.textContent = "生成文章";
  }
});

// ---------- ④ 发布 ----------
$("btn-fill-gen").addEventListener("click", () => {
  if (lastArticle) {
    $("pub-content").value = lastArticle;
    const m = lastArticle.match(/^#\s+(.+)$/m);
    if (m) $("pub-title").value = m[1];
  }
});

$("btn-publish").addEventListener("click", async () => {
  const btn = $("btn-publish");
  const result = $("publish-result");
  btn.disabled = true;
  btn.textContent = "发布中…";
  result.innerHTML = "";
  try {
    const data = await post("/api/publish", {
      title: $("pub-title").value.trim(),
      content_md: $("pub-content").value,
      status: $("pub-status").value,
      url: $("jd-url").value.trim() || undefined,
    });
    result.innerHTML = `<p class="msg-ok">✓ 发布成功（ID: ${data.id}）${data.jsonld ? "，已附加 JSON-LD" : ""}</p>
      <p><a href="${data.link}" target="_blank">${data.link}</a></p>`;
  } catch (e) {
    result.innerHTML = `<p class="msg-err">✗ ${e.message}</p>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "发布";
  }
});

// ---------- ⑤ 收录检查 ----------
$("btn-index").addEventListener("click", async () => {
  const btn = $("btn-index");
  const result = $("index-result");
  btn.disabled = true;
  btn.textContent = "检查中…";
  result.innerHTML = "";
  try {
    const data = await post("/api/check-index", { url: $("idx-url").value.trim() });
    const r = data.result || {};
    const status = r.indexStatus || r;
    let html = "";
    if (r.inspectionLink) {
      const link = String(r.inspectionLink).replace(/"/g, "&quot;");
      html += `<p style="margin:0 0 10px"><a href="${link}" target="_blank" rel="noopener">在 Search Console 中打开（可请求编入索引）</a></p>`;
    }
    html += `<pre>${JSON.stringify(status, null, 2)}</pre>`;
    result.innerHTML = html;
  } catch (e) {
    result.innerHTML = `<p class="msg-err">✗ ${e.message}</p>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "检查收录";
  }
});

// ---------- ⑥ 质量与技术检查（P1） ----------
// 核查清单：正文来自「上次生成的文章」或手动粘贴
$("btn-fill-check").addEventListener("click", () => {
  if (lastArticle) {
    $("chk-title").value = "";
    const m = lastArticle.match(/^#\s+(.+)$/m);
    if (m) $("chk-title").value = m[1];
    $("chk-channel").value = lastChannel;
    $("chk-keyword").focus();
  }
});

// 核查清单正文复用 ④ 的 pub-content
function checklistMarkdown() {
  return $("pub-content").value || lastArticle || "";
}

$("btn-checklist").addEventListener("click", async () => {
  const btn = $("btn-checklist");
  const result = $("checklist-result");
  const md = checklistMarkdown();
  if (!md.trim()) {
    result.innerHTML = `<p class="msg-err">✗ 请先填入文章正文（④ 面板或「上次生成的文章」）</p>`;
    return;
  }
  btn.disabled = true;
  btn.textContent = "核查中…";
  result.innerHTML = "";
  const paa = $("chk-paa").value.split("\n").map((s) => s.trim()).filter(Boolean);
  // 渠道跟随上次生成的渠道（用户手动改过则以下拉为准）
  try {
    const data = await post("/api/checklist", {
      markdown: md,
      keyword: $("chk-keyword").value.trim() || null,
      title: $("chk-title").value.trim() || null,
      paa_list: paa,
      ai: $("chk-ai").checked,
      channel: $("chk-channel").value,
    });
    const s = data.summary || {};
    let html = `<p><b>${escapeHtml(data.channel_name || "")}</b>　<b>通过 ${s.pass || 0}</b>　<span style="color:var(--warn)">警告 ${s.warn || 0}</span>　<span style="color:var(--err)">不通过 ${s.fail || 0}</span>　<span class="hint">不适用 ${s.skip || 0}　字数 ${data.word_count}</span></p>`;
    html += `<table class="mini"><thead><tr><th>检查项</th><th>结果</th><th>说明</th></tr></thead><tbody>`;
    for (const c of data.checks || []) {
      const st = c.status === "pass" ? "✅" : c.status === "warn" ? "⚠️" : c.status === "skip" ? "—" : "❌";
      html += `<tr><td>${escapeHtml(c.item)}</td><td>${st}</td><td>${escapeHtml(c.detail || "")}</td></tr>`;
    }
    html += `</tbody></table>`;
    if (data.ai_error) {
      html += `<p class="msg-err">⚠️ AI 核查未执行：${escapeHtml(data.ai_error)}</p>`;
    } else if (Array.isArray(data.ai_claims)) {
      if (!data.ai_claims.length) {
        html += `<p class="msg-ok">✓ AI 核查：未发现无法验证的事实性声明</p>`;
      } else {
        html += `<p class="msg-err">⚠️ AI 核查：${data.ai_claims.length} 条需人工确认</p><ul>`;
        for (const c of data.ai_claims) {
          html += `<li>${escapeHtml(c.claim || "")} — <span class="hint">${escapeHtml(c.why || "")}</span></li>`;
        }
        html += `</ul>`;
      }
    }
    result.innerHTML = html;
  } catch (e) {
    result.innerHTML = `<p class="msg-err">✗ ${escapeHtml(e.message)}</p>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "运行核查";
  }
});

// JSON-LD：标题/URL 填入 + 生成
$("btn-fill-jsonld").addEventListener("click", () => {
  if (lastArticle) {
    const m = lastArticle.match(/^#\s+(.+)$/m);
    if (m) $("jd-title").value = m[1];
  }
});

$("btn-jsonld").addEventListener("click", async () => {
  const btn = $("btn-jsonld");
  const result = $("jsonld-result");
  const md = $("pub-content").value || lastArticle || "";
  const title = $("jd-title").value.trim();
  const url = $("jd-url").value.trim();
  if (!md.trim() || !title || !url) {
    result.innerHTML = `<p class="msg-err">✗ 请填写标题、URL，并确保 ④ 面板有正文</p>`;
    return;
  }
  btn.disabled = true;
  btn.textContent = "生成中…";
  result.innerHTML = "";
  try {
    const data = await post("/api/jsonld", { markdown: md, title, url });
    let html = `<p class="msg-ok">✓ 已生成 ${data.items.length} 个结构化对象：${data.items.map((i) => i.type).join("、")}</p>`;
    html += `<p class="hint">发布时会自动拼在正文开头提交给 WordPress，也可单独复制：</p>`;
    data.scripts.forEach((s, i) => {
      html += `<div style="margin-top:8px"><div style="display:flex;align-items:center;gap:8px;margin-bottom:4px"><b style="font-size:13px">${escapeHtml(data.items[i].type)}</b><button class="copy-btn" data-idx="${i}">复制</button></div><pre style="max-height:180px;overflow:auto">${escapeHtml(s)}</pre></div>`;
    });
    result.innerHTML = html;
    result.querySelectorAll(".copy-btn").forEach((b) => {
      b.addEventListener("click", () => {
        navigator.clipboard.writeText(data.scripts[Number(b.dataset.idx)]).then(() => {
          b.textContent = "已复制";
          setTimeout(() => (b.textContent = "复制"), 1200);
        });
      });
    });
  } catch (e) {
    result.innerHTML = `<p class="msg-err">✗ ${escapeHtml(e.message)}</p>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "生成 JSON-LD";
  }
});

// 技术检查：PSI/CWV/Schema/死链
$("btn-tech-check").addEventListener("click", async () => {
  const btn = $("btn-tech-check");
  const result = $("tech-result");
  const url = $("tc-url").value.trim();
  if (!url) {
    result.innerHTML = `<p class="msg-err">✗ 请填写页面 URL</p>`;
    return;
  }
  btn.disabled = true;
  btn.textContent = "检查中…";
  result.innerHTML = "";
  try {
    const data = await post("/api/tech-check", {
      url,
      strategy: $("tc-strategy").value,
    });
    const r = data.result || {};
    let html = "";
    for (const err of r.errors || []) {
      html += `<p class="msg-err">⚠️ ${escapeHtml(err)}</p>`;
    }
    if (r.psi && r.psi.scores) {
      html += `<h3>PageSpeed Insights（${$("tc-strategy").value === "mobile" ? "移动端" : "桌面端"}）</h3><table class="mini"><tbody>`;
      for (const [cat, label] of Object.entries({ performance: "性能", accessibility: "无障碍", "best-practices": "最佳实践", seo: "SEO" })) {
        const v = r.psi.scores[cat];
        if (v != null) {
          const color = v >= 90 ? "var(--ok)" : v >= 50 ? "var(--warn)" : "var(--err)";
          html += `<tr><td>${label}</td><td style="color:${color};font-weight:600">${Math.round(v)}</td></tr>`;
        }
      }
      html += `</tbody></table>`;
    }
    if (r.cwv && Object.keys(r.cwv).length) {
      html += `<h3>Core Web Vitals</h3><table class="mini"><tbody>`;
      for (const [key, m] of Object.entries(r.cwv)) {
        const icon = { good: "✅", "needs-improvement": "⚠️", poor: "❌" }[m.rating] || "•";
        html += `<tr><td>${escapeHtml(key)}</td><td>${icon} ${escapeHtml(String(m.value))} ${escapeHtml(m.unit || "")}</td></tr>`;
      }
      html += `</tbody></table>`;
    }
    if (r.schema) {
      const types = (r.schema.types || []).join("、") || "无";
      html += `<h3>结构化数据</h3><p style="font-size:13px">共 ${r.schema.count} 个对象：${escapeHtml(types)}</p>`;
      if (r.schema.parse_errors) {
        html += `<p class="msg-err">⚠️ ${r.schema.parse_errors} 处 JSON-LD 解析失败</p>`;
      }
    }
    const m = r.meta || {};
    html += `<h3>Meta</h3><p style="font-size:13px">title=${m.title ? escapeHtml(m.title) : "无"}｜description=${m.description ? `${escapeHtml(m.description)}（${m.description.length} 字）` : "无"}｜canonical=${m.canonical ? escapeHtml(m.canonical) : "无"}｜og_title=${m.og_title ? "有" : "无"}｜og_image=${m.og_image ? "有" : "无"}</p>`;
    const hi = r.html_issues || {};
    const ph = hi.placeholder_images || [];
    const mixed = hi.mixed_content || [];
    html += `<h3>站点探针</h3><p style="font-size:13px">懒加载属性 ${hi.lazy_attrs || 0} 处｜占位图 ${ph.length} 处｜混合内容 http:// ${mixed.length} 处</p>`;
    if (ph.length) {
      html += `<table class="mini"><tbody>`;
      for (const it of ph.slice(0, 5)) {
        html += `<tr><td>${escapeHtml(it.src)}</td><td>→ ${escapeHtml(it.data_src)}</td></tr>`;
      }
      html += `</tbody></table>`;
    }
    if (mixed.length) {
      html += `<table class="mini"><tbody>`;
      for (const u of mixed.slice(0, 5)) {
        html += `<tr><td colspan="2" style="color:var(--warn)">${escapeHtml(u)}</td></tr>`;
      }
      html += `</tbody></table>`;
    }
    if (Array.isArray(r.product_schema)) {
      html += `<h3>Product schema</h3>`;
      if (!r.product_schema.length) {
        html += `<p class="msg-ok">✓ brand / offers（price·availability·shippingDetails·hasMerchantReturnPolicy）/ sku·gtin 齐全</p>`;
      } else {
        html += `<table class="mini"><tbody>`;
        for (const it of r.product_schema) {
          html += `<tr><td style="color:var(--warn)">⚠️ ${escapeHtml(it.item)}</td><td>${escapeHtml(it.detail)}</td></tr>`;
        }
        html += `</tbody></table>`;
      }
    }
    const broken = r.broken_links || [];
    html += `<h3>死链检查</h3>`;
    if (!broken.length) {
      html += `<p class="msg-ok">✓ 未发现失效链接</p>`;
    } else {
      html += `<table class="mini"><tbody>`;
      for (const lk of broken) {
        html += `<tr><td>${escapeHtml(lk.url)}</td><td style="color:var(--err)">${escapeHtml(String(lk.status))}</td></tr>`;
      }
      html += `</tbody></table>`;
    }
    result.innerHTML = html;
  } catch (e) {
    result.innerHTML = `<p class="msg-err">✗ ${escapeHtml(e.message)}</p>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "开始检查";
  }
});
// WooCommerce 产品审计（slug/描述/主图/属性/尺码/品牌）
$("btn-wc-audit").addEventListener("click", async () => {
  const btn = $("btn-wc-audit");
  const result = $("wca-result");
  btn.disabled = true;
  btn.textContent = "审计中…";
  result.innerHTML = "";
  try {
    const data = await post("/api/wc-audit", {
      status: $("wca-status").value,
      brand: $("wca-brand").value.trim(),
      limit: parseInt($("wca-limit").value || "0", 10) || 0,
    });
    const s = data.summary || {};
    let html = `<h3>汇总</h3><p style="font-size:13px">共 ${s.total} 个产品，有问题 ${s.with_issues} 个：fail ${s.fail} 处 / warn ${s.warn} 处</p>`;
    const rows = (data.products || []).filter((r) => r.issues && r.issues.length);
    if (!rows.length) {
      html += `<p class="msg-ok">✓ 全部通过</p>`;
    } else {
      html += `<table class="mini"><thead><tr><th>产品</th><th>级别</th><th>问题</th></tr></thead><tbody>`;
      for (const r of rows) {
        for (const it of r.issues) {
          const color = it.level === "fail" ? "var(--err)" : "var(--warn)";
          html += `<tr><td>${escapeHtml(r.name)}</td><td style="color:${color}">${it.level}</td><td>${escapeHtml(it.item)}：${escapeHtml(it.detail)}</td></tr>`;
        }
      }
      html += `</tbody></table>`;
    }
    for (const d of data.duplicates || []) {
      html += `<p class="msg-err">⚠️ 重复 slug：${escapeHtml(d.slug)}（id: ${escapeHtml(String(d.ids.join(", ")))}）</p>`;
    }
    result.innerHTML = html;
  } catch (e) {
    result.innerHTML = `<p class="msg-err">✗ ${escapeHtml(e.message)}</p>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "开始审计";
  }
});
// ---------- ⑭ AI 建议（只出建议稿，不写回） ----------
// 提交长任务并轮询进度：按钮上实时显示「百分比 + 阶段」，不再黑盒
async function postJob(url, payload, btn, runningText) {
  const d = await post(url, payload);
  if (!d.job_id) return d;              // 兼容直接返回结果的端点
  const origin = btn ? btn.textContent : "";
  if (btn) { btn.disabled = true; btn.textContent = `${runningText}（排队中…）`; }
  const t0 = Date.now();
  for (let guard = 0; guard < 240; guard++) {   // 最长 ~6 分钟
    await new Promise((r) => setTimeout(r, 1500));
    let j;
    try { j = await api(`/api/job/${d.job_id}`); } catch (e) { continue; }
    const waited = Math.round((Date.now() - t0) / 1000);
    if (btn) btn.textContent = `${runningText}（${j.progress}% ${j.message || ""} · 已等 ${waited}s）`;
    if (j.state === "done") {
      if (btn) { btn.disabled = false; btn.textContent = origin; }
      return j.result || {};
    }
    if (j.state === "failed") {
      if (btn) { btn.disabled = false; btn.textContent = origin; }
      throw new Error(j.error || "任务失败");
    }
  }
  if (btn) { btn.disabled = false; btn.textContent = origin; }
  throw new Error("任务超时（>6 分钟），请查看服务器日志");
}

async function runAiSuggest(btnId, url, body, resultId, render) {
  const btn = $(btnId);
  const result = $(resultId);
  btn.disabled = true;
  const origin = btn.textContent;
  result.innerHTML = "";
  try {
    const asyncUrl = url.endsWith("ai-alt-suggest") ? "/api/ai-alt-suggest-async"
      : url.endsWith("ai-meta-suggest") ? "/api/ai-meta-suggest-async" : null;
    const data = asyncUrl
      ? await postJob(asyncUrl, body, btn, "运行中…")
      : await (async () => { btn.textContent = "运行中…（抓取较慢）"; return post(url, body); })();
    result.innerHTML = render(data);
  } catch (e) {
    result.innerHTML = `<p class="msg-err">✗ ${escapeHtml(e.message)}</p>`;
  } finally {
    btn.disabled = false;
    btn.textContent = origin;
  }
}

// ---------- ⑭ 草稿应用区：逐条核对 + 面板内写回（默认不自动写，必须人工确认） ----------
const aiDraftState = { alt: null, meta: null };

function _draftIds(kind) {
  const prefix = kind === "alt" ? "ai-alt" : "ai-meta";
  return { prefix, table: `${prefix}-draft-table`, info: `${prefix}-draft-info`,
           apply: `btn-${prefix}-apply`, load: `btn-${prefix}-load` };
}

function renderDraftTable(kind) {
  const { table, info, apply } = _draftIds(kind);
  const box = $(table);
  if (!box) return;
  const st = aiDraftState[kind];
  if (!st || !st.items || !st.items.length) {
    box.innerHTML = st && st.draft ? `<p class="draft-empty">${escapeHtml(st.draft)}（无待应用条目）</p>` : "";
    $(info).textContent = st && st.draft ? st.draft : "尚未载入草稿";
    $(apply).disabled = true;
    return;
  }
  $(info).textContent = `${st.draft} · 共 ${st.items.length} 条`;
  const isAlt = kind === "alt";
  let html = `<table class="draft"><thead><tr>
    <th style="width:34px"><input type="checkbox" id="${_draftIds(kind).prefix}-check-all" checked aria-label="全选"></th>
    <th>#</th><th>对象</th><th>原因</th><th>现值</th><th>建议写入</th><th style="width:170px">结果</th></tr></thead><tbody>`;
  for (const it of st.items) {
    const st8 = String(it.status || "");
    // 历史草稿里存在 applied_verified 等值，统一按前缀判定
    const done = st8.startsWith("applied");
    const obj = isAlt
      ? `${escapeHtml(it.product_name || "")}（图 ${escapeHtml(String(it.image_id))}）`
      : `${escapeHtml(it.type)}<br>${escapeHtml(it.url)}`;
    const before = escapeHtml(isAlt ? (it.current_alt || "（空）") : (it.current_description || "（空）"));
    const after = escapeHtml(isAlt ? it.suggested_alt : it.suggested_description);
    html += `<tr data-idx="${it.index != null ? it.index : ""}">
      <td><input type="checkbox" class="draft-check" value="${it.index}" ${done ? "disabled" : "checked"}></td>
      <td class="draft-idx">${it.index}</td><td>${obj}</td><td>${escapeHtml(it.reason || "")}</td>
      <td class="before">${before}</td><td class="after">${after}</td>
      <td class="res">${done ? `<span class="badge badge-ok">已应用</span>
        <button class="small undo-row" data-idx="${it.index}" title="恢复为 AI 写入前的原文">↩ 撤销</button>` : ""}</td></tr>`;
  }
  html += "</tbody></table>";
  box.innerHTML = html;
  box.querySelectorAll("button.undo-row").forEach((b) => b.addEventListener("click", () => undoDraftRow(kind, parseInt(b.dataset.idx, 10))));
  $(apply).disabled = false;
}

async function undoDraftRow(kind, idx) {
  const { table } = _draftIds(kind);
  showModal(
    "确认撤销这一条？",
    `<p>将把该行恢复为 <b>AI 写入前</b> 的原文（快照取自草稿生成时刻的线上值）。<br>撤销同样会逐条回读复核。</p>`,
    true,
    {
      okLabel: "确认撤销",
      onOk: async () => {
        closeModal();
        try {
          const d = await post("/api/ai-undo", { kind, indices: [idx] });
          await loadLatestDraft(kind, { silent: true });
          const row = document.querySelector(`#${table} tr[data-idx="${idx}"] .res`);
          if (row && d.results && d.results[0]) {
            const r = d.results[0];
            const st8 = String(r.status || "");
            if (r.ok && st8.startsWith("applied")) row.innerHTML = '<span class="badge badge-ok">↩ 已还原</span>';
            else if (st8.startsWith("applied")) row.innerHTML = `<span class="badge badge-warn">↩ 已还原 · ${st8.includes("mismatch") ? "回读待缓存刷新" : st8.includes("unknown") ? "回读失败" : escapeHtml(r.error || "需复核")}</span>`;
            else row.innerHTML = `<span class="badge badge-bad">✗ ${escapeHtml(r.error || "撤销失败")}</span>`;
          }
          showModal("✓ 撤销完成",
            `<p>成功 ${d.stats.ok} 条 · 需复核 ${d.stats.warn} 条 · 失败 ${d.stats.bad} 条。</p>`,
            false);
        } catch (e) {
          showModal("✗ 撤销失败", `<p>${escapeHtml(e.message)}</p>`, false);
        }
      },
    }
  );
}

async function loadLatestDraft(kind, opts = {}) {
  try {
    const d = await api(`/api/ai-draft?kind=${encodeURIComponent(kind)}`);
    aiDraftState[kind] = d;
    renderDraftTable(kind);
    if (!opts.silent) showModal("✓ 草稿已载入", `<p>${escapeHtml(d.draft)}</p>`, false);
  } catch (e) {
    aiDraftState[kind] = null;
    renderDraftTable(kind);
    if (!opts.silent) showModal("✗ 载入失败", `<p>${escapeHtml(e.message)}</p>`, false);
  }
}

async function applySelectedDraft(kind) {
  const st = aiDraftState[kind];
  const { table, apply } = _draftIds(kind);
  if (!st || !st.items) return;
  const idxNodes = [...document.querySelectorAll(`#${table} input.draft-check:checked`)];
  if (!idxNodes.length) { showModal("未选中条目", "<p>请先勾选要写回的条目。</p>", false); return; }
  const indices = idxNodes.map((n) => parseInt(n.value, 10));
  const label = kind === "alt" ? "产品图 alt（媒体库）" : "meta description（Rank Math）";
  showModal(
    `确认写回 ${indices.length} 条到 WordPress？`,
    `<p>类型：${label}。<br>请确认已在表中逐条核对「建议写入」列。写回后如反悔，可在该行点「↩ 撤销」恢复为写入前原文。</p>`,
    true,
    {
      okLabel: "确认写回",
      onOk: async () => {
        closeModal();
        const btn = $(apply);
        btn.disabled = true;
        btn.textContent = "写回中…";
        try {
          const d = await post("/api/ai-apply", { kind, indices });
          await loadLatestDraft(kind, { silent: true });
          const byIndex = {};
          indices.forEach((idx, k) => { byIndex[idx] = d.results[k]; });
          for (const idx of Object.keys(byIndex)) {
            const row = document.querySelector(`#${table} tr[data-idx="${idx}"] .res`);
            if (!row) continue;
            const r = byIndex[idx];
            const st8 = String(r.status || "");
            if (r.ok && st8.startsWith("applied")) row.innerHTML = '<span class="badge badge-ok">✅ 已写入 · 回读一致</span>';
            else if (st8.startsWith("applied")) row.innerHTML = `<span class="badge badge-warn">⚠️ 已写入 · ${st8.includes("mismatch") ? "回读待缓存刷新" : st8.includes("unknown") ? "回读失败" : escapeHtml(r.error || "需复核")}</span>`;
            else row.innerHTML = `<span class="badge badge-bad">❌ ${escapeHtml(r.error || "失败")}</span>`;
          }
          showModal("✓ 写回完成",
            `<p>成功 ${d.stats.ok} 条 · 需复核 ${d.stats.warn} 条 · 失败 ${d.stats.bad} 条。</p>`,
            false);
        } catch (e) {
          showModal("✗ 写回失败", `<p>${escapeHtml(e.message)}</p>`, false);
        } finally {
          btn.disabled = false;
          btn.textContent = "应用选中到 WordPress";
        }
      },
    }
  );
}

$("btn-ai-alt-load").addEventListener("click", () => loadLatestDraft("alt"));
$("btn-ai-meta-load").addEventListener("click", () => loadLatestDraft("meta"));
$("btn-ai-alt-apply").addEventListener("click", () => applySelectedDraft("alt"));
$("btn-ai-meta-apply").addEventListener("click", () => applySelectedDraft("meta"));
document.querySelectorAll("#ai-alt-draft-table, #ai-meta-draft-table").forEach((box) => {
  box.addEventListener("change", (e) => {
    if (e.target && e.target.id.endsWith("-check-all")) {
      box.querySelectorAll("input.draft-check").forEach((c) => { c.checked = e.target.checked; });
    }
  });
});

$("btn-ai-alt").addEventListener("click", () =>
  runAiSuggest(
    "btn-ai-alt",
    "/api/ai-alt-suggest",
    {
      status: $("ai-alt-status").value,
      limit: parseInt($("ai-alt-limit").value || "0", 10) || 0,
      all_weak: $("ai-alt-all").checked,
    },
    "ai-alt-result",
    (data) => {
      const s = data.stats || {};
      let html = `<h3>汇总</h3><p style="font-size:13px">产品 ${s.products} · 图片 ${s.images} · 待补 ${s.issues} · 已起草 ${s.suggestions} · 出错 ${s.errors}</p>`;
      if (!s.suggestions) {
        html += `<p class="msg-ok">✓ 当前没有需要补的 alt；草稿已存 ${escapeHtml(data.draft)}</p>`;
        return html;
      }
      html += `<table class="mini"><thead><tr><th>产品</th><th>图片 id</th><th>原因</th><th>原 alt</th><th>建议 alt</th></tr></thead><tbody>`;
      for (const it of data.items || []) {
        html += `<tr><td>${escapeHtml(it.product_name || "")}</td><td>${escapeHtml(String(it.image_id))}</td><td>${escapeHtml(it.reason)}</td><td>${escapeHtml((it.current_alt || "").slice(0, 60))}</td><td>${escapeHtml(it.suggested_alt)}</td></tr>`;
      }
      html += `</tbody></table><p style="font-size:13px">草稿：${escapeHtml(data.draft)}（可在下方「草稿应用」区核对并直接写回）</p>`;
      aiDraftState.alt = { draft: data.draft, items: data.items || [] };
      renderDraftTable("alt");
      return html;
    }
  )
);

$("btn-ai-meta").addEventListener("click", () =>
  runAiSuggest(
    "btn-ai-meta",
    "/api/ai-meta-suggest",
    {
      types: $("ai-meta-types").value.trim(),
      limit: parseInt($("ai-meta-limit").value || "0", 10) || 0,
      no_html: $("ai-meta-nohtml").checked,
    },
    "ai-meta-result",
    (data) => {
      const s = data.stats || {};
      let html = `<h3>汇总</h3><p style="font-size:13px">扫描 ${s.scanned} · 候选 ${s.candidates} · 已起草 ${s.suggested} · 出错 ${s.errors}</p>`;
      html += `<table class="mini"><thead><tr><th>类型</th><th>URL</th><th>原因</th><th>现描述</th><th>建议描述</th></tr></thead><tbody>`;
      for (const it of data.items || []) {
        const cur = (it.current_description || "").replace(/\n/g, " ");
        html += `<tr><td>${escapeHtml(it.type)}</td><td>${escapeHtml(it.url)}</td><td>${escapeHtml(it.reason)}</td><td>${escapeHtml(cur.slice(0, 80))}</td><td>${escapeHtml(it.suggested_description)}</td></tr>`;
      }
      html += `</tbody></table><p style="font-size:13px">草稿：${escapeHtml(data.draft)}（可在下方「草稿应用」区核对并直接写回）</p>`;
      aiDraftState.meta = { draft: data.draft, items: data.items || [] };
      renderDraftTable("meta");
      return html;
    }
  )
);

$("btn-ai-inv").addEventListener("click", () =>
  runAiSuggest(
    "btn-ai-inv",
    "/api/ai-content-inventory",
    {
      urls_file: $("ai-inv-file").value.trim(),
      limit: parseInt($("ai-inv-limit").value || "0", 10) || 0,
    },
    "ai-inv-result",
    (data) => {
      const s = data.stats || {};
      let html = `<h3>汇总</h3><p style="font-size:13px">URL ${s.urls} · 抓取成功 ${s.ok} · 失败 ${s.failed} · 主题簇 ${s.clusters} · 合并候选 ${s.merge_candidates} · 近重复 ${s.heuristic_dupes}</p>`;
      if (data.clusters && data.clusters.length) {
        html += `<h3>主题簇</h3><table class="mini"><thead><tr><th>主题</th><th>页面数</th><th>代表页</th><th></th></tr></thead><tbody>`;
        for (const c of data.clusters) {
          html += `<tr><td>${escapeHtml(c.topic || "")}</td><td>${(c.urls || []).length}</td><td>${escapeHtml(c.primary || "")}</td><td><button class="mini-btn" data-uq="${escapeHtml(c.primary || "")}" data-uqr="主题簇：${escapeHtml(c.topic || "")}">＋更新队列</button></td></tr>`;
        }
        html += `</tbody></table>`;
      }
      if (data.merge_candidates && data.merge_candidates.length) {
        html += `<h3>合并候选（保守）</h3><table class="mini"><thead><tr><th>合并掉</th><th>并入</th><th>理由</th><th></th></tr></thead><tbody>`;
        for (const m of data.merge_candidates) {
          html += `<tr><td>${escapeHtml(m.keep || "")}</td><td>${escapeHtml(m.merge_into || "")}</td><td>${escapeHtml(m.reason || "")}</td><td><button class="mini-btn" data-uq="${escapeHtml(m.keep || "")}" data-uqr="近重复合并：${escapeHtml(m.reason || "")}">＋更新队列</button></td></tr>`;
        }
        html += `</tbody></table>`;
      }
      html += `<p style="font-size:13px">草稿：${escapeHtml(data.draft)}</p><div id="uq-box"></div>`;
      setTimeout(refreshQueueBox, 50);
      return html;
    }
  )
);

// 更新队列：⑨ 盘点结果 → 旧文更新待办（GET/POST /api/update-queue）
async function refreshQueueBox() {
  const box = $("uq-box");
  if (!box) return;
  try {
    const q = await api("/api/update-queue");
    const open = q.filter((x) => !x.done);
    let html = `<h3>旧文更新队列（${open.length} 待办 / 共 ${q.length}）</h3>`;
    if (!q.length) {
      html += '<p class="hint">队列为空。把近重复页或高曝光低点击页加入队列，更新完成后点 ✓。</p>';
    } else {
      html += '<table class="mini"><thead><tr><th>URL</th><th>理由</th><th>状态</th><th></th></tr></thead><tbody>';
      for (const x of q) {
        html += `<tr><td>${escapeHtml(x.url)}</td><td>${escapeHtml(x.reason || "")}</td><td>${x.done ? "✓ 已完成" : "待办"}</td><td>${x.done ? "" : `<button class="mini-btn" data-uq-done="${escapeHtml(x.url)}">✓ 完成</button>`}</td></tr>`;
      }
      html += "</tbody></table>";
    }
    box.innerHTML = html;
  } catch (e) {
    box.innerHTML = `<p class="msg-err">读取更新队列失败：${e.message}</p>`;
  }
}

$("ai-inv-result").addEventListener("click", async (ev) => {
  const addBtn = ev.target.closest("[data-uq]");
  if (addBtn) {
    try {
      const r = await api("/api/update-queue", {
        method: "POST",
        body: JSON.stringify({ url: addBtn.dataset.uq, reason: addBtn.dataset.uqr || "" }),
      });
      alert(`已加入更新队列（新增 ${r.added}，共 ${r.total}）`);
      refreshQueueBox();
    } catch (e) {
      alert("加入失败：" + e.message);
    }
    return;
  }
  const doneBtn = ev.target.closest("[data-uq-done]");
  if (doneBtn) {
    try {
      await api("/api/update-queue/done", {
        method: "POST",
        body: JSON.stringify({ url: doneBtn.dataset.uqDone }),
      });
      refreshQueueBox();
    } catch (e) {
      alert("标记失败：" + e.message);
    }
  }
});
// ---------- ⑦ 文件 ----------
async function loadFiles() {
  const box = $("files-result");
  try {
    const files = await api("/api/files");
    if (!files.length) {
      box.innerHTML = '<p class="hint">暂无文件</p>';
      return;
    }
    let html = "<table><tr><th>文件名</th><th>大小</th><th>下载</th></tr>";
    for (const f of files) {
      const kb = (f.size / 1024).toFixed(1);
      html += `<tr><td>${f.name}</td><td>${kb} KB</td>
        <td><a href="/api/download?name=${encodeURIComponent(f.name)}">下载</a></td></tr>`;
    }
    html += "</table>";
    box.innerHTML = html;
  } catch (e) {
    box.innerHTML = `<p class="msg-err">✗ ${e.message}</p>`;
  }
}

// ---------- 在线更新 ----------
function verText(v) {
  return v && v.short ? `v${v.short}` : "未知版本";
}

// 根据检测结果设置按钮外观：有更新则点亮，无更新恢复原样
function renderUpdateButton(d) {
  const btn = $("btn-check-update");
  if (d && d.supported && d.ok && d.behind > 0) {
    btn.classList.add("has-update");
    btn.textContent = `发现 ${d.behind} 个新提交`;
  } else {
    btn.classList.remove("has-update");
    btn.textContent = "检查更新";
  }
}

// 静默检测：后台跑一次 /api/update，只更新按钮亮灯状态，不弹窗打扰
async function silentUpdateCheck() {
  try {
    const d = await api("/api/update");
    renderUpdateButton(d);
  } catch (e) {
    // 网络/Git 不可用时静默忽略，保持按钮原样
  }
}

async function checkUpdate() {
  const btn = $("btn-check-update");
  btn.disabled = true;
  btn.textContent = "检查中…";
  try {
    const d = await api("/api/update");
    renderUpdateCheck(d);
    renderUpdateButton(d);
  } catch (e) {
    showModal("✗ 检查失败", `
      <p>${escapeHtml(e.message)}</p>
      <p class="hint">请确认能访问 GitHub，且本机已安装 Git。</p>
    `, false);
    renderUpdateButton(null);
  } finally {
    btn.disabled = false;
  }
}

function renderUpdateCheck(d) {
  const local = d.local || {};
  const head = d.remote_head || {};

  if (!d.supported) {
    showModal("无法在线更新", `
      <p>${escapeHtml(d.reason || "当前环境不支持在线更新。")}</p>
      <p class="hint">在线更新要求工具以 Git 仓库形式存在（而非解压版），并安装 Git。</p>
    `, false);
    return;
  }
  if (!d.ok) {
    showModal("✗ 检查失败", `
      <p>${escapeHtml(d.error || "未知错误")}</p>
      <p><b>当前版本：</b>${escapeHtml(verText(local))} · ${escapeHtml(local.date || "")}</p>
      <p class="hint">常见原因：网络无法访问 GitHub、Git 未安装、远端仓库地址变更。可稍后重试。</p>
    `, false);
    return;
  }

  const base = `
    <p><b>当前版本：</b>${escapeHtml(verText(local))} · ${escapeHtml(local.date || "")} · ${escapeHtml(local.subject || "")}</p>
    <p><b>线上版本：</b>${escapeHtml(verText(head))} · ${escapeHtml(head.date || "")} · ${escapeHtml(head.subject || "")}</p>
    <p><b>仓库：</b>${escapeHtml(d.remote || "")}</p>
  `;

  if (d.behind > 0) {
    const items = (d.log || []).map((l) => `<li>${escapeHtml(l)}</li>`).join("");
    showModal(`发现 ${d.behind} 个新提交`, `
      ${base}
      ${items ? `<ul class="commit-list">${items}</ul>` : ""}
      <p class="hint">点击「立即更新」会从 Git 拉取最新代码并自动重启应用，无需重新下载。你的配置与数据不会被覆盖。</p>
    `, true, { okLabel: "立即更新", cancelLabel: "取消", onOk: applyUpdate });
    return;
  }

  const extra = d.ahead > 0
    ? `<p class="hint">注意：本地有 ${d.ahead} 个未推送到远端的提交。</p>`
    : "";
  showModal("已是最新版本", `
    ${base}
    ${extra}
    <p class="hint">无需更新。</p>
  `, true, { cancelLabel: null });
}

async function applyUpdate() {
  showModal("正在更新…", `
    <p>正在从 Git 拉取最新代码，请稍候…</p>
    <p class="hint">更新完成后应用会自动重启，本页面将自动刷新。</p>
  `, true, { cancelLabel: null, hideOk: true });
  try {
    const d = await post("/api/update", { action: "apply" });
    showModal("✓ 更新完成", `
      <p><b>已更新到：</b>${escapeHtml(verText(d.updated_to))} · ${escapeHtml((d.updated_to || {}).date || "")}</p>
      <p>应用正在重启，页面稍后将自动刷新…</p>
    `, true, { cancelLabel: null, hideOk: true });
    waitAndReload();
  } catch (e) {
    showModal("✗ 更新失败", `
      <p>${escapeHtml(e.message)}</p>
      <p class="hint">未做任何改动，当前版本仍可正常使用。可检查网络后重试。</p>
    `, false);
  }
}

async function waitAndReload(timeoutMs = 90000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    await new Promise((r) => setTimeout(r, 1500));
    try {
      // 用轻量探针：只要新进程起来并返回版本号，就说明新代码已接管
      await api("/api/health");
      location.reload();
      return;
    } catch (e) { /* 服务还没起来，继续等 */ }
  }
  showModal("重启耗时较长", `<p>应用仍在重启中，请手动刷新页面。</p>`, false);
}

$("btn-check-update").addEventListener("click", checkUpdate);

// ---------- ❓ 帮助：手册直达 + 运行日志 ----------
const HELP_DOCS = [
  {
    name: "🚀 首次搭建指南（小白 30 分钟跑通）",
    file: "docs/首次搭建指南.docx",
    desc: "第一次使用？按这份从零把工具跑起来并接入 MCP：装环境→填密钥→启动面板→接 AI 客户端→自检清单。",
  },
  {
    name: "🖼 操作全景图（五步流水线 · HTML）",
    url: "/manual/assets/pipeline-flow.html",
    desc: "截图同款矢量排版：主流程五步 + 效果回填飞轮 + 智能化支撑；点开即看、任意缩放不糊。",
  },
  {
    name: "AI-SEO工具 操作手册（最新·含截图/流程图）",
    files: [
      { label: "⬇ 下载 Word 版（docx）", file: "docs/fitfeverwear-seo-tool-操作手册.docx" },
      { label: "⬇ 查看 Markdown 源版", file: "docs/manual/操作手册.md" },
    ],
    desc: "面向使用者的完整说明：真实界面截图 + 操作流程图 + AI 海报，逐 Tab 操作步骤与排障速查；内容一致，按需选 Word 打印版或 md 源版。",
  },
  {
    name: "MCP-Server 安装与使用手册",
    file: "docs/MCP-Server安装与使用手册.docx",
    desc: "如何让 AI 助手（妙手）直接调用本工具的 CLI/MCP 接口，以及安装配置步骤。",
  },
];

function helpDocUrl(file) {
  return "/api/download?name=" + encodeURIComponent(file);
}

async function openHelp() {
  const links = HELP_DOCS.map((d) => {
    const btns = (d.files || [{ file: d.file, url: d.url }])
      .map((f) => `<a class="small" href="${f.url || helpDocUrl(f.file)}" target="_blank" rel="noopener">${escapeHtml(f.label || "⬇ 下载/打开手册")}</a>`)
      .join(" &nbsp; ");
    return `<div class="help-doc">
      <p><b>${escapeHtml(d.name)}</b><br><span class="hint">${escapeHtml(d.desc)}</span></p>
      ${btns}
    </div>`;
  }).join("");
  showModal(
    "帮助中心",
    `<p>第一次使用？建议按顺序：<b>① 🚀 首次搭建指南</b>（把工具 + AI 助手接通）→ <b>② 配置向导</b>（⚙ 配置页顶部）→ <b>③ 操作手册</b>过一遍主流程。</p>
     ${links}
     <p class="hint">手册同时存放在项目 <code>docs/</code> 目录；GSC 凭据重建、关键词研究等其他手册也在其中。</p>
     <h4 style="margin:14px 0 6px">运行日志</h4>
     <p class="hint">服务异常时先看这里。希望服务被挂掉后自动重启，可双击项目根目录的 <code>start-watchdog.bat</code> 启动看门狗（每 30 秒探测一次，假死会自动结束并重新拉起）。</p>
     <button id="btn-load-logs" type="button" class="small">加载日志尾部</button>
     <pre id="help-logs" class="log-box" hidden></pre>`,
    false
  );
  $("btn-load-logs").addEventListener("click", async () => {
    const pre = $("help-logs");
    const btn = $("btn-load-logs");
    btn.disabled = true;
    btn.textContent = "加载中…";
    try {
      const data = await api("/api/logs?n=100");
      const parts = [];
      for (const key of ["app", "watchdog"]) {
        const e = data[key] || {};
        parts.push(`===== ${key} (${e.file || ""}) =====`);
        if (e.error) parts.push(`读取失败：${e.error}`);
        else if (!e.lines || !e.lines.length) parts.push("(暂无日志)");
        else parts.push(e.lines.join("\n"));
      }
      pre.textContent = parts.join("\n");
      pre.hidden = false;
    } catch (err) {
      pre.textContent = "日志读取失败：" + err.message;
      pre.hidden = false;
    } finally {
      btn.disabled = false;
      btn.textContent = "刷新日志";
    }
  });
}

$("btn-help").addEventListener("click", openHelp);

// ---------- 🧭 流程图：页内弹窗展示「操作全景」HTML（不再开新标签） ----------
$("btn-flow").addEventListener("click", () => {
  const html = `<div style="margin:-6px -4px -8px;">
    <iframe src="/manual/assets/pipeline-flow.html" title="操作全景图"
      style="width:100%;height:76vh;border:0;border-radius:10px;background:#fff;"></iframe>
  </div>`;
  showModal("🧭 操作全景 · 五步流水线", html, null, { okLabel: "关闭" });
  const card = $("modal-mask").querySelector(".modal");
  if (card) card.classList.add("flow-wide");
});

// ---------- ⑤+ 页面漏斗（GSC，不依赖 GA4） ----------
$("btn-funnel").addEventListener("click", async () => {
  const btn = $("btn-funnel");
  const result = $("funnel-result");
  btn.disabled = true;
  btn.textContent = "拉取中…";
  result.innerHTML = "";
  try {
    const data = await post("/api/funnel", { days: 28 });
    if (!data.count) {
      const t = data.totals_180d || {};
      result.innerHTML =
        `<p class="msg-err">最近 ${data.days} 天没有页面级数据。` +
        `接口正常（已连上 GSC），但属性最近 ${t.days || 180} 天总曝光 ${t.impressions || 0}、点击 ${t.clicks || 0}。</p>` +
        `<p class="hint">这不是代码问题：站点还没拿到任何搜索展示（未收录/未排名）。先把页面弄进索引，漏斗有曝光后自然会有行。</p>`;
      return;
    }
    let html = `<p><b>${data.count}</b> 个页面（最近 ${data.days} 天）`;
    if (data.file) html += `　<span class="hint">${escapeHtml(data.file)}</span>`;
    html += `</p><table><thead><tr><th>页面</th><th>点击</th><th>曝光</th><th>CTR</th><th>排名</th><th>判断</th></tr></thead><tbody>`;
    for (const r of data.rows.slice(0, 30)) {
      const qs = (r.top_queries || []).slice(0, 3).join(" / ");
      html += `<tr><td style="word-break:break-all">${escapeHtml(r.url)}`;
      if (qs) html += `<div class="hint">词：${escapeHtml(qs)}</div>`;
      html += `</td><td>${r.clicks}</td><td>${r.impressions}</td><td>${r.ctr}%</td><td>${r.position}</td><td>${escapeHtml(r.diagnosis || "")}</td></tr>`;
    }
    html += `</tbody></table>`;
    result.innerHTML = html;
  } catch (e) {
    result.innerHTML = `<p class="msg-err">✗ ${escapeHtml(e.message)}</p>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "生成页面漏斗（28 天）";
  }
});

// ---------- ⑧ 渠道投放（UTM / 台账 / 干跑） ----------
// 归因的前提是链接能被认出来源；GA4 未装也不影响这层，先规范化再说。
function utmPayload() {
  return {
    url: $("utm-url").value.trim(),
    channel: $("utm-channel").value,
    campaign: $("utm-campaign").value.trim(),
    content: $("utm-content").value.trim() || null,
    topic: $("utm-topic").value.trim(),
  };
}

function renderUtmResult(url, note, extra = "") {
  const box = $("utm-result");
  box.innerHTML = `<p style="margin:0 0 8px"><code id="utm-out" style="word-break:break-all">${escapeHtml(url)}</code></p>` +
    `<div class="row"><button id="btn-copy-utm" type="button">复制链接</button>${extra}</div>` +
    (note ? `<p class="hint">${escapeHtml(note)}</p>` : "");
  const copyBtn = $("btn-copy-utm");
  if (copyBtn) {
    copyBtn.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(url);
        copyBtn.textContent = "已复制";
        setTimeout(() => { copyBtn.textContent = "复制链接"; }, 1500);
      } catch (e) {
        copyBtn.textContent = "复制失败，请手动选择";
      }
    });
  }
}

$("btn-utm").addEventListener("click", async () => {
  const btn = $("btn-utm");
  btn.disabled = true;
  try {
    const data = await post("/api/utm", utmPayload());
    renderUtmResult(data.url, data.note);
  } catch (e) {
    $("utm-result").innerHTML = `<p class="msg-err">✗ ${escapeHtml(e.message)}</p>`;
  } finally {
    btn.disabled = false;
  }
});

$("btn-utm-record").addEventListener("click", async () => {
  const btn = $("btn-utm-record");
  btn.disabled = true;
  try {
    const data = await post("/api/placements", utmPayload());
    renderUtmResult(data.url || "（未填目标 URL，链接列留空）", data.note,
      `<span class="hint">已登记 → ${escapeHtml(data.path || "")}</span>`);
    loadPlacements();
  } catch (e) {
    $("utm-result").innerHTML = `<p class="msg-err">✗ ${escapeHtml(e.message)}</p>`;
  } finally {
    btn.disabled = false;
  }
});

async function loadPlacements() {
  const box = $("placements-table");
  if (!box) return;
  try {
    const data = await api("/api/placements");
    if (!data.count) {
      box.innerHTML = `<p class="hint">台账还没有记录。生成链接时点「生成并登记」就会写入 ${escapeHtml(data.path || "data/placements.xlsx")}。</p>`;
      return;
    }
    let html = `<p><b>${data.count}</b> 条投放记录</p><table><thead><tr><th>日期 / 渠道</th><th>内容</th><th>链接</th><th>状态</th></tr></thead><tbody>`;
    for (const r of data.rows) {
      const link = r["带UTM链接"] || r["目标URL"] || "";
      html += `<tr><td>${escapeHtml(String(r["日期"] || ""))}<div class="hint">${escapeHtml(String(r["渠道"] || ""))}</div></td>` +
        `<td>${escapeHtml(String(r["内容标题"] || ""))}` +
        (r["帖子URL"] ? `<div class="hint"><a href="${escapeHtml(String(r["帖子URL"]))}" target="_blank" rel="noopener">帖子</a></div>` : "") +
        `</td><td style="word-break:break-all"><code>${escapeHtml(String(link))}</code></td>` +
        `<td>${escapeHtml(String(r["状态"] || ""))}</td></tr>`;
    }
    box.innerHTML = html + `</tbody></table><p class="hint">${escapeHtml(data.path || "")}</p>`;
  } catch (e) {
    box.innerHTML = `<p class="msg-err">✗ ${escapeHtml(e.message)}</p>`;
  }
}

$("btn-placements-refresh").addEventListener("click", loadPlacements);

$("btn-fill-fb").addEventListener("click", () => {
  const src = $("pub-content").value || lastArticle || "";
  if (!src.trim()) {
    $("fb-verify-result").innerHTML = `<p class="msg-err">✗ 还没有可填的正文（先用 ③ 生成，或在 ④ 贴入）</p>`;
    return;
  }
  $("fb-draft").value = src;
});

$("btn-fb-verify").addEventListener("click", async () => {
  const btn = $("btn-fb-verify");
  const box = $("fb-verify-result");
  const md = $("fb-draft").value;
  if (!md.trim()) {
    box.innerHTML = `<p class="msg-err">✗ 请先贴入帖子正文</p>`;
    return;
  }
  btn.disabled = true;
  btn.textContent = "判定中…";
  box.innerHTML = "";
  try {
    const data = await post("/api/verify-publish", {
      markdown: md,
      channel: "facebook-page",
      keyword: $("chk-keyword").value.trim() || null,
    });
    const s = data.summary || {};
    const head = data.ready
      ? `<p class="msg-ok">✓ 干跑通过：可以发（${escapeHtml(data.channel_name)} · ${data.word_count} 词）</p>`
      : `<p class="msg-err">✗ 不可发布：${data.blockers.length} 处硬性拦截</p>`;
    let html = head;
    if (!data.ready) {
      html += `<ul>` + data.blockers.map((b) => `<li>${escapeHtml(b)}</li>`).join("") + `</ul>`;
    }
    html += `<p class="hint">通过 ${s.pass || 0}　警告 ${s.warn || 0}　不通过 ${s.fail || 0}　不适用 ${s.skip || 0}</p>`;
    if ((data.warnings || []).length) {
      html += `<table><thead><tr><th>需要人看一眼</th></tr></thead><tbody>` +
        data.warnings.map((w) => `<tr><td>⚠️ ${escapeHtml(w)}</td></tr>`).join("") + `</tbody></table>`;
    }
    box.innerHTML = html;
  } catch (e) {
    box.innerHTML = `<p class="msg-err">✗ ${escapeHtml(e.message)}</p>`;
  } finally {
    btn.disabled = false;
    btn.textContent = "干跑判定";
  }
});

// ---------- 工具 ----------
function escapeHtml(s) {
  const d = document.createElement("div");
  d.textContent = s || "";
  return d.innerHTML;
}

// 弹窗提示
// opts: { okLabel, cancelLabel, hideOk, onOk }
let modalOkHandler = null;

function showModal(title, bodyHtml, ok, opts = {}) {
  const mask = $("modal-mask");
  const titleEl = $("modal-title");
  titleEl.textContent = title;
  titleEl.className = ok ? "ok" : "err";
  $("modal-body").innerHTML = bodyHtml;
  const okBtn = $("modal-ok");
  const cancelBtn = $("modal-cancel");
  okBtn.textContent = opts.okLabel || "确定";
  okBtn.style.display = opts.hideOk ? "none" : "";
  cancelBtn.style.display = opts.cancelLabel === null ? "none" : "";
  cancelBtn.textContent = opts.cancelLabel || "取消";
  modalOkHandler = opts.onOk || null;
  mask.classList.add("on");
}

function closeModal() {
  modalOkHandler = null;
  $("modal-mask").classList.remove("on");
  const card = $("modal-mask").querySelector(".modal");
  if (card) card.classList.remove("wide", "flow-wide");
  $("modal-body").classList.remove("scroll");
}

$("modal-ok").addEventListener("click", () => {
  const handler = modalOkHandler;
  modalOkHandler = null;
  if (handler) handler();
  else closeModal();
});
$("modal-cancel").addEventListener("click", closeModal);
$("modal-mask").addEventListener("click", (e) => {
  if (e.target === $("modal-mask")) closeModal();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeModal();
});

// ---------- 右上角「待接入项」按钮（F3/F4 还没接通的外部输入） ----------
// 三项都是外部输入，不是代码问题：FB 凭据、站点统计标签、询盘口径。
// 状态由后端判定（统计标签那项是实测首页 HTML），点按钮弹窗看详情。
let setupData = null;

function setupBadCount(d) {
  const c = (d && d.counts) || {};
  return (c.missing || 0) + (c.pending || 0) + (c.unknown || 0);
}

function isBlockingState(s) {
  return s === "missing" || s === "pending" || s === "unknown";
}

function setupModalHtml(d) {
  let html = `<p class="hint" style="margin:0 0 10px">阻塞项需要外部输入才能推进；标「已决策暂缓」的是需求方已拍板不做的，不计入阻塞。</p><div class="setup-body">`;
  for (const it of d.items || []) {
    const how = (it.how || []).length
      ? `<ol class="setup-how">${it.how.map((h) => `<li>${escapeHtml(h)}</li>`).join("")}</ol>`
      : "";
    html += `<div class="setup-item ${escapeHtml(it.state)} key-${escapeHtml(it.key || "")}">
      <div class="setup-item-head">
        <span class="setup-item-title">${escapeHtml(it.title)}</span>
        <span class="setup-state ${escapeHtml(it.state)}">${escapeHtml(it.state_text || it.state)}</span>
      </div>
      <p class="setup-line"><span class="k">现状：</span>${escapeHtml(it.blocker || "")}</p>
      <p class="setup-line"><span class="k">影响：</span>${escapeHtml(it.impact || "")}</p>
      ${how}
      <p class="setup-line k">依据：${escapeHtml(it.evidence || "")}</p>
    </div>`;
  }
  html += `</div><div class="setup-foot" style="margin-top:12px">
      <span>检查时间 ${escapeHtml(d.checked_at || "")}</span>
      <button id="btn-setup-refresh" class="btn-ghost" type="button">重新检查</button>
    </div>`;
  return html;
}

function openSetupModal() {
  if (!setupData) return;
  const bad = setupBadCount(setupData);
  showModal(
    bad ? `待接入项（${bad} 项阻塞${(setupData.deferred || 0) ? ` · ${setupData.deferred} 项已暂缓` : ""}）`
        : "待接入项（已全部就绪）",
    setupModalHtml(setupData),
    bad === 0,
    { hideOk: true, cancelLabel: "关闭" }
  );
  // 弹窗默认较窄，三项带步骤列表放不下，临时放宽并允许内部滚动
  $("modal-mask").querySelector(".modal").classList.add("wide");
  $("modal-body").classList.add("scroll");
  $("modal-title").className = "";   // 不用红标题吓人
  const btn = $("btn-setup-refresh");
  if (btn) {
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      btn.textContent = "检查中…";
      await loadSetupStatus(true);
      openSetupModal();
    });
  }
}

async function loadSetupStatus(force = false) {
  const chip = $("btn-setup");
  try {
    const d = await api("/api/setup-status" + (force ? "?refresh=1" : ""));
    setupData = d;
    const bad = setupBadCount(d);
    $("btn-setup-num").textContent = bad;
    chip.hidden = bad === 0;   // 全部就绪就不占位置
    chip.title = bad
      ? (d.items || []).filter((i) => isBlockingState(i.state)).map((i) => i.title).join(" · ")
      : "";
  } catch (e) {
    // 这个按钮是辅助信息，取不到就静默隐藏，别在首页报红
    chip.hidden = true;
    console.warn("setup-status 获取失败：", e.message);
  }
}

$("btn-setup").addEventListener("click", openSetupModal);

// ---------- 总览驾驶舱 ----------
async function loadDashboard() {
  const boxC = $("dash-channels");
  try {
    const d = await api("/api/dashboard");
    boxC.innerHTML = (d.channels || []).map((c) => `
      <p class="setup-line"><span class="dot ${c.ready ? "ok" : "err"}"></span>
        <b>${escapeHtml(c.name)}</b>　<span class="k">${c.ready ? "已就绪" : "未配置"}</span></p>`).join("");
    const acts = d.actions || [];
    $("dash-actions").innerHTML = acts.length ? acts.map((a, i) => `
      <button class="draft-act" data-tab="${escapeHtml(a.tab)}">
        <b>${i + 1}. ${escapeHtml(a.label)}</b><br>
        <span class="hint">${escapeHtml(a.reason)}</span>
      </button>`).join("") : '<p class="hint">暂无待办，所有通道正常。</p>';
    $("dash-actions").querySelectorAll("button").forEach((b) => b.addEventListener("click", () => {
      const tab = document.querySelector(`.tab[data-tab="${b.dataset.tab}"]`);
      if (tab) tab.click();
    }));
    const A = d.artifacts || {};
    const rows = [];
    rows.push('<p class="setup-line"><b>流水线运行</b> <span class="k">' +
      ((A.pipelines || []).length ? escapeHtml(A.pipelines.join("、")) : "尚未运行") + '</span></p>');
    if (A.latest_report) {
      const tail = String(A.latest_report).split(/[\\/]/).slice(-2).join("/");
      rows.push(`<p class="setup-line"><b>最新报告</b> <span class="k">${escapeHtml(tail)}</span></p>`);
    }
    const scored = A.scored || [];
    rows.push('<p class="setup-line"><b>已评分选题</b> <span class="k">' +
      (scored.length ? escapeHtml(String(scored[0].file).split(/[\\/]/).pop()) +
        (scored.length > 1 ? ` 等 ${scored.length} 份` : '') : '无') + '</span></p>');
    const drafts = Object.entries(A.drafts || {}).filter(([, v]) => v > 0);
    rows.push('<p class="setup-line"><b>AI 草稿</b> <span class="k">' +
      escapeHtml(drafts.length ? drafts.map(([k, v]) => `${k}:${v}`).join('  ') : '无') + '</span></p>');
    rows.push(`<p class="setup-line"><b>已发布 URL</b> <span class="k">${A.published_count || 0} 条（⑤收录检查用）</span></p>`);
    $("dash-artifacts").innerHTML = rows.join("");
    loadReviewTips();
    loadActionQueue();
  } catch (e) {
    boxC.innerHTML = `<p class="hint">总览加载失败：${escapeHtml(e.message)}</p>`;
  }
}

const TIP_TAB_RULES = [
  [/评分|打分|填.*列/i, "scoring"],
  [/生成|初稿|文章/i, "generate"],
  [/发布|publish/i, "publish"],
  [/收录|sitemap/i, "index"],
  [/回填|效果/i, "files"],
];

async function loadReviewTips() {
  const box = $("dash-tips");
  try {
    const d = await api("/api/review-tips");
    if (!d.report) {
      box.innerHTML = '<p class="hint">尚未运行过流水线（scripts/run_pipeline.py）；运行后这里会给出需要人工处理的清单。</p>';
      return;
    }
    let html = "";
    if (d.tips && d.tips.length) {
      html += "<ol class=\"tip-list\">" + d.tips.map((t) => {
        let tab = "";
        for (const [re, name] of TIP_TAB_RULES) { if (re.test(t)) { tab = name; break; } }
        return `<li>${escapeHtml(t)}${tab ? ` <button class="small goto-tab" data-tab="${tab}">去处理 →</button>` : ""}</li>`;
      }).join("") + "</ol>";
    } else {
      html += '<p class="hint">报告里没有待办项。</p>';
    }
    html += `<p class="hint">报告：<a href="/api/download?name=${encodeURIComponent(String(d.report).replace(/^[A-Z]:/, "").replace(/\\/g, "/"))}" target="_blank">${escapeHtml(String(d.report).split(/[\\/]/).slice(-2).join("/"))}</a></p>`;
    box.innerHTML = html;
    box.querySelectorAll("button.goto-tab").forEach((b) => b.addEventListener("click", () => {
      const tab = document.querySelector(`.tab[data-tab="${b.dataset.tab}"]`);
      if (tab) tab.click();
    }));
  } catch (e) {
    box.innerHTML = `<p class="hint">复盘提示加载失败：${escapeHtml(e.message)}</p>`;
  }
}

// ---------- 🎯 行动队列（统一待办流） ----------
const LV_LABELS = { p0: "P0", p1: "P1", info: "提示" };

function renderActions(box, acts, opts) {
  opts = opts || {};
  const refresh = opts.refresh || loadActionQueue;
  const emptyHint = opts.emptyHint
    || "✅ 没有待处理事项。AI 草稿、更新队列、基线问题、收录异常、流水线待办都会自动汇到这里。";
  if (!acts.length) {
    box.innerHTML = `<p class="hint">${emptyHint}</p>`;
    return;
  }
  box.innerHTML = acts.map((a) => {
      const btns = [];
      if (a.op === "jump") {
        btns.push(`<button class="mini-btn goto-tab" data-tab="${escapeHtml(a.tab || "")}">去处理 →</button>`);
      } else if (a.op === "run") {
        btns.push(`<button class="mini-btn run-action" data-id="${a.id}" data-title="${escapeHtml(a.title)}" data-impact="${escapeHtml(a.impact || "")}">⚡ 执行</button>`);
      }
      btns.push(`<button class="mini-btn ghost hide-action" data-id="${a.id}">不再显示</button>`);
      return `<div class="action-row lv-${a.level}">
        <div class="action-main">
          <div class="action-title"><span class="lv-badge">${LV_LABELS[a.level] || escapeHtml(a.level)}</span>${escapeHtml(a.title)}</div>
          ${a.detail ? `<div class="hint">${escapeHtml(a.detail)}</div>` : ""}
          ${a.impact && a.op === "run" ? `<div class="hint warn-text">⚠ ${escapeHtml(a.impact)}</div>` : ""}
        </div>
        <div class="action-btns">${btns.join("")}</div>
      </div>`;
  }).join("");
  box.querySelectorAll("button.goto-tab").forEach((b) => b.addEventListener("click", () => {
    const tab = document.querySelector(`.tab[data-tab="${b.dataset.tab}"]`);
    if (tab) tab.click();
  }));
  box.querySelectorAll("button.run-action").forEach((b) => b.addEventListener("click", () => {
    showModal(`执行：${b.dataset.title}`,
      `<p>${escapeHtml(b.dataset.impact || "该操作会立即生效，执行后此事项将不再显示。")}</p>`,
      false, {
        okLabel: "⚡ 确认执行",
        onOk: async () => {
          try {
            const r = await post("/api/actions/run", { id: b.dataset.id });
            closeModal();
            const res = r.result || {};
            showModal("✅ 已执行",
              `<p class="hint" style="white-space:pre-wrap">${escapeHtml(JSON.stringify(res, null, 2))}</p><p>事项已标记完成，关闭后队列自动刷新。</p>`,
              true, { onOk: () => { closeModal(); refresh(); } });
          } catch (e) {
            closeModal();
            showModal("执行失败", `<p class="warn-text">${escapeHtml(e.message)}</p>`, false);
          }
        },
      });
  }));
  box.querySelectorAll("button.hide-action").forEach((b) => b.addEventListener("click", async () => {
    try {
      await post("/api/actions/done", { id: b.dataset.id });
      refresh();
    } catch (e) { /* 隐藏失败不阻塞其余事项 */ }
  }));
}

async function loadActionQueue() {
  const box = $("dash-queue");
  if (!box) return;
  try {
    const d = await api("/api/actions");
    const acts = d.actions || [];
    const cnt = $("dash-queue-count");
    if (cnt) cnt.textContent = acts.length ? `${acts.length} 条待处理` : "已清空";
    renderActions(box, acts);
  } catch (e) {
    box.innerHTML = `<p class="hint">行动队列加载失败：${escapeHtml(e.message)}</p>`;
  }
}

// ---------- ✅ 一键复核台 ----------
async function loadReviewBoard() {
  const sumBox = $("review-summary"), actBox = $("review-actions"),
        pagesBox = $("review-pages"), watchBox = $("review-watched"),
        miscBox = $("review-misc");
  if (!sumBox) return;
  let d;
  try {
    d = await api("/api/review-board");
  } catch (e) {
    sumBox.innerHTML = `<p class="msg-err">复核台加载失败：${escapeHtml(e.message)}</p>`;
    return;
  }
  const s = d.summary || {};
  const chip = (label, n, cls) => `<span class="chip ${cls || ""}">${escapeHtml(label)} <b>${Number(n) || 0}</b></span>`;
  sumBox.innerHTML = [
    chip("P0 严重", s.p0, "chip-p0"),
    chip("P1 重要", s.p1, "chip-p1"),
    chip("提示", s.info, "chip-info"),
    chip("待处理页面", s.issue_pages, "chip-warn"),
    chip("待绑定URL", s.pending_bindings),
    chip("旧文更新", s.open_updates),
    chip("AI草稿", s.drafts_total),
    chip("关注页面", s.watched_pages),
  ].join("");

  const acts = d.actions || [];
  const acnt = $("review-actions-count");
  if (acnt) acnt.textContent = acts.length ? `${acts.length} 条` : "0 条";
  renderActions(actBox, acts, { refresh: loadReviewBoard });

  // 待处理页面（按 URL 归并）
  const pcnt = $("review-pages-count");
  const pages = d.pages || [];
  if (pcnt) pcnt.textContent = pages.length ? `${pages.length} 个` : "0 个";
  if (!pages.length) {
    pagesBox.innerHTML = '<p class="hint">🎉 没有待处理页面。</p>';
  } else {
    const srcMap = { index: "收录", update_queue: "旧文更新", merge: "合并候选" };
    let html = "";
    for (const p of pages) {
      const short = (p.url || "").replace(/^https?:\/\/(www\.)?/, "");
      const issues = (p.issues || []).map(it =>
        `<div class="page-issue"><span class="src-tag src-${escapeHtml(it.source)}">${escapeHtml(srcMap[it.source] || it.source)}</span>${escapeHtml(it.label)}${it.detail ? `<span class="hint"> · ${escapeHtml(it.detail)}</span>` : ""}</div>`).join("");
      html += `<div class="page-card"><div class="page-url" title="${escapeHtml(p.url)}">${escapeHtml(short)}</div>${issues}</div>`;
    }
    pagesBox.innerHTML = html;
  }

  // 关注页面效果快照（评分表「已发布URL」行）
  const wcnt = $("review-watched-count");
  const watched = d.watched || [];
  if (wcnt) wcnt.textContent = watched.length ? `${watched.length} 个` : "0 个";
  if (!watched.length) {
    watchBox.innerHTML = '<p class="hint">暂无已绑定页面。到「⑦ 文件 → 效果回填」绑定后，这里会显示效果快照。</p>';
  } else {
    let html = '<table class="watch-table"><tr><th>页面</th><th>选题</th><th>收录</th><th>排名</th><th>展示</th><th>点击</th><th>历史表现</th><th>修正</th></tr>';
    const num = (v) => (v === null || v === undefined || v === "") ? "—" : escapeHtml(String(v));
    for (const w of watched) {
      const short = (w.url || "").replace(/^https?:\/\/(www\.)?/, "");
      html += `<tr><td title="${escapeHtml(w.url)}">${escapeHtml(short)}</td><td>${escapeHtml(w.topic || "")}</td><td>${escapeHtml(w.verdict || "—")}</td><td>${num(w.position)}</td><td>${num(w.impressions)}</td><td>${num(w.clicks)}</td><td>${escapeHtml(w.perf_tip || "—")}</td><td>${num(w.adj)}</td></tr>`;
    }
    watchBox.innerHTML = html + "</table>";
  }

  // 其余待办计数
  const drafts = d.drafts || {};
  const bp = d.bindings_pending || {};
  const labels = { meta: "Meta 描述", alt: "ALT 文本", inventory: "内链清单" };
  const dq = [];
  for (const k of ["meta", "alt", "inventory"]) {
    const o = drafts[k];
    if (o && o.count) dq.push(`${labels[k]} ${o.count} 条（最新 ${o.latest || "-"}）`);
  }
  miscBox.innerHTML =
    `<p class="hint">待绑定 URL：<b>${bp.total || 0}</b> 个（到「⑦ 文件」处理，功能页等无需绑定的可点「忽略」）。</p>` +
    (dq.length
      ? `<p class="hint">AI 草稿待应用：${dq.join("；")}（到「⑨ AI 建议」处理）。</p>`
      : '<p class="hint">AI 草稿已全部应用。</p>');
}

// ---------- 选题↔已发布URL 绑定（效果回填的数据前提） ----------
// ---------- 待绑定噪音一键忽略（分类预览 + 人工勾选确认） ----------
function updateBatchBtn(box) {
  const btn = $("bind-ignore-selected");
  if (!btn) return;
  const n = box.querySelectorAll(".batch-cb:checked").length;
  btn.textContent = `忽略已选（${n}）`;
  btn.disabled = !n;
}

function renderBindBatch(box, items) {
  if (!items.length) {
    box.innerHTML = "";
    return;
  }
  const groups = {};
  for (const it of items) (groups[it.kind] = groups[it.kind] || []).push(it);
  let html = `<div class="batch-ignore">
    <p class="hint">以下 <b>${items.length}</b> 个待绑定 URL 疑似<b>功能页 / 聚合分类页</b>（本就不需要绑定）。默认全选，确认后一键忽略；拿不准可取消勾选，之后随时能在下方「已忽略」区恢复。</p>`;
  for (const kind of Object.keys(groups)) {
    html += `<div class="batch-group"><label class="batch-all"><input type="checkbox" class="batch-checkall" checked> <b>${escapeHtml(kind)}</b>（${groups[kind].length}）</label>`;
    for (const it of groups[kind]) {
      const short = it.url.replace(/^https?:\/\/(www\.)?/, "");
      html += `<label class="batch-row"><input type="checkbox" class="batch-cb" data-url="${escapeHtml(it.url)}" data-kind="${escapeHtml(it.kind)}" checked><span title="${escapeHtml(it.url)}">${escapeHtml(short)}</span></label>`;
    }
    html += `</div>`;
  }
  html += `<button class="mini-btn primary" id="bind-ignore-selected">忽略已选（${items.length}）</button></div>`;
  box.innerHTML = html;
  box.querySelectorAll(".batch-checkall").forEach(cb => cb.addEventListener("change", () => {
    cb.closest(".batch-group").querySelectorAll(".batch-cb").forEach(x => { x.checked = cb.checked; });
    updateBatchBtn(box);
  }));
  box.querySelectorAll(".batch-cb").forEach(cb => cb.addEventListener("change", () => updateBatchBtn(box)));
  const go = $("bind-ignore-selected");
  if (go) go.addEventListener("click", async () => {
    const sel = [...box.querySelectorAll(".batch-cb:checked")].map(x => ({
      url: x.dataset.url, reason: `${x.dataset.kind}（无需绑定）`,
    }));
    if (!sel.length) return;
    try {
      const r = await post("/api/bindings/ignore-batch", { items: sel });
      showModal("✅ 已忽略",
        `<p class="hint">本次新增 ${(r.added || []).length} 条，跳过 ${(r.skipped || []).length} 条。关闭后列表自动刷新。</p>`,
        true, { onOk: () => { closeModal(); loadBindings(); } });
    } catch (e) {
      showModal("批量忽略失败", `<p class="warn-text">${escapeHtml(e.message)}</p>`, false);
    }
  });
  updateBatchBtn(box);
}

async function loadBindings() {
  const pend = $("bindings-pending"), list = $("bindings-list"), ign = $("bindings-ignored"),
        batch = $("bindings-batch");
  try {
    const [d, pv] = await Promise.all([
      api("/api/bindings"), api("/api/bindings/ignore-preview"),
    ]);
    if (batch) renderBindBatch(batch, pv.items || []);
    if (!d.pending.urls.length) {
      pend.innerHTML = '<p class="hint">🎉 没有待绑定的 URL——published_urls 里的页面都已对应到评分表选题行（或已忽略）。</p>';
    } else {
      let html = `<p class="hint">以下 <b>${d.pending.total}</b> 个已发布 URL 还没对应到评分表选题行。输入该文章对应的<b>选题关键词</b>（能在评分表选题列里搜到的词）再点「绑定」；<b>不输关键词直接点「绑定」</b>会按页面真实标题给出智能推荐候选，点一行即可绑。若该页<b>本就不需要绑</b>（功能页、聚合页等），点「忽略」。</p>`;
      for (const u of d.pending.urls) {
        const short = u.replace(/^https?:\/\/(www\.)?/, "");
        html += `<div class="bind-row">
          <span class="bind-url" title="${escapeHtml(u)}">${escapeHtml(short)}</span>
          <input class="bind-kw grow" placeholder="选题关键词，如：sports bra running" data-url="${escapeHtml(u)}">
          <button class="mini-btn bind-go">绑定</button>
          <button class="mini-btn ghost bind-ignore" data-url="${escapeHtml(u)}">忽略</button>
        </div>`;
      }
      pend.innerHTML = html;
      pend.querySelectorAll(".bind-go").forEach(btn => btn.addEventListener("click", () => {
        const input = btn.parentElement.querySelector(".bind-kw");
        bindGo(input.dataset.url, input.value);
      }));
      pend.querySelectorAll(".bind-ignore").forEach(btn => btn.addEventListener("click", async () => {
        try {
          await post("/api/bindings/ignore", { url: btn.dataset.url, reason: "无需绑定" });
          loadBindings();
        } catch (e) {
          showModal("忽略失败", `<p class="warn-text">${escapeHtml(e.message)}</p>`, false);
        }
      }));
    }
    if (!d.bindings.length) {
      list.innerHTML = '<p class="hint">暂无绑定记录。</p>';
    } else {
      let html = "<table><tr><th>已发布URL</th><th>对应选题</th><th>绑定时间</th><th></th></tr>";
      for (const b of d.bindings) {
        const short = (b.url || "").replace(/^https?:\/\/(www\.)?/, "");
        html += `<tr><td title="${escapeHtml(b.url || "")}">${escapeHtml(short)}</td>
          <td>${escapeHtml(b.topic || "")}</td><td>${escapeHtml(b.bound_at || "")}</td>
          <td><button class="mini-btn ghost bind-rm" data-url="${escapeHtml(b.url || "")}">解绑</button></td></tr>`;
      }
      list.innerHTML = html + "</table>";
      list.querySelectorAll(".bind-rm").forEach(btn => btn.addEventListener("click", async () => {
        try {
          await post("/api/bindings/unbind", { url: btn.dataset.url });
          loadBindings();
        } catch (e) {
          showModal("解绑失败", `<p class="warn-text">${escapeHtml(e.message)}</p>`, false);
        }
      }));
    }
    if (ign) {
      const items = d.ignores || [];
      if (!items.length) {
        ign.innerHTML = "";
      } else {
        let ih = `<p class="hint">已忽略 <b>${items.length}</b> 个 URL（不参与待绑定统计）：</p>
          <table class="watch-table"><tr><th>URL</th><th>原因</th><th>时间</th><th></th></tr>`;
        for (const it of items) {
          const short = (it.url || "").replace(/^https?:\/\/(www\.)?/, "");
          ih += `<tr><td title="${escapeHtml(it.url || "")}">${escapeHtml(short)}</td><td>${escapeHtml(it.reason || "-")}</td><td>${escapeHtml(it.ignored_at || "-")}</td>
            <td><button class="mini-btn ghost bind-unignore" data-url="${escapeHtml(it.url || "")}">恢复</button></td></tr>`;
        }
        ign.innerHTML = ih + "</table>";
        ign.querySelectorAll(".bind-unignore").forEach(btn => btn.addEventListener("click", async () => {
          try {
            await post("/api/bindings/unignore", { url: btn.dataset.url });
            loadBindings();
          } catch (e) {
            showModal("恢复失败", `<p class="warn-text">${escapeHtml(e.message)}</p>`, false);
          }
        }));
      }
    }
  } catch (e) {
    pend.innerHTML = `<p class="msg-err">加载失败：${escapeHtml(e.message)}</p>`;
  }
}

async function bindGo(url, kw) {
  if ((kw || "").trim()) return doBind(url, { keyword: kw.trim() });
  // 空关键词：按真实页面标题智能推荐候选行，人点一下即可绑定（仍不自动写表）
  let sug = null;
  try { sug = await api(`/api/bindings/suggest?url=${encodeURIComponent(url)}`); } catch (e) { /* 推荐失败降级提示 */ }
  const cands = (sug && sug.candidates) || [];
  if (!cands.length) {
    showModal("输入选题关键词",
      `<p class="hint">该页暂无智能推荐候选（可能未收录标题或选题词差异过大）。请手动输入能在评分表「选题」列搜到的词，例如：<b>sports bra running</b>。</p>`,
      false);
    return;
  }
  const short = url.replace(/^https?:\/\/(www\.)?/, "");
  let html = `<p class="hint">按页面标题「${escapeHtml(sug.title || "")}」智能匹配出 ${cands.length} 个候选，点「选这行」即绑定（确认后才写评分表）：</p>`;
  for (const c of cands) {
    html += `<div class="bind-cand">
      <button class="mini-btn cand-pick-sug" data-file="${escapeHtml(c.file)}" data-row="${c.row}">选这行</button>
      <span>${escapeHtml(c.topic)}<br><small>${escapeHtml(String(c.file).split(/[\\/]/).slice(-2).join("/"))} · 第 ${c.row} 行 · 重合词 ${c.overlap}</small></span>
    </div>`;
  }
  showModal("智能推荐绑定：" + short, html, false, { hideOk: true, cancelLabel: "取消" });
  $("modal-body").querySelectorAll(".cand-pick-sug").forEach(btn => btn.addEventListener("click", () => {
    closeModal();
    doBind(url, { file: btn.dataset.file, row: Number(btn.dataset.row) });
  }));
}

async function doBind(url, payload) {
  try {
    const r = await post("/api/bindings/bind", Object.assign({ url }, payload));
    showModal("✅ 绑定成功",
      `<p>已把 <b>${escapeHtml(r.hit.topic)}</b> 与 ${escapeHtml(url)} 绑定，并写入评分表「已发布URL」列${r.written ? "" : "（写入未成功，请检查文件权限）"}。</p><p class="hint">之后每次⑤+ 效果回填都会自动对齐这一行。</p>`,
      true, { onOk: () => { closeModal(); loadBindings(); } });
  } catch (e) {
    const cands = e.payload && e.payload.candidates;
    if (cands && cands.length) {
      let html = `<p>关键词命中多行，请确认是下面哪一条：</p>`;
      for (const c of cands) {
        html += `<div class="bind-cand">
          <button class="mini-btn cand-pick" data-file="${escapeHtml(c.file)}" data-row="${c.row}">选这行</button>
          <span>${escapeHtml(c.topic)}<br><small>${escapeHtml(c.file.split(/[\\/]/).slice(-2).join("/"))} · 第 ${c.row} 行</small></span>
        </div>`;
      }
      showModal("确认对应哪一行", html, false, { hideOk: true, cancelLabel: "取消" });
      $("modal-body").querySelectorAll(".cand-pick").forEach(btn => btn.addEventListener("click", () => {
        closeModal();
        doBind(url, { file: btn.dataset.file, row: Number(btn.dataset.row) });
      }));
    } else {
      showModal("绑定失败", `<p class="warn-text">${escapeHtml(e.message)}</p>`, false);
    }
  }
}

// ---------- 🤖 AI 评分预填 ----------
let scoreDraftsCache = [];
async function loadScoreDrafts() {
  const box = $("score-draft-box");
  try {
    const d = await api("/api/score-drafts");
    scoreDraftsCache = d.drafts || [];
    if (!scoreDraftsCache.length) {
      box.innerHTML = '<p class="hint">暂无评分建议草稿。点「生成评分建议」起草。</p>';
      return;
    }
    let html = '<table class="draft"><tr><th>草稿</th><th>时间</th><th>建议行</th><th></th></tr>';
    for (const dr of scoreDraftsCache) {
      html += `<tr><td>${escapeHtml(dr.name)}</td><td>${escapeHtml(dr.generated_at || "")}</td>` +
        `<td>${dr.suggested}/${dr.total}</td>` +
        `<td><button class="small score-draft-view" data-path="${escapeHtml(dr.path)}">查看并应用</button></td></tr>`;
    }
    box.innerHTML = html + "</table>";
    box.querySelectorAll(".score-draft-view").forEach(b =>
      b.addEventListener("click", () => viewScoreDraft(b.dataset.path)));
  } catch (e) {
    box.innerHTML = `<p class="msg-err">${escapeHtml(e.message)}</p>`;
  }
}

function viewScoreDraft(path) {
  const dr = scoreDraftsCache.find(x => x.path === path);
  if (!dr) return;
  let rows = "";
  for (const it of dr.items) {
    const dims = Object.entries(it.scores || {}).map(([k, v]) => `${escapeHtml(k)} ${v}`).join(" · ");
    rows += `<tr><td>${it.row}</td><td>${escapeHtml(it.topic)}</td><td class="k">${dims}</td><td>${escapeHtml(it.reason || "")}</td></tr>`;
  }
  showModal(`评分建议草稿：${dr.name}`,
    `<p class="hint">共 ${dr.items.length} 条；「应用空白项」只填空单元格，已有分数不动。目标表：${escapeHtml(String(dr.file || "").split(/[\\/]/).pop())}</p>
     <table class="draft"><tr><th>行</th><th>选题</th><th>建议分</th><th>理由</th></tr>${rows}</table>`,
    false, { okLabel: "应用空白项",
             onOk: async () => { closeModal(); await applyScoreDraft(path); } });
}

async function applyScoreDraft(path) {
  try {
    const r = await post("/api/score-suggest/apply", { draft: path });
    showModal("✅ 已写入",
      `<p class="hint">写入 ${r.written} 格，跳过已填 ${r.skipped} 格。关闭后评分表自动刷新。</p>`,
      true, { onOk: () => { closeModal(); loadScoredTable(); loadScoreDrafts(); } });
  } catch (e) {
    showModal("应用失败", `<p class="warn-text">${escapeHtml(e.message)}</p>`, false);
  }
}

$("btn-score-suggest")?.addEventListener("click", () => {
  const btn = $("btn-score-suggest"), out = $("score-sugg-result");
  postJob("/api/score-suggest", {
    limit: Number($("score-sugg-limit").value) || 10,
    all: $("score-sugg-all").checked,
  }, btn, "起草中…").then(d => {
    out.innerHTML = `<p class="msg-ok">✓ 已起草 ${d.suggested}/${d.total_candidates} 行 → ${escapeHtml(d.draft)}</p>`;
    loadScoreDrafts();
  }).catch(e => {
    out.innerHTML = `<p class="msg-err">✗ ${escapeHtml(e.message)}</p>`;
  });
});
$("btn-score-drafts")?.addEventListener("click", loadScoreDrafts);

// ---------- 📮 批量请求收录 ----------
function updateIndexBatchBtn() {
  const btn = $("btn-index-batch");
  if (!btn) return;
  const n = document.querySelectorAll("#index-pending-box .idx-cb:checked").length;
  btn.disabled = !n;
  btn.textContent = `提交已选（${n}）`;
}

async function loadIndexPending() {
  const box = $("index-pending-box"), out = $("index-batch-result");
  out.innerHTML = "";
  box.innerHTML = '<p class="hint">加载中…</p>';
  try {
    const d = await api("/api/index-pending");
    const urls = d.urls || [];
    if (!urls.length) {
      box.innerHTML = '<p class="hint">🎉 最新 GSC 快照里没有未收录 URL。</p>';
      updateIndexBatchBtn();
      return;
    }
    let html = `<p class="hint">未收录 ${urls.length} 条（默认全选）：</p>`;
    for (const it of urls) {
      const short = it.url.replace(/^https?:\/\/(www\.)?/, "");
      html += `<label class="batch-row"><input type="checkbox" class="idx-cb" data-url="${escapeHtml(it.url)}" checked>` +
        `<span title="${escapeHtml(it.url)}">${escapeHtml(short)}</span><span class="tag">${escapeHtml(it.verdict)}</span></label>`;
    }
    box.innerHTML = html;
    box.querySelectorAll(".idx-cb").forEach(cb => cb.addEventListener("change", updateIndexBatchBtn));
    updateIndexBatchBtn();
  } catch (e) {
    box.innerHTML = `<p class="msg-err">加载失败：${escapeHtml(e.message)}</p>`;
  }
}

$("btn-index-pending")?.addEventListener("click", loadIndexPending);
$("btn-index-batch")?.addEventListener("click", async () => {
  const btn = $("btn-index-batch"), out = $("index-batch-result");
  const urls = [...document.querySelectorAll("#index-pending-box .idx-cb:checked")]
    .map(x => x.dataset.url);
  if (!urls.length) return;
  try {
    const r = await post("/api/request-indexing-batch", { urls });
    const fails = (r.results || []).filter(x => !x.ok)
      .map(x => `<div>${escapeHtml(x.url)} — ${escapeHtml(x.error || "失败")}</div>`).join("");
    out.innerHTML = `<p class="msg-ok">✓ 成功 ${r.success}/${r.total}${r.failed ? `，失败 ${r.failed}` : ""}</p>` + fails;
    loadIndexPending();
  } catch (e) {
    out.innerHTML = `<p class="msg-err">✗ ${escapeHtml(e.message)}</p>`;
  }
});

// ---------- 🔁 旧文更新工作台 ----------
async function loadUpdateQueue() {
  const box = $("update-queue-box");
  try {
    const q = await api("/api/update-queue");
    const pend = (q || []).filter(x => !x.done);
    if (!pend.length) {
      box.innerHTML = '<p class="hint">更新队列是空的。⑨ inventory 的合并候选、GSC 诊断会自动入队；也可点下方「历史修订稿」看已完成的工作。</p>';
      return;
    }
    let html = `<p class="hint">待处理 ${pend.length} 条：</p>`;
    for (const it of pend) {
      const short = String(it.url || "").replace(/^https?:\/\/(www\.)?/, "");
      html += `<div class="bind-row">
        <span class="bind-url" title="${escapeHtml(it.url || "")}">${escapeHtml(short)}</span>
        <span class="bind-kw grow" title="${escapeHtml(it.reason || "")}">${escapeHtml(it.reason || "（无原因）")}</span>
        <button class="mini-btn upd-gen" data-url="${escapeHtml(it.url || "")}" data-reason="${escapeHtml(it.reason || "")}">生成AI修订稿</button>
        <button class="mini-btn ghost upd-done" data-url="${escapeHtml(it.url || "")}">完成</button>
      </div>`;
    }
    box.innerHTML = html;
    box.querySelectorAll(".upd-gen").forEach(b => b.addEventListener("click", async () => {
      const btn = b;
      btn.disabled = true; btn.textContent = "拉取+起草中…";
      try {
        const r = await post("/api/update-draft", { url: b.dataset.url, reason: b.dataset.reason });
        $("update-result").innerHTML = `<p class="msg-ok">✓ 修订稿已起草（${escapeHtml(r.draft.created_at)}），原文 ${r.draft.original_html_len} 字符。到下方「历史修订稿」核对后存为 WP 草稿。</p>`;
        loadUpdateDrafts();
      } catch (e) {
        $("update-result").innerHTML = `<p class="msg-err">✗ ${escapeHtml(e.message)}</p>`;
      } finally {
        btn.disabled = false; btn.textContent = "生成AI修订稿";
      }
    }));
    box.querySelectorAll(".upd-done").forEach(b => b.addEventListener("click", async () => {
      try {
        await post("/api/update-queue/done", { url: b.dataset.url });
        loadUpdateQueue();
      } catch (e) {
        $("update-result").innerHTML = `<p class="msg-err">✗ ${escapeHtml(e.message)}</p>`;
      }
    }));
  } catch (e) {
    box.innerHTML = `<p class="msg-err">加载失败：${escapeHtml(e.message)}</p>`;
  }
}

let updateDraftsCache = [];
async function loadUpdateDrafts() {
  const box = $("update-draft-box");
  try {
    const d = await api("/api/update-drafts");
    updateDraftsCache = d.drafts || [];
    if (!updateDraftsCache.length) {
      box.innerHTML = '<p class="hint">暂无修订稿。</p>';
      return;
    }
    let html = '<table class="draft"><tr><th>时间</th><th>页面</th><th></th></tr>';
    for (const dr of updateDraftsCache) {
      const short = String(dr.url || "").replace(/^https?:\/\/(www\.)?/, "");
      html += `<tr><td>${escapeHtml(dr.created_at)}</td><td title="${escapeHtml(dr.url)}">${escapeHtml(short)}</td>
        <td><button class="small upd-view" data-path="${escapeHtml(dr.path)}">核对</button></td></tr>`;
    }
    box.innerHTML = html + "</table>";
    box.querySelectorAll(".upd-view").forEach(b => b.addEventListener("click", () => viewUpdateDraft(b.dataset.path)));
  } catch (e) {
    box.innerHTML = `<p class="msg-err">${escapeHtml(e.message)}</p>`;
  }
}

async function viewUpdateDraft(path) {
  try {
    const d = await api(`/api/update-draft/view?path=${encodeURIComponent(path)}`);
    showModal(`核对修订稿：${d.title || d.url}`,
      `<p class="hint">原文 ${d.original_html_len || 0} 字符 · 起草于 ${escapeHtml(d.created_at)}。请通读；确认后点「存为 WP 草稿」（写回原条目 status=draft，不直接发布）。</p>
       <pre class="upd-preview">${escapeHtml(d.draft_md || "")}</pre>`,
      false, { okLabel: "存为 WP 草稿",
               onOk: async () => {
                 try {
                   const r = await post("/api/update-draft/publish", { draft: path });
                   closeModal();
                   showModal("✅ 已存为草稿",
                     `<p class="hint">已在 WordPress 写回原条目（ID ${r.id}，status=draft）。请到 WP 后台最终审核后再发布。</p>`,
                     true, { onOk: () => { closeModal(); loadUpdateDrafts(); } });
                 } catch (e) {
                   closeModal();
                   showModal("写回失败", `<p class="warn-text">${escapeHtml(e.message)}</p>`, false);
                 }
               } });
  } catch (e) {
    showModal("打开失败", `<p class="warn-text">${escapeHtml(e.message)}</p>`, false);
  }
}

$("btn-update-queue")?.addEventListener("click", loadUpdateQueue);
$("btn-update-drafts")?.addEventListener("click", loadUpdateDrafts);

// ---------- 🚀 一键成稿 ----------
let genCandsCache = [];
async function loadGenCandidates() {
  const box = $("gen-cands-box"), out = $("gen-assist-result");
  out.innerHTML = "";
  box.innerHTML = '<p class="hint">加载中…</p>';
  try {
    const d = await api("/api/gen-candidates");
    genCandsCache = d.candidates || [];
    if (!genCandsCache.length) {
      box.innerHTML = '<p class="hint">评分表里没有「未发布」选题了。可先去①/②补充候选。</p>';
      updateGenRunBtn();
      return;
    }
    let html = `<p class="hint">可成稿候选 ${genCandsCache.length} 条（默认全选，按加权得分排序）：</p>`;
    for (const it of genCandsCache) {
      const score = it.score === null ? "—" : it.score;
      const pr = it.priority || "—";
      html += `<label class="batch-row"><input type="checkbox" class="gen-cb" data-idx="${it.row}" checked>` +
        `<span><span class="tag">${escapeHtml(String(pr))}</span> ${escapeHtml(it.topic)}` +
        `<br><small>${escapeHtml(String(it.file).split(/[\\/]/).pop())}#${it.row} · ${escapeHtml(it.channel)} · 加权 ${escapeHtml(score)}${it.keyword ? " · kw: " + escapeHtml(it.keyword) : ""}</small></span></label>`;
    }
    box.innerHTML = html;
    box.querySelectorAll(".gen-cb").forEach(cb => cb.addEventListener("change", updateGenRunBtn));
    updateGenRunBtn();
  } catch (e) {
    box.innerHTML = `<p class="msg-err">加载失败：${escapeHtml(e.message)}</p>`;
  }
}
function updateGenRunBtn() {
  const btn = $("btn-gen-run");
  if (!btn) return;
  const n = document.querySelectorAll("#gen-cands-box .gen-cb:checked").length;
  btn.disabled = !n;
  btn.textContent = `批量成稿（${n}）`;
}

async function loadGenDrafts() {
  const box = $("gen-draft-box");
  try {
    const d = await api("/api/gen-drafts/list");
    const drafts = d.drafts || [];
    if (!drafts.length) { box.innerHTML = '<p class="hint">暂无历史成稿。</p>'; return; }
    let html = '<table class="draft"><tr><th>时间</th><th>选题</th><th>字数</th><th></th></tr>';
    for (const dr of drafts) {
      html += `<tr><td>${escapeHtml(dr.created_at)}</td><td>${escapeHtml(dr.topic)}</td><td>${dr.chars || 0}</td>` +
        `<td><button class="small gen-view" data-path="${escapeHtml(dr.meta)}">核对并存草稿</button></td></tr>`;
    }
    box.innerHTML = html + "</table>";
    box.querySelectorAll(".gen-view").forEach(b => b.addEventListener("click", () => viewGenDraft(b.dataset.path)));
  } catch (e) {
    box.innerHTML = `<p class="msg-err">${escapeHtml(e.message)}</p>`;
  }
}

async function viewGenDraft(metaPath) {
  try {
    const d = await api(`/api/gen-draft/view?path=${encodeURIComponent(metaPath)}`);
    showModal(`成稿核对：${d.topic}`,
      `<p class="hint">来源 ${escapeHtml(d.source || "")} · ${escapeHtml(d.channel)} · ${d.chars} 字符 · ${escapeHtml(d.created_at)}。通读并自行修正事实后，点「存为 WP 草稿」（不直接发布）。</p>
       <pre class="upd-preview">${escapeHtml(d.markdown || "")}</pre>`,
      false, { okLabel: "存为 WP 草稿",
               onOk: async () => {
                 try {
                   const r = await post("/api/gen-draft/publish", { draft: metaPath });
                   closeModal();
                   showModal("✅ 已存为草稿",
                     `<p class="hint">WordPress 草稿已创建（ID ${r.id}，${escapeHtml(r.link || "")}）。请到后台终审后再正式发布。</p>`,
                     true, { onOk: () => { closeModal(); loadGenDrafts(); } });
                 } catch (e) {
                   closeModal();
                   showModal("写回失败", `<p class="warn-text">${escapeHtml(e.message)}</p>`, false);
                 }
               } });
  } catch (e) {
    showModal("打开失败", `<p class="warn-text">${escapeHtml(e.message)}</p>`, false);
  }
}

$("btn-gen-cands")?.addEventListener("click", loadGenCandidates);
$("btn-gen-draft-list")?.addEventListener("click", loadGenDrafts);
$("btn-gen-run")?.addEventListener("click", async () => {
  const out = $("gen-assist-result");
  const idxs = new Set([...document.querySelectorAll("#gen-cands-box .gen-cb:checked")].map(x => Number(x.dataset.idx)));
  const rows = genCandsCache.filter(c => idxs.has(c.row)).slice(0, 20);
  if (!rows.length) return;
  out.innerHTML = `<p class="msg">⏳ AI 成稿中（${rows.length} 篇，每篇约需 20–60 秒）…</p>`;
  try {
    const r = await post("/api/gen-drafts", { items: rows });
    out.innerHTML = `<p class="msg-ok">✓ 成功 ${r.generated}/${rows.length} 篇；失败 ${r.failed} 篇。到下方「历史成稿」核对。</p>` +
      (r.errors || []).map(e => `<p class="msg-err">✗ ${escapeHtml(e.topic || "")} — ${escapeHtml(e.error)}</p>`).join("");
    loadGenDrafts();
    loadGenCandidates();
  } catch (e) {
    out.innerHTML = `<p class="msg-err">✗ ${escapeHtml(e.message)}</p>`;
  }
});

// ---------- 🔄 一键同步站点清单 ----------
$("btn-sync-published")?.addEventListener("click", async () => {
  const out = $("sync-published-result");
  out.innerHTML = '<p class="msg">⏳ 正在从 sitemap 拉取并回填…</p>';
  try {
    const r = await post("/api/sync-published", { backfill: $("sync-backfill").checked });
    if (!r.ok) throw new Error(r.error || "同步失败");
    const bf = r.backfill && r.backfill.written !== undefined
      ? `回填空白URL ${r.backfill.written} 格 / ${r.backfill.tables} 张表` : "未回填";
    out.innerHTML = `<p class="msg-ok">✓ 新增 URL ${r.added ?? 0} 条，清单共 ${r.total_now ?? "?"} 条；${escapeHtml(bf)}</p>`;
    loadBindings();
  } catch (e) {
    out.innerHTML = `<p class="msg-err">✗ ${escapeHtml(e.message)}</p>`;
  }
});

// ---------- 示例模式 ----------
async function loadDemoBanner() {
  try {
    const d = await api("/api/demo");
    $("demo-banner").hidden = !d.demo;
  } catch (e) { /* 辅助信息，静默 */ }
}

async function setDemo(on) {
  await post("/api/demo", { on });
  await loadDemoBanner();
  showModal(
    on ? "🎮 示例模式已开启" : "已退出示例模式",
    on ? "<p>采集 / 生成 / AI 建议使用预置数据；写回与发布类操作已停用（防止误写真实站点）。</p>"
       : "<p>已恢复真实模式。</p>",
    false);
}

$("btn-demo-off").addEventListener("click", () => setDemo(false));
$("btn-demo").addEventListener("click", () => setDemo(true));

// ---------- 初始化 ----------
checkConfig();
loadDemoBanner();
loadDashboard();
loadProfiles();
loadConfig();
loadLicenseStatus();
loadSkillStatus();
loadSetupStatus().then(() => {
  // 首次打开默认弹「帮助中心」（手册直达 + 运行日志），不再抢屏弹待接入项详情；
  // 「N 项待接入」按钮保留在顶栏，随时可点开查看。若已有弹窗占屏则跳过。
  const mask = $("modal-mask");
  if (!mask.classList.contains("on")) {
    openHelp();
  }
});
silentUpdateCheck();
