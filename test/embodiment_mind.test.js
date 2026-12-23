"use strict";
// 具身桥 W4 契约测试：记忆/会话（session-memory + mind-full 只读），字段级降级与诚实缺测。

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

const MIND_FULL = {
  context_utilization: {
    used_ratio: null,
    used_tokens_est: null,
    window_cap: null,
    data_source: "missing",
    quality: { status: "missing", reason: "host snapshot does not expose exact context usage" },
  },
  unfulfilled_promises: {
    count: 1,
    items: [{ id: "-", title: "task_contract 尚未 ready", kind: "question" }],
    data_source: "live",
  },
  mr_violations_recent: { count: 0, items: [], data_source: "empty" },
  identity_drift: {
    drift_index: 0.007,
    mirror_snapshot_age_sec: 294,
    selected_mirror: "mirror_opus_ccn",
    brief: "心跳 OK",
  },
  fork_awareness: {
    peer_count: 2,
    peers: [
      { sid: "afa6d164", agent: "nv-yao", last_seen_sec: 20 },
      { sid: "2b64f207", agent: "hu-mei-ren", last_seen_sec: 30 },
    ],
    stale_entries_count: 4,
  },
  generated_at: "2026-12-23T20:52:13+08:00",
};

const SESSION_EMPTY = {
  date: "2026-12-23",
  entries: [],
  total: 0,
  empty_reason: "no_data_yet",
  empty_message_cn: "docs/_cursor_session/2026-12-23.md 尚未生成",
};

const SESSION_WITH_ENTRY = {
  date: "2026-12-23",
  total: 1,
  entries: [{ time: "20:30", summary: "W4 落地", agent: "hu-mei-ren", status: "success", files: "index.html" }],
};

