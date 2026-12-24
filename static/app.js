"use strict";
// Renders /api/view. All filtering, sorting and paging of the list is local.

const STATUS = {
  planned: { label: "已規劃", c: "var(--dim)" },
  in_progress: { label: "進行中", c: "var(--blue)" },
  waiting: { label: "等待中", c: "var(--gold)" },
  needs_you: { label: "待你處理", c: "var(--red)" },
  done: { label: "已完成", c: "var(--green)" },
  canceled: { label: "已取消", c: "var(--dim)" },
  unknown: { label: "未知", c: "var(--dim)" },
};
const OPEN = ["planned", "in_progress", "waiting", "needs_you"];
const CLOSED = ["done", "canceled"];
const PAGE_SIZE = 10;

const state = {
  kind: "month", anchor: null, trend: "period", view: null,
  bot: "", project: "", status: "open", cond: null,
  sort: { key: "last_activity_at", dir: 1 }, page: 0, projAll: false,
  tab: tabFromPath(), wall: null, wallBot: "", wallClosed: "7",
  boardProject: projectFromUrl(), board: null,
  zone: undefined, // the server's time zone; undefined means the browser's own
};

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
const parts = (ms) => {
  const o = {};
  for (const p of new Intl.DateTimeFormat("en-US", { timeZone: state.zone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(new Date(ms))) o[p.type] = p.value;
  return o;
};
function knownZone(name) {
  try { new Intl.DateTimeFormat("en-US", { timeZone: name }); return name; } catch (e) { return undefined; }
}
const fmtDate = (ms) => { if (ms == null) return "未知"; const p = parts(ms); return `${p.month}/${p.day}`; };
const fmtDateTime = (ms) => { if (ms == null) return "未知"; const p = parts(ms); return `${p.month}/${p.day} ${p.hour}:${p.minute}`; };
function fmtDur(ms) {
  if (ms == null) return "未知";
  const m = Math.max(0, Math.floor(ms / 60000));
  if (m < 60) return `${m} 分鐘`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h} 小時`;
  return `${Math.floor(h / 24)} 天`;
}
const botTag = (b) => `<span class="bot"><i style="--c:${botColor(b)}"></i>${esc(b)}</span>`;
const pill = (s) => { const st = STATUS[s] || STATUS.unknown; return `<span class="pill" style="--c:${st.c}"><i class="dot" style="--c:${st.c}"></i>${st.label}</span>`; };

// ---------------------------------------------------------------- data
async function loadView() {
  const q = new URLSearchParams({ period: state.kind, trend: state.trend });
  if (state.anchor) q.set("anchor", state.anchor);
  const [res] = await Promise.all([fetch(`/api/view?${q}`), state.tab === "wall" ? fetchWall() : state.tab === "board" ? fetchBoard() : null]);
  state.view = await res.json();
  state.anchor = state.view.period.anchor;
  state.zone = knownZone(state.view.zone);
  render();
}

async function syncNow() {
  try { await fetch("/api/sync", { method: "POST" }); } catch (e) { return; }
  renderSyncLine(true);
  const poll = async () => {
    const s = await (await fetch("/api/status")).json();
    if (s.syncing) setTimeout(poll, 3000); else loadView();
  };
  setTimeout(poll, 2000);
}

// ---------------------------------------------------------------- render
function render() {
  const v = state.view;
  renderSyncLine(v.sync.syncing);
  $("projectbanner").hidden = !v.project_error && !v.project_file_missing;
  $("projectbanner").className = v.project_error ? "banner error" : "banner info";
  $("projectbanner").textContent = v.project_error
    ? `專案對照檔 projects.ini 有問題：${v.project_error}。修好並存檔後重新整理頁面；在那之前總覽的項目都先歸「未分類」，專案牆和專案看板不顯示。`
    : "專案目前依 PR 的 repo 名稱判斷，沒有 PR 的歸「未分類」。要自訂名稱，把 projects.example.ini 複製成 projects.ini 再修改，存檔後重新整理頁面。";
  if (state.tab === "wall") return renderWall();
  if (state.tab === "board") return renderBoard();
  for (const b of $("periodkind").querySelectorAll("button")) b.classList.toggle("on", b.dataset.kind === state.kind);
  for (const b of $("trendmode").querySelectorAll("button")) b.classList.toggle("on", b.dataset.trend === state.trend);
  $("periodlabel").textContent = v.period.label;
  $("next").disabled = !v.period.next;
  renderStats();
  renderAttention();
  renderFilters();
  renderList();
  renderMatrix("botmatrix", "Bot", v.bot_matrix, "bot", true);
  renderMatrix("projmatrix", "專案", v.project_matrix, "project", false);
  const sub = `目前未結案 · ${v.period.is_current ? "本期" : v.period.label}完成／取消`;
  $("botmatrixsub").textContent = sub;
  $("projmatrixsub").textContent = sub;
  renderTrend();
}

function renderSyncLine(syncing) {
  const s = state.view?.sync;
  const el = $("syncline");
  if (!s) return;
  el.textContent = (s.last_ok_at ? `最後同步 ${fmtDateTime(s.last_ok_at)}` : "等待首次同步") + (syncing ? " · 同步中…" : "");
  el.title = "時間都是這台電腦的本機時間";
  el.classList.toggle("stale", !!s.last_error);
  const banner = $("banner");
  if (s.last_error) {
    banner.className = "banner error";
    banner.textContent = `最近一次同步失敗（${fmtDateTime(s.last_attempt_at)}）：${s.last_error}。` +
      (s.last_ok_at ? `頁面顯示的是 ${fmtDateTime(s.last_ok_at)} 最後一次成功同步的資料，可能已過期。` : "還沒有成功同步過的資料。");
    banner.hidden = false;
  } else if (s.never_synced) {
    banner.className = "banner info";
    banner.textContent = "等待首次同步。";
    banner.hidden = false;
  } else banner.hidden = true;
}

function metric(label, n, c, action) {
  return `<button data-act="${action}" aria-label="${label} ${n} 件"><i class="dot" style="--c:${c}"></i><span>${label}</span><b>${n}</b></button>`;
}

function renderStats() {
  const c = state.view.counts, p = state.view.period;
  $("opentitle").textContent = `目前未結案　${c.open_total} 件` + (c.unknown_open ? `（含狀態未知 ${c.unknown_open} 件）` : "");
  $("openmetrics").innerHTML = OPEN.map((s) => metric(STATUS[s].label, c[s], STATUS[s].c, `status:${s}`)).join("");
  $("periodtitle").textContent = `${p.label} 異動`;
  $("periodmetrics").innerHTML =
    metric("新增", c.created, "var(--blue)", "cond:created") +
    metric("已完成", c.done, STATUS.done.c, "cond:closed:done") +
    metric("已取消", c.canceled, STATUS.canceled.c, "cond:closed:canceled");
}

function renderAttention() {
  const a = state.view.attention;
  const n = a.needs_you, s = a.stalled, u = a.undelivered;
  const longest = (ms, extra) => (ms == null ? (extra ? "<small>等待時間未知</small>" : "") : `<small>最久 ${fmtDur(ms)}</small>`);
  $("attention").innerHTML = `<b>需要注意</b>` +
    `<button data-act="cond:needs_you">待你處理 <strong>${n.count} 件</strong> ${n.count ? longest(n.max_wait, n.unknown_waits) : ""}${n.unknown_waits && n.max_wait != null ? `<small>（${n.unknown_waits} 件等待時間未知）</small>` : ""}</button>` +
    `<button data-act="cond:stalled">逾 ${s.days * 24} 小時無活動 <strong>${s.count} 件</strong> ${s.count ? longest(s.max_age) : ""}</button>` +
    `<button data-act="toggle:undelivered">訊息未送達 <strong>${u.count} 則</strong> ${u.count ? longest(u.max_age) : ""}</button>`;
  const box = $("undelivered");
  box.innerHTML = u.count
    ? `<table><thead><tr><th>寄件 Bot</th><th>類型</th><th>傳送時間</th><th>送達狀態</th></tr></thead><tbody>` +
      u.rows.map((r) => `<tr><td>${r.bot === "未知" ? '<span class="unknown">未知</span>' : botTag(r.bot)}</td><td>${esc(r.type || "未知")}</td><td>${fmtDateTime(r.created_at)}</td><td>未送達（排隊中或送達失敗：<span class="unknown">未知</span>）</td></tr>`).join("") +
      `</tbody></table><small>以則計，不算入項目數。只列最近一次同步時 Orca 仍保留的訊息。</small>`
    : `<small>最近一次同步時沒有未送達的訊息。</small>`;
}

function renderFilters() {
  const v = state.view;
  const opt = (val, label, cur) => `<option value="${esc(val)}"${val === cur ? " selected" : ""}>${esc(label)}</option>`;
  $("fbot").innerHTML = opt("", "全部 Bot", state.bot) + v.bots.map((b) => opt(b, b, state.bot)).join("");
  const projects = [...new Set(v.items.flatMap((r) => r.projects))].sort((a, b) => (a === "未分類") - (b === "未分類") || a.localeCompare(b));
  $("fproject").innerHTML = opt("", "全部專案", state.project) + projects.map((p) => opt(p, p, state.project)).join("");
  $("fstatus").innerHTML = opt("open", "未結案", state.status) + opt("all", "全部狀態", state.status) +
    [...OPEN, ...CLOSED].map((s) => opt(s, STATUS[s].label, state.status)).join("");
  $("fbot").classList.toggle("active", !!state.bot);
  $("fproject").classList.toggle("active", !!state.project);
  $("fstatus").classList.toggle("active", state.status !== "open");
  const chip = $("condchip");
  if (state.cond) {
    chip.innerHTML = `${esc(condLabel(state.cond))}<button aria-label="移除條件" id="condx">×</button>`;
    chip.hidden = false;
  } else chip.hidden = true;
}

function condLabel(c) {
  const p = state.view.period.label;
  if (c.type === "created") return `${p} 新增`;
  if (c.type === "closed") return `${p} ${STATUS[c.status].label}`;
  if (c.type === "needs_you") return "待你處理（等待最久在前）";
  if (c.type === "stalled") return `逾 ${state.view.attention.stalled.days * 24} 小時無活動`;
  return "";
}

function filtered() {
  return state.view.items.filter((r) => {
    if (state.bot && r.bot !== state.bot) return false;
    if (state.project && !r.projects.includes(state.project)) return false;
    if (state.status === "open" && !r.open) return false;
    if (state.status !== "open" && state.status !== "all" && r.status !== state.status) return false;
    const c = state.cond;
    if (c?.type === "created" && !r.created_in_period) return false;
    if (c?.type === "closed" && !(r.closed_in_period && r.status === c.status)) return false;
    if (c?.type === "needs_you" && !(r.open && r.status === "needs_you")) return false;
    if (c?.type === "stalled" && !r.stalled) return false;
    return true;
  });
}

function sortRows(rows) {
  const { key, dir } = state.sort;
  const val = (r) => (key === "status" ? [...OPEN, ...CLOSED, "unknown"].indexOf(r.status) : r[key]);
  return rows.sort((a, b) => {
    const x = val(a), y = val(b);
    if (x == null && y != null) return 1; // unknown values last
    if (y == null && x != null) return -1;
    if (x < y) return -dir;
    if (x > y) return dir;
    return (a.created_at ?? 0) - (b.created_at ?? 0);
  });
}

function renderList() {
  const now = state.view.now;
  const rows = sortRows(filtered());
  const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  state.page = Math.min(state.page, pages - 1);
  const slice = rows.slice(state.page * PAGE_SIZE, (state.page + 1) * PAGE_SIZE);
  $("listcount").textContent = `${rows.length} 件`;
  for (const th of document.querySelectorAll("th[data-sort]")) {
    const on = th.dataset.sort === state.sort.key;
    th.textContent = th.textContent.replace(/ [↑↓]$/, "") + (on ? (state.sort.dir > 0 ? " ↑" : " ↓") : "");
    th.setAttribute("aria-sort", on ? (state.sort.dir > 0 ? "ascending" : "descending") : "none");
  }
  $("rows").innerHTML = slice.length ? slice.map((r) => {
    const dur = r.open ? (r.status_since == null ? '<span class="unknown">未知</span>' : fmtDur(now - r.status_since))
      : (r.closed_at == null ? '<span class="unknown">結案時間未知</span>' : `結案 ${fmtDate(r.closed_at)}`);
    let pr = "—";
    if (r.prs.length === 1) pr = `<a href="${esc(r.prs[0].url)}" target="_blank" rel="noopener noreferrer">查看 ↗</a>`;
    else if (r.prs.length > 1) pr = `<details class="prs"><summary>${r.prs.length} 個 PR ▾</summary><div>${r.prs.map((p) => `<a href="${esc(p.url)}" target="_blank" rel="noopener noreferrer">#${esc(p.ref.split("#")[1])} ↗</a>`).join("")}</div></details>`;
    return `<tr data-item="${r.number}"><td title="${esc(r.title)}"><button class="itemlink" data-item="${r.number}"><span class="num">#${r.number}</span>${esc(r.title)}</button></td><td>${r.bot === "未知" ? '<span class="unknown">未知</span>' : botTag(r.bot)}</td><td>${esc(r.project)}</td><td>${pill(r.status)}</td>` +
      `<td>${fmtDate(r.created_at)}</td><td>${fmtDateTime(r.last_activity_at)}</td><td>${dur}</td><td>${pr}</td></tr>`;
  }).join("") : `<tr><td colspan="8" class="empty">沒有符合條件的項目。<button class="linkbtn" data-act="clear">清除篩選</button></td></tr>`;
  const from = rows.length ? state.page * PAGE_SIZE + 1 : 0, to = Math.min(rows.length, (state.page + 1) * PAGE_SIZE);
  let nav = `<button data-page="${state.page - 1}" ${state.page === 0 ? "disabled" : ""} aria-label="上一頁">‹</button>`;
  for (let i = 0; i < pages; i++) {
    if (pages > 9 && i > 1 && i < pages - 2 && Math.abs(i - state.page) > 2) { if (i === 2 || i === pages - 3) nav += "…"; continue; }
    nav += `<button data-page="${i}" class="${i === state.page ? "on" : ""}">${i + 1}</button>`;
  }
  nav += `<button data-page="${state.page + 1}" ${state.page >= pages - 1 ? "disabled" : ""} aria-label="下一頁">›</button>`;
  $("pages").innerHTML = `顯示 ${from}–${to} 件，共 ${rows.length} 件<span class="push">${nav}</span>`;
}

