"use strict";
// Small charts as HTML and SVG strings. null always means "cannot be known": it is drawn
// as a gap or a dash, never as 0.

const orNoData = (value) => value ?? t("chart.no_data");
// All values of a chart as one sentence. days are dates as the server sends them.
const chartText = (label, days, values) =>
  t("chart.tip", { name: label, value: names(days.map((d, i) => t("chart.value", { name: calendar(d, "day"), value: orNoData(values[i]) }))) });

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
  return `<svg class="spark" viewBox="0 0 84 32" role="img" aria-label="${esc(chartText(label, days, values))}">${lines.join("")}` +
    `${dots.map(([x, y]) => `<circle cx="${x}" cy="${y}" r="3"/>`).join("")}</svg>`;
}

// Open items of a project by status. Without open items there is nothing to divide.
function mixBar(counts) {
  const shown = PRIORITY.filter((s) => counts[s]);
  if (!shown.length) return "";
  return `<span class="mix" role="img" aria-label="${esc(names(shown.map((s) => t("chart.value", { name: statusName(s), value: counts[s] }))))}">` +
    `${shown.map((s) => `<i class="st-${s}" style="flex:${counts[s]}"></i>`).join("")}</span>`;
}

// How busy a day was, 0 to 4. The day totals compare with the busiest day of the week.
const heatBand = (n) => (n < 2 ? n : n < 4 ? 2 : n < 8 ? 3 : 4);
const heatCell = (n, level) => (n == null ? "<b>—</b>" : `<b class="heat-${level}">${number(n)}</b>`);

function heatStrip(days, totals) {
  const top = Math.max(1, ...totals);
  const count = (n) => (n == null ? t("chart.no_data") : t("activity.count", { n }));
  return days.map((d, i) => `<div title="${tHtml("chart.tip", { name: calendar(d, "day"), value: count(totals[i]) })}">${heatCell(totals[i], Math.ceil((4 * totals[i]) / top))}<small>${esc(calendar(d, "strip"))}</small></div>`).join("");
}

function heatTable(days, bots, activity) {
  return `<table class="matrix"><thead><tr><th scope="col">${tHtml("filter.bot")}</th>${days.map((d) => `<th scope="col">${esc(calendar(d, "day"))}</th>`).join("")}</tr></thead><tbody>` +
    bots.map((b) => `<tr><th scope="row">${botTag(b)}</th>${activity[b].map((n) => `<td class="heat">${heatCell(n, heatBand(n))}</td>`).join("")}</tr>`).join("") + "</tbody></table>";
}

// Two bars per bucket. A bucket without data has a dash, one in the future has nothing.
// tick is the label below the bars, where there is little room.
function trendBars(buckets) {
  if (!buckets.some((b) => b.covered)) return `<p class="hint">${tHtml("chart.not_enough")}</p>`;
  const top = Math.max(1, ...buckets.map((b) => Math.max(b.created, b.done))), every = Math.ceil(buckets.length / 12);
  const text = (b) => t("chart.value", { name: b.label, value: b.covered ? t("trend.both", { created: b.created, closed: b.done }) : t("chart.no_data") });
  const all = t("chart.tip", { name: t("trend.title"), value: buckets.filter((b) => !b.future).map(text).join(t("common.clauses")) });
  return `<div class="bars${buckets.length > 12 ? " many" : ""}" role="img" aria-label="${esc(all)}">` +
    buckets.map((b, i) => `<div${b.future ? "" : ` title="${esc(text(b))}"`}><span>${b.covered ? `<i style="--v:${b.created / top}"></i><i style="--v:${b.done / top}"></i>` : b.future ? "" : "—"}</span>` +
      `<small>${i % every ? "&nbsp;" : esc(b.tick)}</small></div>`).join("") + "</div>";
}
