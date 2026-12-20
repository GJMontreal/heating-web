import { get, put } from "./api.js";
import { report } from "./alert.js";
import { el, status } from "./dom.js";
import { clock } from "./format.js";

const REFRESH_MS = 10000;
const SECONDS_PER_MINUTE = 60;

let root = null;
let timer = null;
let onUpdated = null;
let banner = null;
let form = null;
let message = null;
let saving = false;
let pending = null;

function number(value) {
  return el("input", { attrs: { type: "number", step: "any", value: value === null ? "" : String(value) } });
}

function limit(input) {
  return input.value.trim() === "" ? null : Number(input.value);
}

function bannerNodes(state) {
  if (state === null) return [status("warn", "⚠", "No alarm state yet. The alarm service has not reported.")];
  if (!state.active) return [status("good", "✓", "No alarm")];
  const reasons = (state.reasons || []).map((reason) => el("li", { text: `${reason.zone ? `${reason.zone}: ` : ""}${reason.kind}${reason.detail ? `, ${reason.detail}` : ""}` }));
  return [status("crit", "✖", `Alarm active since ${state.since || "unknown"}`), el("ul", {}, reasons)];
}

function buildForm(settings, writable) {
  const stale = number(settings.stale_seconds / SECONDS_PER_MINUTE);
  const heartbeat = number(settings.heartbeat_seconds);
  const rows = Object.entries(settings.zones).map(([name, zone]) => {
    const alarm = el("input", { attrs: { type: "checkbox" } });
    alarm.checked = zone.alarm;
    const low = number(zone.min);
    const high = number(zone.max);
    return { name, alarm, low, high, row: el("tr", {}, [
      el("td", { text: name }),
      el("td", {}, [alarm]),
      el("td", { className: "num" }, [low]),
      el("td", { className: "num" }, [high]),
    ]) };
  });
  const fields = { stale, heartbeat, rows };
  const inputs = [stale, heartbeat, ...rows.flatMap((entry) => [entry.alarm, entry.low, entry.high])];
  for (const input of inputs) {
    input.disabled = !writable;
    input.addEventListener("change", () => submit(fields));
  }
  const table = el("table", { className: "history-table" }, [
    el("thead", {}, [el("tr", {}, [el("th", { text: "Zone" }), el("th", { text: "Alarm" }),
      el("th", { className: "num", text: "Lowest °C" }), el("th", { className: "num", text: "Highest °C" })])]),
    el("tbody", {}, rows.map((entry) => entry.row)),
  ]);
  const notes = [
    el("p", { className: "muted note", text: "Changes save as you make them. A zone with Alarm off raises no stale or range alarm. An empty limit means no limit. The controller heartbeat always raises an alarm." }),
  ];
  if (!writable) notes.push(el("p", { className: "muted note", text: "The history card is not mounted, so settings cannot be saved.", attrs: { role: "alert" } }));
  return el("div", { className: "card" }, [
    el("h2", { text: "Alarm settings" }),
    el("div", { className: "toolbar" }, [
      el("label", {}, ["Reading is stale after (minutes)", stale]),
      el("label", {}, ["Heartbeat is stale after (seconds)", heartbeat]),
    ]),
    table, ...notes,
  ]);
}

function collect({ stale, heartbeat, rows }) {
  const zones = {};
  for (const entry of rows) zones[entry.name] = { alarm: entry.alarm.checked, min: limit(entry.low), max: limit(entry.high) };
  return { stale_seconds: Math.round(Number(stale.value) * SECONDS_PER_MINUTE), heartbeat_seconds: Math.round(Number(heartbeat.value)), zones };
}

async function submit(fields) {
  if (saving) {
    pending = fields;
    return;
  }
  saving = true;
  message.textContent = "Saving";
  try {
    const result = await put("/api/alarms", collect(fields));
    message.textContent = "Saved";
    banner.replaceChildren(...bannerNodes(result.state));
  } catch (error) {
    message.textContent = `Not saved: ${error.message}`;
  }
  saving = false;
  if (pending !== null) {
    const next = pending;
    pending = null;
    submit(next);
  }
}

async function load(first) {
  try {
    const result = await get("/api/alarms");
    report("alarms", null);
    banner.replaceChildren(...bannerNodes(result.state));
    if (first) form.replaceChildren(buildForm(result.settings, result.writable));
    onUpdated(clock(new Date()));
  } catch (error) {
    if (error.status === null) report("alarms", error);
    else form.replaceChildren(el("div", { className: "empty", text: error.message }));
  }
}

export function startAlarms(container, updated) {
  root = container;
  onUpdated = updated;
  banner = el("div", { className: "card" });
  form = el("div");
  message = el("div", { className: "muted note", attrs: { role: "status" } });
  root.replaceChildren(banner, form, message);
  load(true);
  timer = setInterval(() => {
    if (!document.hidden) load(false);
  }, REFRESH_MS);
}

export function stopAlarms() {
  clearInterval(timer);
  timer = null;
  root = null;
}
