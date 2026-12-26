"use strict";

const { SocialError } = require("../errors");

const RESONANCE_THRESHOLD = 4;

const WEIGHT_SHARED = 3;
const WEIGHT_GEO = 2;
const WEIGHT_TIME = 2;
const WEIGHT_INTENT = 1;

const REASON_CODES = Object.freeze(["shared_tags", "same_geo", "same_bucket", "intent_match"]);

function assertPlainObject(value, code, message) {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new SocialError(code, message, 400);
  }
}

function assertNonEmptyString(value, code, message) {
  if (typeof value !== "string" || !value.trim()) {
    throw new SocialError(code, message, 400);
  }
}

function tagsOf(value, code) {
  if (!Array.isArray(value)) {
    throw new SocialError(code, "tags 必须是数组", 400);
  }
  for (const tag of value) {
    if (typeof tag !== "string") {
      throw new SocialError(code, "tags 必须全部是字符串", 400);
    }
  }
  return value;
}

function sharedTagCount(self, pulse) {
  const selfTags = new Set(tagsOf(self.tags, "resonance_invalid_self_tags"));
  let count = 0;
  for (const tag of tagsOf(pulse.tags, "resonance_invalid_pulse_tags")) {
    if (selfTags.has(tag)) {
      count += 1;
    }
  }
  return count;
}

function matches(self, pulse) {
  return {
    shared: sharedTagCount(self, pulse),
    geo: self.geo_band === pulse.geo_band,
    time: self.time_bucket === pulse.time_bucket,
    intent: self.intent === pulse.intent,
  };
}

function scorePulse(self, pulse) {
  assertPlainObject(self, "resonance_invalid_self", "self 必须是对象");
  assertPlainObject(pulse, "resonance_invalid_pulse", "pulse 必须是对象");
  const m = matches(self, pulse);
  return (
    WEIGHT_SHARED * m.shared +
    (m.geo ? WEIGHT_GEO : 0) +
    (m.time ? WEIGHT_TIME : 0) +
    (m.intent ? WEIGHT_INTENT : 0)
  );
}

function shouldShow(score) {
  if (typeof score !== "number" || !Number.isFinite(score)) {
    throw new SocialError("resonance_invalid_score", "score 必须是有限数字", 400);
  }
  return score >= RESONANCE_THRESHOLD;
}

function resonanceReason(self, pulse) {
  assertPlainObject(self, "resonance_invalid_self", "self 必须是对象");
  assertPlainObject(pulse, "resonance_invalid_pulse", "pulse 必须是对象");
  const m = matches(self, pulse);
  const reasons = [];
  if (m.shared > 0) reasons.push("shared_tags");
  if (m.geo) reasons.push("same_geo");
  if (m.time) reasons.push("same_bucket");
  if (m.intent) reasons.push("intent_match");
  return reasons;
}

function isSelfPulse(self, pulse) {
  assertPlainObject(self, "resonance_invalid_self", "self 必须是对象");
  assertPlainObject(pulse, "resonance_invalid_pulse", "pulse 必须是对象");
  assertNonEmptyString(self.session_key, "resonance_invalid_session_key", "self 缺少 session_key");
  assertNonEmptyString(pulse.session_key, "resonance_invalid_session_key", "pulse 缺少 session_key");
  return pulse.session_key === self.session_key;
}

function dedupePulses(pulses) {
  if (!Array.isArray(pulses)) {
    throw new SocialError("resonance_invalid_pulses", "pulses 必须是数组", 400);
  }
  const seen = new Set();
  const out = [];
  for (const pulse of pulses) {
    assertPlainObject(pulse, "resonance_invalid_pulse", "pulse 必须是对象");
    assertNonEmptyString(pulse.session_key, "resonance_invalid_session_key", "pulse 缺少 session_key");
    if (seen.has(pulse.session_key)) continue;
    seen.add(pulse.session_key);
    out.push(pulse);
  }
  return out;
}

function selectCandidates({ self, pulses, sessionKey, limit = 3 } = {}) {
  assertPlainObject(self, "resonance_invalid_self", "self 必须是对象");
  if (!Array.isArray(pulses)) {
    throw new SocialError("resonance_invalid_pulses", "pulses 必须是数组", 400);
  }
  assertNonEmptyString(sessionKey, "resonance_invalid_session_key", "缺少 sessionKey");
  if (!Number.isInteger(limit) || limit <= 0) {
    throw new SocialError("resonance_invalid_limit", "limit 必须是正整数", 400);
  }

  const seen = new Set();
  const candidates = [];
  for (const pulse of pulses) {
    assertPlainObject(pulse, "resonance_invalid_pulse", "pulse 必须是对象");
    assertNonEmptyString(pulse.session_key, "resonance_invalid_session_key", "pulse 缺少 session_key");
    assertNonEmptyString(pulse.pulse_id, "resonance_invalid_pulse_id", "pulse 缺少 pulse_id");
    if (pulse.session_key === sessionKey) continue;
    if (seen.has(pulse.session_key)) continue;
    seen.add(pulse.session_key);
    const score = scorePulse(self, pulse);
    if (!shouldShow(score)) continue;
    candidates.push({ pulse, score, reasons: resonanceReason(self, pulse) });
  }

  candidates.sort((a, b) => {
    if (b.score !== a.score) return b.score - a.score;
    if (a.pulse.pulse_id === b.pulse.pulse_id) return 0;
    return a.pulse.pulse_id < b.pulse.pulse_id ? -1 : 1;
  });

  return candidates.slice(0, limit);
}

module.exports = {
  RESONANCE_THRESHOLD,
  REASON_CODES,
  scorePulse,
  shouldShow,
  resonanceReason,
  isSelfPulse,
  dedupePulses,
  selectCandidates,
};