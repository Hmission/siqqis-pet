"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");

const { SocialError } = require("../errors");
const { validateTransportAdapter } = require("../contracts/transport");
const {
  LocalTransport,
  DEFAULT_GROUP,
  DEFAULT_PORT,
  MAX_PACKET_BYTES,
} = require("../v1/transport/local");
const v1 = require("../v1");

const CHANNEL = "siqqis-resonance-v1/2026-12-11T08:00/abc12/tag99";
const OTHER_CHANNEL = "siqqis-resonance-v1/2026-12-11T09:00/def34/tag88";

function createFakeSocket() {
  const calls = { bind: [], addMembership: [], dropMembership: [], send: [], close: 0 };
  const socket = new EventEmitter();
  socket.bind = (port, cb) => {
    calls.bind.push(port);
    setImmediate(() => cb(null));
  };
  socket.addMembership = (group, cb) => {
    calls.addMembership.push(group);
    if (cb) setImmediate(() => cb(null));
  };
  socket.dropMembership = (group, cb) => {
    calls.dropMembership.push(group);
    if (cb) setImmediate(() => cb(null));
  };
  socket.send = (buf, port, host, cb) => {
    calls.send.push({ buf: Buffer.from(buf), port, host });
    setImmediate(() => cb(null));
  };
  socket.close = (cb) => {
    calls.close += 1;
    setImmediate(() => cb(null));
  };
  socket.deliver = (payload) => {
    const buf = Buffer.isBuffer(payload) ? payload : Buffer.from(JSON.stringify(payload), "utf8");
    socket.emit("message", buf, { address: DEFAULT_GROUP, port: DEFAULT_PORT, family: "IPv4" });
  };
  return { socket, calls };
}

async function startedTransport(options = {}) {
  const { socket, calls } = createFakeSocket();
  const transport = new LocalTransport({ socketFactory: () => socket, ...options });
  await transport.start();
  return { transport, socket, calls };
}

test("LocalTransport 导出常量与契约校验通过", () => {
  assert.equal(DEFAULT_GROUP, "239.255.42.99");
  assert.equal(DEFAULT_PORT, 41234);
  assert.equal(MAX_PACKET_BYTES, 1400);
  assert.equal(typeof v1.transport.LocalTransport, "function");
  const { socket } = createFakeSocket();
  const transport = new LocalTransport({ socketFactory: () => socket });
  assert.equal(transport.id, "local");
  assert.equal(validateTransportAdapter(transport), transport);
});

test("LocalTransport 构造参数校验", () => {
  assert.throws(() => new LocalTransport({ group: "" }), (err) => err instanceof SocialError && err.code === "local_invalid_group");
  assert.throws(() => new LocalTransport({ port: 0 }), (err) => err instanceof SocialError && err.code === "local_invalid_port");
  assert.throws(() => new LocalTransport({ port: 70000 }), (err) => err instanceof SocialError && err.code === "local_invalid_port");
});

test("start: bind+addMembership，重复 start 幂等", async () => {
  const { transport, calls } = await startedTransport();
  assert.deepEqual(calls.bind, [DEFAULT_PORT]);
  assert.deepEqual(calls.addMembership, [DEFAULT_GROUP]);
  await transport.start();
  await transport.start();
  assert.deepEqual(calls.bind, [DEFAULT_PORT]);
  assert.deepEqual(calls.addMembership, [DEFAULT_GROUP]);
});

test("publish: start 前抛 local_not_started", async () => {
  const { socket } = createFakeSocket();
  const t = new LocalTransport({ socketFactory: () => socket });
  await assert.rejects(() => t.publish(CHANNEL, { v: 1 }), (err) => err instanceof SocialError && err.code === "local_not_started");
});

test("publish: 发送 {v:1,channel,event} 到 group/port", async () => {
  const { transport, calls } = await startedTransport();
  const event = { v: 1, kind: "siqqis.resonance.pulse.v1", pulse_id: "p-local" };
  const result = await transport.publish(CHANNEL, event);
  assert.equal(calls.send.length, 1);
  const sent = JSON.parse(calls.send[0].buf.toString("utf8"));
  assert.deepEqual(sent, { v: 1, channel: CHANNEL, event });
  assert.equal(calls.send[0].port, DEFAULT_PORT);
  assert.equal(calls.send[0].host, DEFAULT_GROUP);
  assert.equal(result.bytes, calls.send[0].buf.length);
});

