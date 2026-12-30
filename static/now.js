"use strict";
// What makes the project board follow the work: the questions that wait, the team, the hours of
// today, and a card that slides when its item changes its column. Loaded after wall.js, before app.js.
// Titles and names are untrusted: every value goes through esc() or own().

const LOOK_EVERY = 10000, LOOK_GAP = 30000, SLIDE = 400, MARK = 3000; // ms
const TEAM_KEY = "dashboard.team"; // "folded", or not there
const TEAM_ICON = { needs_you: "!", waiting: "Ⅱ", working: "▶\uFE0E", idle: "○", asleep: "Zz", unknown: "?" };
const TEAM_TONE = { needs_you: "needs_you", waiting: "waiting", working: "in_progress" };
const narrow = matchMedia("(max-width:800px)"), stillness = matchMedia("(prefers-reduced-motion: reduce)");

// ---------------------------------------------------------------- what waits for the owner
// Orca has no address that opens an item from a browser, so this says where to answer, and each name
// opens the item here, with its questions.
function askBar({ asks: a }) {
  if (!a?.rows.length) return "";
  const text = a.questions && a.items ? t("ask.both", { questions: t("ask.questions", { n: a.questions }), items: t("ask.items", { n: a.items }) })
    : a.questions ? t("ask.waiting", { what: t("ask.questions", { n: a.questions }) }) : t("ask.waiting", { what: t("ask.items", { n: a.items }) });
  const shown = a.rows.slice(0, 3), more = a.rows.length - shown.length;
  return `<section class="askbar" aria-labelledby="asktext"><i class="sign st-needs_you" aria-hidden="true">!</i><strong id="asktext">${esc(text)}</strong><span class="asked">` +
    shown.map((r) => `<span><button class="link" lang="${textLanguage(r.title)}" data-item="${r.number}" data-fk="ask|${r.number}" title="${esc(`#${r.number} ${ownText(r.title)}`)}">${esc(ownText(r.title))}</button>` +
      `${r.questions > 1 ? `<small>${tHtml("ask.questions", { n: r.questions })}</small>` : ""}</span>`).join("") +
    `${more ? `<small>${tHtml("common.more", { n: more })}</small>` : ""}</span><span class="where">${tHtml("ask.where")}</span></section>`;
}

// ---------------------------------------------------------------- the team
let teamFolded = null; // read once; it holds until the page is left when nothing can be stored
function isTeamFolded() {
  if (teamFolded === null) { try { teamFolded = localStorage.getItem(TEAM_KEY) === "folded"; } catch (e) { teamFolded = false; } }
  return teamFolded;
}
function foldTeam() {
  teamFolded = !isTeamFolded();
  try { if (teamFolded) localStorage.setItem(TEAM_KEY, "folded"); else localStorage.removeItem(TEAM_KEY); } catch (e) { /* see above */ }
}

function teamMember(m) {
  if (!m.state) return `<li>${face(m.name, 32)}<b>${botName(m.name)}</b></li>`; // the server does not say what it does
  const doing = m.number ? `<button class="link" lang="${textLanguage(m.title)}" data-item="${m.number}" data-fk="${esc(`team|${m.name}`)}" title="${esc(`#${m.number} ${ownText(m.title)}`)}">${esc(ownText(m.title))}</button>` : "";
  return `<li class="st-${TEAM_TONE[m.state] ?? "planned"}">${face(m.name, 32)}<b>${botName(m.name)}</b>` +
    `<span class="doing"><span><i aria-hidden="true">${TEAM_ICON[m.state]}</i> ${tHtml(`team.${m.state}`)}</span>${doing}</span></li>`;
}

function teamBox({ team, live, now }) {
  if (!team?.length) return "";
  const open = !isTeamFolded(), limit = narrow.matches ? 6 : 12, all = wallUi.expanded.has("team"), more = Math.max(0, team.length - limit);
  const old = live.good_at && !live.fresh && (live.error || now - live.good_at > 60000);
  return `<section class="team" aria-labelledby="teamtitle"><h2 id="teamtitle">${tHtml("team.title", { n: team.length })}</h2>` +
    `${old ? `<small class="warn">${tHtml("team.old", { time: fmtDateTime(live.good_at) })}</small>` : ""}` +
    `<button class="link push" data-wall="team" data-fk="team|fold" aria-expanded="${open}">${tHtml(open ? "team.fold" : "team.unfold")}</button>` +
    (open ? `<ul>${(all ? team : team.slice(0, limit)).map(teamMember).join("")}</ul>${moreButton(more, all, "team", "more|team", "team.more")}` : "") + "</section>";
}

// ---------------------------------------------------------------- the hours of today
// Whole numbers from zero, four steps at most.
function scale(top) {
  let step = 1;
  for (let i = 0; top / step > 4; i++) step = [2, 5, 10][i % 3] * 10 ** Math.floor(i / 3);
  return { step, top: Math.max(1, Math.ceil(top / step)) * step };
}

