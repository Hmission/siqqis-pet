"use strict";
const { execFileSync } = require("node:child_process");

// 进程存在只是「开着」，不是「在干活」。枚举失败必须返回 null 让上层报 unknown，
// 不能返回 [] 冒充「全部未运行」。
function probeProcessNames() {
  try {
    if (process.platform === "win32") {
      const out = execFileSync("tasklist", ["/fo", "csv", "/nh"], {
        encoding: "utf8", windowsHide: true, timeout: 8000,
      });
      return out.split(/\r?\n/).map((l) => (l.split('","')[0] || "").replace(/^"/, "").toLowerCase()).filter(Boolean);
    }
    const out = execFileSync("ps", ["-A", "-o", "comm="], { encoding: "utf8", timeout: 8000 });
    return out.split(/\r?\n/).map((s) => s.trim().toLowerCase()).filter(Boolean);
  } catch {
    return null;
  }
}

module.exports = { probeProcessNames };