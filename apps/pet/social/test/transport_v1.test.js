"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");

const { SocialError } = require("../errors");
const { validateTransportAdapter, TRANSPORT_IDS, PULSE_SLOT, publishExpiration } = require("../contracts/transport");
const { stableStringify } = require("../invite");
const { ManualTransport, MANUAL_CODE_PREFIX } = require("../v1/transport/manual");
const { NostrTransport, PULSE_RELAY_KIND, buildEventTags, channelsOfEvent } = require("../v1/transport/nostr");
const v1 = require("../v1");

const SECRET_KEY = Uint8Array.from(Buffer.from("0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef", "hex"));
const FIXED_NOW = 1700000000;
const RELAYS = ["wss://relay.example.test", "wss://relay2.example.test"];
const CHANNEL = "siqqis-resonance-v1/2026-12-11T08:00/abc12/tag99";

async function loadNostr() {
  return import("nostr-tools");
}

function createFakePool({ connectionStatus, publishResults } = {}) {
  const calls = { publish: [], subscribeMany: [], close: 0, closeRelays: null, sub: null };
  const pool = {
    publish(relays, event) {
      calls.publish.push({ relays, event });
      return publishResults || [Promise.resolve("ok")];
    },
    subscribeMany(relays, filter, params) {
      calls.subscribeMany.push({ relays, filter, params });
      const sub = { closed: false, close() { sub.closed = true; } };
      calls.sub = sub;
      return sub;
    },
    close(relays) {
      calls.close += 1;
      calls.closeRelays = relays;
    },
  };
  if (connectionStatus !== undefined) {
    pool.listConnectionStatus = () => connectionStatus;
  }
  return { pool, calls };
}

test("v1 index 导出 transport", () => {
  assert.equal(typeof v1.transport.ManualTransport, "function");
  assert.equal(typeof v1.transport.NostrTransport, "function");
});

test("两种适配器通过契约校验且 id 合法", () => {
  const manual = new ManualTransport();
  const nostr = new NostrTransport({ relays: RELAYS, secretKey: SECRET_KEY, pool: createFakePool().pool });
  assert.ok(TRANSPORT_IDS.includes(manual.id));
  assert.ok(TRANSPORT_IDS.includes(nostr.id));
  assert.equal(validateTransportAdapter(manual), manual);
  assert.equal(validateTransportAdapter(nostr), nostr);
});

test("NostrTransport 构造参数校验", () => {
  assert.throws(() => new NostrTransport({ relays: [], secretKey: SECRET_KEY }), SocialError);
  assert.throws(() => new NostrTransport({ relays: RELAYS, secretKey: new Uint8Array(16) }), (err) => err instanceof SocialError && err.code === "nostr_secret_key_invalid");
});

test("ManualTransport: publish 返回 SIQQIS3. 码，accept 解码回调", async () => {
  const transport = new ManualTransport();
  const event = { v: 1, kind: "siqqis.resonance.pulse.v1", pulse_id: "p1" };
  const code = await transport.publish(CHANNEL, event);
  assert.equal(typeof code, "string");
  assert.ok(code.startsWith(MANUAL_CODE_PREFIX));

  const received = [];
  const sub = transport.subscribe([CHANNEL], (channel, evt) => received.push({ channel, evt }));
  assert.equal(sub.accept(code), true);
  assert.equal(received.length, 1);
  assert.equal(received[0].channel, CHANNEL);
  assert.deepEqual(received[0].evt, event);
});

test("ManualTransport: 篡改码与错频道被拒绝", async () => {
  const transport = new ManualTransport();
  const handler = () => assert.fail("handler 不应被调用");
  const sub = transport.subscribe([CHANNEL], handler);

  assert.throws(() => sub.accept("NOPE.x"), (err) => err instanceof SocialError && err.code === "manual_code_invalid");
  assert.throws(() => sub.accept(MANUAL_CODE_PREFIX + "!!!not-base64-json!!!"), (err) => err instanceof SocialError);

  const otherChannelCode = await transport.publish("siqqis-resonance-v1/2026-12-11T08:00/def45/tag88", { v: 1 });
  assert.throws(() => sub.accept(otherChannelCode), (err) => err instanceof SocialError && err.code === "manual_channel_mismatch");
});