function renderMatrix(id, head, data, key, keepAll) {
  const cols = [...OPEN, ...CLOSED];
  const max = {};
  for (const s of cols) max[s] = Math.max(0, ...data.map((m) => m.cells[s]));
  let html = `<thead><tr><th>${head}</th>${cols.map((s) => `<th>${STATUS[s].label}</th>`).join("")}</tr></thead><tbody>`;
  if (!data.length) html += `<tr><td colspan="7" class="empty">${keepAll ? "等待首次同步" : "目前與本期沒有項目"}</td></tr>`;
  const LIMIT = 8;
  let shown = data;
  if (!keepAll && data.length > LIMIT && !state.projAll) {
    shown = data.slice(0, LIMIT);
    const other = data.find((m) => m.name === "未分類");
    if (other && !shown.includes(other)) shown.push(other); // keep 未分類 visible
  }
  for (const m of shown) {
    html += `<tr><td>${key === "bot" ? botTag(m.name) : esc(m.name)}</td>`;
    for (const s of cols) {
      const n = m.cells[s];
      const cls = n === 0 ? "zero" : (n === max[s] && n >= 2 ? "heat" : "");
      html += `<td class="${cls}"><button data-act="cell:${key}:${s}" data-name="${esc(m.name)}" aria-label="${esc(m.name)} ${STATUS[s].label} ${n} 件">${n}</button></td>`;
    }
    html += "</tr>";
  }
  if (!keepAll && data.length > LIMIT) {
    html += `<tr><td colspan="7"><button class="linkbtn" data-act="toggle:projects">${state.projAll ? "收合" : `顯示全部 ${data.length} 個專案`}</button></td></tr>`;
  }
  $(id).innerHTML = html + "</tbody>";
}

