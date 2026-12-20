import assert from "node:assert/strict";
import test from "node:test";

import { payload, problemWith } from "../../web/minutes.js";

test("an empty field is valid and means the default", () => {
  assert.equal(problemWith(""), null);
  assert.equal(problemWith("  "), null);
});

test("a whole number from 5 to 240 is valid", () => {
  assert.equal(problemWith("5"), null);
  assert.equal(problemWith("240"), null);
  assert.equal(problemWith("60"), null);
});

test("a value outside 5 to 240 is refused", () => {
  assert.match(problemWith("4"), /5 to 240/);
  assert.match(problemWith("241"), /5 to 240/);
  assert.match(problemWith("-10"), /5 to 240/);
});

test("a fraction or text is refused", () => {
  assert.match(problemWith("7.5"), /whole number/);
  assert.match(problemWith("abc"), /whole number/);
});

test("the payload leaves out a zone with an empty field", () => {
  const entries = [{ sensorPath: "/a", text: "45" }, { sensorPath: "/b", text: "" }, { sensorPath: "/c", text: " 90 " }];

  assert.deepEqual(payload("", entries), { zones: { "/a": { minutes: 45 }, "/c": { minutes: 90 } } });
});

test("the payload carries the default beside the zones", () => {
  const entries = [{ sensorPath: "/a", text: "" }, { sensorPath: "/b", text: "20" }];

  assert.deepEqual(payload(" 45 ", entries), { default_minutes: 45, zones: { "/b": { minutes: 20 } } });
});

test("an empty default leaves the key out", () => {
  assert.deepEqual(payload("  ", []), { zones: {} });
});
