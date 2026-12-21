import assert from "node:assert/strict";
import test from "node:test";

import { OUTSIDE_NAME, STALE, outsideSeries, outsideValues } from "../../web/outside.js";

const tempText = (value) => String(value);
const build = (times, observations, end = times[times.length - 1]) =>
  outsideSeries({ times, observations, bucket: 10, end, fmt: tempText, fmtKnot: tempText });

test("a point holds the last observation within the stale limit", () => {
  const values = outsideValues([0, 100, 10000], { t: [50], v: [-4] }, 3600);

  assert.deepEqual(values, [null, -4, null]);
});

test("a point holds an observation that came before the window", () => {
  const values = outsideValues([1000, 2000], { t: [-500], v: [3] }, 3600);

  assert.deepEqual(values, [3, 3]);
});

test("a point takes the newest observation at or before it", () => {
  const values = outsideValues([0, 500, 1000], { t: [0, 1000], v: [-6, -4] }, 3600);

  assert.deepEqual(values, [-6, -6, -4]);
});

test("the default limit is the named constant", () => {
  assert.equal(STALE, 3600);
  assert.deepEqual(outsideValues([STALE + 1], { t: [0], v: [1] }), [null]);
  assert.deepEqual(outsideValues([STALE], { t: [0], v: [1] }), [1]);
});

test("an empty list of observations gives no series", () => {
  assert.equal(build([0, 10], { t: [], v: [] }), null);
  assert.equal(build([], { t: [0], v: [1] }), null);
});

test("the series is named Outside and draws a curve through the observations", () => {
  const times = [0, 10, 20, 30, 40];
  const series = build(times, { t: [0, 20, 40], v: [1, 2, 3] });

  assert.equal(series.name, OUTSIDE_NAME);
  assert.equal(OUTSIDE_NAME, "Outside");
  assert.equal(series.smooth, true);
  assert.deepEqual(series.model.knots, [[0, 1], [20, 2], [40, 3]]);
  assert.equal(series.model.curves.length, 1);
  assert.equal(series.fmt, tempText);
});

const reported = (value, time) => `${value}, reported ${time}`;
const knotText = (observations) =>
  outsideSeries({ times: [0, 10], observations, bucket: 10, end: 10, fmt: tempText, fmtKnot: reported }).fmtKnot;

test("the knot text ends with the station name of that observation", () => {
  const fmtKnot = knotText({ t: [0, 10], v: [-2.6, -2.4], s: ["McTavish", "Atwater"] });

  assert.equal(fmtKnot(-2.6, 0), "-2.6, reported 0, McTavish");
  assert.equal(fmtKnot(-2.4, 10), "-2.4, reported 10, Atwater");
});

test("a null, empty or missing station adds nothing", () => {
  assert.equal(knotText({ t: [0, 10], v: [1, 2], s: [null, "A"] })(1, 0), "1, reported 0");
  assert.equal(knotText({ t: [0, 10], v: [1, 2], s: ["", "A"] })(1, 0), "1, reported 0");
  assert.equal(knotText({ t: [0, 10], v: [1, 2] })(1, 0), "1, reported 0");
});

test("the series draws no marker for each observation", () => {
  const series = build([0, 10, 20], { t: [0, 10, 20], v: [1, 2, 3] });

  assert.equal(series.markers, false);
});
