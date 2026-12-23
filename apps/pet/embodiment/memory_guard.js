"use strict";
// W5 长跑内存守卫：桌宠 Electron 进程族 workingSet 超阈值且空闲时优雅 relaunch。
// 只统计 Electron 自身进程指标（app.getAppMetrics），不含内嵌 core（core 独立 supervisor 存活，重启桌宠不断 core）。
// env：PET_MEMORY_GUARD=off 关闭；PET_MEMORY_GUARD_MB 阈值（默认 1100MB）；PET_MEMORY_GUARD_INTERVAL_MS 默认 300000。

const OFF_VALUES = ["off", "0", "false", "disabled", "no"];
const DEFAULT_THRESHOLD_MB = 1100;
const DEFAULT_INTERVAL_MS = 300000;

function resolveGuardConfig(env = process.env) {
  const raw = env.PET_MEMORY_GUARD;
  const off = raw != null && OFF_VALUES.includes(String(raw).trim().toLowerCase());
  const thr = Number(env.PET_MEMORY_GUARD_MB);
  const iv = Number(env.PET_MEMORY_GUARD_INTERVAL_MS);
  return {
    enabled: !off,
    thresholdMb: Number.isFinite(thr) && thr > 200 ? thr : DEFAULT_THRESHOLD_MB,
    intervalMs: Number.isFinite(iv) && iv >= 30000 ? iv : DEFAULT_INTERVAL_MS,
  };
}

function sumMetricsMb(metrics) {
  let kb = 0;
  for (const m of metrics || []) {
    const mem = m && m.memory;
    if (mem && Number.isFinite(Number(mem.workingSetSize))) {
      kb += Number(mem.workingSetSize);
    }
  }
  return Math.round((kb / 1024) * 10) / 10;
}

function evaluate({ totalMb, thresholdMb, busy }) {
  if (!Number.isFinite(Number(totalMb))) {
    return { action: "skip", reason: "invalid_metric" };
  }
  if (busy) {
    return { action: "skip", reason: "busy", totalMb: Number(totalMb) };
  }
  if (Number(totalMb) >= Number(thresholdMb)) {
    return { action: "restart", reason: "rss_over", totalMb: Number(totalMb), thresholdMb: Number(thresholdMb) };
  }
  return { action: "ok", totalMb: Number(totalMb), thresholdMb: Number(thresholdMb) };
}

module.exports = {
  DEFAULT_THRESHOLD_MB,
  DEFAULT_INTERVAL_MS,
  resolveGuardConfig,
  sumMetricsMb,
  evaluate,
};
