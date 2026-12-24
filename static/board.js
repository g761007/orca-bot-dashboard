"use strict";
// Project board (/project?name=...): one project, one column per status, from
// /api/board. Loaded after wall.js and shares its filters, "還有 N 件" state and
// focus handling; uses app.js helpers at call time. Titles and notes are
// untrusted: every value goes through esc().

// From plan to outcome; the counters and the wall put what needs the owner first.
const BOARD_COLUMNS = ["planned", "in_progress", "waiting", "needs_you", "closed"];
const BOARD_SHORTCUTS = 3;

// A query parameter instead of a path, so that any name works ("a/b", "..", "50%").
const projectHref = (name) => `/project?${new URLSearchParams({ name })}`;
const projectFromUrl = () => (tabFromPath() === "board" ? new URLSearchParams(location.search).get("name") || "" : "");

let boardRequests = 0;
async function fetchBoard() {
  const mine = ++boardRequests, { boardProject: name, wallClosed: closed, wallBot: bot } = state;
  let board;
  try { board = await getJson(`/api/board?${new URLSearchParams({ name, closed, bot })}`); } catch (e) { board = { failed: true }; }
  // Ignore a late answer or failure, also one to the same question.
  if (mine === boardRequests && name === state.boardProject && closed === state.wallClosed && bot === state.wallBot) state.board = board;
}

// ---------------------------------------------------------------- render
function boardNote(card, now) {
  if (card.status === "waiting") {
    return `<p class="sub">${esc(card.note || noWaitingNote(card.note))}</p>` +
      (card.overdue ? `<p class="warn">⚠\uFE0E 已等 ${fmtDur(now - card.since)}</p>` : "");
  }
  if (card.status === "needs_you" && !card.note) return '<p class="sub">點開看要你回答什麼</p>';
  if (card.status === "canceled") return '<p class="sub">已取消</p>';
  if (!card.note) return "";
  return `<p class="sub">${esc(card.note)}${card.questions > 1 ? ` · 共 ${card.questions} 題` : ""}</p>`;
}

// As in ticket(): the title is the button and covers the card, the links stay outside.
function boardCard(card, now) {
  const fk = `board|${card.number}`;
  const links = [...alsoIn(card, fk), ...card.prs.map(prLink)].join("　");
  const tip = `#${card.number} ${card.full_title}\n${sinceText(card)}${card.updated_at == null ? "" : `\n最近更新 ${fmtDateTime(card.updated_at)}`}`;
  return `<article class="work st-${card.status}"><div class="workhead">${face(card.bot)}<b>${esc(card.bot)}</b><small class="push">${card.since == null ? "時間未知" : fmtDur(now - card.since)}</small></div>` +
    `${openButton(card.number, fk, card.title, tip)}${boardNote(card, now)}${links ? `<p class="links">${links}</p>` : ""}</article>`;
}

function boardColumn(col, b) {
  const cell = b.columns[col], closed = col === "closed", key = `board|${b.project}`;
  const range = closed ? WALL_CLOSED[b.closed] : "", label = STATUS[col].label;
  const all = wallUi.expanded.has(key);
  const shown = all ? cell.items : cell.items.slice(0, cell.count - cell.more);
  let empty = "";
  if (!cell.count) {
    empty = col === "needs_you" ? `${b.bot ? `${esc(b.bot)} ` : ""}現在沒有要你處理的事`
      : !closed ? "目前沒有工作"
      : b.closed === "all" ? "沒有結案的項目" : `${range}沒有結案的項目。${allClosedButton("board|all")}`;
  }
  return `<section class="bcol" aria-label="${label} ${cell.count} 件${range ? `，${range}` : ""}"><h2>${pill(col)}<span>${cell.count}</span></h2>` +
    `${shown.map((c) => boardCard(c, b.now)).join("")}${empty ? `<small>${empty}</small>` : ""}${moreButton(cell.more, all, key, "board|more")}</section>`;
}

// The projects with the latest activity are one click away; the select has all others.
function renderProjectTabs(names, current) {
  const others = names.filter((n) => n !== current), key = JSON.stringify([current, others]);
  const nav = $("ptabs");
  if (nav.dataset.key === key) return; // an open menu survives the refresh
  nav.dataset.key = key;
  keepFocus(() => {
    nav.innerHTML = others.slice(0, BOARD_SHORTCUTS).map((n) => `<a class="shortcut" href="${esc(projectHref(n))}" data-nav data-fk="${esc(`ptab|${n}`)}" title="${esc(n)}">${esc(n)}</a>`).join("") +
      (others.length ? `<span class="control"><svg class="icon" aria-hidden="true"><use href="#i-folder"/></svg><select id="pmore" aria-label="更多專案" data-fk="ptab-more"></select></span>` : "");
    if (others.length) fillSelect("pmore", [["", "更多"], ...others.map((n) => [n, n])], "");
  });
}

function renderBoard() {
  if (state.tab !== "board") return; // left while the answer was on its way
  const b = state.board, box = $("board"), name = state.boardProject;
  renderWallFilters();
  $("pagetitle").textContent = b?.found === false ? "找不到專案" : name || "專案";
  if (b?.projects) renderProjectTabs(b.projects, name);
  else { $("ptabs").innerHTML = ""; delete $("ptabs").dataset.key; }
  $("projectinfo").innerHTML = "";
  $("wfilters").hidden = !b?.columns;
  if (b?.failed) box.innerHTML = feedback(2, "讀不到這個專案的資料。服務可能沒在執行，或還是舊版，重新啟動服務後再重新整理。", "error");
  else if (!b || !state.view) box.innerHTML = feedback(0, "正在載入…");
  else if (b.project_error || firstSync()) box.innerHTML = ""; // the banner above explains it
  else if (!b.found) {
    box.innerHTML = feedback(5, name ? `找不到「${esc(name)}」這個專案。名稱可能改過，或已經從對照檔 projects.ini 拿掉。` : "網址裡沒有寫是哪個專案。",
      "", '<a href="/wall" data-nav data-fk="board|back">返回專案牆</a>');
  } else {
    const counts = Object.fromEntries(PRIORITY.map((s) => [s, b.columns[s].count]));
    $("projectinfo").innerHTML = `${mixBar(counts)}<small>未結案 ${PRIORITY.reduce((n, s) => n + counts[s], 0)} 件</small>`;
    keepFocus(() => {
      box.innerHTML = (b.unknown_open ? feedback(4, `另有 ${b.unknown_open} 件未結案項目的狀態無法辨識，沒有放進欄位。`) : "") +
        `<div class="bcols">${BOARD_COLUMNS.map((col) => boardColumn(col, b)).join("")}</div>`;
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
