"use strict";
// The language of the pages: their words, dates and numbers, and the button that changes it.
// Loaded in <head> after words/*.js, so nothing is ever drawn in another language first.
// LANGUAGES has one entry per file in words/, in the order of the menu.

const LANGUAGE_KEY = "dashboard.language";
const knownLanguage = (tag) => (Object.hasOwn(LANGUAGES, tag ?? "") ? tag : null);

// The first language of the browser that the pages speak. Any kind of Chinese gets the Chinese one.
function browserLanguage() {
  const family = (tag) => String(tag).toLowerCase().split("-")[0];
  for (const tag of navigator.languages ?? []) {
    const found = Object.keys(LANGUAGES).find((l) => family(l) === family(tag));
    if (found) return found;
  }
  return "en";
}

let language;
const formats = new Map(); // Intl objects are slow to make
function useLanguage(tag) {
  language = tag;
  formats.clear();
  document.documentElement.lang = tag;
}
// The reader's own choice wins. A stored value that is no language here counts as no choice.
function firstLanguage() {
  let stored = null;
  try { stored = localStorage.getItem(LANGUAGE_KEY); } catch (e) { /* the browser refuses storage */ }
  return knownLanguage(stored) || browserLanguage();
}
useLanguage(firstLanguage());

// ---------------------------------------------------------------- words
// HTML that this program made. Everything else that goes into a sentence is text from outside.
class Html { constructor(html) { this.html = html; } }
const safeHtml = (text) => new Html(text);

function fill(key, values, word, value) {
  let text = LANGUAGES[language].words[key];
  if (typeof text !== "string") text = text[format("plural", () => new Intl.PluralRules(LANGUAGES[language].locale)).select(values.n)] ?? text.other;
  // Every second part is the name of a value. What a value says is never looked at again.
  return text.split(/\{(\w+)\}/).map((part, i) => (i % 2 ? value(values[part]) : word(part))).join("");
}
const plain = (v) => (typeof v === "number" ? number(v) : String(v));

// A sentence as text, for textContent and attributes (there with esc()).
const t = (key, values = {}) => fill(key, values, (word) => word, plain);
// A sentence as HTML. Its values are escaped, too, unless they are safeHtml("…").
const tHtml = (key, values = {}) => fill(key, values, esc, (v) => (v instanceof Html ? v.html : esc(plain(v))));

const has = (key) => Object.hasOwn(LANGUAGES[language].words, key);
const names = (list) => list.join(t("common.names"));

// What the server says is wrong: { code, values }. A code that is not known here, for example from a
// newer server, gets a general sentence. An old version stored whole Chinese sentences.
function problemText(problem) {
  if (problem?.code === "old_text" && language === "zh-Hant-TW") return String(problem.text);
  const key = `server.${problem?.code}`, values = {};
  for (const [name, v] of Object.entries(problem ?? {})) values[name] = Array.isArray(v) ? names(v.map(String)) : String(v); // no "1,234" in an id
  return t(has(key) ? key : "server.unknown", values);
}

// The fixed words of index.html: data-t names the text, data-t-label the aria-label, data-t-tip that and the title.
function applyWords() {
  for (const el of document.querySelectorAll("[data-t]")) el.textContent = t(el.dataset.t);
  for (const el of document.querySelectorAll("[data-t-label]")) el.setAttribute("aria-label", t(el.dataset.tLabel));
  for (const el of document.querySelectorAll("[data-t-tip]")) { el.title = t(el.dataset.tTip); el.setAttribute("aria-label", el.title); }
}

// ---------------------------------------------------------------- numbers and dates
function format(key, make) {
  if (!formats.has(key)) formats.set(key, make());
  return formats.get(key);
}
const number = (n) => format("number", () => new Intl.NumberFormat(LANGUAGES[language].locale)).format(n);

// 3 days, 5 hours, 20 minutes. unit: "day", "hour" or "minute".
const duration = (n, unit) => spaced(format(unit, () => new Intl.NumberFormat(LANGUAGES[language].locale, { style: "unit", unit, unitDisplay: "short" })).format(n));

// Chinese is written with a space between a number and a word, Japanese without one.
function spaced(text) {
  if (language === "zh-Hant-TW") return text.replace(/\d(?=[年月日])|[年月](?=\d)/g, "$& ");
  return language === "ja" ? text.replace(/(\d) (?=[^\d])/g, "$1") : text;
}

