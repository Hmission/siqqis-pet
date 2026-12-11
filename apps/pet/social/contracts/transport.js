"use strict";

const { SocialError } = require("../errors");

const TRANSPORT_IDS = Object.freeze(["manual", "local", "nostr"]);
const RESONANCE_CHANNEL_ROOT = "siqqis-resonance-v1";
const TIME_BUCKET_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/;
const HASH_RE = /^[0-9a-f]{8,64}$/;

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
  return adapter;
}

module.exports = {
  TRANSPORT_IDS,
  RESONANCE_CHANNEL_ROOT,
  buildResonanceChannel,
  validateTransportAdapter,
};