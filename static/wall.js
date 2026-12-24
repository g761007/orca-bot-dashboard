"use strict";
// Project wall (/wall): one lane per project, one column per status, from
// /api/wall. Loaded before app.js; uses its helpers (esc, botTag, STATUS…) at
// call time. Titles and notes are untrusted: every value goes through esc().

const WALL_COLUMNS = [["needs_you", 2.38], ["waiting", 2.4], ["in_progress", 2.48], ["planned", 1.95], ["closed", 1.96]];
const WALL_CLOSED = { 7: "最近 7 天", 30: "最近 30 天", all: "全部" };
// What the reader opened or folded, kept across the 60-second refresh.
const wallUi = { folded: new Set(), expanded: new Set(), idle: new Set() };

// ---------------------------------------------------------------- pages
const tabFromPath = () => ({ "/wall": "wall", "/project": "board" }[location.pathname] || "overview");

function showPane() {
  document.body.dataset.tab = state.tab;
  for (const el of document.querySelectorAll("[data-pane]")) el.hidden = !el.dataset.pane.split(" ").includes(state.tab);
  for (const a of $("tabs").querySelectorAll("a")) {
    if (a.dataset.tab === (state.tab === "board" ? "wall" : state.tab)) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  }
  const title = { overview: "團隊工作總覽", wall: "專案牆", board: state.boardProject || "專案" }[state.tab];
  $("pagetitle").textContent = title;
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
const noWaitingNote = (note) => (note === "" ? "沒有寫在等什麼" : "在等什麼：未知（狀態歷史不完整）");
const projectLink = (name, fk) => `<a href="${esc(projectHref(name))}" data-nav data-fk="${esc(fk)}" title="打開${esc(name)}的看板">${esc(name)}</a>`;
const alsoIn = (item, fk) => (item.also.length ? [`也在 ${item.also.map((n) => projectLink(n, `${fk}|also|${n}`)).join("、")}`] : []);

function wallCard(item, project, now) {
  const fk = `item|${project}|${item.number}`;
  let sub = "";
  if (item.status === "waiting") sub = esc(item.note || noWaitingNote(item.note));
  return ticket(item, {
    fk, now, sub, text: item.title, tip: `#${item.number} ${item.full_title}${item.note ? `\n${item.note}` : ""}`,
    by: [esc(item.bot), ...alsoIn(item, fk), ...item.prs.map(prLink)], size: isClosed(item) ? 20 : 28,
  });
}

function wallItems(cell, project, key, now) {
  const all = wallUi.expanded.has(key);
  const shown = all ? cell.items : cell.items.slice(0, cell.count - cell.more);
  return shown.map((i) => wallCard(i, project, now)).join("") + moreButton(cell.more, all, key, `more|${key}`);
}

const moreButton = (more, all, key, fk) => (more
  ? `<button class="more" data-wall="more" data-key="${esc(key)}" data-fk="${esc(fk)}" aria-expanded="${all}">${all ? "收合" : `還有 ${more} 件`}</button>` : "");

const foldButton = (action, name, open) => `<button class="fold" data-wall="${action}" data-key="${esc(name)}" data-fk="${esc(`${action}|${name}`)}" aria-expanded="${open}"` +
  ` aria-label="${esc(name)}的項目" title="${open ? "收合" : "展開"}"><svg viewBox="0 0 10 10" aria-hidden="true"><path d="M1.5 3.5L5 7l3.5-3.5"/></svg></button>`;

function wallLane(lane, now) {
  const open = !wallUi.folded.has(lane.name);
  const counts = Object.fromEntries(PRIORITY.map((s) => [s, lane.cells[s].count]));
  const cells = WALL_COLUMNS.map(([col]) => {
    const cell = lane.cells[col], label = STATUS[col].label;
    const body = !cell.count ? '<span class="none">—</span>'
      : open ? wallItems(cell, lane.name, `${lane.name}|${col}`, now) : `<span class="folded">${cell.count} 件</span>`;
    return `<div class="wcell${cell.count ? "" : " empty"}" role="group" aria-label="${esc(lane.name)}，${label} ${cell.count} 件"><div class="wlabel">${pill(col)}</div>${body}</div>`;
  }).join("");
  return `<section class="wgrid" aria-label="${esc(lane.name)}"><div class="wname">${foldButton("fold", lane.name, open)}` +
    `<h2>${projectLink(lane.name, `project|${lane.name}`)}</h2><small>未結案 ${lane.open}</small>${mixBar(counts)}</div>${cells}</section>`;
}

function wallTile(p, range, now) {
  const open = wallUi.idle.has(p.name);
  const last = p.last_closed_at == null ? "最後結案時間未知" : `最後結案 ${fmtDate(p.last_closed_at)}`;
  let body = "";
  if (open) {
    body = p.closed.count ? `<div class="tilecards">${wallItems(p.closed, p.name, `idle|${p.name}`, now)}</div>`
      : `<small>${range}沒有結案的項目。${allClosedButton(`all|${p.name}`)}</small>`;
  }
  return `<div class="tile${open ? " unfolded" : ""}"><div class="wname">${foldButton("idle", p.name, open)}<h2>${projectLink(p.name, `project|${p.name}`)}</h2>` +
    `<small>${range}結案 ${p.closed.count} · ${last}</small></div>${body}</div>`;
}

const allClosedButton = (fk) => `<button class="link" data-wall="all" data-fk="${esc(fk)}">看全部結案</button>`;

function renderWallFilters() {
  fillSelect("wbot", [["", "全部 Bot"], ...(state.view?.bots || []).map((b) => [b, b])], state.wallBot);
  $("wclosed").value = state.wallClosed;
}

function renderWall() {
  const w = state.wall, box = $("wall");
  renderWallFilters();
  if (!w) { box.innerHTML = feedback(0, "正在載入…"); return; }
  if (w.failed) {
    box.innerHTML = feedback(2, "讀不到專案牆的資料。服務可能沒在執行，或還是舊版，重新啟動服務後再重新整理。", "error");
    return;
  }
  if (w.project_error || firstSync()) { box.innerHTML = ""; return; } // the banner above explains it

  const range = w.closed === "all" ? "全部" : WALL_CLOSED[w.closed];
  // A column with nothing in any lane gives its width to the others.
  box.style.setProperty("--wcols", WALL_COLUMNS.map(([col, weight]) => (w.lanes.some((l) => l.cells[col].count) ? `minmax(0,${weight}fr)` : "108px")).join(" "));
  const head = `<div class="wgrid whead"><div>專案 · ${w.lanes.length}</div>${WALL_COLUMNS.map(([col]) => `<div>${pill(col)}</div>`).join("")}</div>`;
  const nothing = !w.lanes.length && !w.totals.closed;
  const notes = [];
  if (w.unknown_open) notes.push(feedback(4, `另有 ${w.unknown_open} 件未結案項目的狀態無法辨識，沒有放進欄位。`));
  if (!w.totals.closed && w.closed !== "all" && !nothing) notes.push(`<p class="hint">${range}沒有結案的項目。${allClosedButton("all|wall")}</p>`);
  if (nothing) notes.push(feedback(6, `沒有符合篩選的工作${w.closed === "all" ? "" : `（結案只看${range}）`}`, "", '<button class="btn" data-wall="clear" data-fk="wall|clear">清除篩選</button>'));
  keepFocus(() => {
    box.innerHTML = `<div class="counters">${counters(w.totals, w.week)}</div>${notes.join("")}` +
      (w.lanes.length ? head + w.lanes.map((l) => wallLane(l, w.now)).join("") : nothing ? "" : `<p class="hint">${w.bot ? `${esc(w.bot)} ` : ""}目前沒有未結案的項目。</p>`) +
      (w.idle.length ? `<h2 class="idlehead">沒有未結案工作 · ${w.idle.length}</h2><div class="tiles">${w.idle.map((p) => wallTile(p, range, w.now)).join("")}</div>` : "") +
      '<footer>等待超過 24 小時會標 ⚠\uFE0E。同時屬於兩個專案的項目兩邊都會出現，上方的件數只算一次。專案依對照檔 projects.ini 判斷。</footer>';
  });
}

// Redrawing replaces the buttons, so put the keyboard focus back on the same one.
function keepFocus(draw) {
  const fk = document.activeElement?.dataset?.fk;
  draw();
  focusKey(fk);
}

function focusKey(fk) {
  if (!fk || document.activeElement?.dataset?.fk === fk) return;
  for (const el of document.querySelectorAll("[data-fk]")) {
    if (el.dataset.fk === fk) { el.focus({ preventScroll: true }); return; }
  }
}

// ---------------------------------------------------------------- actions
const toggleIn = (set, key) => { if (!set.delete(key)) set.add(key); };

async function setWallFilter(changes) {
  Object.assign(state, changes);
  if (state.tab === "board") { await fetchBoard(); renderBoard(); } else { await fetchWall(); renderWall(); }
  if (document.activeElement === document.body) $("wclosed").focus({ preventScroll: true }); // the clicked button is gone
}

document.addEventListener("click", (e) => {
  const link = e.target.closest("a[data-nav]");
  if (link && !e.metaKey && !e.ctrlKey && !e.shiftKey) {
    e.preventDefault();
    if (dialog.open) dialog.close();
    if (link.href === location.href) return;
    history.pushState(null, "", link.href);
    scrollTo(0, 0);
    return route();
  }
  const el = e.target.closest("[data-wall]");
  if (!el) return;
  const { wall: action, key } = el.dataset;
  if (action === "all") return setWallFilter({ wallClosed: "all" });
  if (action === "clear") return setWallFilter({ wallClosed: "7", wallBot: "" });
  toggleIn({ fold: wallUi.folded, more: wallUi.expanded, idle: wallUi.idle }[action], key);
  if (state.tab === "board") renderBoard(); else renderWall();
});
document.addEventListener("change", (e) => {
  if (e.target.id === "wbot") setWallFilter({ wallBot: e.target.value });
  if (e.target.id === "wclosed") setWallFilter({ wallClosed: e.target.value });
});
window.addEventListener("popstate", route);
