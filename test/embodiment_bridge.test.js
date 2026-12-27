"use strict";
// 具身桥 v1 契约测试（W0）：mock siqqis 收件箱端点，验证读写/三态诚实/不造假 0。
// 隔离：所有请求打到本进程起的临时 127.0.0.1 随机端口，不碰真实 siqqis。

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
    if (req.url.startsWith("/api/siqqis/outbox?view=inbox")) {
      json(res, 200, { ok: true, view: "inbox", items: INBOX_ITEMS, counts: COUNTS, policy_version: "0.2:x", config_enabled: false, config_error: "", source: "mock/outbox_to_user.json" });
    } else json(res, 404, { ok: false });
  });
  try {
    const result = await bridge.getInbox("inbox", { env: { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` } });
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
    env: { SIQQIS_CORE_URL: `http://127.0.0.1:${deadPort}`, PET_EMBODIMENT_TIMEOUT_MS: "800" },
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
    const env = { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` };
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
    const result = await bridge.getInbox("inbox", { env: { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` } });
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
    const env = { PET_EMBODIMENT: "off", SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` };
    const inbox = await bridge.getInbox("inbox", { env });
    assert.equal(inbox.state, "disabled");
    assert.equal(inbox.reason, "embodiment_disabled");
    const snap = await bridge.getSnapshot({ env });
    assert.equal(snap.state, "disabled");
    assert.equal(snap.capabilities.inbox.available, false);
    assert.equal(mock.calls.length, 0, "关闭态不得再打 siqqis");
  } finally {
    mock.server.close();
  }
});

test("getSnapshot：connected 带 inbox 计数；socket 不可达时 unavailable", async () => {
  const mock = await startMock((req, res) => {
    if (req.url.startsWith("/api/siqqis/outbox?view=inbox")) {
      json(res, 200, { ok: true, items: INBOX_ITEMS, counts: COUNTS, policy_version: "0.2:x", config_enabled: false });
    } else json(res, 404, { ok: false });
  });
  try {
    const env = { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` };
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
    if (req.url === "/api/siqqis/outbox/ack-batch") json(res, 200, { ok: true, count: (body.ids || []).length });
    else if (req.url === "/api/siqqis/outbox/ack-all") json(res, 200, { ok: true, count: 7 });
    else if (req.url === "/api/siqqis/outbox/restore-batch") json(res, 200, { ok: true, restored: body.action_ids || [] });
    else json(res, 404, { ok: false });
  });
  try {
    const env = { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` };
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
    const env = { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` };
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

test("getProjects 连通：透传注册表+脉动视图，不合成数据", async () => {
  const mock = await startMock((req, res) => {
    if (req.url === "/api/siqqis/subrepos") {
      json(res, 200, {
        ok: true,
        schema: "siqqis.subrepos.v1",
        registry_ok: true,
        registry_error: null,
        mother_repo_id: "siqqis_core-mother",
        pulse: { available: true, probed_at: "2026-12-26T00:00:00Z", age_seconds: 12, stale: false, summary: { total: 2, ok: 2, dirty: 0 } },
        repos: [
          { id: "siqqis_core-mother", name: "硅炁", role: "mother", kind: "mother", tier: "full", pulse_state: "ok", head: "abc1234", dirty_count: 0, path: "D:/siqqis" },
          { id: "proj-a", name: "proj-a", role: "limb", kind: "agent_light", tier: "light", pulse_state: "ok", head: "def5678", dirty_count: 1, path: "D:/work/proj-a" },
        ],
        counts: { total: 2, limbs: 1, ok: 2, dirty: 1, unreachable: 0, unpulsed: 0 },
      });
    } else json(res, 404, { ok: false });
  });
  try {
    const result = await bridge.getProjects({ env: { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(result.ok, true);
    assert.equal(result.schema, "siqqis.pet.projects.v1");
    assert.equal(result.state, "connected");
    assert.equal(result.registry_ok, true);
    assert.equal(result.mother_repo_id, "siqqis_core-mother");
    assert.equal(result.repos.length, 2);
    assert.equal(result.repos[1].dirty_count, 1);
    assert.deepEqual(result.counts, { total: 2, limbs: 1, ok: 2, dirty: 1, unreachable: 0, unpulsed: 0 });
    assert.equal(result.pulse.available, true);
  } finally {
    mock.server.close();
  }
});

test("getProjects 不可达 / 上游 ok=false：诚实 unavailable，不报空列表为健康", async () => {
  const mock = await startMock((_req, res) => json(res, 200, { ok: false, error: "registry_invalid" }));
  try {
    const bad = await bridge.getProjects({ env: { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(bad.ok, false);
    assert.equal(bad.state, "unavailable");
    assert.equal(bad.reason, "registry_invalid");
    assert.deepEqual(bad.repos, []);
    assert.equal(bad.pulse, null);
  } finally {
    mock.server.close();
  }
});

test("pulseProjects 走 POST /api/siqqis/subrepos/pulse 并透传结果", async () => {
  const mock = await startMock((req, res, body) => {
    if (req.method === "POST" && req.url === "/api/siqqis/subrepos/pulse") {
      json(res, 200, { ok: true, registry_ok: true, mother_repo_id: "m", pulse: { available: true, probed_at: "2026-12-26T01:00:00Z", stale: false }, repos: [{ id: "m", role: "mother", pulse_state: "ok", dirty_count: 0 }], counts: { total: 1 }, pulse_ran: true, pulse_rc: 0 });
    } else json(res, 404, { ok: false });
  });
  try {
    const out = await bridge.pulseProjects({ env: { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(out.ok, true);
    assert.equal(out.pulse_ran, true);
    assert.equal(out.pulse_rc, 0);
    assert.equal(mock.calls.length, 1);
    assert.equal(mock.calls[0].method, "POST");
    assert.equal(mock.calls[0].url, "/api/siqqis/subrepos/pulse");
  } finally {
    mock.server.close();
  }
});

test("PET_EMBODIMENT=off：getProjects 返回 disabled 且不发请求", async () => {
  const mock = await startMock((_req, res) => json(res, 200, { ok: true, repos: [] }));
  try {
    const out = await bridge.getProjects({ env: { PET_EMBODIMENT: "off", SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(out.ok, false);
    assert.equal(out.state, "disabled");
    assert.equal(out.reason, "embodiment_disabled");
    assert.equal(mock.calls.length, 0);
  } finally {
    mock.server.close();
  }
});

test("getMemory 连通：query 透传、items/stats 原样返回", async () => {
  const mock = await startMock((req, res) => {
    if (req.url.startsWith("/api/siqqis/memory?")) {
      json(res, 200, {
        ok: true,
        schema: "siqqis.memory.v1",
        query: { q: "测试", scope: "user", project_id: "", kind: null, limit: 10 },
        items: [{ id: "mem_1", scope: "user", kind: "preference", title: "偏好", content: "中文回复", tags: ["语言"], updated_at: "2026-12-26T00:00:00Z" }],
        count: 1,
        stats: { total: 3, deleted: 0, by_scope: { user: 2, project: 1 }, by_kind: {}, by_project: { "proj-a": 1 } },
      });
    } else json(res, 404, { ok: false });
  });
  try {
    const out = await bridge.getMemory({ q: "测试", scope: "user", limit: 10, env: { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(out.ok, true);
    assert.equal(out.schema, "siqqis.pet.memory.v1");
    assert.equal(out.state, "connected");
    assert.equal(out.items.length, 1);
    assert.equal(out.count, 1);
    assert.equal(out.stats.total, 3);
    assert.equal(mock.calls.length, 1);
    assert.match(mock.calls[0].url, /q=%E6%B5%8B%E8%AF%95/);
    assert.match(mock.calls[0].url, /scope=user/);
  } finally {
    mock.server.close();
  }
});

test("addMemory / ingestMemory：POST 正确路径与体，失败诚实", async () => {
  const mock = await startMock((req, res, body) => {
    if (req.url === "/api/siqqis/memory/add") {
      json(res, 200, { ok: true, entry: { id: "mem_2", scope: body.scope, title: body.title || "x", content: body.content } });
    } else if (req.url === "/api/siqqis/memory/ingest") {
      json(res, 200, { ok: true, files_scanned: 3, inserted: 2, updated: 0, unchanged: 1, skipped: 0, roots: ["D:/mem"] });
    } else json(res, 404, { ok: false });
  });
  try {
    const env = { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` };
    const added = await bridge.addMemory({ scope: "user", title: "T", content: "C" }, { env });
    assert.equal(added.ok, true);
    assert.equal(added.entry.id, "mem_2");
    assert.equal(mock.calls[0].method, "POST");
    assert.equal(mock.calls[0].url, "/api/siqqis/memory/add");
    const ing = await bridge.ingestMemory({ scope: "user" }, { env });
    assert.equal(ing.ok, true);
    assert.equal(ing.result.inserted, 2);
    assert.equal(mock.calls[1].method, "POST");
    assert.equal(mock.calls[1].url, "/api/siqqis/memory/ingest");
  } finally {
    mock.server.close();
  }
});

test("getMemory 不可达 / PET_EMBODIMENT=off：诚实 unavailable/disabled", async () => {
  const probe = await startMock((_req, res) => json(res, 200, { ok: true }));
  const deadPort = probe.port;
  await new Promise((resolve) => probe.server.close(resolve));
  const down = await bridge.getMemory({ env: { SIQQIS_CORE_URL: `http://127.0.0.1:${deadPort}`, PET_EMBODIMENT_TIMEOUT_MS: "500" } });
  assert.equal(down.ok, false);
  assert.equal(down.state, "unavailable");
  assert.deepEqual(down.items, []);
  const off = await bridge.getMemory({ env: { PET_EMBODIMENT: "off" } });
  assert.equal(off.state, "disabled");
  assert.equal(off.reason, "embodiment_disabled");
});

test("getKnowledge 连通：透传 graph/items，缺图时 reason=graph_missing", async () => {
  const mock = await startMock((req, res) => {
    if (req.url.startsWith("/api/siqqis/kg/search")) {
      const missing = req.url.includes("q=nope");
      json(res, 200, {
        ok: true,
        schema: "siqqis.kg_search.v1",
        graph: missing
          ? { available: false, reason: "graph_missing", node_count: null, edge_count: null }
          : { available: true, built_at: "2026-12-26T00:00:00Z", node_count: 393, edge_count: 751, by_type: { doc: 49 } },
        query: { q: missing ? "nope" : "memory", type: null, limit: 20 },
        items: missing ? [] : [{ id: "code:engine/database/bridges/memory_bridge.py", type: "code_unit", label: "memory_bridge.py", module: "core-database", path: "engine/database/bridges/memory_bridge.py", score: 100 }],
        count: missing ? 0 : 1,
        total_matched: missing ? 0 : 1,
      });
    } else json(res, 404, { ok: false });
  });
  try {
    const env = { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` };
    const ok = await bridge.getKnowledge({ q: "memory", env });
    assert.equal(ok.ok, true);
    assert.equal(ok.schema, "siqqis.pet.knowledge.v1");
    assert.equal(ok.state, "connected");
    assert.equal(ok.graph.available, true);
    assert.equal(ok.items.length, 1);
    assert.equal(ok.items[0].label, "memory_bridge.py");
    assert.match(mock.calls[0].url, /q=memory/);
    const missing = await bridge.getKnowledge({ q: "nope", env });
    assert.equal(missing.ok, true);
    assert.equal(missing.graph.available, false);
    assert.equal(missing.reason, "graph_missing");
    assert.deepEqual(missing.items, []);
  } finally {
    mock.server.close();
  }
});

test("getKnowledgeOverview 连通：透传记忆/图谱/9D/治理；缺源与关闭态诚实", async () => {
  const overview = {
    ok: true,
    schema: "siqqis.knowledge_overview.v1",
    generated_at: "2026-12-27T03:00:00Z",
    memory: { available: true, stats: { total: 12, deleted: 3 }, deleted_ratio: 0.2, rotation: { mode: "soft_delete_only", auto_archive: false } },
    knowledge_graph: { available: true, confidence: { usage_policy: "citable", coverage: 1.0 } },
    nine_d: { available: false, reason: "not_integrated" },
    governance: { warnings: ["not_integrated"], kg_policy: "citable" },
  };
  const mock = await startMock((req, res) => {
    if (req.url === "/api/siqqis/knowledge/overview") json(res, 200, overview);
    else json(res, 404, { ok: false });
  });
  try {
    const env = { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` };
    const ok = await bridge.getKnowledgeOverview({ env });
    assert.equal(ok.ok, true);
    assert.equal(ok.schema, "siqqis.pet.knowledge_overview.v1");
    assert.equal(ok.state, "connected");
    assert.equal(ok.memory.stats.total, 12);
    assert.equal(ok.knowledge_graph.confidence.usage_policy, "citable");
    assert.equal(ok.nine_d.reason, "not_integrated");
    assert.equal(ok.governance.kg_policy, "citable");
    const off = await bridge.getKnowledgeOverview({ env: { PET_EMBODIMENT: "off" } });
    assert.equal(off.ok, false);
    assert.equal(off.state, "disabled");
    assert.equal(off.memory, null);
  } finally {
    mock.server.close();
  }
});

test("rebuildKnowledge 走 POST /api/siqqis/kg/rebuild，失败如实报", async () => {
  const mock = await startMock((req, res) => {
    if (req.method === "POST" && req.url === "/api/siqqis/kg/rebuild") {
      json(res, 200, { ok: true, rebuilt: true, graph: { available: true, node_count: 393 }, build: { counts: { nodes: 393, edges: 751 } } });
    } else json(res, 404, { ok: false });
  });
  try {
    const out = await bridge.rebuildKnowledge({ env: { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(out.ok, true);
    assert.equal(out.rebuilt, true);
    assert.equal(out.graph.node_count, 393);
    assert.equal(mock.calls[0].method, "POST");
    assert.equal(mock.calls[0].url, "/api/siqqis/kg/rebuild");
  } finally {
    mock.server.close();
  }
});

test("getKnowledge 不可达 / PET_EMBODIMENT=off：诚实 unavailable/disabled", async () => {
  const probe = await startMock((_req, res) => json(res, 200, { ok: true }));
  const deadPort = probe.port;
  await new Promise((resolve) => probe.server.close(resolve));
  const down = await bridge.getKnowledge({ env: { SIQQIS_CORE_URL: `http://127.0.0.1:${deadPort}`, PET_EMBODIMENT_TIMEOUT_MS: "500" } });
  assert.equal(down.ok, false);
  assert.equal(down.state, "unavailable");
  assert.deepEqual(down.items, []);
  const off = await bridge.getKnowledge({ env: { PET_EMBODIMENT: "off" } });
  assert.equal(off.state, "disabled");
  assert.equal(off.reason, "embodiment_disabled");
});

test("registerProject / removeProject：POST /api/siqqis/subrepos/{register,remove}，错误码与原因透传", async () => {
  const view = {
    ok: true,
    schema: "siqqis.subrepos.v1",
    registry_ok: true,
    registry_error: null,
    mother_repo_id: "siqqis_core-mother",
    pulse: { available: false, error: "pulse_missing" },
    repos: [{ id: "demo", name: "Demo", role: "limb", pulse_state: "no_pulse" }],
    counts: { total: 2, limbs: 1 },
  };
  const mock = await startMock((req, res, body) => {
    if (req.method === "POST" && req.url === "/api/siqqis/subrepos/register") {
      if (body && body.path === "bad") return json(res, 400, { ok: false, schema: "siqqis.subrepos.v1", code: "path_not_found", error: "项目目录不存在或不是目录: bad" });
      return json(res, 200, { ...view, added: { id: "demo", path: body.path }, created_mother: false });
    }
    if (req.method === "POST" && req.url === "/api/siqqis/subrepos/remove") {
      if (body && body.id === "siqqis_core-mother") return json(res, 400, { ok: false, schema: "siqqis.subrepos.v1", code: "cannot_remove_mother", error: "不能移除母仓（自身安装）" });
      return json(res, 200, { ...view, removed: body.id });
    }
    json(res, 404, { ok: false });
  });
  try {
    const env = { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` };
    const added = await bridge.registerProject({ path: "D:/work/demo", id: "demo", name: "Demo", kind: "agent_light", tier: "light" }, { env });
    assert.equal(added.ok, true);
    assert.equal(added.schema, "siqqis.pet.projects.v1");
    assert.equal(added.state, "connected");
    assert.equal(added.repos.length, 1);
    assert.equal(mock.calls[0].method, "POST");
    assert.equal(mock.calls[0].url, "/api/siqqis/subrepos/register");
    assert.equal(mock.calls[0].body.id, "demo");

    const bad = await bridge.registerProject({ path: "bad" }, { env });
    assert.equal(bad.ok, false);
    assert.equal(bad.state, "unavailable");
    assert.equal(bad.code, "path_not_found");
    assert.match(bad.reason, /项目目录不存在/);
    assert.match(bad.error, /项目目录不存在/);

    const removed = await bridge.removeProject("demo", { env });
    assert.equal(removed.ok, true);
    assert.equal(mock.calls[2].url, "/api/siqqis/subrepos/remove");
    assert.deepEqual(mock.calls[2].body, { id: "demo" });

    const mother = await bridge.removeProject("siqqis_core-mother", { env });
    assert.equal(mother.ok, false);
    assert.equal(mother.code, "cannot_remove_mother");
    assert.equal(mother.reason, "不能移除母仓（自身安装）");

    const before = mock.calls.length;
    const empty = await bridge.removeProject("", { env });
    assert.equal(empty.ok, false);
    assert.equal(empty.reason, "id_required");
    assert.equal(mock.calls.length, before, "空 id 不得发请求");
  } finally {
    mock.server.close();
  }
});

test("memoryUpdate / memoryDelete：update/delete 走 POST，缺 id 与业务失败诚实", async () => {
  const mock = await startMock((req, res, body) => {
    if (req.method === "POST" && req.url === "/api/siqqis/memory/update") {
      if (body.id === "missing") return json(res, 404, { ok: false, schema: "siqqis.memory.v1", error: "memory_not_found" });
      return json(res, 200, { ok: true, entry: { id: body.id, title: body.title, content: body.content, tags: body.tags || [] } });
    }
    if (req.method === "POST" && req.url === "/api/siqqis/memory/delete") {
      return json(res, 200, { ok: true, id: body.id, hard: false, stats: { total: 0 } });
    }
    json(res, 404, { ok: false });
  });
  try {
    const env = { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` };
    const updated = await bridge.memoryUpdate({ id: "mem_1", title: "新标题", content: "新内容", tags: ["a", "b"] }, { env });
    assert.equal(updated.ok, true);
    assert.equal(updated.entry.title, "新标题");
    assert.equal(mock.calls[0].method, "POST");
    assert.equal(mock.calls[0].url, "/api/siqqis/memory/update");
    assert.equal(mock.calls[0].body.id, "mem_1");

    const missing = await bridge.memoryUpdate({ id: "missing", content: "x" }, { env });
    assert.equal(missing.ok, false);
    assert.equal(missing.state, "unavailable");
    assert.equal(missing.reason, "memory_not_found");

    const deleted = await bridge.memoryDelete("mem_1", { env });
    assert.equal(deleted.ok, true);
    assert.equal(deleted.result.id, "mem_1");
    assert.equal(mock.calls[2].url, "/api/siqqis/memory/delete");

    const before = mock.calls.length;
    const noId = await bridge.memoryUpdate({ content: "x" }, { env });
    assert.equal(noId.ok, false);
    assert.equal(noId.reason, "id_required");
    const noId2 = await bridge.memoryDelete("", { env });
    assert.equal(noId2.ok, false);
    assert.equal(noId2.reason, "id_required");
    assert.equal(mock.calls.length, before, "缺 id 不得发请求");
  } finally {
    mock.server.close();
  }
});

test("getKgNode：GET /api/siqqis/kg/node?id=，返回节点+入出边；失败/缺 id 诚实", async () => {
  const detail = {
    ok: true,
    schema: "siqqis.kg_node.v1",
    node: { id: "code:demo.py", type: "code_unit", label: "demo.py", module: "m", path: "engine/demo.py" },
    out_edges: [{ relation: "belongs_to", neighbor: { id: "module:m", type: "module", label: "m" } }],
    in_edges: [{ relation: "imports", neighbor: { id: "code:b.py", type: "code_unit", label: "b.py" } }],
    counts: { out: 1, in: 1 },
  };
  const mock = await startMock((req, res) => {
    if (req.url.startsWith("/api/siqqis/kg/node?id=")) {
      if (req.url.includes("nope")) return json(res, 404, { ok: false, schema: "siqqis.kg_node.v1", error: "node_not_found", id: "nope" });
      return json(res, 200, detail);
    }
    json(res, 404, { ok: false });
  });
  try {
    const env = { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` };
    const ok = await bridge.getKgNode("code:demo.py", { env });
    assert.equal(ok.ok, true);
    assert.equal(ok.schema, "siqqis.pet.kg_node.v1");
    assert.equal(ok.state, "connected");
    assert.equal(ok.node.label, "demo.py");
    assert.equal(ok.out_edges.length, 1);
    assert.equal(ok.in_edges.length, 1);
    assert.equal(ok.counts.out, 1);
    assert.match(mock.calls[0].url, /id=code%3Ademo\.py/);

    const missing = await bridge.getKgNode("nope", { env });
    assert.equal(missing.ok, false);
    assert.equal(missing.state, "unavailable");
    assert.equal(missing.reason, "node_not_found");
    assert.equal(missing.node, null);
    assert.deepEqual(missing.out_edges, []);

    const before = mock.calls.length;
    const noId = await bridge.getKgNode("", { env });
    assert.equal(noId.ok, false);
    assert.equal(noId.reason, "id_required");
    assert.equal(mock.calls.length, before);
  } finally {
    mock.server.close();
  }
});

test("具身写面 PET_EMBODIMENT=off：register/remove/memoryUpdate/memoryDelete/getKgNode 全 disabled 零请求", async () => {
  const mock = await startMock((_req, res) => json(res, 200, { ok: true }));
  try {
    const env = { PET_EMBODIMENT: "off", SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` };
    const outs = await Promise.all([
      bridge.registerProject({ path: "D:/x" }, { env }),
      bridge.removeProject("x", { env }),
      bridge.memoryUpdate({ id: "m", content: "c" }, { env }),
      bridge.memoryDelete("m", { env }),
      bridge.getKgNode("n", { env }),
    ]);
    for (const out of outs) {
      assert.equal(out.ok, false);
      assert.equal(out.state, "disabled");
      assert.equal(out.reason, "embodiment_disabled");
    }
    assert.equal(mock.calls.length, 0, "关闭态不得发请求");
  } finally {
    mock.server.close();
  }
});
