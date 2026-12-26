// 形象选择跨重启保留：切换 → 落盘 → 重启仍是同一形象（用户可见承诺，必须防回归）。
//
// 为什么要真启两次：持久化写点挂在主进程的 did-navigate 上，
// 单测读不到 Electron 的导航事件；只测读文件会漏掉"根本没写"这一半。
// 隔离：独立 userData + 独立数据根，绝不碰用户真实设置。
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { spawn, spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import WebSocket from "ws";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const EXE =
  process.platform === "win32"
    ? path.join(ROOT, "node_modules", "electron", "dist", "electron.exe")
    : path.join(ROOT, "node_modules", ".bin", "electron");

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const WORK = fs.mkdtempSync(path.join(os.tmpdir(), "petpack-persist-"));
const UD = path.join(WORK, "ud");
const DATA = path.join(WORK, "data");
fs.mkdirSync(DATA, { recursive: true });

const freePort = () =>
  new Promise((res) => {
    const s = net.createServer();
    s.listen(0, "127.0.0.1", () => {
      const p = s.address().port;
      s.close(() => res(p));
    });
  });

async function waitFor(fn, ms, label) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    try {
      const v = await fn();
      if (v) return v;
    } catch {}
    await sleep(300);
  }
  throw new Error("超时: " + label);
}

async function launch(tag) {
  const PORT = await freePort();
  const DBG = await freePort();
  const child = spawn(EXE, [".", `--user-data-dir=${UD}`, "--disable-gpu", `--remote-debugging-port=${DBG}`], {
    cwd: ROOT,
    env: { ...process.env, SIQQIS_PET_PORT: String(PORT), SIQQIS_ACTIVITY_ROOT: DATA, SIQQIS_CORE_AUTOSTART: "off" },
    stdio: ["ignore", "pipe", "pipe"],
    windowsHide: true,
  });
  const target = await waitFor(
    async () => {
      const r = await fetch(`http://127.0.0.1:${DBG}/json/list`, { cache: "no-store" });
      const arr = await r.json();
      return arr.find((t) => t.type === "page") || null;
    },
    45000,
    tag + " CDP 就绪",
  );
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((r, j) => {
    ws.once("open", r);
    ws.once("error", j);
  });
  let id = 0;
  const pending = new Map();
  ws.on("message", (raw) => {
    const m = JSON.parse(raw.toString());
    if (m.id && pending.has(m.id)) {
      const p = pending.get(m.id);
      pending.delete(m.id);
      m.error ? p.j(new Error(m.error.message)) : p.r(m.result);
    }
  });
  const send = (method, params = {}) =>
    new Promise((r, j) => {
      const i = ++id;
      pending.set(i, { r, j });
      ws.send(JSON.stringify({ id: i, method, params }));
      setTimeout(() => {
        if (pending.has(i)) {
          pending.delete(i);
          j(new Error(method + " timeout"));
        }
      }, 12000);
    });
  await send("Page.enable");
  const getUrl = async () => {
    const r = await send("Runtime.evaluate", { expression: "location.href", returnByValue: true });
    return r?.result?.value || "";
  };
  const kill = () => {
    try {
      ws.close();
    } catch {}
    if (process.platform === "win32") spawnSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], { stdio: "ignore" });
    else child.kill();
  };
  return { send, getUrl, kill };
}

let fail = 0;
const ok = (m) => console.log("PASS " + m);
const bad = (m, d) => {
  console.log("FAIL " + m + (d ? " — " + d : ""));
  fail++;
};

try {
  // 第 1 程：默认启动 → 切到 qoder1q → 必须落盘
  let app = await launch("A");
  const url1 = await app.getUrl();
  if (url1.includes("pack=deepfash2q")) ok("首启用 index.json 的默认包");
  else bad("首启不是默认包", url1);

  await app.send("Page.navigate", { url: url1.replace(/pack=[^&]+/, "pack=qoder1q") });
  await sleep(2500);
  const stateFile = path.join(UD, "pack_state.json");
  const saved = fs.existsSync(stateFile) ? JSON.parse(fs.readFileSync(stateFile, "utf8")) : null;
  if (saved && saved.pack === "qoder1q") ok("切换后已落盘 pack_state.json");
  else bad("切换未落盘", JSON.stringify(saved));
  app.kill();
  await sleep(1500);

  // 第 2 程：同一 userData 重启 → 必须回到上次选择
  app = await launch("B");
  const url2 = await app.getUrl();
  if (url2.includes("pack=qoder1q")) ok("重启后仍是上次选择的形象");
  else bad("重启回退默认了", url2);
  app.kill();
  await sleep(600);
} catch (err) {
  bad("执行异常", err.message);
} finally {
  try {
    fs.rmSync(WORK, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
  } catch (err) {
    console.warn("[pack-persist] cleanup warn:", err.message);
  }
  console.log(fail === 0 ? "\n[pack-persist] 全部通过" : `\n[pack-persist] ${fail} 项失败`);
  process.exit(fail === 0 ? 0 : 1);
}
