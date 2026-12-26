"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const { defaultStateV2 } = require("../contracts/state_v2");
const { ResonanceRuntime } = require("../v1/resonance_runtime");
const { createTrace } = require("../v1/trace_service");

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
    avatarPack: "pack",
    geoBand: "wx4g0",
    tags,
    intent: "companion",
    statusCode: "working",
  };
}

class FakeTransport {
  constructor() {
    this.id = "manual";
    this.published = [];
    this.subscriptions = [];
    this.closed = false;
  }

  async publish(channel, event) {
    this.published.push({ channel, event });
    return { channel };
  }

  async subscribe(channels, handler) {
    const sub = { channels, handler, closed: false, close: () => { sub.closed = true; } };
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

function makeRuntime({ clock = { value: NOW }, transport = new FakeTransport(), session = makeSession(), profile = makeProfile(), publishCooldownMs = 0, onAccepted } = {}) {
  const runtime = new ResonanceRuntime({
    state: defaultStateV2(),
    transport,
    session,
    profile,
    now: () => clock.value,
    onAccepted,
    powBits: 4,
    publishCooldownMs,
  });
  return { runtime, transport, session, profile, clock };
}

test("安全码互认：双方确认后 mutual=true，单方不成立", async () => {
  const a = makeRuntime();
  const b = makeRuntime({ profile: makeProfile(["siqqis_core", "game"]) });
  const bPulse = await b.runtime.publish({ statusCode: "focus" });
  const aPulse = await a.runtime.publish({ statusCode: "working" });
  assert.equal(a.runtime.receive(bPulse.pulse).accepted, true);
  assert.equal(b.runtime.receive(aPulse.pulse).accepted, true);

  const aConfirm = await a.runtime.confirmSafetyCode(bPulse.pulse.pulse_id);
  assert.match(aConfirm.code, /^\d{6}$/);
  assert.equal(aConfirm.status.self_confirmed, true);
  assert.equal(aConfirm.status.mutual, false);
  assert.equal(aConfirm.receipt_sent, true);

  const bConfirm = await b.runtime.confirmSafetyCode(aPulse.pulse.pulse_id);
  assert.equal(bConfirm.status.mutual, false);

  const atB = b.runtime.receiveTrace(aConfirm.receipt, { transportPubkey: "peer" });
  assert.equal(atB.accepted, true);
  const atA = a.runtime.receiveTrace(bConfirm.receipt, { transportPubkey: "peer" });
  assert.equal(atA.accepted, true);

  const aStatus = a.runtime.confirmationStatus(bPulse.pulse.pulse_id);
  const bStatus = b.runtime.confirmationStatus(aPulse.pulse.pulse_id);
  assert.deepEqual(aStatus, { self_confirmed: true, peer_confirmed: true, mutual: true });
  assert.deepEqual(bStatus, { self_confirmed: true, peer_confirmed: true, mutual: true });
});

test("安全码互认：伪造码的确认回执被拒绝", async () => {
  const a = makeRuntime();
  const b = makeRuntime({ profile: makeProfile(["siqqis_core", "game"]) });
  const aPulse = await a.runtime.publish({ statusCode: "working" });
  assert.equal(b.runtime.receive(aPulse.pulse).accepted, true);

  const realCode = b.runtime.safetyCode(aPulse.pulse.pulse_id);
  const forged = createTrace({
    objectType: "receipt",
    fromPet: `ed25519:${a.session.signingPublicKey}`,
    toPet: `ed25519:${b.session.signingPublicKey}`,
    payload: {
      pulse_id: aPulse.pulse.pulse_id,
      action: "code_confirmed",
      code: realCode === "000000" ? "000001" : "000000",
    },
    privateKey: a.session.signingPrivateKey,
    now: NOW,
  });
  const result = b.runtime.receiveTrace(forged, { transportPubkey: "peer" });
  assert.equal(result.accepted, false);
  assert.equal(result.reason, "confirmation_code_mismatch");
  assert.equal(b.runtime.confirmationStatus(aPulse.pulse.pulse_id).peer_confirmed, false);
});

test("专注：到点后 settleFocus 标记完成并留收据", async () => {
  const clock = { value: NOW };
  const a = makeRuntime({ clock });
  const b = makeRuntime({ clock, profile: makeProfile(["siqqis_core", "game"]) });
  const bPulse = await b.runtime.publish({ statusCode: "focus", inviteCode: "focus_25" });
  assert.equal(a.runtime.receive(bPulse.pulse).accepted, true);
  const started = await a.runtime.publishFocus({ pulseId: bPulse.pulse.pulse_id, durationMinutes: 25 });
  clock.value = NOW + 25 * 60 * 1000 + 121 * 1000;
  const settled = a.runtime.settleFocus();
  assert.equal(settled.changed, 1);
  assert.equal(settled.persist_failed, false);
  const focus = a.runtime.state.focus.find((item) => item.focus_id === started.focus.focus_id);
  assert.equal(focus.state, "completed");
  assert.equal(
    a.runtime.state.traces.some(
      (trace) => trace.payload && trace.payload.focus_id === focus.focus_id && trace.payload.action === "completed",
    ),
    true,
  );
});

test("专注：提前取消会发布 cancelled 并更新对端", async () => {
  const a = makeRuntime();
  const b = makeRuntime({ profile: makeProfile(["siqqis_core", "game"]) });
  const bPulse = await b.runtime.publish({ statusCode: "focus", inviteCode: "focus_25" });
  assert.equal(a.runtime.receive(bPulse.pulse).accepted, true);
  const started = await a.runtime.publishFocus({ pulseId: bPulse.pulse.pulse_id, durationMinutes: 25 });
  assert.equal(b.runtime.receiveFocus(started.focus, { transportPubkey: "peer" }).accepted, true);

  const cancelled = await a.runtime.cancelFocus(started.focus.focus_id);
  assert.equal(cancelled.focus.state, "cancelled");
  const atB = b.runtime.receiveFocus(cancelled.focus, { transportPubkey: "peer" });
  assert.equal(atB.accepted, true);
  assert.equal(atB.updated, true);
  const bFocus = b.runtime.state.focus.find((item) => item.focus_id === started.focus.focus_id);
  assert.equal(bFocus.state, "cancelled");
  assert.equal(
    b.runtime.state.traces.some(
      (trace) => trace.payload && trace.payload.focus_id === focusIdOf(bFocus) && trace.payload.action === "cancelled",
    ),
    false,
    "对端的取消收据由本方取消动作生成，接收方只更新状态",
  );
});

function focusIdOf(focus) {
  return focus.focus_id;
}

test("发布节流：配置冷却窗口后第二次广播被拒绝", async () => {
  const { runtime } = makeRuntime({ publishCooldownMs: 60 * 1000 });
  await runtime.publish({ statusCode: "working" });
  await assert.rejects(
    () => runtime.publish({ statusCode: "break" }),
    (err) => err.code === "publish_rate_limited" && err.status === 429,
  );
});

test("传输替换：replaceTransport 关闭旧通道并订阅新通道", async () => {
  const first = new FakeTransport();
  const second = new FakeTransport();
  const { runtime } = makeRuntime({ transport: first });
  await runtime.start();
  assert.equal(first.subscriptions.length, 1);
  await runtime.replaceTransport(second);
  assert.equal(first.closed, true);
  assert.equal(second.subscriptions.length, 1);
  await runtime.publish({ statusCode: "working" });
  assert.equal(second.published.length, 2);
});

test("帮助包正式 ID：缺省取目录首项，非法 ID 被拒绝", async () => {
  const a = makeRuntime();
  const b = makeRuntime({ profile: makeProfile(["siqqis_core", "game"]) });
  const bPulse = await b.runtime.publish({ statusCode: "stuck" });
  assert.equal(a.runtime.receive(bPulse.pulse).accepted, true);

  const checklist = await a.runtime.publishHelpPackage({ pulseId: bPulse.pulse.pulse_id, packageType: "checklist" });
  assert.deepEqual(checklist.package.payload, { checklist_id: "ship_preflight" });

  const chosen = await a.runtime.publishHelpPackage({
    pulseId: bPulse.pulse.pulse_id,
    packageType: "checklist",
    checklistId: "focus_reset",
  });
  assert.deepEqual(chosen.package.payload, { checklist_id: "focus_reset" });

  const postcard = await a.runtime.publishHelpPackage({ pulseId: bPulse.pulse.pulse_id, packageType: "postcard" });
  assert.deepEqual(postcard.package.payload, { asset_id: "postcard_tea" });

  await assert.rejects(
    () =>
      a.runtime.publishHelpPackage({
        pulseId: bPulse.pulse.pulse_id,
        packageType: "checklist",
        checklistId: "default",
      }),
    (err) => err.code === "help_package_payload_unknown_id",
  );
});