"use strict";
// The settings page: which projects the other pages show. Only this page asks for /api/settings, whose
// answer names what is hidden. What is drawn is always what the server has. A change is sent at once
// and drawn when it is stored, so nothing here can look switched that is not.

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
const ALL = "all", NONE = "none"; // the view that hides nothing; the filter for projects without a group
const MAX_NAME = 40;

const state = {
  doc: null, base: null, problem: null, projectError: null, leftOut: {}, items: {}, syncedAt: null, zone: undefined, // from the server
  unread: false,  // the settings could not be loaded
  busy: false, saved: true, failed: null, // failed: { problem, again }, the last change was not stored
  open: { view: false, projects: false }, view: null, // the view whose contents are shown
  query: "", filter: "", picked: new Set(), unfolded: new Set(), // the projects whose merged ones are listed
};

// ---------------------------------------------------------------- the server
async function ask(options = {}) {
  const res = await fetch("/api/settings", { ...options, signal: AbortSignal.timeout(20000) });
  const body = await res.json();
  if (!res.ok) throw Object.assign(new Error(), { problem: body.error });
  return body;
}

function take(answer) {
  const { settings, base, problem, project_error, left_out, items, synced_at, zone } = answer;
  Object.assign(state, { doc: settings, base, problem, projectError: project_error, leftOut: left_out, items, syncedAt: synced_at, unread: false });
  try { new Intl.DateTimeFormat("en-US", { timeZone: zone }); state.zone = zone; } catch (e) { state.zone = undefined; }
  if (!state.view || !viewOf(state.doc, state.view)) state.view = state.doc.active;
  if (state.filter && state.filter !== NONE && !state.doc.groups.some((g) => g.id === state.filter)) state.filter = "";
  const listed = new Set(rows(state.doc).map((p) => p.id));
  state.picked = new Set([...state.picked].filter((id) => listed.has(id)));
}

let turn = 0; // a load that is overtaken by a change is not drawn
async function load() {
  const mine = ++turn;
  let answer = null;
  try { answer = await ask(); } catch (e) { /* said below */ }
  if (mine !== turn) return;
  if (answer) take(answer);
  else state.unread = true;
  draw();
}

// The other pages empty themselves and load again. They get no reason and no name.
const others = new BroadcastChannel("dashboard.settings");
others.onmessage = () => { // from the settings page in another tab
  if (state.busy) return;
  closeDialog();
  load();
};

const sendable = (doc) => ({ ...doc, projects: doc.projects.map(({ id, group, into }) => ({ id, group, into })) });
const request = (doc, more) => ask({ method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ base: state.base, settings: sendable(doc), ...more }) });

// change(doc) gets a copy of the settings. Returns null when it is stored, else what is wrong.
async function save(change, more = {}) {
  if (state.busy || !state.doc) return { code: "busy" };
  const doc = structuredClone(state.doc), before = state.base;
  change(doc);
  turn += 1;
  Object.assign(state, { busy: true, failed: null });
  draw();
  let problem = null;
  try {
    take(await request(doc, more));
  } catch (e) {
    problem = e.problem ?? { code: "no_answer" };
  }
  others.postMessage("changed"); // also when nobody knows whether it is stored
  if (problem?.code === "no_answer" || problem?.code === "settings_changed") {
    try {
      const now = await ask();
      if (now.base !== before) {
        take(now);
        problem = JSON.stringify(sendable(now.settings)) === JSON.stringify(sendable(doc)) ? null : { code: "settings_changed" };
      }
    } catch (e) { /* the change can be tried again */ }
  }
  state.busy = false;
  state.saved = !problem;
  if (problem) state.failed = { problem, again: problem.code === "settings_changed" ? null : () => saveHere(change, more) };
  draw();
  return problem;
}
const saveHere = (change, more) => { save(change, more); };

// What the server says a change would do, without storing it: { answer } or { problem }.
async function preview(change) {
  const doc = structuredClone(state.doc);
  change(doc);
  try {
    return { answer: await request(doc, { try: true }) };
  } catch (e) {
    return { problem: e.problem ?? { code: "no_answer" } };
  }
}

const reason = (problem) => (has(`server.${problem.code}`) ? problemText(problem) : t("settings.no_answer"));

// ---------------------------------------------------------------- what the settings say
const viewOf = (doc, id) => (id === ALL ? { ...doc.all, id: ALL, name: null } : doc.views.find((v) => v.id === id));
const viewName = (view) => view.name ?? t("settings.all");
const viewHtml = (view) => (view.name === null ? tHtml("settings.all") : own(view.name));
const groupHtml = (doc, id) => { const g = doc.groups.find((x) => x.id === id); return g ? own(g.name) : tHtml("settings.no_group"); };
// A project that is gone from Orca and projects.ini is kept in the file and not listed. Merged ones stand with their project.
const rows = (doc) => doc.projects.filter((p) => !p.into && (p.now || doc.projects.some((other) => other.into === p.id && other.now)));
const inGroup = (doc, id) => rows(doc).filter((p) => p.group === id);
const isShown = (view, p) => view.id === ALL || (view.groups.includes(p.group) && !view.hidden.includes(p.id));

