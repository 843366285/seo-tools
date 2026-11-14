// AI-SEO工具（试运行） - 前端逻辑
const $ = (id) => document.getElementById(id);
const api = async (url, opts) => {
  const res = await fetch(url, opts);
  let data = null;
  try { data = await res.json(); } catch (e) { data = null; }
  if (!res.ok || (data && data.error)) {
    throw new Error((data && data.error) || `请求失败 (${res.status})`);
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
    if (btn.dataset.tab === "files") loadFiles();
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
  deepseek_base_url: "cfg-ds-base",
  deepseek_model: "cfg-ds-model",
  wp_url: "cfg-wp-url",
  wp_user: "cfg-wp-user",
  wp_app_password: "cfg-wp-pwd",
  gsc_site_url: "cfg-gsc-site",
  gsc_credentials_path: "cfg-gsc-cred",
  proxy: "cfg-proxy",
};

// 服务商 → 对应的 API Key 输入框
const KEY_FIELD = {
  deepseek: "cfg-key-deepseek",
  "u2-flash": "cfg-key-u2-flash",
  "spark-x2.6": "cfg-key-spark-x2.6",
  custom: "cfg-key-deepseek",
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
    deepseek_base_url: $("cfg-ds-base").value.trim(),
    deepseek_model: $("cfg-ds-model").value.trim(),
    wp_url: $("cfg-wp-url").value.trim(),
    wp_user: $("cfg-wp-user").value.trim(),
    wp_app_password: $("cfg-wp-pwd").value.trim(),
    gsc_site_url: $("cfg-gsc-site").value.trim(),
    gsc_credentials_path: $("cfg-gsc-cred").value.trim(),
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

// ---------- ① 数据采集 ----------
function collectPayload(dryRun) {
  const custom = $("collect-queries").value.trim();
  const payload = {
    queries: custom,
    gl: $("collect-gl").value.trim() || "us",
    hl: $("collect-hl").value.trim() || "en",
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
  html += `<table class="mini"><tr><th>通道</th><th>检索式</th></tr>`;
  for (const item of expanded) {
    html += `<tr><td>${escapeHtml(item.channel)}</td><td><code>${escapeHtml(item.query)}</code></td></tr>`;
  }
  plan.innerHTML = html + "</table>";
}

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

// ---------- ③ 文章生成 ----------
let lastArticle = null;
$("btn-generate").addEventListener("click", async () => {
  const btn = $("btn-generate");
  const result = $("generate-result");
  btn.disabled = true;
  btn.textContent = "生成中…（约需 30–60 秒）";
  $("gen-output").textContent = "";
  try {
    const paa = $("gen-paa").value.split("\n").map((s) => s.trim()).filter(Boolean);
    const data = await post("/api/generate", {
      topic: $("gen-topic").value.trim(),
      keyword: $("gen-keyword").value.trim(),
      paa_list: paa,
      product_info: $("gen-product").value.trim() || undefined,
    });
    lastArticle = data.markdown;
    $("gen-output").textContent = data.markdown;
    result.querySelector("pre").style.display = "block";
    $("gen-file").innerHTML = `<a href="/api/download?name=${data.file}" target="_blank">${data.file}</a>`;
    result.insertAdjacentHTML("afterbegin",
      `<p class="msg-ok">✓ 生成完成 → ${data.file}（请人工核查后再发布）</p>`);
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
    });
    result.innerHTML = `<p class="msg-ok">✓ 发布成功（ID: ${data.id}）</p>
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

// ---------- ⑥ 文件 ----------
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

// ---------- 初始化 ----------
checkConfig();
loadConfig();
loadSkillStatus();
silentUpdateCheck();
