"use strict";

const { SocialError } = require("../../errors");
const { stableStringify } = require("../../invite");
const { PULSE_SLOT, publishExpiration } = require("../../contracts/transport");

const PULSE_RELAY_KIND = 30078;
const SECRET_KEY_BYTES = 32;

const OK_CODES = Object.freeze([
  "ok",
  "duplicate",
  "pow",
  "blocked",
  "rate-limited",
  "restricted",
  "invalid",
  "mute",
  "error",
]);

let _mainModulePromise = null;
let _poolModulePromise = null;

function loadNostrMain() {
  if (!_mainModulePromise) {
    _mainModulePromise = import("nostr-tools").catch((err) => {
      _mainModulePromise = null;
      throw new SocialError("nostr_module_load_failed", `nostr-tools 加载失败: ${err.message}`, 500);
    });
  }
  return _mainModulePromise;
}

function loadPoolModule() {
  if (!_poolModulePromise) {
    _poolModulePromise = import("nostr-tools/pool").catch((err) => {
      _poolModulePromise = null;
      throw new SocialError("nostr_pool_load_failed", `nostr-tools/pool 加载失败: ${err.message}`, 500);
    });
  }
  return _poolModulePromise;
}

function normalizeRelays(relays) {
  if (!Array.isArray(relays) || relays.length === 0 || relays.some((r) => typeof r !== "string" || !r.trim())) {
    throw new SocialError("nostr_invalid_relays", "relay 列表必须是非空字符串数组", 400);
  }
  return Object.freeze([...relays]);
}

function normalizeChannels(channels) {
  if (!Array.isArray(channels) || channels.length === 0 || channels.some((c) => typeof c !== "string" || !c.trim())) {
    throw new SocialError("transport_invalid_channel", "频道必须是非空字符串数组", 400);
  }
  return Object.freeze([...channels]);
}

function normalizeSecretKey(secretKey) {
  if (!(secretKey instanceof Uint8Array) || secretKey.length !== SECRET_KEY_BYTES) {
    throw new SocialError("nostr_secret_key_invalid", `传输密钥必须是 ${SECRET_KEY_BYTES} 字节 Uint8Array`, 400);
  }
  return secretKey;
}

function channelOfEvent(event) {
  const tag = Array.isArray(event?.tags) ? event.tags.find((t) => Array.isArray(t) && t[0] === "t") : null;
  return tag ? tag[1] : null;
}

function channelsOfEvent(event) {
  if (!Array.isArray(event?.tags)) return [];
  return event.tags.filter((t) => Array.isArray(t) && t[0] === "t").map((t) => t[1]);
}

// 一条脉冲 = 一个事件：显式 d 槽位（同节点只留最新一条）+ 全部 t 频道 + NIP-40 过期。
// 修复：此前无 d tag，事件落进 d="" 的同一槽位，多标签频道会互相覆盖。
function buildEventTags(channels, timeBucket) {
  const tags = [["d", PULSE_SLOT]];
  for (const channel of channels) tags.push(["t", channel]);
  tags.push(["siqqis", "pulse"]);
  const expiration = publishExpiration(timeBucket);
  if (expiration !== null) tags.push(["expiration", String(expiration)]);
  return tags;
}

function classifyCode(reason) {
  if (typeof reason !== "string" || !reason.trim()) return "ok";
  const head = reason.split(":")[0].trim().toLowerCase();
  return OK_CODES.includes(head) ? head : "error";
}

function summarizePublish(results) {
  const codes = Object.create(null);
  let accepted = 0;
  let rejected = 0;
  for (const item of results) {
    const code = item.status === "fulfilled" ? classifyCode(item.value) : classifyCode(item.reason?.message);
    codes[code] = (codes[code] || 0) + 1;
    // duplicate 表示 relay 已有同一事件 = 本次发布目标达成，不算失败。
    if (item.status === "fulfilled" || code === "duplicate") accepted += 1;
    else rejected += 1;
  }
  return { accepted, rejected, codes };
}

class NostrTransport {
  constructor({ relays, secretKey, pool, now, websocketImplementation } = {}) {
    this.id = "nostr";
    this.relays = normalizeRelays(relays);
    this.secretKey = normalizeSecretKey(secretKey);
    this._injectedPool = pool || null;
    this._pool = this._injectedPool;
    this._websocketImplementation = websocketImplementation || null;
    this._now = typeof now === "function" ? now : () => Math.floor(Date.now() / 1000);
    this._subs = new Set();
    this._closed = false;
    this.rejectedEvents = 0;
    this.lastPublishReport = null;
  }