// What a change of the settings shows or hides in the views: [{ view, more: [project], less: [project] }]
function visibleChange(before, after) {
  return before.views.map((view) => {
    const now = viewOf(after, view.id), was = new Set(rows(before).filter((p) => isShown(view, p)).map((p) => p.id));
    const is = new Set(now ? rows(after).filter((p) => isShown(now, p)).map((p) => p.id) : []);
    return { view, more: rows(after).filter((p) => is.has(p.id) && !was.has(p.id)), less: rows(before).filter((p) => was.has(p.id) && !is.has(p.id)) };
  }).filter((c) => c.more.length || c.less.length);
}

function newId() {
  return Array.from(crypto.getRandomValues(new Uint8Array(12)), (n) => (n % 36).toString(36)).join("");
}
// As the server wants a name: composed, one kind of space, nothing that cannot be seen.
const cleanName = (text) => text.normalize("NFC").replace(/[\s\p{Z}]+/gu, " ").replace(/\p{C}/gu, "").replace(/ +/g, " ").trim().normalize("NFC");
const sameName = (a, b) => a.toUpperCase().toLowerCase() === b.toUpperCase().toLowerCase();

// ---------------------------------------------------------------- drawing
// The focus stays on what has the same data-fk, also when it was drawn anew.
function put(id, html) {
  const el = $(id), active = el.contains(document.activeElement) ? document.activeElement : null, fk = active?.dataset.fk;
  const at = active?.selectionStart;
  el.innerHTML = html;
  el.hidden = !html;
  if (active) focusKey(fk, at);
}
function focusKey(fk, at) {
  const el = fk && [...document.querySelectorAll("[data-fk]")].find((x) => x.dataset.fk === fk);
  (el || $("pagetitle")).focus({ preventScroll: true });
  if (el && at != null && el.type === "search") el.setSelectionRange(at, at);
}

const icon = { open: '<svg class="arrow" viewBox="0 0 12 8" aria-hidden="true"><path d="m1 2 5 4 5-4"/></svg>',
  close: '<svg class="arrow" viewBox="0 0 12 8" aria-hidden="true"><path d="m1 6 5-4 5 4"/></svg>',
  check: '<span class="check" aria-hidden="true">✓</span> ' };
const off = () => (state.busy ? ' aria-disabled="true"' : "");
const button = (kind, act, html, { id = "", more = "" } = {}) =>
  `<button type="button" class="${kind}" data-act="${act}" data-id="${esc(id)}" data-fk="${esc(`${act}|${id}`)}"${more}${off()}>${html}</button>`;
const select = (act, id, label, options, value, more = "") =>
  `<span class="pick"><select data-change="${act}" data-id="${esc(id)}" data-fk="${esc(`${act}|${id}`)}" aria-label="${esc(label)}"${more}>` +
  options.map(([v, name]) => `<option value="${esc(v)}"${v === value ? " selected" : ""}>${esc(name)}</option>`).join("") + "</select></span>";

function draw() {
  $("syncline").textContent = state.syncedAt == null ? "" : t("sync.last", { time: moment(state.syncedAt, "time", state.zone) });
  const saved = !state.doc || state.problem || state.unread ? "" : state.busy ? t("settings.saving") : state.saved ? `✓ ${t("settings.saved")}` : "";
  if ($("saved").textContent !== saved) $("saved").textContent = saved; // a screen reader says it only when it is news
  drawBanner();
  const ready = state.doc && !state.problem;
  put("switch", ready ? switchHtml() : "");
  put("view", ready ? sectionHtml("view", tHtml("settings.contents"), viewBodyHtml) : "");
  put("projects", ready ? sectionHtml("projects", tHtml("settings.projects"), projectsBodyHtml, waitingHtml) : "");
}

