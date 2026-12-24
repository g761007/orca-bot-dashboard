"use strict";
// Project wall (/wall): one lane per project, one column per status, from
// /api/wall. Loaded before app.js; uses its helpers (esc, botTag, STATUS…) at
// call time. Titles and notes are untrusted: every value goes through esc().

const WALL_COLUMNS = [["needs_you", 0.9], ["in_progress", 1.05], ["waiting", 2.1], ["planned", 0.8], ["closed", 1.15]];
const WALL_CLOSED = { 7: "最近 7 天", 30: "最近 30 天", all: "全部" };
const WALL_CLOSED_COLOR = "var(--green)";
// What the reader opened or folded, kept across the 60-second refresh.
const wallUi = { folded: new Set(), expanded: new Set(), idle: new Set() };

// ---------------------------------------------------------------- bot colours
// Shared with app.js and board.js. Names without a fixed colour get one computed from the name, so
// any team works and a bot keeps its colour when others come or go.
const BOT_COLORS = {
  Nexus: "#315FB7", Nova: "#00837B", Atlas: "#9A6622", Muse: "#9256B5", Scout: "#C35837",
  Builder: "#4295BE", Critic: "#5655A9", Sentinel: "#B44473", Watchdog: "#617B35", Librarian: "#63748C",
  Pixel: "#D633FF", Balance: "#A8950F",
  未知: "#8592a4",
};

function botColor(name) {
  if (Object.hasOwn(BOT_COLORS, name)) return BOT_COLORS[name];
  let hash = 0;
  for (const ch of name) hash = (hash * 31 + ch.codePointAt(0)) >>> 0;
  // The golden angle keeps "Bot 1" and "Bot 2" apart; the fixed lightness reads
  // on a white and on a dark background.
  return `oklch(0.6 0.12 ${Math.round((hash * 137.508) % 360)})`;
}

// ---------------------------------------------------------------- pages
const tabFromPath = () => ({ "/wall": "wall", "/project": "board" }[location.pathname] || "overview");

function showPane() {
  for (const el of document.querySelectorAll("[data-pane]")) el.hidden = !el.dataset.pane.split(" ").includes(state.tab);
  for (const a of $("tabs").querySelectorAll("a")) {
    if (a.dataset.tab === (state.tab === "board" ? "wall" : state.tab)) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  }
  const title = { overview: "團隊工作總覽", wall: "專案牆", board: state.boardProject || "專案" }[state.tab];
  $("pagetitle").textContent = title;
  $("pagetitle").removeAttribute("title");
  document.title = `orca-bot-dashboard · ${title}`;
}

// Shows what the address says, after a click on a data-nav link or back/forward.
async function route() {
  const tab = tabFromPath(), project = projectFromUrl();
  if (tab === state.tab && project === state.boardProject) return;
  if (dialog.open) dialog.close(); // it belongs to the page being left
  Object.assign(state, { tab, boardProject: project, board: null });
  showPane();
  if (tab === "board") renderBoard();
  // The clicked link is usually gone, so start again from the page title.
  if (!$("tabs").contains(document.activeElement)) $("pagetitle").focus({ preventScroll: true });
  try {
    await loadView();
  } catch (e) { // the server is gone: say so instead of 載入中
    if (state.tab === "board") { await fetchBoard(); renderBoard(); }
  }
}

async function fetchWall() {
  const { wallClosed: closed, wallBot: bot } = state;
  let wall;
  try {
    const res = await fetch(`/api/wall?${new URLSearchParams({ closed, bot })}`);
    if (!res.ok) throw new Error(res.status);
    wall = await res.json();
  } catch (e) {
    wall = { failed: true };
  }
  if (closed === state.wallClosed && bot === state.wallBot) state.wall = wall; // ignore a late answer
}

// ---------------------------------------------------------------- render
function wallTime(item, now) {
  if (["done", "canceled"].includes(item.status)) {
    return (item.status === "canceled" ? '<span class="wcanceled">已取消</span>' : "") +
      `<span>${item.since == null ? "結案時間未知" : fmtDate(item.since)}</span>`;
  }
  if (item.since == null) return "<span>時間未知</span>";
  const dur = fmtDur(now - item.since);
  return item.overdue ? `<span class="wover">⚠\uFE0E 已等 ${dur}</span>` : `<span>${dur}</span>`;
}

