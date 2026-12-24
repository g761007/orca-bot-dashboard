"use strict";
// Minimal Markdown renderer for untrusted item text. It never parses or inserts
// HTML: every piece of output is a DOM node and all text goes in as text
// nodes, so "<script>" or "<img onerror>" in the source simply shows as text.
//
// Supported subset: ATX headings, **bold** / __bold__, *italic* / _italic_,
// `inline code`, ``` fenced code blocks (in a list item when indented below it), bullet and numbered lists (nested by
// indentation), [label](http(s) url) links, bare http(s) URLs, line breaks and
// GFM pipe tables. Everything else (HTML, images, blockquotes, rules, reference
// links, ...) stays as plain text. Only http:// and https:// URLs become links.
//
// renderMarkdown(text) returns a <div class="text md">; it may throw, so
// callers fall back to plain text. The only words of its own come from t() in language.js.

const MD_SAFE_URL = /^https?:\/\/[^\s<>"']+$/i;
const MD_BARE_URL = /https?:\/\/[^\s<>"'（）「」，。]+/gi;
const MD_FENCE = /^([ \t]*)(`{3,})[^`]*$/;
const MD_HEADING = /^ {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$/;
const MD_LIST = /^([ \t]*)([-*+]|\d{1,9}[.)])[ \t]+(.*)$/;
const MD_TABLE_SEP = /^[ \t]*\|?[ \t]*:?-+:?[ \t]*(\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*$/;
const MD_ADDRESS = /^(?:https?:\/\/|www\.)\S+$|^[\w-]+(?:\.[\w-]+)*\.(?:com|net|org|io|dev|app|ai|co|gov|edu|tw)(?:[:/?#]\S*)?$/i;
const MD_PUNCT = /[!-/:-@[-`{-~]/;
const MD_WORD = /[\p{L}\p{N}]/u;

function mdEl(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

function mdLink(url, label) {
  const a = document.createElement("a");
  a.href = url; a.target = "_blank"; a.rel = "noopener noreferrer";
  a.append(...label);
  return a;
}

// Where a link really goes, when its text looks like an address of another site; else "".
function mdOtherHost(text, url) {
  const host = (u) => { try { return new URL(u).host.replace(/^www\./, ""); } catch (e) { return ""; } };
  const real = host(url);
  return text.split(/\s+/).some((w) => MD_ADDRESS.test(w) && host(/^https?:/i.test(w) ? w : `https://${w}`) !== real) ? real : "";
}

// Plain text: bare http(s) URLs become links (not inside the text of a link), "\n" becomes <br>.
function mdText(out, s, noLinks) {
  let last = 0;
  const lines = (t) => t.split("\n").forEach((l, i) => { if (i) out.push(document.createElement("br")); if (l) out.push(document.createTextNode(l)); });
  for (const m of noLinks ? [] : s.matchAll(MD_BARE_URL)) {
    const url = m[0].endsWith(")") && !m[0].includes("(") ? m[0].slice(0, -1) : m[0]; // "(see https://x)"
    lines(s.slice(last, m.index));
    out.push(mdLink(url, [document.createTextNode(url)]));
    last = m.index + url.length;
  }
  lines(s.slice(last));
}

// Finds the closing emphasis delimiter for an opener at i; -1 if none.
function mdCloser(s, i, d) {
  const w = (c) => c != null && MD_WORD.test(c);
  for (let j = s.indexOf(d, i + d.length + 1); j !== -1; j = s.indexOf(d, j + 1)) {
    if (/\s/.test(s[j - 1])) continue;
    if (d[0] === "_" && w(s[j + d.length])) continue;
    if (d.length === 1 && (s[j + 1] === d || s[j - 1] === d)) continue; // part of a "**" run
    return j;
  }
  return -1;
}

// Inline Markdown -> array of nodes. noLinks is set inside link labels.
function mdInline(s, noLinks) {
  const out = [], unclosed = new Set(); // delimiters that have no end in the rest of s
  let buf = "";
  const flush = () => { if (buf) mdText(out, buf, noLinks); buf = ""; };
  let i = 0;
  while (i < s.length) {
    const ch = s[i];
    if (ch === "\\" && i + 1 < s.length && MD_PUNCT.test(s[i + 1])) { buf += s[i + 1]; i += 2; continue; }
    if (ch === "`") {
      let n = 1; while (s[i + n] === "`") n++;
      const fence = "`".repeat(n);
      let j = s.indexOf(fence, i + n);
      while (j !== -1 && s[j + n] === "`") { j += n; while (s[j] === "`") j++; j = s.indexOf(fence, j); }
      if (j !== -1) {
        flush();
        let code = s.slice(i + n, j).replace(/\n/g, " ");
        if (/^ .*[^ ].* $/.test(code)) code = code.slice(1, -1);
        out.push(mdEl("code", null, code));
        i = j + n; continue;
      }
      buf += fence; i += n; continue;
    }
    if (ch === "!" && s[i + 1] === "[") { buf += "!["; i += 2; continue; } // no images: keep as text
    if (ch === "[" && !noLinks) {
      const m = /^\[([^\[\]\n]+)\]\((https?:\/\/[^\s()<>"']+(?:\([^\s()<>"']*\)[^\s()<>"']*)*)\)/i.exec(s.slice(i));
      if (m && MD_SAFE_URL.test(m[2])) {
        flush();
        const link = mdLink(m[2], mdInline(m[1], true)), other = mdOtherHost(link.textContent, m[2]);
        out.push(link);
        if (other) out.push(document.createTextNode(t("item.other_site", { host: other })));
        i += m[0].length; continue;
      }
    }
    if (ch === "*" || ch === "_") {
      const d = s[i + 1] === ch ? ch + ch : ch;
      const next = s[i + d.length];
      const prevWord = i > 0 && MD_WORD.test(s[i - 1]);
      if (!unclosed.has(d) && next && !/\s/.test(next) && !(ch === "_" && prevWord) && s[i + d.length] !== ch) {
        const j = mdCloser(s, i, d);
        if (j !== -1) {
          flush();
          const el = document.createElement(d.length === 2 ? "strong" : "em");
          el.append(...mdInline(s.slice(i + d.length, j), noLinks));
          out.push(el);
          i = j + d.length; continue;
        }
        unclosed.add(d);
      }
      buf += d; i += d.length; continue;
    }
    buf += ch; i++;
  }
  flush();
  return out;
}

function mdCells(line) {
  let t = line.trim();
  if (t.startsWith("|")) t = t.slice(1);
  if (t.endsWith("|") && !t.endsWith("\\|")) t = t.slice(0, -1);
  const cells = []; let cur = "";
  for (let i = 0; i < t.length; i++) {
    if (t[i] === "\\" && t[i + 1] === "|") { cur += "|"; i++; } else if (t[i] === "|") { cells.push(cur.trim()); cur = ""; } else cur += t[i];
  }
  cells.push(cur.trim());
  return cells;
}

function mdTable(head, sep, rows) {
  const aligns = mdCells(sep).map((c) => (c.endsWith(":") ? (c.startsWith(":") ? "center" : "right") : c.startsWith(":") ? "left" : ""));
  const wrap = mdEl("div", "md-table");
  const table = document.createElement("table");
  const row = (cells, tag) => {
    const tr = document.createElement("tr");
    for (let k = 0; k < aligns.length; k++) {
      const c = document.createElement(tag);
      if (aligns[k]) c.style.textAlign = aligns[k];
      c.append(...mdInline(cells[k] ?? ""));
      tr.append(c);
    }
    return tr;
  };
  const thead = document.createElement("thead");
  thead.append(row(mdCells(head), "th"));
  const tbody = document.createElement("tbody");
  for (const r of rows) tbody.append(row(mdCells(r), "td"));
  table.append(thead, tbody);
  wrap.append(table);
  return wrap;
}

const mdIndent = (s) => s.replace(/\t/g, "    ").length;

// The line without up to `columns` columns of space at its start.
function mdOutdent(line, columns) {
  let i = 0;
  for (let at = 0; at < columns && (line[i] === " " || line[i] === "\t"); i++) at += line[i] === "\t" ? 4 : 1;
  return line.slice(i);
}

function renderMarkdown(text) {
  const box = mdEl("div", "text md");
  const lines = String(text).replace(/\r\n?/g, "\n").split("\n");
  let para = [];
  let lists = []; // stack of { indent, el, li }
  const endPara = () => {
    if (!para.length) return;
    const nodes = mdInline(para.join("\n"));
    const li = lists.length && lists[lists.length - 1].li;
    if (li) { if (li.childNodes.length) li.append(document.createElement("br")); li.append(...nodes); } else { const p = mdEl("p"); p.append(...nodes); box.append(p); }
    para = [];
  };
  const endLists = () => { endPara(); lists = []; };
  const add = (el) => { const li = lists.length && lists[lists.length - 1].li; (li || box).append(el); };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const fence = MD_FENCE.exec(line), indent = fence && mdIndent(fence[1]);
    if (fence && (indent <= 3 || lists.length)) {
      endPara();
      // It belongs to the list item it is indented below. Without that it ends the list.
      while (lists.length && indent < lists[lists.length - 1].indent + 2) lists.pop();
      const close = new RegExp(`^([ \\t]*)\`{${fence[2].length},}[ \\t]*$`);
      const ends = (l) => { const m = close.exec(l); return m && mdIndent(m[1]) <= indent + 3; };
      const code = [];
      for (i++; i < lines.length && !ends(lines[i]); i++) code.push(mdOutdent(lines[i], indent));
      const pre = mdEl("pre");
      pre.append(mdEl("code", null, code.join("\n")));
      add(pre);
      continue;
    }
    if (!line.trim()) { endPara(); continue; }
    const h = MD_HEADING.exec(line);
    if (h) {
      endLists();
      const el = mdEl(`h${Math.min(h[1].length + 3, 6)}`, `md-h${h[1].length}`);
      el.append(...mdInline(h[2]));
      box.append(el);
      continue;
    }
    if (line.includes("|") && i + 1 < lines.length && lines[i + 1].includes("-") && MD_TABLE_SEP.test(lines[i + 1]) &&
        mdCells(line).length === mdCells(lines[i + 1]).length) {
      endLists();
      const rows = [];
      let k = i + 2;
      for (; k < lines.length && lines[k].trim() && lines[k].includes("|"); k++) rows.push(lines[k]);
      box.append(mdTable(line, lines[i + 1], rows));
      i = k - 1;
      continue;
    }
    const m = MD_LIST.exec(line);
    if (m) {
      endPara();
      const indent = mdIndent(m[1]);
      const ordered = /\d/.test(m[2]);
      while (lists.length && indent < lists[lists.length - 1].indent) lists.pop();
      let top = lists[lists.length - 1];
      if (top && indent === top.indent && top.ordered !== ordered) { lists.pop(); top = lists[lists.length - 1]; }
      if (!top || indent > top.indent) {
        const el = mdEl(ordered ? "ol" : "ul");
        if (ordered && parseInt(m[2], 10) !== 1) el.start = parseInt(m[2], 10);
        add(el);
        top = { indent, el, li: null, ordered };
        lists.push(top);
      }
      top.li = mdEl("li");
      top.el.append(top.li);
      if (m[3].trim()) para.push(m[3]);
      continue;
    }
    // An unindented line ends the list unless it continues the item's text.
    if (lists.length && !para.length && !/^[ \t]/.test(line)) endLists();
    para.push(line.replace(/^[ \t]+/, ""));
  }
  endPara();
  return box;
}
