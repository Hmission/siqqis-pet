"use strict";

const crypto = require("node:crypto");
const { SocialError } = require("../errors");

const SESSION_SCHEMA = "siqqis.resonance.session.v1";
const KEY_BYTES = 32;
const NONCE_BYTES = 12;
const TAG_BYTES = 16;

function createSessionKeys() {
  const pair = crypto.generateKeyPairSync("x25519");
  return {
    privateKey: pair.privateKey,
    publicKey: pair.publicKey.export({ type: "spki", format: "der" }).toString("base64url"),
  };
}

function toExchangePrivateKey(value) {
  if (value instanceof crypto.KeyObject) return value;
  try {
    return crypto.createPrivateKey(typeof value === "string" ? value : String(value));
  } catch (err) {
    throw new SocialError("session_key_invalid", "会话私钥格式不正确（invalid session key）", 400);
  }
}

function toExchangePublicKey(value) {
  if (value instanceof crypto.KeyObject) return value;
  try {
    const text = String(value);
    if (text.includes("BEGIN")) {
      return crypto.createPublicKey(text);
    }
    return crypto.createPublicKey({
      key: Buffer.from(text, "base64url"),
      format: "der",
      type: "spki",
    });
  } catch (err) {
    throw new SocialError("session_peer_key_invalid", "对方会话公钥格式不正确（invalid peer key）", 400);
  }
}

function deriveSessionKey({ privateKey, peerPublicKey, context }) {
  if (typeof context !== "string" || !context.trim()) {
    throw new SocialError("session_context_missing", "会话派生缺少 context", 400);
  }
  const priv = toExchangePrivateKey(privateKey);
  const peer = toExchangePublicKey(peerPublicKey);
  const shared = crypto.diffieHellman({ privateKey: priv, publicKey: peer });
  return Buffer.from(
    crypto.hkdfSync(
      "sha256",
      shared,
      Buffer.from(SESSION_SCHEMA, "utf8"),
      Buffer.from(`${SESSION_SCHEMA}|${context}`, "utf8"),
      KEY_BYTES,
    ),
  );
}

function toKeyBuffer(key) {
  let buf;
  if (Buffer.isBuffer(key)) {
    buf = key;
  } else if (typeof key === "string") {
    buf = Buffer.from(key, "base64url");
  } else {
    throw new SocialError("session_key_invalid", "会话密钥格式不正确（invalid session key）", 400);
  }
  if (buf.length !== KEY_BYTES) {
    throw new SocialError("session_key_invalid", "会话密钥必须是 32 字节", 400);
  }
  return buf;
}

function seal({ key, plaintext, aad } = {}) {
  const buf = toKeyBuffer(key);
  const nonce = crypto.randomBytes(NONCE_BYTES);
  const data = Buffer.isBuffer(plaintext) ? plaintext : Buffer.from(String(plaintext), "utf8");
  const cipher = crypto.createCipheriv("aes-256-gcm", buf, nonce);
  if (aad !== undefined) {
    cipher.setAAD(Buffer.from(String(aad), "utf8"));
  }
  const ciphertext = Buffer.concat([cipher.update(data), cipher.final()]);
  return {
    nonce: nonce.toString("base64url"),
    ciphertext: ciphertext.toString("base64url"),
    tag: cipher.getAuthTag().toString("base64url"),
  };
}

function open({ key, nonce, ciphertext, tag, aad } = {}) {
  const buf = toKeyBuffer(key);
  const n = Buffer.from(String(nonce || ""), "base64url");
  const c = Buffer.from(String(ciphertext || ""), "base64url");
  const t = Buffer.from(String(tag || ""), "base64url");
  if (n.length !== NONCE_BYTES) {
    throw new SocialError("session_invalid_nonce", "会话 nonce 必须是 12 字节", 400);
  }
  if (t.length !== TAG_BYTES) {
    throw new SocialError("session_invalid_tag", "会话 tag 必须是 16 字节", 400);
  }
  if (!c.length) {
    throw new SocialError("session_invalid_ciphertext", "会话密文为空", 400);
  }
  try {
    const decipher = crypto.createDecipheriv("aes-256-gcm", buf, n);
    if (aad !== undefined) {
      decipher.setAAD(Buffer.from(String(aad), "utf8"));
    }
    decipher.setAuthTag(t);
    return Buffer.concat([decipher.update(c), decipher.final()]).toString("utf8");
  } catch (err) {
    throw new SocialError("session_decrypt_failed", "会话封包解密失败（session decrypt failed）", 400);
  }
}

module.exports = {
  SESSION_SCHEMA,
  createSessionKeys,
  deriveSessionKey,
  seal,
  open,
};