"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const { createIdentity, unlockIdentity } = require("../identity");
const { signPulse, verifyPulse, pulseSigningPayload } = require("../crypto/pulse");
const { createSessionKeys, deriveSessionKey, seal, open } = require("../crypto/session");
const { signReceipt, verifyReceipt, receiptSigningPayload } = require("../crypto/receipt");
const { SocialError } = require("../errors");

const secretBox = {
  encrypt: (text) => Buffer.from(String(text), "utf8").toString("base64"),
  decrypt: (b64) => Buffer.from(String(b64), "base64").toString("utf8"),
};

function makeIdentityKeys(displayName = "测试") {
  const identity = createIdentity({ displayName, secretBox });
  return { identity, keys: unlockIdentity(identity, secretBox) };
}

function basePulse(sessionKey) {
  return {
    v: 1,
    kind: "siqqis.resonance.pulse.v1",
    pulse_id: crypto.randomUUID(),
    session_key: sessionKey,
    signing_key: "signing-key-1",
    display_name: "小银",
    avatar_pack: "ai-20261208-arm-skel",
    status_code: "working",
    tags: ["siqqis_core", "deskpet"],
    intent: "companion",
    geo_band: "wx4g0",
    time_bucket: "2026-12-11T10:30",
    nonce: crypto.randomBytes(12).toString("base64url"),
  };
}

function baseReceipt() {
  return {
    kind: "siqqis.resonance.receipt.v1",
    pulse_a: crypto.randomBytes(32).toString("hex"),
    pulse_b: crypto.randomBytes(32).toString("hex"),
    ts: "2026-12-11T10:30:00Z",
  };
}

test("Pulse: signPulse 后 verifyPulse 通过（KeyObject 与 base64url 公钥两种形态）", () => {
  const { identity, keys } = makeIdentityKeys("A");
  const signed = signPulse(basePulse(identity.exchange_public_key), keys.signingPrivateKey);
  assert.equal(typeof signed.sig, "string");
  assert.equal(verifyPulse(signed, keys.signingPublicKey), true);
  assert.equal(verifyPulse(signed, identity.signing_public_key), true);
});

test("Pulse: signPulse 不修改入参，返回带 sig 的新对象", () => {
  const { keys } = makeIdentityKeys("A");
  const pulse = basePulse("sess-key");
  const signed = signPulse(pulse, keys.signingPrivateKey);
  assert.equal(pulse.sig, undefined);
  assert.notEqual(signed, pulse);
  assert.equal(typeof signed.sig, "string");
});

test("Pulse: 篡改 status_code / pulse_id / tags 后 verifyPulse 失败", () => {
  const { identity, keys } = makeIdentityKeys("A");
  const signed = signPulse(basePulse(identity.exchange_public_key), keys.signingPrivateKey);

  const tamperedStatus = { ...signed, status_code: "off" };
  assert.throws(() => verifyPulse(tamperedStatus, keys.signingPublicKey), SocialError);

  const tamperedId = { ...signed, pulse_id: crypto.randomUUID() };
  assert.throws(() => verifyPulse(tamperedId, keys.signingPublicKey), SocialError);

  const tamperedTags = { ...signed, tags: ["siqqis_core", "hacked"] };
  assert.throws(() => verifyPulse(tamperedTags, keys.signingPublicKey), SocialError);
});

test("Pulse: 篡改 sig 本身后 verifyPulse 失败", () => {
  const { identity, keys } = makeIdentityKeys("A");
  const signed = signPulse(basePulse(identity.exchange_public_key), keys.signingPrivateKey);
  const tamperedSig = { ...signed, sig: crypto.randomBytes(64).toString("base64url") };
  assert.throws(() => verifyPulse(tamperedSig, keys.signingPublicKey), SocialError);
});

test("Pulse: 错公钥 verifyPulse 失败", () => {
  const a = makeIdentityKeys("A");
  const b = makeIdentityKeys("B");
  const signed = signPulse(basePulse(a.identity.exchange_public_key), a.keys.signingPrivateKey);
  assert.throws(() => verifyPulse(signed, b.keys.signingPublicKey), SocialError);
});