const dateFormat = (kind, zone) => format(`${kind} ${zone}`, () => new Intl.DateTimeFormat(LANGUAGES[language].locale, { ...LANGUAGES[language].dates[kind], timeZone: zone }));
// A moment in ms, in the given time zone; undefined means the zone of the browser.
const moment = (ms, kind, zone) => spaced(dateFormat(kind, zone).format(new Date(ms)));
// A date of the calendar as the server sends it, "2026-12-24". It is the same day in every zone.
const calendar = (iso, kind) => moment(iso, kind, "UTC");
function calendarWeek(first, last) {
  if (LANGUAGES[language].dates.week) return dateFormat("week", "UTC").formatRange(new Date(first), new Date(last));
  return t("trend.range", { from: calendar(first, "week_from"), to: calendar(last, "week_to") });
}

// ---------------------------------------------------------------- text from outside
// Titles, notes, comments and names are never translated, and nobody says what language they are in.
// Kana are only used in Japanese. Anything else gets lang="", "not known", so that Chinese is not
// drawn with Japanese characters, or the other way round, because of the language of the page.
const textLanguage = (text) => (/[ぁ-ゖァ-ヺｦ-ﾝ]/.test(text) ? "ja" : "");

// What privacy.py wrote into such a text in place of something else.
const ownText = (text) => String(text ?? "").replaceAll("[已遮蔽]", () => t("item.masked"));
const own = (text) => `<span lang="${textLanguage(text)}">${esc(ownText(text))}</span>`;

const NO_PROJECT = "未分類"; // what the server calls the group of items without a project, in every language
const projectName = (name) => (name === NO_PROJECT ? t("projects.none") : name);
const projectHtml = (name) => (name === NO_PROJECT ? esc(t("projects.none")) : own(name));

// ---------------------------------------------------------------- the button and its menu
const GLOBE = '<svg aria-hidden="true" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3q-8 9 0 18M12 3q8 9 0 18"/></svg>';

function drawLanguageMenu() {
  const button = document.getElementById("language"), menu = document.getElementById("languages");
  button.title = t("language.button", { name: LANGUAGES[language].name });
  button.setAttribute("aria-label", button.title); // with the current choice, so a screen reader says it
  button.innerHTML = GLOBE;
  menu.setAttribute("aria-label", t("language.menu"));
  menu.innerHTML = Object.entries(LANGUAGES).map(([tag, { name }]) =>
    `<button role="menuitemradio" tabindex="-1" lang="${tag}" data-language="${tag}" aria-checked="${tag === language}">${name}</button>`).join("");
}

function setUpLanguageMenu(change) { // change(tag) calls useLanguage() and draws the page again
  const button = document.getElementById("language"), menu = document.getElementById("languages");
  const close = (focus) => {
    menu.hidden = true;
    button.setAttribute("aria-expanded", "false");
    if (focus) button.focus({ preventScroll: true });
  };
  const open = () => {
    menu.hidden = false;
    button.setAttribute("aria-expanded", "true");
    menu.querySelector("[aria-checked=true]").focus({ preventScroll: true });
  };
  button.onclick = () => (menu.hidden ? open() : close(true));
  button.onkeydown = (e) => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    open();
  };
  menu.onkeydown = (e) => {
    const items = [...menu.children], at = items.indexOf(document.activeElement);
    const to = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: -1 }[e.key];
    if (e.key === "Escape" || e.key === "Tab") close(true); // Tab goes on from the button
    if (e.key !== "Tab" && (to !== undefined || e.key === "Escape")) e.preventDefault();
    if (to !== undefined) items.at(to % items.length).focus();
  };
  menu.onclick = (e) => {
    const tag = e.target.closest("[data-language]")?.dataset.language;
    if (!tag) return;
    try { localStorage.setItem(LANGUAGE_KEY, tag); } catch (err) { /* it holds until the page is left */ }
    close(false);
    change(tag);
    button.focus({ preventScroll: true });
  };
  document.addEventListener("pointerdown", (e) => { if (!menu.hidden && !menu.contains(e.target) && !button.contains(e.target)) close(false); });
  drawLanguageMenu();
}
