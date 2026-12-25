import assert from "node:assert/strict";
import test from "node:test";
import { liveChanged, livePid, markerLabel, mixedControllers, pidText, samePid } from "../../web/controller.js";

const GAINS = { kp: 1, ki: 0.01, kd: 0.5, integral_cap: 1 };

test("the live gains are the active service's published gains", () => {
  assert.deepEqual(livePid({ pid: GAINS }), GAINS);
});

test("no published gains read as null", () => {
  assert.equal(livePid(null), null);
  assert.equal(livePid(undefined), null);
  assert.equal(livePid({ control_value: 0 }), null);
  assert.equal(pidText(livePid(null)), "not published");
});

test("gains compare by value", () => {
  assert.equal(samePid(GAINS, { ...GAINS }), true);
  assert.equal(samePid(GAINS, { ...GAINS, kp: 2 }), false);
});

test("a v2 marker reads Live and any other marker reads unknown", () => {
  assert.equal(markerLabel("v2"), "Live");
  assert.equal(markerLabel("legacy"), "unknown controller");
  assert.equal(markerLabel("something new"), "unknown controller");
});

test("a change of gains inside the range is a live change", () => {
  const zone = { live: [{ controller: "v2", pid: GAINS }, { controller: "v2", pid: { ...GAINS, kp: 2 } }] };
  assert.equal(liveChanged(zone), true);
  assert.equal(liveChanged({ live: [{ controller: null, pid: null }, { controller: "v2", pid: GAINS }] }), false);
});

test("an old legacy marker beside v2 reads as mixed controllers", () => {
  const old = { live: [{ controller: "legacy", pid: GAINS }, { controller: "v2", pid: GAINS }] };
  assert.equal(mixedControllers([old]), true);
  assert.equal(mixedControllers([{ live: [{ controller: "v2", pid: GAINS }] }]), false);
  assert.equal(mixedControllers([{ live: [{ controller: null, pid: null }] }]), false);
});
