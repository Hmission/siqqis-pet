"use strict";

const crypto = require("node:crypto");
const { SocialError } = require("../errors");
const { validatePulse } = require("../contracts/pulse");
const { buildResonanceChannel, validateTransportAdapter } = require("../contracts/transport");
const { validateStateV2 } = require("../contracts/state_v2");
const { signPulse, verifyPulse } = require("../crypto/pulse");
const { AttentionState } = require("./attention_state");
const { currentBucket } = require("./time_bucket");
const { selectCandidates } = require("./resonance");
const { minePow, verifyPow, DEFAULT_POW_BITS } = require("./pow");
const { createTrace, verifyTrace } = require("./trace_service");
const { TraceStore } = require("./trace_store");
const { createFocus, transitionFocus, verifyFocus } = require("./focus_service");
const { canTransition } = require("../contracts/focus");
const { createHelpPackage, verifyHelpPackage } = require("./help_package_service");
const { CHECKLIST_IDS, POSTCARD_ASSET_IDS } = require("../contracts/catalog");

const HASH_LEN = 16;
const DEFAULT_TAGS = Object.freeze(["siqqis"]);
const MAX_PULSES = 200;

function hashPart(value) {
  return crypto.createHash("sha256").update(String(value), "utf8").digest("hex").slice(0, HASH_LEN);
}

function clonePulse(pulse) {
  return {
    ...pulse,
    tags: Array.isArray(pulse.tags) ? [...pulse.tags] : pulse.tags,
  };
}

function requireString(value, field) {
  if (typeof value !== "string" || !value.trim()) {
    throw new SocialError("runtime_invalid_config", `ResonanceRuntime 缺少 ${field}`, 500);
  }
  return value;
}

class ResonanceRuntime {
  constructor({ state, transport, session, profile, now, onAccepted, powBits = DEFAULT_POW_BITS, publishCooldownMs = 0 } = {}) {
    validateStateV2(state);
    validateTransportAdapter(transport);
    if (!session || typeof session !== "object") {
      throw new SocialError("runtime_session_missing", "ResonanceRuntime 缺少 session", 500);
    }
    if (!profile || typeof profile !== "object") {
      throw new SocialError("runtime_profile_missing", "ResonanceRuntime 缺少 profile", 500);
    }
    this.state = state;
    this.transport = transport;
    this.session = {
      signingPrivateKey: session.signingPrivateKey,
      signingPublicKey: requireString(session.signingPublicKey, "session.signingPublicKey"),
      exchangePublicKey: requireString(session.exchangePublicKey, "session.exchangePublicKey"),
    };
    this.profile = {
      displayName: requireString(profile.displayName, "profile.displayName"),
      avatarPack: requireString(profile.avatarPack, "profile.avatarPack"),
      geoBand: requireString(profile.geoBand, "profile.geoBand"),
      tags: Array.isArray(profile.tags) && profile.tags.length > 0 ? [...profile.tags] : [...DEFAULT_TAGS],
      intent: profile.intent || "companion",
      statusCode: profile.statusCode || "working",
    };
    this.now = typeof now === "function" ? now : Date.now;
    this.onAccepted = typeof onAccepted === "function" ? onAccepted : null;
    this.powBits = powBits;
    this.publishCooldownMs = Number.isFinite(publishCooldownMs) && publishCooldownMs > 0 ? publishCooldownMs : 0;
    this.lastPulsePublishAt = 0;
    this.attention = new AttentionState(state);
    this.pulses = new Map();
    this.pulseTransportKeys = new Map();
    this.ownPulseIds = new Set();
    this.peerConfirmedPeers = new Set();
    this.subscription = null;
    this._started = false;
  }

  channels(bucket = currentBucket(this.now())) {
    const geoHash = hashPart(this.profile.geoBand);
    return this.profile.tags.map((tag) =>
      buildResonanceChannel({
        timeBucket: bucket,
        geoBandHash: geoHash,
        tagHash: hashPart(`${bucket}|${tag}`),
      }),
    );
  }

  async start() {
    if (typeof this.transport.start === "function") {
      await this.transport.start();
    }
    this.subscription = await this.transport.subscribe(this.channels(), (channel, pulse) => {
      this.receive(pulse);
    });
    this._started = true;
    return this.health();
  }

