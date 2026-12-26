"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { SocialError } = require("../errors");
const contracts = require("../contracts");

const {
  catalog,
  pulse,
  trace,
  receipt,
  focus,
  helpPackage,
  transport,
  attention,
} = contracts;

function validPulse(overrides = {}) {
  return {
    v: 1,
    kind: pulse.PULSE_SCHEMA,
    pulse_id: "pulse-1",
    session_key: "session-key-1",
    signing_key: "signing-key-1",
    display_name: "小银",
    avatar_pack: "ai-20261208-arm-skel",
    status_code: "working",
    tags: ["siqqis_core", "deskpet"],
    intent: "companion",
    geo_band: "wx4g0",
    time_bucket: "2026-12-11T10:30",
    nonce: "nonce-1",
    sig: "sig-1",
    ...overrides,
  };
}

function validTrace(overrides = {}) {
  return {
    kind: trace.TRACE_SCHEMA,
    trace_id: "trace-1",
    object_type: "postcard",
    from_pet: "ed25519:aaa",
    to_pet: "ed25519:bbb",
    relationship_id: null,
    created_at: "2026-12-11T10:30:00Z",
    payload: { asset_id: "card-1" },
    sig: "sig-1",
    ...overrides,
  };
}

function validReceipt(overrides = {}) {
  return {
    kind: receipt.RECEIPT_SCHEMA,
    pulse_a: "hash-a",
    pulse_b: "hash-b",
    ts: "2026-12-11T10:30:00Z",
    sig_a: "sig-a",
    sig_b: "sig-b",
    ...overrides,
  };
}

function validFocus(overrides = {}) {
  return {
    kind: focus.FOCUS_SCHEMA,
    focus_id: "focus-1",
    from_pet: "ed25519:aaa",
    to_pet: "ed25519:bbb",
    duration_minutes: 25,
    start_at: "2026-12-11T10:30:00Z",
    grace_seconds: 120,
    state: "invited",
    sig: "sig-1",
    ...overrides,
  };
}

function validHelpPackage(overrides = {}) {
  return {
    kind: helpPackage.HELP_PACKAGE_SCHEMA,
    package_id: "pkg-1",
    package_type: "checklist",
    catalog_version: 1,
    payload: { checklist_id: "ship_preflight" },
    from_pet: "ed25519:aaa",
    to_pet: "ed25519:bbb",
    sig: "sig-1",
    ...overrides,
  };
}

function expectSocialError(code, fn) {
  assert.throws(fn, (err) => {
    assert.ok(err instanceof SocialError, `expected SocialError, got ${err}`);
    assert.equal(err.code, code);
    return true;
  });
}

test("catalog: 计数严格 8/8/3/4", () => {
  assert.equal(catalog.COUNTS.statuses, 8);
  assert.equal(catalog.COUNTS.gestures, 8);
  assert.equal(catalog.COUNTS.invites, 3);
  assert.equal(catalog.COUNTS.help_packages, 4);
  assert.equal(catalog.STATUS_CODES.length, 8);
  assert.equal(catalog.GESTURE_CODES.length, 8);
  assert.equal(catalog.INVITE_CODES.length, 3);
  assert.equal(catalog.PACKAGE_TYPES.length, 4);
});

test("catalog: 枚举全部冻结", () => {
  assert.ok(Object.isFrozen(catalog.STATUS_CODES));
  assert.ok(Object.isFrozen(catalog.GESTURE_CODES));
  assert.ok(Object.isFrozen(catalog.INVITE_CODES));
  assert.ok(Object.isFrozen(catalog.PACKAGE_TYPES));
  assert.ok(Object.isFrozen(catalog.STATUS_LABELS));
});

test("catalog: 未知状态/手势/邀请/帮助包被拒绝", () => {
  expectSocialError("catalog_invalid_status", () => catalog.assertStatus("party"));
  expectSocialError("catalog_invalid_gesture", () => catalog.assertGesture("dance"));
  expectSocialError("catalog_invalid_invite", () => catalog.assertInvite("dinner"));
  expectSocialError("catalog_invalid_package", () => catalog.assertPackageType("money"));
  assert.equal(catalog.assertStatus("working"), "working");
  assert.equal(catalog.assertGesture("tea"), "tea");
  assert.equal(catalog.assertInvite("focus_25"), "focus_25");
  assert.equal(catalog.assertPackageType("postcard"), "postcard");
});

