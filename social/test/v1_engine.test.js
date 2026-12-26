"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");

const { SocialError } = require("../errors");
const { STATE_SCHEMA } = require("../store");
const { defaultStateV2 } = require("../contracts/state_v2");
const { BUCKET_MS, bucketStart, nextBucketStart, currentBucket } = require("../v1/time_bucket");
const { AttentionState } = require("../v1/attention_state");
const { listStatuses, listGestures, listInvites, listPackages, labelOf } = require("../v1/catalog_view");

test("time_bucket: 10 分钟对齐与桶边界", () => {
  assert.equal(BUCKET_MS, 600000);

  const base = Date.UTC(2026, 0, 1, 10, 0, 0);
  assert.equal(bucketStart(base), base);
  assert.equal(bucketStart(base + 9 * 60 * 1000 + 59999), base);
  assert.equal(bucketStart(base + 10 * 60 * 1000), base + BUCKET_MS);
  assert.equal(nextBucketStart(base + 5 * 60 * 1000), base + BUCKET_MS);
  assert.equal(nextBucketStart(base), base + BUCKET_MS);

  assert.equal(currentBucket(base), "2026-01-01T10:00");
  assert.equal(currentBucket(base + 9 * 60 * 1000 + 59999), "2026-01-01T10:00");
  assert.equal(currentBucket(base + 10 * 60 * 1000), "2026-01-01T10:10");
});

test("time_bucket: 非法时间抛 TypeError", () => {
  assert.throws(() => bucketStart(NaN), TypeError);
  assert.throws(() => nextBucketStart("abc"), TypeError);
});

test("AttentionState: admit 写回账本，重复 pulse 二次拒绝", () => {
  const state = defaultStateV2();
  const attention = new AttentionState(state);
  const ts = Date.UTC(2026, 0, 1, 10, 0, 0);

  const first = attention.admit("pulse-a", ts);
  assert.equal(first.allowed, true);
  assert.equal(state.attention_ledger.seen["pulse-a"], 1);

  const dup = attention.admit("pulse-a", ts + 60 * 60 * 1000);
  assert.equal(dup.allowed, false);
  assert.equal(dup.reason, "duplicate_pulse");
});

test("AttentionState: 同桶第二曝光被 bucket_full 拒绝", () => {
  const attention = new AttentionState(defaultStateV2());
  const ts = Date.UTC(2026, 0, 1, 10, 0, 0);
  assert.equal(attention.admit("p1", ts).allowed, true);
  const second = attention.admit("p2", ts + 1000);
  assert.equal(second.allowed, false);
  assert.equal(second.reason, "bucket_full");
});

test("AttentionState: 小时预算 3 不被绕过", () => {
  const attention = new AttentionState(defaultStateV2());
  const hour = Date.UTC(2026, 0, 1, 8, 0, 0);
  assert.equal(attention.admit("h1", hour).allowed, true);
  assert.equal(attention.admit("h2", hour + 10 * 60 * 1000).allowed, true);
  assert.equal(attention.admit("h3", hour + 20 * 60 * 1000).allowed, true);
  const fourth = attention.admit("h4", hour + 30 * 60 * 1000);
  assert.equal(fourth.allowed, false);
  assert.equal(fourth.reason, "hour_full");
});

test("AttentionState: 日预算 10 不被绕过", () => {
  const attention = new AttentionState(defaultStateV2());
  const day = Date.UTC(2026, 1, 1, 0, 0, 0);
  let admitted = 0;
  for (let hour = 0; hour < 3; hour += 1) {
    for (let minute = 0; minute < 3; minute += 1) {
      const result = attention.admit(`d-${hour}-${minute}`, day + hour * 3600000 + minute * 600000);
      assert.equal(result.allowed, true);
      admitted += 1;
    }
  }
  assert.equal(attention.admit("d-3-0", day + 3 * 3600000).allowed, true);
  admitted += 1;
  assert.equal(admitted, 10);
  const eleventh = attention.admit("d-3-1", day + 3 * 3600000 + 10 * 60000);
  assert.equal(eleventh.allowed, false);
  assert.equal(eleventh.reason, "day_full");
});

test("AttentionState: JSON 序列化恢复后同一 pulse 不能二次曝光", () => {
  const attention = new AttentionState(defaultStateV2());
  const ts = Date.UTC(2026, 0, 1, 12, 0, 0);
  assert.equal(attention.admit("persist-me", ts).allowed, true);

  const restored = new AttentionState(JSON.parse(JSON.stringify(attention.state)));
  const again = restored.admit("persist-me", ts + 2 * 60 * 60 * 1000);
  assert.equal(again.allowed, false);
  assert.equal(again.reason, "duplicate_pulse");
  assert.deepEqual(restored.snapshot(), attention.snapshot());
});

test("AttentionState: 非法 state 构造被 validateStateV2 拒绝", () => {
  assert.throws(() => new AttentionState({ schema: "wrong" }), SocialError);
  assert.throws(() => new AttentionState(null), SocialError);
});

test("AttentionState.fromV1: v1 迁移且 legacy 好友数据保留", () => {
  const v1 = {
    schema: STATE_SCHEMA,
    identity: { display_name: "旧我" },
    relationships: { rel_a: { relationship_id: "rel_a", peer_name: "旧友" } },
    pending_invites: { inv_b: { invite_id: "inv_b" } },
  };
  const attention = AttentionState.fromV1(v1);

  assert.equal(attention.state.schema, "siqqis.pet.social.state.v2");
  assert.equal(attention.state.relationships_legacy.length, 1);
  assert.equal(attention.state.relationships_legacy[0].peer_name, "旧友");
  assert.equal(attention.state.pending_invites_legacy.length, 1);
  assert.deepEqual(attention.snapshot(), { seen: {}, buckets: {}, hours: {}, days: {} });

  const ts = Date.UTC(2026, 0, 1, 15, 0, 0);
  assert.equal(attention.admit("after-migrate", ts).allowed, true);
  assert.equal(attention.state.attention_ledger.seen["after-migrate"], 1);
});

test("catalog_view: 四类目录计数 8/8/3/4 与中文标签", () => {
  assert.equal(listStatuses().length, 8);
  assert.equal(listGestures().length, 8);
  assert.equal(listInvites().length, 3);
  assert.equal(listPackages().length, 4);

  assert.deepEqual(listStatuses()[0], { code: "working", label: "开工" });
  assert.deepEqual(listInvites()[0], { code: "focus_25", label: "一起专注 25" });
  assert.deepEqual(listPackages()[0], { code: "companion_25", label: "25 分钟陪伴" });

  assert.equal(labelOf("status", "goodnight"), "晚安");
  assert.equal(labelOf("gesture", "tea"), "递茶");
  assert.equal(labelOf("invite", "visit"), "来串门");
  assert.equal(labelOf("package", "postcard"), "明信片资产 ID");
});

test("catalog_view: 未知 kind/code 抛 SocialError，不接受自由文本", () => {
  assert.throws(() => labelOf("bogus", "working"), SocialError);
  assert.throws(() => labelOf("status", "bogus"), SocialError);
  assert.throws(() => labelOf("status", "随便一句话"), SocialError);
  assert.throws(() => labelOf("gesture", "focus"), SocialError);
});