function renderTrend() {
  const v = state.view, buckets = v.trend.buckets, bots = v.bots;
  const total = (o) => Object.values(o).reduce((a, b) => a + b, 0);
  const maxV = Math.max(1, ...buckets.map((b) => Math.max(total(b.opened), total(b.closed))));
  const step = maxV <= 4 ? 1 : Math.ceil(maxV / 4);
  const top = Math.ceil(maxV / step) * step;
  const W = 550, H = 150, x0 = 26, y0 = 120, plotH = 104;
  const bw = (W - x0 - 6) / buckets.length;
  const barW = Math.min(12, bw * 0.34);
  const y = (n) => y0 - (n / top) * plotH;
  let svg = `<svg viewBox="0 0 ${W} ${H}" font-size="10" fill="currentColor" role="img" aria-label="新增與結案趨勢">`;
  for (let t = 0; t <= top; t += step) svg += `<path stroke="currentColor" opacity=".2" d="M${x0} ${y(t)}H${W - 6}"/><text x="4" y="${y(t) + 3}">${t}</text>`;
  const labelEvery = Math.ceil(buckets.length / 16);
  buckets.forEach((b, i) => {
    const bx = x0 + i * bw;
    const cx = bx + bw / 2;
    if (i % labelEvery === 0) svg += `<text text-anchor="middle" x="${cx}" y="${y0 + 16}">${esc(b.label)}</text>`;
    if (b.future) return; // future periods are not drawn
    if (!b.covered) { svg += `<rect x="${bx + 2}" y="${y0 - plotH}" width="${bw - 4}" height="${plotH}" fill="currentColor" opacity=".08"><title>${esc(b.label)}：無資料</title></rect>`; return; }
    const tip = `${b.label}　新增 ${total(b.opened)}　結案 ${total(b.closed)}` +
      bots.filter((n) => b.opened[n] || b.closed[n]).map((n) => `\n${n}：新增 ${b.opened[n] || 0}、結案 ${b.closed[n] || 0}`).join("");
    svg += `<g class="b" tabindex="0" data-tip="${esc(tip)}"><rect class="hit" x="${bx}" y="${y0 - plotH}" width="${bw}" height="${plotH}" fill="transparent"/>`;
    for (const [side, data] of [[-1, b.opened], [1, b.closed]]) {
      let acc = 0;
      const rx = side < 0 ? cx - barW - 1 : cx + 1;
      for (const n of bots) {
        const c = data[n] || 0;
        if (!c) continue;
        svg += `<rect x="${rx}" y="${y(acc + c)}" width="${barW}" height="${Math.max(0.5, y(acc) - y(acc + c) - 0.7)}" rx="1" fill="${botColor(n)}"${side > 0 ? ' fill-opacity=".62"' : ""}/>`;
        acc += c;
      }
    }
    svg += "</g>";
  });
  $("chart").innerHTML = svg + "</svg>";
  const range = buckets.length ? `${buckets[0].label} – ${buckets[buckets.length - 1].label}` : "";
  const unit = state.trend === "weeks8" ? "每週" : state.trend === "months6" ? "每月" : "每日";
  $("trendsub").textContent = `${unit}（${range}）　左柱新增 · 右柱結案（含取消，顏色較淡）` + (state.trend === "period" && state.kind === "day" ? "　單日檢視顯示截至該日的近 7 天" : "");
  $("legend").innerHTML = bots.map(botTag).join("");
  $("trendtable").innerHTML = `<table><thead><tr><th>期間</th><th>新增</th><th>結案</th>${bots.map((n) => `<th>${esc(n)} 新增／結案</th>`).join("")}</tr></thead><tbody>` +
    buckets.filter((b) => !b.future).map((b) => b.covered
      ? `<tr><td>${esc(b.label)}</td><td>${total(b.opened)}</td><td>${total(b.closed)}</td>${bots.map((n) => `<td>${b.opened[n] || 0}／${b.closed[n] || 0}</td>`).join("")}</tr>`
      : `<tr><td>${esc(b.label)}</td><td colspan="${bots.length + 2}" class="unknown">無資料</td></tr>`).join("") + "</tbody></table>";
}

