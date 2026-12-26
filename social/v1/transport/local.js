"use strict";

const dgram = require("node:dgram");
const { SocialError } = require("../../errors");

const DEFAULT_GROUP = "239.255.42.99";
const DEFAULT_PORT = 41234;
const MAX_PACKET_BYTES = 1400;

function defaultSocketFactory() {
  return dgram.createSocket({ type: "udp4", reuseAddr: true });
}

class LocalTransport {
  constructor({ group = DEFAULT_GROUP, port = DEFAULT_PORT, socketFactory, now } = {}) {
    if (typeof group !== "string" || !group.trim()) {
      throw new SocialError("local_invalid_group", "组播组地址必须是非空字符串", 400);
    }
    if (!Number.isInteger(port) || port < 1 || port > 65535) {
      throw new SocialError("local_invalid_port", "组播端口必须是 1-65535 的整数", 400);
    }
    this.id = "local";
    this.group = group;
    this.port = port;
    this._socketFactory = typeof socketFactory === "function" ? socketFactory : defaultSocketFactory;
    this._now = typeof now === "function" ? now : () => Date.now();
    this._socket = null;
    this._started = false;
    this._closed = false;
    this._subs = new Set();
    this.rejectedMessages = 0;
  }

  async start() {
    this._assertOpen();
    if (this._started) return;
    this._socket = this._socketFactory();
    await this._call(this._socket, "bind", this.port);
    // dgram 的 addMembership/dropMembership 是同步方法，不接回调；
    // 传回调会被当作 multicastInterface 字符串解析而抛 EINVAL。
    try {
      this._socket.addMembership(this.group);
    } catch (err) {
      try {
        this._socket.close();
      } catch {}
      this._socket = null;
      throw err;
    }
    this._socket.on("message", (buf) => this._onMessage(buf));
    this._started = true;
  }

  async publish(channel, event) {
    this._assertOpen();
    this._assertStarted();
    if (typeof channel !== "string" || !channel.trim()) {
      throw new SocialError("transport_invalid_channel", "频道必须是非空字符串", 400);
    }
    if (event === undefined || event === null || typeof event !== "object") {
      throw new SocialError("local_event_invalid", "发布事件必须是对象", 400);
    }
    const buf = Buffer.from(JSON.stringify({ v: 1, channel, event }), "utf8");
    if (buf.length > MAX_PACKET_BYTES) {
      throw new SocialError("local_packet_too_large", `单包超过 ${MAX_PACKET_BYTES} 字节上限（实际 ${buf.length}）`, 413);
    }
    await this._call(this._socket, "send", buf, this.port, this.group);
    return { group: this.group, port: this.port, bytes: buf.length };
  }

  async subscribe(channels, handler) {
    this._assertOpen();
    this._assertStarted();
    if (!Array.isArray(channels) || channels.length === 0 || channels.some((c) => typeof c !== "string" || !c.trim())) {
      throw new SocialError("transport_invalid_channel", "订阅频道必须是非空字符串数组", 400);
    }
    if (typeof handler !== "function") {
      throw new SocialError("local_handler_missing", "订阅缺少 handler 函数", 400);
    }
    const sub = {
      channels: Object.freeze([...channels]),
      handler,
      closed: false,
      close: () => {
        if (sub.closed) return;
        sub.closed = true;
        this._subs.delete(sub);
      },
    };
    this._subs.add(sub);
    return sub;
  }

  async health() {
    const started = this._started && !this._closed;
    return {
      id: this.id,
      status: this._closed ? "closed" : started ? "ok" : "unsupported",
      mode: "local-multicast",
      ...(started ? { group: this.group, port: this.port } : {}),
      subscriptions: this._subs.size,
      rejectedMessages: this.rejectedMessages,
    };
  }

  async close() {
    if (this._closed) return;
    this._closed = true;
    for (const sub of [...this._subs]) sub.close();
    const socket = this._socket;
    const wasStarted = this._started;
    this._socket = null;
    this._started = false;
    if (!socket) return;
    if (wasStarted) {
      try {
        socket.dropMembership(this.group);
      } catch {}
    }
    await this._teardown(socket, "close");
  }

  _onMessage(buf) {
    if (this._closed) return;
    let payload;
    try {
      payload = JSON.parse(buf.toString("utf8"));
    } catch (err) {
      this.rejectedMessages += 1;
      return;
    }
    if (
      !payload || typeof payload !== "object" || Array.isArray(payload) ||
      payload.v !== 1 ||
      typeof payload.channel !== "string" || !payload.channel.trim() ||
      payload.event === undefined || payload.event === null || typeof payload.event !== "object"
    ) {
      this.rejectedMessages += 1;
      return;
    }
    let matched = false;
    for (const sub of this._subs) {
      if (sub.closed || !sub.channels.includes(payload.channel)) continue;
      matched = true;
      try {
        sub.handler(payload.channel, payload.event);
      } catch (err) {
        // handler 异常不得击穿 message 事件循环，计为拒收
        this.rejectedMessages += 1;
      }
    }
    if (!matched) this.rejectedMessages += 1;
  }

  _call(socket, method, ...args) {
    return new Promise((resolve, reject) => {
      try {
        socket[method](...args, (err) => (err ? reject(err) : resolve()));
      } catch (err) {
        reject(err);
      }
    });
  }

  async _teardown(socket, method, ...args) {
    try {
      await this._call(socket, method, ...args);
    } catch (err) {
      // 拆除路径失败不阻断 close 幂等语义
    }
  }

  _assertOpen() {
    if (this._closed) {
      throw new SocialError("transport_closed", "传输适配器已关闭", 409);
    }
  }

  _assertStarted() {
    if (!this._started) {
      throw new SocialError("local_not_started", "需先调用 start() 建立组播套接字", 409);
    }
  }
}

module.exports = {
  LocalTransport,
  DEFAULT_GROUP,
  DEFAULT_PORT,
  MAX_PACKET_BYTES,
};
