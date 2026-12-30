"use strict";
// Project board (/board): one lane per project, one column per status, from
// /api/wall. Loaded before app.js; uses its helpers (esc, botTag, pill…) at
// call time. Titles and notes are untrusted: every value goes through esc().

const WALL_COLUMNS = [["needs_you", 2.38], ["waiting", 2.4], ["in_progress", 2.48], ["planned", 1.95], ["closed", 1.96]];
// What the reader opened or folded, kept across the 60-second refresh.
const wallUi = { folded: new Set(), expanded: new Set(), idle: new Set() };

// ---------------------------------------------------------------- pages
const tabFromPath = () => ({ "/board": "wall", "/wall": "wall", "/project": "board" }[location.pathname] || "overview");

// The project board was at /wall before. The server redirects that address, but a tab still has it
// in its history, and going back there asks no server.
function currentAddress(href) {
  const url = new URL(href);
  if (url.pathname === "/wall") url.pathname = "/board";
  return url.href;
}

function showPane() {
  if (state.tab !== "wall") lookAway(); // nobody looks for news on the other pages
  document.body.dataset.tab = state.tab;
  for (const el of document.querySelectorAll("[data-pane]")) el.hidden = !el.dataset.pane.split(" ").includes(state.tab);
  for (const a of $("tabs").querySelectorAll("a")) {
    if (a.dataset.tab === (state.tab === "board" ? "wall" : state.tab)) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  }
  showTitle({ overview: t("page.overview"), wall: t("page.wall"), board: boardTitle() }[state.tab]);
}

// The title of a board is the name of a project, so it is not in the language of the page.
function showTitle(title) {
  $("pagetitle").textContent = title;
  if (state.tab === "board" && title === state.boardProject && title !== NO_PROJECT) $("pagetitle").lang = textLanguage(title);
  else $("pagetitle").removeAttribute("lang");
  document.title = `orca-bot-dashboard · ${title}`;
}

// Shows what the address says, after a click on a data-nav link or back/forward.
async function route() {
  const address = currentAddress(location.href);
  if (address !== location.href) history.replaceState(null, "", address);
  const tab = tabFromPath(), project = projectFromUrl();
  if (tab === state.tab && project === state.boardProject) return;
  if (dialog.open) dialog.close(); // it belongs to the page being left
  Object.assign(state, { tab, boardProject: project, board: null });
  showPane();
  if (tab === "board") renderBoard();
  // The clicked link is usually gone, so start again from the page title.
  if (!$("tabs").contains(document.activeElement)) $("pagetitle").focus({ preventScroll: true });
  await loadView();
}

// Until the reader chooses a range, the server says which one it is.
const wallQuery = ({ closed, ...others }) => new URLSearchParams({ ...others, ...(closed ? { closed } : {}) });
const closedRange = () => state.wallClosed ?? state.board?.closed ?? state.wall?.closed ?? "7";

let wallRequests = 0;
async function fetchWall() {
  const mine = ++wallRequests, { wallClosed: closed, wallBot: bot } = state;
  let wall;
  try { wall = await getJson(`/api/wall?${wallQuery({ closed, bot })}`); } catch (e) { wall = { failed: true }; }
  // Ignore a late answer or failure, also one to the same question.
  if (mine === wallRequests && closed === state.wallClosed && bot === state.wallBot) state.wall = wall;
}

// ---------------------------------------------------------------- render
const waitingReason = (note) => (note ? own(note) : tHtml(note === "" ? "wait.no_reason" : "wait.reason_unknown"));
const projectLink = (name, fk) => `<a href="${esc(projectHref(name))}" data-nav data-fk="${esc(fk)}" title="${tHtml("card.board", { name: projectName(name) })}">${projectHtml(name)}</a>`;
const alsoIn = (item, fk) => (item.also.length
  ? [tHtml("card.also", { projects: safeHtml(item.also.map((n) => projectLink(n, `${fk}|also|${n}`)).join(tHtml("common.names"))) })] : []);

function wallCard(item, project, now) {
  const fk = `item|${project}|${item.number}`;
  return ticket(item, {
    fk, now, sub: item.status === "waiting" ? waitingReason(item.note) : item.step ? `<b class="step">› ${tHtml(`step.${item.step}`)}</b>` : "", text: item.title,
    tip: ownText(`#${item.number} ${item.full_title}${item.note ? `\n${item.note}` : ""}`),
    by: [botName(item.bot), ...alsoIn(item, fk), ...item.prs.map(prLink)], size: isClosed(item) ? 20 : 28,
  });
}