function drawBanner() {
  const box = (html, action = "", kind = "error") => `<div class="feedback ${kind}" role="alert"><span>${html}</span>${action && `<span class="actions">${action}</span>`}</div>`;
  let html = "";
  if (state.unread) html = box(tHtml("settings.unread"), button("btn", "reload", tHtml("settings.retry")));
  else if (state.problem) {
    html = box(`${esc(reason(state.problem))}<br>${tHtml("settings.nothing_shown")}`,
      button("btn", "reload", tHtml("settings.read_again")) + button("btn", "startover", tHtml("settings.start_over")));
  } else if (state.projectError) html = box(tHtml("settings.ini", { reason: reason(state.projectError) }));
  if (state.failed && !$("ask").open) {
    const { problem, again } = state.failed;
    html += again ? box(tHtml("settings.not_saved", { reason: reason(problem) }), button("btn", "again", tHtml("settings.retry")) + button("btn", "discard", tHtml("settings.discard")))
      : box(`${esc(reason(problem))}${tHtml("settings.once_more")}`, button("btn", "discard", tHtml("settings.understood")));
  }
  if ($("banner").dataset.html === html) return; // said once
  $("banner").dataset.html = html;
  put("banner", html);
}

// The check mark is always that of the server. The arrows only move the focus: to pass "All" must not show
// everything for a moment. That is the pattern of a radio group in a toolbar, and so it is named.
function switchHtml() {
  const views = [viewOf(state.doc, ALL), ...state.doc.views];
  return `<h2 id="switchtitle">${tHtml("settings.switch")}</h2><div role="toolbar" aria-labelledby="switchtitle"><div class="choices" role="radiogroup" aria-labelledby="switchtitle">` +
    views.map((v) => {
      const on = v.id === state.doc.active;
      return button("choice", "switch", (on ? icon.check : "") + viewHtml(v), { id: v.id, more: ` role="radio" aria-checked="${on}" tabindex="${on ? 0 : -1}"` });
    }).join("") + "</div></div>";
}

// A closed section holds nothing: no name, no number and no tip of what is in it.
function sectionHtml(name, title, body, aside = () => "") {
  const open = state.open[name];
  return `<div class="cardhead"><h2 id="${name}title">${title}</h2>${open ? aside() : ""}` +
    `<button type="button" class="flat" data-act="section" data-id="${name}" data-fk="section|${name}" id="${name}button" aria-expanded="${open}" aria-controls="${name}body" aria-labelledby="${name}button ${name}title">` +
    `${tHtml(open ? "settings.close" : "settings.open")} ${icon[open ? "close" : "open"]}</button></div>${open ? `<div id="${name}body">${body()}</div>` : ""}`;
}

function viewBodyHtml() {
  const { doc } = state, view = viewOf(doc, state.view), all = view.id === ALL;
  const shown = rows(doc).filter((p) => isShown(view, p)).length, left = state.leftOut[view.id] ?? 0;
  const alone = all ? 0 : rows(doc).filter((p) => view.groups.includes(p.group) && view.hidden.includes(p.id)).length;
  const line = (html) => `<p class="hint">${html}</p>`;
  let html = `<div class="row">${button("flat", "addview", `＋ ${tHtml("settings.add_view")}`)}${doc.views.length ? button("flat", "manageviews", tHtml("settings.manage_views")) : ""}`;
  if (doc.views.length) {
    html += `<span class="push">${select("view", "", t("settings.which_view"), [ALL, ...doc.views.map((v) => v.id)].map((id) => [id, viewName(viewOf(doc, id))]), view.id)}</span>`;
  }
  html += `</div><hr><div class="cardhead"><h3>${viewHtml(view)}</h3><small>${tHtml("settings.shows", { n: shown })}</small></div>`;
  if (view.id !== doc.active) html += line(tHtml("settings.not_in_use", { name: viewName(view) }));
  if (all) html += line(tHtml("settings.all_shows"));
  else {
    html += line(tHtml(doc.groups.length ? "settings.choose_groups" : "settings.no_groups_yet"));
    html += `<div class="choices">${doc.groups.map((g) => {
      const on = view.groups.includes(g.id);
      return button("choice", "group", `${on ? icon.check : ""}${own(g.name)} <span class="count">${number(inGroup(doc, g.id).length)}</span>`, { id: g.id, more: ` aria-pressed="${on}"` });
    }).join("")}</div>`;
    if (alone) html += line(tHtml("settings.hidden_alone", { n: alone }));
    html += `<p class="notice">${tHtml("settings.what_is_hidden")}</p>`;
    if (left) html += line(tHtml("settings.left_out", { n: left }));
  }
  const toggle = (name, title, hint) => `<div class="setting"><div><span id="${name}label">${tHtml(title)}</span><small id="${name}hint">${tHtml(hint)}</small></div>` +
    button("toggle", "toggle", "<i></i>", { id: name, more: ` role="switch" aria-checked="${view[name]}" aria-labelledby="${name}label" aria-describedby="${name}hint"` }) + "</div>";
  return html + toggle("pictures", "settings.pictures", "settings.pictures_hint") + toggle("recent", "settings.recent", "settings.recent_hint");
}

