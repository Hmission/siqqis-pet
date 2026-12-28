"use strict";
const fs = require("fs");
const path = require("path");
// 具身桥 v1（W0）：桌宠 = siqqis 具身，经本机回环 HTTP 消费母仓能力。
// 真源在母仓（siqqis / SIQQIS_CORE），壳内不复制第二份；连不上就诚实报 unavailable，不报 0。
// 契约见 docs/ui/EMBODIMENT_INBOX_CONTRACT.md（siqqis.pet.embodiment.v1 / siqqis.pet.inbox.v1）。

const SCHEMA = "siqqis.pet.embodiment.v1";
const INBOX_SCHEMA = "siqqis.pet.inbox.v1";
const SITUATION_SCHEMA = "siqqis.pet.situation.v1";
const TODOS_SCHEMA = "siqqis.pet.todos.v1";
const CHAT_MAX_MESSAGE_CHARS = 4000;
const CHAT_MAX_HISTORY = 24;
const CHAT_SESSION_ID_RE = /^[A-Za-z0-9_.:-]{1,80}$/;
const GROWTH_SCHEMA = "siqqis.pet.growth.v1";
const HOME_GUARD_SCHEMA = "siqqis.pet.home_guard.v1";
const PROJECTS_SCHEMA = "siqqis.pet.projects.v1";
const MEMORY_SCHEMA = "siqqis.pet.memory.v1";
const KG_SCHEMA = "siqqis.pet.knowledge.v1";
const KG_NODE_SCHEMA = "siqqis.pet.kg_node.v1";
const KNOWLEDGE_OVERVIEW_SCHEMA = "siqqis.pet.knowledge_overview.v1";
const FIREWALL_CONTROL_SCHEMA = "siqqis.pet.firewall_control.v1";
const SUGGESTION_ID_RE = /^[A-Za-z0-9_-]{1,80}$/;
const DEFAULT_BASE_URL = "http://127.0.0.1:8899";
const DEFAULT_TIMEOUT_MS = 1500;
const INBOX_VIEWS = ["inbox", "archived", "all"];

function resolveConfig(env = process.env) {
  const raw = String(env.PET_EMBODIMENT == null ? "auto" : env.PET_EMBODIMENT).trim().toLowerCase();
  const off = ["off", "0", "false", "disabled", "no"].includes(raw);
  const baseUrl = String(env.SIQQIS_CORE_URL || DEFAULT_BASE_URL).trim().replace(/\/+$/, "");
  const timeout = Number(env.PET_EMBODIMENT_TIMEOUT_MS);
  return {
    enabled: !off,
    mode: off ? "off" : "auto",
    baseUrl,
    timeoutMs: Number.isFinite(timeout) && timeout > 0 ? timeout : DEFAULT_TIMEOUT_MS,
  };
}

function _reasonOf(err) {
  if (!err) return "unknown";
  if (err.reason) return err.reason;
  if (err.httpStatus) return `http_${err.httpStatus}`;
  if (err.name === "AbortError" || err.name === "TimeoutError" || err.code === "ETIMEDOUT") return "timeout";
  if (/ECONNREFUSED|ECONNRESET|fetch failed|ENOTFOUND/i.test(String(err.message || err))) return "unreachable";
  return "request_failed";
}

async function _requestJson(config, urlPath, { method = "GET", body = null, timeoutMs, headers = null } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs || config.timeoutMs || DEFAULT_TIMEOUT_MS);
  try {
    const reqHeaders = {};
    if (body) reqHeaders["Content-Type"] = "application/json";
    if (headers && typeof headers === "object") Object.assign(reqHeaders, headers);
    let res;
    try {
      res = await fetch(`${config.baseUrl}${urlPath}`, {
        method,
        headers: Object.keys(reqHeaders).length ? reqHeaders : undefined,
        body: body ? JSON.stringify(body) : undefined,
        signal: controller.signal,
      });
    } catch (err) {
      err.reason = _reasonOf(err);
      throw err;
    }
    const text = await res.text();
    let data = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch {
        const err = new Error("invalid_json");
        err.reason = res.ok ? "invalid_json" : `http_${res.status}`;
        err.httpStatus = res.ok ? 0 : res.status;
        throw err;
      }
    }
    if (!res.ok) {
      const err = new Error(`http_${res.status}`);
      err.httpStatus = res.status;
      throw err;
    }
    return data;
  } finally {
    clearTimeout(timer);
  }
}

async function _jsonWithStatus(config, urlPath, { method = "GET", body = null, timeoutMs, headers = null } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs || config.timeoutMs || DEFAULT_TIMEOUT_MS);
  try {
    const reqHeaders = {};
    if (body) reqHeaders["Content-Type"] = "application/json";
    if (headers && typeof headers === "object") Object.assign(reqHeaders, headers);
    let res;
    try {
      res = await fetch(`${config.baseUrl}${urlPath}`, {
        method,
        headers: Object.keys(reqHeaders).length ? reqHeaders : undefined,
        body: body ? JSON.stringify(body) : undefined,
        signal: controller.signal,
      });
    } catch (err) {
      err.reason = _reasonOf(err);
      throw err;
    }
    const text = await res.text();
    let data = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch {
        data = null;
      }
    }
    return { ok: res.ok, status: res.status, data, text: text.slice(0, 2000) };
  } finally {
    clearTimeout(timer);
  }
}

function _detailOf(r) {
  const d = r && r.data;
  if (d && typeof d === "object") {
    const v = d.detail !== undefined ? d.detail : (d.error !== undefined ? d.error : d.message);
    if (typeof v === "string" && v.trim()) return v.trim();
  }
  return "";
}

function resolveFirewallAdminToken(env = process.env, coreHome = "") {
  const envTok = String((env && env.SIQQIS_FIREWALL_ADMIN_TOKEN) || "").trim();
  if (envTok) return envTok;
  const home = String(coreHome || (env && env.SIQQIS_CORE_HOME) || "").trim();
  if (!home) return "";
  try {
    return String(fs.readFileSync(path.join(home, "engine", "data", "runtime", "firewall_admin_token"), "utf8")).trim();
  } catch {
    return "";
  }
}

const FIREWALL_ACTIONS = new Set(["set_weapon", "deploy", "deploy_full", "teardown", "master_off", "clear_master_signal", "reset_defaults"]);

