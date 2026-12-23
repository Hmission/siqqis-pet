"use strict";
// 具身桥 W7 契约测试：成长（/api/siqqis/observation 的 growth 通道只读）。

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

const OBSERVATION = {
  schema: "siqqis.observation.v1",
  audience: "king",
  generated_at: "2026-12-23T13:09:21Z",
  headline: { text: "治理·warming", severity: "info" },
  channels: [
    { id: "governance", label: "治理", status: "warming", value: null },
    {
      id: "growth",
      label: "成长",
      status: "measured",
      value: {
        skill_tree: { status: "available", total_score: 41.5, total_max: 0, percentage: null, data_available: true },
        thinking: { status: "available", verdict: "active", nodes_total: 18, edges_total: 22, usage_total: 5366 },
        context_gain: { status: "available", note_count: 7, item_count: 7, clarity_score: 0.857, has_notes: true },
        evolution: { status: "available", total: 2, pending: 2, accepted: 0, rejected: 0, acceptance_rate_pct: null },
      },
      empty_reason: null,
      freshness: { tier: "unknown", age_sec: null },
      feed: "growth_projection",
    },
  ],
};

test("getGrowth 连通：observation.growth 通道归一（技能树/思维/上下文增益/演化）", async () => {
  const mock = await startMock((req, res) => {
    if (req.url === "/api/siqqis/observation") return json(res, 200, OBSERVATION);
    json(res, 404, { ok: false });
  });
  try {
    const data = await bridge.getGrowth({ env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(data.ok, true);
    assert.equal(data.schema, "siqqis.pet.growth.v1");
    assert.equal(data.state, "connected");
    assert.deepEqual(data.channel, {
      status: "measured",
      empty_reason: null,
      freshness_tier: "unknown",
      age_sec: null,
    });
    assert.deepEqual(data.skill_tree, {
      status: "available",
      total_score: 41.5,
      total_max: 0,
      percentage: null,
      data_available: true,
    });
    assert.deepEqual(data.thinking, {
      status: "available",
      verdict: "active",
      nodes_total: 18,
      edges_total: 22,
      usage_total: 5366,
    });
    assert.deepEqual(data.context_gain, {
      status: "available",
      note_count: 7,
      item_count: 7,
      clarity_score: 0.857,
      has_notes: true,
    });
    assert.deepEqual(data.evolution, {
      status: "available",
      total: 2,
      pending: 2,
      accepted: 0,
      rejected: 0,
      acceptance_rate_pct: null,
    });
    assert.equal(mock.calls.length, 1);
  } finally {
    mock.server.close();
  }
});

test("getGrowth：无 growth 通道 → unavailable growth_channel_missing", async () => {
  const mock = await startMock((req, res) =>
    json(res, 200, { schema: "siqqis.observation.v1", channels: [{ id: "governance", status: "warming" }] }),
  );
  try {
    const data = await bridge.getGrowth({ env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(data.ok, false);
    assert.equal(data.state, "unavailable");
    assert.equal(data.reason, "growth_channel_missing");
    assert.equal(data.skill_tree, null);
  } finally {
    mock.server.close();
  }
});

test("getGrowth：observation 失败 → unavailable；channels 非数组 → bad_payload", async () => {
  const mock = await startMock((req, res) => {
    if (mock.badShape) return json(res, 200, { schema: "x", channels: {} });
    json(res, 500, { ok: false });
  });
  try {
    const env = { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` };
    const down = await bridge.getGrowth({ env });
    assert.equal(down.state, "unavailable");
    assert.equal(down.reason, "http_500");

    mock.badShape = true;
    const bad = await bridge.getGrowth({ env });
    assert.equal(bad.state, "unavailable");
    assert.equal(bad.reason, "bad_payload");
  } finally {
    mock.server.close();
  }
});

test("getGrowth：通道 warming 且 value=null → connected 但全 null（原样透传，不补 0）", async () => {
  const mock = await startMock((req, res) =>
    json(res, 200, {
      channels: [{ id: "growth", status: "warming", value: null, empty_reason: "warming", freshness: { tier: "partial", age_sec: 0 } }],
    }),
  );
  try {
    const data = await bridge.getGrowth({ env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(data.ok, true);
    assert.equal(data.channel.status, "warming");
    assert.equal(data.channel.empty_reason, "warming");
    assert.equal(data.skill_tree, null);
    assert.equal(data.thinking, null);
    assert.equal(data.context_gain, null);
    assert.equal(data.evolution, null);
  } finally {
    mock.server.close();
  }
});

test("getGrowth：disabled 零请求；坏 JSON → invalid_json", async () => {
  const mock = await startMock((req, res) => {
    if (mock.broken) {
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end("{broken");
      return;
    }
    json(res, 200, OBSERVATION);
  });
  try {
    const env = { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` };
    const before = mock.calls.length;
    const off = await bridge.getGrowth({ env: { ...env, PET_EMBODIMENT: "off" } });
    assert.equal(off.state, "disabled");
    assert.equal(off.skill_tree, null);
    assert.equal(mock.calls.length, before, "disabled 不得发请求");

    mock.broken = true;
    const bad = await bridge.getGrowth({ env });
    assert.equal(bad.state, "unavailable");
    assert.equal(bad.reason, "invalid_json");
  } finally {
    mock.server.close();
  }
});

test("getSnapshot：capabilities.growth 汇总（channel_status/技能树/思维节点/clarity）", async () => {
  const mock = await startMock((req, res) => {
    const send = (payload) => json(res, 200, payload);
    if (req.url.startsWith("/api/king/outbox")) return send({ ok: true, items: [], counts: { raw_unread: 0, visible_unread: 0, archived_unread: 0 } });
    if (req.url === "/api/dawangshan/skyeye") return send({ governance: { score: 90, passed: 1, failed: 0, total: 1 }, nine_chains: { a: { score: 1, blind: false } } });
    if (req.url === "/api/dawangshan/vitals") return send({ ecg: { bpm: 60, rhythm: "normal" }, freshness: { freshness_tier: "fresh" } });
    if (req.url === "/api/dawangshan/evolution/pending") return send({ ok: true, pending_count: 0, pending: [] });
    if (req.url === "/api/dawangshan/mind-full") return send({ unfulfilled_promises: { count: 0, items: [] }, fork_awareness: { peer_count: 0, peers: [] } });
    if (req.url === "/api/dawangshan/session-memory") return send({ date: "2026-12-23", total: 0, entries: [] });
    if (req.url === "/api/dawangshan/evolution/loop-status") return send({ loop_health: { overall: "healthy", active_count: 9, total_stages: 9, completeness_pct: 100 } });
    if (req.url === "/api/dawangshan/evolution/stats") return send({ total: 1, pending: 0, applied: 0 });
    if (req.url === "/api/dawangshan/evolution-timeline") return send({ total: 0, events: [] });
    if (req.url === "/api/siqqis/observation") return send(OBSERVATION);
    json(res, 404, { ok: false });
  });
  try {
    const snap = await bridge.getSnapshot({ env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(snap.state, "connected");
    assert.deepEqual(snap.capabilities.growth, {
      available: true,
      reason: null,
      channel_status: "measured",
      skill_tree_score: 41.5,
      thinking_nodes: 18,
      clarity_score: 0.857,
    });
  } finally {
    mock.server.close();
  }
});
