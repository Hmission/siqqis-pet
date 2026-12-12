"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { createIdentity, unlockIdentity } = require("../identity");
const { SocialError } = require("../errors");
const { defaultStateV2 } = require("../contracts/state_v2");
const { createTrace, verifyTrace } = require("../v1/trace_service");
const { TraceStore, MAX_TRACES } = require("../v1/trace_store");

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

const CREATED_AT = "2026-12-11T10:00:00Z";

function baseTrace(a, b, overrides = {}) {
  return createTrace({
    traceId: "trace-0001",
    objectType: "help_package",
    fromPet: a.identity.pet_id,
    toPet: b.identity.pet_id,
    payload: { package_id: "pkg-1" },
    privateKey: a.keys.signingPrivateKey,
    now: Date.parse(CREATED_AT),
    ...overrides,
  });
}

test("Trace: createTrace 生成 V1 字段并通过验签", () => {
  const { a, b } = makePair();
  const trace = baseTrace(a, b);

  assert.equal(trace.kind, "siqqis.trace.v1");
  assert.equal(trace.trace_id, "trace-0001");
  assert.equal(trace.object_type, "help_package");
  assert.equal(trace.from_pet, a.identity.pet_id);
  assert.equal(trace.to_pet, b.identity.pet_id);
  assert.equal(trace.relationship_id, null);
  assert.equal(trace.created_at, new Date(CREATED_AT).toISOString());
  assert.deepEqual(trace.payload, { package_id: "pkg-1" });
  assert.equal(typeof trace.sig, "string");
  assert.equal(verifyTrace(trace, a.keys.signingPublicKey), true);
  assert.equal(verifyTrace(trace, a.identity.pet_id), true);
});

test("Trace: createTrace 不修改入参 payload", () => {
  const { a, b } = makePair();
  const payload = { package_id: "pkg-1" };
  const trace = baseTrace(a, b, { payload });
  assert.deepEqual(payload, { package_id: "pkg-1" });
  assert.notEqual(trace.payload, payload);
});

test("Trace: 篡改 object_type / payload / from_pet / 错公钥均失败", () => {
  const { a, b } = makePair();
  const trace = baseTrace(a, b);

  assert.throws(() => verifyTrace({ ...trace, object_type: "focus" }, a.keys.signingPublicKey), SocialError);
  assert.throws(
    () => verifyTrace({ ...trace, payload: { package_id: "pkg-2" } }, a.keys.signingPublicKey),
    SocialError,
  );
  assert.throws(() => verifyTrace({ ...trace, from_pet: b.identity.pet_id }, a.keys.signingPublicKey), SocialError);
  assert.throws(() => verifyTrace(trace, b.keys.signingPublicKey), SocialError);
});

test("Trace: 自由文本/未知 object_type/关系字段被契约拒绝", () => {
  const { a, b } = makePair();
  assert.throws(
    () => baseTrace(a, b, { payload: { text: "hi" } }),
    (err) => err instanceof SocialError && err.code === "trace_free_content",
  );
  assert.throws(
    () => baseTrace(a, b, { objectType: "message" }),
    (err) => err instanceof SocialError && err.code === "trace_invalid_object_type",
  );
  assert.throws(
    () => baseTrace(a, b, { payload: { file: "a.bin" } }),
    (err) => err instanceof SocialError && err.code === "trace_free_content",
  );
});

test("TraceStore: add/list 去重、最新在前、payload 为副本", () => {
  const { a, b } = makePair();
  const state = defaultStateV2();
  const store = new TraceStore(state);

  const t1 = baseTrace(a, b, { traceId: "trace-1" });
  const t2 = baseTrace(a, b, { traceId: "trace-2", objectType: "focus", payload: {} });

  assert.equal(store.add(t1), true);
  assert.equal(store.add(t2), true);
  assert.equal(store.add(t1), false);
  assert.equal(store.size(), 2);
  assert.deepEqual(store.list().map((x) => x.trace_id), ["trace-2", "trace-1"]);
  assert.deepEqual(store.list({ objectType: "focus" }).map((x) => x.trace_id), ["trace-2"]);
  assert.equal(state.traces.length, 2);

  const listed = store.list();
  listed[0].payload.changed = "outside";
  assert.equal(state.traces[0].payload.changed, undefined);
});

test("TraceStore: 超过 MAX_TRACES 删除最旧", () => {
  const { a, b } = makePair();
  const state = defaultStateV2();
  const store = new TraceStore(state);

  for (let i = 0; i < MAX_TRACES + 1; i += 1) {
    store.add(baseTrace(a, b, { traceId: `trace-${i}`, payload: { package_id: `pkg-${i}` } }));
  }
  assert.equal(store.size(), MAX_TRACES);
  assert.equal(state.traces[0].trace_id, `trace-${MAX_TRACES}`);
  assert.equal(state.traces.some((trace) => trace.trace_id === "trace-0"), false);
});

test("TraceStore: remove/clear 生效，非法 state 拒绝", () => {
  const { a, b } = makePair();
  const state = defaultStateV2();
  const store = new TraceStore(state);
  store.add(baseTrace(a, b, { traceId: "trace-1" }));
  store.add(baseTrace(a, b, { traceId: "trace-2" }));

  assert.equal(store.remove("trace-1"), true);
  assert.equal(store.remove("trace-1"), false);
  assert.equal(store.size(), 1);
  assert.equal(store.clear(), 1);
  assert.equal(store.size(), 0);

  assert.throws(() => new TraceStore({}), SocialError);
});