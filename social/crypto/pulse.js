"use strict";

const crypto = require("node:crypto");
const { SocialError } = require("../errors");
const { validatePulse } = require("../contracts/pulse");
const { stableStringify } = require("../invite");

function toSigningPrivateKey(value) {
  if (value instanceof crypto.KeyObject) return value;
  try {
    return crypto.createPrivateKey(typeof value === "string" ? value : String(value));
  } catch (err) {
    throw new SocialError("pulse_signing_key_invalid", "签名私钥格式不正确（invalid signing key）", 400);
  }
}

function toSigningPublicKey(value) {
  if (value instanceof crypto.KeyObject) return value;
  try {
    let text = String(value);
    if (text.startsWith("ed25519:")) {
      text = text.slice("ed25519:".length);
    }
    if (text.includes("BEGIN")) {
      return crypto.createPublicKey(text);
    }
    return crypto.createPublicKey({
      key: Buffer.from(text, "base64url"),
      format: "der",
      type: "spki",
    });
  } catch (err) {
    throw new SocialError("signature_invalid", "签名公钥格式不正确（signature invalid）", 400);
  }
}

function pulseSigningPayload(pulse) {
  if (!pulse || typeof pulse !== "object" || Array.isArray(pulse)) {
    throw new SocialError("pulse_invalid", "脉冲格式不正确（invalid pulse）", 400);
  }
  const payload = {};
  for (const key of Object.keys(pulse)) {
    if (key === "sig" || pulse[key] === undefined) continue;
    payload[key] = pulse[key];
  }
  return payload;
}

function signPulse(pulse, privateKey) {
  const payload = pulseSigningPayload(pulse);
  validatePulse({ ...payload, sig: "pending" });
  const key = toSigningPrivateKey(privateKey);
  const sig = crypto.sign(null, Buffer.from(stableStringify(payload), "utf8"), key).toString("base64url");
  return { ...payload, sig };
}

function verifyPulse(pulse, publicKey) {
  validatePulse(pulse);
  const key = toSigningPublicKey(publicKey);
  let ok = false;
  try {
    ok = crypto.verify(
      null,
      Buffer.from(stableStringify(pulseSigningPayload(pulse)), "utf8"),
      key,
      Buffer.from(String(pulse.sig), "base64url"),
    );
  } catch (err) {
    ok = false;
  }
  if (!ok) {
    throw new SocialError("signature_invalid", "脉冲签名无效（signature invalid）", 400);
  }
  return true;
}

module.exports = {
  toSigningPrivateKey,
  toSigningPublicKey,
  pulseSigningPayload,
  signPulse,
  verifyPulse,
};