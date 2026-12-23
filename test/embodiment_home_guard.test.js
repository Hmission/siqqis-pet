"use strict";
// 具身桥 W8 契约测试：家门防壁（攻性防壁 · 家门态势，只读摘要）+ 暴露面收口（快照不含 mind/evolution）。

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

const FIREWALL_UNKNOWN = {
  schema: "aios.firewall.situation.v1",
  verdict: "unknown",
  security_verdict: "unknown",
  summary_cn: "攻性防壁 · 未知",
  posture_level: "off",
  posture: "all_disabled",
  layers_on: 0,
  layers_total: 8,
  live_on: 0,
  stranger_attempts: { honey_triggered: 0, honey_triggered_24h: 0, data_quality: "ok", window: "sampled_tail_24h" },
  emergency_state: { kill_signal_active: false, env_master_off: false, signal_mtime: null, data_quality: "ok" },
  control: { available: false, reason: "admin_token_not_configured" },
  external_edge: { status: "unknown", reason: "nginx_frpc_not_observed_by_this_process" },
};

test("getHomeGuard 连通：firewall/situation → 摘要子集归一", async () => {
  const mock = await startMock((req, res) => {
    if (req.url === "/api/dawangshan/firewall/situation") return json(res, 200, FIREWALL_UNKNOWN);
    json(res, 404, { ok: false });
  });
  try {
    const data = await bridge.getHomeGuard({ env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(data.ok, true);
    assert.equal(data.schema, "siqqis.pet.home_guard.v1");
    assert.equal(data.state, "connected");
    assert.equal(data.verdict, "unknown");
    assert.equal(data.summary, "攻性防壁 · 未知");
    assert.equal(data.posture_level, "off");
    assert.equal(data.layers_on, 0);
    assert.equal(data.layers_total, 8);
    assert.equal(data.live_on, 0);
    assert.equal(data.honey_triggered_24h, 0);
    assert.equal(data.data_quality, "ok");
    assert.deepEqual(data.emergency, { kill_signal_active: false, env_master_off: false });
    assert.deepEqual(data.control, { available: false, reason: "admin_token_not_configured" });
    assert.deepEqual(data.external_edge, { status: "unknown", reason: "nginx_frpc_not_observed_by_this_process" });
    assert.equal(mock.calls.length, 1);
  } finally {
    mock.server.close();
  }
});

test("getHomeGuard：verdict=quiet 正常透传；缺字段为 null 不补 0", async () => {
  const mock = await startMock((req, res) =>
    json(res, 200, { schema: "aios.firewall.situation.v1", verdict: "quiet", summary_cn: "攻性防壁 · 安静" }),
  );
  try {
    const data = await bridge.getHomeGuard({ env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(data.ok, true);
    assert.equal(data.verdict, "quiet");
    assert.equal(data.summary, "攻性防壁 · 安静");
    assert.equal(data.posture_level, null);
    assert.equal(data.layers_on, null);
    assert.equal(data.honey_triggered_24h, null);
    assert.equal(data.emergency, null);
    assert.equal(data.control, null);
    assert.equal(data.external_edge, null);
  } finally {
    mock.server.close();
  }
});

test("getHomeGuard：非对象/缺 schema → bad_payload；500 → http_500；disabled 零请求", async () => {
  const mock = await startMock((req, res) => {
    if (mock.badShape) return json(res, 200, { verdict: "unknown" });
    if (mock.boom) return json(res, 500, { ok: false });
    json(res, 200, FIREWALL_UNKNOWN);
  });
  try {
    const env = { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` };
    const before = mock.calls.length;
    const off = await bridge.getHomeGuard({ env: { ...env, PET_EMBODIMENT: "off" } });
    assert.equal(off.state, "disabled");
    assert.equal(off.verdict, null);
    assert.equal(mock.calls.length, before, "disabled 不得发请求");

    mock.badShape = true;
    const bad = await bridge.getHomeGuard({ env });
    assert.equal(bad.state, "unavailable");
    assert.equal(bad.reason, "bad_payload");

    mock.badShape = false;
    mock.boom = true;
    const down = await bridge.getHomeGuard({ env });
    assert.equal(down.state, "unavailable");
    assert.equal(down.reason, "http_500");
  } finally {
    mock.server.close();
  }
});

test("getSnapshot：capabilities.home_guard 摘要；且不含已撤下的 mind/evolution", async () => {
  const mock = await startMock((req, res) => {
    const send = (payload) => json(res, 200, payload);
    if (req.url.startsWith("/api/king/outbox")) return send({ ok: true, items: [], counts: { raw_unread: 0, visible_unread: 0, archived_unread: 0 } });
    if (req.url === "/api/dawangshan/skyeye") return send({ governance: { score: 90, passed: 1, failed: 0, total: 1 }, nine_chains: { a: { score: 1, blind: false } } });
    if (req.url === "/api/dawangshan/vitals") return send({ ecg: { bpm: 60, rhythm: "normal" }, freshness: { freshness_tier: "fresh" } });
    if (req.url === "/api/dawangshan/evolution/pending") return send({ ok: true, pending_count: 0, pending: [] });
    if (req.url === "/api/siqqis/observation") return send({ channels: [{ id: "growth", status: "measured", value: {} }] });
    if (req.url === "/api/dawangshan/firewall/situation") return send(FIREWALL_UNKNOWN);
    json(res, 404, { ok: false });
  });
  try {
    const snap = await bridge.getSnapshot({ env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(snap.state, "connected");
    assert.deepEqual(snap.capabilities.home_guard, {
      available: true,
      reason: null,
      verdict: "unknown",
      summary: "攻性防壁 · 未知",
    });
    assert.equal("mind" in snap.capabilities, false, "已撤下的 mind 不应再出现在快照 capabilities");
    assert.equal("evolution" in snap.capabilities, false, "已撤下的 evolution 不应再出现在快照 capabilities");
    for (const name of ["getMind", "getEvolution"]) {
      assert.equal(typeof bridge[name], "undefined", `${name} 已随暴露面收口移除`);
    }
  } finally {
    mock.server.close();
  }
});
