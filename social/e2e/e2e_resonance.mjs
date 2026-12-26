import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import http from "node:http";
import net from "node:net";
import { spawn, spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const RELAY_PORT = Number(process.env.E2E_RELAY_PORT || 7777);
const PORT_A = Number(process.env.E2E_PORT_A || 2464);
const PORT_B = Number(process.env.E2E_PORT_B || 2465);
const PUBLIC_RELAYS = (process.env.E2E_PUBLIC_RELAYS || "")
  .split(",")
  .map((item) => item.trim())
  .filter(Boolean);
const USE_PUBLIC_RELAYS = PUBLIC_RELAYS.length > 0;
if (process.env.E2E_FORCE_PUBLIC === "1" && !USE_PUBLIC_RELAYS) {
  console.error("[e2e] FAIL public mode forced but E2E_PUBLIC_RELAYS is empty");
  process.exit(2);
}
const RELAYS = USE_PUBLIC_RELAYS ? PUBLIC_RELAYS : [`ws://127.0.0.1:${RELAY_PORT}`];
const WAIT_MS = USE_PUBLIC_RELAYS ? 45000 : 15000;
const WORK = fs.mkdtempSync(path.join(os.tmpdir(), "siqqis-e2e-"));
const SOCIAL_A = path.join(WORK, "social-a");
const SOCIAL_B = path.join(WORK, "social-b");
const USER_A = path.join(WORK, "user-a");
const USER_B = path.join(WORK, "user-b");
const KEEP = process.env.E2E_KEEP === "1";

const relayLog = [];
const electronLogs = { A: [], B: [] };
let relay = null;
let appA = null;
let appB = null;
let failed = 0;

function log(line) {
  console.log(line);
}

function ok(msg) {
  log(`[e2e] PASS ${msg}`);
}

function fail(msg) {
  failed += 1;
  log(`[e2e] FAIL ${msg}`);
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function electronExe() {
  if (process.platform === "win32") {
    return path.join(ROOT, "node_modules", "electron", "dist", "electron.exe");
  }
  return path.join(ROOT, "node_modules", ".bin", "electron");
}

function startProcess(name, command, args, env, logs) {
  const child = spawn(command, args, {
    cwd: ROOT,
    env,
    stdio: ["ignore", "pipe", "pipe"],
    windowsHide: true,
  });
  child.stdout.on("data", (chunk) => logs.push(chunk.toString()));
  child.stderr.on("data", (chunk) => logs.push(chunk.toString()));
  child.on("error", (err) => fail(`${name} spawn error: ${err.message}`));
  return child;
}

function stopProcess(child) {
  if (!child || child.killed) return;
  try {
    if (process.platform === "win32") {
      spawnSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], { stdio: "ignore" });
    } else {
      child.kill("SIGTERM");
    }
  } catch {}
}

function waitPort(port, timeoutMs = 30000) {
  const started = Date.now();
  return new Promise((resolve, reject) => {
    const attempt = () => {
      const socket = net.createConnection({ host: "127.0.0.1", port });
      socket.once("connect", () => {
        socket.destroy();
        resolve();
      });
      socket.once("error", () => {
        socket.destroy();
        if (Date.now() - started > timeoutMs) reject(new Error(`port ${port} timeout`));
        else setTimeout(attempt, 250);
      });
    };
    attempt();
  });
}

const tokenCache = new Map();

async function fetchLocalToken(port) {
  if (tokenCache.has(port)) return tokenCache.get(port);
  const text = await new Promise((resolve, reject) => {
    http
      .get({ host: "127.0.0.1", port, path: "/", timeout: 15000 }, (res) => {
        const chunks = [];
        res.on("data", (chunk) => chunks.push(chunk));
        res.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")));
      })
      .on("error", reject);
  });
  const match = /<meta name="pet-local-token" content="([^"]+)"/.exec(text);
  if (!match) throw new Error("local token meta missing (index.html not served by pet server?)");
  tokenCache.set(port, match[1]);
  return match[1];
}

