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
    const need = [];
    if (!cfg.serper_api_key) need.push("Serper");
    if (!cfg.deepseek_api_key) need.push("DeepSeek");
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
const CONFIG_KEYS = [
  "serper_api_key", "deepseek_api_key", "deepseek_base_url", "deepseek_model",
  "wp_url", "wp_user", "wp_app_password",
  "gsc_site_url", "gsc_credentials_path",
];

async function loadConfig() {
  try {
    const cfg = await api("/api/config");
    const map = {
      serper_api_key: "cfg-serper",
      deepseek_api_key: "cfg-deepseek",
      deepseek_base_url: "cfg-ds-base",
      deepseek_model: "cfg-ds-model",
      wp_url: "cfg-wp-url",
      wp_user: "cfg-wp-user",
      wp_app_password: "cfg-wp-pwd",
      gsc_site_url: "cfg-gsc-site",
      gsc_credentials_path: "cfg-gsc-cred",
    };
    for (const [k, id] of Object.entries(map)) {
      if (cfg[k]) $(id).value = cfg[k];
    }
  } catch (e) { /* ignore */ }
}

$("btn-save-config").addEventListener("click", async () => {
  const msg = $("config-msg");
  const body = {
    serper_api_key: $("cfg-serper").value.trim(),
    deepseek_api_key: $("cfg-deepseek").value.trim(),
    deepseek_base_url: $("cfg-ds-base").value.trim(),
    deepseek_model: $("cfg-ds-model").value.trim(),
    wp_url: $("cfg-wp-url").value.trim(),
    wp_user: $("cfg-wp-user").value.trim(),
    wp_app_password: $("cfg-wp-pwd").value.trim(),
    gsc_site_url: $("cfg-gsc-site").value.trim(),
    gsc_credentials_path: $("cfg-gsc-cred").value.trim(),
  };
  try {
    await post("/api/config", body);
    msg.textContent = "✓ 已保存";
    msg.className = "msg-ok";
    checkConfig();
  } catch (e) {
    msg.textContent = "✗ " + e.message;
    msg.className = "msg-err";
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