test("Pulse: 签名载荷用 stableStringify 且不含 sig 字段", () => {
  const { identity, keys } = makeIdentityKeys("A");
  const signed = signPulse(basePulse(identity.exchange_public_key), keys.signingPrivateKey);
  const payload = pulseSigningPayload(signed);
  assert.equal("sig" in payload, false);
  assert.equal(payload.v, 1);
  // 键序无关：打乱插入顺序后 stableStringify 结果一致
  const { stableStringify } = require("../invite");
  const shuffled = {};
  for (const k of Object.keys(payload).reverse()) shuffled[k] = payload[k];
  assert.equal(stableStringify(pulseSigningPayload(signed)), stableStringify(shuffled));
});

test("Pulse: verifyPulse 先走契约 validatePulse，缺字段直接抛错", () => {
  const { keys } = makeIdentityKeys("A");
  const incomplete = { v: 1, kind: "siqqis.resonance.pulse.v1" };
  assert.throws(() => verifyPulse(incomplete, keys.signingPublicKey), (err) => err.code === "pulse_invalid_version" || err.code === "pulse_invalid_kind" || err.code === "pulse_invalid_id");
});

test("Pulse: signPulse 签名前先跑契约校验，坏对象不产生签名", () => {
  const { identity, keys } = makeIdentityKeys("A");

  const withText = { ...basePulse(identity.exchange_public_key), text: "hello" };
  assert.throws(() => signPulse(withText, keys.signingPrivateKey), SocialError);

  const withUnknownKey = { ...basePulse(identity.exchange_public_key), evil_field: 1 };
  assert.throws(() => signPulse(withUnknownKey, keys.signingPrivateKey), SocialError);

  const badStatus = { ...basePulse(identity.exchange_public_key), status_code: "not-a-status" };
  assert.throws(() => signPulse(badStatus, keys.signingPrivateKey), SocialError);
});

test("Pulse: verifyPulse 接受 pet_id 形态公钥（ed25519: 前缀）", () => {
  const { identity, keys } = makeIdentityKeys("A");
  const signed = signPulse(basePulse(identity.exchange_public_key), keys.signingPrivateKey);
  assert.equal(identity.pet_id.startsWith("ed25519:"), true);
  assert.equal(verifyPulse(signed, identity.pet_id), true);
});

test("Session: 两端 X25519 临时密钥派生出同一密钥", () => {
  const a = createSessionKeys();
  const b = createSessionKeys();
  const keyA = deriveSessionKey({ privateKey: a.privateKey, peerPublicKey: b.publicKey, context: "help-package" });
  const keyB = deriveSessionKey({ privateKey: b.privateKey, peerPublicKey: a.publicKey, context: "help-package" });
  assert.ok(Buffer.isBuffer(keyA));
  assert.equal(keyA.length, 32);
  assert.ok(keyA.equals(keyB));
});

test("Session: context 不同则派生密钥不同", () => {
  const a = createSessionKeys();
  const b = createSessionKeys();
  const k1 = deriveSessionKey({ privateKey: a.privateKey, peerPublicKey: b.publicKey, context: "ctx-1" });
  const k2 = deriveSessionKey({ privateKey: a.privateKey, peerPublicKey: b.publicKey, context: "ctx-2" });
  assert.equal(k1.equals(k2), false);
});

test("Session: seal/open 往返成功（含 AAD）", () => {
  const a = createSessionKeys();
  const b = createSessionKeys();
  const key = deriveSessionKey({ privateKey: a.privateKey, peerPublicKey: b.publicKey, context: "roundtrip" });
  const plaintext = JSON.stringify({ type: "companion_25", minutes: 25 });
  const aad = "siqqis|session|roundtrip";
  const sealed = seal({ key, plaintext, aad });
  assert.equal(sealed.nonce.length > 0, true);
  assert.equal(open({ key, nonce: sealed.nonce, ciphertext: sealed.ciphertext, tag: sealed.tag, aad }), plaintext);
});

