"use strict";
// Renders /api/view. All filtering, sorting and paging of the list is local.

const STATUS = { // the colours are in tokens.css, as .st-<name>
  needs_you: { label: "待你處理", icon: "!" },
  waiting: { label: "等待中", icon: "Ⅱ" },
  in_progress: { label: "進行中", icon: "▶\uFE0E" },
  planned: { label: "已規劃", icon: "◇" },
  done: { label: "已完成", icon: "✓" },
  canceled: { label: "已取消", icon: "×" },
  closed: { label: "結案", icon: "✓" }, // done or canceled
  unknown: { label: "未知", icon: "?" },
};
const PRIORITY = ["needs_you", "waiting", "in_progress", "planned"]; // what needs the owner first
const CLOSED = ["done", "canceled"];
const MATRIX = [...PRIORITY, ...CLOSED];
const PAGE_SIZE = 10;

const state = {
  kind: "month", anchor: null, trend: "months6", view: null,
  bot: "", project: "", status: "open", cond: null,
  sort: { key: "last_activity_at", dir: 1 }, page: 0, projAll: false,
  tab: tabFromPath(), wall: null, wallBot: "", wallClosed: "7",
  boardProject: projectFromUrl(), board: null,
  unread: false, // the last load failed, so the page shows an older answer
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
const isClosed = (item) => CLOSED.includes(item.status);
const sinceText = (item) => (item.since == null ? "時間未知" : `${isClosed(item) ? "結案" : `${STATUS[item.status].label}，從`} ${fmtDateTime(item.since)}`);

// ---------------------------------------------------------------- shared pieces
const botTag = (b, size = 20) => `<span class="bot">${face(b, size)}${b === NO_BOT ? `<span class="unknown">${NO_BOT}</span>` : esc(b)}</span>`;
const pill = (s) => { const st = STATUS[s] || STATUS.unknown; return `<span class="pill st-${STATUS[s] ? s : "unknown"}"><i aria-hidden="true">${st.icon}</i>${st.label}</span>`; };
const prLink = (p) => `<a href="${esc(p.url)}" target="_blank" rel="noopener noreferrer" title="${esc(p.ref)}">PR #${esc(p.ref.split("#")[1])} ↗</a>`;

// The title of a card is the button. Its ::after covers the card, so a click anywhere
// opens the item, while links stay outside the button and work on their own.
const openButton = (number, fk, text, tip) =>
  `<button class="open" data-item="${number}" data-fk="${esc(fk)}" title="${esc(tip)}">${esc(text)}</button>`;

// item needs number, bot, status and since. sub and by are HTML and already escaped.
function ticket(item, { fk, now, text, tip, sub = "", by = [], size = 28, decision = false }) {
  const age = item.since == null ? "時間未知" : fmtDur(now - item.since);
  return `<article class="ticket st-${item.status}${isClosed(item) ? " closed" : ""}${decision ? " decision" : ""}">` +
    `<span class="portrait">${face(item.bot, size)}${item.status === "needs_you" ? '<em aria-hidden="true">!</em>' : ""}</span>${item.status === "canceled" ? '<span class="state">已取消</span>' : ""}` +
    `<div class="desc">${openButton(item.number, fk, text, `${tip}\n${sinceText(item)}`)}` +
    `${sub ? `<span class="sub">${sub}</span>` : ""}<span class="by">${by.join(" · ")}</span></div>` +
    `<span class="clock${item.overdue ? " warn" : ""}">${item.overdue ? "⚠\uFE0E " : ""}${age}${decision ? ' <b aria-hidden="true">↗</b>' : ""}</span></article>`;
}

// One number per status, with the last seven days behind it.
function counters(numbers, week, action) {
  return [...PRIORITY, "closed"].map((s) => {
    const label = `近七日每天${s === "closed" ? "結案" : `進入「${STATUS[s].label}」`}的件數`;
    const inner = `${pill(s)}<strong>${numbers[s]}</strong>${spark(week.days, week.entered[s], label)}`;
    if (!action) return `<div class="counter st-${s}" title="${label}">${inner}</div>`;
    return `<button class="counter st-${s}" data-act="${action(s)}" data-fk="counter|${s}" title="${label}" aria-label="${esc(`${STATUS[s].label} ${numbers[s]} 件，篩選工作清單。${label}：${daysText(week.days, week.entered[s])}`)}">${inner}</button>`;
  }).join("");
}

// A message of the page itself. html is written here or already escaped.
const feedback = (n, html, kind = "", action = "") =>
  `<div class="feedback ${kind}" role="${kind === "error" ? "alert" : "status"}">${helperFace(n)}<span>${html}</span>${action}</div>`;

function setBanner(id, html, kind) {
  const el = $(id), next = html ? feedback({ error: 2, info: 1 }[kind] ?? 4, html, kind) : "";
  if (el.dataset.html === next) return; // do not announce the same thing every minute
  el.dataset.html = next;
  el.innerHTML = next;
}

// Options as [value, label]. Untouched when nothing changed, so an open menu stays open.
function fillSelect(id, options, value) {
  const el = $(id), key = JSON.stringify(options);
  if (el.dataset.key !== key) {
    el.dataset.key = key;
    el.innerHTML = options.map(([v, label]) => `<option value="${esc(v)}">${esc(label)}</option>`).join("");
  }
  el.value = value;
  const icon = el.previousElementSibling;
  if (/bot$/.test(id)) icon.innerHTML = value ? face(value, 20) : '<svg class="icon"><use href="#i-bot"/></svg>';
}

// Nothing has ever arrived: say so instead of showing zeros.
const firstSync = () => !!state.view && !state.view.sync.last_ok_at && !state.view.items.length;

// ---------------------------------------------------------------- data
// Every answer of the server comes through here. An error status, or nothing within 20
// seconds, is a failure. A database that cannot be read sends its own message.
async function getJson(url) {
  const res = await fetch(url, { signal: AbortSignal.timeout(20000) });
  const body = await res.json();
  if (!res.ok) throw new Error(res.status === 503 ? body.error : "");
  return body;
}

let viewRequests = 0;
async function loadView() {
  const mine = ++viewRequests;
  const q = new URLSearchParams({ period: state.kind, trend: state.trend });
  if (state.anchor) q.set("anchor", state.anchor);
  let view, message;
  try {
    [view] = await Promise.all([getJson(`/api/view?${q}`), state.tab === "wall" ? fetchWall() : state.tab === "board" ? fetchBoard() : null]);
  } catch (e) {
    message = e.name === "Error" && e.message;
  }
  if (mine !== viewRequests) return; // a newer choice is on its way; this answer is late
  // Without a week the pages are new and the service is not: it was not restarted.
  if (!view?.week) return loadFailed(message || "讀不到資料。服務可能沒在執行，或還是舊版，重新啟動服務後再重新整理。");
  state.view = view;
  if (view.period.is_current) state.anchor = null; // so that an open tab follows today
  state.zone = knownZone(state.view.zone);
  state.unread = false;
  assignFaces(state.view.bots);
  redraw(render);
  loadPictures(state.view.pictures).then((news) => {
    if (!news) return;
    redraw(render);
    if (dialog.open) $("itemface").innerHTML = face(itemBot, 36); // opened by its address, before the pictures
  });
}

// After an answer of the server something above may appear or go. What stands at the top of the
// window stays there, except at the very top of the page. The focus stays, or goes to the title
// when its element is gone.
function redraw(draw) {
  const focused = document.activeElement !== document.body, move = keepPlace();
  draw();
  move();
  if (focused && document.activeElement === document.body) $("pagetitle").focus({ preventScroll: true });
}

function keepPlace() {
  const top = (el) => el.getBoundingClientRect().top, cards = () => [...$("priority").querySelectorAll("[data-fk]")];
  const part = scrollY > 0 && [...$("overview").children].find((el) => el.id !== "priority" && el.getBoundingClientRect().bottom > 0);
  if (!part) return () => {};
  // The first card still on the screen, or else the part below the cards, which stays and is only filled anew.
  const marks = cards().filter((el) => top(el) >= 0).map((el) => [el.dataset.fk, top(el)]), before = top(part);
  return () => {
    const now = new Map(cards().map((el) => [el.dataset.fk, el])), mark = marks.find(([fk]) => now.has(fk));
    scrollBy(0, mark ? top(now.get(mark[0])) - mark[1] : top(part) - before);
  };
}

// What is on the page stays; it is older, not wrong.
function loadFailed(message) {
  state.unread = true;
  redraw(() => {
    if (state.tab !== "overview" && !state[state.tab]) $(state.tab).innerHTML = ""; // no longer 正在載入…
    if (state.view) renderSyncLine(false); else $("syncline").textContent = "";
    setBanner("banner", esc(message), "error");
    if (state.view && state.tab === "overview") keepFocus(renderPriority);
  });
}

async function syncNow() {
  try { await fetch("/api/sync", { method: "POST" }); } catch (e) { return; }
  renderSyncLine(true);
  const poll = async () => {
    let syncing = false;
    try { syncing = (await getJson("/api/status")).syncing; } catch (e) { /* loadView says what is wrong */ }
    if (syncing) setTimeout(poll, 3000); else loadView();
  };
  setTimeout(poll, 2000);
}

// ---------------------------------------------------------------- render
function render() {
  const v = state.view;
  renderSyncLine(v.sync.syncing);
  if (v.project_error) {
    setBanner("projectbanner", `專案對照檔 projects.ini 有問題：${esc(v.project_error)}。修好並存檔後重新整理頁面；在那之前總覽的項目都先歸「未分類」，專案牆和專案看板不顯示。`, "error");
  } else {
    setBanner("projectbanner", v.project_file_missing
      ? "專案目前依 PR 的 repo 名稱分組，沒有 PR 的歸「未分類」。要自訂名稱，把 projects.example.ini 複製成 projects.ini 再修改，存檔後重新整理頁面。" : "", "quiet");
  }
  if (state.tab === "wall") return renderWall();
  if (state.tab === "board") return renderBoard();
  $("overview").hidden = firstSync();
  $("periodkind").value = state.kind;
  $("trendmode").value = state.trend;
  $("periodlabel").textContent = v.period.label;
  $("next").disabled = !v.period.next;
  keepFocus(() => {
    renderPriority();
    renderCounts();
    renderActivity();
    renderNotices();
    renderMatrix("projmatrix", v.project_matrix, "project");
    renderMatrix("botmatrix", v.bot_matrix, "bot");
    renderTrend();
    renderFilters();
    renderList();
  });
}

function renderSyncLine(syncing) {
  const s = state.view?.sync;
  const el = $("syncline");
  if (!s) return;
  el.textContent = (s.last_ok_at ? `最後同步 ${fmtDateTime(s.last_ok_at)}` : "等待首次同步") + (syncing ? " · 同步中…" : "");
  el.title = "時間都是這台電腦的本機時間";
  el.classList.toggle("stale", !!s.last_error);
  if (s.last_error) {
    setBanner("banner", `最近一次同步失敗（${fmtDateTime(s.last_attempt_at)}）：${esc(s.last_error)}。` +
      (s.last_ok_at ? `仍顯示 ${fmtDateTime(s.last_ok_at)} 最後一次成功同步的資料，可能已過期。` : "還沒有成功同步過的資料。"), "error");
  } else setBanner("banner", firstSync() ? "首次同步完成後，工作會出現在這裡。" : "", "info");
}

// What needs the owner: the questions as they were asked, then the longest waits.
function renderPriority() {
  const v = state.view, items = new Map(v.items.map((r) => [r.number, r]));
  // Only a new answer about a good sync may speak of now.
  const none = !v.sync.last_ok_at ? "還不知道有沒有" : v.sync.last_error || state.unread ? "最後一次同步時沒有" : "現在沒有";
  const group = (status, { sign, title, count, card, what }) => {
    const rows = v.priority[status], total = v.counts[status];
    if (!total) return `<p class="nothing">${none}${what}。</p>`;
    return `<article class="group ${status}"><h2><i class="sign st-${status}" aria-hidden="true">${sign}</i>${title}<small>${count(rows.length, total)}</small></h2>` +
      rows.map((p) => {
        const r = items.get(p.number);
        return ticket({ number: r.number, bot: r.bot, status, since: r.status_since, overdue: p.overdue }, {
          fk: `priority|${r.number}`, now: v.now, tip: `#${r.number} ${r.title}`, size: 36, decision: true, ...card(p, [esc(r.bot), esc(r.project)]),
        });
      }).join("") +
      (total > rows.length ? `<button class="btn" data-act="oldest:${status}" data-fk="all|${status}">查看全部 →</button>` : "") + "</article>";
  };
  $("priority").innerHTML = group("needs_you", {
    sign: "!", title: "等你決定", what: "等你決定的事",
    count: (shown, total) => (total > shown ? `前 ${shown} 件 · 共 ${total} 件` : `共 ${total} 件`),
    card: (p, by) => ({ text: p.question || p.title, by: p.questions > 1 ? [...by, `共 ${p.questions} 題`] : by }),
  }) + group("waiting", {
    sign: "Ⅱ", title: "等待最久", what: "等待中的工作",
    count: (shown, total) => (total > shown ? `前 ${shown} 件 · 等待中共 ${total} 件` : `等待中共 ${total} 件`),
    card: (p, by) => ({ text: p.title, by, sub: esc(p.note || noWaitingNote(p.note)) }),
  });
}

function renderCounts() {
  const c = state.view.counts, p = state.view.period;
  $("counters").innerHTML = counters({ ...c, closed: c.done + c.canceled }, state.view.week, (s) => (s === "closed" ? "cond:closed" : `oldest:${s}`));
  const link = (label, n, action) => (n ? `<button class="link" data-act="${action}" data-fk="${action}">${label} ${n}</button>` : `${label} 0`);
  $("periodline").innerHTML = `${p.is_current ? "本期" : esc(p.label)}　${link("新增", c.created, "cond:created")}　${link("已完成", c.done, "cond:closed:done")}　${link("已取消", c.canceled, "cond:closed:canceled")}` +
    `　·　未結案以最後同步為準${c.unknown_open ? `，另有 ${c.unknown_open} 件狀態無法辨識` : ""}`;
}

function renderActivity() {
  const { days, activity } = state.view.week, bots = state.view.bots;
  const totals = days.map((_, i) => (!bots.length || bots.some((b) => activity[b][i] == null) ? null : bots.reduce((n, b) => n + activity[b][i], 0)));
  $("actsub").textContent = `Bot 的狀態異動與留言 · ${days[0]} – ${days.at(-1)}`;
  $("heat").innerHTML = heatStrip(days, totals);
  $("roster").innerHTML = bots.map((b) => `<span role="img" aria-label="${esc(b)}" title="${esc(b)}">${face(b)}</span>`).join("");
  $("acttable").innerHTML = heatTable(days, bots, activity);
}

function renderNotices() {
  const { undelivered: u, stalled: s } = state.view.attention, hours = s.days * 24;
  $("noticeline").textContent = `訊息未送達 ${u.count} 則　·　逾 ${hours} 小時無活動 ${s.count} 件`;
  $("notices").innerHTML = (u.count
    ? `<ul>${u.rows.map((r) => `<li>${botTag(r.bot)} <small>${fmtDateTime(r.created_at)}　${esc(r.type || "類型未知")}</small></li>`).join("")}</ul>` +
      "<small>以則計，不算入項目數。只列最近一次同步時 Orca 仍保留的訊息；是排隊中還是送達失敗，資料裡分不出來。</small>"
    : "<small>最近一次同步時沒有未送達的訊息。</small>") +
    (s.count ? `<p><button class="btn" data-act="cond:stalled" data-fk="cond:stalled">在清單看這 ${s.count} 件 →</button> <small>最久 ${fmtDur(s.max_age)}沒有活動</small></p>` : "");
}

function renderFilters() {
  const v = state.view, plain = (names) => names.map((n) => [n, n]);
  const projects = [...new Set(v.items.flatMap((r) => r.projects))].sort((a, b) => (a === "未分類") - (b === "未分類") || a.localeCompare(b));
  if (!projects.includes(state.project)) state.project = ""; // renamed or removed in projects.ini
  fillSelect("fbot", [["", "全部 Bot"], ...plain(v.bots)], state.bot);
  fillSelect("fproject", [["", "全部專案"], ...plain(projects)], state.project);
  fillSelect("fstatus", [["open", "未結案"], ["all", "全部狀態"], ...MATRIX.map((s) => [s, STATUS[s].label])], state.status);
  const chip = $("condchip");
  chip.hidden = !state.cond;
  if (state.cond) chip.innerHTML = `${esc(condLabel(state.cond))}<button class="link" data-act="uncond" data-fk="uncond" aria-label="移除條件">×</button>`;
}

function condLabel(c) {
  const p = state.view.period.label;
  if (c.type === "created") return `${p} 新增`;
  if (c.type === "closed") return `${p} ${STATUS[c.status || "closed"].label}`;
  return `逾 ${state.view.attention.stalled.days * 24} 小時無活動`;
}

function filtered() {
  return state.view.items.filter((r) => {
    if (state.bot && r.bot !== state.bot) return false;
    if (state.project && !r.projects.includes(state.project)) return false;
    if (state.status === "open" && !r.open) return false;
    if (state.status !== "open" && state.status !== "all" && r.status !== state.status) return false;
    const c = state.cond;
    if (c?.type === "created" && !r.created_in_period) return false;
    if (c?.type === "closed" && !(r.closed_in_period && (!c.status || r.status === c.status))) return false;
    if (c?.type === "stalled" && !r.stalled) return false;
    return true;
  });
}

function sortRows(rows) {
  const { key, dir } = state.sort;
  const val = (r) => (key === "status" ? [...MATRIX, "unknown"].indexOf(r.status) : r[key]);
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
  $("listcount").textContent = rows.length;
  for (const b of document.querySelectorAll("[data-sort]")) {
    const on = b.dataset.sort === state.sort.key, up = state.sort.dir > 0;
    b.querySelector("i").textContent = on ? (up ? "↑" : "↓") : "";
    b.closest("th").setAttribute("aria-sort", on ? (up ? "ascending" : "descending") : "none");
  }
  $("listtable").hidden = !slice.length;
  $("listempty").innerHTML = slice.length ? "" : feedback(6, "沒有符合篩選的工作", "", '<button class="btn" data-act="clear" data-fk="list|clear">清除篩選</button>');
  $("rows").innerHTML = slice.map((r) => {
    const dur = r.open ? (r.status_since == null ? "未知" : fmtDur(now - r.status_since))
      : (r.closed_at == null ? "結案時間未知" : `結案 ${fmtDate(r.closed_at)}`);
    const fk = `list|${r.number}`;
    return `<tr><td>${pill(r.status)}</td><td class="title">${openButton(r.number, fk, r.title, `#${r.number} ${r.title}`)}</td><td>${botTag(r.bot)}</td><td class="project">${esc(r.project)}</td>` +
      `<td data-label="建立">${fmtDate(r.created_at)}</td><td data-label="最後活動">${fmtDateTime(r.last_activity_at)}</td><td>${dur}</td><td class="prs">${r.prs.map(prLink).join(" ") || '<span class="none">—</span>'}</td></tr>`;
  }).join("");
  const from = rows.length ? state.page * PAGE_SIZE + 1 : 0, to = Math.min(rows.length, (state.page + 1) * PAGE_SIZE);
  const page = (n, label, off) => `<button class="btn" data-page="${n}" data-fk="page|${label}"${off ? " disabled" : ""}>${label}</button>`;
  $("pages").innerHTML = `${page(state.page - 1, "上一頁", state.page === 0)}${page(state.page + 1, "下一頁", state.page >= pages - 1)}` +
    `<small>${from}–${to}，共 ${rows.length} 件 · 第 ${state.page + 1}／${pages} 頁</small>`;
}

function renderMatrix(id, data, key) {
  const v = state.view, LIMIT = 8;
  let shown = data;
  if (key === "project" && data.length > LIMIT && !state.projAll) {
    shown = data.slice(0, LIMIT);
    const other = data.find((m) => m.name === "未分類");
    if (other && !shown.includes(other)) shown.push(other); // keep 未分類 visible
  }
  const cell = (m, s) => {
    const n = m.cells[s];
    if (!n) return '<td><span class="none">—</span></td>';
    return `<td><button class="link" data-act="cell:${key}:${s}" data-name="${esc(m.name)}" data-fk="${esc(`cell|${key}|${s}|${m.name}`)}" aria-label="${esc(m.name)} ${STATUS[s].label} ${n} 件，篩選工作清單">${n}</button></td>`;
  };
  $(id).innerHTML = `<caption>已完成和已取消只算${v.period.is_current ? "本期" : ` ${esc(v.period.label)}`}</caption>` +
    `<thead><tr><th scope="col">名稱</th>${MATRIX.map((s) => `<th scope="col">${STATUS[s].label}</th>`).join("")}</tr></thead><tbody>` +
    shown.map((m) => `<tr><th scope="row">${key === "bot" ? botTag(m.name) : esc(m.name)}</th>${MATRIX.map((s) => cell(m, s)).join("")}</tr>`).join("") +
    (data.length ? "" : `<tr><td colspan="7">目前與本期沒有項目</td></tr>`) + "</tbody>";
  if (key === "project") {
    $("projmore").innerHTML = data.length > LIMIT ? `<button class="more" data-act="projects" data-fk="projects" aria-expanded="${state.projAll}">${state.projAll ? "收合" : `顯示全部 ${data.length} 個專案`}</button>` : "";
  }
}

function renderTrend() {
  const { trend, bots } = state.view;
  const total = (o) => Object.values(o).reduce((a, b) => a + b, 0);
  const label = (b) => (state.trend === "months6" ? `${b.label.split("/")[1]} 月` : b.label);
  const buckets = trend.buckets.map((b) => ({ ...b, label: label(b), created: b.covered ? total(b.opened) : null, done: b.covered ? total(b.closed) : null }));
  const range = { months6: "近 6 個月", weeks8: "近 8 週（週一起）", period: state.kind === "day" ? "近 7 天" : `${buckets[0].label} – ${buckets.at(-1).label}` }[state.trend];
  $("trendsub").textContent = `${range} · 左柱新增，右柱結案（含取消）`;
  $("chart").innerHTML = trendBars(buckets);
  const past = buckets.filter((b) => !b.future);
  $("trendtable").innerHTML = `<table class="matrix"><thead><tr><th scope="col">期間</th><th scope="col">新增</th><th scope="col">結案</th>${bots.map((n) => `<th scope="col">${esc(n)}</th>`).join("")}</tr></thead><tbody>` +
    past.map((b) => `<tr><th scope="row">${esc(b.label)}</th>` + (b.covered
      ? `<td>${b.created}</td><td>${b.done}</td>${bots.map((n) => `<td>${b.opened[n] || 0}／${b.closed[n] || 0}</td>`).join("")}</tr>`
      : `<td colspan="${bots.length + 2}">無資料</td></tr>`)).join("") + "</tbody></table><small>Bot 欄是「新增／結案」。</small>";
}

// ---------------------------------------------------------------- actions
function resetFilters() { Object.assign(state, { bot: "", project: "", status: "open", cond: null, page: 0, sort: { key: "last_activity_at", dir: 1 } }); }

function act(a, el) {
  const [type, x, y] = a.split(":");
  if (type === "projects") { state.projAll = !state.projAll; return render(); }
  if (type === "uncond") { state.cond = null; state.page = 0; render(); return $("fbot").focus({ preventScroll: true }); }
  resetFilters();
  if (type === "clear") { render(); return $("fbot").focus({ preventScroll: true }); }
  if (type === "oldest") { state.status = x; state.sort = { key: "status_since", dir: 1 }; }
  if (type === "cond") { state.status = "all"; state.cond = { type: x, status: y }; }
  if (type === "cell") {
    state[x] = el.dataset.name;
    if (CLOSED.includes(y)) { state.status = "all"; state.cond = { type: "closed", status: y }; } else state.status = y;
  }
  render();
  $("list").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
  $("fbot").focus({ preventScroll: true });
}

document.addEventListener("click", (e) => {
  const item = e.target.closest("[data-item]");
  if (item) return openItem(+item.dataset.item);
  const actEl = e.target.closest("[data-act]");
  if (actEl) return act(actEl.dataset.act, actEl);
  const sort = e.target.closest("[data-sort]");
  if (sort) {
    const k = sort.dataset.sort;
    state.sort = state.sort.key === k ? { key: k, dir: -state.sort.dir } : { key: k, dir: 1 };
    state.page = 0; return renderList();
  }
  const pg = e.target.closest("[data-page]");
  if (pg) {
    state.page = +pg.dataset.page;
    keepFocus(renderList);
    if (document.activeElement === document.body) $("pages").querySelector("button:enabled")?.focus({ preventScroll: true });
  }
});
for (const id of ["prev", "next"]) {
  $(id).onclick = () => {
    const anchor = state.view?.period[id]; // nothing before the first load, and no next one after today
    if (anchor) { state.anchor = anchor; loadView(); }
  };
}
$("today").onclick = () => { state.anchor = null; loadView(); };
$("periodkind").onchange = (e) => {
  state.kind = e.target.value;
  state.trend = { day: "period", week: "weeks8", month: "months6" }[state.kind];
  loadView();
};
$("trendmode").onchange = (e) => { state.trend = e.target.value; loadView(); };
for (const [id, key] of [["fbot", "bot"], ["fproject", "project"], ["fstatus", "status"]]) {
  $(id).onchange = (e) => { state[key] = e.target.value; state.page = 0; render(); };
}

// ---------------------------------------------------------------- item detail
// Item text is untrusted: everything below is built with DOM nodes and
// textContent; the only HTML strings are face(), pill() and the escaped projectLink().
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
  if (!synced) body.append(node("p", "hint", "這個項目的內容還沒同步，下次同步完成後會顯示。"));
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

let itemRequests = 0, itemBot = "";
async function openItem(n) {
  const r = state.view?.items.find((x) => x.number === n);
  if (!r) return;
  const mine = ++itemRequests;
  if (!dialog.open) { lastFocus = document.activeElement; dialog.showModal(); }
  history.replaceState(null, "", `#item-${n}`);
  $("itemnum").textContent = `#${n}`;
  itemBot = r.bot;
  $("itemface").innerHTML = face(itemBot, 36);
  $("itemstatus").innerHTML = pill(r.status);
  $("itemtitle").textContent = r.title;
  const closed = r.closed_at == null ? (r.open ? "—" : "未知") : fmtDateTime(r.closed_at);
  const projects = state.view.project_error ? esc(r.project) : r.projects.map((p) => projectLink(p, `dialog|${p}`)).join("、");
  $("itemmeta").innerHTML = `${esc(r.bot)} · ${projects}<br><small>建立 ${fmtDateTime(r.created_at)}　·　結案 ${closed}</small>`;
  $("itembody").replaceChildren(node("div", "unknown", "載入中…"));
  $("itemclose").focus();
  $("itemreading").scrollTop = 0;
  const wanted = () => mine === itemRequests && dialog.open; // no other item was opened meanwhile
  try {
    const c = await getJson(`/api/item/${n}`);
    if (wanted()) renderItemBody(c);
  } catch (e) {
    if (wanted()) $("itembody").replaceChildren(node("p", "warn", "無法載入項目內容。"));
  }
}

for (const id of ["itemclose", "itemdone"]) $(id).onclick = () => dialog.close();
dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); }); // backdrop
dialog.addEventListener("close", () => {
  if (location.hash.startsWith("#item-")) history.replaceState(null, "", location.pathname + location.search);
  if (lastFocus?.isConnected) lastFocus.focus();
  else focusKey(lastFocus?.dataset.fk); // the page was redrawn meanwhile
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