  async stop() {
    this._started = false;
    if (this.subscription && typeof this.subscription.close === "function") {
      this.subscription.close();
    }
    this.subscription = null;
    if (typeof this.transport.close === "function") {
      await this.transport.close();
    }
  }

  async replaceTransport(transport) {
    validateTransportAdapter(transport);
    if (this.subscription && typeof this.subscription.close === "function") {
      this.subscription.close();
    }
    this.subscription = null;
    if (typeof this.transport.close === "function") {
      try {
        await this.transport.close();
      } catch {}
    }
    this.transport = transport;
    if (this._started) {
      if (typeof transport.start === "function") await transport.start();
      this.subscription = await transport.subscribe(this.channels(), (channel, pulse) => {
        this.receive(pulse);
      });
    }
    return this.health();
  }

  async rotate() {
    if (this.subscription && typeof this.subscription.close === "function") {
      this.subscription.close();
    }
    this.subscription = await this.transport.subscribe(this.channels(), (channel, pulse) => {
      this.receive(pulse);
    });
    return this.channels();
  }

  createPulse({ statusCode, gestureCode, inviteCode, tags, intent } = {}) {
    const pulseTags = Array.isArray(tags) && tags.length > 0 ? [...tags] : [...this.profile.tags];
    const timeBucket = currentBucket(this.now());
    const draft = {
      v: 1,
      kind: "siqqis.resonance.pulse.v1",
      pulse_id: crypto.randomUUID(),
      session_key: this.session.exchangePublicKey,
      signing_key: this.session.signingPublicKey,
      display_name: this.profile.displayName,
      avatar_pack: this.profile.avatarPack,
      status_code: statusCode || this.profile.statusCode,
      tags: pulseTags,
      intent: intent || this.profile.intent,
      geo_band: this.profile.geoBand,
      time_bucket: timeBucket,
      nonce: crypto.randomBytes(12).toString("base64url"),
    };
    if (gestureCode !== undefined) draft.gesture_code = gestureCode;
    if (inviteCode !== undefined) draft.invite_code = inviteCode;
    const mined = minePow(draft, { bits: this.powBits });
    const signed = signPulse(mined, this.session.signingPrivateKey);
    this.ownPulseIds.add(signed.pulse_id);
    return signed;
  }

  async _publishChannels(event, channels) {
    return typeof this.transport.publishMany === "function"
      ? await Promise.allSettled([this.transport.publishMany(channels, event)])
      : await Promise.allSettled(channels.map((channel) => this.transport.publish(channel, event)));
  }

  async publish(options = {}) {
    if (this.publishCooldownMs > 0 && this.now() - this.lastPulsePublishAt < this.publishCooldownMs) {
      const waitMs = this.publishCooldownMs - (this.now() - this.lastPulsePublishAt);
      throw new SocialError("publish_rate_limited", `同一节点 ${Math.ceil(waitMs / 1000)} 秒内只能广播一次`, 429);
    }
    const signed = this.createPulse(options);
    const channels = this.channels(signed.time_bucket);
    // 支持 publishMany 的适配器（Nostr）把一次脉冲发成“一个多标签事件”，
    // 避免 N 个事件抢同一个可寻址槽位；不支持的适配器回退成逐频道发布。
    const published = await this._publishChannels(signed, channels);
    if (published.every((item) => item.status === "rejected")) {
      throw new SocialError("runtime_publish_failed", "共振脉冲未被任何通道接受", 502);
    }
    this.lastPulsePublishAt = this.now();
    return { pulse: signed, channels, published };
  }

  async publishFocus({ pulseId, durationMinutes = 25 } = {}) {
    const target = this.pulses.get(pulseId);
    if (!target) {
      throw new SocialError("pulse_not_found", "只能对当前可见的共振发起专注", 404);
    }
    let focus = createFocus({
      focusId: crypto.randomUUID(),
      fromPet: `ed25519:${this.session.signingPublicKey}`,
      toPet: `ed25519:${target.signing_key}`,
      durationMinutes,
      startAt: new Date(this.now()).toISOString(),
      privateKey: this.session.signingPrivateKey,
    });
    focus = transitionFocus(focus, "running", this.session.signingPrivateKey);
    const channels = this.channels(currentBucket(this.now()));
    const published = await this._publishChannels(focus, channels);
    if (published.every((item) => item.status === "rejected")) {
      throw new SocialError("focus_publish_failed", "专注邀请未被任何通道接受", 502);
    }
    this._storeFocus(focus, target.display_name);
    if (this.onAccepted) {
      try {
        this.onAccepted(focus, this.state);
      } catch (err) {
        this._removeFocusArtifacts(focus.focus_id);
        throw new SocialError("focus_persist_failed", "专注状态落盘失败", 500);
      }
    }
    return { focus, channels, published };
  }

