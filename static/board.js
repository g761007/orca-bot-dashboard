"use strict";
// Project board (/project?name=...): one project, one column per status, from
// /api/board. Loaded after wall.js and shares its filters, "還有 N 件" state and
// focus handling; uses app.js helpers at call time. Titles and notes are
// untrusted: every value goes through esc().

const BOARD_COLUMNS = ["planned", "in_progress", "waiting", "needs_you", "closed"];

// A query parameter instead of a path, so that any name works ("a/b", "..", "50%").
const projectHref = (name) => `/project?${new URLSearchParams({ name })}`;
const projectFromUrl = () => (tabFromPath() === "board" ? new URLSearchParams(location.search).get("name") || "" : "");

async function fetchBoard() {
  const { boardProject: name, wallClosed: closed, wallBot: bot } = state;
  let board;
  try {
    const res = await fetch(`/api/board?${new URLSearchParams({ name, closed, bot })}`);
    if (!res.ok) throw new Error(res.status);
    board = await res.json();
  } catch (e) {
    board = { failed: true };
  }
  if (name === state.boardProject && closed === state.wallClosed && bot === state.wallBot) state.board = board; // ignore a late answer
}

// ---------------------------------------------------------------- render
function boardTime(card, now) {
  if (card.status === "in_progress") return card.since == null ? "時間未知" : `做了 ${fmtDur(now - card.since)}`;
  if (card.updated_at == null) return "時間未知";
  const p = parts(card.updated_at), today = parts(now);
  return p.year === today.year && p.month === today.month && p.day === today.day ? `${p.hour}:${p.minute}` : `${p.month}/${p.day}`;
}

function boardNote(card) {
  if (card.status === "waiting") return `<span class="bn w">${esc(card.note || noWaitingNote(card.note))}</span>`;
  if (card.status === "needs_you" && !card.note) return '<span class="bn none">點開看要你回答什麼</span>';
  if (!card.note) return "";
  return `<span class="bn">${card.questions > 1 ? `共 ${card.questions} 題：` : ""}${esc(card.note)}</span>`;
}

// The title is the button and its ::after covers the card, so the whole card
// opens the item while the PR links stay outside the button.
function boardCard(card, now) {
  const prs = card.prs.map((p) => `<a class="bpr" href="${esc(p.url)}" target="_blank" rel="noopener noreferrer" title="${esc(p.ref)}">PR #${esc(p.ref.split("#")[1])}</a>`).join("");
  const updated = card.updated_at == null ? "" : ` title="最近更新 ${fmtDateTime(card.updated_at)}"`;
  return `<article class="bcard"><button class="bt" data-item="${card.number}" data-fk="${esc(`board|${card.number}`)}" title="${esc(`#${card.number} ${card.full_title}`)}">${esc(card.title)}</button>` +
    boardNote(card) +
    `<div class="bm">${botTag(card.bot)}${prs}${card.status === "canceled" ? '<span class="wcanceled">已取消</span>' : ""}<span class="push"${updated}>${boardTime(card, now)}</span></div></article>`;
}

function boardColumn(col, b) {
  const cell = b.columns[col], closed = col === "closed", key = `board|${b.project}`;
  const range = closed ? WALL_CLOSED[b.closed] : "";
  const all = wallUi.expanded.has(key);
  const shown = all ? cell.items : cell.items.slice(0, cell.count - cell.more);
  let empty = "";
  if (!cell.count && col === "needs_you") empty = `${b.bot ? `${esc(b.bot)} ` : ""}現在沒有要你處理的事`;
  if (!cell.count && closed) {
    empty = b.closed === "all" ? "沒有結案的項目"
      : `${range}沒有結案的項目。<button class="linkbtn" data-wall="all" data-fk="board|all">看全部結案</button>`;
  }
  return `<section class="bcol ${col}" aria-label="${wallLabel(col)} ${cell.count} 件">` +
    `<h2><i class="dot" style="--c:${closed ? WALL_CLOSED_COLOR : STATUS[col].c}"></i>${wallLabel(col)}<em>${cell.count}${closed ? `・${range}` : ""}</em></h2>` +
    shown.map((c) => boardCard(c, b.now)).join("") + (empty ? `<div class="wempty">${empty}</div>` : "") +
    (cell.more ? `<button class="linkbtn bmore" data-wall="more" data-key="${esc(key)}" data-fk="board|more" aria-expanded="${all}">${all ? "收合" : `還有 ${cell.more} 件`}</button>` : "") +
    "</section>";
}