function wallItems(cell, project, key, now) {
  const all = wallUi.expanded.has(key);
  const shown = all ? cell.items : cell.items.slice(0, cell.count - cell.more);
  return shown.map((i) => wallCard(i, project, now)).join("") + moreButton(cell.more, all, key, `more|${key}`);
}

const moreButton = (more, all, key, fk, words = "common.more") => (more
  ? `<button class="more" data-wall="more" data-key="${esc(key)}" data-fk="${esc(fk)}" aria-expanded="${all}">${all ? tHtml("common.less") : tHtml(words, { n: more })}</button>` : "");

const foldButton = (action, name, open) => `<button class="fold" data-wall="${action}" data-key="${esc(name)}" data-fk="${esc(`${action}|${name}`)}" aria-expanded="${open}"` +
  ` aria-label="${tHtml("wall.items_of", { name: projectName(name) })}" title="${tHtml(open ? "wall.fold" : "wall.unfold")}"><svg viewBox="0 0 10 10" aria-hidden="true"><path d="M1.5 3.5L5 7l3.5-3.5"/></svg></button>`;

// Short, because the column is narrow. Read aloud it is the whole sentence.
function laneQuestions(n) {
  if (!n) return "";
  const what = t("ask.questions", { n });
  return ` · <span class="warn"><span aria-hidden="true">${tHtml("ask.lane", { what })}</span><span class="heard">${tHtml("ask.waiting", { what })}</span></span>`;
}

function wallLane(lane, now) {
  const open = !wallUi.folded.has(lane.name);
  const counts = Object.fromEntries(PRIORITY.map((s) => [s, lane.cells[s].count]));
  const cells = WALL_COLUMNS.map(([col]) => {
    const cell = lane.cells[col];
    const body = !cell.count ? '<span class="none">—</span>'
      : open ? wallItems(cell, lane.name, `${lane.name}|${col}`, now) : `<span class="folded">${tHtml("common.items", { n: cell.count })}</span>`;
    return `<div class="wcell${cell.count ? "" : " empty"}" role="group" aria-label="${tHtml("wall.cell", { name: projectName(lane.name), status: statusName(col), n: cell.count })}"><div class="wlabel">${pill(col)}<span class="into" data-into="${col}"></span></div>${body}</div>`;
  }).join("");
  return `<section class="wgrid" aria-label="${esc(projectName(lane.name))}"><div class="wname">${foldButton("fold", lane.name, open)}` +
    `<h2>${projectLink(lane.name, `project|${lane.name}`)}</h2>${lane.open ? `<small>${tHtml("wall.open", { n: lane.open })}${laneQuestions(lane.questions)}</small>${mixBar(counts)}` : ""}</div>${cells}</section>`;
}

function wallTile(p, days, now) {
  const open = wallUi.idle.has(p.name);
  const last = p.last_closed_at == null ? tHtml("wall.last_unknown") : tHtml("wall.last_closed", { date: fmtDate(p.last_closed_at) });
  const closed = days ? tHtml("wall.closed_days", { days, n: p.closed.count }) : tHtml("wall.closed_all", { n: p.closed.count });
  let body = "";
  if (open) {
    body = p.closed.count ? `<div class="tilecards">${wallItems(p.closed, p.name, `idle|${p.name}`, now)}</div>`
      : `<small>${noneClosed(days, `all|${p.name}`)}</small>`;
  }
  return `<div class="tile${open ? " unfolded" : ""}"><div class="wname">${foldButton("idle", p.name, open)}<h2>${projectLink(p.name, `project|${p.name}`)}</h2>` +
    `<small>${closed} · ${last}</small></div>${body}</div>`;
}

// Nothing was closed in the chosen days, and a way to the older ones.
const noneClosed = (days, fk) => tHtml("wall.none_closed", { n: days, older: safeHtml(`<button class="link" data-wall="all" data-fk="${esc(fk)}">${tHtml("wall.see_closed")}</button>`) });
const closedDays = (closed) => (closed === "all" ? 0 : Number(closed)); // 0: no limit

