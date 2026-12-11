"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");

const { SocialError } = require("../errors");
const {
  RESONANCE_THRESHOLD,
  scorePulse,
  shouldShow,
  resonanceReason,
  isSelfPulse,
  dedupePulses,
  selectCandidates,
} = require("../v1/resonance");
const v1 = require("../v1/index");

function makeSelf(overrides = {}) {
  return {
    pulse_id: "self-1",
    session_key: "sess-self",
    tags: ["anime", "game"],
    geo_band: "wx4g0",
    time_bucket: "2026-01-01T10:00",
    intent: "companion",
    ...overrides,
  };
}

function makePulse(overrides = {}) {
  return {
    pulse_id: "p-1",
    session_key: "sess-a",
    tags: [],
    geo_band: "wx4g0",
    time_bucket: "2026-01-01T10:00",
    intent: "companion",
    ...overrides,
  };
}

test("RESONANCE_THRESHOLD 固定为 4", () => {
  assert.equal(RESONANCE_THRESHOLD, 4);
});

test("scorePulse: 全匹配 shared=2 → 3*2+2+2+1=11", () => {
  const self = makeSelf();
  const pulse = makePulse({ tags: ["anime", "game"] });
  assert.equal(scorePulse(self, pulse), 11);
});

test("scorePulse: 零匹配 → 0", () => {
  const self = makeSelf({ tags: ["x"], geo_band: "abc12", time_bucket: "2026-01-01T09:00", intent: "walk" });
  const pulse = makePulse({ tags: ["y"], geo_band: "def23", time_bucket: "2026-01-01T08:00", intent: "focus" });
  assert.equal(scorePulse(self, pulse), 0);
});

test("scorePulse: 加法式各权重独立可验", () => {
  const offGeoTimeIntent = { geo_band: "zzzzz", time_bucket: "2026-01-01T09:00", intent: "walk" };
  assert.equal(scorePulse(makeSelf(), makePulse({ tags: ["anime"], ...offGeoTimeIntent })), 3);
  assert.equal(scorePulse(makeSelf(), makePulse({ tags: [], geo_band: "wx4g0", time_bucket: "2026-01-01T09:00", intent: "walk" })), 2);
  assert.equal(scorePulse(makeSelf(), makePulse({ tags: [], geo_band: "zzzzz", time_bucket: "2026-01-01T10:00", intent: "walk" })), 2);
  assert.equal(scorePulse(makeSelf(), makePulse({ tags: [], geo_band: "zzzzz", time_bucket: "2026-01-01T09:00", intent: "companion" })), 1);
  assert.equal(scorePulse(makeSelf(), makePulse({ tags: ["anime", "extra"], geo_band: "wx4g0", time_bucket: "2026-01-01T10:00", intent: "companion" })), 3 + 2 + 2 + 1);
});

test("scorePulse: 不修改入参", () => {
  const self = makeSelf();
  const pulse = makePulse({ tags: ["anime", "game"] });
  const selfSnapshot = JSON.stringify(self);
  const pulseSnapshot = JSON.stringify(pulse);
  scorePulse(self, pulse);
  resonanceReason(self, pulse);
  assert.equal(JSON.stringify(self), selfSnapshot);
  assert.equal(JSON.stringify(pulse), pulseSnapshot);
});

test("scorePulse: 非法输入抛 SocialError", () => {
  assert.throws(() => scorePulse(null, makePulse()), SocialError);
  assert.throws(() => scorePulse(makeSelf(), "not-an-object"), SocialError);
  assert.throws(() => scorePulse(makeSelf({ tags: "anime" }), makePulse()), SocialError);
  assert.throws(() => scorePulse(makeSelf(), makePulse({ tags: [1] })), SocialError);
});

test("shouldShow: >=4 true，<4 false", () => {
  assert.equal(shouldShow(4), true);
  assert.equal(shouldShow(11), true);
  assert.equal(shouldShow(3), false);
  assert.equal(shouldShow(0), false);
  assert.throws(() => shouldShow("4"), SocialError);
  assert.throws(() => shouldShow(NaN), SocialError);
});

test("isSelfPulse: session_key 相同为 true，不同为 false", () => {
  const self = makeSelf({ session_key: "sess-self" });
  assert.equal(isSelfPulse(self, makePulse({ session_key: "sess-self" })), true);
  assert.equal(isSelfPulse(self, makePulse({ session_key: "sess-other" })), false);
  assert.throws(() => isSelfPulse(self, makePulse({ session_key: "" })), SocialError);
});

test("dedupePulses: 同 session_key 只保留首条，不同保留", () => {
  const first = makePulse({ pulse_id: "p-1", session_key: "sess-a" });
  const dup = makePulse({ pulse_id: "p-2", session_key: "sess-a" });
  const other = makePulse({ pulse_id: "p-3", session_key: "sess-b" });
  const out = dedupePulses([first, dup, other]);
  assert.equal(out.length, 2);
  assert.equal(out[0], first);
  assert.equal(out[1], other);
});

