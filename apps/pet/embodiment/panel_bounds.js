"use strict";
// 面板缩放几何（纯函数，不依赖 Electron，便于单测）。
// 关键：所有上限/夹紧都按「桌宠当前所在显示器」的 workArea 计算，不得写死主显示器；
// 否则把桌宠拖到副屏后再缩放，会被主屏 workArea 夹回主屏边缘。

const PANEL_BASE_W = 560;
const PANEL_BASE_H = 760;
const PANEL_MARGIN = 24;
const PANEL_MIN_SCALE = 0.5;
const PANEL_MAX_SCALE = 2;

function scaleToSize(scale, workArea) {
  const wa = workArea || { x: 0, y: 0, width: 1920, height: 1080 };
  let s = Number(scale);
  if (!Number.isFinite(s)) s = 1;
  s = Math.min(PANEL_MAX_SCALE, Math.max(PANEL_MIN_SCALE, s));
  s = Math.min(s, (wa.width - PANEL_MARGIN * 2) / PANEL_BASE_W, (wa.height - PANEL_MARGIN * 2) / PANEL_BASE_H);
  return { scale: s, width: Math.round(PANEL_BASE_W * s), height: Math.round(PANEL_BASE_H * s), wa };
}

// anchor = 缩放后窗口左上角期望坐标（由拖动的边决定，保对边不动）；
// 缺省回落到「贴该 workArea 右下」的出厂位；最后夹紧在 workArea 内。
function panelScaleBounds(scale, anchor = null, workArea = null) {
  const { scale: s, width, height, wa } = scaleToSize(scale, workArea);
  let x = anchor && Number.isFinite(anchor.x) ? anchor.x : wa.x + wa.width - width - PANEL_MARGIN;
  let y = anchor && Number.isFinite(anchor.y) ? anchor.y : wa.y + wa.height - height - PANEL_MARGIN;
  x = Math.min(Math.max(x, wa.x), wa.x + wa.width - width);
  y = Math.min(Math.max(y, wa.y), wa.y + wa.height - height);
  return {
    scale: s,
    bounds: { x: Math.round(x), y: Math.round(y), width, height },
  };
}

// 无显式锚点（Ctrl+滚轮微调等）：以当前窗口中心为锚，缩放留在原地、不跳屏。
function centeredAnchor(bounds, scale, workArea) {
  const { width, height } = scaleToSize(scale, workArea);
  return {
    x: bounds.x + bounds.width / 2 - width / 2,
    y: bounds.y + bounds.height / 2 - height / 2,
  };
}

module.exports = {
  PANEL_BASE_W,
  PANEL_BASE_H,
  PANEL_MARGIN,
  PANEL_MIN_SCALE,
  PANEL_MAX_SCALE,
  scaleToSize,
  panelScaleBounds,
  centeredAnchor,
};
