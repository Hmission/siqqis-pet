"use strict";

const crypto = require("node:crypto");
const { SocialError } = require("./errors");

const IDENTITY_SCHEMA = "siqqis.pet.identity.v1";
const PRIVATE_SCHEMA = "siqqis.pet.private_keys.v1";

function b64url(buffer) {
  return Buffer.from(buffer).toString("base64url");
}

function publicDer(keyObject) {
  return b64url(keyObject.export({ type: "spki", format: "der" }));
}

function petIdOf(signingPublicKey) {
  return `ed25519:${signingPublicKey}`;
}

function createIdentity({ displayName = "硅炁", avatarPack = "ai-20261208-arm-skel", secretBox, now = Date.now() } = {}) {
  if (!secretBox || typeof secretBox.encrypt !== "function" || typeof secretBox.decrypt !== "function") {
    throw new SocialError("secret_box_missing", "系统密钥库适配器不可用", 500);
  }
  const signing = crypto.generateKeyPairSync("ed25519");
  const exchange = crypto.generateKeyPairSync("x25519");
  const signingPublic = publicDer(signing.publicKey);
  const exchangePublic = publicDer(exchange.publicKey);
  const privatePayload = JSON.stringify({
    schema: PRIVATE_SCHEMA,
    signing_private_key: signing.privateKey.export({ type: "pkcs8", format: "pem" }),
    exchange_private_key: exchange.privateKey.export({ type: "pkcs8", format: "pem" }),
  });
  const encrypted = secretBox.encrypt(privatePayload);
  return {
    schema: IDENTITY_SCHEMA,
    pet_id: petIdOf(signingPublic),
    signing_public_key: signingPublic,
    exchange_public_key: exchangePublic,
    encrypted_private_keys: encrypted,
    created_at: new Date(now).toISOString(),
    display_name: String(displayName || "硅炁").trim().slice(0, 40) || "硅炁",
    avatar_pack: String(avatarPack || "ai-20261208-arm-skel").trim().slice(0, 120) || "ai-20261208-arm-skel",
    show_presence: false,
  };
}

function unlockIdentity(identity, secretBox) {
  if (!identity || identity.schema !== IDENTITY_SCHEMA) {
    throw new SocialError("identity_invalid", "社交身份格式不正确", 500);
  }
  if (!secretBox || typeof secretBox.decrypt !== "function") {
    throw new SocialError("secret_box_missing", "系统密钥库适配器不可用", 500);
  }
  let parsed;
  try {
    parsed = JSON.parse(secretBox.decrypt(identity.encrypted_private_keys));
  } catch (err) {
    throw new SocialError("identity_unlock_failed", `社交身份解锁失败：${err.message}`, 500);
  }
  if (!parsed || parsed.schema !== PRIVATE_SCHEMA || !parsed.signing_private_key || !parsed.exchange_private_key) {
    throw new SocialError("identity_unlock_failed", "社交私钥格式不正确", 500);
  }
  const signingPrivateKey = crypto.createPrivateKey(parsed.signing_private_key);
  const exchangePrivateKey = crypto.createPrivateKey(parsed.exchange_private_key);
  const signingPublicKey = crypto.createPublicKey({
    key: Buffer.from(identity.signing_public_key, "base64url"),
    format: "der",
    type: "spki",
  });
  const exchangePublicKey = crypto.createPublicKey({
    key: Buffer.from(identity.exchange_public_key, "base64url"),
    format: "der",
    type: "spki",
  });
  return { signingPrivateKey, exchangePrivateKey, signingPublicKey, exchangePublicKey };
}

function publicIdentity(identity) {
  if (!identity) return null;
  return {
    schema: identity.schema,
    pet_id: identity.pet_id,
    signing_public_key: identity.signing_public_key,
    exchange_public_key: identity.exchange_public_key,
    created_at: identity.created_at,
    display_name: identity.display_name,
    avatar_pack: identity.avatar_pack,
    show_presence: Boolean(identity.show_presence),
  };
}

module.exports = {
  IDENTITY_SCHEMA,
  petIdOf,
  createIdentity,
  unlockIdentity,
  publicIdentity,
};