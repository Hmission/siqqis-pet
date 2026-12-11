"use strict";

const { SocialError } = require("../errors");

const FOCUS_SCHEMA = "siqqis.focus.v1";
const FOCUS_STATES = Object.freeze(["invited", "running", "completed", "cancelled"]);
const FOCUS_TRANSITIONS = Object.freeze({
  invited: Object.freeze(["running", "cancelled"]),
  running: Object.freeze(["completed", "cancelled"]),
  completed: Object.freeze([]),
  cancelled: Object.freeze([]),
});
const DURATION_MINUTES = Object.freeze([25, 45]);
const DEFAULT_DURATION_MINUTES = 25;
const DEFAULT_GRACE_SECONDS = 120;
const MAX_GRACE_SECONDS = 3600;

const FOCUS_KEYS = Object.freeze([
  "kind",
  "focus_id",
  "from_pet",
  "to_pet",
  "duration_minutes",
  "start_at",
  "grace_seconds",
  "state",
  "sig",
]);

const PET_ID_RE = /^ed25519:[0-9a-zA-Z_-]+$/;

function canTransition(from, to) {
  return Boolean(FOCUS_TRANSITIONS[from] && FOCUS_TRANSITIONS[from].includes(to));
}

function assertTransition(from, to) {
  if (!FOCUS_STATES.includes(from) || !FOCUS_STATES.includes(to)) {
    throw new SocialError("focus_invalid_state", `未知专注状态（unknown state: ${from} -> ${to}）`, 400);
  }
  if (!canTransition(from, to)) {
    throw new SocialError("focus_invalid_transition", `非法专注状态转移（${from} -> ${to}）`, 409);
  }
  return to;
}

function validateFocus(focus) {
  if (!focus || typeof focus !== "object" || Array.isArray(focus)) {
    throw new SocialError("focus_invalid", "专注格式不正确（invalid focus）", 400);
  }
  for (const key of Object.keys(focus)) {
    if (!FOCUS_KEYS.includes(key)) {
      throw new SocialError("focus_unknown_key", `专注包含未知字段（unknown key: ${key}）`, 400);
    }
  }
  if (focus.kind !== FOCUS_SCHEMA) {
    throw new SocialError("focus_invalid_kind", "专注类型不正确（invalid focus kind）", 400);
  }
  if (typeof focus.focus_id !== "string" || !focus.focus_id.trim()) {
    throw new SocialError("focus_invalid_id", "专注缺少 focus_id", 400);
  }
  if (typeof focus.from_pet !== "string" || !PET_ID_RE.test(focus.from_pet)) {
    throw new SocialError("focus_invalid_from", "from_pet 必须是 ed25519:<key> 形式", 400);
  }
  if (typeof focus.to_pet !== "string" || !PET_ID_RE.test(focus.to_pet)) {
    throw new SocialError("focus_invalid_to", "to_pet 必须是 ed25519:<key> 形式", 400);
  }
  if (!DURATION_MINUTES.includes(focus.duration_minutes)) {
    throw new SocialError("focus_invalid_duration", "V1 专注时长只允许 25/45 分钟", 400);
  }
  if (typeof focus.start_at !== "string" || !Number.isFinite(Date.parse(focus.start_at))) {
    throw new SocialError("focus_invalid_start_at", "start_at 必须是 ISO 时间", 400);
  }
  if (
    !Number.isInteger(focus.grace_seconds) ||
    focus.grace_seconds < 0 ||
    focus.grace_seconds > MAX_GRACE_SECONDS
  ) {
    throw new SocialError("focus_invalid_grace", "grace_seconds 必须是 0-3600 的整数", 400);
  }
  if (!FOCUS_STATES.includes(focus.state)) {
    throw new SocialError("focus_invalid_state", `未知专注状态（unknown state: ${focus.state}）`, 400);
  }
  if (typeof focus.sig !== "string" || !focus.sig.trim()) {
    throw new SocialError("focus_invalid_sig", "专注缺少签名", 400);
  }
  return focus;
}

module.exports = {
  FOCUS_SCHEMA,
  FOCUS_STATES,
  FOCUS_TRANSITIONS,
  FOCUS_KEYS,
  DURATION_MINUTES,
  DEFAULT_DURATION_MINUTES,
  DEFAULT_GRACE_SECONDS,
  canTransition,
  assertTransition,
  validateFocus,
};