async function requestJson(port, urlPath, method = "GET", body = null) {
  const token = method === "POST" ? await fetchLocalToken(port) : null;
  return new Promise((resolve, reject) => {
    const data = body === null ? null : Buffer.from(JSON.stringify(body), "utf8");
    const req = http.request(
      {
        host: "127.0.0.1",
        port,
        path: urlPath,
        method,
        headers: {
          ...(data ? { "Content-Type": "application/json", "Content-Length": data.length } : {}),
          ...(token ? { "x-pet-token": token } : {}),
        },
        timeout: 15000,
      },
      (res) => {
        const chunks = [];
        res.on("data", (chunk) => chunks.push(chunk));
        res.on("end", () => {
          const text = Buffer.concat(chunks).toString("utf8");
          let json = null;
          try {
            json = JSON.parse(text);
          } catch {}
          resolve({ status: res.statusCode, json, text });
        });
      },
    );
    req.on("timeout", () => {
      req.destroy(new Error("request timeout"));
    });
    req.on("error", reject);
    if (data) req.write(data);
    req.end();
  });
}

async function waitFor(fn, timeoutMs, label) {
  const started = Date.now();
  let last = null;
  while (Date.now() - started < timeoutMs) {
    try {
      last = await fn();
      if (last) return last;
    } catch (err) {
      last = err.message;
    }
    await sleep(400);
  }
  throw new Error(`${label} timeout (last=${JSON.stringify(last)})`);
}

function state(port) {
  return requestJson(port, "/api/pet-social/resonance/state");
}

function candidates(port) {
  return state(port).then((r) => (r.status === 200 && r.json && Array.isArray(r.json.candidates) ? r.json.candidates : []));
}

async function publish(port, body) {
  const result = await requestJson(port, "/api/pet-social/resonance/publish", "POST", body);
  if (result.status !== 200 || !result.json || !result.json.ok) {
    throw new Error(`publish failed ${result.status}: ${result.text.slice(0, 300)}`);
  }
  return result.json;
}

function hasSession(list, sessionKey) {
  return list.some((item) => item.pulse && item.pulse.session_key === sessionKey);
}