test("getMind 连通：归一 session + mind（承诺/漂移/并行会话/缺测 context）", async () => {
  const mock = await startMock((req, res) => {
    if (req.url === "/api/dawangshan/mind-full") return json(res, 200, MIND_FULL);
    if (req.url === "/api/dawangshan/session-memory") return json(res, 200, SESSION_EMPTY);
    json(res, 404, { ok: false });
  });
  try {
    const data = await bridge.getMind({ env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(data.ok, true);
    assert.equal(data.schema, "siqqis.pet.mind.v1");
    assert.equal(data.state, "connected");
    assert.equal(data.reason, null);
    assert.deepEqual(data.session, {
      date: "2026-12-23",
      total: 0,
      entries: [],
      empty_reason: "no_data_yet",
      empty_message: "docs/_cursor_session/2026-12-23.md 尚未生成",
    });
    assert.equal(data.session_reason, null);
    assert.equal(data.mind.generated_at, "2026-12-23T20:52:13+08:00");
    assert.deepEqual(data.mind.context, {
      used_ratio: null,
      used_tokens_est: null,
      window_cap: null,
      quality_status: "missing",
      data_source: "missing",
    });
    assert.deepEqual(data.mind.promises, {
      count: 1,
      items: [{ id: "-", title: "task_contract 尚未 ready", kind: "question" }],
    });
    assert.deepEqual(data.mind.violations, { count: 0, items: [] });
    assert.deepEqual(data.mind.drift, {
      index: 0.007,
      mirror_age_sec: 294,
      mirror: "mirror_opus_ccn",
      brief: "心跳 OK",
    });
    assert.deepEqual(data.mind.peers, {
      count: 2,
      stale: 4,
      items: [
        { sid: "afa6d164", agent: "nv-yao", last_seen_sec: 20 },
        { sid: "2b64f207", agent: "hu-mei-ren", last_seen_sec: 30 },
      ],
    });
    assert.equal(mock.calls.length, 2);
  } finally {
    mock.server.close();
  }
});

test("getMind：session 有条目时原样透传（最多 30 条）", async () => {
  const mock = await startMock((req, res) => {
    if (req.url === "/api/dawangshan/mind-full") return json(res, 200, MIND_FULL);
    if (req.url === "/api/dawangshan/session-memory") return json(res, 200, SESSION_WITH_ENTRY);
    json(res, 404, { ok: false });
  });
  try {
    const data = await bridge.getMind({ env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(data.session.total, 1);
    assert.deepEqual(data.session.entries[0], {
      time: "20:30",
      summary: "W4 落地",
      agent: "hu-mei-ren",
      status: "success",
      files: "index.html",
    });
    assert.equal(data.session.empty_reason, null);
    assert.equal(data.session.empty_message, null);
  } finally {
    mock.server.close();
  }
});

test("getMind：mind-full 失败 → unavailable 全 null（不拿 session 单边撑绿）", async () => {
  const mock = await startMock((req, res) => {
    if (req.url === "/api/dawangshan/mind-full") return json(res, 500, { ok: false });
    if (req.url === "/api/dawangshan/session-memory") return json(res, 200, SESSION_WITH_ENTRY);
    json(res, 404, { ok: false });
  });
  try {
    const data = await bridge.getMind({ env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(data.ok, false);
    assert.equal(data.state, "unavailable");
    assert.equal(data.reason, "http_500");
    assert.equal(data.session, null);
    assert.equal(data.mind, null);
  } finally {
    mock.server.close();
  }
});

test("getMind：session 失败 → 主状态 connected，session=null + session_reason", async () => {
  const mock = await startMock((req, res) => {
    if (req.url === "/api/dawangshan/mind-full") return json(res, 200, MIND_FULL);
    if (req.url === "/api/dawangshan/session-memory") return json(res, 503, { ok: false });
    json(res, 404, { ok: false });
  });
  try {
    const data = await bridge.getMind({ env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(data.ok, true);
    assert.equal(data.state, "connected");
    assert.equal(data.session, null);
    assert.equal(data.session_reason, "http_503");
    assert.ok(data.mind && data.mind.promises.count === 1);
  } finally {
    mock.server.close();
  }
});

test("getMind：disabled 零请求；坏 JSON → unavailable invalid_json", async () => {
  const mock = await startMock((req, res) => {
    if (req.url === "/api/dawangshan/mind-full" && mock.broken) {
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end("{not-json");
      return;
    }
    if (req.url === "/api/dawangshan/mind-full") return json(res, 200, MIND_FULL);
    return json(res, 200, SESSION_EMPTY);
  });
  try {
    const env = { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` };
    const before = mock.calls.length;
    const off = await bridge.getMind({ env: { ...env, PET_EMBODIMENT: "off" } });
    assert.equal(off.state, "disabled");
    assert.equal(off.mind, null);
    assert.equal(mock.calls.length, before, "disabled 不得发请求");

    mock.broken = true;
    const bad = await bridge.getMind({ env });
    assert.equal(bad.state, "unavailable");
    assert.equal(bad.reason, "invalid_json");
  } finally {
    mock.server.close();
  }
});

test("getSnapshot：capabilities.mind 汇总（promises/peers/session_total）", async () => {
  const mock = await startMock((req, res) => {
    if (req.url.startsWith("/api/king/outbox")) return json(res, 200, { ok: true, items: [], counts: { raw_unread: 0, visible_unread: 0, archived_unread: 0 } });
    if (req.url === "/api/dawangshan/skyeye") return json(res, 200, { governance: { score: 90, passed: 1, failed: 0, total: 1 }, nine_chains: { a: { score: 1, blind: false } } });
    if (req.url === "/api/dawangshan/vitals") return json(res, 200, { ecg: { bpm: 60, rhythm: "normal" }, freshness: { freshness_tier: "fresh" } });
    if (req.url === "/api/dawangshan/evolution/pending") return json(res, 200, { ok: true, pending_count: 0, pending: [] });
    if (req.url === "/api/dawangshan/mind-full") return json(res, 200, MIND_FULL);
    if (req.url === "/api/dawangshan/session-memory") return json(res, 200, SESSION_EMPTY);
    json(res, 404, { ok: false });
  });
  try {
    const snap = await bridge.getSnapshot({ env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(snap.state, "connected");
    assert.deepEqual(snap.capabilities.mind, {
      available: true,
      reason: null,
      promises_count: 1,
      peers_count: 2,
      session_total: 0,
    });
  } finally {
    mock.server.close();
  }
});
