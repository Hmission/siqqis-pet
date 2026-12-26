"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const { defaultStateV2 } = require("../contracts/state_v2");
const { verifyPulse } = require("../crypto/pulse");
const { verifyPow } = require("../v1/pow");
const { ResonanceRuntime } = require("../v1/resonance_runtime");
const { encodeManual, decodeManual } = require("../v1/transport/manual");

const NOW = Date.parse("2026-12-11T10:35:00Z");

function makeSession() {
  const sign = crypto.generateKeyPairSync("ed25519");
  const exchange = crypto.generateKeyPairSync("x25519");
  return {
    signingPrivateKey: sign.privateKey,
    signingPublicKey: sign.publicKey.export({ type: "spki", format: "der" }).toString("base64url"),
    exchangePublicKey: exchange.publicKey.export({ type: "spki", format: "der" }).toString("base64url"),
  };
}

function makeProfile(tags = ["siqqis_core", "deskpet"]) {
  return {
    displayName: "小银",
    avatarPack: "ai-20261208-arm-skel",
    geoBand: "wx4g0",
    tags,
    intent: "companion",
    statusCode: "working",
  };
}

class FakeTransport {
  constructor({ rejectAll = false } = {}) {
    this.id = "manual";
    this.rejectAll = rejectAll;
    this.published = [];
    this.subscriptions = [];
    this.closed = false;
  }

  async publish(channel, pulse) {
    if (this.rejectAll) throw new Error("relay down");
    this.published.push({ channel, pulse });
    return { channel };
  }

  async subscribe(channels, handler) {
    const sub = {
      channels,
      handler,
      closed: false,
      close: () => {
        sub.closed = true;
      },
    };
    this.subscriptions.push(sub);
    return sub;
  }

  async health() {
    return { id: this.id, status: this.closed ? "closed" : "ok" };
  }

  async close() {
    this.closed = true;
  }
}

function makeRuntime({ session = makeSession(), profile = makeProfile(), transport = new FakeTransport(), state = defaultStateV2(), onAccepted } = {}) {
  return {
    runtime: new ResonanceRuntime({ state, transport, session, profile, now: () => NOW, onAccepted, powBits: 4 }),
    session,
    profile,
    transport,
    state,
  };
}

test("ResonanceRuntime: start 订阅多个标签频道，publish 生成可验签 PulseV1", async () => {
  const { runtime, session, transport } = makeRuntime();
  const health = await runtime.start();
  assert.equal(health.status, "ok");
  assert.equal(transport.subscriptions.length, 1);
  assert.equal(transport.subscriptions[0].channels.length, 2);

  const result = await runtime.publish({ statusCode: "focus", gestureCode: "tea", inviteCode: "focus_25" });
  assert.equal(result.channels.length, 2);
  assert.equal(transport.published.length, 2);
  const pulse = transport.published[0].pulse;

  assert.equal(pulse.session_key, session.exchangePublicKey);
  assert.equal(pulse.signing_key, session.signingPublicKey);
  assert.equal(pulse.status_code, "focus");
  assert.equal(pulse.gesture_code, "tea");
  assert.equal(pulse.invite_code, "focus_25");
  assert.equal(pulse.time_bucket, "2026-12-11T10:30");
  assert.equal(verifyPulse(pulse, session.signingPublicKey), true);
  assert.equal(verifyPow(pulse, { bits: 4 }), true);
});

class FakeMultiTransport extends FakeTransport {
  constructor(options = {}) {
    super(options);
    this.manyCalls = [];
  }

  async publishMany(channels, pulse) {
    if (this.rejectAll) throw new Error("relay down");
    this.manyCalls.push({ channels, pulse });
    return { channels };
  }
}

test("ResonanceRuntime: 适配器支持 publishMany 时一次脉冲只发布一次", async () => {
  const transport = new FakeMultiTransport();
  const { runtime } = makeRuntime({ transport });
  await runtime.start();
  const result = await runtime.publish({ statusCode: "focus" });

  assert.equal(result.channels.length, 2);
  assert.equal(transport.manyCalls.length, 1);
  assert.equal(transport.manyCalls[0].channels.length, 2);
  assert.equal(transport.published.length, 0);
  assert.equal(result.published.length, 1);
  assert.equal(result.published[0].status, "fulfilled");

  const failing = new FakeMultiTransport({ rejectAll: true });
  const { runtime: badRuntime } = makeRuntime({ transport: failing });
  await assert.rejects(() => badRuntime.publish({ statusCode: "working" }), /未被任何通道接受/);
});

