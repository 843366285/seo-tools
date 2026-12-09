// 🚀 Reddit 增长面板（⑰）：只出清单与草稿，不自动发帖/写回站点。
// 依赖 app.js 提供的 $ / api / post / postJob / escapeHtml。

let RD_LAST_PROSPECTS = "";   // 最新候选清单的仓库相对路径，供「起草回复」使用

function rdStatsLine(s) {
  if (!s) return "";
  const parts = [];
  for (const [k, v] of Object.entries(s)) parts.push(`${k}=${v}`);
  return parts.join(" · ");
}

async function loadReddit() {
  try {
    const d = await api("/api/reddit/latest");
    // 摘要区：最近产物
    const box = $("reddit-summary");
    const groups = [
      ["候选清单", d.prospects], ["标题改写", d.titles],
      ["回复草稿", d.replies], ["引用审计", d.audits], ["首帖草稿", d.post_drafts],
    ];
    let html = '<div class="row" style="gap:12px;flex-wrap:wrap">';
    for (const [label, arr] of groups) {
      const latest = (arr || [])[0];
      const stat = latest ? rdStatsLine(latest.stats) : "暂无产物";
      html += `<div class="mini-card"><b>${label}</b><br>` +
              (latest ? `<code>${escapeHtml(latest.file)}</code><br>${escapeHtml(stat)}`
                      : `<span class="hint">${escapeHtml(stat)}</span>`) +
              `</div>`;
    }
    html += "</div>";
    box.innerHTML = html;

    // 有最新候选清单就直接渲染
    if (d.prospects && d.prospects.length) {
      RD_LAST_PROSPECTS = d.prospects[0].path;
      renderProspects(d.prospects[0].items || [], d.prospects[0].stats || {});
    }
  } catch (e) {
    $("reddit-summary").innerHTML = `<p class="msg-err">✗ ${escapeHtml(e.message)}</p>`;
  }
}

function renderProspects(items, stats) {
  const btn = $("btn-rd-reply");
  if (items.length) btn.disabled = false;
  let html = `<p class="hint">${escapeHtml(rdStatsLine(stats))}　清单文件：<code>${escapeHtml(RD_LAST_PROSPECTS)}</code></p>`;
  html += '<table class="mini"><tr><th>#</th><th>版面</th><th>标题</th><th>热度</th><th>链接</th></tr>';
  for (const it of items) {
    const heat = [
      it.points != null ? `${it.points} points` : "",
      it.comments != null ? `${it.comments} comments` : "",
      it.age_hint || "",
    ].filter(Boolean).join(" · ") || "—";
    html += `<tr><td>${it.rank}</td><td>r/${escapeHtml(it.subreddit || "")}</td>` +
            `<td>${escapeHtml((it.title || "").slice(0, 80))}</td>` +
            `<td>${escapeHtml(heat)}</td>` +
            `<td><a href="${encodeURI(it.url)}" target="_blank" rel="noopener">打开</a></td></tr>`;
  }
  html += "</table>";
  $("rd-prospects-result").innerHTML = html;
}

function renderTitles(items) {
  let html = '<table class="mini"><tr><th>页面</th><th>原 SEO 标题</th><th>Reddit 改写标题</th><th>摘要</th></tr>';
  for (const it of items) {
    html += `<tr><td style="max-width:220px;word-break:break-all">${escapeHtml(it.url)}</td>` +
            `<td>${escapeHtml((it.original_title || "").slice(0, 80))}</td>` +
            `<td><b>${escapeHtml((it.reddit_title || "").slice(0, 90))}</b></td>` +
            `<td>${escapeHtml((it.summary || "").slice(0, 120))}</td></tr>`;
  }
  html += "</table>";
  $("rd-titles-result").innerHTML = html;
}

async function rdProspects(btn) {
  const limit = parseInt($("rd-limit").value || "30", 10);
  try {
    const d = await postJob("/api/reddit/prospects", { limit }, btn, "采集候选帖");
    if (d.demo) { $("rd-prospects-result").innerHTML = "<p>示例模式：无真实数据。</p>"; return; }
    RD_LAST_PROSPECTS = d.draft || "";
    renderProspects(d.items || [], d.stats || {});
    if (!(d.items || []).length) $("rd-prospects-result").innerHTML += "<p>本次没有可保留的候选帖。</p>";
  } catch (e) {
    $("rd-prospects-result").innerHTML = `<p class="msg-err">✗ ${escapeHtml(e.message)}</p>`;
  }
}

