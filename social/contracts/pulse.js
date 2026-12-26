"use strict";

const { SocialError } = require("../errors");
const { assertStatus, assertGesture, assertInvite } = require("./catalog");

const PULSE_SCHEMA = "siqqis.resonance.pulse.v1";
const INTENT_CODES = Object.freeze(["companion", "focus", "help", "walk"]);
const MAX_TAGS = 5;
const MAX_TAG_LEN = 32;
const MAX_DISPLAY_NAME = 40;

const PULSE_KEYS = Object.freeze([
  "v",
  "kind",
  "pulse_id",
  "session_key",
  "signing_key",
  "display_name",
  "avatar_pack",
  "status_code",
  "gesture_code",
  "invite_code",
  "tags",
  "intent",
  "geo_band",
  "time_bucket",
  "nonce",
  "pow",
  "sig",
]);

const BANNED_KEYS = Object.freeze([
  "intro",
  "text",
  "message",
  "content",
  "body",
  "note",
  "file",
  "url",
  "link",
  "image",
  "payload",
]);

const TIME_BUCKET_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/;
const GEO_BAND_RE = /^[0-9bcdefghjkmnpqrstuvwxyz]{5,6}$/;

function isPlainObject(value) {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function bucketKey(ts) {
  const d = new Date(ts);
  if (!Number.isFinite(d.getTime())) {
    throw new SocialError("pulse_invalid_time_bucket", "时间桶格式不正确（invalid time bucket）", 400);
  }
  const minutes = Math.floor(d.getUTCMinutes() / 10) * 10;
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}T${pad(d.getUTCHours())}:${pad(minutes)}`;
}

function validatePulse(pulse) {
  if (!isPlainObject(pulse)) {
    throw new SocialError("pulse_invalid", "脉冲格式不正确（invalid pulse）", 400);
  }
  for (const key of Object.keys(pulse)) {
    if (BANNED_KEYS.includes(key)) {
      throw new SocialError("pulse_free_content", `脉冲不允许自由内容字段（banned key: ${key}）`, 400);
    }
    if (!PULSE_KEYS.includes(key)) {
      throw new SocialError("pulse_unknown_key", `脉冲包含未知字段（unknown key: ${key}）`, 400);
    }
  }
  if (pulse.v !== 1) {
    throw new SocialError("pulse_invalid_version", "脉冲版本不正确（invalid pulse version）", 400);
  }
  if (pulse.kind !== PULSE_SCHEMA) {
    throw new SocialError("pulse_invalid_kind", "脉冲类型不正确（invalid pulse kind）", 400);
  }
  if (typeof pulse.pulse_id !== "string" || !pulse.pulse_id.trim()) {
    throw new SocialError("pulse_invalid_id", "脉冲缺少 pulse_id", 400);
  }
  if (typeof pulse.session_key !== "string" || !pulse.session_key.trim()) {
    throw new SocialError("pulse_invalid_session_key", "脉冲缺少 session_key", 400);
  }
  if (typeof pulse.signing_key !== "string" || !pulse.signing_key.trim()) {
    throw new SocialError("pulse_invalid_signing_key", "脉冲缺少 signing_key", 400);
  }
  if (typeof pulse.display_name !== "string" || !pulse.display_name.trim() || pulse.display_name.length > MAX_DISPLAY_NAME) {
    throw new SocialError("pulse_invalid_display_name", `昵称不正确（1-${MAX_DISPLAY_NAME} 字）`, 400);
  }
  if (typeof pulse.avatar_pack !== "string" || !pulse.avatar_pack.trim()) {
    throw new SocialError("pulse_invalid_avatar_pack", "脉冲缺少 avatar_pack", 400);
  }
  assertStatus(pulse.status_code);
  if (pulse.gesture_code !== undefined) assertGesture(pulse.gesture_code);
  if (pulse.invite_code !== undefined) assertInvite(pulse.invite_code);
  if (!INTENT_CODES.includes(pulse.intent)) {
    throw new SocialError("pulse_invalid_intent", `未知意图（unknown intent: ${pulse.intent}）`, 400);
  }
  if (!Array.isArray(pulse.tags) || pulse.tags.length > MAX_TAGS) {
    throw new SocialError("pulse_invalid_tags", `标签必须是 ≤${MAX_TAGS} 个的数组`, 400);
  }
  for (const tag of pulse.tags) {
    if (typeof tag !== "string" || !tag.trim() || tag.length > MAX_TAG_LEN) {
      throw new SocialError("pulse_invalid_tag", `标签必须是非空且 ≤${MAX_TAG_LEN} 字的字符串`, 400);
    }
  }
  if (typeof pulse.geo_band !== "string" || !GEO_BAND_RE.test(pulse.geo_band)) {
    throw new SocialError("pulse_invalid_geo_band", "地理带必须是 5-6 位 geohash", 400);
  }
  if (typeof pulse.time_bucket !== "string" || !TIME_BUCKET_RE.test(pulse.time_bucket)) {
    throw new SocialError("pulse_invalid_time_bucket", "时间桶格式不正确（invalid time bucket）", 400);
  }
  if (typeof pulse.nonce !== "string" || !pulse.nonce.trim()) {
    throw new SocialError("pulse_invalid_nonce", "脉冲缺少 nonce", 400);
  }
  if (typeof pulse.sig !== "string" || !pulse.sig.trim()) {
    throw new SocialError("pulse_invalid_sig", "脉冲缺少签名", 400);
  }
  if (pulse.pow !== undefined && (typeof pulse.pow !== "string" || !/^[0-9a-f]*$/.test(pulse.pow))) {
    throw new SocialError("pulse_invalid_pow", "PoW 必须是 hex 字符串", 400);
  }
  return pulse;
}

module.exports = {
  PULSE_SCHEMA,
  INTENT_CODES,
  MAX_TAGS,
  MAX_TAG_LEN,
  PULSE_KEYS,
  BANNED_KEYS,
  bucketKey,
  validatePulse,
};