function wallCard(item, project, now) {
  const closed = ["done", "canceled"].includes(item.status);
  let note = "";
  if (item.status === "waiting") {
    note = item.note ? `<span class="wn">${esc(item.note)}</span>`
      : `<span class="wn none">${noWaitingNote(item.note)}</span>`;
  }
  const also = item.also.length ? `<span class="walso">也在 ${esc(item.also.join("、"))}</span>` : "";
  return `<button class="wcard${closed ? " closed" : ""}" data-item="${item.number}" data-fk="${esc(`item|${project}|${item.number}`)}"` +
    ` style="--c:${STATUS[item.status].c}" title="${esc(`#${item.number} ${item.full_title}${item.note ? `\n${item.note}` : ""}`)}">` +
    `<span class="wt">${esc(item.title)}</span>${note}` +
    `<span class="wm">${botTag(item.bot)}${also}<span class="push"></span>${wallTime(item, now)}</span></button>`;
}

function wallItems(cell, project, key, now) {
  const all = wallUi.expanded.has(key);
  const shown = all ? cell.items : cell.items.slice(0, cell.count - cell.more);
  const more = cell.more ? `<button class="linkbtn wmore" data-wall="more" data-key="${esc(key)}" data-fk="${esc(`more|${key}`)}" aria-expanded="${all}">${all ? "收合" : `還有 ${cell.more} 件`}</button>` : "";
  return `<div class="wcards">${shown.map((i) => wallCard(i, project, now)).join("")}</div>${more}`;
}

const noWaitingNote = (note) => (note === "" ? "沒有寫在等什麼" : "在等什麼：未知（狀態歷史不完整）");
const wallLabel = (col) => (col === "closed" ? "結案" : STATUS[col].label);

const WALL_ARROW = '<svg class="warrow" viewBox="0 0 10 10" aria-hidden="true"><path d="M1.5 3.5L5 7l3.5-3.5"/></svg>';
const projectLink = (name) => `<a class="plink" href="${esc(projectHref(name))}" data-nav data-fk="${esc(`project|${name}`)}" title="打開${esc(name)}的看板">${esc(name)}</a>`;

function wallLane(lane, now) {
  const folded = wallUi.folded.has(lane.name);
  const cells = WALL_COLUMNS.map(([col]) => {
    const cell = lane.cells[col];
    const count = `<div class="wcount${cell.count ? "" : " zero"}">${cell.count ? `<b>${cell.count}</b> 件` : "0"}</div>`;
    const cls = `wcell ${col}${cell.count > 1 ? " many" : ""}`;
    return `<div class="${cls}" role="group" aria-label="${esc(lane.name)}，${wallLabel(col)} ${cell.count} 件">${count}` +
      (cell.count && !folded ? wallItems(cell, lane.name, `${lane.name}|${col}`, now) : "") + "</div>";
  }).join("");
  return `<section class="wlane wgrid${folded ? " folded" : ""}" aria-label="${esc(lane.name)}"><div class="wname">` +
    `<h2><button class="wfold" data-wall="fold" data-key="${esc(lane.name)}" data-fk="${esc(`fold|${lane.name}`)}" aria-expanded="${!folded}" aria-label="${esc(lane.name)}的項目" title="${folded ? "展開" : "收合"}">${WALL_ARROW}</button>${projectLink(lane.name)}</h2>` +
    `<small>未結案 ${lane.open} 件</small></div>${cells}</section>`;
}

function wallTile(p, range, now) {
  const open = wallUi.idle.has(p.name);
  const last = p.last_closed_at == null ? "最後結案時間未知" : `最後結案 ${fmtDate(p.last_closed_at)}`;
  let body = "";
  if (open) {
    body = p.closed.count ? wallItems(p.closed, p.name, `idle|${p.name}`, now)
      : `<div class="wempty">${range}沒有結案的項目。<button class="linkbtn" data-wall="all" data-fk="${esc(`all|${p.name}`)}">看全部結案</button></div>`;
  }
  return `<div class="wtile${open ? "" : " folded"}"><b>${projectLink(p.name)}</b>` +
    `<button class="wtilebtn" data-wall="idle" data-key="${esc(p.name)}" data-fk="${esc(`idle|${p.name}`)}" aria-expanded="${open}" title="${open ? "收合" : "展開"}">` +
    `${WALL_ARROW}<small>${range}結案 ${p.closed.count} 件 · ${last}</small></button>${body}</div>`;
}