// ---------------------------------------------------------------- the list of projects
const isNew = (p) => p.group === null && state.doc.groups.length > 0;
const waiting = () => (state.doc.groups.length ? rows(state.doc).filter((p) => p.group === null).length : 0);
const waitingHtml = () => (waiting() ? button("flat new", "waiting", tHtml("settings.waiting", { n: waiting() })) : "");

const isFiltered = () => !!(state.query.trim() || state.filter);
function found() {
  const words = state.query.normalize("NFKC").toLowerCase().trim();
  return rows(state.doc).filter((p) => (!state.filter || (p.group ?? NONE) === state.filter) &&
    [p, ...parts(p)].some((x) => x.name.normalize("NFKC").toLowerCase().includes(words)));
}
const parts = (p) => state.doc.projects.filter((x) => x.into === p.id && x.now);

function projectsBodyHtml() {
  const { doc } = state, groups = [...doc.groups.map((g) => [g.id, g.name]), [NONE, t("settings.no_group")]];
  return `<p class="hint">${tHtml("settings.for_all_views")}</p><div class="row">` +
    `<input type="search" data-fk="search" value="${esc(state.query)}" placeholder="${esc(t("settings.search"))}" aria-label="${esc(t("settings.search"))}">` +
    select("filter", "", t("settings.filter"), [["", t("settings.all_groups")], ...groups], state.filter) +
    `<span class="push row">${doc.groups.length ? button("flat", "managegroups", tHtml("settings.manage_groups")) : ""}${button("flat", "addgroup", `＋ ${tHtml("settings.add_group")}`)}</span></div>` +
    `<div id="list">${listHtml()}</div>`;
}

function listHtml() {
  const { doc, picked } = state, list = found(), view = viewOf(doc, state.view);
  let html = doc.groups.length ? "" : `<p class="notice">${tHtml("settings.first_a_group")}</p>`;
  const some = isFiltered() && list.length && !list.every((p) => picked.has(p.id));
  if (some) html += `<p>${button("flat", "pickall", tHtml("settings.pick_found", { n: list.length }))}</p>`;
  if (picked.size) {
    html += `<div class="notice bar"><span>${tHtml("settings.picked", { n: picked.size })}</span>${button("flat", "unpick", tHtml("settings.unpick"))}<span class="push row">` +
      select("movepicked", "", t("settings.move"), [["", t("settings.move")], ...groupOptions()], "", doc.groups.length ? off() : " disabled") +
      (picked.size === 2 ? button("round-btn main", "merge", tHtml("settings.merge")) : "") + "</span></div>";
  }
  if (!list.length) return `${html}<p class="hint">${tHtml(rows(doc).length ? "settings.nothing_found" : "settings.no_projects")}</p>`;
  if (view.id !== ALL) html += `<p class="hint">${tHtml("settings.whose_state", { name: viewName(view) })}</p>`;
  return `${html}<ul class="projects">${list.map((p) => rowHtml(p, view)).join("")}</ul>`;
}
const groupOptions = () => [...state.doc.groups.map((g) => [g.id, g.name]), [NONE, t("settings.no_group")]];

function rowHtml(p, view) {
  const shown = isShown(view, p), name = ownText(p.name);
  const values = { project: name, view: viewName(view) };
  let sight;
  if (view.id === ALL) sight = "";
  else if (!view.groups.includes(p.group)) sight = `<span class="sight">${tHtml("settings.hidden_with_group")}</span>`;
  else {
    sight = button(`flat sight${shown ? "" : " hiding"}`, "sight", tHtml(shown ? "settings.shown" : "settings.hidden"),
      { id: p.id, more: ` aria-label="${esc(t(shown ? "settings.shown_long" : "settings.hidden_long", values))}"` });
  }
  const merged = parts(p), open = state.unfolded.has(p.id);
  const unfold = merged.length ? button("flat", "unfold", `${tHtml("settings.merged", { n: merged.length })} ${icon[open ? "close" : "open"]}`,
    { id: p.id, more: ` aria-expanded="${open}" aria-label="${esc(t("settings.merged_into", { n: merged.length, project: name }))}"` }) : "";
  const list = merged.length && open ? `<ul class="merged">${merged.map((x) => `<li><span class="name">${own(x.name)}</span>` +
    `${button("flat", "separate", tHtml("settings.separate"), { id: x.id, more: ` aria-label="${esc(t("settings.separate_long", { name: ownText(x.name) }))}"` })}</li>`).join("")}</ul>` : "";
  return `<li data-project="${esc(p.id)}"><label class="name"><input type="checkbox" data-change="pick" data-id="${esc(p.id)}" data-fk="pick|${esc(p.id)}"${state.picked.has(p.id) ? " checked" : ""}>${own(p.name)}` +
    `${isNew(p) ? ` <small class="new">${tHtml("settings.new")}</small>` : ""}${p.unsure ? ` <small class="new">${tHtml("settings.unsure")}</small>` : ""}</label>${unfold}` +
    `<span class="rowend">${select("move", p.id, t("settings.group_of", { project: name }), groupOptions(), p.group ?? NONE, state.doc.groups.length ? off() : " disabled")}${sight}</span>${list}</li>`;
}