function renderWallFilters() {
  fillSelect("wbot", [["", t("filter.all_bots")], ...(state.view?.bots || []).map((b) => [b, b])], state.wallBot);
  $("wclosed").value = closedRange();
}

function renderWall() {
  const w = state.wall, box = $("wall");
  renderWallFilters();
  if (w?.failed) {
    unsettle();
    box.innerHTML = feedback(2, tHtml("wall.unreadable"), "error");
    return;
  }
  if (!w || !state.view) { box.innerHTML = feedback(0, tHtml("common.loading")); return; }
  if (w.project_error || firstSync()) { box.innerHTML = ""; return; } // the banner above explains it

  const days = closedDays(w.closed);
  // A column with nothing in any lane gives its width to the others.
  box.style.setProperty("--wcols", WALL_COLUMNS.map(([col, weight]) => (w.lanes.some((l) => l.cells[col].count) ? `minmax(0,${weight}fr)` : "108px")).join(" "));
  const head = `<div class="wgrid whead"><div>${tHtml("wall.projects", { n: w.lanes.length })}</div>${WALL_COLUMNS.map(([col]) => `<div>${pill(col)}<span class="into" data-into="${col}"></span></div>`).join("")}</div>`;
  const nothing = !w.lanes.length && !w.totals.closed;
  const notes = [];
  if (w.unknown_open) notes.push(feedback(4, tHtml("wall.unknown_status", { n: w.unknown_open })));
  if (!w.totals.closed && days && !nothing) notes.push(`<p class="hint">${noneClosed(days, "all|wall")}</p>`);
  if (nothing) notes.push(feedback(6, days ? tHtml("wall.empty", { n: days }) : tHtml("list.empty"), "", `<button class="btn" data-wall="clear" data-fk="wall|clear">${tHtml("common.clear")}</button>`));
  drawMoving(w, () => keepFocus(() => {
    box.innerHTML = `${askBar(w)}${teamBox(w)}<div class="counters">${counters(w.totals, w.week)}</div>${notes.join("")}` +
      (w.lanes.length ? head + w.lanes.map((l) => wallLane(l, w.now)).join("") : nothing ? "" : `<p class="hint">${w.bot ? tHtml("wall.none_open_bot", { bot: safeHtml(own(w.bot)) }) : tHtml("wall.none_open")}</p>`) +
      (w.idle.length ? `<h2 class="idlehead">${tHtml("wall.idle", { n: w.idle.length })}</h2><div class="tiles">${w.idle.map((p) => wallTile(p, days, w.now)).join("")}</div>` : "") +
      `${hoursChart(w)}<footer>${tHtml("footer.wall")}</footer>`;
    placeHours();
  }));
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
  if (changes.wallClosed) { // the server may remember it; nothing here depends on that
    fetch("/api/closed", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ closed: changes.wallClosed }) }).catch(() => {});
  }
  if (state.tab === "board") { await fetchBoard(); renderBoard(); } else { await fetchWall(); renderWall(); }
  if (document.activeElement === document.body) $("wclosed").focus({ preventScroll: true }); // the clicked button is gone
}

document.addEventListener("click", (e) => {
  const link = e.target.closest("a[data-nav]");
  if (link && !e.metaKey && !e.ctrlKey && !e.shiftKey) {
    e.preventDefault();
    if (dialog.open) dialog.close();
    const address = currentAddress(link.href);
    if (address === location.href) return;
    history.pushState(null, "", address);
    scrollTo(0, 0);
    return route();
  }
  const el = e.target.closest("[data-wall]");
  if (!el) return;
  const { wall: action, key } = el.dataset;
  if (action === "all") return setWallFilter({ wallClosed: "all" });
  if (action === "clear") return setWallFilter({ wallClosed: null, wallBot: "" });
  if (action === "team") foldTeam();
  else toggleIn({ fold: wallUi.folded, more: wallUi.expanded, idle: wallUi.idle }[action], key);
  if (state.tab === "board") renderBoard(); else renderWall();
});
document.addEventListener("change", (e) => {
  if (e.target.id === "wbot") setWallFilter({ wallBot: e.target.value });
  if (e.target.id === "wclosed") setWallFilter({ wallClosed: e.target.value });
});
window.addEventListener("popstate", route);
