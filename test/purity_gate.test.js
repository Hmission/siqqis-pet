"use strict";
// W1 守卫：品牌中立化扫描器正负对照（三违禁词见 docs/BRAND_NEUTRALITY_CONTRACT.md）。
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { pathToFileURL } = require("node:url");

const SCAN_PATH = path.join(__dirname, "..", "scripts", "scan_purity.mjs");

test("purity scanner positive/negative control", async () => {
  const mod = await import(pathToFileURL(SCAN_PATH).href);
  assert.equal(mod.selfTest(), true);
});