test("ResonanceRuntime: 自脉冲拒绝，对端脉冲验签后进候选与预算账本", async () => {
  const self = makeRuntime();
  await self.runtime.start();
  const selfPublished = await self.runtime.publish({ statusCode: "working" });
  assert.deepEqual(self.runtime.receive(selfPublished.pulse), { accepted: false, reason: "self" });

  const peer = makeRuntime({ profile: makeProfile(["siqqis_core", "game"]) });
  const peerPublished = await peer.runtime.publish({ statusCode: "focus" });
  const result = self.runtime.receive(peerPublished.pulse);
  assert.equal(result.accepted, true);
  assert.equal(self.state.attention_ledger.seen[peerPublished.pulse.pulse_id], 1);

  const candidates = self.runtime.candidates();
  assert.equal(candidates.length, 1);
  assert.equal(candidates[0].pulse.pulse_id, peerPublished.pulse.pulse_id);
  assert.equal(candidates[0].score, 8);
  assert.deepEqual(candidates[0].reasons, ["shared_tags", "same_geo", "same_bucket", "intent_match"]);
});

test("ResonanceRuntime: 篡改/缺 signing_key/同桶第二条被拒绝", async () => {
  const self = makeRuntime();
  const peer = makeRuntime({ profile: makeProfile(["siqqis_core", "game"]) });
  const first = await peer.runtime.publish({ statusCode: "focus" });
  const second = await peer.runtime.publish({ statusCode: "break" });

  const tampered = { ...first.pulse, status_code: "break" };
  assert.deepEqual(self.runtime.receive(tampered), { accepted: false, reason: "invalid_pow" });
  const badSig = { ...first.pulse, sig: "tampered" };
  assert.deepEqual(self.runtime.receive(badSig), { accepted: false, reason: "invalid_signature" });

  const { signing_key, ...missingKey } = first.pulse;
  assert.deepEqual(self.runtime.receive(missingKey), { accepted: false, reason: "invalid_pulse" });

  assert.equal(self.runtime.receive(first.pulse).accepted, true);
  assert.deepEqual(self.runtime.receive(first.pulse), { accepted: false, reason: "duplicate_pulse" });
  assert.deepEqual(self.runtime.receive(second.pulse), { accepted: false, reason: "bucket_full" });
});

test("ResonanceRuntime: blocked 持久字段拒绝 + onAccepted 回调", async () => {
  let acceptedCount = 0;
  const self = makeRuntime({ onAccepted: () => { acceptedCount += 1; } });
  const peer = makeRuntime({ profile: makeProfile(["siqqis_core", "game"]) });
  const first = await peer.runtime.publish({ statusCode: "focus" });
  const second = await peer.runtime.publish({ statusCode: "break" });

  assert.equal(self.runtime.receive(first.pulse).accepted, true);
  assert.equal(acceptedCount, 1);
  self.state.blocked_pulses.push(second.pulse.pulse_id);
  assert.deepEqual(self.runtime.receive(second.pulse), { accepted: false, reason: "blocked" });
  assert.equal(acceptedCount, 1);
});

test("ResonanceRuntime: persist 失败回滚预算与脉冲；transportPubkey 可用于封禁", async () => {
  const self = makeRuntime({
    onAccepted: () => {
      throw new Error("disk full");
    },
  });
  const peer = makeRuntime({ profile: makeProfile(["siqqis_core", "game"]) });
  const first = await peer.runtime.publish({ statusCode: "focus" });
  const result = self.runtime.receive(first.pulse);
  assert.deepEqual(result, { accepted: false, reason: "persist_failed" });
  assert.equal(self.state.attention_ledger.seen[first.pulse.pulse_id], undefined);
  assert.equal(self.runtime.pulses.has(first.pulse.pulse_id), false);

  const blocked = makeRuntime();
  blocked.state.blocked_sessions.push("nostr-pubkey-1");
  const second = await peer.runtime.publish({ statusCode: "break" });
  assert.deepEqual(blocked.runtime.receive(second.pulse, { transportPubkey: "nostr-pubkey-1" }), {
    accepted: false,
    reason: "blocked",
  });
});