  receiveFocus(focus, meta = {}) {
    const transportPubkey =
      typeof meta.transportPubkey === "string" && meta.transportPubkey ? meta.transportPubkey : focus.from_pet;
    if (this.state.blocked_sessions.includes(transportPubkey)) {
      return { accepted: false, reason: "blocked" };
    }
    try {
      verifyFocus(focus, focus.from_pet);
    } catch (err) {
      return { accepted: false, reason: "invalid_focus" };
    }
    if (focus.to_pet !== `ed25519:${this.session.signingPublicKey}`) {
      return { accepted: false, reason: "not_for_me" };
    }
    const peer = [...this.pulses.values()].find((pulse) => `ed25519:${pulse.signing_key}` === focus.from_pet);
    const existing = this.state.focus.find((item) => item.focus_id === focus.focus_id);
    if (existing) {
      if (existing.state === focus.state) {
        return { accepted: false, reason: "duplicate_focus" };
      }
      if (!canTransition(existing.state, focus.state)) {
        return { accepted: false, reason: "invalid_focus_transition" };
      }
      const previous = { ...existing };
      const next = { ...focus };
      const index = this.state.focus.findIndex((item) => item.focus_id === focus.focus_id);
      this.state.focus[index] = next;
      this._storeFocusReceipt(next, "updated", peer && peer.display_name);
      if (this.onAccepted) {
        try {
          this.onAccepted(next, this.state);
        } catch (err) {
          this.state.focus[index] = previous;
          this._removeFocusArtifacts(focus.focus_id);
          return { accepted: false, reason: "persist_failed" };
        }
      }
      return { accepted: true, reason: null, focus: next, updated: true };
    }
    this._storeFocus(focus, peer && peer.display_name);
    if (this.onAccepted) {
      try {
        this.onAccepted(focus, this.state);
      } catch (err) {
        this._removeFocusArtifacts(focus.focus_id);
        return { accepted: false, reason: "persist_failed" };
      }
    }
    return { accepted: true, reason: null, focus };
  }

  settleFocus() {
    let changed = 0;
    for (const focus of [...this.state.focus]) {
      if (!focus || focus.state !== "running") continue;
      const start = Date.parse(focus.start_at);
      if (!Number.isFinite(start)) continue;
      const end = start + Number(focus.duration_minutes) * 60 * 1000 + Number(focus.grace_seconds || 0) * 1000;
      if (this.now() < end) continue;
      try {
        const completed = transitionFocus(focus, "completed", this.session.signingPrivateKey);
        const index = this.state.focus.findIndex((item) => item.focus_id === focus.focus_id);
        if (index < 0) continue;
        this.state.focus[index] = completed;
        this._storeFocusReceipt(completed, "completed");
        changed += 1;
      } catch {
        // 无法签名的条目保持原状，由 /state 暴露真实状态，不伪造完成
      }
    }
    if (changed > 0 && this._persist() === false) {
      return { changed: 0, persist_failed: true };
    }
    return { changed, persist_failed: false };
  }

  async cancelFocus(focusId) {
    const index = this.state.focus.findIndex((item) => item.focus_id === focusId);
    if (index < 0) throw new SocialError("focus_not_found", "专注不存在", 404);
    const current = this.state.focus[index];
    if (current.state !== "running" && current.state !== "invited") {
      throw new SocialError("focus_not_cancellable", `专注已经结束（${current.state}）`, 409);
    }
    const cancelled = transitionFocus(current, "cancelled", this.session.signingPrivateKey);
    this.state.focus[index] = cancelled;
    this._storeFocusReceipt(cancelled, "cancelled");
    const channels = this.channels(currentBucket(this.now()));
    let published = [];
    try {
      published = await this._publishChannels(cancelled, channels);
    } catch {}
    if (this._persist() === false) {
      this.state.focus[index] = current;
      this._removeFocusArtifacts(focusId);
      throw new SocialError("focus_persist_failed", "专注取消落盘失败", 500);
    }
    return { focus: cancelled, channels, published };
  }