test("pulse: 合法脉冲通过校验", () => {
  const validated = pulse.validatePulse(validPulse());
  assert.equal(validated.kind, pulse.PULSE_SCHEMA);
});

test("pulse: 拒绝 intro/text/自由文本字段", () => {
  expectSocialError("pulse_free_content", () => pulse.validatePulse(validPulse({ intro: "你好" })));
  expectSocialError("pulse_free_content", () => pulse.validatePulse(validPulse({ text: "随便说" })));
  expectSocialError("pulse_free_content", () => pulse.validatePulse(validPulse({ message: "hi" })));
});

test("pulse: 拒绝未知 status/intent 与未知键", () => {
  expectSocialError("catalog_invalid_status", () => pulse.validatePulse(validPulse({ status_code: "party" })));
  expectSocialError("pulse_invalid_intent", () => pulse.validatePulse(validPulse({ intent: "share" })));
  expectSocialError("pulse_unknown_key", () => pulse.validatePulse(validPulse({ extra: 1 })));
});

test("pulse: 拒绝非法 tags/time_bucket/geo_band", () => {
  expectSocialError("pulse_invalid_tags", () => pulse.validatePulse(validPulse({ tags: ["a", "b", "c", "d", "e", "f"] })));
  expectSocialError("pulse_invalid_tags", () => pulse.validatePulse(validPulse({ tags: "siqqis_core" })));
  expectSocialError("pulse_invalid_time_bucket", () => pulse.validatePulse(validPulse({ time_bucket: "2026-12-11 10:30" })));
  expectSocialError("pulse_invalid_geo_band", () => pulse.validatePulse(validPulse({ geo_band: "too-long-geohash" })));
});

test("pulse: 单个 tag 长度上限 32", () => {
  assert.ok(pulse.validatePulse(validPulse({ tags: ["a".repeat(32)] })));
  expectSocialError("pulse_invalid_tag", () => pulse.validatePulse(validPulse({ tags: ["a".repeat(33)] })));
  expectSocialError("pulse_invalid_tag", () => pulse.validatePulse(validPulse({ tags: ["   "] })));
});

test("pulse: bucketKey 按 10 分钟桶取整", () => {
  const ts = Date.parse("2026-12-11T10:37:00Z");
  assert.equal(pulse.bucketKey(ts), "2026-12-11T10:30");
  assert.equal(pulse.bucketKey(Date.parse("2026-12-11T10:39:59Z")), "2026-12-11T10:30");
  assert.equal(pulse.bucketKey(Date.parse("2026-12-11T10:40:00Z")), "2026-12-11T10:40");
});

test("trace: 合法痕迹通过校验", () => {
  assert.ok(trace.validateTrace(validTrace()));
});

test("trace: payload 拒绝 text/content/message/file/url 等自由内容", () => {
  for (const key of trace.BANNED_PAYLOAD_KEYS) {
    expectSocialError("trace_free_content", () => trace.validateTrace(validTrace({ payload: { [key]: "x" } })));
  }
});

test("trace: 拒绝未知顶层键与非 null relationship_id", () => {
  expectSocialError("trace_unknown_key", () => trace.validateTrace(validTrace({ extra: 1 })));
  expectSocialError("trace_relationship_forbidden", () => trace.validateTrace(validTrace({ relationship_id: "r-1" })));
});

test("receipt: 合法收据通过，未知键与缺签名被拒绝", () => {
  assert.ok(receipt.validateReceipt(validReceipt()));
  expectSocialError("receipt_unknown_key", () => receipt.validateReceipt(validReceipt({ transferable: true })));
  expectSocialError("receipt_invalid_sig_b", () => receipt.validateReceipt(validReceipt({ sig_b: "" })));
});

test("focus: 状态机只允许 invited→running→completed/cancelled", () => {
  assert.equal(focus.assertTransition("invited", "running"), "running");
  assert.equal(focus.assertTransition("running", "completed"), "completed");
  assert.equal(focus.assertTransition("running", "cancelled"), "cancelled");
  assert.equal(focus.assertTransition("invited", "cancelled"), "cancelled");
  expectSocialError("focus_invalid_transition", () => focus.assertTransition("invited", "completed"));
  expectSocialError("focus_invalid_transition", () => focus.assertTransition("completed", "running"));
  expectSocialError("focus_invalid_transition", () => focus.assertTransition("cancelled", "running"));
  expectSocialError("focus_invalid_transition", () => focus.assertTransition("invited", "invited"));
  expectSocialError("focus_invalid_state", () => focus.assertTransition("invited", "paused"));
});