test("ResonanceRuntime: 手动码可跨运行时收下并进候选", () => {
  const a = makeRuntime();
  const b = makeRuntime({ profile: makeProfile(["siqqis_core", "game"]) });
  const pulse = a.runtime.createPulse({ statusCode: "focus", gestureCode: "tea" });
  const code = encodeManual(a.runtime.channels(pulse.time_bucket)[0], pulse);
  const payload = decodeManual(code);

  assert.equal(payload.channel, a.runtime.channels(pulse.time_bucket)[0]);
  assert.deepEqual(payload.event, pulse);
  const result = b.runtime.receive(payload.event, { transportPubkey: payload.event.session_key });
  assert.equal(result.accepted, true);
  assert.equal(b.runtime.candidates().length, 1);
});

test("ResonanceRuntime: interest 生成 receipt 痕迹并可删除", async () => {
  const self = makeRuntime();
  const peer = makeRuntime({ profile: makeProfile(["siqqis_core", "game"]) });
  const published = await peer.runtime.publish({ statusCode: "focus" });
  assert.equal(self.runtime.receive(published.pulse).accepted, true);

  const first = self.runtime.recordInterest(published.pulse.pulse_id);
  assert.equal(first.added, true);
  assert.equal(first.trace.object_type, "receipt");
  assert.equal(first.trace.payload.pulse_id, published.pulse.pulse_id);
  assert.equal(self.runtime.listTraces().length, 1);

  const again = self.runtime.recordInterest(published.pulse.pulse_id);
  assert.equal(again.added, false);
  assert.equal(self.runtime.listTraces().length, 1);
  assert.equal(self.runtime.removeTrace(first.trace.trace_id), true);
  assert.equal(self.runtime.listTraces().length, 0);
});

test("ResonanceRuntime: 一起专注可发起、对端验签接收并双方落痕迹", async () => {
  const a = makeRuntime();
  const b = makeRuntime({ profile: makeProfile(["siqqis_core", "game"]) });
  const bPulse = await b.runtime.publish({ statusCode: "focus", inviteCode: "focus_25" });
  assert.equal(a.runtime.receive(bPulse.pulse).accepted, true);

  const result = await a.runtime.publishFocus({ pulseId: bPulse.pulse.pulse_id, durationMinutes: 25 });
  assert.equal(result.focus.state, "running");
  assert.equal(result.focus.duration_minutes, 25);
  assert.equal(result.focus.to_pet, `ed25519:${b.session.signingPublicKey}`);
  assert.equal(a.state.focus.length, 1);
  assert.equal(a.state.traces.some((trace) => trace.object_type === "focus"), true);

  const received = b.runtime.receiveFocus(result.focus, { transportPubkey: "peer" });
  assert.equal(received.accepted, true);
  assert.equal(b.state.focus.length, 1);
  assert.equal(b.state.traces.some((trace) => trace.object_type === "focus"), true);
  assert.deepEqual(b.runtime.receiveFocus(result.focus, { transportPubkey: "peer" }), {
    accepted: false,
    reason: "duplicate_focus",
  });
});