  _storeFocusReceipt(focus, action, peerName) {
    const payload = {
      focus_id: focus.focus_id,
      duration_minutes: focus.duration_minutes,
      action,
    };
    if (peerName) payload.peer_name = peerName;
    const trace = createTrace({
      objectType: "receipt",
      fromPet: `ed25519:${this.session.signingPublicKey}`,
      toPet: focus.to_pet,
      payload,
      privateKey: this.session.signingPrivateKey,
      now: this.now(),
    });
    new TraceStore(this.state).add(trace);
    return trace;
  }

  _storeFocus(focus, peerName) {
    this.state.focus.unshift({ ...focus });
    if (this.state.focus.length > 20) this.state.focus.pop();
    const payload = { focus_id: focus.focus_id, duration_minutes: focus.duration_minutes };
    if (peerName) payload.peer_name = peerName;
    const trace = createTrace({
      objectType: "focus",
      fromPet: `ed25519:${this.session.signingPublicKey}`,
      toPet: focus.to_pet,
      payload,
      privateKey: this.session.signingPrivateKey,
      now: this.now(),
    });
    new TraceStore(this.state).add(trace);
  }

  _removeFocusArtifacts(focusId) {
    this.state.focus = this.state.focus.filter((item) => item.focus_id !== focusId);
    this.state.traces = this.state.traces.filter(
      (trace) => !(trace.payload && trace.payload.focus_id === focusId),
    );
  }

  _codeFor(sessionKey) {
    const keys = [sessionKey, this.session.exchangePublicKey].sort();
    const digest = crypto.createHash("sha256").update(keys.join("|"), "utf8").digest("hex");
    const value = Number.parseInt(digest.slice(0, 8), 16) % 1_000_000;
    return String(value).padStart(6, "0");
  }

  safetyCode(pulseId) {
    const pulse = this.pulses.get(pulseId);
    if (!pulse) {
      throw new SocialError("pulse_not_found", "只能对当前可见的共振取安全码", 404);
    }
    return this._codeFor(pulse.session_key);
  }

  confirmationStatus(pulseId) {
    const pulse = this.pulses.get(pulseId);
    if (!pulse) {
      throw new SocialError("pulse_not_found", "只能查询当前可见共振的确认状态", 404);
    }
    const selfPet = `ed25519:${this.session.signingPublicKey}`;
    const selfConfirmed = this.state.traces.some(
      (trace) =>
        trace.object_type === "receipt" &&
        trace.payload &&
        trace.payload.action === "code_confirmed" &&
        trace.payload.pulse_id === pulseId &&
        trace.from_pet === selfPet,
    );
    const peerConfirmed = this.peerConfirmedPeers.has(`ed25519:${pulse.signing_key}`);
    return {
      self_confirmed: selfConfirmed,
      peer_confirmed: peerConfirmed,
      mutual: selfConfirmed && peerConfirmed,
    };
  }

  async confirmSafetyCode(pulseId) {
    const pulse = this.pulses.get(pulseId);
    if (!pulse) {
      throw new SocialError("pulse_not_found", "只能对当前可见的共振确认安全码", 404);
    }
    const code = this._codeFor(pulse.session_key);
    const selfPet = `ed25519:${this.session.signingPublicKey}`;
    const existing = this.state.traces.find(
      (trace) =>
        trace.object_type === "receipt" &&
        trace.payload &&
        trace.payload.action === "code_confirmed" &&
        trace.payload.pulse_id === pulseId &&
        trace.from_pet === selfPet,
    );
    if (existing) {
      return { code, receipt: existing, added: false, receipt_sent: false, published: [], status: this.confirmationStatus(pulseId) };
    }
    const receipt = createTrace({
      objectType: "receipt",
      fromPet: selfPet,
      toPet: `ed25519:${pulse.signing_key}`,
      payload: { pulse_id: pulseId, action: "code_confirmed", code },
      privateKey: this.session.signingPrivateKey,
      now: this.now(),
    });
    new TraceStore(this.state).add(receipt);
    if (!this._persist()) {
      this.state.traces = this.state.traces.filter((trace) => trace.trace_id !== receipt.trace_id);
      throw new SocialError("confirmation_persist_failed", "确认回执落盘失败", 500);
    }
    let published = [];
    let receiptSent = false;
    try {
      const channels = this.channels(currentBucket(this.now()));
      published = await this._publishChannels(receipt, channels);
      receiptSent = !published.every((item) => item.status === "rejected");
    } catch {}
    return { code, receipt, added: true, receipt_sent: receiptSent, published, status: this.confirmationStatus(pulseId) };
  }

