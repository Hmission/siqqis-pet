"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { SocialError } = require("../errors");
const { stateV2 } = require("../contracts");
const { STATE_SCHEMA } = require("../store");

function validV1State() {
  return {
    schema: STATE_SCHEMA,
    identity: {
      schema: "siqqis.pet.identity.v1",
      pet_id: "ed25519:aaa",
      display_name: "小银",
    },
    relationships: {
      "rel-1": { relationship_id: "rel-1", state: "active", peer: { pet_id: "ed25519:bbb" } },
      "rel-2": { relationship_id: "rel-2", state: "active", peer: { pet_id: "ed25519:ccc" } },
    },
    pending_invites: {
      "inv-1": { invite_id: "inv-1", from: "ed25519:bbb", issued_at: "2026-12-10T09:00:00Z" },
    },
    settings: { version: 1 },
  };
}

function expectSocialError(code, fn) {
  assert.throws(fn, (err) => {
    assert.ok(err instanceof SocialError, `expected SocialError, got ${err}`);
    assert.equal(err.code, code);
    return true;
  });
}

test("state_v2: 默认 v2 状态通过校验", () => {
  const state = stateV2.defaultStateV2();
  assert.equal(state.schema, stateV2.STATE_SCHEMA_V2);
  assert.ok(stateV2.validateStateV2(state));
  assert.equal(state.catalog_version, 1);
  assert.deepEqual(state.attention_ledger, { seen: {}, buckets: {}, hours: {}, days: {} });
  assert.equal(state.pulses, undefined);
  assert.deepEqual(state.traces, []);
  assert.deepEqual(state.focus, []);
});

test("state_v2: attention_ledger 形状与 AttentionPolicy 账本一致", () => {
  const { attention } = require("../contracts");
  const ledger = stateV2.defaultAttentionLedger();
  const policy = new attention.AttentionPolicy({ ledger });
  assert.deepEqual(policy.snapshot(), ledger);
  expectSocialError("state_invalid_attention_ledger", () =>
    stateV2.validateStateV2({ ...stateV2.defaultStateV2(), attention_ledger: { seen: {}, buckets: {}, hours: {} } }));
  expectSocialError("state_invalid_attention_ledger", () =>
    stateV2.validateStateV2({ ...stateV2.defaultStateV2(), attention_ledger: null }));
});

test("state_v2: v1 迁移保留 identity/relationships/pending_invites", () => {
  const v1 = validV1State();
  const v2 = stateV2.migrateState(v1);
  assert.equal(v2.schema, stateV2.STATE_SCHEMA_V2);
  assert.deepEqual(v2.identity, v1.identity);
  assert.equal(v2.relationships_legacy.length, 2);
  assert.deepEqual(
    v2.relationships_legacy.map((r) => r.relationship_id).sort(),
    ["rel-1", "rel-2"],
  );
  assert.equal(v2.pending_invites_legacy.length, 1);
  assert.equal(v2.pending_invites_legacy[0].invite_id, "inv-1");
  assert.deepEqual(v2.traces, []);
  assert.deepEqual(v2.focus, []);
  assert.equal(v2.catalog_version, 1);
});

test("state_v2: 迁移不修改输入对象", () => {
  const v1 = validV1State();
  const before = JSON.parse(JSON.stringify(v1));
  stateV2.migrateState(v1);
  assert.deepEqual(v1, before);
  assert.notEqual(v1.identity, stateV2.migrateState(v1).identity);
});

test("state_v2: legacy 记录缺内部 ID 时补对象键为 ID", () => {
  const v1 = {
    ...validV1State(),
    relationships: { "rel-9": { state: "active" } },
    pending_invites: { "inv-9": { from: "ed25519:bbb" } },
  };
  const v2 = stateV2.migrateState(v1);
  assert.equal(v2.relationships_legacy[0].relationship_id, "rel-9");
  assert.equal(v2.pending_invites_legacy[0].invite_id, "inv-9");
});

test("state_v2: settings 保留 v1 键并补齐 v2 默认", () => {
  const v2 = stateV2.migrateState(validV1State());
  assert.equal(v2.settings.version, 1);
  assert.deepEqual(v2.settings.relay_pool, []);
  assert.equal(v2.settings.local_enabled, false);
  assert.equal(v2.settings.resonance_enabled, true);
});

test("state_v2: 重复迁移幂等", () => {
  const once = stateV2.migrateState(validV1State());
  const twice = stateV2.migrateState(once);
  assert.deepEqual(twice, once);
  const v2Input = stateV2.defaultStateV2();
  assert.deepEqual(stateV2.migrateState(v2Input), v2Input);
});

test("state_v2: 错误 schema 抛错", () => {
  expectSocialError("state_schema_unsupported", () => stateV2.migrateState({ schema: "siqqis.pet.social.state.v9" }));
  expectSocialError("state_invalid", () => stateV2.migrateState(null));
  expectSocialError("state_invalid", () => stateV2.migrateState("state"));
  expectSocialError("state_invalid_schema", () => stateV2.validateStateV2({ ...stateV2.defaultStateV2(), schema: "v1" }));
  expectSocialError("state_invalid_array", () =>
    stateV2.validateStateV2({ ...stateV2.defaultStateV2(), traces: "none" }));
  expectSocialError("state_invalid_settings", () =>
    stateV2.validateStateV2({ ...stateV2.defaultStateV2(), settings: { relay_pool: [] } }));
});