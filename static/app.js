"use strict";
// Renders /api/view. All filtering, sorting and paging of the list is local.

const STATUS_ICON = { // the colours are in tokens.css, as .st-<name>, and the names in words/
  needs_you: "!", waiting: "Ⅱ", in_progress: "▶\uFE0E", planned: "◇", done: "✓", canceled: "×",
  closed: "✓", // done or canceled
  unknown: "?",
};
const knownStatus = (s) => (Object.hasOwn(STATUS_ICON, s) ? s : "unknown");
const statusName = (s) => t(`status.${knownStatus(s)}`);
const PRIORITY = ["needs_you", "waiting", "in_progress", "planned"]; // what needs the owner first
const CLOSED = ["done", "canceled"];
const MATRIX = [...PRIORITY, ...CLOSED];
const PAGE_SIZE = 10;

const state = {
  kind: "month", anchor: null, trend: "months6", view: null,
  bot: "", project: "", status: "open", cond: null,
  sort: { key: "last_activity_at", dir: 1 }, page: 0, projAll: false,
  tab: tabFromPath(), wall: null, wallBot: "", wallClosed: null, // null: what the server says
  boardProject: projectFromUrl(), board: null,
  unread: null, // what was wrong with the last load, so the page shows an older answer
  syncing: false,
  zone: undefined, // the server's time zone; undefined means the browser's own
};

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
function knownZone(name) {
  try { new Intl.DateTimeFormat("en-US", { timeZone: name }); return name; } catch (e) { return undefined; }
}
const fmtDate = (ms) => (ms == null ? t("common.unknown") : moment(ms, "date", state.zone));
const fmtDateTime = (ms) => (ms == null ? t("common.unknown") : moment(ms, "time", state.zone));
function fmtDur(ms) {
  if (ms == null) return t("common.unknown");
  const m = Math.max(0, Math.floor(ms / 60000));
  if (m < 60) return duration(m, "minute");
  const h = Math.floor(m / 60);
  return h < 24 ? duration(h, "hour") : duration(Math.floor(h / 24), "day");
}
const isClosed = (item) => CLOSED.includes(item.status);
const sinceText = (item) => (item.since == null ? t("common.time_unknown")
  : t(isClosed(item) ? "card.closed" : "card.since", { status: statusName(item.status), time: fmtDateTime(item.since) }));
const ageText = (item, now) => (item.since == null ? t("common.time_unknown") : fmtDur(now - item.since));

// ---------------------------------------------------------------- shared pieces
const projectNames = (item) => item.projects.map(projectHtml).join(tHtml("common.names"));
const botName = (b) => (b === NO_BOT ? esc(t("common.unknown")) : own(b));
const botTag = (b, size = 20) => `<span class="bot">${face(b, size)}${b === NO_BOT ? `<span class="unknown">${botName(b)}</span>` : botName(b)}</span>`;
const pill = (s) => `<span class="pill st-${knownStatus(s)}"><i aria-hidden="true">${STATUS_ICON[knownStatus(s)]}</i>${esc(statusName(s))}</span>`;
const prLink = (p) => `<a href="${esc(p.url)}" target="_blank" rel="noopener noreferrer" title="${esc(p.ref)}">PR #${esc(p.ref.split("#")[1])} ↗</a>`;

// The title of a card is the button. Its ::after covers the card, so a click anywhere
// opens the item, while links stay outside the button and work on their own. The text is from outside.
const openButton = (number, fk, text, tip) =>
  `<button class="open" lang="${textLanguage(text)}" data-item="${number}" data-fk="${esc(fk)}" title="${esc(tip)}">${esc(ownText(text))}</button>`;

