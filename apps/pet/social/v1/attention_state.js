"use strict";

const { AttentionPolicy } = require("../contracts/attention");
const { validateStateV2, migrateState } = require("../contracts/state_v2");

class AttentionState {
  constructor(state) {
    validateStateV2(state);
    this.state = state;
    this.policy = new AttentionPolicy({ ledger: state.attention_ledger });
  }

  static fromV1(v1State) {
    return new AttentionState(migrateState(v1State));
  }

  admit(pulseId, ts) {
    const result = this.policy.tryAdmit(pulseId, ts);
    if (result.allowed) {
      this.state.attention_ledger = this.policy.snapshot();
    }
    return result;
  }

  snapshot() {
    return this.policy.snapshot();
  }
}

module.exports = { AttentionState };