"use strict";
// Single project (/project?name=...): one project, one column per status, from
// /api/board. Loaded after wall.js and shares its filters, "N more" state and
// focus handling; uses app.js helpers at call time. Titles and notes are
// untrusted: every value goes through esc().

// From plan to outcome; the counters and the wall put what needs the owner first.
const BOARD_COLUMNS = ["planned", "in_progress", "waiting", "needs_you", "closed"];
const BOARD_SHORTCUTS = 3;

// A query parameter instead of a path, so that any name works ("a/b", "..", "50%").
const projectHref = (name) => `/project?${new URLSearchParams({ name })}`;
const projectFromUrl = () => (tabFromPath() === "board" ? new URLSearchParams(location.search).get("name") || "" : "");

// The address can name a project that is not there, so its name is a title only once the server knows it.
function boardTitle() {
  const name = state.boardProject, found = state.board?.found;
  return found ?? state.view?.items.some((r) => r.projects.includes(name)) ? projectName(name) : t(found === false ? "page.not_found" : "page.project");
}

let boardRequests = 0;
async function fetchBoard() {
  const mine = ++boardRequests, { boardProject: name, wallClosed: closed, wallBot: bot } = state;
  let board;
  try { board = await getJson(`/api/board?${wallQuery({ name, closed, bot })}`); } catch (e) { board = { failed: true }; }
  // Ignore a late answer or failure, also one to the same question.
  if (mine === boardRequests && name === state.boardProject && closed === state.wallClosed && bot === state.wallBot) state.board = board;
  // With settings, no address of the browser and no message goes on naming what may be hidden.
  if (board === state.board && board.found === false && shownState) {
    history.replaceState(null, "", "/board");
    route();
  }
}

// ---------------------------------------------------------------- render
function boardNote(card, now) {
  if (card.status === "waiting") {
    return `<p class="sub">${waitingReason(card.note)}</p>` +
      (card.overdue ? `<p class="warn">⚠\uFE0E ${tHtml("wait.already", { time: fmtDur(now - card.since) })}</p>` : "");
  }
  if (card.status === "needs_you" && !card.note) return `<p class="sub">${tHtml("decide.open")}</p>`;
  if (card.status === "canceled") return `<p class="sub">${esc(statusName("canceled"))}</p>`;
  if (!card.note) return "";
  return `<p class="sub">${own(card.note)}${card.questions > 1 ? ` · ${tHtml("decide.questions", { n: card.questions })}` : ""}</p>`;
}

// As in ticket(): the title is the button and covers the card, the links stay outside.
function boardCard(card, now) {
  const fk = `board|${card.number}`;
  const links = [...alsoIn(card, fk), ...card.prs.map(prLink)].join("&emsp;");
  const tip = [`#${card.number} ${ownText(card.full_title)}`, sinceText(card), ...(card.updated_at == null ? [] : [t("card.updated", { time: fmtDateTime(card.updated_at) })])].join("\n");
  return `<article class="work st-${card.status}"><div class="workhead">${face(card.bot)}<b>${botName(card.bot)}</b><small class="push">${esc(ageText(card, now))}</small></div>` +
    `${openButton(card.number, fk, card.title, tip)}${boardNote(card, now)}${links ? `<p class="links">${links}</p>` : ""}</article>`;
}

function boardColumn(col, b) {
  const cell = b.columns[col], closed = col === "closed", key = `board|${b.project}`;
  const days = closedDays(b.closed);
  const all = wallUi.expanded.has(key);
  const shown = all ? cell.items : cell.items.slice(0, cell.count - cell.more);
  let empty = "";
  if (!cell.count) {
    empty = col === "needs_you" ? (b.bot ? tHtml("board.nothing_for_you_bot", { bot: safeHtml(own(b.bot)) }) : tHtml("board.nothing_for_you"))
      : !closed ? tHtml("board.nothing")
      : days ? noneClosed(days, "board|all") : tHtml("board.none_closed");
  }
  const spoken = tHtml(!closed ? "board.column" : days ? "board.column_days" : "board.column_all", { status: statusName(col), n: cell.count, days });
  return `<section class="bcol" aria-label="${spoken}"><h2>${pill(col)}<span>${number(cell.count)}</span></h2>` +
    `${shown.map((c) => boardCard(c, b.now)).join("")}${empty ? `<small>${empty}</small>` : ""}${moreButton(cell.more, all, key, "board|more")}</section>`;
}

// The projects with the latest activity are one click away; the select has all others.
function renderProjectTabs(names, current) {
  const others = names.filter((n) => n !== current), key = JSON.stringify([language, current, others]);
  const nav = $("ptabs");
  if (nav.dataset.key === key) return; // an open menu survives the refresh
  nav.dataset.key = key;
  keepFocus(() => {
    nav.innerHTML = others.slice(0, BOARD_SHORTCUTS).map((n) => `<a class="shortcut" href="${esc(projectHref(n))}" data-nav data-fk="${esc(`ptab|${n}`)}" title="${esc(projectName(n))}">${projectHtml(n)}</a>`).join("") +
      (others.length ? `<span class="control"><svg class="icon" aria-hidden="true"><use href="#i-folder"/></svg><select id="pmore" aria-label="${tHtml("page.more_projects")}" data-fk="ptab-more"></select></span>` : "");
    if (others.length) fillSelect("pmore", [["", t("page.more")], ...others.map((n) => [n, projectName(n)])], "");
  });
}

function renderBoard() {
  if (state.tab !== "board") return; // left while the answer was on its way
  const b = state.board, box = $("board"), name = state.boardProject;
  renderWallFilters();
  showTitle(boardTitle());
  if (b?.projects) renderProjectTabs(b.projects, name);
  else { $("ptabs").innerHTML = ""; delete $("ptabs").dataset.key; }
  $("projectinfo").innerHTML = "";
  $("wfilters").hidden = !b?.columns;
  if (b?.failed) box.innerHTML = feedback(2, tHtml("board.unreadable"), "error");
  else if (!b || !state.view) box.innerHTML = feedback(0, tHtml("common.loading"));
  else if (b.project_error || firstSync()) box.innerHTML = ""; // the banner above explains it
  else if (!b.found) {
    box.innerHTML = feedback(5, name ? tHtml("board.missing", { name: safeHtml(own(name)) }) : tHtml("board.no_name"),
      "", `<a href="/board" data-nav data-fk="board|back">${tHtml("board.back")}</a>`);
  } else {
    const counts = Object.fromEntries(PRIORITY.map((s) => [s, b.columns[s].count]));
    $("projectinfo").innerHTML = `${mixBar(counts)}<small>${tHtml("board.open", { n: PRIORITY.reduce((n, s) => n + counts[s], 0) })}</small>`;
    keepFocus(() => {
      const aside = box.querySelector(".bcols")?.scrollLeft; // a narrow window scrolls the board sideways
      box.innerHTML = (b.unknown_open ? feedback(4, tHtml("wall.unknown_status", { n: b.unknown_open })) : "") +
        `<div class="bcols">${BOARD_COLUMNS.map((col) => boardColumn(col, b)).join("")}</div>`;
      if (aside) box.querySelector(".bcols").scrollLeft = aside;
    });
  }
}

// ---------------------------------------------------------------- actions
document.addEventListener("change", (e) => {
  if (e.target.id !== "pmore" || !e.target.value) return;
  history.pushState(null, "", projectHref(e.target.value));
  scrollTo(0, 0);
  route();
});
