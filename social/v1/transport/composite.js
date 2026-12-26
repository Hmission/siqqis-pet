"use strict";

const { SocialError } = require("../../errors");

// 组合传输：Nostr 为主路径，本地组播为可选补充。
// 本地开关运行时切换；关闭时完全静默（不建 socket、不订阅、不发送）。
class CompositeTransport {
  constructor({ primary, localFactory, localEnabled = false } = {}) {
    if (!primary || typeof primary.publish !== "function" || typeof primary.subscribe !== "function") {
      throw new SocialError("composite_primary_invalid", "组合传输缺少主传输", 500);
    }
    if (typeof localFactory !== "function") {
      throw new SocialError("composite_local_factory_missing", "组合传输缺少本地传输工厂", 500);
    }
    this.id = "composite";
    this.primary = primary;
    this.localFactory = localFactory;
    this.localEnabled = Boolean(localEnabled);
    this._local = null;
    this._channels = null;
    this._handler = null;
    this._localSub = null;
    this._primarySub = null;
    this._started = false;
    this._closed = false;
  }

  async start() {
    this._assertOpen();
    if (this._started) return;
    if (typeof this.primary.start === "function") await this.primary.start();
    if (this.localEnabled) await this._startLocal();
    this._started = true;
  }

  async publish(channel, event) {
    this._assertOpen();
    const tasks = [Promise.resolve().then(() => this.primary.publish(channel, event))];
    if (this.localEnabled && this._local) {
      tasks.push(Promise.resolve().then(() => this._local.publish(channel, event)));
    }
    const settled = await Promise.allSettled(tasks);
    if (settled.every((item) => item.status === "rejected")) {
      throw new SocialError("composite_publish_failed", "所有传输通道都拒绝了发布", 502);
    }
    return settled;
  }

  async publishMany(channels, event) {
    this._assertOpen();
    if (!Array.isArray(channels) || channels.length === 0) {
      throw new SocialError("transport_invalid_channel", "频道必须是非空字符串数组", 400);
    }
    const tasks = [
      Promise.resolve().then(() =>
        typeof this.primary.publishMany === "function"
          ? this.primary.publishMany(channels, event)
          : Promise.all(channels.map((channel) => this.primary.publish(channel, event))),
      ),
    ];
    if (this.localEnabled && this._local) {
      for (const channel of channels) {
        tasks.push(Promise.resolve().then(() => this._local.publish(channel, event)));
      }
    }
    const settled = await Promise.allSettled(tasks);
    if (settled.every((item) => item.status === "rejected")) {
      throw new SocialError("composite_publish_failed", "所有传输通道都拒绝了发布", 502);
    }
    return settled;
  }

  async subscribe(channels, handler) {
    this._assertOpen();
    this._channels = Object.freeze([...channels]);
    this._handler = handler;
    this._primarySub = await this.primary.subscribe(channels, handler);
    if (this.localEnabled) await this._subscribeLocal();
    return {
      channels: this._channels,
      close: () => this._closeSubscription(),
    };
  }

  async health() {
    const primary = await this.primary.health();
    return {
      ...primary,
      id: this.id,
      transport: primary.id,
      local: {
        enabled: this.localEnabled,
        status: this.localEnabled ? (this._local ? "ok" : "unsupported") : "disabled",
        subscriptions: this._localSub ? 1 : 0,
      },
    };
  }

  async setLocalEnabled(enabled) {
    this._assertOpen();
    const next = Boolean(enabled);
    if (next === this.localEnabled) return this.health();
    if (next) {
      await this._startLocal();
      if (this._channels && this._handler) await this._subscribeLocal();
      this.localEnabled = true;
    } else {
      this.localEnabled = false;
      await this._stopLocal();
    }
    return this.health();
  }

  async _startLocal() {
    if (this._local) return;
    const local = this.localFactory();
    try {
      await local.start();
    } catch (err) {
      try {
        await local.close();
      } catch {}
      throw new SocialError(
        "local_start_failed",
        `本地组播启动失败（检查 Windows 防火墙是否放行 UDP）：${err.message}`,
        502,
      );
    }
    this._local = local;
  }

  async _subscribeLocal() {
    if (!this._local || this._localSub) return;
    this._localSub = await this._local.subscribe(this._channels, this._handler);
  }

  async _stopLocal() {
    if (this._localSub) {
      this._localSub.close();
      this._localSub = null;
    }
    if (this._local) {
      const local = this._local;
      this._local = null;
      try {
        await local.close();
      } catch {}
    }
  }

  _closeSubscription() {
    if (this._primarySub) {
      this._primarySub.close();
      this._primarySub = null;
    }
    if (this._localSub) {
      this._localSub.close();
      this._localSub = null;
    }
  }

  async close() {
    if (this._closed) return;
    this._closed = true;
    this._closeSubscription();
    await this._stopLocal();
    if (typeof this.primary.close === "function") await this.primary.close();
  }

  _assertOpen() {
    if (this._closed) {
      throw new SocialError("transport_closed", "传输适配器已关闭", 409);
    }
  }
}

module.exports = {
  CompositeTransport,
};