test("Session: 篡改 ciphertext / tag / nonce / AAD 或错密钥必须失败", () => {
  const a = createSessionKeys();
  const b = createSessionKeys();
  const key = deriveSessionKey({ privateKey: a.privateKey, peerPublicKey: b.publicKey, context: "tamper" });
  const sealed = seal({ key, plaintext: "secret-payload", aad: "aad-1" });

  assert.throws(() => open({ key, nonce: sealed.nonce, ciphertext: Buffer.concat([Buffer.from("X"), Buffer.from(sealed.ciphertext, "base64url")]).toString("base64url"), tag: sealed.tag, aad: "aad-1" }), SocialError);
  assert.throws(() => open({ key, nonce: sealed.nonce, ciphertext: sealed.ciphertext, tag: crypto.randomBytes(16).toString("base64url"), aad: "aad-1" }), SocialError);
  assert.throws(() => open({ key, nonce: crypto.randomBytes(12).toString("base64url"), ciphertext: sealed.ciphertext, tag: sealed.tag, aad: "aad-1" }), SocialError);
  assert.throws(() => open({ key, nonce: sealed.nonce, ciphertext: sealed.ciphertext, tag: sealed.tag, aad: "aad-2" }), SocialError);

  const wrongKey = deriveSessionKey({ privateKey: b.privateKey, peerPublicKey: b.publicKey, context: "tamper" });
  assert.throws(() => open({ key: wrongKey, nonce: sealed.nonce, ciphertext: sealed.ciphertext, tag: sealed.tag, aad: "aad-1" }), SocialError);
});

test("Session: 封包中不得出现明文", () => {
  const a = createSessionKeys();
  const b = createSessionKeys();
  const key = deriveSessionKey({ privateKey: a.privateKey, peerPublicKey: b.publicKey, context: "no-plaintext" });
  const plaintext = "SUPER-SECRET-帮助包-42";
  const sealed = seal({ key, plaintext, aad: "aad" });
  const envelope = JSON.stringify(sealed);
  assert.equal(envelope.includes(plaintext), false);
  assert.equal(Buffer.from(sealed.ciphertext, "base64url").includes(Buffer.from(plaintext, "utf8")), false);
  assert.equal(Buffer.from(sealed.nonce, "base64url").includes(Buffer.from(plaintext, "utf8")), false);
  assert.equal(Buffer.from(sealed.tag, "base64url").includes(Buffer.from(plaintext, "utf8")), false);
});

test("Session: 派生缺少 context 抛 SocialError", () => {
  const a = createSessionKeys();
  const b = createSessionKeys();
  assert.throws(
    () => deriveSessionKey({ privateKey: a.privateKey, peerPublicKey: b.publicKey, context: "" }),
    (err) => err instanceof SocialError && err.code === "session_context_missing",
  );
});

test("Receipt: 双方各签一份后 verifyReceipt 通过", () => {
  const a = makeIdentityKeys("A");
  const b = makeIdentityKeys("B");
  let receipt = signReceipt(baseReceipt(), { role: "a", privateKey: a.keys.signingPrivateKey });
  receipt = signReceipt(receipt, { role: "b", privateKey: b.keys.signingPrivateKey });
  assert.equal(typeof receipt.sig_a, "string");
  assert.equal(typeof receipt.sig_b, "string");
  assert.equal(verifyReceipt(receipt, { publicKeyA: a.keys.signingPublicKey, publicKeyB: b.keys.signingPublicKey }), true);
  assert.equal(verifyReceipt(receipt, { publicKeyA: a.identity.signing_public_key, publicKeyB: b.identity.signing_public_key }), true);
});

test("Receipt: 签名载荷不包含 sig_a/sig_b", () => {
  const a = makeIdentityKeys("A");
  const receipt = signReceipt(baseReceipt(), { role: "a", privateKey: a.keys.signingPrivateKey });
  const payload = receiptSigningPayload(receipt);
  assert.equal("sig_a" in payload, false);
  assert.equal("sig_b" in payload, false);
  assert.equal(payload.kind, "siqqis.resonance.receipt.v1");
});