  _verifyPeerConfirmation(trace) {
    if (!trace.payload || trace.payload.action !== "code_confirmed") return { matched: true, verified: false };
    const peerPulse = [...this.pulses.values()].find((pulse) => `ed25519:${pulse.signing_key}` === trace.from_pet);
    if (!peerPulse) return { matched: true, verified: false };
    const expected = this._codeFor(peerPulse.session_key);
    if (trace.payload.code !== expected) return { matched: false, verified: false };
    return { matched: true, verified: true };
  }

  async publishHelpPackage({ pulseId, packageType, checklistId, assetId } = {}) {
    const target = this.pulses.get(pulseId);
    if (!target) {
      throw new SocialError("pulse_not_found", "只能向当前可见的共振送帮助包", 404);
    }
    return this._sendHelpPackageTo({
      toPet: `ed25519:${target.signing_key}`,
      packageType,
      peerName: target.display_name,
      checklistId,
      assetId,
    });
  }

  async _sendHelpPackageTo({ toPet, packageType, peerName, checklistId, assetId }) {
    const payload =
      packageType === "checklist"
        ? { checklist_id: checklistId || CHECKLIST_IDS[0] }
        : packageType === "postcard"
          ? { asset_id: assetId || POSTCARD_ASSET_IDS[0] }
          : {};
    const pkg = createHelpPackage({
      packageId: crypto.randomUUID(),
      packageType,
      payload,
      fromPet: `ed25519:${this.session.signingPublicKey}`,
      toPet,
      privateKey: this.session.signingPrivateKey,
    });
    const channels = this.channels(currentBucket(this.now()));
    const published = await this._publishChannels(pkg, channels);
    if (published.every((item) => item.status === "rejected")) {
      throw new SocialError("help_publish_failed", "帮助包未被任何通道接受", 502);
    }
    this._storeHelpTrace(pkg, peerName);
    if (!this._persist()) {
      this._removeHelpTrace(pkg.package_id);
      throw new SocialError("help_persist_failed", "帮助包落盘失败", 500);
    }
    return { package: pkg, channels, published };
  }

  receiveHelpPackage(pkg, meta = {}) {
    const transportPubkey =
      typeof meta.transportPubkey === "string" && meta.transportPubkey ? meta.transportPubkey : pkg.from_pet;
    if (this.state.blocked_sessions.includes(transportPubkey)) {
      return { accepted: false, reason: "blocked" };
    }
    try {
      verifyHelpPackage(pkg, pkg.from_pet);
    } catch (err) {
      return { accepted: false, reason: "invalid_help_package" };
    }
    if (pkg.to_pet !== `ed25519:${this.session.signingPublicKey}`) {
      return { accepted: false, reason: "not_for_me" };
    }
    if (
      this.state.help_pending.some((item) => item.package_id === pkg.package_id) ||
      this.state.traces.some((trace) => trace.payload && trace.payload.package_id === pkg.package_id)
    ) {
      return { accepted: false, reason: "duplicate_help_package" };
    }
    const peer = [...this.pulses.values()].find((pulse) => `ed25519:${pulse.signing_key}` === pkg.from_pet);
    const pending = {
      ...pkg,
      peer_name: peer && peer.display_name,
      received_at: new Date(this.now()).toISOString(),
      transport_pubkey: transportPubkey,
    };
    this.state.help_pending.unshift(pending);
    if (this.state.help_pending.length > 20) this.state.help_pending.pop();
    if (!this._persist()) {
      this.state.help_pending = this.state.help_pending.filter((item) => item.package_id !== pkg.package_id);
      return { accepted: false, reason: "persist_failed" };
    }
    return { accepted: true, reason: null, package: pkg, pending: true };
  }

  listHelpPending() {
    return this.state.help_pending.map((item) => ({ ...item }));
  }