test("publish: 超 1400 字节抛 local_packet_too_large 且不发送", async () => {
  const { transport, calls } = await startedTransport();
  const big = { v: 1, blob: "x".repeat(MAX_PACKET_BYTES) };
  await assert.rejects(() => transport.publish(CHANNEL, big), (err) => err instanceof SocialError && err.code === "local_packet_too_large");
  assert.equal(calls.send.length, 0);
});

test("publish: 非法频道/事件抛错", async () => {
  const { transport } = await startedTransport();
  await assert.rejects(() => transport.publish("", { v: 1 }), (err) => err instanceof SocialError && err.code === "transport_invalid_channel");
  await assert.rejects(() => transport.publish(CHANNEL, null), (err) => err instanceof SocialError && err.code === "local_event_invalid");
});

test("subscribe: 按频道过滤，合法消息回调 handler", async () => {
  const { transport, socket } = await startedTransport();
  const received = [];
  const sub = await transport.subscribe([CHANNEL], (channel, event) => received.push({ channel, event }));
  const event = { v: 1, pulse_id: "p1" };
  socket.deliver({ v: 1, channel: CHANNEL, event });
  assert.equal(received.length, 1);
  assert.equal(received[0].channel, CHANNEL);
  assert.deepEqual(received[0].event, event);
  sub.close();
  assert.equal(sub.closed, true);
});

test("subscribe: 解析失败/未知频道忽略并计数", async () => {
  const { transport, socket } = await startedTransport();
  const received = [];
  await transport.subscribe([CHANNEL], (channel, event) => received.push({ channel, event }));

  socket.deliver(Buffer.from("not-json{{{", "utf8"));
  socket.deliver({ v: 2, channel: CHANNEL, event: { v: 1 } });
  socket.deliver({ v: 1, channel: OTHER_CHANNEL, event: { v: 1 } });
  assert.equal(transport.rejectedMessages, 3);
  assert.equal(received.length, 0);

  socket.deliver({ v: 1, channel: CHANNEL, event: { pulse_id: "ok" } });
  assert.equal(received.length, 1);
  assert.equal(transport.rejectedMessages, 3);
});

test("health: start 前 unsupported，start 后 ok 含 group/port，close 后 closed", async () => {
  const { socket } = createFakeSocket();
  const transport = new LocalTransport({ socketFactory: () => socket });
  const before = await transport.health();
  assert.equal(before.id, "local");
  assert.equal(before.status, "unsupported");

  await transport.start();
  const after = await transport.health();
  assert.equal(after.status, "ok");
  assert.equal(after.group, DEFAULT_GROUP);
  assert.equal(after.port, DEFAULT_PORT);

  await transport.close();
  const closed = await transport.health();
  assert.equal(closed.status, "closed");
});

test("close: dropMembership+close，幂等，关闭后 publish/subscribe 拒绝", async () => {
  const { transport, calls } = await startedTransport();
  await transport.subscribe([CHANNEL], () => {});
  await transport.close();
  await transport.close();
  assert.deepEqual(calls.dropMembership, [DEFAULT_GROUP]);
  assert.equal(calls.close, 1);
  await assert.rejects(() => transport.publish(CHANNEL, { v: 1 }), (err) => err instanceof SocialError && err.code === "transport_closed");
  await assert.rejects(() => transport.subscribe([CHANNEL], () => {}), (err) => err instanceof SocialError && err.code === "transport_closed");
});

test("真 UDP：addMembership 不接回调，start/health/close 不抛 EINVAL", async () => {
  const port = 40000 + Math.floor(Math.random() * 4000);
  const transport = new LocalTransport({ port });
  await transport.start();
  const health = await transport.health();
  assert.equal(health.status, "ok");
  assert.equal(health.port, port);
  await transport.close();
  const closed = await transport.health();
  assert.equal(closed.status, "closed");
});
