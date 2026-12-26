import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import http from "node:http";
import net from "node:net";
import { spawn, spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const RELAY_PORT = 7788;
const PORT_A = 2484;
const PORT_B = 2485;
const WORK = fs.mkdtempSync(path.join(os.tmpdir(), "siqqis-focus-e2e-"));
const SOCIAL_A = path.join(WORK, "social-a");
const SOCIAL_B = path.join(WORK, "social-b");
const USER_A = path.join(WORK, "user-a");
const USER_B = path.join(WORK, "user-b");
const KEEP = process.env.E2E_KEEP === "1";
const logs = { relay: [], A: [], B: [] };
let relay = null;
let appA = null;
let appB = null;
let failed = 0;

function log(line) {
  console.log(line);
}

function ok(msg) {
  log(`[focus-e2e] PASS ${msg}`);
}

function fail(msg) {
  failed += 1;
  log(`[focus-e2e] FAIL ${msg}`);
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function electronExe() {
  return process.platform === "win32"
    ? path.join(ROOT, "node_modules", "electron", "dist", "electron.exe")
    : path.join(ROOT, "node_modules", ".bin", "electron");
}

function start(name, command, args, env) {
  const child = spawn(command, args, {
    cwd: ROOT,
    env,
    stdio: ["ignore", "pipe", "pipe"],
    windowsHide: true,
  });
  child.stdout.on("data", (chunk) => logs[name].push(chunk.toString()));
  child.stderr.on("data", (chunk) => logs[name].push(chunk.toString()));
  return child;
}

function stop(child) {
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

async function request(port, urlPath, method = "GET", body = null) {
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
    req.on("timeout", () => req.destroy(new Error("request timeout")));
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

async function state(port) {
  const res = await request(port, "/api/pet-social/resonance/state");
  if (res.status !== 200 || !res.json || !res.json.ok) throw new Error(`state ${port} ${res.status}`);
  return res.json;
}

async function publish(port, body) {
  const res = await request(port, "/api/pet-social/resonance/publish", "POST", body);
  if (res.status !== 200 || !res.json || !res.json.ok) throw new Error(`publish ${port} ${res.status}: ${res.text.slice(0, 200)}`);
  return res.json;
}

async function focusStart(port, pulseId) {
  const res = await request(port, "/api/pet-social/resonance/focus/start", "POST", {
    pulse_id: pulseId,
    duration_minutes: 25,
  });
  if (res.status !== 200 || !res.json || !res.json.ok) throw new Error(`focus ${port} ${res.status}: ${res.text.slice(0, 200)}`);
  return res.json;
}

async function safetyCode(port, pulseId) {
  const res = await request(port, "/api/pet-social/resonance/code", "POST", { pulse_id: pulseId });
  if (res.status !== 200 || !res.json || !res.json.ok || typeof res.json.code !== "string") {
    throw new Error(`code ${port} ${res.status}: ${res.text.slice(0, 200)}`);
  }
  return res.json.code;
}

async function main() {
  log(`[focus-e2e] work=${WORK}`);
  relay = start("relay", process.execPath, [path.join(ROOT, "test", "support", "local_nostr_relay.mjs"), String(RELAY_PORT)], { ...process.env });
  await waitPort(RELAY_PORT);
  ok(`local relay ws://127.0.0.1:${RELAY_PORT}`);

  const env = {
    ...process.env,
    PET_AUTO_THROUGH: "0",
    PET_RESONANCE_RELAYS: `ws://127.0.0.1:${RELAY_PORT}`,
    PET_RESONANCE_POW_BITS: "4",
    PET_RESONANCE_PUBLISH_COOLDOWN_MS: "0",
    PET_RESONANCE_TAGS: "siqqis_core,deskpet",
    PET_GEO_BAND: "wx4g0",
  };
  appA = start("A", electronExe(), [".", `--user-data-dir=${USER_A}`, "--disable-gpu"], {
    ...env,
    SIQQIS_PET_PORT: String(PORT_A),
    PET_SOCIAL_DIR: SOCIAL_A,
  });
  appB = start("B", electronExe(), [".", `--user-data-dir=${USER_B}`, "--disable-gpu"], {
    ...env,
    SIQQIS_PET_PORT: String(PORT_B),
    PET_SOCIAL_DIR: SOCIAL_B,
  });
  await Promise.all([waitPort(PORT_A), waitPort(PORT_B)]);
  await waitFor(async () => (await state(PORT_A)).ok, 20000, "A ready");
  await waitFor(async () => (await state(PORT_B)).ok, 20000, "B ready");
  ok("both electron resonance APIs ready");

  const bPublish = await publish(PORT_B, { status_code: "focus", invite_code: "focus_25" });
  ok(`B published focus invite ${bPublish.pulse.pulse_id}`);

  const candidate = await waitFor(async () => {
    const snap = await state(PORT_A);
    return (snap.candidates || []).find((item) => item.pulse && item.pulse.session_key === bPublish.pulse.session_key);
  }, 20000, "A sees B invite");
  ok("A sees B focus_25 candidate");

  const aPublish = await publish(PORT_A, { status_code: "working" });
  ok(`A published pulse ${aPublish.pulse.pulse_id}`);
  const bCandidate = await waitFor(async () => {
    const snap = await state(PORT_B);
    return (snap.candidates || []).find((item) => item.pulse && item.pulse.session_key === aPublish.pulse.session_key);
  }, 20000, "B sees A");
  const codeA = await safetyCode(PORT_A, candidate.pulse.pulse_id);
  const codeB = await safetyCode(PORT_B, bCandidate.pulse.pulse_id);
  if (/^\d{6}$/.test(codeA) && codeA === codeB) ok(`safety code matches ${codeA}`);
  else fail(`safety code mismatch A=${codeA} B=${codeB}`);

  const started = await focusStart(PORT_A, candidate.pulse.pulse_id);
  if (started.focus.state !== "running" || started.focus.duration_minutes !== 25) {
    fail(`focus state/duration wrong: ${started.focus.state}/${started.focus.duration_minutes}`);
  } else {
    ok("A started FocusV1 running 25");
  }

  const aFocus = await waitFor(async () => {
    const snap = await state(PORT_A);
    return (snap.focus || []).find((item) => item.focus_id === started.focus.focus_id);
  }, 20000, "A focus persisted");
  ok(`A focus persisted ${aFocus.focus_id}`);

  const bFocus = await waitFor(async () => {
    const snap = await state(PORT_B);
    return (snap.focus || []).find((item) => item.focus_id === started.focus.focus_id);
  }, 20000, "B focus received");
  ok(`B received focus ${bFocus.focus_id}`);

  const aTraces = (await state(PORT_A)).traces || [];
  const bTraces = (await state(PORT_B)).traces || [];
  if (aTraces.some((trace) => trace.object_type === "focus" && trace.payload && trace.payload.focus_id === started.focus.focus_id)) {
    ok("A focus trace persisted");
  } else {
    fail("A focus trace missing");
  }
  if (bTraces.some((trace) => trace.object_type === "focus" && trace.payload && trace.payload.focus_id === started.focus.focus_id)) {
    ok("B focus trace persisted");
  } else {
    fail("B focus trace missing");
  }

  const duplicate = await request(PORT_B, "/api/pet-social/resonance/focus/start", "POST", {
    pulse_id: bPublish.pulse.pulse_id,
  });
  if (duplicate.status === 404 || duplicate.status === 409) ok("B cannot start focus on its own pulse");
  else fail(`B self-focus unexpectedly ${duplicate.status}`);

  const helpSend = await request(PORT_A, "/api/pet-social/resonance/help/send", "POST", {
    pulse_id: candidate.pulse.pulse_id,
    package_type: "checklist",
  });
  if (helpSend.status !== 200 || !helpSend.json || !helpSend.json.ok) {
    fail(`A help send failed ${helpSend.status}: ${helpSend.text.slice(0, 200)}`);
  } else {
    const packageId = helpSend.json.package.package_id;
    ok(`A sent help package ${packageId}`);
    const bPending = await waitFor(async () => {
      const snap = await state(PORT_B);
      return (snap.help_pending || []).find((item) => item.package_id === packageId);
    }, 20000, "B help pending");
    ok(`B help pending ${bPending.package_id}`);
    const accepted = await request(PORT_B, "/api/pet-social/resonance/help/accept", "POST", {
      package_id: packageId,
    });
    if (accepted.status !== 200 || !accepted.json || !accepted.json.ok) {
      fail(`B help accept failed ${accepted.status}`);
    } else {
      const bHelp = (accepted.json.traces || []).find(
        (trace) => trace.object_type === "help_package" && trace.payload && trace.payload.package_id === packageId,
      );
      if (bHelp) ok(`B accepted help trace ${bHelp.trace_id}`);
      else fail("B help trace missing after accept");
      if (accepted.json.receipt_sent) ok("B sent accepted receipt");
      else fail("B receipt not sent");
      const aReceipt = await waitFor(async () => {
        const snap = await state(PORT_A);
        return (snap.traces || []).find(
          (trace) => trace.object_type === "receipt" && trace.payload && trace.payload.package_id === packageId,
        );
      }, 20000, "A accepted receipt");
      ok(`A received accepted receipt ${aReceipt.trace_id}`);
    }
    const aHelp = (await state(PORT_A)).traces || [];
    if (aHelp.some((trace) => trace.object_type === "help_package" && trace.payload && trace.payload.package_id === packageId)) {
      ok("A help trace persisted");
    } else {
      fail("A help trace missing");
    }
  }
}

try {
  await main();
} catch (err) {
  fail(err.message);
  for (const [name, lines] of Object.entries(logs)) {
    log(`[focus-e2e] ${name} tail:\n${lines.join("").split(/\r?\n/).slice(-20).join("\n")}`);
  }
} finally {
  stop(appA);
  stop(appB);
  stop(relay);
  await sleep(600);
  if (!KEEP) {
    try {
      fs.rmSync(WORK, { recursive: true, force: true });
    } catch {}
  } else {
    log(`[focus-e2e] kept ${WORK}`);
  }
  if (failed === 0) {
    log("[focus-e2e] RESULT PASS");
    process.exit(0);
  } else {
    log(`[focus-e2e] RESULT FAIL (${failed})`);
    process.exit(1);
  }
}