function renderWallFilters() {
  const opt = (v, label) => `<option value="${esc(v)}"${v === state.wallBot ? " selected" : ""}>${esc(label)}</option>`;
  $("wbot").innerHTML = opt("", "全部 Bot") + (state.view?.bots || []).map((b) => opt(b, b)).join("");
  $("wbot").classList.toggle("active", !!state.wallBot);
  $("wclosed").value = state.wallClosed;
  $("wclosed").classList.toggle("active", state.wallClosed !== "7");
}

function renderWall() {
  const w = state.wall, box = $("wall");
  renderWallFilters();
  if (!w) { box.innerHTML = '<div class="wempty">載入中…</div>'; return; }
  if (w.failed) {
    box.innerHTML = '<div class="banner error">讀不到專案牆的資料。服務可能沒在執行，或還是舊版，重新啟動服務後再重新整理。</div>';
    return;
  }
  if (w.project_error) { box.innerHTML = ""; return; } // the banner above explains it

  const focused = document.activeElement?.dataset?.fk;
  const range = w.closed === "all" ? "全部" : WALL_CLOSED[w.closed];
  // A column with nothing in any lane gives its width to the others.
  const cols = WALL_COLUMNS.map(([col, weight]) => (w.lanes.some((l) => l.cells[col].count) ? `minmax(0,${weight}fr)` : "92px")).join(" ");
  const head = WALL_COLUMNS.map(([col]) => `<div><i class="dot" style="--c:${col === "closed" ? WALL_CLOSED_COLOR : STATUS[col].c}"></i>${wallLabel(col)} <b>${w.totals[col]}</b>` +
    (col === "closed" ? `<small title="包含最下面沒有未結案的專案">${range}</small>` : "") + "</div>").join("");
  box.style.setProperty("--wcols", `118px ${cols}`);
  box.innerHTML = `<div class="whead wgrid"><div>專案</div>${head}</div>` +
    (w.unknown_open ? `<div class="banner info">另有 ${w.unknown_open} 件未結案項目的狀態無法辨識，沒有放進欄位。</div>` : "") +
    (w.lanes.map((l) => wallLane(l, w.now)).join("") || `<div class="wempty">${w.bot ? `${esc(w.bot)} ` : ""}目前沒有未結案的項目。</div>`) +
    (w.idle.length ? `<h2 class="widlehead">目前沒有未結案項目的專案</h2><div class="wtiles">${w.idle.map((p) => wallTile(p, range, w.now)).join("")}</div>` : "") +
    '<footer>等待中超過 24 小時會標「⚠\uFE0E 已等 N 天」。同時屬於兩個專案的項目兩邊都會出現，欄位標題的件數只算一次。專案依對照檔 projects.ini 判斷。</footer>';
  focusWallKey(focused);
}

// Redrawing replaces the buttons, so put the keyboard focus back on the same one.
function focusWallKey(fk) {
  if (!fk) return;
  for (const el of document.querySelectorAll("[data-fk]")) {
    if (el.dataset.fk === fk) { el.focus({ preventScroll: true }); return; }
  }
}

// ---------------------------------------------------------------- actions
const toggleIn = (set, key) => { if (!set.delete(key)) set.add(key); };

async function setWallFilter(key, value) {
  state[key] = value;
  if (state.tab === "board") { await fetchBoard(); return renderBoard(); }
  await fetchWall();
  renderWall();
}

document.addEventListener("click", (e) => {
  const link = e.target.closest("a[data-nav]");
  if (link && !e.metaKey && !e.ctrlKey && !e.shiftKey) {
    e.preventDefault();
    if (link.href === location.href) return;
    history.pushState(null, "", link.href);
    scrollTo(0, 0);
    return route();
  }
  const card = e.target.closest(".wcard");
  if (card) return openItem(+card.dataset.item);
  const el = e.target.closest("[data-wall]");
  if (!el) return;
  const { wall: action, key } = el.dataset;
  if (action === "all") return setWallFilter("wallClosed", "all");
  toggleIn({ fold: wallUi.folded, more: wallUi.expanded, idle: wallUi.idle }[action], key);
  if (state.tab === "board") renderBoard(); else renderWall();
});
document.addEventListener("change", (e) => {
  if (e.target.id === "wbot") setWallFilter("wallBot", e.target.value);
  if (e.target.id === "wclosed") setWallFilter("wallClosed", e.target.value);
});
window.addEventListener("popstate", route);
