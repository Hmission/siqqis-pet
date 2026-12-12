"use strict";

const { SocialError } = require("../../errors");

const MANUAL_CODE_PREFIX = "SIQQIS3.";

function encodePayload(payload) {
  return MANUAL_CODE_PREFIX + Buffer.from(JSON.stringify(payload), "utf8").toString("base64url");
}

function decodeCode(code) {
  if (typeof code !== "string" || !code.startsWith(MANUAL_CODE_PREFIX)) {
    throw new SocialError("manual_code_invalid", `手动码必须以 ${MANUAL_CODE_PREFIX} 开头`, 400);
  }
  const body = code.slice(MANUAL_CODE_PREFIX.length);
  let json;
  try {
    json = Buffer.from(body, "base64url").toString("utf8");
  } catch (err) {
    throw new SocialError("manual_code_invalid", "手动码负载无法解码", 400);
  }
  let payload;
  try {
    payload = JSON.parse(json);
  } catch (err) {
    throw new SocialError("manual_code_invalid", "手动码负载不是合法 JSON", 400);
  }
  if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
    throw new SocialError("manual_code_invalid", "手动码负载格式不正确", 400);
  }
  if (typeof payload.channel !== "string" || !payload.channel.trim()) {
    throw new SocialError("manual_code_invalid", "手动码负载缺少频道", 400);
  }
  if (payload.event === undefined || payload.event === null) {
    throw new SocialError("manual_code_invalid", "手动码负载缺少事件", 400);
  }
  return payload;
}

class ManualTransport {
  constructor(options = {}) {
    this.id = "manual";
    this._handler = typeof options.onMessage === "function" ? options.onMessage : null;
    this._subs = new Set();
    this._closed = false;
  }

  async publish(channel, event) {
    this._assertOpen();
    if (typeof channel !== "string" || !channel.trim()) {
      throw new SocialError("transport_invalid_channel", "频道必须是非空字符串", 400);
    }
    if (event === undefined || event === null) {
      throw new SocialError("manual_event_missing", "发布事件不能为空", 400);
    }
    return encodePayload({ channel, event });
  }

  subscribe(channels, handler) {
    this._assertOpen();
    if (!Array.isArray(channels) || channels.length === 0 || channels.some((c) => typeof c !== "string" || !c.trim())) {
      throw new SocialError("transport_invalid_channel", "订阅频道必须是非空字符串数组", 400);
    }
    if (typeof handler !== "function") {
      throw new SocialError("manual_handler_missing", "订阅缺少 handler 函数", 400);
    }
    const allowed = new Set(channels);
    const sub = {
      channels: Object.freeze([...channels]),
      closed: false,
      accept: (code) => {
        if (sub.closed) {
          throw new SocialError("manual_subscription_closed", "订阅已关闭", 409);
        }
        const payload = decodeCode(code);
        if (!allowed.has(payload.channel)) {
          throw new SocialError("manual_channel_mismatch", `频道不在订阅列表（channel: ${payload.channel}）`, 403);
        }
        handler(payload.channel, payload.event);
        if (this._handler) this._handler(payload.channel, payload.event);
        return true;
      },
      close: () => {
        sub.closed = true;
        this._subs.delete(sub);
      },
    };
    this._subs.add(sub);
    return sub;
  }

  async health() {
    return {
      id: this.id,
      status: this._closed ? "closed" : "ok",
      mode: "manual",
      subscriptions: this._subs.size,
    };
  }

  async close() {
    for (const sub of [...this._subs]) sub.close();
    this._closed = true;
  }

  _assertOpen() {
    if (this._closed) {
      throw new SocialError("transport_closed", "传输适配器已关闭", 409);
    }
  }
}

function encodeManual(channel, event) {
  return encodePayload({ channel, event });
}

module.exports = {
  ManualTransport,
  MANUAL_CODE_PREFIX,
  encodeManual,
  decodeManual: decodeCode,
};