// item needs number, bot, status and since. sub and by are HTML and already escaped.
function ticket(item, { fk, now, text, tip, sub = "", by = [], size = 28, decision = false }) {
  return `<article class="ticket st-${item.status}${isClosed(item) ? " closed" : ""}${decision ? " decision" : ""}">` +
    `<span class="portrait">${face(item.bot, size)}${item.status === "needs_you" ? '<em aria-hidden="true">!</em>' : ""}</span>${item.status === "canceled" ? `<span class="state">${esc(statusName("canceled"))}</span>` : ""}` +
    `<div class="desc">${openButton(item.number, fk, text, `${tip}\n${sinceText(item)}`)}` +
    `${sub ? `<span class="sub">${sub}</span>` : ""}<span class="by">${by.join(" · ")}</span></div>` +
    `<span class="clock${item.overdue ? " warn" : ""}">${item.overdue ? "⚠\uFE0E " : ""}${esc(ageText(item, now))}${decision ? ' <b aria-hidden="true">↗</b>' : ""}</span></article>`;
}

// One number per status, with the last seven days behind it.
function counters(numbers, week, action) {
  return [...PRIORITY, "closed"].map((s) => {
    const label = s === "closed" ? t("counter.closed") : t("counter.entered", { status: statusName(s) });
    const inner = `${pill(s)}<strong>${number(numbers[s])}</strong>${spark(week.days, week.entered[s], label)}`;
    if (!action) return `<div class="counter st-${s}" title="${esc(label)}">${inner}</div>`;
    const spoken = t("counter.filter", { status: statusName(s), n: numbers[s], chart: chartText(label, week.days, week.entered[s]) });
    return `<button class="counter st-${s}" data-act="${action(s)}" data-fk="counter|${s}" title="${esc(label)}" aria-label="${esc(spoken)}">${inner}</button>`;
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
// seconds, is a failure. The server may say what is wrong, as in problemText().
async function getJson(url, options = {}) {
  if (leaving) return never;
  const res = await fetch(url, { ...options, signal: AbortSignal.timeout(20000) });
  const body = await res.json();
  if (!url.startsWith("/api/status")) { // the only one that says nothing about what is shown
    const now = res.ok ? res.headers.get("X-Page-State") : shownState;
    if (shownState !== undefined && (now !== shownState || body.error?.code === "data_not_read")) startOver();
    shownState = now;
  }
  if (leaving) return never;
  if (!res.ok) throw Object.assign(new Error(), { problem: body.error, status: res.status });
  return body;
}

// The settings page may have hidden what stands here. Then nothing of it stays, neither on the page
// nor in memory, and no answer that is still on its way is drawn: the page empties itself and loads
// again. It learns of it from the settings page, from another X-Page-State, from an answer that the data
// cannot be read any more, and when the browser brings back a page that was left.
const never = new Promise(() => {});
let leaving = false, shownState; // shownState: of the last answer with data; undefined before the first one
let loadPage = () => location.reload();
function startOver() {
  if (leaving) return;
  leaving = true;
  document.title = "orca-bot-dashboard";
  document.body.replaceChildren();
  Object.assign(state, { view: null, wall: null, board: null });
  if (location.hash) history.replaceState(null, "", location.pathname + location.search); // the open item
  loadPage();
}
const settingsNews = new BroadcastChannel("dashboard.settings");
settingsNews.onmessage = startOver;
window.addEventListener("pageshow", (e) => { if (e.persisted) startOver(); });

let viewRequests = 0;
async function loadView() {
  const mine = ++viewRequests;
  const q = new URLSearchParams({ period: state.kind, trend: state.trend });
  if (state.anchor) q.set("anchor", state.anchor);
  let view, problem;
  try {
    [view] = await Promise.all([getJson(`/api/view?${q}`), state.tab === "wall" ? fetchWall() : state.tab === "board" ? fetchBoard() : null]);
  } catch (e) {
    problem = e.problem;
  }
  if (mine !== viewRequests) return; // a newer choice is on its way; this answer is late
  // Without the first day the pages are new and the service is not: it was not restarted.
  if (!view?.period?.first) return loadFailed(problem?.code ? problem : {});
  state.view = view;
  if (view.period.is_current) state.anchor = null; // so that an open tab follows today
  state.zone = knownZone(state.view.zone);
  state.unread = null;
  state.syncing = view.sync.syncing;
  assignFaces(state.view.bots);
  redraw(render);
  loadPictures(state.view.pictures).then((news) => {
    if (!news || leaving) return;
    redraw(render);
    if (dialog.open) $("itemface").innerHTML = face(shownItem.row.bot, 36); // opened by its address, before the pictures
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
function loadFailed(problem) {
  state.unread = problem;
  state.syncing = false;
  unsettle();
  redraw(renderFailure);
}

function renderFailure() {
  if (state.tab !== "overview" && !state[state.tab]) $(state.tab).innerHTML = ""; // it does not load any more
  renderSyncLine();
  setBanner("banner", esc(state.unread.code ? problemText(state.unread) : t("sync.unreadable")), "error");
  if (state.view && state.tab === "overview") keepFocus(renderPriority);
}

// The same page with other words, from what is already here.
function switchLanguage(tag) {
  const move = keepPlaceAnywhere(); // before anything changes: the fonts belong to the language, too
  useLanguage(tag);
  applyWords();
  applyTheme();
  drawLanguageMenu();
  showPane();
  renderSyncLine();
  if (state.view) { renderMessages(); renderOverview(); } // the hidden tabs, too: they are seen before their new data is here
  renderWallFilters();
  if (state.wall || state.tab === "wall") renderWall();
  renderBoard(); // only when it is shown; it is drawn anew each time it is opened
  if (state.unread) renderFailure();
  if (dialog.open) renderItem();
  move();
}

// The words above can take more or less room now, so what has a data-fk and stands first on the
// screen goes back to its height.
function keepPlaceAnywhere() {
  const all = () => [...$(state.tab).querySelectorAll("[data-fk], [id]")].filter((el) => el.checkVisibility());
  const name = (el) => el.dataset.fk ?? el.id, top = (el) => el.getBoundingClientRect().top;
  const mark = scrollY > 0 && all().find((el) => top(el) >= 0);
  if (!mark) return () => {};
  const fk = name(mark), before = top(mark);
  return () => {
    const now = all().find((el) => name(el) === fk);
    if (now) scrollBy(0, top(now) - before);
  };
}

async function syncNow() {
  try { await fetch("/api/sync", { method: "POST" }); } catch (e) { return; }
  if (leaving) return;
  state.syncing = true;
  renderSyncLine();
  const poll = async () => {
    let syncing = false;
    try { syncing = (await getJson("/api/status")).syncing; } catch (e) { /* loadView says what is wrong */ }
    if (syncing) setTimeout(poll, 3000); else loadView();
  };
  setTimeout(poll, 2000);
}

// ---------------------------------------------------------------- render
function render() {
  renderMessages();
  if (state.tab === "wall") return renderWall();
  if (state.tab === "board") return renderBoard();
  renderOverview();
}

function renderMessages() {
  const v = state.view;
  renderSyncLine();
  if (v.project_error) setBanner("projectbanner", tHtml("projects.problem", { reason: problemText(v.project_error) }), "error");
  else setBanner("projectbanner", v.project_file_missing ? tHtml("projects.missing") : "", "quiet");
}

function renderOverview() {
  const v = state.view;
  $("overview").hidden = firstSync();
  $("periodkind").value = state.kind;
  $("trendmode").value = state.trend;
  $("periodlabel").textContent = periodText(v.period);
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

const periodText = (p) => (p.kind === "week" ? calendarWeek(p.first, p.last) : calendar(p.first, p.kind === "day" ? "full_day" : "full_month"));

function renderSyncLine() {
  const s = state.view?.sync;
  const el = $("syncline");
  if (!s) { el.textContent = state.unread ? "" : t("sync.loading"); return; }
  const live = state.tab === "wall" ? state.wall?.live : null; // the project board looks more often than a sync
  const last = fmtDateTime(Math.max(s.last_ok_at, live?.good_at ?? 0));
  el.textContent = [s.last_ok_at ? t("sync.last", { time: last }) : t("sync.waiting"), ...(state.syncing ? [t("sync.running")] : [])].join(" · ");
  el.title = t("sync.zone");
  el.classList.toggle("stale", !!(s.last_error || live?.error));
  if (s.last_error) {
    const reason = [].concat(s.last_error).map(problemText).join(t("common.clauses"));
    setBanner("banner", tHtml(s.last_ok_at ? "sync.failed" : "sync.failed_first", { time: fmtDateTime(s.last_attempt_at), reason, last: fmtDateTime(s.last_ok_at) }), "error");
  } else if (live?.error && s.last_ok_at) setBanner("banner", tHtml("sync.look_failed", { reason: problemText(live.error), last }), "error");
  else setBanner("banner", firstSync() ? tHtml("sync.first") : "", "info");
}

// What needs the owner: the questions as they were asked, then the longest waits.
function renderPriority() {
  const v = state.view, items = new Map(v.items.map((r) => [r.number, r]));
  // Only a new answer about a good sync may speak of now.
  const none = !v.sync.last_ok_at ? "none_known" : v.sync.last_error || state.unread ? "none_then" : "none_now";
  const group = (status, { sign, title, nothing, first, all, card }) => {
    const rows = v.priority[status], total = v.counts[status];
    if (!total) return `<p class="nothing">${tHtml(nothing[none])}</p>`;
    return `<article class="group ${status}"><h2><i class="sign st-${status}" aria-hidden="true">${sign}</i>${tHtml(title)}<small>${tHtml(total > rows.length ? first : all, { shown: rows.length, n: total })}</small></h2>` +
      rows.map((p) => {
        const r = items.get(p.number);
        return ticket({ number: r.number, bot: r.bot, status, since: r.status_since, overdue: p.overdue }, {
          fk: `priority|${r.number}`, now: v.now, tip: `#${r.number} ${ownText(r.title)}`, size: 36, decision: true, ...card(p, [botName(r.bot), projectNames(r)]),
        });
      }).join("") +
      (total > rows.length ? `<button class="btn" data-act="oldest:${status}" data-fk="all|${status}">${tHtml("wait.see_all")}</button>` : "") + "</article>";
  };
  $("priority").innerHTML = group("needs_you", {
    sign: "!", title: "decide.title", first: "decide.first", all: "decide.all",
    nothing: { none_now: "decide.none_now", none_then: "decide.none_then", none_known: "decide.none_known" },
    card: (p, by) => ({ text: p.question || p.title, by: p.questions > 1 ? [...by, tHtml("decide.questions", { n: p.questions })] : by }),
  }) + group("waiting", {
    sign: "Ⅱ", title: "wait.title", first: "wait.first", all: "wait.all",
    nothing: { none_now: "wait.none_now", none_then: "wait.none_then", none_known: "wait.none_known" },
    card: (p, by) => ({ text: p.title, by, sub: waitingReason(p.note) }),
  });
}

function renderCounts() {
  const c = state.view.counts, p = state.view.period;
  $("counters").innerHTML = counters({ ...c, closed: c.done + c.canceled }, state.view.week, (s) => (s === "closed" ? "cond:closed" : `oldest:${s}`));
  const link = (key, n, action) => safeHtml(n ? `<button class="link" data-act="${action}" data-fk="${action}">${tHtml(key, { n })}</button>` : tHtml(key, { n }));
  $("periodline").innerHTML = tHtml(c.unknown_open ? "period.line_unknown" : "period.line", {
    period: p.is_current ? t("period.current") : periodText(p), n: c.unknown_open,
    created: link("period.created", c.created, "cond:created"), done: link("period.done", c.done, "cond:closed:done"),
    canceled: link("period.canceled", c.canceled, "cond:closed:canceled"),
  });
}

function renderActivity() {
  const { days, activity } = state.view.week, bots = state.view.bots;
  const totals = days.map((_, i) => (!bots.length || bots.some((b) => activity[b][i] == null) ? null : bots.reduce((n, b) => n + activity[b][i], 0)));
  $("actsub").textContent = t("activity.about", { from: calendar(days[0], "day"), to: calendar(days.at(-1), "day") });
  $("heat").innerHTML = heatStrip(days, totals);
  $("roster").innerHTML = bots.map((b) => `<span role="img" aria-label="${esc(b)}" title="${esc(b)}">${face(b)}</span>`).join("");
  $("acttable").innerHTML = heatTable(days, bots, activity);
}

function renderNotices() {
  const { undelivered: u, stalled: s } = state.view.attention, hours = s.days * 24;
  $("noticeline").textContent = t("notice.line", { messages: t("notice.messages", { n: u.count }), quiet: t("notice.quiet", { hours, n: s.count }) });
  $("notices").innerHTML = (u.count
    ? `<ul>${u.rows.map((r) => `<li>${botTag(r.bot)} <small>${esc(fmtDateTime(r.created_at))}&emsp;${esc(r.type || t("notice.type_unknown"))}</small></li>`).join("")}</ul>` +
      `<small>${tHtml("notice.about")}</small>`
    : `<small>${tHtml("notice.none")}</small>`) +
    (s.count ? `<p><button class="btn" data-act="cond:stalled" data-fk="cond:stalled">${tHtml("notice.show", { n: s.count })}</button> <small>${tHtml("notice.oldest", { time: fmtDur(s.max_age) })}</small></p>` : "");
}

function renderFilters() {
  const v = state.view;
  const projects = [...new Set(v.items.flatMap((r) => r.projects))].sort((a, b) => (a === NO_PROJECT) - (b === NO_PROJECT) || a.localeCompare(b));
  if (!projects.includes(state.project)) state.project = ""; // renamed or removed in projects.ini
  fillSelect("fbot", [["", t("filter.all_bots")], ...v.bots.map((b) => [b, b])], state.bot);
  fillSelect("fproject", [["", t("filter.all_projects")], ...projects.map((p) => [p, projectName(p)])], state.project);
  fillSelect("fstatus", [["open", t("filter.open")], ["all", t("filter.all_statuses")], ...MATRIX.map((s) => [s, statusName(s)])], state.status);
  const chip = $("condchip");
  chip.hidden = !state.cond;
  if (state.cond) chip.innerHTML = `${esc(condLabel(state.cond))}<button class="link" data-act="uncond" data-fk="uncond" aria-label="${tHtml("filter.remove")}">×</button>`;
}

function condLabel(c) {
  const period = periodText(state.view.period);
  if (c.type === "created") return t("filter.created", { period });
  if (c.type === "closed") return t("filter.ended", { period, status: statusName(c.status || "closed") });
  return t("filter.quiet", { hours: state.view.attention.stalled.days * 24 });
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
  $("listcount").textContent = number(rows.length);
  for (const b of document.querySelectorAll("[data-sort]")) {
    const on = b.dataset.sort === state.sort.key, up = state.sort.dir > 0;
    b.querySelector("i").textContent = on ? (up ? "↑" : "↓") : "";
    b.closest("th").setAttribute("aria-sort", on ? (up ? "ascending" : "descending") : "none");
  }
  $("listtable").hidden = !slice.length;
  $("listempty").innerHTML = slice.length ? "" : feedback(6, tHtml("list.empty"), "", `<button class="btn" data-act="clear" data-fk="list|clear">${tHtml("common.clear")}</button>`);
  $("rows").innerHTML = slice.map((r) => {
    const dur = r.open ? fmtDur(r.status_since == null ? null : now - r.status_since)
      : r.closed_at == null ? t("list.closed_unknown") : t("list.closed", { date: fmtDate(r.closed_at) });
    const fk = `list|${r.number}`;
    return `<tr><td>${pill(r.status)}</td><td class="title">${openButton(r.number, fk, r.title, `#${r.number} ${ownText(r.title)}`)}</td><td>${botTag(r.bot)}</td><td class="project">${projectNames(r)}</td>` +
      `<td data-label="${tHtml("list.created")}">${esc(fmtDate(r.created_at))}</td><td data-label="${tHtml("list.activity")}">${esc(fmtDateTime(r.last_activity_at))}</td><td>${esc(dur)}</td><td class="prs">${r.prs.map(prLink).join(" ") || '<span class="none">—</span>'}</td></tr>`;
  }).join("");
  const from = rows.length ? state.page * PAGE_SIZE + 1 : 0, to = Math.min(rows.length, (state.page + 1) * PAGE_SIZE);
  const page = (n, name, key, off) => `<button class="btn" data-page="${n}" data-fk="page|${name}"${off ? " disabled" : ""}>${tHtml(key)}</button>`;
  $("pages").innerHTML = page(state.page - 1, "previous", "list.previous", state.page === 0) + page(state.page + 1, "next", "list.next", state.page >= pages - 1) +
    `<small>${tHtml("list.range", { from, to, n: rows.length, page: state.page + 1, pages })}</small>`;
}

function renderMatrix(id, data, key) {
  const v = state.view, LIMIT = 8;
  let shown = data;
  if (key === "project" && data.length > LIMIT && !state.projAll) {
    shown = data.slice(0, LIMIT);
    const other = data.find((m) => m.name === NO_PROJECT);
    if (other && !shown.includes(other)) shown.push(other); // keep it visible
  }
  const label = (m) => (key === "bot" ? m.name : projectName(m.name));
  const cell = (m, s) => {
    const n = m.cells[s];
    if (!n) return '<td><span class="none">—</span></td>';
    return `<td><button class="link" data-act="cell:${key}:${s}" data-name="${esc(m.name)}" data-fk="${esc(`cell|${key}|${s}|${m.name}`)}" aria-label="${tHtml("matrix.filter", { name: label(m), status: statusName(s), n })}">${number(n)}</button></td>`;
  };
  $(id).innerHTML = `<caption>${v.period.is_current ? tHtml("matrix.note_current") : tHtml("matrix.note", { period: periodText(v.period) })}</caption>` +
    `<thead><tr><th scope="col">${tHtml("matrix.name")}</th>${MATRIX.map((s) => `<th scope="col">${esc(statusName(s))}</th>`).join("")}</tr></thead><tbody>` +
    shown.map((m) => `<tr><th scope="row">${key === "bot" ? botTag(m.name) : projectHtml(m.name)}</th>${MATRIX.map((s) => cell(m, s)).join("")}</tr>`).join("") +
    (data.length ? "" : `<tr><td colspan="7">${tHtml("matrix.empty")}</td></tr>`) + "</tbody>";
  if (key === "project") {
    $("projmore").innerHTML = data.length > LIMIT ? `<button class="more" data-act="projects" data-fk="projects" aria-expanded="${state.projAll}">${state.projAll ? tHtml("common.less") : tHtml("matrix.all_projects", { n: data.length })}</button>` : "";
  }
}

function renderTrend() {
  const { trend, bots } = state.view;
  const total = (o) => Object.values(o).reduce((a, b) => a + b, 0);
  const months = state.trend === "months6";
  const buckets = trend.buckets.map((b) => ({ ...b, label: calendar(b.date, months ? "month" : "day"), tick: calendar(b.date, months ? "month" : "tick"),
    created: b.covered ? total(b.opened) : null, done: b.covered ? total(b.closed) : null }));
  const range = months ? t("trend.months") : state.trend === "weeks8" ? t("trend.weeks_from_monday")
    : state.kind === "day" ? t("trend.week") : t("trend.range", { from: buckets[0].label, to: buckets.at(-1).label });
  $("trendsub").textContent = t("trend.about", { range });
  $("chart").innerHTML = trendBars(buckets);
  const past = buckets.filter((b) => !b.future);
  $("trendtable").innerHTML = `<table class="matrix"><thead><tr><th scope="col">${tHtml("trend.period")}</th><th scope="col">${tHtml("trend.created")}</th><th scope="col">${esc(statusName("closed"))}</th>${bots.map((n) => `<th scope="col">${own(n)}</th>`).join("")}</tr></thead><tbody>` +
    past.map((b) => `<tr><th scope="row">${esc(b.label)}</th>` + (b.covered
      ? `<td>${number(b.created)}</td><td>${number(b.done)}</td>${bots.map((n) => `<td>${tHtml("trend.pair", { created: b.opened[n] || 0, closed: b.closed[n] || 0 })}</td>`).join("")}</tr>`
      : `<td colspan="${bots.length + 2}">${tHtml("chart.no_data")}</td></tr>`)).join("") + `</tbody></table><small>${tHtml("trend.pair_note")}</small>`;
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
// textContent; the only HTML strings are face(), pill() and the escaped botName() and projectLink().
// Item text goes through renderMarkdown() (static/markdown.js), which also
// builds DOM nodes only; richText() is the plain-text fallback.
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
  let box;
  try { box = renderMarkdown(ownText(text)); } catch (e) { box = plainText(ownText(text)); }
  box.lang = textLanguage(text);
  return box;
}

// The words of outside on their own, such as a name.
function ownNode(tag, cls, text) {
  const n = node(tag, cls, ownText(text));
  n.lang = textLanguage(text);
  return n;
}

const missing = (key, values) => node("div", "unknown", t(key, values));
const absent = (synced) => missing(synced ? "item.gone" : "item.not_synced");
const textOr = (text, synced) => (text == null ? absent(synced) : text === "" ? missing("item.not_filled_in") : richText(text));
const authorNode = (tag, e) => (e.actor_kind === "owner" ? node(tag, null, t("item.owner")) : e.author ? ownNode(tag, null, e.author) : node(tag, null, t("common.unknown")));

function section(title, ...children) {
  const sec = node("section");
  sec.append(node("h3", null, title), ...children);
  return sec;
}

function renderItemBody(c) {
  const body = $("itembody");
  body.replaceChildren();
  const synced = !!c.content_synced;
  if (!synced) body.append(node("p", "hint", t("item.later")));
  body.append(section(t("item.description"), textOr(c.description, synced)), section(t("item.done_means"), textOr(c.done_means, synced)));

  let links;
  if (c.links == null) links = absent(synced);
  else if (!c.links.length) links = missing("item.no_links");
  else {
    links = node("ul", "links");
    for (const l of c.links) {
      const li = node("li");
      const link = extLink(l.url, ownText(l.label));
      link.lang = textLanguage(l.label);
      li.append(node("span", "kind", l.kind === "pr" ? "PR" : l.kind || t("item.link")), link);
      if (l.state) li.append(node("small", null, l.state));
      links.append(li);
    }
  }
  body.append(section(t("item.links"), links));

  const evs = c.events || [];
  const partial = evs.length && evs[0].kind !== "made";
  const hist = evs.filter((e) => e.kind === "made" || e.kind === "status");
  const tl = node("ol", "timeline");
  if (partial) tl.append(node("li", "unknown", t("item.earlier_gone")));
  for (const e of hist) {
    const li = node("li");
    const what = e.kind === "made" ? t("item.made", { status: statusName(e.to_status) }) : t("item.changed", { from: statusName(e.from_status), to: statusName(e.to_status) });
    li.append(node("time", null, fmtDateTime(e.at)), node("b", null, what), authorNode("small", e));
    if (e.text) li.append(richText(e.text));
    tl.append(li);
  }
  body.append(section(t("item.history"), hist.length || partial ? tl : absent(synced)));

  const comments = evs.filter((e) => e.kind === "commented");
  const cl = node("ol", "comments");
  for (const e of comments) {
    const li = node("li");
    const head = node("div", "who");
    head.append(authorNode("b", e), node("time", null, fmtDateTime(e.at)));
    li.append(head);
    if (e.text == null) li.append(missing("item.gone"));
    else if (e.text || !e.images?.length) li.append(richText(e.text));
    if (e.images_unread) li.append(missing("picture.unread", { n: e.images_unread }));
    if (e.images?.length) li.append(commentPictures(e));
    cl.append(li);
  }
  body.append(section(t("item.comments", { n: comments.length }), comments.length ? cl : missing(partial ? "item.comments_gone" : "item.no_comments")));
}

// The window as it is: the row of the list, and the content once it is here, or that it failed.
let itemRequests = 0, shownItem = null;
async function openItem(n) {
  const row = state.view?.items.find((x) => x.number === n);
  if (!row) return;
  const mine = ++itemRequests;
  if (!dialog.open) { lastFocus = document.activeElement; dialog.showModal(); }
  history.replaceState(null, "", `#item-${n}`);
  forgetPictures();
  shownItem = { row, content: null, failed: false, unfolded: new Set() }; // unfolded: comments that show all their pictures
  renderItem();
  $("itemclose").focus();
  $("itemreading").scrollTop = 0;
  const news = {};
  try { news.content = await getJson(`/api/item/${n}`); } catch (e) { news.failed = true; }
  if (mine !== itemRequests || !dialog.open) return; // another item was opened meanwhile
  Object.assign(shownItem, news);
  renderItemContent();
}

function renderItem() {
  const { row: r } = shownItem;
  $("itemnum").textContent = `#${r.number}`;
  $("itemface").innerHTML = face(r.bot, 36);
  $("itemstatus").innerHTML = pill(r.status);
  $("itemtitle").textContent = ownText(r.title);
  $("itemtitle").lang = textLanguage(r.title);
  const closed = r.closed_at == null && r.open ? "—" : fmtDateTime(r.closed_at);
  const projects = state.view.project_error ? projectNames(r) : r.projects.map((p) => projectLink(p, `dialog|${p}`)).join(tHtml("common.names"));
  $("itemmeta").innerHTML = `${botName(r.bot)} · ${projects}<br><small>${tHtml("item.dates", { created: fmtDateTime(r.created_at), closed })}</small>`;
  renderItemContent();
}

function renderItemContent() {
  const { content, failed } = shownItem;
  if (content) renderItemBody(content);
  else $("itembody").replaceChildren(failed ? node("p", "warn", t("item.unreadable")) : missing("item.loading"));
}

for (const id of ["itemclose", "itemdone"]) $(id).onclick = () => dialog.close();
dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); }); // backdrop
dialog.addEventListener("close", () => {
  if (!dialog.open) forgetPictures(); // this comes late: another item may be open already, which did it itself
  if (location.hash.startsWith("#item-")) history.replaceState(null, "", location.pathname + location.search);
  if (lastFocus?.isConnected) lastFocus.focus();
  else focusKey(lastFocus?.dataset.fk); // the page was redrawn meanwhile
});
function openFromHash() {
  const m = /^#item-(\d+)$/.exec(location.hash);
  if (m && state.view) openItem(+m[1]);
}
window.addEventListener("hashchange", openFromHash);

applyWords();
applyTheme();
setUpLanguageMenu(switchLanguage);
setUpPictures();
$("theme").onclick = switchTheme;
renderSyncLine();
showPane();
loadView().then(() => { openFromHash(); syncNow(); lookForNews(); });
setInterval(() => { if (!document.hidden) loadView(); }, 60000);
setInterval(lookForNews, LOOK_EVERY);
