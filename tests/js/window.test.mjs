import assert from "node:assert/strict";
import test from "node:test";

import { problemWith } from "../../web/window.js";

test("a window of one hour is valid", () => {
  assert.equal(problemWith("2026-12-20T10:00", "2026-12-20T11:00"), null);
});

test("an empty field asks for a start and an end", () => {
  assert.match(problemWith("", "2026-12-20T11:00"), /Choose/);
  assert.match(problemWith("2026-12-20T10:00", ""), /Choose/);
});

test("an end at or before the start is refused", () => {
  assert.match(problemWith("2026-12-20T11:00", "2026-12-20T11:00"), /after the start/);
  assert.match(problemWith("2026-12-20T11:00", "2026-12-20T10:00"), /after the start/);
});

test("the window must be 5 minutes to 7 days", () => {
  assert.equal(problemWith("2026-12-20T10:00", "2026-12-20T10:05"), null);
  assert.match(problemWith("2026-12-20T10:00", "2026-12-20T10:04"), /5 minutes to 7 days/);
  assert.equal(problemWith("2026-12-01T12:00", "2026-12-08T12:00"), null);
  assert.match(problemWith("2026-12-01T12:00", "2026-12-08T12:01"), /5 minutes to 7 days/);
});
