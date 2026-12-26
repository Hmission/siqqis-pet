"use strict";

const crypto = require("node:crypto");
const { SocialError } = require("./errors");
const { stableStringify } = require("./invite");

const VISIT_SCHEMA = "siqqis.pet.visit.v1";
const VISIT_TOKEN_PREFIX = "SIQQIS2.";
const VISIT_KIND = "visit";
const VISIT_ACTIVITIES = new Set(["tea", "hello", "gift", "focus"]);
const FOCUS_DURATIONS = new Set([25, 45]);
const VISIT_TTL_MS = 30 * 24 * 60 * 60 * 1000;
const FUTURE_SKEW_MS = 5 * 60 * 1000;
const MAX_TEXT = 60;

function cleanVisitActivity(value) {
  const activity = String(value || "hello").trim().toLowerCase();
  return VISIT_ACTIVITIES.has(activity) ? activity : "hello";
}

function cleanVisitText(value) {
  return String(value || "")
    .replace(/[\u0000-\u001f]/g, " ")
    .trim()
    .slice(0, MAX_TEXT);
}

function deriveVisitKey({ privateExchangeKey, peerExchangePublicKey, relationshipId }) {
  let peerKey;
  try {
    peerKey = crypto.createPublicKey({
      key: Buffer.from(String(peerExchangePublicKey), "base64url"),
      format: "der",
      type: "spki",
    });
  } catch (err) {
    throw new SocialError("peer_key_invalid", "对方交换公钥格式不正确", 400);
  }
  const shared = crypto.diffieHellman({ privateKey: privateExchangeKey, publicKey: peerKey });
  return Buffer.from(
    crypto.hkdfSync(
      "sha256",
      shared,
      Buffer.from(String(relationshipId), "utf8"),
      Buffer.from(VISIT_SCHEMA, "utf8"),
      32,
    ),
  );
}

function normalizeToken(token) {
  const cleaned = String(token || "").replace(/\s+/g, "");
  if (!cleaned.startsWith(VISIT_TOKEN_PREFIX)) {
    throw new SocialError("invalid_token", "串门码格式不正确（invalid token）", 400);
  }
  return cleaned.slice(VISIT_TOKEN_PREFIX.length);
}

function encodeEnvelope(header, ciphertext, signature) {
  const body = Buffer.from(JSON.stringify({ header, ciphertext, sig: signature }), "utf8").toString("base64url");
  return `${VISIT_TOKEN_PREFIX}${body}`;
}

function parseVisitEnvelope(token) {
  const body = normalizeToken(token);
  let parsed;
  try {
    parsed = JSON.parse(Buffer.from(body, "base64url").toString("utf8"));
  } catch (err) {
    throw new SocialError("invalid_token", "串门码格式不正确（invalid token）", 400);
  }
  if (
    !parsed ||
    !parsed.header ||
    parsed.header.kind !== VISIT_KIND ||
    !parsed.header.visit_id ||
    !parsed.header.from ||
    !parsed.header.to ||
    !parsed.header.relationship_id ||
    !parsed.header.nonce ||
    !parsed.ciphertext ||
    !parsed.sig
  ) {
    throw new SocialError("invalid_token", "串门码格式不正确（invalid token）", 400);
  }
  return parsed;
}

function createVisitToken({ relationship, identity, keys, activity, text, durationMinutes, startAt, now = Date.now() } = {}) {
  if (!relationship || relationship.state !== "active" || !relationship.peer) {
    throw new SocialError("relationship_inactive", "好友关系不是 active，不能发串门", 409);
  }
  if (!identity || !keys || !keys.exchangePrivateKey || !keys.signingPrivateKey) {
    throw new SocialError("identity_missing", "社交身份未解锁", 500);
  }
  const visitId = crypto.randomUUID();
  const nonce = crypto.randomBytes(12);
  const createdAt = new Date(now).toISOString();
  const header = {
    v: 1,
    kind: VISIT_KIND,
    from: identity.pet_id,
    to: relationship.peer.pet_id,
    relationship_id: relationship.relationship_id,
    visit_id: visitId,
    created_at: createdAt,
    nonce: nonce.toString("base64url"),
  };
  const activityValue = cleanVisitActivity(activity);
  const payload = {
    schema: VISIT_SCHEMA,
    visit_id: visitId,
    relationship_id: relationship.relationship_id,
    from: identity.pet_id,
    to: relationship.peer.pet_id,
    activity: activityValue,
    text: cleanVisitText(text),
    created_at: createdAt,
  };
  if (activityValue === "focus") {
    const duration = FOCUS_DURATIONS.has(Number(durationMinutes)) ? Number(durationMinutes) : 25;
    const start = startAt ? new Date(startAt) : new Date(now + 2 * 60 * 1000);
    payload.duration_minutes = duration;
    payload.start_at = Number.isFinite(start.getTime())
      ? start.toISOString()
      : new Date(now + 2 * 60 * 1000).toISOString();
  }
  const key = deriveVisitKey({
    privateExchangeKey: keys.exchangePrivateKey,
    peerExchangePublicKey: relationship.peer.exchange_public_key,
    relationshipId: relationship.relationship_id,
  });
  const aad = stableStringify(header);
  const cipher = crypto.createCipheriv("aes-256-gcm", key, nonce);
  cipher.setAAD(Buffer.from(aad, "utf8"));
  const encrypted = Buffer.concat([cipher.update(JSON.stringify(payload), "utf8"), cipher.final()]);
  const tag = cipher.getAuthTag();
  const ciphertext = Buffer.concat([encrypted, tag]).toString("base64url");
  const signature = crypto
    .sign(null, Buffer.from(`${aad}|${ciphertext}`, "utf8"), keys.signingPrivateKey)
    .toString("base64url");
  return { token: encodeEnvelope(header, ciphertext, signature), header, payload };
}