  async acceptHelpPackage(packageId) {
    const index = this.state.help_pending.findIndex((item) => item.package_id === packageId);
    if (index < 0) throw new SocialError("help_pending_not_found", "待收帮助不存在", 404);
    const pending = this.state.help_pending[index];
    const trace = this._storeHelpTrace(pending, pending.peer_name);
    this.state.help_pending.splice(index, 1);
    if (!this._persist()) {
      this._removeHelpTrace(packageId);
      this.state.help_pending.splice(index, 0, pending);
      throw new SocialError("help_persist_failed", "帮助包收下落盘失败", 500);
    }
    let receipt = null;
    let receiptSent = false;
    try {
      const sent = await this._sendReceipt({
        toPet: pending.from_pet,
        packageId: pending.package_id,
        action: "accepted",
        packageType: pending.package_type,
      });
      receipt = sent.receipt;
      receiptSent = true;
    } catch {}
    return { trace, receipt, receipt_sent: receiptSent };
  }

  receiveTrace(trace, meta = {}) {
    const transportPubkey =
      typeof meta.transportPubkey === "string" && meta.transportPubkey ? meta.transportPubkey : trace.from_pet;
    if (this.state.blocked_sessions.includes(transportPubkey)) {
      return { accepted: false, reason: "blocked" };
    }
    try {
      verifyTrace(trace, trace.from_pet);
    } catch (err) {
      return { accepted: false, reason: "invalid_trace" };
    }
    if (trace.to_pet !== `ed25519:${this.session.signingPublicKey}`) {
      return { accepted: false, reason: "not_for_me" };
    }
    if (this.state.traces.some((item) => item.trace_id === trace.trace_id)) {
      return { accepted: false, reason: "duplicate_trace" };
    }
    const confirmation = this._verifyPeerConfirmation(trace);
    if (!confirmation.matched) {
      return { accepted: false, reason: "confirmation_code_mismatch" };
    }
    new TraceStore(this.state).add(trace);
    if (!this._persist()) {
      this.state.traces = this.state.traces.filter((item) => item.trace_id !== trace.trace_id);
      return { accepted: false, reason: "persist_failed" };
    }
    if (trace.payload && trace.payload.action === "code_confirmed") {
      this.peerConfirmedPeers.add(trace.from_pet);
    }
    return { accepted: true, reason: null, trace };
  }

  async _sendReceipt({ toPet, packageId, action, packageType }) {
    const receipt = createTrace({
      objectType: "receipt",
      fromPet: `ed25519:${this.session.signingPublicKey}`,
      toPet,
      payload: {
        package_id: packageId,
        action,
        package_type: packageType,
        peer_name: this.profile.displayName,
      },
      privateKey: this.session.signingPrivateKey,
      now: this.now(),
    });
    const channels = this.channels(currentBucket(this.now()));
    const published = await this._publishChannels(receipt, channels);
    if (published.every((item) => item.status === "rejected")) {
      throw new SocialError("receipt_publish_failed", "回执未被任何通道接受", 502);
    }
    return { receipt, published };
  }

  ignoreHelpPackage(packageId) {
    const index = this.state.help_pending.findIndex((item) => item.package_id === packageId);
    if (index < 0) throw new SocialError("help_pending_not_found", "待收帮助不存在", 404);
    const [pending] = this.state.help_pending.splice(index, 1);
    if (!this._persist()) {
      this.state.help_pending.splice(index, 0, pending);
      throw new SocialError("help_persist_failed", "帮助包忽略落盘失败", 500);
    }
    return true;
  }

  async returnHelpPackage(packageId, { assetId } = {}) {
    const index = this.state.help_pending.findIndex((item) => item.package_id === packageId);
    if (index < 0) throw new SocialError("help_pending_not_found", "待收帮助不存在", 404);
    const pending = this.state.help_pending[index];
    this.state.help_pending.splice(index, 1);
    try {
      const result = await this._sendHelpPackageTo({
        toPet: pending.from_pet,
        packageType: "postcard",
        peerName: pending.peer_name,
        assetId,
      });
      return result;
    } catch (err) {
      this.state.help_pending.splice(index, 0, pending);
      throw err;
    }
  }

  _persist() {
    if (!this.onAccepted) return true;
    try {
      this.onAccepted(null, this.state);
      return true;
    } catch {
      return false;
    }
  }

  _storeHelpTrace(pkg, peerName) {
    const payload = {
      package_id: pkg.package_id,
      package_type: pkg.package_type,
      ...pkg.payload,
    };
    if (peerName) payload.peer_name = peerName;
    const trace = createTrace({
      objectType: "help_package",
      fromPet: `ed25519:${this.session.signingPublicKey}`,
      toPet: pkg.to_pet,
      payload,
      privateKey: this.session.signingPrivateKey,
      now: this.now(),
    });
    new TraceStore(this.state).add(trace);
    return trace;
  }