test("ResonanceRuntime: 帮助包可发送、接收、双方落痕迹", async () => {
  const a = makeRuntime();
  const b = makeRuntime({ profile: makeProfile(["siqqis_core", "game"]) });
  const bPulse = await b.runtime.publish({ statusCode: "stuck" });
  assert.equal(a.runtime.receive(bPulse.pulse).accepted, true);

  const sent = await a.runtime.publishHelpPackage({ pulseId: bPulse.pulse.pulse_id, packageType: "checklist" });
  assert.equal(sent.package.kind, "siqqis.help_package.v1");
  assert.equal(sent.package.package_type, "checklist");
  assert.deepEqual(sent.package.payload, { checklist_id: "ship_preflight" });
  assert.equal(a.state.traces.some((trace) => trace.object_type === "help_package"), true);

  const received = b.runtime.receiveHelpPackage(sent.package, { transportPubkey: "peer" });
  assert.equal(received.accepted, true);
  assert.equal(b.state.help_pending.length, 1);
  assert.equal(b.state.traces.some((trace) => trace.object_type === "help_package"), false);
  const accepted = await b.runtime.acceptHelpPackage(sent.package.package_id);
  assert.equal(accepted.trace.object_type, "help_package");
  assert.equal(accepted.receipt_sent, true);
  assert.equal(b.state.help_pending.length, 0);
  assert.equal(b.state.traces.some((item) => item.object_type === "help_package"), true);
  const receiptResult = a.runtime.receiveTrace(accepted.receipt, { transportPubkey: "peer" });
  assert.equal(receiptResult.accepted, true);
  assert.equal(a.state.traces.some((item) => item.object_type === "receipt"), true);
  assert.deepEqual(b.runtime.receiveHelpPackage(sent.package, { transportPubkey: "peer" }), {
    accepted: false,
    reason: "duplicate_help_package",
  });
});

test("ResonanceRuntime: 帮助包可忽略与回礼", async () => {
  const a = makeRuntime();
  const b = makeRuntime({ profile: makeProfile(["siqqis_core", "game"]) });
  const bPulse = await b.runtime.publish({ statusCode: "stuck" });
  assert.equal(a.runtime.receive(bPulse.pulse).accepted, true);
  const sent = await a.runtime.publishHelpPackage({ pulseId: bPulse.pulse.pulse_id, packageType: "checklist" });
  assert.equal(b.runtime.receiveHelpPackage(sent.package, { transportPubkey: "peer" }).accepted, true);
  assert.equal(b.runtime.ignoreHelpPackage(sent.package.package_id), true);
  assert.equal(b.state.help_pending.length, 0);

  const again = await a.runtime.publishHelpPackage({ pulseId: bPulse.pulse.pulse_id, packageType: "checklist" });
  assert.equal(b.runtime.receiveHelpPackage(again.package, { transportPubkey: "peer" }).accepted, true);
  const returned = await b.runtime.returnHelpPackage(again.package.package_id);
  assert.equal(returned.package.package_type, "postcard");
  assert.equal(b.state.help_pending.length, 0);
  assert.equal(a.runtime.receiveHelpPackage(returned.package, { transportPubkey: "peer" }).accepted, true);
  assert.equal(a.state.help_pending.length, 1);
});

test("ResonanceRuntime: 安全码双方从彼此脉冲算出同一 6 位码", async () => {
  const a = makeRuntime();
  const b = makeRuntime({ profile: makeProfile(["siqqis_core", "game"]) });
  const bPulse = await b.runtime.publish({ statusCode: "focus" });
  assert.equal(a.runtime.receive(bPulse.pulse).accepted, true);
  const aPulse = await a.runtime.publish({ statusCode: "working" });
  assert.equal(b.runtime.receive(aPulse.pulse).accepted, true);

  const codeA = a.runtime.safetyCode(bPulse.pulse.pulse_id);
  const codeB = b.runtime.safetyCode(aPulse.pulse.pulse_id);
  assert.match(codeA, /^\d{6}$/);
  assert.equal(codeA, codeB);
});

test("ResonanceRuntime: 全通道拒绝时 publish 抛错；stop 关闭订阅与传输", async () => {
  const transport = new FakeTransport({ rejectAll: true });
  const { runtime } = makeRuntime({ transport });
  await assert.rejects(() => runtime.publish({ statusCode: "working" }), /未被任何通道接受/);

  const okTransport = new FakeTransport();
  const ok = makeRuntime({ transport: okTransport });
  await ok.runtime.start();
  await ok.runtime.stop();
  assert.equal(okTransport.subscriptions[0].closed, true);
  assert.equal(okTransport.closed, true);
});

test("ResonanceRuntime: rotate 重新订阅当前频道的下一批", async () => {
  const { runtime, transport } = makeRuntime();
  await runtime.start();
  const channels = await runtime.rotate();
  assert.equal(channels.length, 2);
  assert.equal(transport.subscriptions.length, 2);
  assert.equal(transport.subscriptions[0].closed, true);
});