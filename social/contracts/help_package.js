"use strict";

const { SocialError } = require("../errors");
const { assertPackageType, assertChecklistId, assertPostcardAssetId, CATALOG_VERSION } = require("./catalog");

const HELP_PACKAGE_SCHEMA = "siqqis.help_package.v1";
const PAYLOAD_RULES = Object.freeze({
  companion_25: Object.freeze([]),
  review_walk: Object.freeze([]),
  checklist: Object.freeze(["checklist_id"]),
  postcard: Object.freeze(["asset_id"]),
});

const HELP_PACKAGE_KEYS = Object.freeze([
  "kind",
  "package_id",
  "package_type",
  "catalog_version",
  "payload",
  "from_pet",
  "to_pet",
  "sig",
]);

const BANNED_KEYS = Object.freeze([
  "text",
  "content",
  "message",
  "body",
  "note",
  "file",
  "url",
  "link",
  "image",
  "intro",
  "template",
  "config",
  "code",
  "content_ref",
]);

const PET_ID_RE = /^ed25519:[0-9a-zA-Z_-]+$/;

function isPlainObject(value) {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function validateHelpPackage(pkg) {
  if (!isPlainObject(pkg)) {
    throw new SocialError("help_package_invalid", "帮助包格式不正确（invalid help package）", 400);
  }
  for (const key of Object.keys(pkg)) {
    if (BANNED_KEYS.includes(key)) {
      throw new SocialError("help_package_free_content", `帮助包不允许自由内容字段（banned key: ${key}）`, 400);
    }
    if (!HELP_PACKAGE_KEYS.includes(key)) {
      throw new SocialError("help_package_unknown_key", `帮助包包含未知字段（unknown key: ${key}）`, 400);
    }
  }
  if (pkg.kind !== HELP_PACKAGE_SCHEMA) {
    throw new SocialError("help_package_invalid_kind", "帮助包类型不正确（invalid help package kind）", 400);
  }
  if (typeof pkg.package_id !== "string" || !pkg.package_id.trim()) {
    throw new SocialError("help_package_invalid_id", "帮助包缺少 package_id", 400);
  }
  assertPackageType(pkg.package_type);
  if (pkg.catalog_version !== CATALOG_VERSION) {
    throw new SocialError("help_package_invalid_catalog_version", "帮助包 catalog_version 必须是 1", 400);
  }
  if (!isPlainObject(pkg.payload)) {
    throw new SocialError("help_package_payload_invalid", "帮助包 payload 必须是对象", 400);
  }
  const allowedKeys = PAYLOAD_RULES[pkg.package_type];
  const payloadKeys = Object.keys(pkg.payload);
  for (const key of payloadKeys) {
    if (!allowedKeys.includes(key)) {
      throw new SocialError("help_package_payload_unknown_key", `帮助包 ${pkg.package_type} 的 payload 不允许字段 ${key}`, 400);
    }
    if (typeof pkg.payload[key] !== "string" || !pkg.payload[key].trim()) {
      throw new SocialError("help_package_payload_invalid_value", `帮助包 payload.${key} 必须是非空字符串`, 400);
    }
  }
  if (payloadKeys.length !== allowedKeys.length) {
    throw new SocialError("help_package_payload_missing_key", `帮助包 ${pkg.package_type} 的 payload 必须且只能包含 ${allowedKeys.join(",") || "（空对象）"}`, 400);
  }
  if (pkg.package_type === "checklist") {
    try {
      assertChecklistId(pkg.payload.checklist_id);
    } catch {
      throw new SocialError("help_package_payload_unknown_id", `帮助包 payload.checklist_id 未登记（unknown checklist: ${pkg.payload.checklist_id}）`, 400);
    }
  }
  if (pkg.package_type === "postcard") {
    try {
      assertPostcardAssetId(pkg.payload.asset_id);
    } catch {
      throw new SocialError("help_package_payload_unknown_id", `帮助包 payload.asset_id 未登记（unknown postcard asset: ${pkg.payload.asset_id}）`, 400);
    }
  }
  if (typeof pkg.from_pet !== "string" || !PET_ID_RE.test(pkg.from_pet)) {
    throw new SocialError("help_package_invalid_from", "from_pet 必须是 ed25519:<key> 形式", 400);
  }
  if (typeof pkg.to_pet !== "string" || !PET_ID_RE.test(pkg.to_pet)) {
    throw new SocialError("help_package_invalid_to", "to_pet 必须是 ed25519:<key> 形式", 400);
  }
  if (typeof pkg.sig !== "string" || !pkg.sig.trim()) {
    throw new SocialError("help_package_invalid_sig", "帮助包缺少签名", 400);
  }
  return pkg;
}

module.exports = {
  HELP_PACKAGE_SCHEMA,
  HELP_PACKAGE_KEYS,
  PAYLOAD_RULES,
  BANNED_KEYS,
  validateHelpPackage,
};