import assert from "node:assert/strict";
import test from "node:test";

import { byteSize, share, storageText } from "../../web/format.js";

test("a size under 1 KB is whole bytes", () => {
  assert.equal(byteSize(0), "0 B");
  assert.equal(byteSize(1023), "1023 B");
});

test("a larger size has one decimal in the largest fitting unit", () => {
  assert.equal(byteSize(1024), "1.0 KB");
  assert.equal(byteSize(1536), "1.5 KB");
  assert.equal(byteSize(5 * 1024 * 1024), "5.0 MB");
  assert.equal(byteSize(Math.round(7.4 * 1024 ** 3)), "7.4 GB");
});

test("the share is the part over the whole, kept between 0 and 1", () => {
  assert.equal(share(25, 100), 0.25);
  assert.equal(share(200, 100), 1);
  assert.equal(share(0, 100), 0);
});

test("the share is 0 without a total or a part", () => {
  assert.equal(share(5, 0), 0);
  assert.equal(share(null, 100), 0);
  assert.equal(share(5, null), 0);
});

test("the text names the used, total and free sizes", () => {
  const text = storageText({ mounted: true, history_bytes: 5 * 1024 ** 2, total_bytes: 8 * 1024 ** 3, free_bytes: 6 * 1024 ** 3 });
  assert.equal(text, "History 5.0 MB of 8.0 GB used, 6.0 GB free");
});

test("an unmounted card has its own text", () => {
  assert.equal(storageText({ mounted: false, history_bytes: null, total_bytes: null, free_bytes: null }), "History card not mounted");
});
