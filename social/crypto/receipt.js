"use strict";

const crypto = require("node:crypto");
const { SocialError } = require("../errors");
const { validateReceipt } = require("../contracts/receipt");
const { stableStringify } = require("../invite");
const { toSigningPrivateKey, toSigningPublicKey } = require("./pulse");

const RECEIPT_ROLES = Object.freeze(["a", "b"]);

function receiptSigningPayload(receipt) {
  if (!receipt || typeof receipt !== "object" || Array.isArray(receipt)) {
    throw new SocialError("receipt_invalid", "收据格式不正确（invalid receipt）", 400);
  }
  const payload = {};
  for (const key of Object.keys(receipt)) {
    if (key === "sig_a" || key === "sig_b" || receipt[key] === undefined) continue;
    payload[key] = receipt[key];
  }
  return payload;
}

function signReceipt(receipt, { role, privateKey } = {}) {
  if (!RECEIPT_ROLES.includes(role)) {
    throw new SocialError("receipt_invalid_role", `收据签名角色只允许 a/b（invalid role: ${role}）`, 400);
  }
  validateReceipt({ ...receipt, sig_a: receipt.sig_a || "pending", sig_b: receipt.sig_b || "pending" });
  const key = toSigningPrivateKey(privateKey);
  const sig = crypto
    .sign(null, Buffer.from(stableStringify(receiptSigningPayload(receipt)), "utf8"), key)
    .toString("base64url");
  const sigField = role === "a" ? "sig_a" : "sig_b";
  const next = { ...receipt };
  delete next[sigField];
  next[sigField] = sig;
  return next;
}

function verifySignature(payloadBuf, publicKey, sig) {
  let ok = false;
  try {
    ok = crypto.verify(null, payloadBuf, publicKey, Buffer.from(String(sig), "base64url"));
  } catch (err) {
    ok = false;
  }
  return ok;
}

function verifyReceipt(receipt, { publicKeyA, publicKeyB } = {}) {
  validateReceipt(receipt);
  const keyA = toSigningPublicKey(publicKeyA);
  const keyB = toSigningPublicKey(publicKeyB);
  const payloadBuf = Buffer.from(stableStringify(receiptSigningPayload(receipt)), "utf8");
  if (!verifySignature(payloadBuf, keyA, receipt.sig_a)) {
    throw new SocialError("signature_invalid", "收据 sig_a 无效（receipt sig_a invalid）", 400);
  }
  if (!verifySignature(payloadBuf, keyB, receipt.sig_b)) {
    throw new SocialError("signature_invalid", "收据 sig_b 无效（receipt sig_b invalid）", 400);
  }
  return true;
}

module.exports = {
  RECEIPT_ROLES,
  receiptSigningPayload,
  signReceipt,
  verifyReceipt,
};