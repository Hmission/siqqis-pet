"use strict";

const crypto = require("node:crypto");
const { SocialError } = require("./errors");

const TOKEN_PREFIX = "SIQQIS1.";
const INVITE_SCHEMA = "siqqis.pet.invite.v1";
const ACCEPT_SCHEMA = "siqqis.pet.accept.v1";
const CONFIRM_SCHEMA = "siqqis.pet.confirm.v1";
const WEEK_MS = 7 * 24 * 60 * 60 * 1000;

function stableStringify(value) {
  if (Array.isArray(value)) {
    return `[${value.map((item) => stableStringify(item)).join(",")}]`;
  }
  if (value && typeof value === "object") {
    const keys = Object.keys(value).sort();
    return `{${keys.map((key) => `${JSON.stringify(key)}:${stableStringify(value[key])}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

function signPayload(payload, privateKey) {
  return crypto.sign(null, Buffer.from(stableStringify(payload), "utf8"), privateKey).toString("base64url");
}

function verifyPayload(payload, signature, publicKeyB64) {
  let publicKey;
  try {
    publicKey = crypto.createPublicKey({
      key: Buffer.from(String(publicKeyB64), "base64url"),
      format: "der",
      type: "spki",
    });
  } catch (err) {
    throw new SocialError("signature_invalid", "签名公钥格式不正确（signature invalid）", 400);
  }
  let ok = false;
  try {
    ok = crypto.verify(
      null,
      Buffer.from(stableStringify(payload), "utf8"),
      publicKey,
      Buffer.from(String(signature), "base64url"),
    );
  } catch (err) {
    ok = false;
  }
  if (!ok) {
    throw new SocialError("signature_invalid", "签名无效（signature invalid）", 400);
  }
}

function normalizeToken(token) {
  const cleaned = String(token || "").replace(/\s+/g, "");
  if (!cleaned.startsWith(TOKEN_PREFIX)) {
    throw new SocialError("invalid_token", "邀请码格式不正确（invalid token）", 400);
  }
  return cleaned.slice(TOKEN_PREFIX.length);
}

function encodeToken(kind, payload, signature) {
  const body = Buffer.from(JSON.stringify({ kind, payload, sig: signature }), "utf8").toString("base64url");
  return `${TOKEN_PREFIX}${body}`;
}

function parseToken(token) {
  const body = normalizeToken(token);
  let parsed;
  try {
    parsed = JSON.parse(Buffer.from(body, "base64url").toString("utf8"));
  } catch (err) {
    throw new SocialError("invalid_token", "邀请码格式不正确（invalid token）", 400);
  }
  if (!parsed || !["invite", "accept", "confirm"].includes(parsed.kind) || !parsed.payload || !parsed.sig) {
    throw new SocialError("invalid_token", "邀请码格式不正确（invalid token）", 400);
  }
  return parsed;
}

function assertPetId(payload) {
  if (payload.from !== `ed25519:${payload.signing_public_key}`) {
    throw new SocialError("identity_mismatch", "邀请码身份不一致（identity mismatch）", 400);
  }
}

function createInvite({ identity, keys, now = Date.now(), ttlMs = WEEK_MS } = {}) {
  if (!identity || !keys || !keys.signingPrivateKey) {
    throw new SocialError("identity_missing", "请先生成社交身份", 500);
  }
  const inviteId = crypto.randomUUID();
  const nonce = crypto.randomBytes(16).toString("base64url");
  const payload = {
    schema: INVITE_SCHEMA,
    invite_id: inviteId,
    from: identity.pet_id,
    signing_public_key: identity.signing_public_key,
    exchange_public_key: identity.exchange_public_key,
    display_name: identity.display_name,
    avatar_pack: identity.avatar_pack,
    issued_at: new Date(now).toISOString(),
    expires_at: new Date(now + ttlMs).toISOString(),
    nonce,
  };
  const signature = signPayload(payload, keys.signingPrivateKey);
  return { token: encodeToken("invite", payload, signature), invite: payload };
}

function parseInvite(token, { now = Date.now() } = {}) {
  const parsed = parseToken(token);
  if (parsed.kind !== "invite") {
    throw new SocialError("invalid_token", "这不是邀请码（not an invite）", 400);
  }
  const payload = parsed.payload;
  if (!payload || payload.schema !== INVITE_SCHEMA || !payload.invite_id || !payload.from || !payload.signing_public_key || !payload.nonce) {
    throw new SocialError("invalid_token", "邀请码格式不正确（invalid token）", 400);
  }
  assertPetId(payload);
  verifyPayload(payload, parsed.sig, payload.signing_public_key);
  const expiresAt = Date.parse(payload.expires_at);
  if (!Number.isFinite(expiresAt) || expiresAt <= now) {
    throw new SocialError("expired_token", "邀请已过期（expired）", 400);
  }
  return { payload, token: String(token).trim(), kind: "invite" };
}

function deriveSafetyCode(signingPublicA, signingPublicB, nonce) {
  const sorted = [String(signingPublicA), String(signingPublicB)].sort().join("|");
  const digest = crypto.createHash("sha256").update(`${sorted}|${nonce}`, "utf8").digest();
  const value = digest.readUInt32BE(0) % 1_000_000;
  return String(value).padStart(6, "0");
}

function relationshipId(petA, petB, nonce) {
  const sorted = [String(petA), String(petB)].sort().join("|");
  return crypto.createHash("sha256").update(`${sorted}|${nonce}`, "utf8").digest("base64url");
}

function createAccept({ invite, identity, keys, now = Date.now() } = {}) {
  if (!invite || invite.schema !== INVITE_SCHEMA) {
    throw new SocialError("invalid_invite", "邀请内容不正确", 400);
  }
  if (!identity || !keys || !keys.signingPrivateKey) {
    throw new SocialError("identity_missing", "请先生成社交身份", 500);
  }
  if (invite.from === identity.pet_id) {
    throw new SocialError("self_pair", "不能和自己配对（self）", 400);
  }
  const payload = {
    schema: ACCEPT_SCHEMA,
    invite_id: invite.invite_id,
    from: identity.pet_id,
    signing_public_key: identity.signing_public_key,
    exchange_public_key: identity.exchange_public_key,
    display_name: identity.display_name,
    avatar_pack: identity.avatar_pack,
    accepted_at: new Date(now).toISOString(),
  };
  const signature = signPayload(payload, keys.signingPrivateKey);
  return {
    token: encodeToken("accept", payload, signature),
    accept: payload,
    safety_code: deriveSafetyCode(invite.signing_public_key, identity.signing_public_key, invite.nonce),
    relationship_id: relationshipId(invite.from, identity.pet_id, invite.nonce),
  };
}

function parseAccept(token, { invite, now = Date.now() } = {}) {
  if (!invite || invite.schema !== INVITE_SCHEMA) {
    throw new SocialError("invalid_invite", "邀请内容不正确", 400);
  }
  const parsed = parseToken(token);
  if (parsed.kind !== "accept") {
    throw new SocialError("invalid_token", "这不是接受码（not an accept）", 400);
  }
  const payload = parsed.payload;
  if (!payload || payload.schema !== ACCEPT_SCHEMA || payload.invite_id !== invite.invite_id || !payload.from) {
    throw new SocialError("invalid_token", "接受码与邀请不匹配（invalid accept）", 400);
  }
  assertPetId(payload);
  if (payload.from === invite.from) {
    throw new SocialError("self_pair", "不能和自己配对（self）", 400);
  }
  verifyPayload(payload, parsed.sig, payload.signing_public_key);
  return {
    payload,
    token: String(token).trim(),
    safety_code: deriveSafetyCode(invite.signing_public_key, payload.signing_public_key, invite.nonce),
    relationship_id: relationshipId(invite.from, payload.from, invite.nonce),
  };
}

function createConfirm({ invite, accept, identity, keys, now = Date.now() } = {}) {
  if (!invite || invite.schema !== INVITE_SCHEMA || !accept || accept.schema !== ACCEPT_SCHEMA) {
    throw new SocialError("invalid_handshake", "配对内容不完整", 400);
  }
  if (!identity || identity.pet_id !== invite.from) {
    throw new SocialError("invalid_handshake", "只有发起方可以确认（invalid handshake）", 400);
  }
  if (!keys || !keys.signingPrivateKey) {
    throw new SocialError("identity_missing", "请先生成社交身份", 500);
  }
  const payload = {
    schema: CONFIRM_SCHEMA,
    invite_id: invite.invite_id,
    from: identity.pet_id,
    to: accept.from,
    confirmed_at: new Date(now).toISOString(),
  };
  const signature = signPayload(payload, keys.signingPrivateKey);
  return {
    token: encodeToken("confirm", payload, signature),
    confirm: payload,
    safety_code: deriveSafetyCode(invite.signing_public_key, accept.signing_public_key, invite.nonce),
    relationship_id: relationshipId(invite.from, accept.from, invite.nonce),
  };
}

function parseConfirm(token, { invite, accept, now = Date.now() } = {}) {
  if (!invite || invite.schema !== INVITE_SCHEMA || !accept || accept.schema !== ACCEPT_SCHEMA) {
    throw new SocialError("invalid_handshake", "配对内容不完整", 400);
  }
  const parsed = parseToken(token);
  if (parsed.kind !== "confirm") {
    throw new SocialError("invalid_token", "这不是确认码（not a confirm）", 400);
  }
  const payload = parsed.payload;
  if (
    !payload ||
    payload.schema !== CONFIRM_SCHEMA ||
    payload.invite_id !== invite.invite_id ||
    payload.from !== invite.from ||
    payload.to !== accept.from
  ) {
    throw new SocialError("invalid_token", "确认码与配对不匹配（invalid confirm）", 400);
  }
  verifyPayload(payload, parsed.sig, invite.signing_public_key);
  return { payload, token: String(token).trim() };
}

module.exports = {
  TOKEN_PREFIX,
  INVITE_SCHEMA,
  ACCEPT_SCHEMA,
  CONFIRM_SCHEMA,
  stableStringify,
  encodeToken,
  parseToken,
  createInvite,
  parseInvite,
  createAccept,
  parseAccept,
  createConfirm,
  parseConfirm,
  deriveSafetyCode,
  relationshipId,
};