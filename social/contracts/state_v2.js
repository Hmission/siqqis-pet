"use strict";

const { SocialError } = require("../errors");
const { STATE_SCHEMA } = require("../store");
const { CATALOG_VERSION } = require("./catalog");

const STATE_SCHEMA_V2 = "siqqis.pet.social.state.v2";

function isPlainObject(value) {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function defaultSettings() {
  return { relay_pool: [], local_enabled: false, resonance_enabled: true };
}

function defaultAttentionLedger() {
  return { seen: {}, buckets: {}, hours: {}, days: {} };
}

function defaultStateV2() {
  return {
    schema: STATE_SCHEMA_V2,
    identity: null,
    catalog_version: CATALOG_VERSION,
    attention_ledger: defaultAttentionLedger(),
    traces: [],
    focus: [],
    relationships_legacy: [],
    pending_invites_legacy: [],
    blocked_pulses: [],
    blocked_sessions: [],
    help_pending: [],
    settings: defaultSettings(),
  };
}

function normalizeStateV2(state) {
  if (!isPlainObject(state)) return state;
  return {
    ...defaultStateV2(),
    ...state,
    blocked_pulses: Array.isArray(state.blocked_pulses) ? state.blocked_pulses : [],
    blocked_sessions: Array.isArray(state.blocked_sessions) ? state.blocked_sessions : [],
    help_pending: Array.isArray(state.help_pending) ? state.help_pending : [],
  };
}

function validateStateV2(state) {
  if (!isPlainObject(state)) {
    throw new SocialError("state_invalid", "state 格式不正确（invalid state）", 500);
  }
  if (state.schema !== STATE_SCHEMA_V2) {
    throw new SocialError("state_invalid_schema", `state schema 不正确（expected ${STATE_SCHEMA_V2}）`, 500);
  }
  if (state.identity !== null && !isPlainObject(state.identity)) {
    throw new SocialError("state_invalid_identity", "identity 必须是对象或 null", 500);
  }
  if (state.catalog_version !== CATALOG_VERSION) {
    throw new SocialError("state_invalid_catalog_version", "catalog_version 必须是 1", 500);
  }
  if (!isPlainObject(state.attention_ledger)) {
    throw new SocialError("state_invalid_attention_ledger", "attention_ledger 必须是对象", 500);
  }
  for (const key of ["seen", "buckets", "hours", "days"]) {
    if (!isPlainObject(state.attention_ledger[key])) {
      throw new SocialError("state_invalid_attention_ledger", `attention_ledger 缺少 ${key} 对象`, 500);
    }
  }
  for (const key of ["traces", "focus", "relationships_legacy", "pending_invites_legacy", "blocked_pulses", "blocked_sessions", "help_pending"]) {
    if (!Array.isArray(state[key])) {
      throw new SocialError("state_invalid_array", `${key} 必须是数组`, 500);
    }
  }
  const settings = state.settings;
  if (!isPlainObject(settings)) {
    throw new SocialError("state_invalid_settings", "settings 必须是对象", 500);
  }
  if (!Array.isArray(settings.relay_pool) || typeof settings.local_enabled !== "boolean" || typeof settings.resonance_enabled !== "boolean") {
    throw new SocialError("state_invalid_settings", "settings 缺少 relay_pool/local_enabled/resonance_enabled", 500);
  }
  return state;
}

function legacyRecords(source, idField) {
  if (!isPlainObject(source)) return [];
  const records = [];
  for (const [key, value] of Object.entries(source)) {
    if (!isPlainObject(value)) continue;
    if (value[idField] === undefined || value[idField] === null) {
      records.push({ ...value, [idField]: key });
    } else {
      records.push({ ...value });
    }
  }
  return records;
}

function migrateStateV1(v1) {
  if (!isPlainObject(v1)) {
    throw new SocialError("state_invalid", "v1 state 格式不正确（invalid state）", 500);
  }
  if (v1.schema !== STATE_SCHEMA) {
    throw new SocialError("state_schema_unsupported", `不支持的 state schema（${v1.schema}）`, 500);
  }
  const settings = { ...defaultSettings() };
  if (isPlainObject(v1.settings)) {
    Object.assign(settings, v1.settings);
  }
  return {
    schema: STATE_SCHEMA_V2,
    identity: v1.identity === undefined || v1.identity === null ? null : JSON.parse(JSON.stringify(v1.identity)),
    catalog_version: CATALOG_VERSION,
    attention_ledger: defaultAttentionLedger(),
    traces: [],
    focus: [],
    relationships_legacy: legacyRecords(v1.relationships, "relationship_id"),
    pending_invites_legacy: legacyRecords(v1.pending_invites, "invite_id"),
    blocked_pulses: [],
    blocked_sessions: [],
    help_pending: [],
    settings,
  };
}

function migrateState(state) {
  if (!isPlainObject(state)) {
    throw new SocialError("state_invalid", "state 格式不正确（invalid state）", 500);
  }
  if (state.schema === STATE_SCHEMA_V2) {
    return validateStateV2(normalizeStateV2(JSON.parse(JSON.stringify(state))));
  }
  if (state.schema === STATE_SCHEMA) {
    return validateStateV2(migrateStateV1(state));
  }
  throw new SocialError("state_schema_unsupported", `不支持的 state schema（${state.schema}）`, 500);
}

module.exports = {
  STATE_SCHEMA_V2,
  defaultStateV2,
  defaultSettings,
  defaultAttentionLedger,
  normalizeStateV2,
  validateStateV2,
  migrateStateV1,
  migrateState,
};