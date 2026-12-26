"use strict";

const crypto = require("node:crypto");
const { SocialError } = require("../errors");
const { TRACE_SCHEMA, validateTrace } = require("../contracts/trace");
const { signObject, verifyObject } = require("./object_sign");

function createTrace({
  objectType,
  fromPet,
  toPet,
  payload = {},
  privateKey,
  now = Date.now(),
  traceId,
} = {}) {
  if (!privateKey) {
    throw new SocialError("trace_signing_key_missing", "痕迹缺少签名私钥", 500);
  }
  const draft = {
    kind: TRACE_SCHEMA,
    trace_id: traceId || crypto.randomUUID(),
    object_type: objectType,
    from_pet: fromPet,
    to_pet: toPet,
    relationship_id: null,
    created_at: new Date(now).toISOString(),
    payload: { ...(payload || {}) },
    sig: "pending",
  };
  validateTrace(draft);
  return validateTrace(signObject(draft, privateKey));
}

function verifyTrace(trace, publicKey) {
  validateTrace(trace);
  return verifyObject(trace, publicKey);
}

module.exports = {
  createTrace,
  verifyTrace,
};