async function rdReply(btn) {
  if (!RD_LAST_PROSPECTS) {
    $("rd-prospects-result").innerHTML = "<p class='msg-err'>请先采集候选帖。</p>";
    return;
  }
  try {
    const d = await postJob("/api/reddit/reply",
      { prospects_file: RD_LAST_PROSPECTS, top: 3 }, btn, "起草回复");
    let html = `<p class="hint">草稿文件：<code>${escapeHtml(d.draft || "")}</code></p>`;
    for (const it of d.items || []) {
      html += `<div class="mini-card"><b>r/${escapeHtml(it.subreddit || "")} · ${escapeHtml((it.title || "").slice(0, 70))}</b>` +
              `<br><code>${escapeHtml(it.url)}</code>` +
              `<pre class="reply-pre">${escapeHtml(it.reply || it.error || "[空]")}</pre></div>`;
    }
    $("rd-prospects-result").innerHTML = html + $("rd-prospects-result").innerHTML;
  } catch (e) {
    $("rd-prospects-result").innerHTML = `<p class="msg-err">✗ ${escapeHtml(e.message)}</p>`;
  }
}

async function rdTitles(btn) {
  const urlsText = $("rd-title-url").value.trim();
  const limit = parseInt($("rd-title-limit").value || "5", 10);
  try {
    const d = await postJob("/api/reddit/titles", { urls: urlsText, limit }, btn, "AI 改写标题");
    if (d.demo) { $("rd-titles-result").innerHTML = "<p>示例模式：无真实数据。</p>"; return; }
    renderTitles(d.items || []);
  } catch (e) {
    $("rd-titles-result").innerHTML = `<p class="msg-err">✗ ${escapeHtml(e.message)}</p>`;
  }
}

async function rdPost(btn) {
  const source = $("rd-post-source").value.trim();
  if (!source) { $("rd-post-result").innerHTML = "<p class='msg-err'>请填写来源文章 URL 或 md 文件。</p>"; return; }
  const body = {
    source,
    subreddit: $("rd-post-sub").value.trim(),
    mode: "link",
    campaign: $("rd-post-campaign").value.trim(),
    register: $("rd-post-register").checked,
  };
  try {
    const d = await postJob("/api/reddit/post-draft", body, btn, "生成首帖草稿");
    const p = d.post || {};
    $("rd-post-result").innerHTML =
      `<div class="mini-card"><b>r/${escapeHtml(p.subreddit || "")} · ${escapeHtml(p.mode || "")}</b>` +
      `<br>标题：<b>${escapeHtml(p.post_title || "")}</b>` +
      (p.disclosure ? `<br>披露行：${escapeHtml(p.disclosure)}` : "") +
      (p.link ? `<br>UTM 链接：<code>${escapeHtml(p.link)}</code>` : "") +
      (p.registered ? `<br>✅ 已登记台账（状态=待发）` : "") +
      `<pre class="reply-pre">${escapeHtml(p.post_body || "")}</pre></div>` +
      `<p class="hint">草稿文件：<code>${escapeHtml(d.draft || "")}</code>（未向 Reddit 发送任何请求）</p>`;
  } catch (e) {
    $("rd-post-result").innerHTML = `<p class="msg-err">✗ ${escapeHtml(e.message)}</p>`;
  }
}

async function rdAudit(btn) {
  const file = $("rd-audit-file").value.trim() || "data/published_urls.txt";
  try {
    const d = await postJob("/api/reddit/audit", { urls_file: file }, btn, "引用审计");
    const s = d.stats || {};
    let html = `<p class="hint">URL ${s.urls ?? 0} · 抓取成功 ${s.ok ?? 0} · 含来源标记 ${s.with_marker ?? 0} · <b>落在第 1 屏 ${s.first_screen ?? 0}</b>　报告：<code>${escapeHtml(d.draft || "")}</code></p>`;
    html += '<table class="mini"><tr><th>页面</th><th>判定</th><th>标记</th></tr>';
    for (const r of d.items || []) {
      const icon = r.first_screen ? "✓ 第1屏" : (r.has_marker ? "△ 正文" : "✗ 无");
      html += `<tr><td style="max-width:280px;word-break:break-all">${escapeHtml(r.url)}</td>` +
              `<td>${icon}</td><td>${escapeHtml((r.markers || []).join(", ") || (r.error || "-"))}</td></tr>`;
    }
    html += "</table>";
    $("rd-audit-result").innerHTML = html;
  } catch (e) {
    $("rd-audit-result").innerHTML = `<p class="msg-err">✗ ${escapeHtml(e.message)}</p>`;
  }
}

document.addEventListener("DOMContentLoaded", () => {
  const bind = (id, fn) => {
    const el = $(id);
    if (el) el.addEventListener("click", () => fn(el));
  };
  bind("btn-rd-prospects", rdProspects);
  bind("btn-rd-reply", rdReply);
  bind("btn-rd-titles", rdTitles);
  bind("btn-rd-post", rdPost);
  bind("btn-rd-audit", rdAudit);
  const fill = $("rd-title-fill-journal");
  if (fill) fill.addEventListener("click", async (e) => {
    e.preventDefault();
    try {
      const d = await api("/api/reddit/latest");
      const urls = d.journal_urls || [];
      if (urls.length) $("rd-title-url").value = urls.join("\n");
      else alert("published_urls.txt 里没有 /journal/ 链接，请手动粘贴。");
    } catch (err) {
      alert("读取失败：" + err.message);
    }
  });
});

window.loadReddit = loadReddit;
