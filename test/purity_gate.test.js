"use strict";
// W1/W4 守卫：品牌中立化扫描器正负对照 + 全仓零违禁词回归门。
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

const SCAN_PATH = path.join(__dirname, "..", "scripts", "scan_purity.mjs");

test("purity scanner positive/negative control", async () => {
  const mod = await import(pathToFileURL(SCAN_PATH).href);
  assert.equal(mod.selfTest(), true);
});

test("tracked text + path names carry zero forbidden brand tokens", async () => {
  const mod = await import(pathToFileURL(SCAN_PATH).href);
  const hits = mod.scan();
  assert.deepEqual(hits, [], `forbidden brand tokens remain: ${JSON.stringify(hits.slice(0, 8))}`);
});
