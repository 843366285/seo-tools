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
    if (!cfg.serper_api_key) need.push("Serper");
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
  serper_api_key: "cfg-serper",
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
};

// 服务商 → 对应的 API Key 输入框
const KEY_FIELD = {
  deepseek: "cfg-key-deepseek",
  "u2-flash": "cfg-key-u2-flash",
  "spark-x2.6": "cfg-key-spark-x2.6",
  custom: "cfg-key-deepseek",
};

// models.json 里的模型 id → 本工具字段
const IMPORT_TARGET = {
  "spark-x2.6": { key: "cfg-key-spark-x2.6", provider: "spark-x2.6", model: "spark-x2.6" },
  "u2-flash": { key: "cfg-key-u2-flash", provider: "u2-flash", model: "u2-flash" },
  "deepseek-v4-flash": { key: "cfg-key-deepseek", provider: "deepseek", model: "deepseek-v4-flash" },
  "deepseek-v4-pro": { key: "cfg-key-deepseek", provider: "deepseek", model: "deepseek-v4-pro" },
};

// 切换服务商：显示对应 Key 输入框，并按预设填充 Base URL / Model
function syncProviderUI(provider, opts = {}) {
  const presets = PROVIDER_PRESETS;
  const preset = presets[provider];
  document.querySelectorAll(".key-field").forEach((el) => {
    el.classList.toggle("on", el.dataset.provider === provider);
  });
  const baseEl = $("cfg-ds-base");
  const modelEl = $("cfg-ds-model");
  const hint = $("cfg-ai-hint");
  if (!preset) {
    hint.textContent = "自定义接口：请手动填写 Base URL 与 Model。";
    return;
  }
  const knownBases = Object.values(presets).map((p) => p.base_url).filter(Boolean);
  const knownModels = Object.values(presets).map((p) => p.model).filter(Boolean);
  const force = !!opts.force;
  if (force || !baseEl.value.trim() || knownBases.includes(baseEl.value.trim())) {
    baseEl.value = preset.base_url || "";
  }
  if (force || !modelEl.value.trim() || knownModels.includes(modelEl.value.trim())) {
    modelEl.value = preset.model || "";
  }
  hint.textContent = preset.doc
    ? `将调用 ${baseEl.value}/chat/completions · 模型 ${modelEl.value} · 文档 ${preset.doc}`
    : `将调用 ${baseEl.value}/chat/completions · 模型 ${modelEl.value}`;
}

async function loadConfig() {
  try {
    const cfg = await api("/api/config");
    PROVIDER_PRESETS = cfg.providers || {};
    for (const [k, id] of Object.entries(CONFIG_MAP)) {
      if (cfg[k]) $(id).value = cfg[k];
    }
    $("cfg-provider").value = cfg.ai_provider || "deepseek";
    syncProviderUI($("cfg-provider").value);
  } catch (e) { /* ignore */ }
}

$("cfg-provider").addEventListener("change", () => {
  syncProviderUI($("cfg-provider").value, { force: true });
});

function collectConfigBody() {
  return {
    serper_api_key: $("cfg-serper").value.trim(),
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

// 从 ~/.workbuddy/models.json 读取密钥，填入后自动保存
$("btn-import-models").addEventListener("click", async () => {
  const btn = $("btn-import-models");
  const msg = $("config-msg");
  btn.disabled = true;
  btn.textContent = "导入中…";
  try {
    const data = await post("/api/models-import", {});
    const models = data.models || {};
    const filled = [];
    const currentProvider = $("cfg-provider").value;
    for (const [id, m] of Object.entries(models)) {
      const target = IMPORT_TARGET[id];
      if (!target) continue;
      if (m.apiKey) {
        $(target.key).value = m.apiKey;
        filled.push(m.name || id);
      }
      // 只覆盖当前所选服务商的接口地址，避免把别的厂商地址冲掉
      if (target.provider === currentProvider) {
        if (m.url) $("cfg-ds-base").value = m.url;
        if (target.model) $("cfg-ds-model").value = target.model;
      }
    }
    if (!filled.length) {
      msg.textContent = "✗ models.json 里没有找到可用密钥";
      msg.className = "msg-err";
      return;
    }
    await saveConfig();
    msg.textContent = `✓ 已导入并保存：${filled.join("、")}`;
    msg.className = "msg-ok";
    syncProviderUI(currentProvider);
  } catch (e) {
    msg.textContent = "✗ " + e.message;
    msg.className = "msg-err";
  } finally {
    btn.disabled = false;
    btn.textContent = "从 models.json 导入密钥";
  }
});

// 测试当前表单里的 AI 接口能否连通
$("btn-test-ai").addEventListener("click", async () => {
  const btn = $("btn-test-ai");
  const msg = $("config-msg");
  const provider = $("cfg-provider").value;
  btn.disabled = true;
  btn.textContent = "测试中…";
  msg.textContent = "正在连接，请稍候…";
  msg.className = "";
  try {
    const data = await post("/api/test-ai", {
      provider: provider,
      api_key: ($(KEY_FIELD[provider]) || $("cfg-key-deepseek")).value.trim(),
      base_url: $("cfg-ds-base").value.trim(),
      model: $("cfg-ds-model").value.trim(),
    });
    msg.textContent = `✓ 连接成功：${data.name} · ${data.model} · ${data.base_url}` +
      (data.reply ? ` → “${data.reply}”` : "");
    msg.className = "msg-ok";
  } catch (e) {
    msg.textContent = "✗ " + e.message;
    msg.className = "msg-err";
  } finally {
    btn.disabled = false;
    btn.textContent = "测试连接";
  }
});

// ---------- ① 数据采集 ----------
$("btn-collect").addEventListener("click", async () => {
  const btn = $("btn-collect");
  const result = $("collect-result");
  btn.disabled = true;
  btn.textContent = "采集中…";
  result.innerHTML = "";
  try {
    const data = await post("/api/collect", {
      queries: $("collect-queries").value,
      gl: $("collect-gl").value.trim() || "us",
      hl: $("collect-hl").value.trim() || "en",
    });
    let html = `<p class="msg-ok">✓ 采集完成：${data.queries} 个关键词，共 ${data.rows} 条结果 → ${data.file}</p>`;
    if (data.preview && data.preview.length) {
      html += "<table><tr><th>类型</th><th>位置</th><th>标题</th><th>关键词</th></tr>";
      for (const r of data.preview) {
        html += `<tr><td>${r.type}</td><td>${r.position ?? "-"}</td><td>${escapeHtml(r.title)}</td><td>${escapeHtml(r.query)}</td></tr>`;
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
    result.innerHTML = `<pre>${JSON.stringify(data.result, null, 2)}</pre>`;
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

// ---------- 工具 ----------
function escapeHtml(s) {
  const d = document.createElement("div");
  d.textContent = s || "";
  return d.innerHTML;
}

// ---------- 初始化 ----------
checkConfig();
loadConfig();
