"use strict";
// 具身桥 W5 契约测试：治理交互/复盘（evolution loop-status + stats + timeline 只读）。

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

const LOOP = {
  generated_at: "2026-12-23T09:54:59Z",
  loop_health: {
    overall: "healthy",
    active_stages: 9,
    active_count: 9,
    weak_count: 0,
    empty_count: 0,
    total_stages: 9,
    completeness_pct: 100.0,
    broken_stages: [],
    weak_stages: [],
  },
};
const STATS = {
  total: 68,
  pending: 44,
  accepted: 24,
  rejected: 0,
  applied: 8,
  evaluated: 18,
  acceptance_rate_pct: 100.0,
  application_rate_pct: 33.3,
  evaluation_rate_pct: 75.0,
};
const TIMELINE = {
  total: 15,
  events: [
    { type: "alert", timestamp: "2026-12-23T12:50:13Z", title: "告警", detail: "", icon: "alert" },
    { type: "retrospective", timestamp: "2026-12-23T12:40:00Z", title: "系统复盘", detail: "W4 收口", icon: "review" },
  ],
};

test("getEvolution 连通：三路归一（loop/stats/timeline）", async () => {
  const mock = await startMock((req, res) => {
    if (req.url === "/api/dawangshan/evolution/loop-status") return json(res, 200, LOOP);
    if (req.url === "/api/dawangshan/evolution/stats") return json(res, 200, STATS);
    if (req.url === "/api/dawangshan/evolution-timeline") return json(res, 200, TIMELINE);
    json(res, 404, { ok: false });
  });
  try {
    const data = await bridge.getEvolution({ env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(data.ok, true);
    assert.equal(data.schema, "siqqis.pet.evolution.v1");
    assert.equal(data.state, "connected");
    assert.deepEqual(data.loop, {
      overall: "healthy",
      active_count: 9,
      total_stages: 9,
      completeness_pct: 100,
      broken_stages: [],
      weak_stages: [],
    });
    assert.deepEqual(data.stats, {
      total: 68,
      pending: 44,
      accepted: 24,
      rejected: 0,
      applied: 8,
      evaluated: 18,
      acceptance_rate_pct: 100,
      application_rate_pct: 33.3,
      evaluation_rate_pct: 75,
    });
    assert.equal(data.events.length, 2);
    assert.deepEqual(data.events[1], {
      type: "retrospective",
      timestamp: "2026-12-23T12:40:00Z",
      title: "系统复盘",
      detail: "W4 收口",
    });
    assert.equal(data.timeline_total, 15);
    assert.equal(data.stats_reason, null);
    assert.equal(data.timeline_reason, null);
    assert.equal(mock.calls.length, 3);
  } finally {
    mock.server.close();
  }
});

test("getEvolution：loop 失败 → unavailable 全 null（不拿 stats 单边撑绿）", async () => {
  const mock = await startMock((req, res) => {
    if (req.url === "/api/dawangshan/evolution/loop-status") return json(res, 500, { ok: false });
    if (req.url === "/api/dawangshan/evolution/stats") return json(res, 200, STATS);
    if (req.url === "/api/dawangshan/evolution-timeline") return json(res, 200, TIMELINE);
    json(res, 404, { ok: false });
  });
  try {
    const data = await bridge.getEvolution({ env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(data.ok, false);
    assert.equal(data.state, "unavailable");
    assert.equal(data.reason, "http_500");
    assert.equal(data.loop, null);
    assert.equal(data.stats, null);
    assert.deepEqual(data.events, []);
  } finally {
    mock.server.close();
  }
});

test("getEvolution：stats / timeline 失败 → 主状态 connected + 字段级降级", async () => {
  const mock = await startMock((req, res) => {
    if (req.url === "/api/dawangshan/evolution/loop-status") return json(res, 200, LOOP);
    if (req.url === "/api/dawangshan/evolution/stats") return json(res, 503, { ok: false });
    if (req.url === "/api/dawangshan/evolution-timeline") return json(res, 500, { ok: false });
    json(res, 404, { ok: false });
  });
  try {
    const data = await bridge.getEvolution({ env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(data.ok, true);
    assert.equal(data.state, "connected");
    assert.equal(data.loop.overall, "healthy");
    assert.equal(data.stats, null);
    assert.equal(data.stats_reason, "http_503");
    assert.deepEqual(data.events, []);
    assert.equal(data.timeline_total, null);
    assert.equal(data.timeline_reason, "http_500");
  } finally {
    mock.server.close();
  }
});

test("getEvolution：disabled 零请求；loop 坏 JSON → invalid_json", async () => {
  const mock = await startMock((req, res) => {
    if (req.url === "/api/dawangshan/evolution/loop-status" && mock.broken) {
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end("{broken");
      return;
    }
    if (req.url === "/api/dawangshan/evolution/loop-status") return json(res, 200, LOOP);
    if (req.url === "/api/dawangshan/evolution/stats") return json(res, 200, STATS);
    return json(res, 200, TIMELINE);
  });
  try {
    const env = { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` };
    const before = mock.calls.length;
    const off = await bridge.getEvolution({ env: { ...env, PET_EMBODIMENT: "off" } });
    assert.equal(off.state, "disabled");
    assert.equal(off.loop, null);
    assert.equal(mock.calls.length, before, "disabled 不得发请求");

    mock.broken = true;
    const bad = await bridge.getEvolution({ env });
    assert.equal(bad.state, "unavailable");
    assert.equal(bad.reason, "invalid_json");
  } finally {
    mock.server.close();
  }
});

test("getSnapshot：capabilities.evolution 汇总（loop_overall/pending/applied/timeline_total）", async () => {
  const mock = await startMock((req, res) => {
    if (req.url.startsWith("/api/king/outbox")) return json(res, 200, { ok: true, items: [], counts: { raw_unread: 0, visible_unread: 0, archived_unread: 0 } });
    if (req.url === "/api/dawangshan/skyeye") return json(res, 200, { governance: { score: 90, passed: 1, failed: 0, total: 1 }, nine_chains: { a: { score: 1, blind: false } } });
    if (req.url === "/api/dawangshan/vitals") return json(res, 200, { ecg: { bpm: 60, rhythm: "normal" }, freshness: { freshness_tier: "fresh" } });
    if (req.url === "/api/dawangshan/evolution/pending") return json(res, 200, { ok: true, pending_count: 0, pending: [] });
    if (req.url === "/api/dawangshan/mind-full") return json(res, 200, { unfulfilled_promises: { count: 0, items: [] }, fork_awareness: { peer_count: 0, peers: [] } });
    if (req.url === "/api/dawangshan/session-memory") return json(res, 200, { date: "2026-12-23", total: 0, entries: [] });
    if (req.url === "/api/dawangshan/evolution/loop-status") return json(res, 200, LOOP);
    if (req.url === "/api/dawangshan/evolution/stats") return json(res, 200, STATS);
    if (req.url === "/api/dawangshan/evolution-timeline") return json(res, 200, TIMELINE);
    json(res, 404, { ok: false });
  });
  try {
    const snap = await bridge.getSnapshot({ env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(snap.state, "connected");
    assert.deepEqual(snap.capabilities.evolution, {
      available: true,
      reason: null,
      loop_overall: "healthy",
      pending: 44,
      applied: 8,
      timeline_total: 15,
    });
  } finally {
    mock.server.close();
  }
});