// ---------------------------------------------------------------- the dialog
let inDialog = false, dialogDone = null, dialogBack = null, dialogWaiting = "", returnTo = null;

// done() is called by the main button and returns what is wrong, or null to close. waiting is said meanwhile.
function openDialog({ title, body, action, done, danger = false, back = null, waiting = t("settings.saving") }) {
  const dialog = $("ask");
  if (!dialog.open) returnTo = document.activeElement?.dataset.fk;
  inDialog = true;
  dialogDone = done ?? null;
  dialogBack = back;
  dialogWaiting = waiting;
  dialog.innerHTML = `<form class="dlg" novalidate><div class="dtop"><h2 id="asktitle">${title}</h2><button type="button" class="flat" data-close aria-label="${esc(t("item.close"))}">✕</button></div>` +
    `<div class="dbody">${body}</div><p class="warn" role="alert" id="askproblem"></p>` +
    `<div class="dfoot">${back ? `<button type="button" class="flat" data-back>${tHtml("settings.back")}</button>` : ""}<button type="button" class="round-btn" data-close data-fk="cancel">${tHtml(done ? "settings.cancel" : "item.close")}</button>` +
    `${done ? `<button class="round-btn main${danger ? " danger" : ""}" data-fk="done">${action}</button>` : ""}</div></form>`;
  if (!dialog.open) dialog.showModal();
  (dialog.querySelector("input, select, [data-start]") ?? dialog.querySelector("[data-fk=cancel]")).focus();
}

async function finishDialog() {
  const dialog = $("ask"), main = dialog.querySelector("[data-fk=done]"), done = dialogDone;
  if (!done || state.busy || main.hasAttribute("aria-disabled")) return;
  $("askproblem").textContent = "";
  main.textContent = dialogWaiting;
  main.setAttribute("aria-disabled", "true");
  const problem = await done(() => dialogDone === done); // whether it is still asked
  if (dialogDone !== done) return; // closed or another one by now
  if (!problem || problem.code === "settings_changed") return closeDialog();
  main.removeAttribute("aria-disabled");
  main.textContent = t("settings.retry");
  $("askproblem").textContent = problem.text ?? t("settings.not_saved", { reason: reason(problem) });
}

function closeDialog() {
  $("ask").close();
  afterDialog();
}
$("ask").addEventListener("close", afterDialog); // Escape; it comes late, when another one may be open already
function afterDialog() {
  if (!inDialog || $("ask").open) return;
  inDialog = false;
  dialogDone = dialogBack = null;
  $("ask").replaceChildren();
  if (state.failed?.again) Object.assign(state, { failed: null, saved: true }); // it said so itself, and was given up
  draw(); // what was not stored is said on the page now
  focusKey(returnTo);
}

function changesHtml(changes) {
  if (!changes.length) return "";
  const list = (key, view, projects) => (projects.length ? `<li class="${key === "settings.more" ? "warn-soft" : ""}">${tHtml(key, { view: viewName(view), projects: names(projects.map((p) => ownText(p.name))) })}</li>` : "");
  return `<ul class="changes">${changes.map((c) => list("settings.more", c.view, c.more) + list("settings.less", c.view, c.less)).join("")}</ul>`;
}

// Asks first when a view would show or hide other projects than now.
function saveAndSay(change, title, action, after = () => {}) {
  const doc = structuredClone(state.doc);
  change(doc);
  const changes = visibleChange(state.doc, doc);
  const run = async () => {
    const problem = await save(change);
    if (!problem) { after(); draw(); }
    return problem;
  };
  if (!changes.length) return void run();
  openDialog({ title, body: changesHtml(changes), action, done: run });
}

// ---------------------------------------------------------------- merging and separating
const nameOf = (id) => ownText(state.doc.projects.find((p) => p.id === id).name);
const itemsOf = (id) => state.items[id] ?? 0;

