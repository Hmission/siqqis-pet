"use strict";

const { bucketKey } = require("../contracts/pulse");

const BUCKET_MS = 10 * 60 * 1000;

function bucketStart(now) {
  if (!Number.isFinite(now)) {
    throw new TypeError("now 必须是有限数字（ms）");
  }
  return Math.floor(now / BUCKET_MS) * BUCKET_MS;
}

function nextBucketStart(now) {
  return bucketStart(now) + BUCKET_MS;
}

function currentBucket(now) {
  return bucketKey(now);
}

module.exports = {
  BUCKET_MS,
  bucketStart,
  nextBucketStart,
  currentBucket,
};