test("ManualTransport: health 正常，close 后拒绝", async () => {
  const transport = new ManualTransport();
  const health = await transport.health();
  assert.equal(health.id, "manual");
  assert.equal(health.status, "ok");

  await transport.close();
  const afterClose = await transport.health();
  assert.equal(afterClose.status, "closed");
  await assert.rejects(() => transport.publish(CHANNEL, { v: 1 }), (err) => err instanceof SocialError && err.code === "transport_closed");
});

test("NostrTransport: publish 构造 kind 30078 事件并签名，pool 收到正确 relays", async () => {
  const { pool, calls } = createFakePool();
  const transport = new NostrTransport({ relays: RELAYS, secretKey: SECRET_KEY, pool, now: () => FIXED_NOW });
  const pulse = { v: 1, kind: "siqqis.resonance.pulse.v1", pulse_id: "p-nostr", display_name: "小宠" };

  const signed = await transport.publish(CHANNEL, pulse);
  assert.equal(signed.kind, PULSE_RELAY_KIND);
  assert.equal(signed.created_at, FIXED_NOW);
  assert.equal(signed.content, stableStringify(pulse));
  // 事件必须带显式可寻址槽位 d，否则所有脉冲落进 d="" 同一槽位并互相覆盖。
  assert.deepEqual(signed.tags[0], ["d", PULSE_SLOT]);
  assert.deepEqual(signed.tags[1], ["t", CHANNEL]);
  assert.deepEqual(signed.tags[2], ["siqqis", "pulse"]);

  const nostr = await loadNostr();
  assert.equal(nostr.verifyEvent(signed), true);
  assert.equal(nostr.getPublicKey(SECRET_KEY), signed.pubkey);

  assert.equal(calls.publish.length, 1);
  assert.deepEqual(calls.publish[0].relays, RELAYS);
  assert.equal(calls.publish[0].event, signed);
});

test("NostrTransport: publish 等待 relay 结果，全部失败抛 nostr_publish_failed", async () => {
  const mixedPool = createFakePool({ publishResults: [Promise.resolve("ok"), Promise.reject(new Error("relay2 down"))] });
  const mixedTransport = new NostrTransport({ relays: RELAYS, secretKey: SECRET_KEY, pool: mixedPool.pool, now: () => FIXED_NOW });
  const signed = await mixedTransport.publish(CHANNEL, { v: 1 });
  assert.equal(signed.kind, PULSE_RELAY_KIND);

  const deadPool = createFakePool({ publishResults: [Promise.reject(new Error("relay1 down")), Promise.reject(new Error("relay2 down"))] });
  const deadTransport = new NostrTransport({ relays: RELAYS, secretKey: SECRET_KEY, pool: deadPool.pool, now: () => FIXED_NOW });
  await assert.rejects(() => deadTransport.publish(CHANNEL, { v: 1 }), (err) => err instanceof SocialError && err.code === "nostr_publish_failed");
});

test("NostrTransport: publishMany 一次脉冲只发一个多标签事件", async () => {
  const { pool, calls } = createFakePool();
  const transport = new NostrTransport({ relays: RELAYS, secretKey: SECRET_KEY, pool, now: () => FIXED_NOW });
  const channels = [CHANNEL, "siqqis-resonance-v1/2026-12-11T10:00/abc12/tag98"];
  const pulse = { v: 1, kind: "siqqis.resonance.pulse.v1", pulse_id: "p-many", time_bucket: "2026-12-11T10:30" };

  const signed = await transport.publishMany(channels, pulse);

  // 关键回归：一次脉冲 = 一次 relay 发布 = 一个事件
  assert.equal(calls.publish.length, 1);
  assert.deepEqual(channelsOfEvent(signed), channels);
  assert.deepEqual(signed.tags[0], ["d", PULSE_SLOT]);
  assert.equal(transport.lastPublishReport.channels.length, 2);
  assert.deepEqual(transport.lastPublishReport.channels, channels);
});

