"use strict";

const crypto = require("node:crypto");
const {
  FOCUS_SCHEMA,
  DEFAULT_DURATION_MINUTES,
  DEFAULT_GRACE_SECONDS,
  assertTransition,
  validateFocus,
} = require("../contracts/focus");
const { signObject, verifyObject } = require("./object_sign");

function createFocus({
  focusId,
  fromPet,
  toPet,
  durationMinutes = DEFAULT_DURATION_MINUTES,
  startAt,
  graceSeconds = DEFAULT_GRACE_SECONDS,
  privateKey,
} = {}) {
  const draft = {
    kind: FOCUS_SCHEMA,
    focus_id: focusId || crypto.randomUUID(),
    from_pet: fromPet,
    to_pet: toPet,
    duration_minutes: durationMinutes,
    start_at: startAt,
    grace_seconds: graceSeconds,
    state: "invited",
  };
  return validateFocus(signObject(draft, privateKey));
}

function transitionFocus(focus, toState, privateKey) {
  validateFocus(focus);
  assertTransition(focus.state, toState);
  const draft = { ...focus, state: toState };
  return validateFocus(signObject(draft, privateKey));
}

function verifyFocus(focus, publicKey) {
  validateFocus(focus);
  verifyObject(focus, publicKey);
  return true;
}

module.exports = {
  createFocus,
  transitionFocus,
  verifyFocus,
};