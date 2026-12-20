import { get } from "./api.js";
import { report } from "./alert.js";
import { legend, lineChart, sparkline, stateStrips, temperatureModel } from "./chart.js";
import { liveController } from "./controller.js";
import { el } from "./dom.js";
import { clock, temperature } from "./format.js";

const REFRESH_MS = 60000;
const RANGES = [
  ["30 minutes", { minutes: 30 }],
  ["1 hour", { hours: 1 }],
  ["6 hours", { hours: 6 }],
  ["24 hours", { hours: 24 }],
  ["7 days", { hours: 168 }],
];
const CUSTOM = "Custom";
const SERIES = ["temp", "target", "ctl", "sh_ctl", "hc", "sh_state", "out", "sw"];
const POINTS = 360;
const TABLE_ROWS = 24;
const BLUE = "var(--s1)";
const ORANGE = "var(--s2)";
const GRAY = "var(--ink-3)";
const INPUT = "var(--ink-2)";

let root = null;
let timer = null;
let loading = false;
let data = null;
let services = null;
let failure = null;
const state = { zone: null, range: "24 hours", table: false, from: "", to: "", window: null, problem: null };

function localInput(seconds) {
  const date = new Date(seconds * 1000 - new Date(seconds * 1000).getTimezoneOffset() * 60000);
  return date.toISOString().slice(0, 16);
}

function windowParams() {
  return state.range === CUSTOM ? { start: state.window.start, end: state.window.end } : RANGES.find(([text]) => text === state.range)[1];
}

function applyWindow() {
  const start = Date.parse(state.from) / 1000;
  const end = Date.parse(state.to) / 1000;
  if (Number.isNaN(start) || Number.isNaN(end)) {
    state.problem = "Choose a start and an end.";
  } else if (end <= start) {
    state.problem = "The end must be after the start.";
  } else if (end - start < 300 || end - start > 168 * 3600) {
    state.problem = "The window must be 5 minutes to 7 days long.";
  } else {
    state.problem = null;
    state.window = { start, end };
    state.range = CUSTOM;
    load();
    return;
  }
  render();
}

function pickCustom() {
  if (state.window === null) {
    const end = Math.floor(Date.now() / 1000);
    state.from = localInput(end - 6 * 3600);
    state.to = localInput(end);
  }
  state.range = CUSTOM;
  state.problem = null;
  if (state.window === null) {
    applyWindow();
  } else {
    load();
  }
}

function windowControls() {
  const field = (text, key) => {
    const input = el("input", { attrs: { type: "datetime-local", value: state[key] } });
    input.addEventListener("input", () => { state[key] = input.value; });
    return el("label", {}, [el("span", { text }), input]);
  };
  const apply = el("button", { className: "chip", text: "Show", attrs: { type: "button" } });
  apply.addEventListener("click", applyWindow);
  const nodes = [field("From", "from"), field("To", "to"), apply];
  if (state.problem !== null) nodes.push(el("span", { className: "muted", text: state.problem, attrs: { role: "alert" } }));
  return nodes;
}

function chip(text, pressed, onClick) {
  const node = el("button", { className: "chip", text, attrs: { type: "button", "aria-pressed": String(pressed) } });
  node.addEventListener("click", onClick);
  return node;
}

function lastValue(values) {
  for (let index = values.length - 1; index >= 0; index -= 1) {
    if (values[index] !== null) return values[index];
  }
  return null;
}

function side() {
  return liveController(services).label;
}

function control(value) {
  return value === null || value === undefined ? "no value" : value.toFixed(2);
}

function tempText(value) {
  return value === null || value === undefined ? "not set" : `${temperature(value)} °C`;
}