test("focus: 合法专注通过，非法时长/未知键被拒绝", () => {
  assert.ok(focus.validateFocus(validFocus()));
  assert.ok(focus.validateFocus(validFocus({ duration_minutes: 45 })));
  expectSocialError("focus_invalid_duration", () => focus.validateFocus(validFocus({ duration_minutes: 30 })));
  expectSocialError("focus_unknown_key", () => focus.validateFocus(validFocus({ note: "加油" })));
  expectSocialError("focus_invalid_state", () => focus.validateFocus(validFocus({ state: "paused" })));
});

test("help_package: 合法包通过，自由内容与白名单外字段被拒绝", () => {
  assert.ok(helpPackage.validateHelpPackage(validHelpPackage()));
  expectSocialError("help_package_free_content", () => helpPackage.validateHelpPackage(validHelpPackage({ text: "帮我看看" })));
  expectSocialError("help_package_payload_unknown_key", () =>
    helpPackage.validateHelpPackage(validHelpPackage({ payload: { message: "hi" } })));
  expectSocialError("catalog_invalid_package", () =>
    helpPackage.validateHelpPackage(validHelpPackage({ package_type: "money" })));
  expectSocialError("help_package_invalid_catalog_version", () =>
    helpPackage.validateHelpPackage(validHelpPackage({ catalog_version: 2 })));
});

test("help_package: companion_25/review_walk 的 payload 必须为空对象", () => {
  assert.ok(helpPackage.validateHelpPackage(validHelpPackage({ package_type: "companion_25", payload: {} })));
  assert.ok(helpPackage.validateHelpPackage(validHelpPackage({ package_type: "review_walk", payload: {} })));
  expectSocialError("help_package_payload_unknown_key", () =>
    helpPackage.validateHelpPackage(validHelpPackage({ package_type: "companion_25", payload: { checklist_id: "c-1" } })));
  expectSocialError("help_package_payload_unknown_key", () =>
    helpPackage.validateHelpPackage(validHelpPackage({ package_type: "review_walk", payload: { text: "陪陪我" } })));
});

test("help_package: checklist 必须且只能有 checklist_id", () => {
  assert.ok(helpPackage.validateHelpPackage(validHelpPackage({ package_type: "checklist", payload: { checklist_id: "ship_preflight" } })));
  expectSocialError("help_package_payload_missing_key", () =>
    helpPackage.validateHelpPackage(validHelpPackage({ package_type: "checklist", payload: {} })));
  expectSocialError("help_package_payload_unknown_key", () =>
    helpPackage.validateHelpPackage(validHelpPackage({ package_type: "checklist", payload: { checklist_id: "ship_preflight", asset_id: "postcard_tea" } })));
  expectSocialError("help_package_payload_invalid_value", () =>
    helpPackage.validateHelpPackage(validHelpPackage({ package_type: "checklist", payload: { checklist_id: "  " } })));
});

test("help_package: postcard 必须且只能有 asset_id", () => {
  assert.ok(helpPackage.validateHelpPackage(validHelpPackage({ package_type: "postcard", payload: { asset_id: "postcard_tea" } })));
  expectSocialError("help_package_payload_missing_key", () =>
    helpPackage.validateHelpPackage(validHelpPackage({ package_type: "postcard", payload: {} })));
  expectSocialError("help_package_payload_unknown_key", () =>
    helpPackage.validateHelpPackage(validHelpPackage({ package_type: "postcard", payload: { checklist_id: "ship_preflight" } })));
});

test("transport: 适配器必须有 id/publish/subscribe/health", () => {
  const adapter = { id: "nostr", publish: async () => true, subscribe: async () => {}, health: async () => true };
  assert.equal(transport.validateTransportAdapter(adapter), adapter);
  expectSocialError("transport_unknown_id", () =>
    transport.validateTransportAdapter({ ...adapter, id: "carrier-pigeon" }));
  expectSocialError("transport_missing_method", () =>
    transport.validateTransportAdapter({ id: "manual", publish: async () => true, subscribe: async () => {} }));
});