// Projects with the latest activity first; what does not fit goes into 「更多」.
function renderProjectTabs(names, current) {
  const nav = $("ptabs");
  const wasOpen = !!nav.querySelector("details[open]");
  const link = (n) => `<a href="${esc(projectHref(n))}" data-nav data-fk="${esc(`ptab|${n}`)}"${n === current ? ' aria-current="page"' : ""} title="${esc(n)}">${esc(n)}</a>`;
  nav.innerHTML = names.map(link).join("");
  const gap = 6, widths = [...nav.children].map((a) => a.offsetWidth + gap);
  let room = nav.clientWidth + gap;
  if (widths.reduce((a, b) => a + b, 0) <= room) return;
  const at = names.indexOf(current);
  room -= 76 + (widths[at] ?? 0); // 「更多」 and the current project always show
  const shown = names.filter((n, i) => i === at || (room -= widths[i]) >= 0);
  nav.innerHTML = shown.map(link).join("") +
    `<details class="pmore"${wasOpen ? " open" : ""}><summary data-fk="ptab-more">更多 ▾</summary><div>${names.filter((n) => !shown.includes(n)).map(link).join("")}</div></details>`;
}

function renderBoard() {
  if (state.tab !== "board") return; // left while the answer was on its way
  const b = state.board, box = $("board"), name = state.boardProject;
  const focused = document.activeElement?.dataset?.fk;
  renderWallFilters();
  $("pagetitle").textContent = b?.found === false ? "找不到專案" : name || "專案";
  $("pagetitle").title = name; // a long name is cut
  if (!b?.projects) $("ptabs").innerHTML = "";
  else renderProjectTabs(b.projects, name);
  if (!b) box.innerHTML = '<div class="wempty">載入中…</div>';
  else if (b.failed) box.innerHTML = '<div class="banner error">讀不到這個專案的資料。服務可能沒在執行，或還是舊版，重新啟動服務後再重新整理。</div>';
  else if (b.project_error) box.innerHTML = ""; // the banner above explains it
  else if (!b.found) {
    box.innerHTML = `<div class="bmissing"><p>${name ? `找不到「${esc(name)}」這個專案。名稱可能改過，或已經從對照檔 projects.ini 拿掉。` : "網址裡沒有寫是哪個專案。"}</p>` +
      '<a href="/wall" data-nav>‹ 回專案牆</a></div>';
  } else {
    box.innerHTML = (b.unknown_open ? `<div class="banner info">另有 ${b.unknown_open} 件未結案項目的狀態無法辨識，沒有放進欄位。</div>` : "") +
      BOARD_COLUMNS.map((col) => boardColumn(col, b)).join("");
  }
  focusWallKey(focused);
}

// ---------------------------------------------------------------- actions
document.addEventListener("click", (e) => {
  const title = e.target.closest(".bt");
  if (title) return openItem(+title.dataset.item);
  const menu = $("ptabs").querySelector("details[open]");
  if (menu && !menu.contains(e.target)) menu.open = false;
});
document.addEventListener("keydown", (e) => {
  const menu = e.key === "Escape" && $("ptabs").querySelector("details[open]");
  if (menu) { menu.open = false; menu.querySelector("summary").focus(); }
});
window.addEventListener("resize", () => {
  if (state.tab === "board" && state.board?.projects) renderProjectTabs(state.board.projects, state.boardProject);
});
