"use strict";

const { SocialError } = require("../errors");
const { validateTrace } = require("../contracts/trace");
const { validateStateV2 } = require("../contracts/state_v2");

const MAX_TRACES = 100;

class TraceStore {
  constructor(state) {
    validateStateV2(state);
    this.state = state;
  }

  add(trace) {
    validateTrace(trace);
    if (this.state.traces.some((item) => item.trace_id === trace.trace_id)) {
      return false;
    }
    this.state.traces.unshift({
      ...trace,
      payload: { ...trace.payload },
    });
    if (this.state.traces.length > MAX_TRACES) {
      this.state.traces.length = MAX_TRACES;
    }
    return true;
  }

  list({ objectType } = {}) {
    const items = this.state.traces.map((trace) => ({
      ...trace,
      payload: { ...trace.payload },
    }));
    if (objectType === undefined) return items;
    return items.filter((trace) => trace.object_type === objectType);
  }

  remove(traceId) {
    const before = this.state.traces.length;
    this.state.traces = this.state.traces.filter((trace) => trace.trace_id !== traceId);
    return this.state.traces.length !== before;
  }

  clear() {
    const count = this.state.traces.length;
    this.state.traces = [];
    return count;
  }

  size() {
    return this.state.traces.length;
  }
}

module.exports = {
  MAX_TRACES,
  TraceStore,
};