test("buildEventTags: 时间桶生成 NIP-40 过期标签", () => {
  const tags = buildEventTags([CHANNEL], "2026-12-11T10:30");
  const expiration = tags.find((t) => t[0] === "expiration");
  assert.ok(expiration, "缺少 expiration 标签");
  assert.equal(Number(expiration[1]), publishExpiration("2026-12-11T10:30"));
  // 30 分钟宽限：桶起点 + 1800 秒
  assert.equal(Number(expiration[1]), Math.floor(Date.parse("2026-12-11T10:30:00Z") / 1000) + 1800);

  // 没有时间桶（如单测里的最小事件）时不生成过期标签，而不是生成非法值
  const noBucket = buildEventTags([CHANNEL], undefined);
  assert.equal(noBucket.some((t) => t[0] === "expiration"), false);
  assert.deepEqual(noBucket[0], ["d", PULSE_SLOT]);
});

test("NostrTransport: 解析 relay OK 原因，duplicate 算成功、rate-limited 可诊断", async () => {
  const dupPool = createFakePool({ publishResults: [Promise.resolve("duplicate: already have this event")] });
  const dupTransport = new NostrTransport({ relays: RELAYS, secretKey: SECRET_KEY, pool: dupPool.pool, now: () => FIXED_NOW });
  const signed = await dupTransport.publish(CHANNEL, { v: 1, pulse_id: "p-dup" });
  assert.equal(signed.kind, PULSE_RELAY_KIND);
  assert.equal(dupTransport.lastPublishReport.codes.duplicate, 1);
  assert.equal(dupTransport.lastPublishReport.accepted, 1);

  const limitedPool = createFakePool({
    publishResults: [Promise.reject(new Error("rate-limited: slow down there chief")), Promise.resolve("")],
  });
  const limitedTransport = new NostrTransport({ relays: RELAYS, secretKey: SECRET_KEY, pool: limitedPool.pool, now: () => FIXED_NOW });
  await limitedTransport.publish(CHANNEL, { v: 1, pulse_id: "p-limited" });
  assert.equal(limitedTransport.lastPublishReport.codes["rate-limited"], 1);
  assert.equal(limitedTransport.lastPublishReport.codes.ok, 1);

  const allLimitedPool = createFakePool({
    publishResults: [Promise.reject(new Error("rate-limited: slow down")), Promise.reject(new Error("rate-limited: slow down"))],
  });
  const allLimitedTransport = new NostrTransport({ relays: RELAYS, secretKey: SECRET_KEY, pool: allLimitedPool.pool, now: () => FIXED_NOW });
  await assert.rejects(
    () => allLimitedTransport.publish(CHANNEL, { v: 1 }),
    (err) => err instanceof SocialError && err.code === "nostr_publish_failed" && err.message.includes("rate-limited"),
  );

  const health = await limitedTransport.health();
  assert.equal(health.last_publish.codes["rate-limited"], 1);
});

test("NostrTransport: 篡改 content 后验签失败", async () => {
  const { pool } = createFakePool();
  const transport = new NostrTransport({ relays: RELAYS, secretKey: SECRET_KEY, pool, now: () => FIXED_NOW });
  const signed = await transport.publish(CHANNEL, { v: 1 });
  const nostr = await loadNostr();
  assert.equal(nostr.verifyEvent(signed), true);
  // finalizeEvent 会在事件上打 verifiedSymbol 缓存标记，verifyEvent 对其短路；
  // 篡改验证必须剥掉标记强制重算 hash/sig。
  const tampered = { ...signed };
  delete tampered[nostr.verifiedSymbol];
  tampered.content = "tampered";
  assert.equal(nostr.verifyEvent(tampered), false);
});

