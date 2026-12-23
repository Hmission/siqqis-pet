"use strict";
// 具身桥 v1（W0）：桌宠 = dawangshan 具身，经本机回环 HTTP 消费母仓能力。
// 真源在母仓（dawangshan / AIOS），壳内不复制第二份；连不上就诚实报 unavailable，不报 0。
// 契约见 docs/ui/EMBODIMENT_INBOX_CONTRACT.md（siqqis.pet.embodiment.v1 / siqqis.pet.inbox.v1）。

const SCHEMA = "siqqis.pet.embodiment.v1";
const INBOX_SCHEMA = "siqqis.pet.inbox.v1";
const SITUATION_SCHEMA = "siqqis.pet.situation.v1";
const DEFAULT_BASE_URL = "http://127.0.0.1:8888";
const DEFAULT_TIMEOUT_MS = 1500;
const INBOX_VIEWS = ["inbox", "archived", "all"];

function resolveConfig(env = process.env) {
  const raw = String(env.PET_EMBODIMENT == null ? "auto" : env.PET_EMBODIMENT).trim().toLowerCase();
  const off = ["off", "0", "false", "disabled", "no"].includes(raw);
  const baseUrl = String(env.PET_DAWANGSHAN_URL || DEFAULT_BASE_URL).trim().replace(/\/+$/, "");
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

async function _requestJson(config, urlPath, { method = "GET", body = null, timeoutMs } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs || config.timeoutMs || DEFAULT_TIMEOUT_MS);
  try {
    let res;
    try {
      res = await fetch(`${config.baseUrl}${urlPath}`, {
        method,
        headers: body ? { "Content-Type": "application/json" } : undefined,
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
    const data = await _requestJson(config, `/api/king/outbox?view=${encodeURIComponent(v)}`, { timeoutMs });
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
    const data = await _requestJson(config, "/api/king/outbox/ack-batch", {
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
    const data = await _requestJson(config, "/api/king/outbox/ack-all", { method: "POST", body: {}, timeoutMs });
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
    const data = await _requestJson(config, "/api/king/outbox/restore-batch", {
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
    _requestJson(config, "/api/dawangshan/skyeye", { timeoutMs }),
    _requestJson(config, "/api/dawangshan/vitals", { timeoutMs }),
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
    },
  };
  if (!config.enabled) return base;
  const [inbox, situation] = await Promise.all([
    getInbox("inbox", { env, timeoutMs }),
    getSituation({ env, timeoutMs }),
  ]);
  const inboxOk = inbox.ok === true;
  const sitOk = situation.ok === true;
  const anyOk = inboxOk || sitOk;
  return {
    ...base,
    state: anyOk ? "connected" : "unavailable",
    reason: anyOk ? null : inbox.reason || situation.reason || "unavailable",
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
    },
  };
}

module.exports = {
  SCHEMA,
  INBOX_SCHEMA,
  SITUATION_SCHEMA,
  DEFAULT_BASE_URL,
  resolveConfig,
  getInbox,
  ackBatch,
  ackAll,
  restoreBatch,
  getSituation,
  getSnapshot,
};
