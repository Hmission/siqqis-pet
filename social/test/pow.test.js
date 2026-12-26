"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { SocialError } = require("../errors");
const { minePow, verifyPow, powPayload, powHash, leadingZeroBits } = require("../v1/pow");

function basePulse() {
  return {
    v: 1,
    kind: "siqqis.resonance.pulse.v1",
    pulse_id: "pulse-pow-1",
    session_key: "session",
    signing_key: "signing",
    display_name: "小银",
    avatar_pack: "pack",
    status_code: "working",
    tags: ["siqqis_core"],
    intent: "companion",
    geo_band: "wx4g0",
    time_bucket: "2026-12-11T10:30",
  };
}

test("PoW: minePow 生成可验证哈希且不修改入参", () => {
  const input = basePulse();
  const mined = minePow(input, { bits: 4, noncePrefix: "test" });
  assert.equal(input.pow, undefined);
  assert.equal(typeof mined.nonce, "string");
  assert.equal(typeof mined.pow, "string");
  assert.equal(verifyPow(mined, { bits: 4 }), true);
  assert.ok(leadingZeroBits(mined.pow) >= 4);
});

test("PoW: 篡改 pow/nonce/status 后校验失败", () => {
  const mined = minePow(basePulse(), { bits: 4, noncePrefix: "tamper" });
  assert.throws(() => verifyPow({ ...mined, pow: "00" }, { bits: 4 }), (err) => err instanceof SocialError);
  assert.throws(() => verifyPow({ ...mined, nonce: `${mined.nonce}-x` }, { bits: 4 }), (err) => err instanceof SocialError);
  assert.throws(() => verifyPow({ ...mined, status_code: "break" }, { bits: 4 }), (err) => err instanceof SocialError);
  assert.throws(() => verifyPow(mined, { bits: 20 }), (err) => err instanceof SocialError && err.code === "pow_insufficient");
});

test("PoW: powPayload 排除 pow/sig，powHash 稳定", () => {
  const payload = powPayload({ ...basePulse(), nonce: "n0", pow: "abc", sig: "def" });
  const parsed = JSON.parse(payload);
  assert.equal("pow" in parsed, false);
  assert.equal("sig" in parsed, false);
  assert.equal("nonce" in parsed, false);
  assert.equal(powHash(payload, "n1"), powHash(payload, "n1"));
  assert.notEqual(powHash(payload, "n1"), powHash(payload, "n2"));
});