test("Receipt: 任一签名篡改则失败", () => {
  const a = makeIdentityKeys("A");
  const b = makeIdentityKeys("B");
  let receipt = signReceipt(baseReceipt(), { role: "a", privateKey: a.keys.signingPrivateKey });
  receipt = signReceipt(receipt, { role: "b", privateKey: b.keys.signingPrivateKey });

  assert.throws(() => verifyReceipt({ ...receipt, sig_a: crypto.randomBytes(64).toString("base64url") }, { publicKeyA: a.keys.signingPublicKey, publicKeyB: b.keys.signingPublicKey }), SocialError);
  assert.throws(() => verifyReceipt({ ...receipt, sig_b: crypto.randomBytes(64).toString("base64url") }, { publicKeyA: a.keys.signingPublicKey, publicKeyB: b.keys.signingPublicKey }), SocialError);
});

test("Receipt: 公钥错位（A 的签用 B 的钥验）失败", () => {
  const a = makeIdentityKeys("A");
  const b = makeIdentityKeys("B");
  let receipt = signReceipt(baseReceipt(), { role: "a", privateKey: a.keys.signingPrivateKey });
  receipt = signReceipt(receipt, { role: "b", privateKey: b.keys.signingPrivateKey });
  assert.throws(() => verifyReceipt(receipt, { publicKeyA: b.keys.signingPublicKey, publicKeyB: a.keys.signingPublicKey }), SocialError);
});

test("Receipt: 签名缺失则失败（契约校验拦截）", () => {
  const a = makeIdentityKeys("A");
  const b = makeIdentityKeys("B");
  let receipt = signReceipt(baseReceipt(), { role: "a", privateKey: a.keys.signingPrivateKey });
  receipt = signReceipt(receipt, { role: "b", privateKey: b.keys.signingPrivateKey });
  const { sig_b, ...withoutB } = receipt;
  assert.throws(() => verifyReceipt(withoutB, { publicKeyA: a.keys.signingPublicKey, publicKeyB: b.keys.signingPublicKey }), (err) => err instanceof SocialError && err.code === "receipt_invalid_sig_b");
});

test("Receipt: role 只允许 a/b", () => {
  const a = makeIdentityKeys("A");
  assert.throws(
    () => signReceipt(baseReceipt(), { role: "c", privateKey: a.keys.signingPrivateKey }),
    (err) => err instanceof SocialError && err.code === "receipt_invalid_role",
  );
});

test("Receipt: signReceipt 签名前先跑契约校验，坏收据不产生签名", () => {
  const a = makeIdentityKeys("A");

  const withText = { ...baseReceipt(), text: "hello" };
  assert.throws(() => signReceipt(withText, { role: "a", privateKey: a.keys.signingPrivateKey }), SocialError);

  const withUnknownKey = { ...baseReceipt(), evil_field: 1 };
  assert.throws(() => signReceipt(withUnknownKey, { role: "a", privateKey: a.keys.signingPrivateKey }), SocialError);

  const { pulse_a, ...missingA } = baseReceipt();
  assert.throws(() => signReceipt(missingA, { role: "a", privateKey: a.keys.signingPrivateKey }), SocialError);
});

test("Receipt: 篡改被签字段（pulse_a）后失败", () => {
  const a = makeIdentityKeys("A");
  const b = makeIdentityKeys("B");
  let receipt = signReceipt(baseReceipt(), { role: "a", privateKey: a.keys.signingPrivateKey });
  receipt = signReceipt(receipt, { role: "b", privateKey: b.keys.signingPrivateKey });
  assert.throws(() => verifyReceipt({ ...receipt, pulse_a: crypto.randomBytes(32).toString("hex") }, { publicKeyA: a.keys.signingPublicKey, publicKeyB: b.keys.signingPublicKey }), SocialError);
});

test("crypto/index.js: 汇总导出三个模块", () => {
  const cryptoApi = require("../crypto");
  assert.equal(typeof cryptoApi.pulse.signPulse, "function");
  assert.equal(typeof cryptoApi.session.seal, "function");
  assert.equal(typeof cryptoApi.receipt.signReceipt, "function");
});