  _removeHelpTrace(packageId) {
    this.state.traces = this.state.traces.filter(
      (trace) => !(trace.payload && trace.payload.package_id === packageId),
    );
  }

  receive(pulse, meta = {}) {
    if (pulse && pulse.kind === "siqqis.focus.v1") {
      return this.receiveFocus(pulse, meta);
    }
    if (pulse && pulse.kind === "siqqis.help_package.v1") {
      return this.receiveHelpPackage(pulse, meta);
    }
    if (pulse && pulse.kind === "siqqis.trace.v1") {
      return this.receiveTrace(pulse, meta);
    }
    try {
      validatePulse(pulse);
    } catch (err) {
      return { accepted: false, reason: "invalid_pulse" };
    }
    if (pulse.session_key === this.session.exchangePublicKey) {
      return { accepted: false, reason: "self" };
    }
    const transportPubkey =
      typeof meta.transportPubkey === "string" && meta.transportPubkey ? meta.transportPubkey : pulse.session_key;
    if (this.state.blocked_pulses.includes(pulse.pulse_id) || this.state.blocked_sessions.includes(transportPubkey)) {
      return { accepted: false, reason: "blocked" };
    }
    try {
      verifyPow(pulse, { bits: this.powBits });
    } catch (err) {
      return { accepted: false, reason: "invalid_pow" };
    }
    try {
      verifyPulse(pulse, pulse.signing_key);
    } catch (err) {
      return { accepted: false, reason: "invalid_signature" };
    }
    const previousLedger = this.attention.snapshot();
    const admitted = this.attention.admit(pulse.pulse_id, this.now());
    if (!admitted.allowed) {
      return { accepted: false, reason: admitted.reason };
    }
    this.pulses.set(pulse.pulse_id, clonePulse(pulse));
    this.pulseTransportKeys.set(pulse.pulse_id, transportPubkey);
    while (this.pulses.size > MAX_PULSES) {
      const oldest = this.pulses.keys().next().value;
      this.pulses.delete(oldest);
      this.pulseTransportKeys.delete(oldest);
    }
    if (this.onAccepted) {
      try {
        this.onAccepted(clonePulse(pulse), this.state);
      } catch (err) {
        this.pulses.delete(pulse.pulse_id);
        this.pulseTransportKeys.delete(pulse.pulse_id);
        this.state.attention_ledger = previousLedger;
        this.attention = new AttentionState(this.state);
        return { accepted: false, reason: "persist_failed" };
      }
    }
    return { accepted: true, reason: null, pulse: clonePulse(pulse) };
  }

  forget(pulseId) {
    this.pulses.delete(pulseId);
    this.pulseTransportKeys.delete(pulseId);
  }

  recordInterest(pulseId) {
    const pulse = this.pulses.get(pulseId);
    if (!pulse) {
      throw new SocialError("pulse_not_found", "只能回应当前可见的共振", 404);
    }
    const existing = this.state.traces.find(
      (trace) => trace.object_type === "receipt" && trace.payload && trace.payload.pulse_id === pulseId,
    );
    if (existing) return { trace: existing, added: false };
    const trace = createTrace({
      objectType: "receipt",
      fromPet: `ed25519:${this.session.signingPublicKey}`,
      toPet: `ed25519:${pulse.signing_key}`,
      payload: { pulse_id: pulseId, peer_name: pulse.display_name },
      privateKey: this.session.signingPrivateKey,
      now: this.now(),
    });
    const store = new TraceStore(this.state);
    return { trace, added: store.add(trace) };
  }

  listTraces() {
    return new TraceStore(this.state).list();
  }

  removeTrace(traceId) {
    return new TraceStore(this.state).remove(traceId);
  }

  clearTraces() {
    return new TraceStore(this.state).clear();
  }

  candidates({ limit = 3 } = {}) {
    const self = {
      session_key: this.session.exchangePublicKey,
      tags: this.profile.tags,
      geo_band: this.profile.geoBand,
      time_bucket: currentBucket(this.now()),
      intent: this.profile.intent,
    };
    return selectCandidates({
      self,
      pulses: [...this.pulses.values()],
      sessionKey: this.session.exchangePublicKey,
      limit,
    });
  }

  async health() {
    return this.transport.health();
  }

  getState() {
    return this.state;
  }
}

module.exports = {
  ResonanceRuntime,
  hashPart,
};