function reportText(value, time) {
  const when = new Date(time * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  return `${tempText(value)}, reported ${when}`;
}

function sparkCard(zone) {
  const latest = lastValue(zone.temp);
  const picture = sparkline(zone.model, data.start, data.end, BLUE)
    || el("div", { className: "muted spark-empty", text: "No readings in range" });
  const head = el("div", { className: "row" }, [
    el("b", { text: zone.name }),
    el("span", { className: "spacer" }),
    el("span", { className: "sec", text: latest === null ? "–" : `${temperature(latest)} °C` }),
  ]);
  const card = el("button", { className: "spark-card", attrs: { type: "button", "aria-pressed": String(zone.name === state.zone) } }, [head, picture]);
  card.addEventListener("click", () => {
    state.zone = zone.name;
    render();
  });
  return card;
}

function expand(history) {
  const blank = () => history.t.map(() => null);
  for (const zone of history.zones) {
    zone.t = history.t;
    zone.readings = zone.readings || { t: [], v: [] };
    for (const name of SERIES) if (zone[name].length === 0) zone[name] = blank();
  }
  for (const zone of history.zones) {
    zone.model = temperatureModel({ times: history.t, values: zone.temp, bucket: history.bucket_seconds, readings: zone.readings, end: history.end });
  }
  if (history.boiler.on.length === 0) history.boiler.on = blank();
  return history;
}

function everyNth(zone) {
  const step = Math.max(1, Math.round(zone.t.length / TABLE_ROWS));
  return zone.t.map((time, index) => index).filter((index) => index % step === 0);
}

function tableView(zone) {
  const head = el("tr", {}, ["Time", "Temperature °C", "Target °C", `${side()} control`, "Shadow control"].map((text, index) =>
    el("th", { className: index === 0 ? "" : "num", text })));
  const rows = everyNth(zone).map((index) => el("tr", {}, [
    el("td", { text: new Date(zone.t[index] * 1000).toLocaleString() }),
    el("td", { className: "num", text: temperature(zone.temp[index]) }),
    el("td", { className: "num", text: temperature(zone.target[index]) }),
    el("td", { className: "num", text: zone.legacy_available ? control(zone.ctl[index]) : "–" }),
    el("td", { className: "num", text: control(zone.sh_ctl[index]) }),
  ]));
  return el("table", { className: "history-table" }, [el("thead", {}, [head]), el("tbody", {}, rows)]);
}

function temperatureCard(zone) {
  const box = el("div", { className: "chart" });
  const card = el("div", { className: "card" }, [
    el("h2", { text: `${zone.name} temperature` }),
    legend([[BLUE, "Temperature"], [GRAY, "Target"]]),
    box,
  ]);
  return { card, draw: () => {
    const present = zone.temp.concat(zone.target, zone.model.knots.filter((knot) => knot[0] >= data.start).map((knot) => knot[1])).filter((value) => value !== null);
    if (present.length === 0) {
      box.replaceChildren(el("div", { className: "empty", text: "No temperature readings in this range." }));
      return;
    }
    lineChart(box, {
      label: `${zone.name} temperature and target`, times: zone.t, bucket: data.bucket_seconds, start: data.start, end: data.end,
      yMin: Math.floor(Math.min(...present) - 0.5), yMax: Math.ceil(Math.max(...present) + 0.5),
      series: [
        { name: "Temperature", color: BLUE, values: zone.temp, fmt: tempText, smooth: true, model: zone.model, fmtKnot: reportText },
        { name: "Target", color: GRAY, values: zone.target, step: true, fmt: tempText },
      ],
    });
  } };
}

function heatingCard(zone) {
  const chart = el("div", { className: "chart" });
  const strips = el("div", { className: "chart strips" });
  const notes = zone.legacy_available ? [] : [el("div", { className: "muted note", text: `No ${side().toLowerCase()} values for this zone. Only the shadow side is shown.` })];
  const card = el("div", { className: "card" }, [
    el("h2", { text: `${zone.name} heating` }),
    legend(zone.legacy_available ? [[BLUE, side()], [ORANGE, "Shadow"]] : [[ORANGE, "Shadow"]]),
    ...notes, chart, strips,
  ]);
  return { card, draw: () => {
    const series = [{ name: "Shadow control value", color: ORANGE, values: zone.sh_ctl, fmt: control }];
    if (zone.legacy_available) series.unshift({ name: `${side()} control value`, color: BLUE, values: zone.ctl, fmt: control });
    lineChart(chart, {
      label: `${zone.name} control value`, times: zone.t, bucket: data.bucket_seconds, start: data.start, end: data.end,
      yMin: 0, yMax: 1, tickFmt: (tick) => tick.toFixed(1), series,
    });
    const rows = [
      { name: "Valve output", color: BLUE, values: zone.out, verb: "open" },
      { name: "End switch", color: INPUT, values: zone.sw, verb: "open" },
      { name: "Boiler", color: BLUE, values: zone.system === "hydronic" ? data.boiler.on : [] },
      { name: `${side()} heating state`, color: BLUE, values: zone.legacy_available ? zone.hc : [] },
      { name: "Shadow heating state", color: BLUE, values: zone.sh_state },
    ].filter((row) => row.values.some((value) => value !== null));
    if (rows.length === 0) {
      strips.replaceChildren();
      return;
    }
    stateStrips(strips, { label: `${zone.name} valve, end switch, boiler and heating state over time`, times: zone.t,
      bucket: data.bucket_seconds, start: data.start, end: data.end, rows });
  } };
}

function render() {
  if (root === null) return;
  if (failure !== null) {
    root.replaceChildren(el("div", { className: "empty", text: failure }));
    return;
  }
  if (data === null) return;
  if (state.zone === null || !data.zones.some((zone) => zone.name === state.zone)) state.zone = data.zones.length ? data.zones[0].name : null;
  const zone = data.zones.find((entry) => entry.name === state.zone);
  const toolbar = el("div", { className: "toolbar" }, [
    el("span", { className: "label", text: "Range" }),
    ...RANGES.map(([text]) => chip(text, text === state.range, () => { state.range = text; state.problem = null; load(); })),
    chip(CUSTOM, state.range === CUSTOM, pickCustom),
    ...(state.range === CUSTOM ? windowControls() : []),
    el("span", { className: "sep" }),
    chip("Table view", state.table, () => { state.table = !state.table; render(); }),
  ]);
  const sparks = el("div", { className: "spark-grid" }, data.zones.map(sparkCard));
  const nodes = [toolbar, sparks];
  if (zone !== undefined) {
    if (state.table) {
      nodes.push(el("div", { className: "card" }, [el("h2", { text: `${zone.name} samples` }), tableView(zone)]));
    } else {
      const temperaturePart = temperatureCard(zone);
      const heatingPart = heatingCard(zone);
      nodes.push(el("div", { className: "grid wide" }, [temperaturePart.card, heatingPart.card]));
      root.replaceChildren(...nodes);
      temperaturePart.draw();
      heatingPart.draw();
      return;
    }
  }
  root.replaceChildren(...nodes);
}

async function load() {
  if (loading) return;
  loading = true;
  try {
    const [history, serviceResult] = await Promise.all([
      get("/api/history", { ...windowParams(), points: POINTS }),
      get("/api/services").catch(() => null),
    ]);
    data = expand(history);
    services = serviceResult;
    failure = null;
    report("history", null);
    onUpdated(clock(new Date()));
  } catch (error) {
    if (error.status === null) {
      report("history", error);
    } else {
      report("history", null);
      data = null;
      failure = error.message;
    }
  } finally {
    loading = false;
  }
  render();
}

let onUpdated = null;

export function startTrends(container, updated) {
  root = container;
  onUpdated = updated;
  load();
  timer = setInterval(() => {
    if (!document.hidden && state.range !== CUSTOM) load();
  }, REFRESH_MS);
}

export function stopTrends() {
  clearInterval(timer);
  timer = null;
  root = null;
}
