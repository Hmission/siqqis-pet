"use strict";

const { SocialError } = require("../errors");
const {
  STATUS_CODES,
  STATUS_LABELS,
  GESTURE_CODES,
  GESTURE_LABELS,
  INVITE_CODES,
  INVITE_LABELS,
  PACKAGE_TYPES,
  PACKAGE_LABELS,
  CHECKLIST_IDS,
  CHECKLIST_LABELS,
  POSTCARD_ASSET_IDS,
  POSTCARD_ASSET_LABELS,
} = require("../contracts/catalog");

const KINDS = Object.freeze({
  status: { codes: STATUS_CODES, labels: STATUS_LABELS },
  gesture: { codes: GESTURE_CODES, labels: GESTURE_LABELS },
  invite: { codes: INVITE_CODES, labels: INVITE_LABELS },
  package: { codes: PACKAGE_TYPES, labels: PACKAGE_LABELS },
  checklist: { codes: CHECKLIST_IDS, labels: CHECKLIST_LABELS },
  postcard: { codes: POSTCARD_ASSET_IDS, labels: POSTCARD_ASSET_LABELS },
});

function list(kind) {
  const entry = KINDS[kind];
  if (!entry) {
    throw new SocialError("catalog_unknown_kind", `未知目录种类（unknown kind: ${kind}）`, 400);
  }
  return entry.codes.map((code) => ({ code, label: entry.labels[code] }));
}

function listStatuses() {
  return list("status");
}

function listGestures() {
  return list("gesture");
}

function listInvites() {
  return list("invite");
}

function listPackages() {
  return list("package");
}

function listChecklists() {
  return list("checklist");
}

function listPostcards() {
  return list("postcard");
}

function labelOf(kind, code) {
  const entry = KINDS[kind];
  if (!entry) {
    throw new SocialError("catalog_unknown_kind", `未知目录种类（unknown kind: ${kind}）`, 400);
  }
  if (!entry.codes.includes(code)) {
    throw new SocialError("catalog_unknown_code", `未知 ${kind} 码（unknown code: ${code}）`, 400);
  }
  return entry.labels[code];
}

module.exports = {
  listStatuses,
  listGestures,
  listInvites,
  listPackages,
  listChecklists,
  listPostcards,
  labelOf,
};