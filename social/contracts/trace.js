"use strict";

const { SocialError } = require("../errors");

const TRACE_SCHEMA = "siqqis.trace.v1";
const OBJECT_TYPES = Object.freeze(["help_package", "postcard", "focus", "receipt"]);

const TRACE_KEYS = Object.freeze([
  "kind",
  "trace_id",
  "object_type",
  "from_pet",
  "to_pet",
  "relationship_id",
  "created_at",
  "payload",
  "sig",
]);

const BANNED_PAYLOAD_KEYS = Object.freeze([
  "text",
  "content",
  "message",
  "body",
  "note",
  "file",
  "url",
  "link",
  "image",
  "intro",
]);

const PET_ID_RE = /^ed25519:[0-9a-zA-Z_-]+$/;

function isPlainObject(value) {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function assertNoFreeContent(payload) {
  if (!isPlainObject(payload)) {
    throw new SocialError("trace_payload_invalid", "痕迹 payload 必须是对象", 400);
  }
  for (const key of Object.keys(payload)) {
    if (BANNED_PAYLOAD_KEYS.includes(key)) {
      throw new SocialError("trace_free_content", `痕迹不允许自由内容字段（banned key: ${key}）`, 400);
    }
  }
  return payload;
}

function validateTrace(trace) {
  if (!isPlainObject(trace)) {
    throw new SocialError("trace_invalid", "痕迹格式不正确（invalid trace）", 400);
  }
  for (const key of Object.keys(trace)) {
    if (!TRACE_KEYS.includes(key)) {
      throw new SocialError("trace_unknown_key", `痕迹包含未知字段（unknown key: ${key}）`, 400);
    }
  }
  if (trace.kind !== TRACE_SCHEMA) {
    throw new SocialError("trace_invalid_kind", "痕迹类型不正确（invalid trace kind）", 400);
  }
  if (typeof trace.trace_id !== "string" || !trace.trace_id.trim()) {
    throw new SocialError("trace_invalid_id", "痕迹缺少 trace_id", 400);
  }
  if (!OBJECT_TYPES.includes(trace.object_type)) {
    throw new SocialError("trace_invalid_object_type", `未知痕迹类型（unknown object_type: ${trace.object_type}）`, 400);
  }
  if (typeof trace.from_pet !== "string" || !PET_ID_RE.test(trace.from_pet)) {
    throw new SocialError("trace_invalid_from", "from_pet 必须是 ed25519:<key> 形式", 400);
  }
  if (typeof trace.to_pet !== "string" || !PET_ID_RE.test(trace.to_pet)) {
    throw new SocialError("trace_invalid_to", "to_pet 必须是 ed25519:<key> 形式", 400);
  }
  if (trace.relationship_id !== null) {
    throw new SocialError("trace_relationship_forbidden", "V1 痕迹不允许携带 relationship_id（V1 不建关系）", 400);
  }
  if (typeof trace.created_at !== "string" || !Number.isFinite(Date.parse(trace.created_at))) {
    throw new SocialError("trace_invalid_created_at", "created_at 必须是 ISO 时间", 400);
  }
  assertNoFreeContent(trace.payload);
  if (typeof trace.sig !== "string" || !trace.sig.trim()) {
    throw new SocialError("trace_invalid_sig", "痕迹缺少签名", 400);
  }
  return trace;
}

module.exports = {
  TRACE_SCHEMA,
  OBJECT_TYPES,
  TRACE_KEYS,
  BANNED_PAYLOAD_KEYS,
  validateTrace,
  assertNoFreeContent,
};