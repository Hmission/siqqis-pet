"use strict";
// 具身桥 v1（W0）：桌宠 = dawangshan 具身，经本机回环 HTTP 消费母仓能力。
// 真源在母仓（dawangshan / AIOS），壳内不复制第二份；连不上就诚实报 unavailable，不报 0。
// 契约见 docs/ui/EMBODIMENT_INBOX_CONTRACT.md（siqqis.pet.embodiment.v1 / siqqis.pet.inbox.v1）。

const SCHEMA = "siqqis.pet.embodiment.v1";
const INBOX_SCHEMA = "siqqis.pet.inbox.v1";
const SITUATION_SCHEMA = "siqqis.pet.situation.v1";
const TODOS_SCHEMA = "siqqis.pet.todos.v1";
const MIND_SCHEMA = "siqqis.pet.mind.v1";
const EVOLUTION_SCHEMA = "siqqis.pet.evolution.v1";
const CHAT_MAX_MESSAGE_CHARS = 4000;
const CHAT_MAX_HISTORY = 24;
const CHAT_SESSION_ID_RE = /^[A-Za-z0-9_.:-]{1,80}$/;
const GROWTH_SCHEMA = "siqqis.pet.growth.v1";
const SUGGESTION_ID_RE = /^[A-Za-z0-9_-]{1,80}$/;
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
    const data = await _requestJson(config, "/api/dawangshan/evolution/pending", { timeoutMs });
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
    const data = await _requestJson(config, `/api/dawangshan/evolution/${act}/${encodeURIComponent(id)}`, {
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

function _mindFail(config, state, reason) {
  return {
    ok: state === "connected",
    schema: MIND_SCHEMA,
    state,
    reason: reason || null,
    generated_at: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
    base_url: config.baseUrl,
    session: null,
    session_reason: null,
    mind: null,
    mind_reason: null,
  };
}

function _pickMind(raw) {
  const cu = raw.context_utilization && typeof raw.context_utilization === "object" ? raw.context_utilization : null;
  const up = raw.unfulfilled_promises && typeof raw.unfulfilled_promises === "object" ? raw.unfulfilled_promises : null;
  const mv = raw.mr_violations_recent && typeof raw.mr_violations_recent === "object" ? raw.mr_violations_recent : null;
  const idr = raw.identity_drift && typeof raw.identity_drift === "object" ? raw.identity_drift : null;
  const fa = raw.fork_awareness && typeof raw.fork_awareness === "object" ? raw.fork_awareness : null;
  return {
    generated_at: _strOrNull(raw.generated_at),
    context: cu
      ? {
          used_ratio: _numOrNull(cu.used_ratio),
          used_tokens_est: _numOrNull(cu.used_tokens_est),
          window_cap: _numOrNull(cu.window_cap),
          quality_status: cu.quality && typeof cu.quality === "object" ? _strOrNull(cu.quality.status) : null,
          data_source: _strOrNull(cu.data_source),
        }
      : null,
    promises: up
      ? {
          count: _numOrNull(up.count),
          items: (Array.isArray(up.items) ? up.items : [])
            .filter((it) => it && typeof it === "object")
            .slice(0, 10)
            .map((it) => ({ id: _strOrNull(it.id), title: _strOrNull(it.title), kind: _strOrNull(it.kind) })),
        }
      : null,
    violations: mv
      ? { count: _numOrNull(mv.count), items: Array.isArray(mv.items) ? mv.items.slice(0, 10) : [] }
      : null,
    drift: idr
      ? {
          index: _numOrNull(idr.drift_index),
          mirror_age_sec: _numOrNull(idr.mirror_snapshot_age_sec),
          mirror: _strOrNull(idr.selected_mirror),
          brief: _strOrNull(idr.brief),
        }
      : null,
    peers: fa
      ? {
          count: _numOrNull(fa.peer_count),
          stale: _numOrNull(fa.stale_entries_count),
          items: (Array.isArray(fa.peers) ? fa.peers : [])
            .filter((p) => p && typeof p === "object")
            .slice(0, 10)
            .map((p) => ({ sid: _strOrNull(p.sid), agent: _strOrNull(p.agent), last_seen_sec: _numOrNull(p.last_seen_sec) })),
        }
      : null,
  };
}

function _pickSession(s) {
  return {
    date: _strOrNull(s.date),
    total: _numOrNull(s.total),
    entries: (Array.isArray(s.entries) ? s.entries : [])
      .filter((e) => e && typeof e === "object")
      .slice(0, 30)
      .map((e) => ({
        time: e.time == null ? "" : String(e.time),
        summary: e.summary == null ? "" : String(e.summary),
        agent: e.agent == null ? "" : String(e.agent),
        status: e.status == null ? "" : String(e.status),
        files: e.files == null ? "" : String(e.files),
      })),
    empty_reason: _strOrNull(s.empty_reason),
    empty_message: _strOrNull(s.empty_message_cn),
  };
}

async function getMind({ env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return _mindFail(config, "disabled", "embodiment_disabled");
  const [mindRes, sessRes] = await Promise.allSettled([
    _requestJson(config, "/api/dawangshan/mind-full", { timeoutMs }),
    _requestJson(config, "/api/dawangshan/session-memory", { timeoutMs }),
  ]);
  if (mindRes.status !== "fulfilled" || !mindRes.value || typeof mindRes.value !== "object") {
    return _mindFail(config, "unavailable", mindRes.status === "rejected" ? _reasonOf(mindRes.reason) : "bad_payload");
  }
  const result = _mindFail(config, "connected", null);
  result.ok = true;
  result.mind = _pickMind(mindRes.value);
  if (sessRes.status === "fulfilled") {
    const s = sessRes.value;
    if (s && typeof s === "object" && !s.error) result.session = _pickSession(s);
    else if (s && typeof s === "object" && s.error) result.session_reason = String(s.error);
    else result.session_reason = "bad_payload";
  } else {
    result.session_reason = _reasonOf(sessRes.reason);
  }
  return result;
}

function _evolutionFail(config, state, reason) {
  return {
    ok: state === "connected",
    schema: EVOLUTION_SCHEMA,
    state,
    reason: reason || null,
    generated_at: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
    base_url: config.baseUrl,
    loop: null,
    loop_reason: null,
    stats: null,
    stats_reason: null,
    events: [],
    timeline_total: null,
    timeline_reason: null,
  };
}

function _pickLoop(raw) {
  if (!raw || typeof raw !== "object") return null;
  const h = raw.loop_health && typeof raw.loop_health === "object" ? raw.loop_health : raw;
  return {
    overall: _strOrNull(h.overall),
    active_count: _numOrNull(h.active_count),
    total_stages: _numOrNull(h.total_stages),
    completeness_pct: _numOrNull(h.completeness_pct),
    broken_stages: Array.isArray(h.broken_stages) ? h.broken_stages.slice(0, 10) : [],
    weak_stages: Array.isArray(h.weak_stages) ? h.weak_stages.slice(0, 10) : [],
  };
}

function _pickStats(raw) {
  if (!raw || typeof raw !== "object") return null;
  return {
    total: _numOrNull(raw.total),
    pending: _numOrNull(raw.pending),
    accepted: _numOrNull(raw.accepted),
    rejected: _numOrNull(raw.rejected),
    applied: _numOrNull(raw.applied),
    evaluated: _numOrNull(raw.evaluated),
    acceptance_rate_pct: _numOrNull(raw.acceptance_rate_pct),
    application_rate_pct: _numOrNull(raw.application_rate_pct),
    evaluation_rate_pct: _numOrNull(raw.evaluation_rate_pct),
  };
}

function _pickTimeline(raw) {
  if (!raw || typeof raw !== "object") return { events: [], total: null };
  const events = (Array.isArray(raw.events) ? raw.events : [])
    .filter((e) => e && typeof e === "object")
    .slice(0, 20)
    .map((e) => ({
      type: e.type == null ? "" : String(e.type),
      timestamp: _strOrNull(e.timestamp),
      title: e.title == null ? "" : String(e.title),
      detail: e.detail == null ? "" : String(e.detail),
    }));
  return { events, total: _numOrNull(raw.total) };
}

async function getEvolution({ env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  if (!config.enabled) return _evolutionFail(config, "disabled", "embodiment_disabled");
  const [loopRes, statsRes, tlRes] = await Promise.allSettled([
    _requestJson(config, "/api/dawangshan/evolution/loop-status", { timeoutMs }),
    _requestJson(config, "/api/dawangshan/evolution/stats", { timeoutMs }),
    _requestJson(config, "/api/dawangshan/evolution-timeline", { timeoutMs }),
  ]);
  if (loopRes.status !== "fulfilled" || !loopRes.value || typeof loopRes.value !== "object") {
    return _evolutionFail(config, "unavailable", loopRes.status === "rejected" ? _reasonOf(loopRes.reason) : "bad_payload");
  }
  const result = _evolutionFail(config, "connected", null);
  result.ok = true;
  result.loop = _pickLoop(loopRes.value);
  if (statsRes.status === "fulfilled" && statsRes.value && typeof statsRes.value === "object") {
    result.stats = _pickStats(statsRes.value);
  } else {
    result.stats_reason = statsRes.status === "rejected" ? _reasonOf(statsRes.reason) : "bad_payload";
  }
  if (tlRes.status === "fulfilled" && tlRes.value && typeof tlRes.value === "object") {
    const tl = _pickTimeline(tlRes.value);
    result.events = tl.events;
    result.timeline_total = tl.total;
  } else {
    result.timeline_reason = tlRes.status === "rejected" ? _reasonOf(tlRes.reason) : "bad_payload";
  }
  return result;
}

// W6 对话请求校验/净化：桌宠只把有界的 {message, history, session_id} 转给母仓 chat/stream。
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
      mind: { available: false, reason: "embodiment_disabled", promises_count: null, peers_count: null, session_total: null },
      evolution: { available: false, reason: "embodiment_disabled", loop_overall: null, pending: null, applied: null, timeline_total: null },
      growth: { available: false, reason: "embodiment_disabled", channel_status: null, skill_tree_score: null, thinking_nodes: null, clarity_score: null },
    },
  };
  if (!config.enabled) return base;
  const [inbox, situation, todos, mind, evolution, growth] = await Promise.all([
    getInbox("inbox", { env, timeoutMs }),
    getSituation({ env, timeoutMs }),
    getTodos({ env, timeoutMs }),
    getMind({ env, timeoutMs }),
    getEvolution({ env, timeoutMs }),
    getGrowth({ env, timeoutMs }),
  ]);
  const inboxOk = inbox.ok === true;
  const sitOk = situation.ok === true;
  const todosOk = todos.ok === true;
  const mindOk = mind.ok === true;
  const evoOk = evolution.ok === true;
  const growthOk = growth.ok === true;
  const anyOk = inboxOk || sitOk || todosOk || mindOk || evoOk || growthOk;
  return {
    ...base,
    state: anyOk ? "connected" : "unavailable",
    reason: anyOk ? null : inbox.reason || situation.reason || todos.reason || mind.reason || evolution.reason || growth.reason || "unavailable",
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
      mind: {
        available: mindOk,
        reason: mindOk ? null : mind.reason,
        promises_count: mind.mind && mind.mind.promises ? mind.mind.promises.count : null,
        peers_count: mind.mind && mind.mind.peers ? mind.mind.peers.count : null,
        session_total: mind.session ? mind.session.total : null,
      },
      evolution: {
        available: evoOk,
        reason: evoOk ? null : evolution.reason,
        loop_overall: evolution.loop ? evolution.loop.overall : null,
        pending: evolution.stats ? evolution.stats.pending : null,
        applied: evolution.stats ? evolution.stats.applied : null,
        timeline_total: evolution.timeline_total,
      },
      growth: {
        available: growthOk,
        reason: growthOk ? null : growth.reason,
        channel_status: growth.channel ? growth.channel.status : null,
        skill_tree_score: growth.skill_tree ? growth.skill_tree.total_score : null,
        thinking_nodes: growth.thinking ? growth.thinking.nodes_total : null,
        clarity_score: growth.context_gain ? growth.context_gain.clarity_score : null,
      },
    },
  };
}

module.exports = {
  SCHEMA,
  INBOX_SCHEMA,
  SITUATION_SCHEMA,
  TODOS_SCHEMA,
  MIND_SCHEMA,
  EVOLUTION_SCHEMA,
  GROWTH_SCHEMA,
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
  getMind,
  getEvolution,
  getGrowth,
  buildChatPayload,
  getSnapshot,
};
