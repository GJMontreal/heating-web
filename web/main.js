import { startAlarms, stopAlarms } from "./alarms.js";
import { startBoost, stopBoost } from "./boost.js";
import { startLive, stopLive } from "./live.js";
import { startCompare, stopCompare } from "./compare.js";
import { startLogs, stopLogs } from "./logs.js";
import { startTrends, stopTrends } from "./trends.js";
import { startSite } from "./site.js";
import { startStorage } from "./storage.js";
import { startVersions } from "./versions.js";

const VIEWS = {
  live: { root: document.getElementById("view-live"), start: startLive, stop: stopLive },
  trends: { root: document.getElementById("view-trends"), start: startTrends, stop: stopTrends },
  logs: { root: document.getElementById("view-logs"), start: startLogs, stop: stopLogs },
  compare: { root: document.getElementById("view-compare"), start: startCompare, stop: stopCompare },
  alarms: { root: document.getElementById("view-alarms"), start: startAlarms, stop: stopAlarms },
  boost: { root: document.getElementById("view-boost"), start: startBoost, stop: stopBoost },
};
const DEFAULT_VIEW = "live";
const updated = document.getElementById("updated");
const theme = document.getElementById("theme");
let current = null;

function showUpdated(time) {
  updated.textContent = `updated ${time}`;
}

function show(name) {
  if (current === name) return;
  if (current !== null) VIEWS[current].stop();
  current = name;
  updated.textContent = "";
  for (const [key, view] of Object.entries(VIEWS)) {
    view.root.hidden = key !== name;
    view.root.replaceChildren();
  }
  for (const link of document.querySelectorAll("nav a")) {
    if (link.dataset.view === name) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  VIEWS[name].start(VIEWS[name].root, showUpdated);
}

function route() {
  const name = location.hash.slice(1);
  show(Object.keys(VIEWS).includes(name) ? name : DEFAULT_VIEW);
}

function setTheme(dark) {
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  theme.textContent = dark ? "Light" : "Dark";
}

theme.addEventListener("click", () => setTheme(document.documentElement.dataset.theme !== "dark"));
setTheme(matchMedia("(prefers-color-scheme: dark)").matches);
window.addEventListener("hashchange", route);
startSite();
startVersions();
startStorage();
route();
