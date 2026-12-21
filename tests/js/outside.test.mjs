import assert from "node:assert/strict";
import test from "node:test";

import { OUTSIDE_NAME, STALE, outsideSeries, outsideValues } from "../../web/outside.js";

const tempText = (value) => String(value);

test("a point with no observation within the stale limit is a gap", () => {
  const values = outsideValues([0, 100, 10000], { t: [50], v: [-4] }, 3600);

  assert.deepEqual(values, [-4, -4, null]);
});

test("a point between two observations is interpolated when both are within the limit", () => {
  const values = outsideValues([0, 500, 1000], { t: [0, 1000], v: [-6, -4] }, 3600);

  assert.deepEqual(values, [-6, -5, -4]);
});

test("a point between observations farther apart than twice the limit is a gap in the middle", () => {
  const values = outsideValues([0, 5000, 10000], { t: [0, 10000], v: [-6, -4] }, 3600);

  assert.deepEqual(values, [-6, null, -4]);
});

test("an observation before the window anchors the left edge", () => {
  const values = outsideValues([1000, 2000], { t: [-500], v: [3] }, 3600);

  assert.deepEqual(values, [3, 3]);
});

test("the default limit is the named constant", () => {
  assert.equal(STALE, 3600);
  assert.deepEqual(outsideValues([STALE + 1], { t: [0], v: [1] }), [null]);
  assert.deepEqual(outsideValues([STALE], { t: [0], v: [1] }), [1]);
});

test("an empty list of observations gives no series", () => {
  assert.equal(outsideSeries([0, 10], { t: [], v: [] }, tempText), null);
  assert.equal(outsideSeries([], { t: [0], v: [1] }, tempText), null);
});

test("the series is named Outside and carries the aligned values", () => {
  const series = outsideSeries([0, 10], { t: [0], v: [2] }, tempText);

  assert.equal(series.name, OUTSIDE_NAME);
  assert.equal(OUTSIDE_NAME, "Outside");
  assert.deepEqual(series.values, [2, 2]);
  assert.equal(series.fmt, tempText);
});
