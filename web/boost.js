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
let defaultRow = null;

function text(value) {
  return value === null ? "" : String(value);
}

function restore() {
  defaultRow.input.value = defaultRow.saved;
  for (const row of rows) row.input.value = row.saved;
}

function placeholderFor(saved) {
  return saved === "" ? "none" : saved;
}

function showDefault(saved) {
  defaultRow.saved = saved;
  for (const row of rows) row.input.placeholder = placeholderFor(saved);
}

function boostInput(label, writable) {
  const input = el("input", { attrs: { type: "number", step: "1", min: String(MIN_MINUTES), max: String(MAX_MINUTES), "aria-label": label } });
  input.disabled = !writable;
  input.addEventListener("change", submit);
  return input;
}

function buildForm(result) {
  const { zones, writable } = result;
  const saved = text(result.default_minutes);
  const defaultInput = boostInput("Default boost length in minutes", writable);
  defaultInput.value = saved;
  defaultInput.placeholder = "none";
  defaultRow = { saved, input: defaultInput };
  rows = zones.map((zone) => {
    const input = boostInput(`${zone.name} boost length in minutes`, writable);
    input.value = text(zone.minutes);
    input.placeholder = placeholderFor(saved);
    return { sensorPath: zone.sensor_path, saved: text(zone.minutes), input, row: el("tr", {}, [
      el("td", { text: zone.name }),
      el("td", { className: "num" }, [input]),
    ]) };
  });
  const table = el("table", { className: "history-table" }, [
    el("thead", {}, [el("tr", {}, [el("th", { text: "Zone" }), el("th", { className: "num", text: "Boost length (minutes)" })])]),
    el("tbody", {}, rows.map((row) => row.row)),
  ]);
  const defaultField = el("label", { className: "note" }, [el("span", { text: "Default boost length (minutes) " }), defaultInput]);
  const notes = [
    el("p", { className: "muted note", text: `Changes save as you make them. The length is ${MIN_MINUTES} to ${MAX_MINUTES} minutes. An empty zone field uses the default boost length. An empty default means none is saved, and the plugin then uses the Homebridge boostMinutes or 60. A change applies to the next boost, and a boost that is running keeps its length.` }),
  ];
  if (!writable) notes.push(el("p", { className: "muted note", text: "The history card is not mounted, so settings cannot be saved.", attrs: { role: "alert" } }));
  return el("div", { className: "card" }, [el("h2", { text: "Boost length" }), defaultField, table, ...notes]);
}

async function submit() {
  if (defaultRow === null) return;
  if (saving) {
    pending = true;
    return;
  }
  const entries = rows.map((row) => ({ sensorPath: row.sensorPath, text: row.input.value }));
  const problem = [defaultRow.input.value, ...entries.map((entry) => entry.text)].map(problemWith).find((found) => found !== null);
  if (problem) {
    message.textContent = `Not saved: ${problem}`;
    restore();
    return;
  }
  saving = true;
  message.textContent = "Saving";
  try {
    const result = await put("/api/boost", payload(defaultRow.input.value, entries));
    message.textContent = "Saved";
    showDefault(text(result.default_minutes));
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
    form.replaceChildren(buildForm(result));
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
  defaultRow = null;
  saving = false;
  pending = false;
}