// What it does to the views. hiding(view) says that a project is hidden there now, or nothing.
function effectsHtml(changes, hiding) {
  return state.doc.views.map((view) => {
    const c = changes[view.id], values = { view: view.name };
    const line = (n, key, kind) => (n ? `<li class="${kind}">${hiding(view, key)}${tHtml(key, { ...values, n })}` : "");
    const more = line(c.more, "settings.items_more", "warn-soft"), less = line(c.less, "settings.items_less", "");
    return (more && `${more}${c.shared ? tHtml("settings.items_shared", { n: c.shared }) : ""}</li>`) + (less && `${less}</li>`) +
      (c.notes_more ? `<li class="warn-soft">${tHtml("settings.notes_more", { ...values, n: c.notes_more })}</li>` : "") +
      (c.notes_less ? `<li>${tHtml("settings.notes_less", { ...values, n: c.notes_less })}</li>` : "");
  }).join("");
}
const changesList = (html) => (html ? `<ul class="changes">${html}</ul>` : `<p>${tHtml("settings.no_view_changes")}</p>`);

// The server has other settings than this page, so the question cannot be asked any more.
function askAgain(problem) {
  if (problem.code === "settings_changed") {
    Object.assign(state, { failed: { problem, again: null }, saved: false });
    load();
  }
  return { ...problem, text: reason(problem) };
}

function chooseMerge(ids, into = ids[0]) {
  const from = ids.find((id) => id !== into), title = tHtml("settings.merge");
  const label = (id) => `${nameOf(id)} · ${ownText(state.doc.groups.find((g) => g.id === state.doc.projects.find((p) => p.id === id).group)?.name ?? t("settings.no_group"))} · ${t("settings.items", { n: itemsOf(id) })}`;
  openDialog({
    title, action: `${tHtml("settings.preview")} →`, waiting: t("settings.counting"),
    body: `<p class="hint">${tHtml("settings.merge_which")}</p><div class="notice pair"><span>${tHtml("settings.merge_from")}</span><span>${own(nameOf(from))} <small>${tHtml("settings.items", { n: itemsOf(from) })}</small></span></div>` +
      `<label class="pair"><span>${tHtml("settings.merge_keep")}</span>${select("keep", "", t("settings.merge_keep"), ids.map((id) => [id, label(id)]), into)}</label>`,
    async done(asked) {
      // What is merged into this one already goes along.
      const change = (doc) => { for (const p of doc.projects) if (p.id === from || p.into === from) p.into = into; };
      const { answer, problem } = await preview(change);
      if (problem) return asked() ? askAgain(problem) : problem;
      if (asked()) confirmMerge(ids, from, into, change, answer);
      return null;
    },
  });
}

function confirmMerge(ids, from, into, change, { before, after, changes }) {
  const n = (count, id) => count.projects[id] ?? 0, total = n(after, into), twice = n(before, from) + n(before, into) - total;
  const hiding = (view, key) => tHtml("settings.hides_now", { view: view.name, project: nameOf(key === "settings.items_more" ? from : into) });
  const items = (count) => tHtml("settings.items", { n: count });
  openDialog({
    title: tHtml("settings.merge"), action: tHtml("settings.merge_yes"), back: () => chooseMerge(ids, into),
    body: `<h3 tabindex="-1" data-start>${own(nameOf(from))} → ${own(nameOf(into))}</h3>` +
      `<p class="notice">${items(n(before, from))} + ${items(n(before, into))}${twice ? ` − ${tHtml("settings.twice", { n: twice })}` : ""} = <b>${items(total)}</b></p>` +
      `<p class="hint">${tHtml("settings.merge_everywhere", { project: nameOf(into) })}</p>${changesList(effectsHtml(changes, hiding))}`,
    async done() {
      const problem = await save(change);
      if (!problem) { state.picked.clear(); returnTo = `unfold|${into}`; }
      return problem;
    },
  });
}

function separate(id) {
  const p = state.doc.projects.find((x) => x.id === id), { into } = p, title = tHtml("settings.separate_long", { name: nameOf(id) });
  const change = (doc) => { doc.projects.find((x) => x.id === id).into = null; };
  openDialog({
    title, body: "", action: tHtml("settings.preview"), waiting: t("settings.counting"),
    async done(asked) {
      const { answer, problem } = await preview(change);
      if (problem) return asked() ? askAgain(problem) : problem;
      if (!asked()) return null;
      const n = (count, x) => tHtml("settings.items", { n: count.projects[x] ?? 0 });
      const group = state.doc.groups.find((g) => g.id === p.group)?.name ?? t("settings.no_group");
      openDialog({
        title, action: tHtml("settings.separate"),
        body: `<p class="notice" tabindex="-1" data-start>${own(nameOf(into))} ${n(answer.before, into)} → ${own(nameOf(into))} <b>${n(answer.after, into)}</b>${tHtml("common.names")}${own(nameOf(id))} <b>${n(answer.after, id)}</b></p>` +
          `<p class="hint">${tHtml("settings.separate_back", { project: nameOf(id), group })}</p>${changesList(effectsHtml(answer.changes, () => ""))}`,
        async done() {
          const wrong = await save(change);
          if (!wrong) returnTo = `pick|${id}`;
          return wrong;
        },
      });
      return null;
    },
  });
  finishDialog(); // counts at once
}

