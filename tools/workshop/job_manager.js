"use strict";

/**
 * 本地作业生命周期管理器（最小版）。
 *
 * 只解决一件事：宿主（桌宠窗口 / Electron 主进程）退出或重启时，作业状态必须如实收口，
 * 不允许出现「runner 被杀 → job.json 永远 running」的假状态。
 *
 * 边界
 * ----
 * - 只管理本地作业记录；队列任务的对账仍归 reconcile_job.py。
 * - 没有队列 id 的本地作业（图像模式）没有可回查的真值，中断即如实标记失败。
 */
const fs = require("fs");
const path = require("path");

const TERMINAL = new Set(["done", "failed", "stalled"]);
const ABORT_LABEL = "已中断";

function jobPath(jobDir) {
  return path.join(jobDir, "job.json");
}

function nowIso() {
  return new Date().toISOString();
}

function readJob(jobDir) {
  try {
    return JSON.parse(fs.readFileSync(jobPath(jobDir), "utf8"));
  } catch {
    return null;
  }
}

function writeJobAtomic(jobDir, state) {
  const file = jobPath(jobDir);
  const tmp = file + ".tmp";
  fs.writeFileSync(tmp, JSON.stringify(state, null, 2), "utf8");
  try {
    fs.renameSync(tmp, file);
  } catch {
    // Windows 上目标已存在时 rename 可能失败：删后改名（工坊作业文件很小，窗口期可忽略）。
    fs.rmSync(file, { force: true });
    fs.renameSync(tmp, file);
  }
}

function markJobFailed(jobDir, reason, current) {
  const state = current || readJob(jobDir);
  if (!state || TERMINAL.has(String(state.status))) return false;
  state.status = "failed";
  state.stage = "failed";
  state.stage_label = ABORT_LABEL;
  state.error = String(reason || "作业被中断").slice(0, 600);
  state.updated_at = nowIso();
  writeJobAtomic(jobDir, state);
  return true;
}

/**
 * 宿主退出时收口当前作业。
 * @returns {boolean} 是否真的改了状态
 */
function abortJob(jobDir, reason) {
  return markJobFailed(jobDir, reason || "宿主退出：作业被中断（未完成）");
}

/**
 * 启动时清扫上次遗留的非终态作业。
 *
 * - 有 queue_job_id：交给 reconcile_job.py 按队列真值收口（不在这里猜）。
 * - 没有 queue_job_id：本地作业，没有可回查真值，如实标记失败，避免永远 running。
 */
function sweepJobs(jobsDir, options = {}) {
  const spawnReconcile = typeof options.spawnReconcile === "function" ? options.spawnReconcile : () => {};
  const summary = {
    scanned: 0,
    terminal: 0,
    aborted: [],
    queuedForReconcile: [],
    invalid: [],
  };
  let names = [];
  try {
    names = fs.readdirSync(jobsDir);
  } catch {
    return summary;
  }
  for (const name of names) {
    const dir = path.join(jobsDir, name);
    let isDir = false;
    try {
      isDir = fs.statSync(dir).isDirectory();
    } catch {
      isDir = false;
    }
    if (!isDir) continue;
    summary.scanned += 1;
    const state = readJob(dir);
    if (!state) {
      summary.invalid.push(name);
      continue;
    }
    if (TERMINAL.has(String(state.status))) {
      summary.terminal += 1;
      continue;
    }
    if (state.queue_job_id) {
      try {
        spawnReconcile(dir);
        summary.queuedForReconcile.push(name);
      } catch {
        // 对账进程起不来时不改状态：状态查询时会再试。
      }
      continue;
    }
    if (markJobFailed(dir, `宿主中断：本地作业没有队列可回查，按失败收口（原状态 ${state.status || "unknown"}）`, state)) {
      summary.aborted.push(name);
    }
  }
  return summary;
}

module.exports = {
  ABORT_LABEL,
  TERMINAL,
  abortJob,
  markJobFailed,
  readJob,
  sweepJobs,
  writeJobAtomic,
};