function hoursChart({ today }) {
  if (!today) return "";
  const { hours, until } = today, hour = (h) => moment(h.at, "hour", state.zone), now = moment(until, "hour", state.zone);
  const counting = (h) => h.at <= until && until < h.at + 3600000;
  const head = `<div class="about"><h2 id="hourstitle">${tHtml("hours.title")}</h2><small>${tHtml("hours.about")}</small>`;
  if (hours.every((h) => !h.bot && !h.owner)) return `<section class="hours" aria-labelledby="hourstitle">${head}</div><p class="hint">${tHtml("hours.none", { time: now })}</p></section>`;
  const { step, top } = scale(Math.max(...hours.map((h) => Math.max(h.bot ?? 0, h.owner ?? 0))));
  const value = (h) => (h.bot == null ? t("chart.no_data") : t("hours.both", { bots: h.bot, you: h.owner }));
  const name = (h) => (counting(h) ? t("hours.until", { hour: hour(h), time: now }) : hour(h));
  const lines = Array.from({ length: top / step + 1 }, (_, i) => i * step);
  const bar = (side, n) => `<span class="${side}" style="--v:${n / top}"><b>${number(n)}</b><i></i></span>`;
  return `<section class="hours" aria-labelledby="hourstitle">${head}<p class="keys"><span class="bots"><i></i>${tHtml("hours.bots")}</span><span class="you"><i></i>${tHtml("hours.you")}</span></p></div>` +
    `<div class="plot"><div class="axis" aria-hidden="true">${lines.map((n) => `<small style="--v:${n / top}">${number(n)}</small>`).join("")}</div>` +
    `<div class="scroll" tabindex="0" role="img" data-fk="hours" aria-label="${esc(t("chart.tip", { name: t("hours.title"), value: hours.map((h) => t("chart.value", { name: name(h), value: value(h) })).join(t("common.clauses")) }))}"><div class="field">` +
    `${lines.map((n) => `<hr style="--v:${n / top}">`).join("")}${hours.map((h) => `<div${counting(h) ? ' class="until"' : ""} title="${esc(t("chart.tip", { name: name(h), value: value(h) }))}"><div>${h.bot == null ? "<b>—</b>" : bar("bots", h.bot) + bar("you", h.owner)}</div>` +
      `<small>${esc(hour(h))}${counting(h) ? `<br>${tHtml("hours.counting", { time: now })}` : ""}</small></div>`).join("")}</div></div></div>` +
    `<details${wallUi.table ? " open" : ""}><summary data-fk="hours|table">${tHtml("trend.table")}</summary><div class="scroll"><table class="matrix"><thead><tr><th scope="col">${tHtml("hours.hour")}</th><th scope="col">${tHtml("hours.bots")}</th><th scope="col">${tHtml("hours.you")}</th></tr></thead><tbody>` +
    `${hours.map((h) => `<tr><th scope="row">${esc(name(h))}</th>${h.bot == null ? `<td colspan="2">${tHtml("chart.no_data")}</td>` : `<td>${number(h.bot)}</td><td>${number(h.owner)}</td>`}</tr>`).join("")}</tbody></table></div></details></section>`;
}

// The newest hour is in sight until the reader scrolls away from it.
function placeHours() {
  const box = $("wall").querySelector(".plot .scroll");
  if (!box) return;
  box.scrollLeft = wallUi.hoursLeft ?? box.scrollWidth;
  box.onscroll = () => { wallUi.hoursLeft = box.scrollLeft + box.clientWidth >= box.scrollWidth - 2 ? null : box.scrollLeft; };
  $("wall").querySelector(".hours details").ontoggle = (e) => { wallUi.table = e.target.open; };
}

// ---------------------------------------------------------------- cards that change their column
// A card may only slide when the page saw the change happen: the answer before this one was to the
// same question, was fresh, and nothing came between. settled says so.
const motion = { answer: null, question: "", columns: null, settled: false, lookedAt: 0, cards: new Map(), heads: null };
const unsettle = () => { motion.settled = false; };
// Nobody watched: what comes next is old news, up to the first good look after it.
const lookAway = () => { unsettle(); motion.lookedAt = 0; };
// Whether the page stood still since the last good look. Date.now(), because performance.now() may stop
// while the computer sleeps. A clock that was set back counts as well.
function stoodStill() {
  const gap = Date.now() - motion.lookedAt;
  return gap < 0 || gap > LOOK_GAP;
}

function wallColumns(w) {
  const at = new Map();
  for (const cells of [...w.lanes.map((l) => l.cells), ...w.idle.map((p) => ({ closed: p.closed }))]) {
    for (const [column, cell] of Object.entries(cells)) for (const i of cell.items) at.set(i.number, column);
  }
  return at;
}

// [[number, new column]] of a new answer, or nothing when the changes are old news.
function wallMoves(w) {
  if (motion.answer === w) return []; // the same answer drawn again
  const columns = wallColumns(w), before = motion.columns, question = `${w.closed}|${w.bot}`, seen = motion.settled && motion.question === question && !stoodStill();
  Object.assign(motion, { answer: w, question, columns, settled: !!w.live?.fresh });
  if (seen) return [...columns].filter(([n, column]) => before.has(n) && before.get(n) !== column);
  motion.cards.clear();
  motion.heads = null;
  return [];
}

