"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { CompositeTransport } = require("../v1/transport/composite");

function fakePrimary({ failPublish = false } = {}) {
  const published = [];
  let handler = null;
  const primary = {
    id: "nostr",
    published,
    start: async () => {},
    publish: async (channel, event) => {
      if (failPublish) throw new Error("primary down");
      published.push({ channel, event });
      return { ok: true };
    },
    publishMany: async (channels, event) => {
      if (failPublish) throw new Error("primary down");
      published.push({ channels, event });
      return { ok: true };
    },
    subscribe: async (channels, cb) => {
      handler = cb;
      return { channels, close: () => { handler = null; } };
    },
    health: async () => ({ id: "nostr", status: "ok", connected: 1, total: 1 }),
    close: async () => {},
    emit: (channel, event) => handler && handler(channel, event),
  };
  return primary;
}

function fakeLocalFactory() {
  const state = { started: 0, closed: 0, published: [], handler: null };
  const factory = () => ({
    id: "local",
    start: async () => { state.started += 1; },
    publish: async (channel, event) => { state.published.push({ channel, event }); return { ok: true }; },
    subscribe: async (channels, cb) => {
      state.handler = cb;
      return { channels, close: () => { state.handler = null; } };
    },
    health: async () => ({ id: "local", status: "ok" }),
    close: async () => { state.closed += 1; },
    emit: (channel, event) => state.handler && state.handler(channel, event),
  });
  return { factory, state };
}

test("composite: 本地关闭时只走主传输，且不创建本地 socket", async () => {
  const primary = fakePrimary();
  const local = fakeLocalFactory();
  const t = new CompositeTransport({ primary, localFactory: local.factory, localEnabled: false });
  await t.start();
  assert.equal(local.state.started, 0);
  const subscribed = [];
  await t.subscribe(["ch1"], (c, e) => subscribed.push(e));
  await t.publishMany(["ch1", "ch2"], { pulse_id: "p1" });
  assert.equal(primary.published.length, 1);
  assert.equal(local.state.published.length, 0);
  const health = await t.health();
  assert.equal(health.local.status, "disabled");
});

test("composite: 开启本地后双通道发布并订阅本地事件", async () => {
  const primary = fakePrimary();
  const local = fakeLocalFactory();
  const t = new CompositeTransport({ primary, localFactory: local.factory });
  await t.start();
  const received = [];
  await t.subscribe(["ch1"], (c, e) => received.push(e));
  await t.setLocalEnabled(true);
  assert.equal(local.state.started, 1);
  await t.publishMany(["ch1", "ch2"], { pulse_id: "p2" });
  assert.equal(primary.published.length, 1);
  assert.equal(local.state.published.length, 2);
  local.state.handler("ch1", { pulse_id: "local-echo" });
  assert.deepEqual(received.map((e) => e.pulse_id), ["local-echo"]);
  const health = await t.health();
  assert.equal(health.local.enabled, true);
  assert.equal(health.local.status, "ok");
});

test("composite: 关闭本地后完全静默并释放 socket", async () => {
  const primary = fakePrimary();
  const local = fakeLocalFactory();
  const t = new CompositeTransport({ primary, localFactory: local.factory, localEnabled: true });
  await t.start();
  await t.subscribe(["ch1"], () => {});
  await t.setLocalEnabled(false);
  assert.equal(local.state.closed, 1);
  await t.publishMany(["ch1"], { pulse_id: "p3" });
  assert.equal(local.state.published.length, 0);
  const health = await t.health();
  assert.equal(health.local.status, "disabled");
});

test("composite: 主传输失败但本地成功时不抛错", async () => {
  const primary = fakePrimary({ failPublish: true });
  const local = fakeLocalFactory();
  const t = new CompositeTransport({ primary, localFactory: local.factory, localEnabled: true });
  await t.start();
  await t.subscribe(["ch1"], () => {});
  await t.publishMany(["ch1"], { pulse_id: "p4" });
  assert.equal(local.state.published.length, 1);
});

test("composite: 双通道全失败时抛出 publish 错误", async () => {
  const primary = fakePrimary({ failPublish: true });
  const local = fakeLocalFactory();
  const localFactory = () => {
    const inst = local.factory();
    inst.publish = async () => {
      throw new Error("local down");
    };
    return inst;
  };
  const t = new CompositeTransport({ primary, localFactory, localEnabled: true });
  await t.start();
  await t.subscribe(["ch1"], () => {});
  await assert.rejects(() => t.publishMany(["ch1"], { pulse_id: "p5" }), /所有传输通道都拒绝/);
});