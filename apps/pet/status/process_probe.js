"use strict";
const { execFileSync, execFile } = require("node:child_process");

// 进程存在只是「开着」，不是「在干活」。枚举失败必须返回 null 让上层报 unknown，
// 不能返回 [] 冒充「全部未运行」。
//
// 2026-12-15 性能：tasklist 单次约 0.7s，渲染层每 5s 轮询 /api/pet/status，
// 同步探测会把 Electron 主进程事件循环每 5s 堵死约 0.7s（见 docs/ui/PET_IDLE_POWER_CONTRACT.md §5.1）。
// 现改为带 TTL 的非阻塞探针：
//   - 未预热（单测/一次性脚本）首次调用保持同步语义，返回值与原实现一致；
//   - 主进程启动时调 warmProcessProbe() 预热 → 之后 probeProcessNames() 永不等子进程，
//     缓存过期只在后台异步刷新，下一次读取自然拿到新名单。
const TTL_MS = Number(process.env.PET_PROBE_TTL_MS) > 0 ? Number(process.env.PET_PROBE_TTL_MS) : 15000;
const cache = { at: 0, names: null, pending: false, asyncOnly: false };

function parseWindows(out) {
  return out.split(/\r?\n/).map((l) => (l.split('","')[0] || "").replace(/^"/, "").toLowerCase()).filter(Boolean);
}

function parsePosix(out) {
  return out.split(/\r?\n/).map((s) => s.trim().toLowerCase()).filter(Boolean);
}

function runSync() {
  try {
    if (process.platform === "win32") {
      const out = execFileSync("tasklist", ["/fo", "csv", "/nh"], {
        encoding: "utf8", windowsHide: true, timeout: 8000,
      });
      return parseWindows(out);
    }
    const out = execFileSync("ps", ["-A", "-o", "comm="], { encoding: "utf8", timeout: 8000 });
    return parsePosix(out);
  } catch {
    return null;
  }
}

function refreshAsync() {
  if (cache.pending) return;
  cache.pending = true;
  const done = (err, stdout) => {
    cache.pending = false;
    cache.at = Date.now();
    if (err) return; // 失败：保留旧名单（如有）；无旧名单 → null → unknown
    try {
      cache.names = process.platform === "win32" ? parseWindows(String(stdout)) : parsePosix(String(stdout));
    } catch {
      /* 解析失败保留旧值 */
    }
  };
  if (process.platform === "win32") {
    execFile("tasklist", ["/fo", "csv", "/nh"], {
      encoding: "utf8", windowsHide: true, timeout: 8000, maxBuffer: 4 * 1024 * 1024,
    }, done);
  } else {
    execFile("ps", ["-A", "-o", "comm="], { encoding: "utf8", timeout: 8000 }, done);
  }
}

function warmProcessProbe() {
  cache.asyncOnly = true;
  if (cache.names === null && !cache.pending) refreshAsync();
}

function probeProcessNames() {
  const now = Date.now();
  if (cache.names === null) {
    if (cache.asyncOnly) {
      if (!cache.pending && (cache.at === 0 || now - cache.at >= TTL_MS)) refreshAsync();
      return null;
    }
    // 失败/超时（null）同样进入 TTL 缓存：一个 TTL 内不再重复阻塞主进程，到期再试。
    if (cache.at !== 0 && now - cache.at < TTL_MS) return null;
    cache.names = runSync();
    cache.at = Date.now();
    return cache.names;
  }
  if (now - cache.at >= TTL_MS) refreshAsync();
  return cache.names;
}

module.exports = { probeProcessNames, warmProcessProbe, TTL_MS };