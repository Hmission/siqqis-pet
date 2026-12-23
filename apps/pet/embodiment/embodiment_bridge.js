"use strict";
// 具身桥 v1（W0）：桌宠 = dawangshan 具身，经本机回环 HTTP 消费母仓能力。
// 真源在母仓（dawangshan / AIOS），壳内不复制第二份；连不上就诚实报 unavailable，不报 0。
// 契约见 docs/ui/EMBODIMENT_INBOX_CONTRACT.md（siqqis.pet.embodiment.v1 / siqqis.pet.inbox.v1）。

const SCHEMA = "siqqis.pet.embodiment.v1";
const INBOX_SCHEMA = "siqqis.pet.inbox.v1";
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

async function getSnapshot({ env = process.env, timeoutMs } = {}) {
  const config = resolveConfig(env);
  const base = {
    schema: SCHEMA,
    generated_at: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
    mode: config.mode,
    base_url: config.baseUrl,
    state: "disabled",
    reason: "embodiment_disabled",
    capabilities: { inbox: { available: false, reason: "embodiment_disabled", counts: null } },
  };
  if (!config.enabled) return base;
  const inbox = await getInbox("inbox", { env, timeoutMs });
  const ok = inbox.ok === true;
  return {
    ...base,
    state: ok ? "connected" : "unavailable",
    reason: ok ? null : inbox.reason,
    capabilities: {
      inbox: {
        available: ok,
        reason: ok ? null : inbox.reason,
        counts: inbox.counts,
        policy_version: inbox.policy_version,
        config_enabled: inbox.config_enabled,
        config_error: inbox.config_error,
      },
    },
  };
}

module.exports = {
  SCHEMA,
  INBOX_SCHEMA,
  DEFAULT_BASE_URL,
  resolveConfig,
  getInbox,
  ackBatch,
  ackAll,
  restoreBatch,
  getSnapshot,
};
