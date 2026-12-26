"use strict";

const crypto = require("node:crypto");
const { SocialError } = require("../errors");
const { stableStringify } = require("../invite");

const DEFAULT_POW_BITS = 16;
const LOCAL_POW_BITS = 8;
const MAX_POW_BITS = 32;
const DEFAULT_MAX_ITERATIONS = 2_000_000;

function powPayload(pulse) {
  const copy = { ...pulse };
  delete copy.pow;
  delete copy.sig;
  delete copy.nonce;
  return stableStringify(copy);
}

function powHash(payload, nonce) {
  return crypto.createHash("sha256").update(payload, "utf8").update(String(nonce), "utf8").digest("hex");
}

function leadingZeroBits(hex) {
  let bits = 0;
  for (const char of String(hex)) {
    const nibble = parseInt(char, 16);
    if (Number.isNaN(nibble)) return -1;
    if (nibble === 0) {
      bits += 4;
      continue;
    }
    if (nibble < 2) return bits + 3;
    if (nibble < 4) return bits + 2;
    if (nibble < 8) return bits + 1;
    return bits;
  }
  return bits;
}

function assertBits(bits) {
  if (!Number.isInteger(bits) || bits < 1 || bits > MAX_POW_BITS) {
    throw new SocialError("pow_invalid_bits", `PoW 难度必须是 1-${MAX_POW_BITS} 的整数`, 400);
  }
}

function minePow(pulse, { bits = DEFAULT_POW_BITS, maxIterations = DEFAULT_MAX_ITERATIONS, noncePrefix } = {}) {
  assertBits(bits);
  const payload = powPayload(pulse);
  const prefix = noncePrefix || `${Date.now().toString(36)}-${crypto.randomBytes(4).toString("hex")}`;
  for (let i = 0; i < maxIterations; i += 1) {
    const nonce = `${prefix}-${i.toString(36)}`;
    const pow = powHash(payload, nonce);
    if (leadingZeroBits(pow) >= bits) {
      return { ...pulse, nonce, pow };
    }
  }
  throw new SocialError("pow_not_found", `在 ${maxIterations} 次内未找到 ${bits} bit PoW`, 500);
}

function verifyPow(pulse, { bits = DEFAULT_POW_BITS } = {}) {
  assertBits(bits);
  if (!pulse || typeof pulse !== "object" || Array.isArray(pulse)) {
    throw new SocialError("pow_invalid_pulse", "PoW 校验缺少脉冲", 400);
  }
  if (typeof pulse.nonce !== "string" || !pulse.nonce.trim()) {
    throw new SocialError("pow_invalid_nonce", "PoW 校验缺少 nonce", 400);
  }
  if (typeof pulse.pow !== "string" || pulse.pow.length !== 64 || !/^[0-9a-f]{64}$/.test(pulse.pow)) {
    throw new SocialError("pow_invalid_hash", "PoW 必须是 64 位 hex 哈希", 400);
  }
  const expected = powHash(powPayload(pulse), pulse.nonce);
  if (expected !== pulse.pow) {
    throw new SocialError("pow_mismatch", "PoW 哈希不匹配", 400);
  }
  if (leadingZeroBits(pulse.pow) < bits) {
    throw new SocialError("pow_insufficient", `PoW 难度不足 ${bits} bit`, 400);
  }
  return true;
}

module.exports = {
  DEFAULT_POW_BITS,
  LOCAL_POW_BITS,
  MAX_POW_BITS,
  powPayload,
  powHash,
  leadingZeroBits,
  minePow,
  verifyPow,
};