  async _resolvePool() {
    this._assertOpen();
    if (this._pool) return this._pool;
    const mod = await loadPoolModule();
    this._pool = this._websocketImplementation
      ? new mod.SimplePool({ websocketImplementation: this._websocketImplementation })
      : new mod.SimplePool();
    return this._pool;
  }

  async publishMany(channels, event) {
    const pool = await this._resolvePool();
    const list = normalizeChannels(channels);
    if (event === undefined || event === null || typeof event !== "object") {
      throw new SocialError("nostr_event_invalid", "发布事件必须是对象", 400);
    }
    const nostr = await loadNostrMain();
    const template = {
      kind: PULSE_RELAY_KIND,
      created_at: this._now(),
      tags: buildEventTags(list, event.time_bucket),
      content: stableStringify(event),
    };
    const signed = nostr.finalizeEvent(template, this.secretKey);
    const results = await Promise.allSettled(pool.publish(this.relays, signed));
    const report = summarizePublish(results);
    this.lastPublishReport = { eventId: signed.id, channels: list, ...report };
    if (report.accepted === 0) {
      throw new SocialError(
        "nostr_publish_failed",
        `事件未被任何 relay 接受（0/${this.relays.length}；${JSON.stringify(report.codes)}）`,
        502,
      );
    }
    return signed;
  }

  async publish(channel, event) {
    return this.publishMany([channel], event);
  }

  async subscribe(channels, handler) {
    this._assertOpen();
    if (!Array.isArray(channels) || channels.length === 0 || channels.some((c) => typeof c !== "string" || !c.trim())) {
      throw new SocialError("transport_invalid_channel", "订阅频道必须是非空字符串数组", 400);
    }
    if (typeof handler !== "function") {
      throw new SocialError("nostr_handler_missing", "订阅缺少 handler 函数", 400);
    }
    const pool = await this._resolvePool();
    if (typeof pool.subscribeMany !== "function") {
      throw new SocialError("nostr_pool_unavailable", "pool 未提供 subscribeMany", 503);
    }
    const filter = { kinds: [PULSE_RELAY_KIND], "#t": Object.freeze([...channels]) };
    const sub = pool.subscribeMany(this.relays, filter, {
      onevent: (event) => {
        void this._deliver(event, handler);
      },
    });
    const wrapper = {
      channels: Object.freeze([...channels]),
      closed: false,
      close: () => {
        if (wrapper.closed) return;
        wrapper.closed = true;
        this._subs.delete(wrapper);
        sub.close();
      },
    };
    this._subs.add(wrapper);
    return wrapper;
  }

  async health() {
    const pool = this._pool;
    if (!pool) {
      return { id: this.id, status: "unsupported", reason: "pool 实例尚未建立", last_publish: this.lastPublishReport };
    }
    if (typeof pool.listConnectionStatus !== "function") {
      return {
        id: this.id,
        status: "unsupported",
        reason: "pool 未提供 listConnectionStatus",
        last_publish: this.lastPublishReport,
      };
    }
    const status = pool.listConnectionStatus();
    const relays = [...status.entries()].map(([relay, connected]) => ({ relay, connected: Boolean(connected) }));
    const connectedCount = relays.filter((r) => r.connected).length;
    return {
      id: this.id,
      status: this._closed ? "closed" : connectedCount > 0 ? "ok" : relays.length > 0 ? "degraded" : "unsupported",
      relays,
      connected: connectedCount,
      total: relays.length,
      last_publish: this.lastPublishReport,
    };
  }

  async close() {
    for (const sub of [...this._subs]) sub.close();
    this._closed = true;
    if (this._pool && typeof this._pool.close === "function") {
      this._pool.close(this.relays);
    }
  }

  async _deliver(event, handler) {
    try {
      const nostr = await loadNostrMain();
      if (!nostr.verifyEvent(event)) {
        this.rejectedEvents += 1;
        return false;
      }
    } catch (err) {
      this.rejectedEvents += 1;
      return false;
    }
    let payload;
    try {
      payload = JSON.parse(event.content);
    } catch {
      this.rejectedEvents += 1;
      return false;
    }
    handler(channelOfEvent(event), payload, {
      transportPubkey: event.pubkey,
      channels: channelsOfEvent(event),
    });
    return true;
  }

  _assertOpen() {
    if (this._closed) {
      throw new SocialError("transport_closed", "传输适配器已关闭", 409);
    }
  }
}

module.exports = {
  NostrTransport,
  PULSE_RELAY_KIND,
  buildEventTags,
  channelOfEvent,
  channelsOfEvent,
  summarizePublish,
};