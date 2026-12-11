"use strict";

const { SocialError } = require("../errors");

const RECEIPT_SCHEMA = "siqqis.resonance.receipt.v1";

const RECEIPT_KEYS = Object.freeze(["kind", "pulse_a", "pulse_b", "ts", "sig_a", "sig_b"]);

function validateReceipt(receipt) {
  if (!receipt || typeof receipt !== "object" || Array.isArray(receipt)) {
    throw new SocialError("receipt_invalid", "收据格式不正确（invalid receipt）", 400);
  }
  for (const key of Object.keys(receipt)) {
    if (!RECEIPT_KEYS.includes(key)) {
      throw new SocialError("receipt_unknown_key", `收据包含未知字段（unknown key: ${key}）`, 400);
    }
  }
  if (receipt.kind !== RECEIPT_SCHEMA) {
    throw new SocialError("receipt_invalid_kind", "收据类型不正确（invalid receipt kind）", 400);
  }
  if (typeof receipt.pulse_a !== "string" || !receipt.pulse_a.trim()) {
    throw new SocialError("receipt_invalid_pulse_a", "收据缺少 pulse_a 哈希", 400);
  }
  if (typeof receipt.pulse_b !== "string" || !receipt.pulse_b.trim()) {
    throw new SocialError("receipt_invalid_pulse_b", "收据缺少 pulse_b 哈希", 400);
  }
  if (typeof receipt.ts !== "string" || !Number.isFinite(Date.parse(receipt.ts))) {
    throw new SocialError("receipt_invalid_ts", "收据 ts 必须是 ISO 时间", 400);
  }
  if (typeof receipt.sig_a !== "string" || !receipt.sig_a.trim()) {
    throw new SocialError("receipt_invalid_sig_a", "收据缺少 sig_a", 400);
  }
  if (typeof receipt.sig_b !== "string" || !receipt.sig_b.trim()) {
    throw new SocialError("receipt_invalid_sig_b", "收据缺少 sig_b", 400);
  }
  return receipt;
}

module.exports = {
  RECEIPT_SCHEMA,
  RECEIPT_KEYS,
  validateReceipt,
};