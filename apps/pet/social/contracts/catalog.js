"use strict";

const { SocialError } = require("../errors");

const CATALOG_VERSION = 1;

const STATUS_CODES = Object.freeze(["working", "focus", "break", "stuck", "off", "goodnight", "away", "thinking"]);
const STATUS_LABELS = Object.freeze({
  working: "开工",
  focus: "专注",
  break: "休息",
  stuck: "卡住",
  off: "收工",
  goodnight: "晚安",
  away: "离开",
  thinking: "在想",
});

const GESTURE_CODES = Object.freeze(["nod", "wave", "tea", "cheer", "ladder", "thanks", "received", "wait"]);
const GESTURE_LABELS = Object.freeze({
  nod: "点头",
  wave: "挥手",
  tea: "递茶",
  cheer: "加油",
  ladder: "梯子",
  thanks: "谢谢",
  received: "收到",
  wait: "稍等",
});

const INVITE_CODES = Object.freeze(["focus_25", "visit", "tea"]);
const INVITE_LABELS = Object.freeze({
  focus_25: "一起专注 25",
  visit: "来串门",
  tea: "喝杯茶",
});

const PACKAGE_TYPES = Object.freeze(["companion_25", "checklist", "review_walk", "postcard"]);
const PACKAGE_LABELS = Object.freeze({
  companion_25: "25 分钟陪伴",
  checklist: "固定检查清单",
  review_walk: "评审陪跑",
  postcard: "明信片资产 ID",
});

const COUNTS = Object.freeze({
  statuses: STATUS_CODES.length,
  gestures: GESTURE_CODES.length,
  invites: INVITE_CODES.length,
  help_packages: PACKAGE_TYPES.length,
});

function assertStatus(code) {
  if (!STATUS_CODES.includes(code)) {
    throw new SocialError("catalog_invalid_status", `未知状态码（unknown status: ${code}）`, 400);
  }
  return code;
}

function assertGesture(code) {
  if (!GESTURE_CODES.includes(code)) {
    throw new SocialError("catalog_invalid_gesture", `未知手势码（unknown gesture: ${code}）`, 400);
  }
  return code;
}

function assertInvite(code) {
  if (!INVITE_CODES.includes(code)) {
    throw new SocialError("catalog_invalid_invite", `未知邀请码（unknown invite: ${code}）`, 400);
  }
  return code;
}

function assertPackageType(code) {
  if (!PACKAGE_TYPES.includes(code)) {
    throw new SocialError("catalog_invalid_package", `未知帮助包类型（unknown package: ${code}）`, 400);
  }
  return code;
}

module.exports = {
  CATALOG_VERSION,
  STATUS_CODES,
  STATUS_LABELS,
  GESTURE_CODES,
  GESTURE_LABELS,
  INVITE_CODES,
  INVITE_LABELS,
  PACKAGE_TYPES,
  PACKAGE_LABELS,
  COUNTS,
  assertStatus,
  assertGesture,
  assertInvite,
  assertPackageType,
};