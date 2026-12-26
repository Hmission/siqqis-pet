"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const { createIdentity, unlockIdentity } = require("../identity");
const { SocialError } = require("../errors");
const { signObject, verifyObject, objectSigningPayload } = require("../v1/object_sign");
const { createFocus, transitionFocus, verifyFocus } = require("../v1/focus_service");
const { createHelpPackage, verifyHelpPackage } = require("../v1/help_package_service");

const secretBox = {
  encrypt: (text) => Buffer.from(String(text), "utf8").toString("base64"),
  decrypt: (b64) => Buffer.from(String(b64), "base64").toString("utf8"),
};

function makePet(displayName) {
  const identity = createIdentity({ displayName, secretBox });
  const keys = unlockIdentity(identity, secretBox);
  return { identity, keys };
}

function makePair() {
  return { a: makePet("A"), b: makePet("B") };
}

const START_AT = "2026-12-11T10:00:00Z";

test("object_sign: signObject 不修改入参，返回带 sig 的新对象", () => {
  const { a } = makePair();
  const draft = { kind: "demo", id: "x1", note: undefined };
  const signed = signObject(draft, a.keys.signingPrivateKey);
  assert.notEqual(signed, draft);
  assert.equal(draft.sig, undefined);
  assert.equal(typeof signed.sig, "string");
  assert.equal(signed.kind, "demo");
  assert.equal(signed.id, "x1");
  assert.ok(!("note" in signed));
});

test("object_sign: verifyObject 对 KeyObject / base64url / ed25519: 三种公钥形态都通过", () => {
  const { a } = makePair();
  const signed = signObject({ kind: "demo", id: "x1" }, a.keys.signingPrivateKey);
  assert.equal(verifyObject(signed, a.keys.signingPublicKey), true);
  assert.equal(verifyObject(signed, a.identity.signing_public_key), true);
  assert.equal(verifyObject(signed, a.identity.pet_id), true);
});

test("object_sign: objectSigningPayload 排除 sig 与 undefined 字段", () => {
  const payload = objectSigningPayload({ kind: "demo", id: "x1", sig: "abc", note: undefined });
  assert.deepEqual(payload, { kind: "demo", id: "x1" });
});

test("object_sign: 篡改字段 / 篡改 sig / 错公钥 / 缺 sig 都失败", () => {
  const { a, b } = makePair();
  const signed = signObject({ kind: "demo", id: "x1", count: 1 }, a.keys.signingPrivateKey);

  assert.throws(() => verifyObject({ ...signed, id: "x2" }, a.keys.signingPublicKey), SocialError);
  assert.throws(() => verifyObject({ ...signed, count: 2 }, a.keys.signingPublicKey), SocialError);
  assert.throws(() => verifyObject({ ...signed, sig: "tampered" }, a.keys.signingPublicKey), SocialError);
  assert.throws(() => verifyObject(signed, b.keys.signingPublicKey), SocialError);
  assert.throws(() => verifyObject({ kind: "demo", id: "x1", count: 1 }, a.keys.signingPublicKey), SocialError);
});

function baseFocus(a, b, overrides = {}) {
  return createFocus({
    focusId: "focus-0001",
    fromPet: a.identity.pet_id,
    toPet: b.identity.pet_id,
    startAt: START_AT,
    privateKey: a.keys.signingPrivateKey,
    ...overrides,
  });
}

test("Focus: createFocus 默认 25 分钟，45 分钟合法，其余时长拒绝", () => {
  const { a, b } = makePair();
  const focus = baseFocus(a, b);
  assert.equal(focus.duration_minutes, 25);
  assert.equal(focus.state, "invited");
  assert.equal(focus.kind, "siqqis.focus.v1");
  assert.equal(focus.grace_seconds, 120);

  const focus45 = baseFocus(a, b, { focusId: "focus-0002", durationMinutes: 45 });
  assert.equal(focus45.duration_minutes, 45);

  for (const bad of [30, 60, 0, "25", null]) {
    assert.throws(
      () => baseFocus(a, b, { focusId: `focus-bad-${bad}`, durationMinutes: bad }),
      (err) => err instanceof SocialError && err.code === "focus_invalid_duration",
      `duration ${bad} 应被拒绝`,
    );
  }
});

