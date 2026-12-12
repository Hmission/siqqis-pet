"use strict";

const { SocialError } = require("../errors");

const TRANSPORT_IDS = Object.freeze(["manual", "local", "nostr", "composite"]);
const RESONANCE_CHANNEL_ROOT = "siqqis-resonance-v1";
const TIME_BUCKET_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/;
const HASH_RE = /^[0-9a-f]{8,64}$/;

// 可寻址事件槽位（NIP-01 kind 30000-39999 按 kind+pubkey+d 唯一）。
// 固定槽位 = 同一节点在 relay 上只保留“当前这一条脉冲”，新脉冲覆盖旧脉冲。
const PULSE_SLOT = "pulse";
// NIP-40 过期秒数：自时间桶起点起算 30 分钟（桶长 10 分钟 + 20 分钟宽限）。
const PULSE_EXPIRATION_SECONDS = 1800;

function buildResonanceChannel({ timeBucket, geoBandHash, tagHash }) {
  if (typeof timeBucket !== "string" || !TIME_BUCKET_RE.test(timeBucket)) {
    throw new SocialError("transport_invalid_bucket", "频道时间桶格式不正确（invalid time bucket）", 400);
  }
  if (typeof geoBandHash !== "string" || !HASH_RE.test(geoBandHash)) {
    throw new SocialError("transport_invalid_geo_hash", "频道地理带哈希格式不正确", 400);
  }
  if (typeof tagHash !== "string" || !HASH_RE.test(tagHash)) {
    throw new SocialError("transport_invalid_tag_hash", "频道标签哈希格式不正确", 400);
  }
  return `${RESONANCE_CHANNEL_ROOT}/${timeBucket}/${geoBandHash}/${tagHash}`;
}

function bucketStartSeconds(timeBucket) {
  if (typeof timeBucket !== "string" || !TIME_BUCKET_RE.test(timeBucket)) return null;
  const ms = Date.parse(`${timeBucket}:00Z`);
  return Number.isFinite(ms) ? Math.floor(ms / 1000) : null;
}

function publishExpiration(timeBucket) {
  const start = bucketStartSeconds(timeBucket);
  return start === null ? null : start + PULSE_EXPIRATION_SECONDS;
}

function validateTransportAdapter(adapter) {
  if (!adapter || typeof adapter !== "object" || Array.isArray(adapter)) {
    throw new SocialError("transport_invalid_adapter", "传输适配器格式不正确（invalid adapter）", 400);
  }
  if (!TRANSPORT_IDS.includes(adapter.id)) {
    throw new SocialError("transport_unknown_id", `未知传输类型（unknown transport id: ${adapter.id}）`, 400);
  }
  for (const method of ["publish", "subscribe", "health"]) {
    if (typeof adapter[method] !== "function") {
      throw new SocialError("transport_missing_method", `传输适配器缺少 ${method}()`, 400);
    }
  }
  // publishMany 是可选的多频道批量发布能力：支持它的适配器把“一次脉冲”发成一个事件，
  // 不支持的适配器由运行时回退成逐频道 publish。
  if (adapter.publishMany !== undefined && typeof adapter.publishMany !== "function") {
    throw new SocialError("transport_invalid_publish_many", "publishMany 必须是函数", 400);
  }
  return adapter;
}

module.exports = {
  TRANSPORT_IDS,
  RESONANCE_CHANNEL_ROOT,
  PULSE_SLOT,
  PULSE_EXPIRATION_SECONDS,
  bucketStartSeconds,
  publishExpiration,
  buildResonanceChannel,
  validateTransportAdapter,
};