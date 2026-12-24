"use strict";
// Small charts as HTML and SVG strings. null always means "cannot be known": it is drawn
// as a gap or a dash, never as 0. Labels come from the server and still go through esc().

const daysText = (days, values) => days.map((d, i) => `${d} ${values[i] ?? "無資料"}`).join("、");

// Seven days as a line. A gap breaks it; fewer than two known days draw nothing.
function spark(days, values, label) {
  const known = values.filter((v) => v != null);
  if (known.length < 2) return "";
  const top = Math.max(1, ...known);
  const point = (v, i) => [3 + 13 * i, Math.round((27 - (v * 22) / top) * 10) / 10];
  const runs = [[]];
  values.forEach((v, i) => { if (v == null) runs.push([]); else runs.at(-1).push(point(v, i)); });
  const lines = runs.filter((r) => r.length > 1).map((r) =>
    `<path class="area" d="M${r[0][0]} 30L${r.join(" ")}L${r.at(-1)[0]} 30Z"/><polyline points="${r.join(" ")}"/>`);
  const last = values.findLastIndex((v) => v != null);
  const dots = runs.filter((r) => r.length === 1).map((r) => r[0]);
  if (runs.filter((r) => r.length).at(-1).length > 1) dots.push(point(values[last], last)); // the newest day
  return `<svg class="spark" viewBox="0 0 84 32" role="img" aria-label="${esc(`${label}：${daysText(days, values)}`)}">${lines.join("")}` +
    `${dots.map(([x, y]) => `<circle cx="${x}" cy="${y}" r="3"/>`).join("")}</svg>`;
}

// Open items of a project by status. Without open items there is nothing to divide.
function mixBar(counts) {
  const shown = PRIORITY.filter((s) => counts[s]);
  if (!shown.length) return "";
  return `<span class="mix" role="img" aria-label="${shown.map((s) => `${STATUS[s].label} ${counts[s]}`).join("、")}">` +
    `${shown.map((s) => `<i class="st-${s}" style="flex:${counts[s]}"></i>`).join("")}</span>`;
}

// How busy a day was, 0 to 4. The day totals compare with the busiest day of the week.
const heatBand = (n) => (n < 2 ? n : n < 4 ? 2 : n < 8 ? 3 : 4);
const heatCell = (n, level) => (n == null ? "<b>—</b>" : `<b class="heat-${level}">${n}</b>`);

function heatStrip(days, totals) {
  const top = Math.max(1, ...totals);
  return days.map((d, i) => `<div title="${esc(`${d}：${totals[i] == null ? "無資料" : `${totals[i]} 次`}`)}">${heatCell(totals[i], Math.ceil((4 * totals[i]) / top))}<small>${esc(d.split("/")[1])} 日</small></div>`).join("");
}

function heatTable(days, bots, activity) {
  return `<table class="matrix"><thead><tr><th scope="col">Bot</th>${days.map((d) => `<th scope="col">${esc(d)}</th>`).join("")}</tr></thead><tbody>` +
    bots.map((b) => `<tr><th scope="row">${botTag(b)}</th>${activity[b].map((n) => `<td class="heat">${heatCell(n, heatBand(n))}</td>`).join("")}</tr>`).join("") + "</tbody></table>";
}

// Two bars per bucket. A bucket without data has a dash, one in the future has nothing.
function trendBars(buckets) {
  if (!buckets.some((b) => b.covered)) return '<p class="hint">資料不足</p>';
  const top = Math.max(1, ...buckets.map((b) => Math.max(b.created, b.done))), every = Math.ceil(buckets.length / 12);
  const text = (b) => `${b.label} ${b.covered ? `新增 ${b.created}、結案 ${b.done}` : "無資料"}`;
  return `<div class="bars${buckets.length > 12 ? " many" : ""}" role="img" aria-label="${esc(`新增與結案：${buckets.filter((b) => !b.future).map(text).join("；")}`)}">` +
    buckets.map((b, i) => `<div${b.future ? "" : ` title="${esc(text(b))}"`}><span>${b.covered ? `<i style="--v:${b.created / top}"></i><i style="--v:${b.done / top}"></i>` : b.future ? "" : "—"}</span>` +
      `<small>${i % every ? "&nbsp;" : esc(b.label)}</small></div>`).join("") + "</div>";
}