async function controlFirewall(input = {}, { env = process.env, coreHome = "", timeoutMs } = {}) {
  const config = resolveConfig(env);
  const base = { ok: false, schema: FIREWALL_CONTROL_SCHEMA, state: "unavailable", reason: null, action: null, message: null };
  if (!config.enabled) return { ...base, state: "disabled", reason: "embodiment_disabled" };
  const action = String((input && input.action) || "").trim();
  if (!FIREWALL_ACTIONS.has(action)) return { ...base, action: action || null, reason: "unsupported_action" };
  const payload = { action };
  if (action === "set_weapon") {
    const weapon = String((input && input.weapon) || "").trim();
    if (!weapon) return { ...base, action, reason: "weapon_required" };
    payload.weapon = weapon;
    payload.enabled = input.enabled === true;
  }
  const token = resolveFirewallAdminToken(env, coreHome);
  if (!token) return { ...base, action, reason: "firewall_admin_token_unavailable" };
  const auth = { Authorization: `Bearer ${token}` };
  const waitMs = Math.max(Number(timeoutMs) || 0, 30000);
  try {
    const c = await _jsonWithStatus(config, "/api/siqqis/firewall/control/confirm", { method: "POST", body: payload, headers: auth, timeoutMs: waitMs });
    if (!c.ok) return { ...base, action, reason: _detailOf(c) || `http_${c.status}` };
    const confirmToken = c.data && typeof c.data === "object" && c.data.confirm_token ? String(c.data.confirm_token) : "";
    if (!confirmToken) return { ...base, action, reason: "confirm_token_missing" };
    const applyBody = { ...payload, confirm_token: confirmToken };
    const a = await _jsonWithStatus(config, "/api/siqqis/firewall/control/apply", { method: "POST", body: applyBody, headers: auth, timeoutMs: waitMs });
    if (!a.ok) return { ...base, action, reason: _detailOf(a) || `http_${a.status}` };
    const ok = Boolean(a.data && a.data.ok === true);
    return {
      ok,
      schema: FIREWALL_CONTROL_SCHEMA,
      state: ok ? "connected" : "unavailable",
      reason: ok ? null : ((a.data && (a.data.message || a.data.detail)) || "apply_failed"),
      action,
      message: (a.data && a.data.message) || "",
    };
  } catch (err) {
    return { ...base, action, reason: _reasonOf(err) };
  }
}

function _inboxFail(view, config, reason, extra = {}) {
  return {
    ok: false,
    schema: INBOX_SCHEMA,
    view,
    state: config.enabled ? "unavailable" : "disabled",
    reason,
    items: [],
    counts: null,
    policy_version: null,
    config_enabled: null,
    config_error: null,
    source: null,
    base_url: config.baseUrl,
    ...extra,
  };
}