test("NostrTransport: subscribe 传 kinds/[#t] filter，onevent 验签后回调，close 关闭订阅", async () => {
  const { pool, calls } = createFakePool();
  const transport = new NostrTransport({ relays: RELAYS, secretKey: SECRET_KEY, pool, now: () => FIXED_NOW });
  const channels = [CHANNEL, "siqqis-resonance-v1/2026-12-11T09:00/ghi78/tag77"];
  const received = [];
  const sub = await transport.subscribe(channels, (channel, event) => received.push({ channel, event }));

  assert.equal(calls.subscribeMany.length, 1);
  assert.deepEqual(calls.subscribeMany[0].relays, RELAYS);
  assert.deepEqual(calls.subscribeMany[0].filter.kinds, [PULSE_RELAY_KIND]);
  assert.deepEqual([...calls.subscribeMany[0].filter["#t"]], channels);

  const nostr = await loadNostr();
  const goodEvent = nostr.finalizeEvent(
    { kind: PULSE_RELAY_KIND, created_at: FIXED_NOW, tags: [["t", channels[0]], ["siqqis", "pulse"]], content: JSON.stringify({ pulse_id: "p1" }) },
    SECRET_KEY,
  );
  calls.subscribeMany[0].params.onevent(goodEvent);
  await new Promise((r) => setImmediate(r));
  assert.equal(received.length, 1);
  assert.equal(received[0].channel, channels[0]);
  assert.deepEqual(received[0].event, { pulse_id: "p1" });

  // 篡改事件不得进 handler：finalizeEvent 的 verifiedSymbol 缓存会让同对象重验短路，
  // 必须构造新对象并剥离标记，强制 verifyEvent 重算 hash/sig。
  const tampered = { ...goodEvent };
  delete tampered[nostr.verifiedSymbol];
  tampered.content = "tampered";
  calls.subscribeMany[0].params.onevent(tampered);
  await new Promise((r) => setImmediate(r));
  assert.equal(received.length, 1);
  assert.equal(transport.rejectedEvents, 1);

  const badContent = nostr.finalizeEvent(
    { kind: PULSE_RELAY_KIND, created_at: FIXED_NOW, tags: [["t", channels[0]], ["siqqis", "pulse"]], content: "not-json" },
    SECRET_KEY,
  );
  calls.subscribeMany[0].params.onevent(badContent);
  await new Promise((r) => setImmediate(r));
  assert.equal(received.length, 1);
  assert.equal(transport.rejectedEvents, 2);

  sub.close();
  assert.equal(calls.sub.closed, true);
});

test("NostrTransport: health 从注入 pool 读真实连接状态，不伪造", async () => {
  const statusMap = new Map([["wss://relay.example.test", true], ["wss://relay2.example.test", false]]);
  const { pool } = createFakePool({ connectionStatus: statusMap });
  const transport = new NostrTransport({ relays: RELAYS, secretKey: SECRET_KEY, pool });
  const health = await transport.health();
  assert.equal(health.status, "ok");
  assert.equal(health.connected, 1);
  assert.equal(health.total, 2);
  assert.deepEqual(health.relays.map((r) => r.connected), [true, false]);

  const offlinePool = createFakePool({ connectionStatus: new Map(RELAYS.map((r) => [r, false])) });
  const offlineHealth = await new NostrTransport({ relays: RELAYS, secretKey: SECRET_KEY, pool: offlinePool.pool }).health();
  assert.equal(offlineHealth.status, "degraded");

  const noStatusPool = createFakePool();
  const unsupportedHealth = await new NostrTransport({ relays: RELAYS, secretKey: SECRET_KEY, pool: noStatusPool.pool }).health();
  assert.equal(unsupportedHealth.status, "unsupported");

  const noPoolHealth = await new NostrTransport({ relays: RELAYS, secretKey: SECRET_KEY }).health();
  assert.equal(noPoolHealth.status, "unsupported");
});

test("NostrTransport: close 以 relays 调 pool.close 并关闭订阅", async () => {
  const { pool, calls } = createFakePool();
  const transport = new NostrTransport({ relays: RELAYS, secretKey: SECRET_KEY, pool });
  await transport.subscribe([CHANNEL], () => {});
  await transport.close();
  assert.equal(calls.close, 1);
  assert.deepEqual([...calls.closeRelays], RELAYS);
  assert.equal(calls.sub.closed, true);
  await assert.rejects(() => transport.publish(CHANNEL, { v: 1 }), (err) => err instanceof SocialError && err.code === "transport_closed");
});