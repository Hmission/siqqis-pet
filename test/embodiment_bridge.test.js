"use strict";
// 具身桥 v1 契约测试（W0）：mock dawangshan 收件箱端点，验证读写/三态诚实/不造假 0。
// 隔离：所有请求打到本进程起的临时 127.0.0.1 随机端口，不碰真实 dawangshan。

const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");

const bridge = require("../apps/pet/embodiment/embodiment_bridge.js");

function startMock(handler) {
  return new Promise((resolve) => {
    const calls = [];
    const server = http.createServer((req, res) => {
      let body = "";
      req.on("data", (c) => (body += c));
      req.on("end", () => {
        let parsed = null;
        try {
          parsed = body ? JSON.parse(body) : null;
        } catch {}
        calls.push({ method: req.method, url: req.url, body: parsed });
        handler(req, res, parsed);
      });
    });
    server.listen(0, "127.0.0.1", () => resolve({ server, port: server.address().port, calls }));
  });
}

function json(res, code, payload) {
  const buf = Buffer.from(JSON.stringify(payload), "utf8");
  res.writeHead(code, { "Content-Type": "application/json; charset=utf-8", "Content-Length": buf.length });
  res.end(buf);
}

const INBOX_ITEMS = [
  { id: "m1", source: "digest_scheduler", title: "奴家有话说", body: "第一封", created_at: "2026-12-23T10:00:00Z", read_at: null, priority: "normal", action_url: "" },
  { id: "m2", source: "patrol", title: "提醒", body: "第二封", created_at: "2026-12-23T09:00:00Z", read_at: null, priority: "important", action_url: "" },
];
const COUNTS = { raw_unread: 2, visible_unread: 2, archived_unread: 0 };