test("dedupePulses: 非法输入抛 SocialError", () => {
  assert.throws(() => dedupePulses("not-an-array"), SocialError);
  assert.throws(() => dedupePulses([makePulse({ session_key: "" })]), SocialError);
});

test("selectCandidates: 过滤自脉冲/去重/过阈值/降序/同分按 pulse_id/limit 默认 3", () => {
  const self = makeSelf();
  const pulses = [
    makePulse({ pulse_id: "z-1", session_key: "sess-self", tags: ["anime", "game"] }),
    makePulse({ pulse_id: "b-2", session_key: "sess-a", tags: ["anime", "game"], geo_band: "wx4g0", time_bucket: "2026-01-01T10:00", intent: "companion" }),
    makePulse({ pulse_id: "a-1", session_key: "sess-b", tags: ["anime", "game"], geo_band: "wx4g0", time_bucket: "2026-01-01T10:00", intent: "companion" }),
    makePulse({ pulse_id: "c-3", session_key: "sess-c", tags: ["anime"] }),
    makePulse({ pulse_id: "d-4", session_key: "sess-d", tags: ["anime", "game"] }),
    makePulse({ pulse_id: "e-5", session_key: "sess-a", tags: ["anime", "game"] }),
  ];
  const out = selectCandidates({ self, pulses, sessionKey: "sess-self" });
  assert.equal(out.length, 3);
  assert.deepEqual(out.map((c) => c.pulse.pulse_id), ["a-1", "b-2", "d-4"]);
  assert.equal(out[0].score, 11);
  assert.equal(out[2].score, 11);
  assert.deepEqual(out[0].reasons, ["shared_tags", "same_geo", "same_bucket", "intent_match"]);
});

test("selectCandidates: 不返回低于阈值的候选", () => {
  const out = selectCandidates({
    self: makeSelf(),
    pulses: [makePulse({ tags: ["anime"], geo_band: "zzzzz", time_bucket: "2026-01-01T09:00", intent: "help" })],
    sessionKey: "sess-self",
  });
  assert.equal(out.length, 0);
});

test("selectCandidates: limit 自定义与非法值抛错", () => {
  const self = makeSelf();
  const pulses = [
    makePulse({ pulse_id: "p-1", session_key: "s1", tags: ["anime", "game"] }),
    makePulse({ pulse_id: "p-2", session_key: "s2", tags: ["anime", "game"] }),
    makePulse({ pulse_id: "p-3", session_key: "s3", tags: ["anime", "game"] }),
  ];
  assert.equal(selectCandidates({ self, pulses, sessionKey: "self", limit: 2 }).length, 2);
  assert.throws(() => selectCandidates({ self, pulses, sessionKey: "self", limit: 0 }), SocialError);
  assert.throws(() => selectCandidates({ self, pulses, sessionKey: "self", limit: -1 }), SocialError);
  assert.throws(() => selectCandidates({ self, pulses, sessionKey: "self", limit: 1.5 }), SocialError);
  assert.throws(() => selectCandidates({ self, pulses, sessionKey: "" }), SocialError);
  assert.throws(() => selectCandidates({ self, pulses: "x", sessionKey: "self" }), SocialError);
});

test("resonanceReason: 只返回固定 code，无自由文本", () => {
  const self = makeSelf();
  assert.deepEqual(resonanceReason(self, makePulse({ tags: ["anime", "game"] })), ["shared_tags", "same_geo", "same_bucket", "intent_match"]);
  assert.deepEqual(resonanceReason(self, makePulse({ tags: ["game"], geo_band: "zzzzz", time_bucket: "2026-01-01T09:00", intent: "walk" })), ["shared_tags"]);
  assert.deepEqual(resonanceReason(self, makePulse({ tags: [], geo_band: "zzzzz", time_bucket: "2026-01-01T09:00", intent: "walk" })), []);
  for (const code of resonanceReason(self, makePulse({ tags: ["anime"] }))) {
    assert.ok(["shared_tags", "same_geo", "same_bucket", "intent_match"].includes(code));
  }
});

test("v1/index.js 导出 resonance API", () => {
  assert.equal(v1.RESONANCE_THRESHOLD, RESONANCE_THRESHOLD);
  assert.equal(typeof v1.scorePulse, "function");
  assert.equal(typeof v1.shouldShow, "function");
  assert.equal(typeof v1.resonanceReason, "function");
  assert.equal(typeof v1.isSelfPulse, "function");
  assert.equal(typeof v1.dedupePulses, "function");
  assert.equal(typeof v1.selectCandidates, "function");
});