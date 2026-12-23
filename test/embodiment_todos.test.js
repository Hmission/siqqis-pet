"use strict";
// 具身桥 W3 契约测试：待办/审批（演化待决策）—— pending 归一 + accept/reject 转发 + 入参守卫 + 三态诚实。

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

const PENDING = {
  ok: true,
  pending_count: 2,
  pending: [
    {
      suggestion_id: "360fa7e1-aaaa",
      created_at: "2026-12-23T06:01:14+00:00",
      source: "starmap_drift",
      metrics_snapshot: { recommendation: "复查星图对齐报告" },
      parent_id: null,
      human_summary: "星图双向对齐：total_drifts=2",
      decision_level: "system",
      decision_label: "系统可自决",
    },
    {
      suggestion_id: "1c9c5390-bbbb",
      created_at: "2026-12-23T01:17:11+00:00",
      source: "rule_drift",
      metrics_snapshot: {},
      parent_id: null,
      human_summary: "规则漂移 1 处",
      decision_level: "king",
      decision_label: "需大王拍板",
    },
  ],
};

test("getTodos 连通：pending 归一为固定子集", async () => {
  const mock = await startMock((req, res) => {
    if (req.url === "/api/dawangshan/evolution/pending") return json(res, 200, PENDING);
    json(res, 404, { ok: false });
  });
  try {
    const data = await bridge.getTodos({ env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(data.ok, true);
    assert.equal(data.schema, "siqqis.pet.todos.v1");
    assert.equal(data.state, "connected");
    assert.equal(data.pending_count, 2);
    assert.equal(data.items.length, 2);
    assert.deepEqual(data.items[0], {
      id: "360fa7e1-aaaa",
      summary: "星图双向对齐：total_drifts=2",
      source: "starmap_drift",
      created_at: "2026-12-23T06:01:14+00:00",
      decision_level: "system",
      decision_label: "系统可自决",
      recommendation: "复查星图对齐报告",
    });
    assert.equal(data.items[1].recommendation, "");
    assert.equal(data.items[1].decision_label, "需大王拍板");
  } finally {
    mock.server.close();
  }
});

test("getTodos：上游 ok=false 透传错误；pending 非数组 → bad_payload；disabled 零请求", async () => {
  const mock = await startMock((req, res) => {
    if (req.url.includes("")) {
      // 由 mode 变量控制见下
    }
    if (mock.bad) return json(res, 200, { ok: true, pending: "oops" });
    return json(res, 200, { ok: false, error: "lineage_busy" });
  });
  try {
    const env = { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` };
    const err = await bridge.getTodos({ env });
    assert.equal(err.ok, false);
    assert.equal(err.state, "unavailable");
    assert.equal(err.reason, "lineage_busy");
    assert.equal(err.pending_count, null);
    assert.deepEqual(err.items, []);

    mock.bad = true;
    const bad = await bridge.getTodos({ env });
    assert.equal(bad.state, "unavailable");
    assert.equal(bad.reason, "bad_payload");

    const before = mock.calls.length;
    const off = await bridge.getTodos({ env: { ...env, PET_EMBODIMENT: "off" } });
    assert.equal(off.state, "disabled");
    assert.equal(off.reason, "embodiment_disabled");
    assert.equal(mock.calls.length, before, "disabled 不得发请求");
  } finally {
    mock.server.close();
  }
});

test("decideSuggestion：accept / reject 转发到母仓路径", async () => {
  const mock = await startMock((req, res) => {
    const m = req.url.match(/^\/api\/dawangshan\/evolution\/(accept|reject)\/(.+)$/);
    if (m && req.method === "POST") {
      return json(res, 200, { ok: true, action: m[1], suggestion_id: decodeURIComponent(m[2]) });
    }
    json(res, 404, { ok: false });
  });
  try {
    const env = { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` };
    const acc = await bridge.decideSuggestion("360fa7e1-aaaa", "accept", { env });
    assert.equal(acc.ok, true);
    assert.equal(acc.action, "accept");
    assert.equal(acc.suggestion_id, "360fa7e1-aaaa");
    assert.equal(mock.calls[0].method, "POST");
    assert.equal(mock.calls[0].url, "/api/dawangshan/evolution/accept/360fa7e1-aaaa");

    const rej = await bridge.decideSuggestion("1c9c5390-bbbb", "reject", { env });
    assert.equal(rej.ok, true);
    assert.equal(rej.action, "reject");
    assert.equal(mock.calls[1].url, "/api/dawangshan/evolution/reject/1c9c5390-bbbb");
  } finally {
    mock.server.close();
  }
});

test("decideSuggestion：非法 id / 非法 action 不发请求；上游 ok=false / 500 诚实失败", async () => {
  const mock = await startMock((req, res) => {
    if (req.url.includes("bad-upstream")) return json(res, 200, { ok: false, error: "not_found" });
    json(res, 500, { ok: false });
  });
  try {
    const env = { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` };
    for (const badId of ["", "../etc", "id with space", "a".repeat(81), "x/y"]) {
      const r = await bridge.decideSuggestion(badId, "accept", { env });
      assert.equal(r.ok, false);
      assert.equal(r.reason, "invalid_id", `bad id should be rejected: ${badId}`);
    }
    const badAct = await bridge.decideSuggestion("360fa7e1-aaaa", "apply", { env });
    assert.equal(badAct.ok, false);
    assert.equal(badAct.reason, "invalid_action");
    assert.equal(mock.calls.length, 0, "非法入参不得发任何请求");

    const up = await bridge.decideSuggestion("bad-upstream", "accept", { env });
    assert.equal(up.ok, false);
    assert.equal(up.state, "connected");
    assert.equal(up.reason, "not_found");

    const boom = await bridge.decideSuggestion("x1", "reject", { env });
    assert.equal(boom.ok, false);
    assert.equal(boom.state, "unavailable");
    assert.equal(boom.reason, "http_500");
  } finally {
    mock.server.close();
  }
});

test("getSnapshot：capabilities.todos 汇总 pending_count", async () => {
  const mock = await startMock((req, res) => {
    if (req.url.startsWith("/api/king/outbox")) return json(res, 200, { ok: true, items: [], counts: { raw_unread: 0, visible_unread: 0, archived_unread: 0 } });
    if (req.url === "/api/dawangshan/skyeye") return json(res, 200, { governance: { score: 90, passed: 1, failed: 0, total: 1 }, nine_chains: { a: { score: 1, blind: false } } });
    if (req.url === "/api/dawangshan/vitals") return json(res, 200, { ecg: { bpm: 60, rhythm: "normal" }, freshness: { freshness_tier: "fresh" } });
    if (req.url === "/api/dawangshan/evolution/pending") return json(res, 200, PENDING);
    json(res, 404, { ok: false });
  });
  try {
    const snap = await bridge.getSnapshot({ env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(snap.state, "connected");
    assert.deepEqual(snap.capabilities.todos, { available: true, reason: null, pending_count: 2 });
  } finally {
    mock.server.close();
  }
});