async function getInbox(view = "inbox", { env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  const v = INBOX_VIEWS.includes(view) ? view : "inbox";
  if (!config.enabled) return _inboxFail(v, config, "embodiment_disabled");
  try {
    const data = await _requestJson(config, `/api/siqqis/outbox?view=${encodeURIComponent(v)}`, { timeoutMs });
    if (!data || data.ok !== true || !Array.isArray(data.items)) {
      return _inboxFail(v, config, (data && data.error) || "bad_payload");
    }
    return {
      ok: true,
      schema: INBOX_SCHEMA,
      view: v,
      state: "connected",
      reason: null,
      items: data.items,
      counts: data.counts || null,
      policy_version: data.policy_version || "",
      config_enabled: Boolean(data.config_enabled),
      config_error: data.config_error || "",
      source: data.source || "",
      base_url: config.baseUrl,
    };
  } catch (err) {
    return _inboxFail(v, config, _reasonOf(err));
  }
}

function _writeResult(state, reason, extra = {}) {
  return { ok: false, state, reason, ...extra };
}

async function ackBatch(ids, { env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return _writeResult("disabled", "embodiment_disabled");
  const clean = Array.isArray(ids) ? ids.map((one) => String(one || "")).filter(Boolean).slice(0, 200) : [];
  if (!clean.length) return _writeResult("unavailable", "empty_ids");
  try {
    const data = await _requestJson(config, "/api/siqqis/outbox/ack-batch", {
      method: "POST",
      body: { ids: clean },
      timeoutMs,
    });
    if (!data || data.ok !== true) return _writeResult("connected", (data && data.error) || "bad_payload");
    return { ok: true, state: "connected", reason: null, count: Number(data.count) || 0 };
  } catch (err) {
    return _writeResult("unavailable", _reasonOf(err));
  }
}

async function ackAll({ env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return _writeResult("disabled", "embodiment_disabled");
  try {
    const data = await _requestJson(config, "/api/siqqis/outbox/ack-all", { method: "POST", body: {}, timeoutMs });
    if (!data || data.ok !== true) return _writeResult("connected", (data && data.error) || "bad_payload");
    return { ok: true, state: "connected", reason: null, count: Number(data.count) || 0 };
  } catch (err) {
    return _writeResult("unavailable", _reasonOf(err));
  }
}

async function restoreBatch(actionIds, { env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return _writeResult("disabled", "embodiment_disabled");
  const clean = Array.isArray(actionIds) ? actionIds.map((one) => String(one || "")).filter(Boolean).slice(0, 50) : [];
  if (!clean.length) return _writeResult("unavailable", "empty_action_ids");
  try {
    const data = await _requestJson(config, "/api/siqqis/outbox/restore-batch", {
      method: "POST",
      body: { batch_id: "", action_ids: clean },
      timeoutMs,
    });
    if (!data || data.ok !== true) return _writeResult("connected", (data && data.error) || "bad_payload");
    return { ok: true, state: "connected", reason: null, restored: data.restored || [] };
  } catch (err) {
    return _writeResult("unavailable", _reasonOf(err));
  }
}

function _numOrNull(v) {
  if (v === null || v === undefined || v === "") return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function _situationBase(config, state, reason) {
  return {
    ok: state === "connected",
    schema: SITUATION_SCHEMA,
    state,
    reason: reason || null,
    generated_at: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
    base_url: config.baseUrl,
    governance: null,
    nine_chains: null,
    weakest_chain: null,
    bridges: null,
    daemon: null,
    inbox_pending: null,
    hotspots: [],
    vitals: null,
    vitals_reason: null,
  };
}

function _pickVitals(v) {
  if (!v || typeof v !== "object") return null;
  const ecg = v.ecg && typeof v.ecg === "object" ? v.ecg : {};
  const eeg = v.eeg && typeof v.eeg === "object" ? v.eeg : {};
  const us = v.ultrasound && typeof v.ultrasound === "object" ? v.ultrasound : {};
  const fresh = v.freshness && typeof v.freshness === "object" ? v.freshness : {};
  const out = {
    bpm: _numOrNull(ecg.bpm),
    rhythm: ecg.rhythm == null ? null : String(ecg.rhythm),
    dominant: eeg.dominant == null ? null : String(eeg.dominant),
    alerts_count: _numOrNull(us.alerts_count),
    freshness_tier: fresh.freshness_tier == null ? null : String(fresh.freshness_tier),
    source_age_sec: _numOrNull(ecg.source_age_sec),
  };
  return Object.values(out).some((x) => x !== null) ? out : null;
}

async function getSituation({ env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return _situationBase(config, "disabled", "embodiment_disabled");
  const [skyRes, vitRes] = await Promise.allSettled([
    _requestJson(config, "/api/siqqis/skyeye", { timeoutMs }),
    _requestJson(config, "/api/siqqis/vitals", { timeoutMs }),
  ]);
  if (skyRes.status !== "fulfilled") return _situationBase(config, "unavailable", _reasonOf(skyRes.reason));
  const sky = skyRes.value;
  if (!sky || typeof sky !== "object") return _situationBase(config, "unavailable", "bad_payload");
  const result = _situationBase(config, "connected", null);
  const gov = sky.governance && typeof sky.governance === "object" ? sky.governance : null;
  if (gov) {
    result.governance = {
      score: _numOrNull(gov.score),
      passed: _numOrNull(gov.passed),
      failed: _numOrNull(gov.failed),
      total: _numOrNull(gov.total),
    };
  }
  if (sky.nine_chains && typeof sky.nine_chains === "object") {
    const chains = {};
    for (const [id, v] of Object.entries(sky.nine_chains)) {
      if (v && typeof v === "object") chains[id] = { score: _numOrNull(v.score), blind: Boolean(v.blind) };
    }
    result.nine_chains = Object.keys(chains).length ? chains : null;
  }
  result.weakest_chain = sky.weakest_chain == null ? null : String(sky.weakest_chain);
  if (sky.bridges && typeof sky.bridges === "object") {
    result.bridges = { healthy: _numOrNull(sky.bridges.healthy), total: _numOrNull(sky.bridges.total) };
  }
  if (sky.daemon && typeof sky.daemon === "object") {
    result.daemon = { status: sky.daemon.status == null ? null : String(sky.daemon.status) };
  }
  result.inbox_pending = _numOrNull(sky.inbox_pending);
  result.hotspots = Array.isArray(sky.hotspots) ? sky.hotspots.slice(0, 5) : [];
  if (vitRes.status === "fulfilled") {
    result.vitals = _pickVitals(vitRes.value);
    if (result.vitals === null) result.vitals_reason = "bad_payload";
  } else {
    result.vitals_reason = _reasonOf(vitRes.reason);
  }
  return result;
}

function _todosFail(config, state, reason) {
  return {
    ok: false,
    schema: TODOS_SCHEMA,
    state,
    reason,
    generated_at: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
    base_url: config.baseUrl,
    pending_count: null,
    items: [],
  };
}

async function getTodos({ env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return _todosFail(config, "disabled", "embodiment_disabled");
  try {
    const data = await _requestJson(config, "/api/siqqis/evolution/pending", { timeoutMs });
    if (!data || data.ok !== true) {
      return _todosFail(config, "unavailable", (data && data.error) || "bad_payload");
    }
    if (!Array.isArray(data.pending)) return _todosFail(config, "unavailable", "bad_payload");
    const items = data.pending
      .filter((p) => p && typeof p === "object")
      .map((p) => {
        const metrics = p.metrics_snapshot && typeof p.metrics_snapshot === "object" ? p.metrics_snapshot : {};
        return {
          id: p.suggestion_id == null ? "" : String(p.suggestion_id),
          summary: p.human_summary == null ? "" : String(p.human_summary),
          source: p.source == null ? "" : String(p.source),
          created_at: p.created_at == null ? null : String(p.created_at),
          decision_level: p.decision_level == null ? null : String(p.decision_level),
          decision_label: p.decision_label == null ? null : String(p.decision_label),
          recommendation: metrics.recommendation == null ? "" : String(metrics.recommendation),
        };
      })
      .filter((p) => p.id);
    return {
      ok: true,
      schema: TODOS_SCHEMA,
      state: "connected",
      reason: null,
      generated_at: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
      base_url: config.baseUrl,
      pending_count: _numOrNull(data.pending_count),
      items,
    };
  } catch (err) {
    return _todosFail(config, "unavailable", _reasonOf(err));
  }
}

async function decideSuggestion(suggestionId, action, { env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return _writeResult("disabled", "embodiment_disabled");
  const id = String(suggestionId == null ? "" : suggestionId);
  const act = String(action == null ? "" : action);
  if (!SUGGESTION_ID_RE.test(id)) return _writeResult("connected", "invalid_id");
  if (act !== "accept" && act !== "reject") return _writeResult("connected", "invalid_action");
  try {
    const data = await _requestJson(config, `/api/siqqis/evolution/${act}/${encodeURIComponent(id)}`, {
      method: "POST",
      body: null,
      timeoutMs,
    });
    if (!data || data.ok !== true) return _writeResult("connected", (data && data.error) || "bad_payload");
    return { ok: true, state: "connected", reason: null, action: act, suggestion_id: id };
  } catch (err) {
    return _writeResult("unavailable", _reasonOf(err));
  }
}

function _strOrNull(v) {
  return v == null ? null : String(v);
}

function buildChatPayload(input) {
  const src = input && typeof input === "object" ? input : {};
  const message = String(src.message == null ? "" : src.message).trim();
  if (!message) return { ok: false, reason: "empty_message" };
  if (message.length > CHAT_MAX_MESSAGE_CHARS) return { ok: false, reason: "message_too_long" };
  const history = [];
  if (Array.isArray(src.history)) {
    for (const m of src.history) {
      if (!m || typeof m !== "object") continue;
      const role = m.role === "assistant" ? "assistant" : m.role === "user" ? "user" : null;
      const content = String(m.content == null ? "" : m.content).trim().slice(0, CHAT_MAX_MESSAGE_CHARS);
      if (role && content) history.push({ role, content });
    }
  }
  const sessionId = String(src.session_id == null ? "" : src.session_id).trim();
  if (sessionId && !CHAT_SESSION_ID_RE.test(sessionId)) return { ok: false, reason: "invalid_session_id" };
  return { ok: true, payload: { message, history: history.slice(-CHAT_MAX_HISTORY), session_id: sessionId } };
}

function _growthFail(config, state, reason) {
  return {
    ok: state === "connected",
    schema: GROWTH_SCHEMA,
    state,
    reason: reason || null,
    generated_at: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
    base_url: config.baseUrl,
    channel: null,
    skill_tree: null,
    thinking: null,
    context_gain: null,
    evolution: null,
  };
}

async function getGrowth({ env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return _growthFail(config, "disabled", "embodiment_disabled");
  try {
    const data = await _requestJson(config, "/api/siqqis/observation", { timeoutMs });
    if (!data || typeof data !== "object" || !Array.isArray(data.channels)) {
      return _growthFail(config, "unavailable", "bad_payload");
    }
    const ch = data.channels.find((c) => c && typeof c === "object" && c.id === "growth");
    if (!ch) return _growthFail(config, "unavailable", "growth_channel_missing");
    const value = ch.value && typeof ch.value === "object" ? ch.value : {};
    const st = value.skill_tree && typeof value.skill_tree === "object" ? value.skill_tree : null;
    const th = value.thinking && typeof value.thinking === "object" ? value.thinking : null;
    const cg = value.context_gain && typeof value.context_gain === "object" ? value.context_gain : null;
    const ev = value.evolution && typeof value.evolution === "object" ? value.evolution : null;
    const fresh = ch.freshness && typeof ch.freshness === "object" ? ch.freshness : {};
    const res = _growthFail(config, "connected", null);
    res.ok = true;
    res.channel = {
      status: _strOrNull(ch.status),
      empty_reason: _strOrNull(ch.empty_reason),
      freshness_tier: _strOrNull(fresh.tier),
      age_sec: _numOrNull(fresh.age_sec),
    };
    res.skill_tree = st
      ? {
          status: _strOrNull(st.status),
          total_score: _numOrNull(st.total_score),
          total_max: _numOrNull(st.total_max),
          percentage: _numOrNull(st.percentage),
          data_available: typeof st.data_available === "boolean" ? st.data_available : null,
        }
      : null;
    res.thinking = th
      ? {
          status: _strOrNull(th.status),
          verdict: _strOrNull(th.verdict),
          nodes_total: _numOrNull(th.nodes_total),
          edges_total: _numOrNull(th.edges_total),
          usage_total: _numOrNull(th.usage_total),
        }
      : null;
    res.context_gain = cg
      ? {
          status: _strOrNull(cg.status),
          note_count: _numOrNull(cg.note_count),
          item_count: _numOrNull(cg.item_count),
          clarity_score: _numOrNull(cg.clarity_score),
          has_notes: typeof cg.has_notes === "boolean" ? cg.has_notes : null,
        }
      : null;
    res.evolution = ev
      ? {
          status: _strOrNull(ev.status),
          total: _numOrNull(ev.total),
          pending: _numOrNull(ev.pending),
          accepted: _numOrNull(ev.accepted),
          rejected: _numOrNull(ev.rejected),
          acceptance_rate_pct: _numOrNull(ev.acceptance_rate_pct),
        }
      : null;
    return res;
  } catch (err) {
    return _growthFail(config, "unavailable", _reasonOf(err));
  }
}

function _homeGuardFail(config, state, reason) {
  return {
    ok: state === "connected",
    schema: HOME_GUARD_SCHEMA,
    state,
    reason: reason || null,
    generated_at: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
    base_url: config.baseUrl,
    verdict: null,
    summary: null,
    posture_level: null,
    configured_on: null,
    configured_total: null,
    configured_posture_level: null,
    boundary: null,
    offensive_configured_on: null,
    offensive_configured_total: null,
    offensive_configured_posture_level: null,
    offensive_layers_on: null,
    offensive_layers_total: null,
    layers_on: null,
    layers_total: null,
    live_on: null,
    honey_triggered_24h: null,
    data_quality: null,
    emergency: null,
    control: null,
    external_edge: null,
    detector: null,
    arsenal: null,
    stranger: null,
  };
}

function _safeBoundary(b) {
  if (!b || typeof b !== "object") return null;
  const forms = {};
  const rawForms = b.forms && typeof b.forms === "object" ? b.forms : {};
  for (const [name, f] of Object.entries(rawForms)) {
    if (!f || typeof f !== "object") continue;
    forms[name] = { enabled: f.enabled === true, mode: _strOrNull(f.mode) || "unknown" };
  }
  return {
    slot: _strOrNull(b.slot) || "eggshell",
    enabled: b.enabled === true,
    effective_enabled: b.effective_enabled === true,
    state: _strOrNull(b.state) || "unknown",
    configured: b.configured === true,
    implemented: b.implemented === true,
    mounted: b.mounted === true,
    running: b.running === true,
    observed: b.observed === true,
    data_quality: _strOrNull(b.data_quality),
    freshness: b.freshness && typeof b.freshness === "object"
      ? { state: _strOrNull(b.freshness.state), age_sec: _numOrNull(b.freshness.age_sec) }
      : null,
    note: _strOrNull(b.note) || "",
    mode: _strOrNull(b.mode) || "unknown",
    forms,
    forms_loaded: b.forms_loaded === true,
    forms_status: _strOrNull(b.forms_status),
    forms_reason: _strOrNull(b.forms_reason),
  };
}

function _safeArsenal(a) {
  const out = {
    loaded: a.loaded === true,
    data_quality: _strOrNull(a.data_quality),
    posture: _strOrNull(a.posture),
    layers_on: _numOrNull(a.layers_on),
    layers_total: _numOrNull(a.layers_total),
    live_on: _numOrNull(a.live_on),
    configured_on: _numOrNull(a.configured_on),
    configured_total: _numOrNull(a.configured_total),
    configured_posture: _strOrNull(a.configured_posture),
    configured_posture_level: _strOrNull(a.configured_posture_level),
    boundary: _safeBoundary(a.boundary),
    offensive_configured_on: _numOrNull(a.offensive_configured_on),
    offensive_configured_total: _numOrNull(a.offensive_configured_total),
    offensive_configured_posture: _strOrNull(a.offensive_configured_posture),
    offensive_configured_posture_level: _strOrNull(a.offensive_configured_posture_level),
    offensive_layers_on: _numOrNull(a.offensive_layers_on),
    offensive_layers_total: _numOrNull(a.offensive_layers_total),
    weapons: null,
    deception: null,
    skill_counterattack: null,
  };
  for (const key of ["weapons", "deception", "skill_counterattack"]) {
    const blk = a[key] && typeof a[key] === "object" ? a[key] : null;
    if (!blk) continue;
    const items = {};
    const src = blk.items && typeof blk.items === "object" ? blk.items : {};
    for (const [name, it] of Object.entries(src)) {
      if (!it || typeof it !== "object") continue;
      items[name] = {
        enabled: it.enabled === true,
        effective_enabled: it.effective_enabled === true,
        configured: it.configured === true,
        implemented: it.implemented === true,
        mounted: it.mounted === true,
        running: it.running === true,
        observed: it.observed === true,
        data_quality: _strOrNull(it.data_quality),
        freshness: it.freshness && typeof it.freshness === "object"
          ? { state: _strOrNull(it.freshness.state), age_sec: _numOrNull(it.freshness.age_sec) }
          : null,
        state: _strOrNull(it.state) || "unknown",
        note: _strOrNull(it.note) || "",
        impl: _strOrNull(it.impl) || "",
      };
    }
    out[key] = { on: _numOrNull(blk.on), total: _numOrNull(blk.total), items };
  }
  return out;
}

async function getHomeGuard({ env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return _homeGuardFail(config, "disabled", "embodiment_disabled");
  try {
    const raw = await _requestJson(config, "/api/siqqis/firewall/situation", { timeoutMs });
    if (!raw || typeof raw !== "object" || typeof raw.schema !== "string") {
      return _homeGuardFail(config, "unavailable", "bad_payload");
    }
    const res = _homeGuardFail(config, "connected", null);
    res.ok = true;
    res.verdict = _strOrNull(raw.verdict);
    res.summary = _strOrNull(raw.summary_cn);
    res.posture_level = _strOrNull(raw.posture_level);
    res.configured_on = _numOrNull(raw.configured_on);
    res.configured_total = _numOrNull(raw.configured_total);
    res.configured_posture_level = _strOrNull(raw.configured_posture_level);
    res.boundary = _safeBoundary(raw.boundary);
    res.offensive_configured_on = _numOrNull(raw.offensive_configured_on);
    res.offensive_configured_total = _numOrNull(raw.offensive_configured_total);
    res.offensive_configured_posture_level = _strOrNull(raw.offensive_configured_posture_level);
    res.offensive_layers_on = _numOrNull(raw.offensive_layers_on);
    res.offensive_layers_total = _numOrNull(raw.offensive_layers_total);
    res.layers_on = _numOrNull(raw.layers_on);
    res.layers_total = _numOrNull(raw.layers_total);
    res.live_on = _numOrNull(raw.live_on);
    const sa = raw.stranger_attempts && typeof raw.stranger_attempts === "object" ? raw.stranger_attempts : null;
    res.honey_triggered_24h = sa ? _numOrNull(sa.honey_triggered_24h) : null;
    res.data_quality = sa ? _strOrNull(sa.data_quality) : null;
    const em = raw.emergency_state && typeof raw.emergency_state === "object" ? raw.emergency_state : null;
    res.emergency = em
      ? {
          kill_signal_active: typeof em.kill_signal_active === "boolean" ? em.kill_signal_active : null,
          env_master_off: typeof em.env_master_off === "boolean" ? em.env_master_off : null,
          signal_mtime: em.signal_mtime == null ? null : em.signal_mtime,
          data_quality: _strOrNull(em.data_quality),
        }
      : null;
    const ctl = raw.control && typeof raw.control === "object" ? raw.control : null;
    res.control = ctl
      ? {
          available: typeof ctl.available === "boolean" ? ctl.available : null,
          reason: _strOrNull(ctl.reason),
          auth: _strOrNull(ctl.auth),
          confirm_ttl_sec: _numOrNull(ctl.confirm_ttl_sec),
          token_source: _strOrNull(ctl.token_source),
          recent_actions: Array.isArray(ctl.recent_actions) ? ctl.recent_actions.slice(0, 20).map((x) => String(x).slice(0, 240)) : null,
          checks: Array.isArray(ctl.checks)
            ? ctl.checks.slice(0, 16).filter((c) => c && typeof c === "object").map((c) => ({
                id: _strOrNull(c.id),
                label: _strOrNull(c.label),
                ok: c.ok === true,
                detail: _strOrNull(c.detail),
              }))
            : null,
        }
      : null;
    const edge = raw.external_edge && typeof raw.external_edge === "object" ? raw.external_edge : null;
    res.external_edge = edge ? { status: _strOrNull(edge.status), reason: _strOrNull(edge.reason) } : null;
    const det = raw.detector && typeof raw.detector === "object" ? raw.detector : null;
    res.detector = det
      ? {
          verdict: _strOrNull(det.verdict),
          reason: _strOrNull(det.reason),
          data_quality: _strOrNull(det.data_quality),
          freshness: det.freshness && typeof det.freshness === "object"
            ? { state: _strOrNull(det.freshness.state), age_sec: _numOrNull(det.freshness.age_sec) }
            : null,
        }
      : null;
    res.arsenal = raw.arsenal && typeof raw.arsenal === "object" ? _safeArsenal(raw.arsenal) : null;
    const saRaw = raw.stranger_attempts && typeof raw.stranger_attempts === "object" ? raw.stranger_attempts : null;
    res.stranger = saRaw
      ? {
          honey_triggered: _numOrNull(saRaw.honey_triggered),
          honey_triggered_24h: _numOrNull(saRaw.honey_triggered_24h),
          synthetic_excluded: _numOrNull(saRaw.synthetic_excluded),
          data_quality: _strOrNull(saRaw.data_quality),
          window: _strOrNull(saRaw.window),
          by_type: saRaw.by_type && typeof saRaw.by_type === "object"
            ? {
                banner_served: _numOrNull(saRaw.by_type.banner_served),
                honey_triggered: _numOrNull(saRaw.by_type.honey_triggered),
              }
            : null,
          recent_events: Array.isArray(saRaw.recent_events)
            ? saRaw.recent_events.slice(-5).filter((ev) => ev && typeof ev === "object").map((ev) => ({
                ts: _strOrNull(ev.ts),
                type: _strOrNull(ev.type),
                path: _strOrNull(ev.path),
                method: _strOrNull(ev.method),
                trap_kind: _strOrNull(ev.trap_kind),
                decoy_kind: _strOrNull(ev.decoy_kind),
                severity: _strOrNull(ev.severity),
              }))
            : null,
          latest_event_ts: _strOrNull(saRaw.latest_event_ts),
        }
      : null;
    return res;
  } catch (err) {
    return _homeGuardFail(config, "unavailable", _reasonOf(err));
  }
}

function _kgFail(config, state, reason, query) {
  return {
    ok: false,
    schema: KG_SCHEMA,
    state,
    reason: reason || null,
    generated_at: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
    base_url: config.baseUrl,
    query: query || null,
    graph: null,
    items: [],
    count: 0,
    total_matched: 0,
  };
}

async function getKnowledge({ q = "", type = "", limit = 20, env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  const query = { q: q || "", type: type || "", limit };
  if (!config.enabled) return _kgFail(config, "disabled", "embodiment_disabled", query);
  const params = new URLSearchParams();
  if (q) params.set("q", q);
  if (type) params.set("type", type);
  if (limit != null) params.set("limit", String(limit));
  const qs = params.toString();
  try {
    const data = await _requestJson(config, `/api/siqqis/kg/search${qs ? `?${qs}` : ""}`, { timeoutMs });
    if (!data || typeof data !== "object") return _kgFail(config, "unavailable", "bad_payload", query);
    if (data.ok === false) return _kgFail(config, "unavailable", _strOrNull(data.error) || "kg_error", query);
    const res = _kgFail(config, "connected", null, data.query || query);
    res.ok = true;
    res.graph = data.graph && typeof data.graph === "object" ? data.graph : null;
    res.items = Array.isArray(data.items) ? data.items : [];
    res.count = Number.isFinite(Number(data.count)) ? Number(data.count) : res.items.length;
    res.total_matched = Number.isFinite(Number(data.total_matched)) ? Number(data.total_matched) : res.items.length;
    if (!res.graph || res.graph.available !== true) res.reason = _strOrNull((res.graph && res.graph.reason) || data.reason) || "graph_missing";
    return res;
  } catch (err) {
    return _kgFail(config, "unavailable", _reasonOf(err), query);
  }
}

function _overviewFail(config, state, reason) {
  return {
    ok: false,
    schema: KNOWLEDGE_OVERVIEW_SCHEMA,
    state,
    reason: reason || null,
    generated_at: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
    base_url: config.baseUrl,
    memory: null,
    knowledge_graph: null,
    nine_d: null,
    governance: null,
  };
}

async function getKnowledgeOverview({ env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return _overviewFail(config, "disabled", "embodiment_disabled");
  try {
    const data = await _requestJson(config, "/api/siqqis/knowledge/overview", { timeoutMs });
    if (!data || typeof data !== "object") return _overviewFail(config, "unavailable", "bad_payload");
    if (data.ok === false) return _overviewFail(config, "unavailable", _strOrNull(data.error) || "overview_error");
    return {
      ok: true,
      schema: KNOWLEDGE_OVERVIEW_SCHEMA,
      state: "connected",
      reason: null,
      generated_at: _strOrNull(data.generated_at),
      base_url: config.baseUrl,
      memory: data.memory && typeof data.memory === "object" ? data.memory : null,
      knowledge_graph: data.knowledge_graph && typeof data.knowledge_graph === "object" ? data.knowledge_graph : null,
      nine_d: data.nine_d && typeof data.nine_d === "object" ? data.nine_d : null,
      governance: data.governance && typeof data.governance === "object" ? data.governance : null,
    };
  } catch (err) {
    return _overviewFail(config, "unavailable", _reasonOf(err));
  }
}

async function rebuildKnowledge({ env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return { ok: false, schema: KG_SCHEMA, state: "disabled", reason: "embodiment_disabled", rebuilt: false, graph: null };
  try {
    const waitMs = Math.max(Number(timeoutMs) || 0, 130000);
    const data = await _requestJson(config, "/api/siqqis/kg/rebuild", { method: "POST", body: {}, timeoutMs: waitMs });
    if (!data || typeof data !== "object") return { ok: false, schema: KG_SCHEMA, state: "unavailable", reason: "bad_payload", rebuilt: false, graph: null };
    return {
      ok: data.ok === true && data.rebuilt === true,
      schema: KG_SCHEMA,
      state: data.ok === true ? "connected" : "unavailable",
      reason: data.ok === true ? null : _strOrNull(data.error) || "build_failed",
      rebuilt: data.rebuilt === true,
      graph: data.graph && typeof data.graph === "object" ? data.graph : null,
      build: data.build && typeof data.build === "object" ? data.build : null,
    };
  } catch (err) {
    return { ok: false, schema: KG_SCHEMA, state: "unavailable", reason: _reasonOf(err), rebuilt: false, graph: null };
  }
}

function _memoryFail(config, state, reason, query) {
  return {
    ok: false,
    schema: MEMORY_SCHEMA,
    state,
    reason: reason || null,
    generated_at: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
    base_url: config.baseUrl,
    query: query || null,
    items: [],
    count: 0,
    stats: null,
  };
}

async function getMemory({ scope = "", q = "", project_id = "", limit = 50, env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  const query = { scope: scope || "", q: q || "", project_id: project_id || "", limit };
  if (!config.enabled) return _memoryFail(config, "disabled", "embodiment_disabled", query);
  const params = new URLSearchParams();
  if (scope) params.set("scope", scope);
  if (q) params.set("q", q);
  if (project_id) params.set("project_id", project_id);
  if (limit != null) params.set("limit", String(limit));
  const qs = params.toString();
  try {
    const data = await _requestJson(config, `/api/siqqis/memory${qs ? `?${qs}` : ""}`, { timeoutMs });
    if (!data || typeof data !== "object") return _memoryFail(config, "unavailable", "bad_payload", query);
    if (data.ok === false) return _memoryFail(config, "unavailable", _strOrNull(data.error) || "memory_error", query);
    const res = _memoryFail(config, "connected", null, data.query || query);
    res.ok = true;
    res.items = Array.isArray(data.items) ? data.items : [];
    res.count = Number.isFinite(Number(data.count)) ? Number(data.count) : res.items.length;
    res.stats = data.stats && typeof data.stats === "object" ? data.stats : null;
    return res;
  } catch (err) {
    return _memoryFail(config, "unavailable", _reasonOf(err), query);
  }
}

async function _memoryWrite(urlPath, body, { env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  const failShape = { ok: false, schema: MEMORY_SCHEMA, state: "unavailable", reason: null, entry: null, result: null };
  if (!config.enabled) return { ...failShape, state: "disabled", reason: "embodiment_disabled" };
  try {
    const r = await _jsonWithStatus(config, urlPath, { method: "POST", body: body && typeof body === "object" ? body : {}, timeoutMs });
    if (r.ok && r.data && typeof r.data === "object" && r.data.ok === true) {
      return { ok: true, schema: MEMORY_SCHEMA, state: "connected", reason: null, entry: r.data.entry || null, result: r.data };
    }
    return { ...failShape, reason: _detailOf(r) || `http_${r.status}`, result: r.data && typeof r.data === "object" ? r.data : null };
  } catch (err) {
    return { ...failShape, reason: _reasonOf(err) };
  }
}

async function addMemory(input = {}, { env = process.env, timeoutMs } = {}) {
  return _memoryWrite("/api/siqqis/memory/add", input, { env, timeoutMs });
}

async function memoryUpdate(input = {}, { env = process.env, timeoutMs } = {}) {
  const id = String((input && input.id) || "").trim();
  if (!id) return { ok: false, schema: MEMORY_SCHEMA, state: "unavailable", reason: "id_required", entry: null, result: null };
  return _memoryWrite("/api/siqqis/memory/update", { ...input, id }, { env, timeoutMs });
}

async function memoryDelete(id, { env = process.env, timeoutMs } = {}) {
  const mid = String(id || "").trim();
  if (!mid) return { ok: false, schema: MEMORY_SCHEMA, state: "unavailable", reason: "id_required", entry: null, result: null };
  return _memoryWrite("/api/siqqis/memory/delete", { id: mid }, { env, timeoutMs });
}

async function ingestMemory(input = {}, { env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return { ok: false, schema: MEMORY_SCHEMA, state: "disabled", reason: "embodiment_disabled" };
  try {
    const waitMs = Math.max(Number(timeoutMs) || 0, 60000);
    const body = input && typeof input === "object" ? input : {};
    const data = await _requestJson(config, "/api/siqqis/memory/ingest", { method: "POST", body, timeoutMs: waitMs });
    if (!data || typeof data !== "object") return { ok: false, schema: MEMORY_SCHEMA, state: "unavailable", reason: "bad_payload" };
    if (data.ok !== true) return { ok: false, schema: MEMORY_SCHEMA, state: "unavailable", reason: _strOrNull(data.error) || "ingest_failed", result: data };
    return { ok: true, schema: MEMORY_SCHEMA, state: "connected", reason: null, result: data };
  } catch (err) {
    return { ok: false, schema: MEMORY_SCHEMA, state: "unavailable", reason: _reasonOf(err) };
  }
}

function _projectsFail(config, state, reason) {
  return {
    ok: false,
    schema: PROJECTS_SCHEMA,
    state,
    reason: reason || null,
    code: null,
    error: null,
    generated_at: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
    base_url: config.baseUrl,
    registry_ok: null,
    registry_error: null,
    mother_repo_id: null,
    pulse: null,
    repos: [],
    counts: null,
  };
}

async function _projectsWrite(urlPath, body, { env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return _projectsFail(config, "disabled", "embodiment_disabled");
  try {
    const r = await _jsonWithStatus(config, urlPath, { method: "POST", body: body && typeof body === "object" ? body : {}, timeoutMs });
    if (r.ok && r.data && typeof r.data === "object" && r.data.ok === true) {
      return _projectsFromData(config, r.data);
    }
    const fail = _projectsFail(config, "unavailable", _detailOf(r) || `http_${r.status}`);
    fail.code = _strOrNull((r.data && r.data.code) || "");
    fail.error = _strOrNull((r.data && r.data.error) || _detailOf(r) || "");
    return fail;
  } catch (err) {
    return _projectsFail(config, "unavailable", _reasonOf(err));
  }
}

async function registerProject(input = {}, { env = process.env, timeoutMs } = {}) {
  return _projectsWrite("/api/siqqis/subrepos/register", input, { env, timeoutMs });
}

async function removeProject(id, { env = process.env, timeoutMs } = {}) {
  const rid = String(id || "").trim();
  if (!rid) return _projectsFail(resolveConfig(env), "unavailable", "id_required");
  return _projectsWrite("/api/siqqis/subrepos/remove", { id: rid }, { env, timeoutMs });
}

function _projectsFromData(config, data) {
  const res = _projectsFail(config, "connected", null);
  res.ok = true;
  res.registry_ok = data.registry_ok === true;
  res.registry_error = _strOrNull(data.registry_error);
  res.mother_repo_id = _strOrNull(data.mother_repo_id);
  res.pulse = data.pulse && typeof data.pulse === "object" ? data.pulse : null;
  res.repos = Array.isArray(data.repos) ? data.repos : [];
  res.counts = data.counts && typeof data.counts === "object" ? data.counts : null;
  if (typeof data.pulse_ran === "boolean") res.pulse_ran = data.pulse_ran;
  if (typeof data.pulse_rc === "number") res.pulse_rc = data.pulse_rc;
  if (typeof data.pulse_error === "string") res.pulse_error = data.pulse_error;
  return res;
}

async function getProjects({ env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return _projectsFail(config, "disabled", "embodiment_disabled");
  try {
    const data = await _requestJson(config, "/api/siqqis/subrepos", { timeoutMs });
    if (!data || typeof data !== "object") return _projectsFail(config, "unavailable", "bad_payload");
    if (data.ok === false) return _projectsFail(config, "unavailable", _strOrNull(data.error) || "projects_error");
    if (!Array.isArray(data.repos)) return _projectsFail(config, "unavailable", "bad_payload");
    return _projectsFromData(config, data);
  } catch (err) {
    return _projectsFail(config, "unavailable", _reasonOf(err));
  }
}

async function pulseProjects({ env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return _projectsFail(config, "disabled", "embodiment_disabled");
  try {
    const waitMs = Math.max(Number(timeoutMs) || 0, 75000);
    const data = await _requestJson(config, "/api/siqqis/subrepos/pulse", { method: "POST", body: {}, timeoutMs: waitMs });
    if (!data || typeof data !== "object") return _projectsFail(config, "unavailable", "bad_payload");
    if (data.ok === false) return _projectsFail(config, "unavailable", _strOrNull(data.error) || "projects_error");
    if (!Array.isArray(data.repos)) return _projectsFail(config, "unavailable", "bad_payload");
    return _projectsFromData(config, data);
  } catch (err) {
    return _projectsFail(config, "unavailable", _reasonOf(err));
  }
}

async function getKgNode(id, { env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  const fail = (state, reason) => ({ ok: false, schema: KG_NODE_SCHEMA, state, reason: reason || null, node: null, out_edges: [], in_edges: [], counts: null });
  if (!config.enabled) return fail("disabled", "embodiment_disabled");
  const nodeId = String(id || "").trim();
  if (!nodeId) return fail("unavailable", "id_required");
  try {
    const r = await _jsonWithStatus(config, `/api/siqqis/kg/node?id=${encodeURIComponent(nodeId)}`, { timeoutMs });
    if (!r.ok || !r.data || typeof r.data !== "object" || r.data.ok !== true) {
      return fail("unavailable", _detailOf(r) || `http_${r.status}`);
    }
    const d = r.data;
    return {
      ok: true,
      schema: KG_NODE_SCHEMA,
      state: "connected",
      reason: null,
      node: d.node && typeof d.node === "object" ? d.node : null,
      out_edges: Array.isArray(d.out_edges) ? d.out_edges : [],
      in_edges: Array.isArray(d.in_edges) ? d.in_edges : [],
      counts: d.counts && typeof d.counts === "object" ? d.counts : null,
    };
  } catch (err) {
    return fail("unavailable", _reasonOf(err));
  }
}

async function getSnapshot({ env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  const disabledSituation = {
    available: false,
    reason: "embodiment_disabled",
    governance: null,
    nine_chains_count: null,
    weakest_chain: null,
    vitals_bpm: null,
    vitals_freshness: null,
  };
  const base = {
    schema: SCHEMA,
    generated_at: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
    mode: config.mode,
    base_url: config.baseUrl,
    state: "disabled",
    reason: "embodiment_disabled",
    capabilities: {
      inbox: { available: false, reason: "embodiment_disabled", counts: null },
      situation: disabledSituation,
      todos: { available: false, reason: "embodiment_disabled", pending_count: null },
      growth: { available: false, reason: "embodiment_disabled", channel_status: null, skill_tree_score: null, thinking_nodes: null, clarity_score: null },
      home_guard: { available: false, reason: "embodiment_disabled", verdict: null, summary: null },
    },
  };
  if (!config.enabled) return base;
  const [inbox, situation, todos, growth, homeGuard] = await Promise.all([
    getInbox("inbox", { env, timeoutMs }),
    getSituation({ env, timeoutMs }),
    getTodos({ env, timeoutMs }),
    getGrowth({ env, timeoutMs }),
    getHomeGuard({ env, timeoutMs }),
  ]);
  const inboxOk = inbox.ok === true;
  const sitOk = situation.ok === true;
  const todosOk = todos.ok === true;
  const growthOk = growth.ok === true;
  const guardOk = homeGuard.ok === true;
  const anyOk = inboxOk || sitOk || todosOk || growthOk || guardOk;
  return {
    ...base,
    state: anyOk ? "connected" : "unavailable",
    reason: anyOk ? null : inbox.reason || situation.reason || todos.reason || growth.reason || homeGuard.reason || "unavailable",
    capabilities: {
      inbox: {
        available: inboxOk,
        reason: inboxOk ? null : inbox.reason,
        counts: inbox.counts,
        policy_version: inbox.policy_version,
        config_enabled: inbox.config_enabled,
        config_error: inbox.config_error,
      },
      situation: {
        available: sitOk,
        reason: sitOk ? null : situation.reason,
        governance: situation.governance ? { score: situation.governance.score, failed: situation.governance.failed } : null,
        nine_chains_count: situation.nine_chains ? Object.keys(situation.nine_chains).length : null,
        weakest_chain: situation.weakest_chain,
        vitals_bpm: situation.vitals ? situation.vitals.bpm : null,
        vitals_freshness: situation.vitals ? situation.vitals.freshness_tier : null,
      },
      todos: {
        available: todosOk,
        reason: todosOk ? null : todos.reason,
        pending_count: todos.pending_count,
      },
      growth: {
        available: growthOk,
        reason: growthOk ? null : growth.reason,
        channel_status: growth.channel ? growth.channel.status : null,
        skill_tree_score: growth.skill_tree ? growth.skill_tree.total_score : null,
        thinking_nodes: growth.thinking ? growth.thinking.nodes_total : null,
        clarity_score: growth.context_gain ? growth.context_gain.clarity_score : null,
      },
      home_guard: {
        available: guardOk,
        reason: guardOk ? null : homeGuard.reason,
        verdict: homeGuard.verdict,
        summary: homeGuard.summary,
      },
    },
  };
}

// ── 轻量 ReAct 工作台：会话 / 审批桥（供测试与宿主复用；UI 直连 /api/pet/chat/* 代理）──
function _sessionFail(reason) {
  return { ok: false, state: "unavailable", reason: String(reason || "unavailable") };
}

async function chatSessionList({ status = "", q = "", limit = 50, offset = 0, env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return { ok: false, state: "disabled", reason: "embodiment_disabled" };
  const params = new URLSearchParams();
  if (status) params.set("status", status);
  if (q) params.set("q", q);
  params.set("limit", String(limit));
  params.set("offset", String(offset));
  try {
    const data = await _requestJson(config, `/api/siqqis/chat/sessions?${params.toString()}`, { timeoutMs });
    return data && typeof data === "object" ? data : _sessionFail("bad_payload");
  } catch (err) {
    return _sessionFail(err && err.reason ? err.reason : "unreachable");
  }
}

async function chatSessionCreate({ title = "", mode = "assistant", permission = "standard", env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return { ok: false, state: "disabled", reason: "embodiment_disabled" };
  const body = {};
  if (title) body.title = String(title).slice(0, 80);
  if (mode) body.mode = mode;
  if (permission) body.permission = permission;
  try {
    return await _requestJson(config, "/api/siqqis/chat/sessions", { method: "POST", body, timeoutMs });
  } catch (err) {
    return _sessionFail(err && err.reason ? err.reason : "unreachable");
  }
}

async function chatSessionGet(id, { env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return { ok: false, state: "disabled", reason: "embodiment_disabled" };
  const sid = String(id || "").trim();
  if (!CHAT_SESSION_ID_RE.test(sid)) return { ok: false, reason: "invalid_session_id" };
  try {
    return await _requestJson(config, `/api/siqqis/chat/sessions/${encodeURIComponent(sid)}`, { timeoutMs });
  } catch (err) {
    return _sessionFail(err && err.reason ? err.reason : "unreachable");
  }
}

async function chatSessionPatch(id, patch, { env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return { ok: false, state: "disabled", reason: "embodiment_disabled" };
  const sid = String(id || "").trim();
  if (!CHAT_SESSION_ID_RE.test(sid)) return { ok: false, reason: "invalid_session_id" };
  try {
    return await _requestJson(config, `/api/siqqis/chat/sessions/${encodeURIComponent(sid)}`, {
      method: "PATCH", body: patch && typeof patch === "object" ? patch : {}, timeoutMs,
    });
  } catch (err) {
    return _sessionFail(err && err.reason ? err.reason : "unreachable");
  }
}

async function chatSessionDelete(id, { purge = false, env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return { ok: false, state: "disabled", reason: "embodiment_disabled" };
  const sid = String(id || "").trim();
  if (!CHAT_SESSION_ID_RE.test(sid)) return { ok: false, reason: "invalid_session_id" };
  try {
    return await _requestJson(config, `/api/siqqis/chat/sessions/${encodeURIComponent(sid)}${purge ? "?purge=true" : ""}`, {
      method: "DELETE", timeoutMs,
    });
  } catch (err) {
    return _sessionFail(err && err.reason ? err.reason : "unreachable");
  }
}

async function chatSessionMessages(id, { beforeId = null, limit = 50, env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return { ok: false, state: "disabled", reason: "embodiment_disabled" };
  const sid = String(id || "").trim();
  if (!CHAT_SESSION_ID_RE.test(sid)) return { ok: false, reason: "invalid_session_id" };
  const params = new URLSearchParams();
  if (beforeId != null) params.set("before_id", String(beforeId));
  params.set("limit", String(limit));
  try {
    return await _requestJson(config, `/api/siqqis/chat/sessions/${encodeURIComponent(sid)}/messages?${params.toString()}`, { timeoutMs });
  } catch (err) {
    return _sessionFail(err && err.reason ? err.reason : "unreachable");
  }
}

async function chatSessionRuns(id, { limit = 20, env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return { ok: false, state: "disabled", reason: "embodiment_disabled" };
  const sid = String(id || "").trim();
  if (!CHAT_SESSION_ID_RE.test(sid)) return { ok: false, reason: "invalid_session_id" };
  try {
    return await _requestJson(config, `/api/siqqis/chat/sessions/${encodeURIComponent(sid)}/runs?limit=${encodeURIComponent(String(limit))}`, { timeoutMs });
  } catch (err) {
    return _sessionFail(err && err.reason ? err.reason : "unreachable");
  }
}

async function chatSessionCompact(id, { keepRecent = null, env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return { ok: false, state: "disabled", reason: "embodiment_disabled" };
  const sid = String(id || "").trim();
  if (!CHAT_SESSION_ID_RE.test(sid)) return { ok: false, reason: "invalid_session_id" };
  const body = keepRecent != null ? { keep_recent: Number(keepRecent) } : {};
  try {
    return await _requestJson(config, `/api/siqqis/chat/sessions/${encodeURIComponent(sid)}/compact`, { method: "POST", body, timeoutMs });
  } catch (err) {
    return _sessionFail(err && err.reason ? err.reason : "unreachable");
  }
}

async function chatSessionClose(id, { handoff = false, archive = false, env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return { ok: false, state: "disabled", reason: "embodiment_disabled" };
  const sid = String(id || "").trim();
  if (!CHAT_SESSION_ID_RE.test(sid)) return { ok: false, reason: "invalid_session_id" };
  try {
    return await _requestJson(config, `/api/siqqis/chat/sessions/${encodeURIComponent(sid)}/close`, {
      method: "POST", body: { handoff: Boolean(handoff), archive: Boolean(archive) }, timeoutMs,
    });
  } catch (err) {
    return _sessionFail(err && err.reason ? err.reason : "unreachable");
  }
}

async function chatSessionStop(id, { env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return { ok: false, state: "disabled", reason: "embodiment_disabled" };
  const sid = String(id || "").trim();
  if (!CHAT_SESSION_ID_RE.test(sid)) return { ok: false, reason: "invalid_session_id" };
  try {
    return await _requestJson(config, `/api/siqqis/chat/sessions/${encodeURIComponent(sid)}/stop`, {
      method: "POST", body: {}, timeoutMs,
    });
  } catch (err) {
    return _sessionFail(err && err.reason ? err.reason : "unreachable");
  }
}

async function chatApprovalDecide(id, decision, { env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return { ok: false, state: "disabled", reason: "embodiment_disabled" };
  const aid = String(id || "").trim();
  if (!CHAT_SESSION_ID_RE.test(aid)) return { ok: false, reason: "invalid_approval_id" };
  try {
    return await _requestJson(config, `/api/siqqis/chat/approvals/${encodeURIComponent(aid)}/decide`, {
      method: "POST", body: { decision: String(decision || "") }, timeoutMs,
    });
  } catch (err) {
    return _sessionFail(err && err.reason ? err.reason : "unreachable");
  }
}

module.exports = {
  SCHEMA,
  INBOX_SCHEMA,
  SITUATION_SCHEMA,
  TODOS_SCHEMA,
  GROWTH_SCHEMA,
  HOME_GUARD_SCHEMA,
  PROJECTS_SCHEMA,
  MEMORY_SCHEMA,
  KG_SCHEMA,
  KG_NODE_SCHEMA,
  KNOWLEDGE_OVERVIEW_SCHEMA,
  FIREWALL_CONTROL_SCHEMA,
  CHAT_MAX_MESSAGE_CHARS,
  CHAT_MAX_HISTORY,
  DEFAULT_BASE_URL,
  resolveConfig,
  getInbox,
  ackBatch,
  ackAll,
  restoreBatch,
  getSituation,
  getTodos,
  decideSuggestion,
  getGrowth,
  getHomeGuard,
  getProjects,
  pulseProjects,
  registerProject,
  removeProject,
  getMemory,
  addMemory,
  memoryUpdate,
  memoryDelete,
  ingestMemory,
  getKnowledge,
  getKnowledgeOverview,
  getKgNode,
  rebuildKnowledge,
  controlFirewall,
  resolveFirewallAdminToken,
  buildChatPayload,
  chatSessionList,
  chatSessionCreate,
  chatSessionGet,
  chatSessionPatch,
  chatSessionDelete,
  chatSessionMessages,
  chatSessionRuns,
  chatSessionCompact,
  chatSessionClose,
  chatSessionStop,
  chatApprovalDecide,
  getSnapshot,
};