test("transport: 共振频道按 时间桶/地理带哈希/标签哈希 组装", () => {
  const channel = transport.buildResonanceChannel({
    timeBucket: "2026-12-11T10:30",
    geoBandHash: "ab12cd34",
    tagHash: "ef56abcd",
  });
  assert.equal(channel, "siqqis-resonance-v1/2026-12-11T10:30/ab12cd34/ef56abcd");
  expectSocialError("transport_invalid_bucket", () =>
    transport.buildResonanceChannel({ timeBucket: "10:30", geoBandHash: "ab12cd34", tagHash: "ef56abcd" }));
});

test("attention: 同一 pulse 第 2 次曝光被拒绝", () => {
  const policy = new attention.AttentionPolicy();
  const t0 = Date.parse("2026-12-11T10:00:00Z");
  assert.equal(policy.tryAdmit("p1", t0).allowed, true);
  const second = policy.tryAdmit("p1", t0);
  assert.equal(second.allowed, false);
  assert.equal(second.reason, "duplicate_pulse");
});

test("attention: 同桶第 2 条被拒绝", () => {
  const policy = new attention.AttentionPolicy();
  const t0 = Date.parse("2026-12-11T10:00:00Z");
  assert.equal(policy.tryAdmit("p1", t0).allowed, true);
  const second = policy.tryAdmit("p2", t0);
  assert.equal(second.allowed, false);
  assert.equal(second.reason, "bucket_full");
});

test("attention: 同小时第 4 条被拒绝", () => {
  const policy = new attention.AttentionPolicy();
  const base = Date.parse("2026-12-11T10:00:00Z");
  assert.equal(policy.tryAdmit("p1", base).allowed, true);
  assert.equal(policy.tryAdmit("p2", base + 10 * 60_000).allowed, true);
  assert.equal(policy.tryAdmit("p3", base + 20 * 60_000).allowed, true);
  const fourth = policy.tryAdmit("p4", base + 30 * 60_000);
  assert.equal(fourth.allowed, false);
  assert.equal(fourth.reason, "hour_full");
});

test("attention: 同天第 11 条被拒绝", () => {
  const policy = new attention.AttentionPolicy();
  const dayStart = Date.parse("2026-12-11T00:00:00Z");
  let admitted = 0;
  for (let hour = 0; hour < 4 && admitted < 10; hour++) {
    const slots = hour < 3 ? 3 : 1;
    for (let slot = 0; slot < slots; slot++) {
      const ts = dayStart + hour * 60 * 60_000 + slot * 10 * 60_000;
      const result = policy.tryAdmit(`p-${admitted + 1}`, ts);
      assert.equal(result.allowed, true, `第 ${admitted + 1} 条应放行: ${result.reason}`);
      admitted += 1;
    }
  }
  assert.equal(admitted, 10);
  const eleventh = policy.tryAdmit("p-11", dayStart + 5 * 60 * 60_000);
  assert.equal(eleventh.allowed, false);
  assert.equal(eleventh.reason, "day_full");
});

test("attention: 账本快照/恢复后预算不被绕过", () => {
  const policy = new attention.AttentionPolicy();
  const base = Date.parse("2026-12-11T10:00:00Z");
  assert.equal(policy.tryAdmit("p1", base).allowed, true);
  assert.equal(policy.tryAdmit("p2", base + 10 * 60_000).allowed, true);
  const snapshot = policy.snapshot();
  const restored = new attention.AttentionPolicy({ ledger: snapshot });
  assert.equal(restored.tryAdmit("p1", base).reason, "duplicate_pulse");
  const third = restored.tryAdmit("p3", base + 20 * 60_000);
  assert.equal(third.allowed, true);
  const fourth = restored.tryAdmit("p4", base + 30 * 60_000);
  assert.equal(fourth.allowed, false);
  assert.equal(fourth.reason, "hour_full");
});

test("attention: 非法输入抛 SocialError", () => {
  const policy = new attention.AttentionPolicy();
  expectSocialError("attention_invalid_pulse_id", () => policy.tryAdmit("", Date.now()));
  expectSocialError("attention_invalid_time", () => policy.tryAdmit("p1", "now"));
  expectSocialError("attention_ledger_invalid", () => new attention.AttentionPolicy({ ledger: { seen: [] } }));
});