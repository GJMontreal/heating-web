import { get, put } from "./api.js";
import { report } from "./alert.js";
import { el } from "./dom.js";
import { clock } from "./format.js";
import { MAX_MINUTES, MIN_MINUTES, payload, problemWith } from "./minutes.js";

let onUpdated = null;
let form = null;
let message = null;
let saving = false;
let pending = false;
let rows = [];

function text(value) {
  return value === null ? "" : String(value);
}

function restore() {
  for (const row of rows) row.input.value = row.saved;
}

function buildForm(zones, writable) {
  rows = zones.map((zone) => {
    const input = el("input", { attrs: { type: "number", step: "1", min: String(MIN_MINUTES), max: String(MAX_MINUTES), placeholder: "default", "aria-label": `${zone.name} boost length in minutes` } });
    input.value = text(zone.minutes);
    input.disabled = !writable;
    input.addEventListener("change", submit);
    return { sensorPath: zone.sensor_path, saved: text(zone.minutes), input, row: el("tr", {}, [
      el("td", { text: zone.name }),
      el("td", { className: "num" }, [input]),
    ]) };
  });
  const table = el("table", { className: "history-table" }, [
    el("thead", {}, [el("tr", {}, [el("th", { text: "Zone" }), el("th", { className: "num", text: "Boost length (minutes)" })])]),
    el("tbody", {}, rows.map((row) => row.row)),
  ]);
  const notes = [
    el("p", { className: "muted note", text: `Changes save as you make them. The length is ${MIN_MINUTES} to ${MAX_MINUTES} minutes. An empty field uses the default from the Homebridge plugin config. A change applies to the next boost, and a boost that is running keeps its length.` }),
  ];
  if (!writable) notes.push(el("p", { className: "muted note", text: "The history card is not mounted, so settings cannot be saved.", attrs: { role: "alert" } }));
  return el("div", { className: "card" }, [el("h2", { text: "Boost length" }), table, ...notes]);
}

async function submit() {
  if (saving) {
    pending = true;
    return;
  }
  const entries = rows.map((row) => ({ sensorPath: row.sensorPath, text: row.input.value }));
  const problem = entries.map((entry) => problemWith(entry.text)).find((found) => found !== null);
  if (problem) {
    message.textContent = `Not saved: ${problem}`;
    restore();
    return;
  }
  saving = true;
  message.textContent = "Saving";
  try {
    const result = await put("/api/boost", payload(entries));
    message.textContent = "Saved";
    for (const row of rows) {
      const zone = result.zones.find((entry) => entry.sensor_path === row.sensorPath);
      row.saved = text(zone ? zone.minutes : null);
    }
  } catch (error) {
    message.textContent = `Not saved: ${error.message}`;
    restore();
  }
  saving = false;
  if (pending) {
    pending = false;
    submit();
  }
}

async function load() {
  try {
    const result = await get("/api/boost");
    report("boost", null);
    form.replaceChildren(buildForm(result.zones, result.writable));
    onUpdated(clock(new Date()));
  } catch (error) {
    if (error.status === null) report("boost", error);
    else form.replaceChildren(el("div", { className: "empty", text: error.message }));
  }
}

export function startBoost(container, updated) {
  onUpdated = updated;
  form = el("div");
  message = el("div", { className: "muted note", attrs: { role: "status" } });
  container.replaceChildren(form, message);
  load();
}

export function stopBoost() {
  rows = [];
  saving = false;
  pending = false;
}
