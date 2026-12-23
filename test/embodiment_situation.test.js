"use strict";
// 具身桥 W2 契约测试：体位/治理态势（skyeye + vitals 只读），三态诚实与字段级降级。

const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");

const bridge = require("../apps/pet/embodiment/embodiment_bridge.js");

function startMock(handler) {
  return new Promise((resolve) => {
    const calls = [];
    const server = http.createServer((req, res) => {
      calls.push({ method: req.method, url: req.url });
      handler(req, res);
    });
    server.listen(0, "127.0.0.1", () => resolve({ server, port: server.address().port, calls }));
  });
}
function json(res, code, payload) {
  const buf = Buffer.from(JSON.stringify(payload), "utf8");
  res.writeHead(code, { "Content-Type": "application/json; charset=utf-8", "Content-Length": buf.length });
  res.end(buf);
}

const SKYEYE = {
  governance: { score: 93, passed: 45, failed: 2, total: 55 },
  nine_chains: {
    intelligence: { score: 98.0, blind: false, alert: null },
    trust: { score: 88.0, blind: false, alert: "1个能力节点告警" },
    business: { score: 65.0, blind: false, alert: null },
  },
  weakest_chain: "business",
  bridges: { healthy: 5, total: 6, details: [] },
  daemon: { status: "running" },
  inbox_pending: 6,
  hotspots: [
    { type: "weakest_chain", chain: "business", score: 65.0 },
    { type: "h1" }, { type: "h2" }, { type: "h3" }, { type: "h4" }, { type: "h5" }, { type: "h6" },
  ],
};
const VITALS = {
  ecg: { bpm: 65.0, rhythm: "normal", source_age_sec: 27 },
  eeg: { dominant: "alpha" },
  ultrasound: { alerts_count: 0 },
  freshness: { freshness_tier: "fresh" },
};

test("getSituation 连通：透传治理/九链/体征子集，hotspots 截断 5 条", async () => {
  const mock = await startMock((req, res) => {
    if (req.url === "/api/dawangshan/skyeye") return json(res, 200, SKYEYE);
    if (req.url === "/api/dawangshan/vitals") return json(res, 200, VITALS);
    json(res, 404, { ok: false });
  });
  try {
    const env = { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` };
    const s = await bridge.getSituation({ env });
    assert.equal(s.ok, true);
    assert.equal(s.schema, "siqqis.pet.situation.v1");
    assert.equal(s.state, "connected");
    assert.deepEqual(s.governance, { score: 93, passed: 45, failed: 2, total: 55 });
    assert.deepEqual(s.nine_chains.business, { score: 65, blind: false });
    assert.equal(s.weakest_chain, "business");
    assert.deepEqual(s.bridges, { healthy: 5, total: 6 });
    assert.deepEqual(s.daemon, { status: "running" });
    assert.equal(s.inbox_pending, 6);
    assert.equal(s.hotspots.length, 5, "hotspots 最多透传 5 条");
    assert.deepEqual(s.vitals, {
      bpm: 65,
      rhythm: "normal",
      dominant: "alpha",
      alerts_count: 0,
      freshness_tier: "fresh",
      source_age_sec: 27,
    });
    assert.equal(s.vitals_reason, null);
    assert.equal(mock.calls.length, 2, "两路并发请求各一次");
  } finally {
    mock.server.close();
  }
});

test("getSituation：skyeye 失败 → unavailable + 全 null（不拿 vitals 单边撑成 connected）", async () => {
  const mock = await startMock((req, res) => {
    if (req.url === "/api/dawangshan/skyeye") return json(res, 500, { ok: false });
    if (req.url === "/api/dawangshan/vitals") return json(res, 200, VITALS);
    json(res, 404, { ok: false });
  });
  try {
    const s = await bridge.getSituation({ env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(s.ok, false);
    assert.equal(s.state, "unavailable");
    assert.equal(s.reason, "http_500");
    assert.equal(s.governance, null);
    assert.equal(s.nine_chains, null);
    assert.equal(s.vitals, null);
    assert.deepEqual(s.hotspots, []);
  } finally {
    mock.server.close();
  }
});

test("getSituation：vitals 失败 → 主状态 connected，vitals=null + vitals_reason（字段级诚实）", async () => {
  const mock = await startMock((req, res) => {
    if (req.url === "/api/dawangshan/skyeye") return json(res, 200, SKYEYE);
    if (req.url === "/api/dawangshan/vitals") return json(res, 503, { ok: false });
    json(res, 404, { ok: false });
  });
  try {
    const s = await bridge.getSituation({ env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(s.ok, true);
    assert.equal(s.state, "connected");
    assert.equal(s.vitals, null);
    assert.equal(s.vitals_reason, "http_503");
    assert.equal(s.governance.score, 93);
  } finally {
    mock.server.close();
  }
});

test("getSituation：坏 JSON / disabled 零请求", async () => {
  const mock = await startMock((req, res) => {
    if (req.url === "/api/dawangshan/skyeye") {
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end("{broken");
      return;
    }
    json(res, 200, VITALS);
  });
  try {
    const env = { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` };
    const bad = await bridge.getSituation({ env });
    assert.equal(bad.state, "unavailable");
    assert.equal(bad.reason, "invalid_json");

    const before = mock.calls.length;
    const off = await bridge.getSituation({ env: { ...env, PET_EMBODIMENT: "off" } });
    assert.equal(off.state, "disabled");
    assert.equal(off.reason, "embodiment_disabled");
    assert.equal(mock.calls.length, before, "disabled 不得发请求");
  } finally {
    mock.server.close();
  }
});

test("getSnapshot：capabilities.situation 汇总（治理分/九链数/最弱链/体征）", async () => {
  const mock = await startMock((req, res) => {
    if (req.url.startsWith("/api/king/outbox")) return json(res, 200, { ok: true, items: [], counts: { raw_unread: 0, visible_unread: 0, archived_unread: 0 } });
    if (req.url === "/api/dawangshan/skyeye") return json(res, 200, SKYEYE);
    if (req.url === "/api/dawangshan/vitals") return json(res, 200, VITALS);
    json(res, 404, { ok: false });
  });
  try {
    const snap = await bridge.getSnapshot({ env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(snap.state, "connected");
    const sit = snap.capabilities.situation;
    assert.equal(sit.available, true);
    assert.deepEqual(sit.governance, { score: 93, failed: 2 });
    assert.equal(sit.nine_chains_count, 3);
    assert.equal(sit.weakest_chain, "business");
    assert.equal(sit.vitals_bpm, 65);
    assert.equal(sit.vitals_freshness, "fresh");
  } finally {
    mock.server.close();
  }
});

test("getSnapshot：inbox 与 situation 全挂 → unavailable（reason 非空）", async () => {
  const mock = await startMock((_req, res) => json(res, 500, { ok: false }));
  try {
    const snap = await bridge.getSnapshot({ env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(snap.state, "unavailable");
    assert.ok(snap.reason);
    assert.equal(snap.capabilities.inbox.available, false);
    assert.equal(snap.capabilities.situation.available, false);
    assert.equal(snap.capabilities.situation.governance, null);
  } finally {
    mock.server.close();
  }
});