// ---------------------------------------------------------------- actions
function resetFilters() { state.bot = ""; state.project = ""; state.status = "open"; state.cond = null; state.page = 0; state.sort = { key: "last_activity_at", dir: 1 }; }

function act(a, el) {
  const [type, x, y] = a.split(":");
  if (type === "toggle" && x === "projects") { state.projAll = !state.projAll; renderMatrix("projmatrix", "專案", state.view.project_matrix, "project", false); return; }
  if (type === "toggle") { $("undelivered").hidden = !$("undelivered").hidden; return; }
  if (type === "clear") { resetFilters(); render(); return; }
  resetFilters();
  if (type === "status") state.status = x;
  if (type === "cond") {
    state.status = "all";
    if (x === "closed") state.cond = { type: "closed", status: y };
    else state.cond = { type: x };
    if (x === "needs_you") state.sort = { key: "status_since", dir: 1 };
  }
  if (type === "cell") {
    state[x] = el.dataset.name;
    if (CLOSED.includes(y)) { state.status = "all"; state.cond = { type: "closed", status: y }; } else state.status = y;
  }
  render();
  $("list").scrollIntoView({ behavior: "smooth", block: "start" });
  $("fbot").focus({ preventScroll: true });
}

document.addEventListener("click", (e) => {
  const actEl = e.target.closest("[data-act]");
  if (actEl) return act(actEl.dataset.act, actEl);
  if (e.target.id === "condx") { state.cond = null; state.page = 0; return render(); }
  const th = e.target.closest("th[data-sort]");
  if (th) {
    const k = th.dataset.sort;
    state.sort = state.sort.key === k ? { key: k, dir: -state.sort.dir } : { key: k, dir: 1 };
    state.page = 0; return renderList();
  }
  const pg = e.target.closest("[data-page]");
  if (pg && !pg.disabled) { state.page = +pg.dataset.page; return renderList(); }
  const row = e.target.closest("tr[data-item]");
  if (row && !e.target.closest("a, details")) return openItem(+row.dataset.item);
  const kb = e.target.closest("#periodkind button");
  if (kb) { state.kind = kb.dataset.kind; return loadView(); }
  const tb = e.target.closest("#trendmode button");
  if (tb) { state.trend = tb.dataset.trend; return loadView(); }
});
$("prev").onclick = () => { state.anchor = state.view.period.prev; loadView(); };
$("next").onclick = () => { if (state.view.period.next) { state.anchor = state.view.period.next; loadView(); } };
$("today").onclick = () => { state.anchor = null; loadView(); };
$("clear").onclick = () => { resetFilters(); render(); };
for (const [id, key] of [["fbot", "bot"], ["fproject", "project"], ["fstatus", "status"]]) {
  $(id).onchange = (e) => { state[key] = e.target.value; state.page = 0; render(); };
}