function askName({ title, label, value = "", taken, action, change, after = () => {} }) {
  openDialog({
    title, action,
    body: `<label class="field"><span>${label}</span><input type="text" value="${esc(value)}" autocomplete="off" spellcheck="false" aria-describedby="askproblem"></label>`,
    async done() {
      const input = $("ask").querySelector("input"), name = cleanName(input.value);
      const text = !name ? t("settings.name_empty") : [...name].length > MAX_NAME ? t("settings.name_long", { n: MAX_NAME })
        : taken.some((other) => sameName(other, name)) ? t("settings.name_taken") : null;
      if (text) {
        input.focus();
        return { text };
      }
      const problem = await save((doc) => change(doc, name));
      if (!problem) { after(); draw(); }
      return problem;
    },
  });
}

const otherNames = (list, id) => list.filter((x) => x.id !== id).map((x) => x.name);
const viewNames = (id) => [t("settings.all"), ...otherNames(state.doc.views, id)];

function manageHtml(kind, list, locked) {
  return `<ul class="manage">${list.map((x) => `<li><span class="name">${own(x.name)}${x.id === locked ? ` <small>${tHtml("settings.in_use")}</small>` : ""}</span>` +
    button("flat", `rename${kind}`, tHtml("settings.rename"), { id: x.id, more: ` aria-label="${esc(t("settings.rename_long", { name: x.name }))}"` }) +
    (x.id === locked ? "" : button("flat", `delete${kind}`, tHtml("settings.delete"), { id: x.id, more: ` aria-label="${esc(t("settings.delete_long", { name: x.name }))}"` })) + "</li>").join("")}</ul>` +
    (locked && locked !== ALL ? `<p class="hint">${tHtml("settings.switch_first")}</p>` : "");
}

// ---------------------------------------------------------------- what the buttons do
const inView = (doc) => (state.view === ALL ? doc.all : doc.views.find((v) => v.id === state.view));
const without = (list, id) => list.filter((x) => x !== id);

const actions = {
  reload: () => load(),
  again: () => state.failed?.again(),
  discard() { Object.assign(state, { failed: null, saved: true }); draw(); $("pagetitle").focus({ preventScroll: true }); },
  startover: () => openDialog({
    title: tHtml("settings.start_over"), body: `<p>${tHtml("settings.start_over_shows")}</p>`, action: tHtml("settings.start_over"), danger: true,
    done: () => save(() => {}, { start_over: true }),
  }),
  section(id) { state.open[id] = !state.open[id]; draw(); },
  async switch(id) {
    if (id === state.doc.active) return;
    if (await save((doc) => { doc.active = id; })) return;
    Object.assign(state, { open: { view: false, projects: false }, view: id, query: "", filter: "" });
    state.picked.clear();
    draw();
  },

  addview() {
    const id = newId();
    askName({
      title: tHtml("settings.add_view"), label: tHtml("settings.view_name"), action: tHtml("settings.add"), taken: viewNames(),
      change: (doc, name) => doc.views.push({ id, name, groups: [], hidden: [], pictures: false, recent: true, closed: "30" }),
      after() { state.view = id; },
    });
  },
  manageviews: () => openDialog({ title: tHtml("settings.manage_views"), body: manageHtml("view", state.doc.views, state.doc.active) }),
  renameview(id) {
    const { name } = viewOf(state.doc, id);
    askName({ title: tHtml("settings.rename_long", { name }), label: tHtml("settings.view_name"), value: name, action: tHtml("settings.rename"), taken: viewNames(id), change: (doc, to) => { viewOf(doc, id).name = to; } });
  },
  deleteview: (id) => openDialog({
    title: tHtml("settings.delete_long", { name: viewOf(state.doc, id).name }), body: `<p>${tHtml("settings.delete_view")}</p>`, action: tHtml("settings.delete"), danger: true,
    done: () => save((doc) => { doc.views = doc.views.filter((v) => v.id !== id); }),
  }),
  group: (id) => save((doc) => { const v = inView(doc); v.groups = v.groups.includes(id) ? without(v.groups, id) : [...v.groups, id]; }),
  toggle: (name) => save((doc) => { inView(doc)[name] = !inView(doc)[name]; }),
  sight: (id) => save((doc) => { const v = inView(doc); v.hidden = v.hidden.includes(id) ? without(v.hidden, id) : [...v.hidden, id]; }),

  waiting() { Object.assign(state, { filter: NONE, query: "" }); state.picked.clear(); draw(); },
  addgroup() {
    askName({
      title: tHtml("settings.add_group"), label: tHtml("settings.group_name"), action: tHtml("settings.add"), taken: otherNames(state.doc.groups),
      change: (doc, name) => doc.groups.push({ id: newId(), name }),
    });
  },
  managegroups: () => openDialog({ title: tHtml("settings.manage_groups"), body: manageHtml("group", state.doc.groups, null) }),
  renamegroup(id) {
    const { name } = state.doc.groups.find((g) => g.id === id);
    askName({ title: tHtml("settings.rename_long", { name }), label: tHtml("settings.group_name"), value: name, action: tHtml("settings.rename"), taken: otherNames(state.doc.groups, id), change: (doc, to) => { doc.groups.find((g) => g.id === id).name = to; } });
  },
  deletegroup(id) {
    const change = (doc) => {
      doc.groups = doc.groups.filter((g) => g.id !== id);
      for (const v of doc.views) v.groups = without(v.groups, id);
      for (const p of doc.projects) if (p.group === id) p.group = null;
    };
    const after = structuredClone(state.doc);
    change(after);
    openDialog({
      title: tHtml("settings.delete_long", { name: state.doc.groups.find((g) => g.id === id).name }), action: tHtml("settings.delete"), danger: true,
      body: `<p>${tHtml("settings.delete_group", { n: inGroup(state.doc, id).length })}</p>${changesHtml(visibleChange(state.doc, after))}`, done: () => save(change),
    });
  },
  merge: () => chooseMerge(rows(state.doc).map((p) => p.id).filter((id) => state.picked.has(id))),
  unfold(id) { if (!state.unfolded.delete(id)) state.unfolded.add(id); drawList(); },
  separate: (id) => separate(id),

  pickall() { for (const p of found()) state.picked.add(p.id); drawList(); },
  unpick() { state.picked.clear(); drawList(); },
};

