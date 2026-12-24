"use strict";
// Light or dark. Loaded in <head>, so the page is never drawn in the wrong one first.
// Without a choice the system decides. Only a choice that differs from the system is kept.

const THEME_KEY = "dashboard.appearance";
const THEME_ICON = {
  light: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5M17.5 17.5L19 19M5 19l1.5-1.5M17.5 6.5L19 5"/>',
  dark: '<path d="M20.6 14A9 9 0 0 1 10 3.4 9 9 0 1 0 20.6 14Z"/>',
};
const systemDark = matchMedia("(prefers-color-scheme: dark)");
let themeChoice = null; // also keeps it for this page when the browser refuses storage
try { themeChoice = localStorage.getItem(THEME_KEY); } catch (e) { /* follow the system */ }

const systemTheme = () => (systemDark.matches ? "dark" : "light");
const otherTheme = () => ((themeChoice || systemTheme()) === "dark" ? "light" : "dark");

function applyTheme() {
  if (!["light", "dark"].includes(themeChoice) || themeChoice === systemTheme()) themeChoice = null;
  if (themeChoice) document.documentElement.dataset.theme = themeChoice;
  else delete document.documentElement.dataset.theme;
  try {
    if (themeChoice) localStorage.setItem(THEME_KEY, themeChoice);
    else localStorage.removeItem(THEME_KEY);
  } catch (e) { /* kept in memory */ }

  const button = document.getElementById("theme");
  if (!button) return; // still in <head>
  const target = otherTheme(); // the button shows where a click leads
  button.title = t(target === "dark" ? "theme.dark" : "theme.light");
  button.setAttribute("aria-label", button.title);
  button.innerHTML = `<svg aria-hidden="true" viewBox="0 0 24 24">${THEME_ICON[target]}</svg>`;
}

function switchTheme() {
  themeChoice = otherTheme();
  applyTheme();
  document.getElementById("theme").firstElementChild.classList.add("turn");
}

systemDark.addEventListener("change", applyTheme);
applyTheme();
