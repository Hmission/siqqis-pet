"use strict";
// 具身桥 W8 契约测试：攻性防壁（防壁态势 + 交互控制）+ 暴露面收口（快照不含 mind/evolution）。

const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const bridge = require("../apps/pet/embodiment/embodiment_bridge.js");

function startMock(handler) {
  return new Promise((resolve) => {
    const calls = [];
    const server = http.createServer((req, res) => {
      let raw = "";
      req.on("data", (c) => (raw += c));
      req.on("end", () => {
        let parsed = null;
        try { parsed = raw ? JSON.parse(raw) : null; } catch {}
        calls.push({ method: req.method, url: req.url, body: parsed, headers: req.headers });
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

const FIREWALL_UNKNOWN = {
  schema: "siqqis_core.firewall.situation.v1",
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
    if (req.url === "/api/siqqis/firewall/situation") return json(res, 200, FIREWALL_UNKNOWN);
    json(res, 404, { ok: false });
  });
  try {
    const data = await bridge.getHomeGuard({ env: { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` } });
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
    assert.deepEqual(data.emergency, { kill_signal_active: false, env_master_off: false, signal_mtime: null, data_quality: "ok" });
    assert.deepEqual(data.control, { available: false, reason: "admin_token_not_configured", auth: null, confirm_ttl_sec: null, token_source: null, recent_actions: null, checks: null });
    assert.deepEqual(data.external_edge, { status: "unknown", reason: "nginx_frpc_not_observed_by_this_process" });
    assert.equal(data.detector, null);
    assert.equal(data.arsenal, null);
    assert.deepEqual(data.stranger, { honey_triggered: 0, honey_triggered_24h: 0, synthetic_excluded: null, data_quality: "ok", window: "sampled_tail_24h", by_type: null, recent_events: null, latest_event_ts: null });
    assert.equal(mock.calls.length, 1);
  } finally {
    mock.server.close();
  }
});

test("getHomeGuard：verdict=quiet 正常透传；缺字段为 null 不补 0", async () => {
  const mock = await startMock((req, res) =>
    json(res, 200, { schema: "siqqis_core.firewall.situation.v1", verdict: "quiet", summary_cn: "攻性防壁 · 安静" }),
  );
  try {
    const data = await bridge.getHomeGuard({ env: { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(data.ok, true);
    assert.equal(data.verdict, "quiet");
    assert.equal(data.summary, "攻性防壁 · 安静");
    assert.equal(data.posture_level, null);
    assert.equal(data.layers_on, null);
    assert.equal(data.honey_triggered_24h, null);
    assert.equal(data.emergency, null);
    assert.equal(data.control, null);
    assert.equal(data.external_edge, null);
    assert.equal(data.detector, null);
    assert.equal(data.arsenal, null);
    assert.equal(data.stranger, null);
  } finally {
    mock.server.close();
  }
});

test("getHomeGuard 扩展：arsenal/detector/stranger/control 全量归一（只留白名单字段）", async () => {
  const full = {
    schema: "siqqis_core.firewall.situation.v1",
    verdict: "quiet",
    summary_cn: "攻性防壁 · 安静",
    posture_level: "std",
    configured_on: 5,
    configured_total: 8,
    configured_posture_level: "std",
    layers_on: 5,
    layers_total: 8,
    live_on: 4,
    detector: { verdict: "quiet", reason: "no_events", data_quality: "ok", freshness: { state: "fresh", age_sec: 12 } },
    stranger_attempts: { honey_triggered: 2, honey_triggered_24h: 3, synthetic_excluded: 1, data_quality: "ok", window: "sampled_tail_24h", malformed_lines: 0, by_type: { banner_served: 1, honey_triggered: 2, extra: 9 }, recent_events: [{ ts: "2026-12-27T00:00:00Z", type: "honey_triggered", path: "/api/honey/free-login", method: "POST", trap_kind: "invisible_button_free_login", severity: "high", extra: "drop" }], latest_event_ts: "2026-12-27T00:00:00Z", secret: "drop" },
    emergency_state: { kill_signal_active: false, env_master_off: false, signal_mtime: null, data_quality: "ok", secret: "x" },
    control: { available: true, reason: null, auth: "bearer_local_token+short_lived_confirm_token", confirm_ttl_sec: 120, token_source: "local_file", extra: "drop" },
    external_edge: { status: "quiet", reason: null },
    arsenal: {
      loaded: true,
      data_quality: "ok",
      reason: null,
      slots: { eggshell: { huge: true } },
      posture: "partial",
      configured_on: 5,
      configured_total: 8,
      configured_posture: "partial",
      configured_posture_level: "std",
      layers_on: 5,
      layers_total: 8,
      live_on: 4,
      weapons: { on: 4, total: 7, items: { eggshell: { enabled: true, effective_enabled: true, configured: true, implemented: true, mounted: true, running: true, observed: true, data_quality: "ok", freshness: { state: "fresh", age_sec: 12 }, state: "live", note: "边界", impl: "i.py", extra_big: "drop" }, detector: { enabled: false, effective_enabled: false, configured: false, implemented: true, mounted: false, running: false, observed: false, data_quality: "unknown", freshness: { state: "unknown", age_sec: null }, state: "disabled", note: "", impl: "" } } },
      deception: { on: 1, total: 1, items: { deception: { enabled: true, effective_enabled: true, state: "live", note: "伪装", impl: "d.py" } } },
      skill_counterattack: { on: 0, total: 0, items: {} },
    },
  };
  const mock = await startMock((req, res) => json(res, 200, full));
  try {
    const data = await bridge.getHomeGuard({ env: { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` } });
    assert.equal(data.ok, true);
    assert.equal(data.posture_level, "std");
    assert.equal(data.configured_on, 5);
    assert.equal(data.configured_total, 8);
    assert.equal(data.configured_posture_level, "std");
    assert.equal(data.detector.verdict, "quiet");
    assert.equal(data.detector.freshness.state, "fresh");
    assert.equal(data.detector.freshness.age_sec, 12);
    assert.deepEqual(data.stranger, {
      honey_triggered: 2, honey_triggered_24h: 3, synthetic_excluded: 1, data_quality: "ok", window: "sampled_tail_24h",
      by_type: { banner_served: 1, honey_triggered: 2 },
      recent_events: [{ ts: "2026-12-27T00:00:00Z", type: "honey_triggered", path: "/api/honey/free-login", method: "POST", trap_kind: "invisible_button_free_login", decoy_kind: null, severity: "high" }],
      latest_event_ts: "2026-12-27T00:00:00Z",
    });
    assert.equal("secret" in data.stranger, false);
    assert.equal(data.control.available, true);
    assert.equal(data.control.confirm_ttl_sec, 120);
    assert.equal(data.control.token_source, "local_file");
    assert.equal("extra" in data.control, false);
    assert.equal(data.emergency.signal_mtime, null);
    assert.equal("secret" in data.emergency, false);
    assert.equal(data.arsenal.loaded, true);
    assert.equal(data.arsenal.posture, "partial");
    assert.equal(data.arsenal.configured_on, 5);
    assert.equal(data.arsenal.configured_posture_level, "std");
    assert.equal(data.arsenal.weapons.on, 4);
    assert.equal(data.arsenal.weapons.total, 7);
    assert.deepEqual(data.arsenal.weapons.items.eggshell, {
      enabled: true, effective_enabled: true, configured: true, implemented: true, mounted: true, running: true, observed: true,
      data_quality: "ok", freshness: { state: "fresh", age_sec: 12 }, state: "live", note: "边界", impl: "i.py",
    });
    assert.equal("extra_big" in data.arsenal.weapons.items.eggshell, false);
    assert.equal(data.arsenal.deception.items.deception.effective_enabled, true);
    assert.deepEqual(data.arsenal.skill_counterattack, { on: 0, total: 0, items: {} });
    assert.equal("slots" in data.arsenal, false);
  } finally {
    mock.server.close();
  }
});

test("controlFirewall：env 令牌 → confirm → apply 双闸；Bearer/confirm_token 正确传递", async () => {
  const mock = await startMock((req, res, body) => {
    if (req.url === "/api/siqqis/firewall/control/confirm") {
      json(res, 200, { confirm_token: "ctok-1", expires_in: 120, action: body });
    } else if (req.url === "/api/siqqis/firewall/control/apply") {
      json(res, 200, { ok: true, message: "enabled detector" });
    } else json(res, 404, { ok: false });
  });
  try {
    const env = { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}`, SIQQIS_FIREWALL_ADMIN_TOKEN: "sekret" };
    const out = await bridge.controlFirewall({ action: "set_weapon", weapon: "detector", enabled: false }, { env });
    assert.equal(out.ok, true);
    assert.equal(out.schema, "siqqis.pet.firewall_control.v1");
    assert.equal(out.state, "connected");
    assert.equal(out.action, "set_weapon");
    assert.equal(out.message, "enabled detector");
    assert.equal(mock.calls.length, 2);
    assert.equal(mock.calls[0].method, "POST");
    assert.equal(mock.calls[0].url, "/api/siqqis/firewall/control/confirm");
    assert.equal(mock.calls[0].headers.authorization, "Bearer sekret");
    assert.deepEqual(mock.calls[0].body, { action: "set_weapon", weapon: "detector", enabled: false });
    assert.equal(mock.calls[1].url, "/api/siqqis/firewall/control/apply");
    assert.equal(mock.calls[1].headers.authorization, "Bearer sekret");
    assert.deepEqual(mock.calls[1].body, { action: "set_weapon", weapon: "detector", enabled: false, confirm_token: "ctok-1" });
  } finally {
    mock.server.close();
  }
});

test("controlFirewall：本地令牌文件 / 缺令牌 / 参数校验 / 关闭态", async () => {
  const mock = await startMock((req, res, body) => {
    if (req.url === "/api/siqqis/firewall/control/confirm") json(res, 200, { confirm_token: "ctok-2", expires_in: 120 });
    else if (req.url === "/api/siqqis/firewall/control/apply") json(res, 200, { ok: true, message: body.action + " ok" });
    else json(res, 404, { ok: false });
  });
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "fw-token-"));
  try {
    const tokPath = path.join(tmp, "engine", "data", "runtime", "firewall_admin_token");
    fs.mkdirSync(path.dirname(tokPath), { recursive: true });
    fs.writeFileSync(tokPath, "localtok\n", "utf8");
    const base = { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` };
    const viaFile = await bridge.controlFirewall({ action: "teardown" }, { env: base, coreHome: tmp });
    assert.equal(viaFile.ok, true);
    assert.equal(viaFile.message, "teardown ok");
    assert.equal(mock.calls[0].headers.authorization, "Bearer localtok");

    const before = mock.calls.length;
    const noTok = await bridge.controlFirewall({ action: "deploy" }, { env: base, coreHome: path.join(tmp, "empty") });
    assert.equal(noTok.ok, false);
    assert.equal(noTok.state, "unavailable");
    assert.equal(noTok.reason, "firewall_admin_token_unavailable");
    assert.equal(mock.calls.length, before, "无令牌不得发请求");

    const env = { ...base, SIQQIS_FIREWALL_ADMIN_TOKEN: "sekret" };
    const badAction = await bridge.controlFirewall({ action: "hack" }, { env });
    assert.equal(badAction.ok, false);
    assert.equal(badAction.reason, "unsupported_action");
    const noWeapon = await bridge.controlFirewall({ action: "set_weapon", enabled: true }, { env });
    assert.equal(noWeapon.ok, false);
    assert.equal(noWeapon.reason, "weapon_required");
    assert.equal(mock.calls.length, before, "参数校验失败不得发请求");

    const off = await bridge.controlFirewall({ action: "deploy" }, { env: { ...env, PET_EMBODIMENT: "off" } });
    assert.equal(off.ok, false);
    assert.equal(off.state, "disabled");
    assert.equal(off.reason, "embodiment_disabled");
    assert.equal(mock.calls.length, before);
  } finally {
    mock.server.close();
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});

test("controlFirewall：apply 失败 / confirm 失败如实返回 reason 不补绿", async () => {
  let mode = "apply409";
  const mock = await startMock((req, res) => {
    if (req.url === "/api/siqqis/firewall/control/confirm") {
      if (mode === "confirm401") return json(res, 401, { detail: "invalid_admin_token" });
      return json(res, 200, { confirm_token: "ctok-3", expires_in: 120 });
    }
    if (req.url === "/api/siqqis/firewall/control/apply") {
      return json(res, 409, { detail: "confirm_token_action_mismatch" });
    }
    json(res, 404, { ok: false });
  });
  try {
    const env = { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}`, SIQQIS_FIREWALL_ADMIN_TOKEN: "tok" };
    const badApply = await bridge.controlFirewall({ action: "master_off" }, { env });
    assert.equal(badApply.ok, false);
    assert.equal(badApply.state, "unavailable");
    assert.equal(badApply.reason, "confirm_token_action_mismatch");
    mode = "confirm401";
    const badConfirm = await bridge.controlFirewall({ action: "deploy_full" }, { env });
    assert.equal(badConfirm.ok, false);
    assert.equal(badConfirm.reason, "invalid_admin_token");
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
    const env = { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` };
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
    if (req.url.startsWith("/api/siqqis/outbox")) return send({ ok: true, items: [], counts: { raw_unread: 0, visible_unread: 0, archived_unread: 0 } });
    if (req.url === "/api/siqqis/skyeye") return send({ governance: { score: 90, passed: 1, failed: 0, total: 1 }, nine_chains: { a: { score: 1, blind: false } } });
    if (req.url === "/api/siqqis/vitals") return send({ ecg: { bpm: 60, rhythm: "normal" }, freshness: { freshness_tier: "fresh" } });
    if (req.url === "/api/siqqis/evolution/pending") return send({ ok: true, pending_count: 0, pending: [] });
    if (req.url === "/api/siqqis/observation") return send({ channels: [{ id: "growth", status: "measured", value: {} }] });
    if (req.url === "/api/siqqis/firewall/situation") return send(FIREWALL_UNKNOWN);
    json(res, 404, { ok: false });
  });
  try {
    const snap = await bridge.getSnapshot({ env: { SIQQIS_CORE_URL: `http://127.0.0.1:${mock.port}` } });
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