const changes = {
  view(id) { state.view = id; draw(); },
  filter(value) { state.filter = value; state.picked.clear(); drawList(); },
  pick(on, id) { state.picked[on ? "add" : "delete"](id); drawList(); },
  keep: (id) => chooseMerge(rows(state.doc).map((p) => p.id).filter((x) => state.picked.has(x)), id),
  move: (group, id) => moveTo(group, [id]),
  movepicked: (group) => moveTo(group, [...state.picked], () => state.picked.clear()),
};
const drawList = () => put("list", listHtml());

function moveTo(value, ids, after) {
  const group = value === NONE ? null : value;
  const change = (doc) => { for (const p of doc.projects) if (ids.includes(p.id)) p.group = group; };
  saveAndSay(change, tHtml("settings.move_title", { n: ids.length, group: group ? state.doc.groups.find((g) => g.id === group).name : t("settings.no_group") }), tHtml("settings.move"), after);
  if ($("ask").open) drawList(); // the menu shows the group the project is in until it is moved
}

document.addEventListener("click", (e) => {
  if (e.target.closest("[data-close]") || e.target === $("ask")) return closeDialog(); // the second: beside the dialog
  if (e.target.closest("[data-back]")) return dialogBack?.();
  const el = e.target.closest("[data-act]");
  if (el && (!state.busy || el.dataset.act === "section")) actions[el.dataset.act](el.dataset.id);
});
document.addEventListener("change", (e) => {
  const el = e.target.closest("[data-change]");
  if (!el) return;
  if (state.busy) return drawList();
  changes[el.dataset.change](el.type === "checkbox" ? el.checked : el.value, el.dataset.id);
});
document.addEventListener("input", (e) => {
  if (e.target.type !== "search") return;
  state.query = e.target.value;
  state.picked.clear();
  drawList();
});
$("ask").addEventListener("submit", (e) => { e.preventDefault(); finishDialog(); });
$("switch").addEventListener("keydown", (e) => {
  const items = [...$("switch").querySelectorAll("[role=radio]")], at = items.indexOf(document.activeElement);
  const to = { ArrowRight: at + 1, ArrowDown: at + 1, ArrowLeft: at - 1, ArrowUp: at - 1, Home: 0, End: -1 }[e.key];
  if (at < 0 || to === undefined) return;
  e.preventDefault();
  items[at].tabIndex = -1;
  const next = items.at(to % items.length);
  next.tabIndex = 0;
  next.focus();
});

// ---------------------------------------------------------------- start
function drawWords() {
  document.title = `orca-bot-dashboard · ${t("page.settings")}`;
  applyWords();
  applyTheme();
}
drawWords();
setUpLanguageMenu((tag) => { useLanguage(tag); drawWords(); drawLanguageMenu(); draw(); });
$("theme").onclick = switchTheme;
window.addEventListener("pageshow", (e) => { if (e.persisted) location.reload(); }); // everything closed again
load();
