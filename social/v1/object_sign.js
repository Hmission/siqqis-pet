"use strict";

const crypto = require("node:crypto");
const { SocialError } = require("../errors");
const { stableStringify } = require("../invite");
const { toSigningPrivateKey, toSigningPublicKey } = require("../crypto/pulse");

const DEFAULT_EXCLUDE_FIELDS = Object.freeze(["sig"]);

function objectSigningPayload(object, { excludeFields = DEFAULT_EXCLUDE_FIELDS } = {}) {
  if (!object || typeof object !== "object" || Array.isArray(object)) {
    throw new SocialError("object_invalid", "对象格式不正确（invalid object）", 400);
  }
  const payload = {};
  for (const key of Object.keys(object)) {
    if (excludeFields.includes(key) || object[key] === undefined) continue;
    payload[key] = object[key];
  }
  return payload;
}

function signObject(object, privateKey, { excludeFields = DEFAULT_EXCLUDE_FIELDS } = {}) {
  const payload = objectSigningPayload(object, { excludeFields });
  const key = toSigningPrivateKey(privateKey);
  let sig;
  try {
    sig = crypto.sign(null, Buffer.from(stableStringify(payload), "utf8"), key).toString("base64url");
  } catch (err) {
    throw new SocialError("object_sign_failed", `对象签名失败（sign failed: ${err.message}）`, 500);
  }
  return { ...payload, sig };
}

function verifyObject(object, publicKey, { excludeFields = DEFAULT_EXCLUDE_FIELDS } = {}) {
  if (
    !object ||
    typeof object !== "object" ||
    Array.isArray(object) ||
    typeof object.sig !== "string" ||
    !object.sig.trim()
  ) {
    throw new SocialError("object_missing_sig", "对象缺少签名字段（missing sig）", 400);
  }
  const key = toSigningPublicKey(publicKey);
  const payloadBuf = Buffer.from(stableStringify(objectSigningPayload(object, { excludeFields })), "utf8");
  let ok = false;
  try {
    ok = crypto.verify(null, payloadBuf, key, Buffer.from(String(object.sig), "base64url"));
  } catch (err) {
    ok = false;
  }
  if (!ok) {
    throw new SocialError("signature_invalid", "对象签名无效（signature invalid）", 400);
  }
  return true;
}

module.exports = {
  DEFAULT_EXCLUDE_FIELDS,
  objectSigningPayload,
  signObject,
  verifyObject,
};