// chart tooltip (mouse hover and keyboard focus)
const tip = document.createElement("div");
tip.className = "tip"; tip.hidden = true; document.body.appendChild(tip);
function showTip(g, x, yy) { tip.innerText = g.dataset.tip; tip.hidden = false; tip.style.left = `${Math.min(x + 12, innerWidth - tip.offsetWidth - 8)}px`; tip.style.top = `${yy + 12}px`; }
document.addEventListener("mousemove", (e) => { const g = e.target.closest?.("g.b"); if (g) showTip(g, e.clientX, e.clientY); else if (document.activeElement?.matches?.("g.b") !== true) tip.hidden = true; });
document.addEventListener("focusin", (e) => { if (e.target.matches?.("g.b")) { const r = e.target.getBoundingClientRect(); showTip(e.target, r.left, r.top); } });
document.addEventListener("focusout", () => { tip.hidden = true; });

// ---------------------------------------------------------------- item detail
// Item text is untrusted: everything below is built with DOM nodes and
// textContent; the only HTML strings are the escaped botTag()/pill() helpers.
// Item text goes through renderMarkdown() (static/markdown.js), which also
// builds DOM nodes only; richText() is the plain-text fallback.
const GONE = "Orca 已不保留";
const SAFE_URL = /^https?:\/\/[^\s<>"']+$/i;
const URL_IN_TEXT = /https?:\/\/[^\s<>"'（）「」，。]+/gi;
const dialog = $("item");
let lastFocus = null;

function node(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

// Only http(s) URLs become links; anything else stays plain text.
function extLink(url, label) {
  if (!url || !SAFE_URL.test(url)) return node("span", null, label);
  const a = node("a", null, label);
  a.href = url; a.target = "_blank"; a.rel = "noopener noreferrer";
  return a;
}

// Plain text (no Markdown, no HTML) with bare http(s) URLs made clickable.
function plainText(text) {
  const box = node("div", "text");
  let last = 0;
  for (const m of text.matchAll(URL_IN_TEXT)) {
    box.append(text.slice(last, m.index), extLink(m[0], m[0]));
    last = m.index + m[0].length;
  }
  box.append(text.slice(last));
  return box;
}

function richText(text) {
  try { return renderMarkdown(text); } catch (e) { return plainText(text); }
}

const missing = (label) => node("div", "unknown", label);
const textOr = (t, synced) => (t == null ? missing(synced ? GONE : "尚未同步內容") : t === "" ? missing("（未填寫）") : richText(t));
const statusLabel = (s) => (STATUS[s] || STATUS.unknown).label;

function section(title, ...children) {
  const sec = node("section");
  sec.append(node("h3", null, title), ...children);
  return sec;
}

function renderItemBody(c) {
  const body = $("itembody");
  body.replaceChildren();
  const synced = !!c.content_synced;
  if (!synced) body.append(node("div", "banner info", "這個項目的內容還沒同步，下次同步完成後會顯示。"));
  body.append(section("說明", textOr(c.description, synced)), section("完成條件", textOr(c.done_means, synced)));

  let links;
  if (c.links == null) links = missing(synced ? GONE : "尚未同步內容");
  else if (!c.links.length) links = missing("無");
  else {
    links = node("ul", "links");
    for (const l of c.links) {
      const li = node("li");
      li.append(node("span", "kind", l.kind === "pr" ? "PR" : l.kind || "連結"), extLink(l.url, l.label));
      if (l.state) li.append(node("small", null, l.state));
      links.append(li);
    }
  }
  body.append(section("連結", links));

  const evs = c.events || [];
  const partial = evs.length && evs[0].kind !== "made";
  const hist = evs.filter((e) => e.kind === "made" || e.kind === "status");
  const tl = node("ol", "timeline");
  if (partial) tl.append(node("li", "unknown", `較早的事件${GONE}`));
  for (const e of hist) {
    const li = node("li");
    const what = e.kind === "made" ? `建立（${statusLabel(e.to_status)}）` : `${statusLabel(e.from_status)} → ${statusLabel(e.to_status)}`;
    li.append(node("time", null, fmtDateTime(e.at)), node("b", null, what), node("small", null, e.author || "未知"));
    if (e.text) li.append(richText(e.text));
    tl.append(li);
  }
  body.append(section("狀態歷史", hist.length || partial ? tl : missing(synced ? GONE : "尚未同步內容")));

  const comments = evs.filter((e) => e.kind === "commented");
  const cl = node("ol", "comments");
  for (const e of comments) {
    const li = node("li");
    const head = node("div", "who");
    head.append(node("b", null, e.author || "未知"), node("time", null, fmtDateTime(e.at)));
    li.append(head, e.text == null ? missing(GONE) : richText(e.text));
    cl.append(li);
  }
  body.append(section(`留言（${comments.length}）`, comments.length ? cl : missing(partial ? `沒有留言，或${GONE}` : "沒有留言")));
}

async function openItem(n) {
  const r = state.view?.items.find((x) => x.number === n);
  if (!r) return;
  if (!dialog.open) { lastFocus = document.activeElement; dialog.showModal(); }
  history.replaceState(null, "", `#item-${n}`);
  $("itemnum").textContent = `#${n}`;
  $("itemtitle").textContent = r.title;
  const closed = r.closed_at == null ? (r.open ? "—" : "未知") : fmtDateTime(r.closed_at);
  $("itemmeta").innerHTML = (r.bot === "未知" ? '<span class="unknown">未知</span>' : botTag(r.bot)) + pill(r.status) +
    `<span>專案：${esc(r.project)}</span><span>建立：${fmtDateTime(r.created_at)}</span><span>結案：${closed}</span>`;
  $("itembody").replaceChildren(node("div", "unknown", "載入中…"));
  $("itemclose").focus();
  try {
    const res = await fetch(`/api/item/${n}`);
    if (!res.ok) throw new Error(res.status);
    const c = await res.json();
    if (dialog.open && $("itemnum").textContent === `#${n}`) renderItemBody(c);
  } catch (e) {
    $("itembody").replaceChildren(node("div", "banner error", "無法載入項目內容。"));
  }
}

$("itemclose").onclick = () => dialog.close();
dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); }); // backdrop
dialog.addEventListener("close", () => {
  if (location.hash.startsWith("#item-")) history.replaceState(null, "", location.pathname + location.search);
  if (lastFocus?.isConnected) lastFocus.focus();
  else focusWallKey(lastFocus?.dataset.fk); // the wall or board was redrawn meanwhile
});
function openFromHash() {
  const m = /^#item-(\d+)$/.exec(location.hash);
  if (m && state.view) openItem(+m[1]);
}
window.addEventListener("hashchange", openFromHash);

applyTheme();
$("theme").onclick = switchTheme;
showPane();
loadView().then(() => { openFromHash(); syncNow(); });
setInterval(() => { if (!document.hidden) loadView(); }, 60000);
