"use strict";

const { SocialError } = require("../errors");
const { bucketKey } = require("./pulse");

const BUDGET = Object.freeze({
  per_bucket: 1,
  per_hour: 3,
  per_day: 10,
  exposures_per_pulse: 1,
});

const REASONS = Object.freeze([
  "duplicate_pulse",
  "bucket_full",
  "hour_full",
  "day_full",
]);

function isPlainObject(value) {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function emptyLedger() {
  return { seen: {}, buckets: {}, hours: {}, days: {} };
}

function hourKeyOf(bucket) {
  return String(bucket).slice(0, 13);
}

function dayKeyOf(bucket) {
  return String(bucket).slice(0, 10);
}

class AttentionPolicy {
  constructor({ ledger } = {}) {
    this.ledger = ledger ? restoreLedger(ledger) : emptyLedger();
  }

  getBudget() {
    return BUDGET;
  }

  tryAdmit(pulseId, ts) {
    if (typeof pulseId !== "string" || !pulseId.trim()) {
      throw new SocialError("attention_invalid_pulse_id", "pulseId 必须是非空字符串", 400);
    }
    if (!Number.isFinite(ts)) {
      throw new SocialError("attention_invalid_time", "时间戳必须是有限数字", 400);
    }
    const bucket = bucketKey(ts);
    const hour = hourKeyOf(bucket);
    const day = dayKeyOf(bucket);
    const { seen, buckets, hours, days } = this.ledger;

    if ((seen[pulseId] || 0) >= BUDGET.exposures_per_pulse) {
      return { allowed: false, reason: "duplicate_pulse", bucket, hour, day };
    }
    if ((buckets[bucket] || 0) >= BUDGET.per_bucket) {
      return { allowed: false, reason: "bucket_full", bucket, hour, day };
    }
    if ((hours[hour] || 0) >= BUDGET.per_hour) {
      return { allowed: false, reason: "hour_full", bucket, hour, day };
    }
    if ((days[day] || 0) >= BUDGET.per_day) {
      return { allowed: false, reason: "day_full", bucket, hour, day };
    }

    seen[pulseId] = (seen[pulseId] || 0) + 1;
    buckets[bucket] = (buckets[bucket] || 0) + 1;
    hours[hour] = (hours[hour] || 0) + 1;
    days[day] = (days[day] || 0) + 1;
    return { allowed: true, reason: null, bucket, hour, day };
  }

  snapshot() {
    return JSON.parse(JSON.stringify(this.ledger));
  }
}

function restoreLedger(ledger) {
  if (!isPlainObject(ledger)) {
    throw new SocialError("attention_ledger_invalid", "注意力账本格式不正确", 500);
  }
  for (const key of ["seen", "buckets", "hours", "days"]) {
    if (!isPlainObject(ledger[key])) {
      throw new SocialError("attention_ledger_invalid", `注意力账本缺少 ${key}`, 500);
    }
  }
  return {
    seen: { ...ledger.seen },
    buckets: { ...ledger.buckets },
    hours: { ...ledger.hours },
    days: { ...ledger.days },
  };
}

module.exports = {
  BUDGET,
  REASONS,
  AttentionPolicy,
  emptyLedger,
  restoreLedger,
};