const wallCards = () => new Map([...$("wall").querySelectorAll('.open[data-fk^="item|"]')].map((b) => [b.dataset.fk, b.closest(".ticket")]));
const inSight = (r) => r.width > 0 && r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth;

// Draw the new answer, then let what moved arrive.
function drawMoving(w, draw) {
  const moves = wallMoves(w), numbers = new Set(moves.map(([n]) => n));
  const places = new Map();
  if (moves.length === 1) for (const [fk, el] of wallCards()) if (numbers.has(+el.querySelector(".open").dataset.item)) places.set(fk, el.getBoundingClientRect());
  draw();
  for (const [fk, card] of motion.cards) if (numbers.has(card.number)) motion.cards.delete(fk); // the newest place counts
  if (moves.length) {
    let arrived = 0;
    if (moves.length === 1) for (const [fk, el] of wallCards()) {
      if (!numbers.has(+el.querySelector(".open").dataset.item)) continue;
      const from = places.get(fk), to = el.getBoundingClientRect();
      if (!inSight(to) || !stillness.matches && !(from && inSight(from))) continue;
      arrived++;
      const card = { number: moves[0][0], from: stillness.matches ? null : from, start: performance.now(), marked: stillness.matches };
      motion.cards.set(fk, card);
      if (!card.marked) setTimeout(() => { card.marked = true; endLater(fk, card); paintMotion(); }, SLIDE);
      else endLater(fk, card);
    }
    if (!arrived) {
      const heads = motion.heads = {};
      for (const [, column] of moves) heads[column] = (heads[column] ?? 0) + 1;
      setTimeout(() => { if (motion.heads === heads) { motion.heads = null; paintMotion(); } }, MARK);
    }
  }
  slideOn();
  paintMotion();
}

const endLater = (fk, card) => setTimeout(() => { if (motion.cards.get(fk) === card) { motion.cards.delete(fk); paintMotion(); } }, MARK);

// Also after the page was drawn again in the middle of it: from the same place, at the same time.
function slideOn() {
  if (!motion.cards.size) return;
  const cards = wallCards();
  for (const [fk, card] of motion.cards) {
    const el = cards.get(fk), passed = performance.now() - card.start;
    if (!el) { motion.cards.delete(fk); continue; } // folded or gone
    if (card.marked || passed >= SLIDE) continue;
    const to = el.getBoundingClientRect();
    el.classList.add("sliding");
    const slide = el.animate([{ transform: `translate(${card.from.left - to.left}px,${card.from.top - to.top}px)` }, { transform: "none" }], { duration: SLIDE, easing: "ease-in-out" });
    slide.currentTime = passed;
    slide.onfinish = slide.oncancel = () => el.classList.remove("sliding");
  }
}

// The frame and the label lie over the card, so nothing else moves.
function paintMotion() {
  const box = $("wall"), cards = wallCards();
  for (const el of box.querySelectorAll(".moved")) { el.classList.remove("moved", "tight"); el.querySelector(".just").remove(); }
  for (const [fk, card] of motion.cards) {
    const el = cards.get(fk);
    if (!el || !card.marked) continue;
    const next = el.nextElementSibling, room = (next ?? el.closest(".wcell, .tile")).getBoundingClientRect()[next ? "top" : "bottom"] - el.getBoundingClientRect().bottom;
    el.classList.add("moved");
    if (room < 20) el.classList.add("tight");
    el.insertAdjacentHTML("beforeend", `<b class="just">${tHtml("wall.just")}</b>`);
  }
  for (const el of box.querySelectorAll("[data-into]")) {
    const n = motion.heads?.[el.dataset.into];
    el.textContent = n ? t("wall.into", { n }) : "";
  }
}

// ---------------------------------------------------------------- looking for news
// Only while somebody can see the project board. The server reads from Orca only when it is asked.
let known = null, looking = false, canLook = true;
async function lookForNews() {
  if (!canLook || looking || document.hidden || state.tab !== "wall") return;
  looking = true;
  try {
    let news;
    try { news = await getJson("/api/look", { method: "POST" }); } catch (e) {
      if (e.status === 404) { canLook = false; return; } // the service is older than the page
      unsettle();
      return await loadView(); // it says what is wrong
    }
    if (!news.fresh || stoodStill()) unsettle();
    if (news.fresh) motion.lookedAt = Date.now();
    const before = known;
    known = news;
    if (state.unread || before?.data !== news.data) await loadView();
    else if (before.live !== news.live || !state.wall?.live?.good_at) { await fetchWall(); redraw(render); }
    else if (news.fresh && state.wall && motion.answer === state.wall) motion.settled = true; // nothing was missed
  } finally { looking = false; }
}

document.addEventListener("visibilitychange", () => { if (document.hidden) lookAway(); else lookForNews(); });
narrow.addEventListener("change", () => { if (state.tab === "wall") renderWall(); });