test("Focus: 合法转移 invited→running→completed 与 invited→cancelled，转移后仍可验签", () => {
  const { a, b } = makePair();
  let focus = baseFocus(a, b);

  focus = transitionFocus(focus, "running", a.keys.signingPrivateKey);
  assert.equal(focus.state, "running");
  assert.equal(verifyFocus(focus, a.keys.signingPublicKey), true);

  focus = transitionFocus(focus, "completed", a.keys.signingPrivateKey);
  assert.equal(focus.state, "completed");
  assert.equal(verifyFocus(focus, a.identity.signing_public_key), true);

  const cancelled = transitionFocus(baseFocus(a, b, { focusId: "focus-0003" }), "cancelled", a.keys.signingPrivateKey);
  assert.equal(cancelled.state, "cancelled");
  assert.equal(verifyFocus(cancelled, a.keys.signingPublicKey), true);
});

test("Focus: 非法转移一律抛错", () => {
  const { a, b } = makePair();
  const invited = baseFocus(a, b);
  const running = transitionFocus(invited, "running", a.keys.signingPrivateKey);
  const completed = transitionFocus(running, "completed", a.keys.signingPrivateKey);
  const cancelled = transitionFocus(invited, "cancelled", a.keys.signingPrivateKey);

  assert.throws(() => transitionFocus(invited, "completed", a.keys.signingPrivateKey), SocialError);
  assert.throws(() => transitionFocus(invited, "invited", a.keys.signingPrivateKey), SocialError);
  assert.throws(() => transitionFocus(running, "invited", a.keys.signingPrivateKey), SocialError);
  assert.throws(() => transitionFocus(completed, "running", a.keys.signingPrivateKey), SocialError);
  assert.throws(() => transitionFocus(cancelled, "cancelled", a.keys.signingPrivateKey), SocialError);
});

test("Focus: verifyFocus 篡改字段 / 错公钥失败", () => {
  const { a, b } = makePair();
  const focus = baseFocus(a, b);

  assert.throws(() => verifyFocus({ ...focus, duration_minutes: 45 }, a.keys.signingPublicKey), SocialError);
  assert.throws(() => verifyFocus({ ...focus, to_pet: b.identity.pet_id, state: "running" }, a.keys.signingPublicKey), SocialError);
  assert.throws(() => verifyFocus(focus, b.keys.signingPublicKey), SocialError);
  assert.throws(() => verifyFocus({ ...focus, from_pet: b.identity.pet_id }, a.keys.signingPublicKey), SocialError);
});

function basePackage(a, b, overrides = {}) {
  return createHelpPackage({
    packageId: "pkg-0001",
    fromPet: a.identity.pet_id,
    toPet: b.identity.pet_id,
    privateKey: a.keys.signingPrivateKey,
    ...overrides,
  });
}

test("HelpPackage: 四种类型的 payload 白名单规则正确", () => {
  const { a, b } = makePair();

  const companion = basePackage(a, b, { packageId: "pkg-c1", packageType: "companion_25", payload: {} });
  assert.deepEqual(companion.payload, {});
  assert.equal(verifyHelpPackage(companion, a.keys.signingPublicKey), true);

  const walk = basePackage(a, b, { packageId: "pkg-w1", packageType: "review_walk", payload: {} });
  assert.equal(verifyHelpPackage(walk, a.identity.signing_public_key), true);

  const checklist = basePackage(a, b, { packageId: "pkg-k1", packageType: "checklist", payload: { checklist_id: "ship_preflight" } });
  assert.deepEqual(checklist.payload, { checklist_id: "ship_preflight" });
  assert.equal(checklist.catalog_version, 1);

  const postcard = basePackage(a, b, { packageId: "pkg-p1", packageType: "postcard", payload: { asset_id: "postcard_tea" } });
  assert.deepEqual(postcard.payload, { asset_id: "postcard_tea" });
});