function parseVisitToken(token, { relationship, identity, keys, now = Date.now() } = {}) {
  if (!relationship || relationship.state !== "active" || !relationship.peer) {
    throw new SocialError("relationship_not_found", "找不到对应的好友关系", 404);
  }
  if (!identity || !keys || !keys.exchangePrivateKey) {
    throw new SocialError("identity_missing", "社交身份未解锁", 500);
  }
  const parsed = parseVisitEnvelope(token);
  const header = parsed.header;
  if (header.v !== 1 || header.kind !== VISIT_KIND) {
    throw new SocialError("invalid_token", "串门码版本不正确（invalid token）", 400);
  }
  if (header.from !== relationship.peer.pet_id) {
    throw new SocialError("identity_mismatch", "串门码不是这位好友发来的（identity mismatch）", 400);
  }
  if (header.to !== identity.pet_id || header.relationship_id !== relationship.relationship_id) {
    throw new SocialError("invalid_token", "串门码与好友关系不匹配（invalid token）", 400);
  }
  let peerPublicKey;
  try {
    peerPublicKey = crypto.createPublicKey({
      key: Buffer.from(String(relationship.peer.signing_public_key), "base64url"),
      format: "der",
      type: "spki",
    });
  } catch (err) {
    throw new SocialError("signature_invalid", "签名公钥格式不正确（signature invalid）", 400);
  }
  const aad = stableStringify(header);
  let verified = false;
  try {
    verified = crypto.verify(
      null,
      Buffer.from(`${aad}|${parsed.ciphertext}`, "utf8"),
      peerPublicKey,
      Buffer.from(String(parsed.sig), "base64url"),
    );
  } catch {
    verified = false;
  }
  if (!verified) {
    throw new SocialError("signature_invalid", "串门码签名无效（signature invalid）", 400);
  }
  const createdAt = Date.parse(header.created_at);
  if (!Number.isFinite(createdAt) || createdAt > now + FUTURE_SKEW_MS || createdAt < now - VISIT_TTL_MS) {
    throw new SocialError("expired_token", "串门码已过期（expired）", 400);
  }
  const key = deriveVisitKey({
    privateExchangeKey: keys.exchangePrivateKey,
    peerExchangePublicKey: relationship.peer.exchange_public_key,
    relationshipId: relationship.relationship_id,
  });
  const data = Buffer.from(String(parsed.ciphertext), "base64url");
  if (data.length <= 16) {
    throw new SocialError("invalid_token", "串门码密文不完整（invalid token）", 400);
  }
  const tag = data.subarray(data.length - 16);
  const encrypted = data.subarray(0, data.length - 16);
  let plaintext;
  try {
    const decipher = crypto.createDecipheriv("aes-256-gcm", key, Buffer.from(header.nonce, "base64url"));
    decipher.setAAD(Buffer.from(aad, "utf8"));
    decipher.setAuthTag(tag);
    plaintext = Buffer.concat([decipher.update(encrypted), decipher.final()]).toString("utf8");
  } catch (err) {
    throw new SocialError("decrypt_failed", "串门码解密失败（invalid token）", 400);
  }
  let payload;
  try {
    payload = JSON.parse(plaintext);
  } catch (err) {
    throw new SocialError("invalid_token", "串门码内容损坏（invalid token）", 400);
  }
  if (
    !payload ||
    payload.schema !== VISIT_SCHEMA ||
    payload.visit_id !== header.visit_id ||
    payload.relationship_id !== header.relationship_id ||
    payload.from !== header.from ||
    payload.to !== header.to
  ) {
    throw new SocialError("invalid_token", "串门码内容不匹配（invalid token）", 400);
  }
  if (!VISIT_ACTIVITIES.has(String(payload.activity))) {
    throw new SocialError("invalid_token", "串门码活动类型不正确（invalid token）", 400);
  }
  if (payload.activity === "focus") {
    if (!FOCUS_DURATIONS.has(Number(payload.duration_minutes))) {
      throw new SocialError("invalid_token", "专注时长不正确（invalid token）", 400);
    }
    if (!Number.isFinite(Date.parse(payload.start_at))) {
      throw new SocialError("invalid_token", "专注开始时间不正确（invalid token）", 400);
    }
  }
  return payload;
}

module.exports = {
  VISIT_SCHEMA,
  VISIT_TOKEN_PREFIX,
  VISIT_ACTIVITIES,
  FOCUS_DURATIONS,
  VISIT_TTL_MS,
  MAX_TEXT,
  cleanVisitActivity,
  cleanVisitText,
  createVisitToken,
  parseVisitEnvelope,
  parseVisitToken,
};