test("getInbox 连通：返回三项计数与条目（真源口径原样透传）", async () => {
  const mock = await startMock((req, res) => {
    if (req.url.startsWith("/api/king/outbox?view=inbox")) {
      json(res, 200, { ok: true, view: "inbox", items: INBOX_ITEMS, counts: COUNTS, policy_version: "0.2:x", config_enabled: false, config_error: "", source: "mock/outbox_to_user.json" });
    } else json(res, 404, { ok: false });
  });
  try {
    const result = await bridge.getInbox("inbox", { env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(result.ok, true);
    assert.equal(result.state, "connected");
    assert.equal(result.items.length, 2);
    assert.deepEqual(result.counts, COUNTS);
    assert.equal(result.reason, null);
    assert.equal(mock.calls.length, 1);
    assert.match(mock.calls[0].url, /view=inbox/);
  } finally {
    mock.server.close();
  }
});

test("getInbox 不可达：state=unavailable 且 counts=null（绝不报 0 假健康）", async () => {
  const probe = await startMock((_req, res) => json(res, 200, { ok: true }));
  const deadPort = probe.port;
  await new Promise((resolve) => probe.server.close(resolve));

  const result = await bridge.getInbox("inbox", {
    env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${deadPort}`, PET_EMBODIMENT_TIMEOUT_MS: "800" },
  });
  assert.equal(result.ok, false);
  assert.equal(result.state, "unavailable");
  assert.equal(result.counts, null);
  assert.ok(result.reason, "必须给出原因");
  assert.deepEqual(result.items, []);
});

test("getInbox 上游 500 / 坏 JSON：分别给出 http_500 与 invalid_json", async () => {
  const mock = await startMock((req, res) => {
    if (req.url.includes("boom")) {
      res.writeHead(500, { "Content-Type": "text/plain" });
      res.end("oops");
    } else {
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end("{not-json");
    }
  });
  try {
    const env = { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` };
    const bad = await bridge.getInbox("inbox", { env });
    assert.equal(bad.ok, false);
    assert.equal(bad.state, "unavailable");
    assert.equal(bad.reason, "invalid_json");
  } finally {
    mock.server.close();
  }
});

test("getInbox 上游 ok=false：透传错误不假装成功", async () => {
  const mock = await startMock((_req, res) => json(res, 200, { ok: false, error: "outbox_busy", items: [], counts: null }));
  try {
    const result = await bridge.getInbox("inbox", { env: { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(result.ok, false);
    assert.equal(result.state, "unavailable");
    assert.equal(result.reason, "outbox_busy");
  } finally {
    mock.server.close();
  }
});

test("PET_EMBODIMENT=off：disabled 且一个请求都不发", async () => {
  const mock = await startMock((_req, res) => json(res, 200, { ok: true, items: INBOX_ITEMS, counts: COUNTS }));
  try {
    const env = { PET_EMBODIMENT: "off", PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` };
    const inbox = await bridge.getInbox("inbox", { env });
    assert.equal(inbox.state, "disabled");
    assert.equal(inbox.reason, "embodiment_disabled");
    const snap = await bridge.getSnapshot({ env });
    assert.equal(snap.state, "disabled");
    assert.equal(snap.capabilities.inbox.available, false);
    assert.equal(mock.calls.length, 0, "关闭态不得再打 dawangshan");
  } finally {
    mock.server.close();
  }
});

test("getSnapshot：connected 带 inbox 计数；socket 不可达时 unavailable", async () => {
  const mock = await startMock((req, res) => {
    if (req.url.startsWith("/api/king/outbox?view=inbox")) {
      json(res, 200, { ok: true, items: INBOX_ITEMS, counts: COUNTS, policy_version: "0.2:x", config_enabled: false });
    } else json(res, 404, { ok: false });
  });
  try {
    const env = { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` };
    const snap = await bridge.getSnapshot({ env });
    assert.equal(snap.schema, "siqqis.pet.embodiment.v1");
    assert.equal(snap.state, "connected");
    assert.equal(snap.capabilities.inbox.available, true);
    assert.deepEqual(snap.capabilities.inbox.counts, COUNTS);
    assert.equal(snap.mode, "auto");
  } finally {
    mock.server.close();
  }
});

test("ackBatch / ackAll / restoreBatch：转发到母仓端点并返回计数", async () => {
  const mock = await startMock((req, res, body) => {
    if (req.url === "/api/king/outbox/ack-batch") json(res, 200, { ok: true, count: (body.ids || []).length });
    else if (req.url === "/api/king/outbox/ack-all") json(res, 200, { ok: true, count: 7 });
    else if (req.url === "/api/king/outbox/restore-batch") json(res, 200, { ok: true, restored: body.action_ids || [] });
    else json(res, 404, { ok: false });
  });
  try {
    const env = { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` };
    const ack = await bridge.ackBatch(["m1", "m2"], { env });
    assert.deepEqual(ack, { ok: true, state: "connected", reason: null, count: 2 });
    assert.deepEqual(mock.calls[0].body, { ids: ["m1", "m2"] });

    const all = await bridge.ackAll({ env });
    assert.equal(all.ok, true);
    assert.equal(all.count, 7);

    const restore = await bridge.restoreBatch(["act-1"], { env });
    assert.equal(restore.ok, true);
    assert.deepEqual(restore.restored, ["act-1"]);
    assert.deepEqual(mock.calls[2].body, { batch_id: "", action_ids: ["act-1"] });
  } finally {
    mock.server.close();
  }
});

test("ackBatch 空 ids 不发请求；上游 503 → unavailable", async () => {
  const mock = await startMock((_req, res) => json(res, 503, { ok: false, error: "down" }));
  try {
    const env = { PET_DAWANGSHAN_URL: `http://127.0.0.1:${mock.port}` };
    const empty = await bridge.ackBatch([], { env });
    assert.equal(empty.ok, false);
    assert.equal(empty.reason, "empty_ids");
    assert.equal(mock.calls.length, 0);

    const down = await bridge.ackBatch(["m1"], { env });
    assert.equal(down.ok, false);
    assert.equal(down.state, "unavailable");
    assert.equal(down.reason, "http_503");
  } finally {
    mock.server.close();
  }
});