test("HelpPackage: 多余 / 缺失 / 自由文本 payload 键一律拒绝", () => {
  const { a, b } = makePair();

  assert.throws(
    () => basePackage(a, b, { packageId: "pkg-x1", packageType: "companion_25", payload: { text: "hi" } }),
    (err) => err instanceof SocialError && err.code === "help_package_payload_unknown_key",
  );
  assert.throws(
    () => basePackage(a, b, { packageId: "pkg-x2", packageType: "checklist", payload: {} }),
    (err) => err instanceof SocialError && err.code === "help_package_payload_missing_key",
  );
  assert.throws(
    () => basePackage(a, b, { packageId: "pkg-x3", packageType: "checklist", payload: { checklist_id: "ship_preflight", extra: "e" } }),
    (err) => err instanceof SocialError && err.code === "help_package_payload_unknown_key",
  );
  assert.throws(
    () => basePackage(a, b, { packageId: "pkg-x4", packageType: "postcard", payload: { asset_id: "" } }),
    (err) => err instanceof SocialError && err.code === "help_package_payload_invalid_value",
  );
  assert.throws(
    () => basePackage(a, b, { packageId: "pkg-x5", packageType: "mystery_pack", payload: {} }),
    (err) => err instanceof SocialError && err.code === "catalog_invalid_package",
  );
  assert.throws(
    () => basePackage(a, b, { packageId: "pkg-x6", packageType: "companion_25", catalogVersion: 2, payload: {} }),
    (err) => err instanceof SocialError && err.code === "help_package_invalid_catalog_version",
  );
});

test("HelpPackage: verifyHelpPackage 篡改字段 / 错公钥失败", () => {
  const { a, b } = makePair();
  const pkg = basePackage(a, b, { packageType: "checklist", payload: { checklist_id: "ship_preflight" } });

  assert.throws(() => verifyHelpPackage({ ...pkg, package_type: "postcard" }, a.keys.signingPublicKey), SocialError);
  assert.throws(() => verifyHelpPackage({ ...pkg, payload: { checklist_id: "focus_reset" } }, a.keys.signingPublicKey), SocialError);
  assert.throws(() => verifyHelpPackage({ ...pkg, to_pet: b.identity.pet_id, package_id: "pkg-0002" }, a.keys.signingPublicKey), SocialError);
  assert.throws(() => verifyHelpPackage(pkg, b.keys.signingPublicKey), SocialError);
  assert.equal(verifyHelpPackage(pkg, a.identity.pet_id), true);
});

test("HelpPackage: createHelpPackage 不修改入参 payload 引用以外的字段，返回带 sig 新对象", () => {
  const { a, b } = makePair();
  const payload = { checklist_id: "ship_preflight" };
  const pkg = basePackage(a, b, { packageId: "pkg-imm", packageType: "checklist", payload });
  assert.notEqual(pkg, payload);
  assert.equal(typeof pkg.sig, "string");
  assert.deepEqual(pkg.payload, { checklist_id: "ship_preflight" });
});

test("v1/index: 新导出已挂载", () => {
  const v1 = require("../v1");
  assert.equal(typeof v1.signObject, "function");
  assert.equal(typeof v1.verifyObject, "function");
  assert.equal(typeof v1.objectSigningPayload, "function");
  assert.equal(typeof v1.createFocus, "function");
  assert.equal(typeof v1.transitionFocus, "function");
  assert.equal(typeof v1.verifyFocus, "function");
  assert.equal(typeof v1.createHelpPackage, "function");
  assert.equal(typeof v1.verifyHelpPackage, "function");
});