async function main() {
  log(`[e2e] work=${WORK}`);
  if (USE_PUBLIC_RELAYS) {
    ok(`public relays ${RELAYS.join(",")}`);
  } else {
    relay = startProcess(
      "relay",
      process.execPath,
      [path.join(ROOT, "test", "support", "local_nostr_relay.mjs"), String(RELAY_PORT)],
      { ...process.env },
      relayLog,
    );
    await waitPort(RELAY_PORT);
    ok(`local relay up ws://127.0.0.1:${RELAY_PORT}`);
  }

  const baseEnv = {
    ...process.env,
    PET_AUTO_THROUGH: "0",
    PET_RESONANCE_RELAYS: RELAYS.join(","),
    PET_RESONANCE_POW_BITS: "4",
    PET_RESONANCE_PUBLISH_COOLDOWN_MS: "0",
    PET_GEO_BAND: "wx4g0",
  };
  delete baseEnv.SIQQIS_PET_PORT;
  // 若父进程是 Electron 宿主（DSH/VSCode 等），可能带着 ELECTRON_RUN_AS_NODE=1，
  // 会让子 Electron 退化成纯 Node 并在 app.commandLine 处崩溃。
  delete baseEnv.ELECTRON_RUN_AS_NODE;

  // 多标签回归保护：A 发布在 siqqis_core + deskpet 两个频道，B 只订阅 deskpet。
  // 若“一条脉冲 = 一个多标签事件”退化回“每频道一个事件”，可寻址槽位会让
  // 只有最后一个频道的事件存活，B 就会看不到 A。
  const TAGS_A = "siqqis_core,deskpet";
  const TAGS_B = "deskpet";

  appA = startProcess(
    "electron-A",
    electronExe(),
    [".", `--user-data-dir=${USER_A}`, "--disable-gpu"],
    { ...baseEnv, SIQQIS_PET_PORT: String(PORT_A), PET_SOCIAL_DIR: SOCIAL_A, PET_RESONANCE_TAGS: TAGS_A },
    electronLogs.A,
  );
  appB = startProcess(
    "electron-B",
    electronExe(),
    [".", `--user-data-dir=${USER_B}`, "--disable-gpu"],
    { ...baseEnv, SIQQIS_PET_PORT: String(PORT_B), PET_SOCIAL_DIR: SOCIAL_B, PET_RESONANCE_TAGS: TAGS_B },
    electronLogs.B,
  );

  await Promise.all([waitPort(PORT_A), waitPort(PORT_B)]);
  await waitFor(async () => (await state(PORT_A)).status === 200, 20000, "A resonance state");
  await waitFor(async () => (await state(PORT_B)).status === 200, 20000, "B resonance state");
  ok("both electron resonance APIs ready");

  const legacyA = await requestJson(PORT_A, "/api/pet-social/state");
  if (legacyA.status === 404) ok("legacy friend API disabled on A");
  else fail(`legacy friend API not disabled on A (status ${legacyA.status})`);

  const aPublish = await publish(PORT_A, { status_code: "focus", gesture_code: "tea", invite_code: "focus_25" });
  ok(`A published pulse ${aPublish.pulse.pulse_id}`);

  const aLast = aPublish.health && aPublish.health.last_publish;
  if (aLast && Array.isArray(aLast.channels) && aLast.channels.length === 2) {
    ok("A 单事件覆盖 2 个频道（publishMany 生效，无同槽位覆盖）");
  } else {
    fail(`A 未走单事件多标签发布：last_publish=${JSON.stringify(aLast)}`);
  }

  await waitFor(async () => hasSession(await candidates(PORT_B), aPublish.pulse.session_key), WAIT_MS, "B sees A");
  ok("B（只订阅 deskpet 一个频道）收到 A 的多标签脉冲");

  const bPublish = await publish(PORT_B, { status_code: "working", gesture_code: "wave" });
  const bLast = bPublish.health && bPublish.health.last_publish;
  if (bLast && Array.isArray(bLast.channels) && bLast.channels.length === 1) {
    ok("B 单事件只带 1 个频道（订阅面更窄仍可达）");
  } else {
    fail(`B 频道数异常：last_publish=${JSON.stringify(bLast)}`);
  }
  await waitFor(async () => hasSession(await candidates(PORT_A), bPublish.pulse.session_key), WAIT_MS, "A sees B");
  ok("A（订阅 siqqis_core+deskpet）收到 B 的单频道脉冲");

  const bCandidates = await candidates(PORT_B);
  const aCandidates = await candidates(PORT_A);
  if (bCandidates.length === 1 && aCandidates.length === 1) ok("both sides see exactly one candidate");
  else fail(`candidate counts A=${aCandidates.length} B=${bCandidates.length} (expected 1/1)`);

  const aState = await state(PORT_A);
  const bState = await state(PORT_B);
  if (aState.json.health && bState.json.health) ok(`health A=${aState.json.health.status} B=${bState.json.health.status}`);
  else fail("resonance health missing");

  const aFile = path.join(SOCIAL_A, "resonance_state.json");
  const bFile = path.join(SOCIAL_B, "resonance_state.json");
  if (fs.existsSync(aFile) && fs.existsSync(bFile)) ok("both resonance_state.json persisted");
  else fail("resonance_state.json missing on one side");

  const second = await publish(PORT_A, { status_code: "break" });
  await sleep(1500);
  const bAfter = await candidates(PORT_B);
  if (bAfter.length === 1) ok("B attention budget kept one exposure after A's second pulse");
  else fail(`B candidate count after second pulse = ${bAfter.length} (expected 1)`);
  log(`[e2e] second pulse ${second.pulse.pulse_id} (expected budget rejection on B)`);
}

try {
  await main();
} catch (err) {
  fail(err.message);
  log("[e2e] relay log tail:\n" + relayLog.join("").split(/\r?\n/).slice(-15).join("\n"));
  log("[e2e] electron A tail:\n" + electronLogs.A.join("").split(/\r?\n/).slice(-20).join("\n"));
  log("[e2e] electron B tail:\n" + electronLogs.B.join("").split(/\r?\n/).slice(-20).join("\n"));
} finally {
  stopProcess(appA);
  stopProcess(appB);
  stopProcess(relay);
  await sleep(600);
  if (!KEEP) {
    try {
      fs.rmSync(WORK, { recursive: true, force: true });
    } catch {}
  } else {
    log(`[e2e] kept work dir ${WORK}`);
  }
  if (failed === 0) {
    log("[e2e] RESULT PASS");
    process.exit(0);
  } else {
    log(`[e2e] RESULT FAIL (${failed})`);
    process.exit(1);
  }
}