import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import http from "node:http";
import net from "node:net";
import { spawn, spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const PORT_A = Number(process.env.E2E_MANUAL_PORT_A || 2524);
const PORT_B = Number(process.env.E2E_MANUAL_PORT_B || 2525);
const WORK = fs.mkdtempSync(path.join(os.tmpdir(), "siqqis-manual-e2e-"));
const KEEP = process.env.E2E_KEEP === "1";
const logs = { A: [], B: [] };
let appA = null;
let appB = null;
let failed = 0;

function ok(msg) {
  console.log(`[manual-e2e] PASS ${msg}`);
}
function fail(msg) {
  failed += 1;
  console.log(`[manual-e2e] FAIL ${msg}`);
}
function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function electronExe() {
  if (process.platform === "win32") return path.join(ROOT, "node_modules", "electron", "dist", "electron.exe");
  return path.join(ROOT, "node_modules", ".bin", "electron");
}

function startProcess(name, command, args, env, bucket) {
  const child = spawn(command, args, {
    cwd: ROOT,
    env,
    stdio: ["ignore", "pipe", "pipe"],
    windowsHide: true,
  });
  child.stdout.on("data", (chunk) => bucket.push(chunk.toString()));
  child.stderr.on("data", (chunk) => bucket.push(chunk.toString()));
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

function httpGetText(port, urlPath) {
  return new Promise((resolve, reject) => {
    const req = http.get({ host: "127.0.0.1", port, path: urlPath, timeout: 10000 }, (res) => {
      const chunks = [];
      res.on("data", (chunk) => chunks.push(chunk));
      res.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")));
    });
    req.on("timeout", () => req.destroy(new Error("timeout")));
    req.on("error", reject);
  });
}

const tokenCache = new Map();
async function fetchLocalToken(port) {
  if (tokenCache.has(port)) return tokenCache.get(port);
  const text = await httpGetText(port, "/");
  const match = /<meta name="pet-local-token" content="([^"]+)"/.exec(text);
  if (!match) throw new Error("local token meta missing");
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
    req.on("timeout", () => req.destroy(new Error("request timeout")));
    req.on("error", reject);
    if (data) req.write(data);
    req.end();
  });
}

async function waitFor(fn, timeoutMs, label, intervalMs = 400) {
  const started = Date.now();
  let last = null;
  while (Date.now() - started < timeoutMs) {
    try {
      last = await fn();
      if (last) return last;
    } catch (err) {
      last = err.message;
    }
    await sleep(intervalMs);
  }
  throw new Error(`${label} timeout (last=${JSON.stringify(last)})`);
}

async function main() {
  console.log(`[manual-e2e] work=${WORK}`);
  const baseEnv = {
    ...process.env,
    // 故意指向不可达 relay：只允许手动码闭环
    PET_RESONANCE_RELAYS: "ws://127.0.0.1:9",
    PET_RESONANCE_POW_BITS: "4",
    PET_RESONANCE_PUBLISH_COOLDOWN_MS: "0",
    PET_GEO_BAND: "wx4g0",
  };
  delete baseEnv.SIQQIS_PET_PORT;
  delete baseEnv.ELECTRON_RUN_AS_NODE;

  appA = startProcess(
    "electron-A",
    electronExe(),
    [".", `--user-data-dir=${path.join(WORK, "user-a")}`, "--disable-gpu"],
    { ...baseEnv, SIQQIS_PET_PORT: String(PORT_A), PET_SOCIAL_DIR: path.join(WORK, "social-a") },
    logs.A,
  );
  appB = startProcess(
    "electron-B",
    electronExe(),
    [".", `--user-data-dir=${path.join(WORK, "user-b")}`, "--disable-gpu"],
    { ...baseEnv, SIQQIS_PET_PORT: String(PORT_B), PET_SOCIAL_DIR: path.join(WORK, "social-b"), PET_RESONANCE_TAGS: "deskpet" },
    logs.B,
  );

  await Promise.all([waitPort(PORT_A), waitPort(PORT_B)]);
  await waitFor(async () => (await requestJson(PORT_A, "/api/pet-social/resonance/state")).status === 200, 20000, "A ready");
  await waitFor(async () => (await requestJson(PORT_B, "/api/pet-social/resonance/state")).status === 200, 20000, "B ready");
  ok("both electron APIs ready (relays unreachable)");

  const healthA = (await requestJson(PORT_A, "/api/pet-social/resonance/state")).json.health;
  ok(`A health without relay: ${healthA.status}`);

  const beforeB = (await requestJson(PORT_B, "/api/pet-social/resonance/state")).json.candidates;
  if (beforeB.length === 0) ok("B has no candidates before manual import");
  else fail(`B had ${beforeB.length} candidates before import`);

  const exportA = await requestJson(PORT_A, "/api/pet-social/resonance/manual/export", "POST", {
    status_code: "stuck",
    gesture_code: "ladder",
  });
  if (exportA.status !== 200 || !String(exportA.json.code || "").startsWith("SIQQIS3.")) {
    throw new Error(`manual export failed ${exportA.status}: ${exportA.text.slice(0, 200)}`);
  }
  ok("A exported SIQQIS3 manual code");

  const importB = await requestJson(PORT_B, "/api/pet-social/resonance/manual/import", "POST", {
    code: exportA.json.code,
  });
  if (importB.status !== 200 || !importB.json.ok) {
    throw new Error(`B manual import failed ${importB.status}: ${importB.text.slice(0, 200)}`);
  }
  ok("B imported A pulse via manual code");

  const exportB = await requestJson(PORT_B, "/api/pet-social/resonance/manual/export", "POST", {
    status_code: "working",
    gesture_code: "wave",
  });
  const importA = await requestJson(PORT_A, "/api/pet-social/resonance/manual/import", "POST", {
    code: exportB.json.code,
  });
  if (importA.status !== 200 || !importA.json.ok) throw new Error("A manual import failed");
  ok("A imported B pulse via manual code");

  const stateA = (await requestJson(PORT_A, "/api/pet-social/resonance/state")).json;
  const stateB = (await requestJson(PORT_B, "/api/pet-social/resonance/state")).json;
  const aCandidate = stateA.candidates.find((item) => item.pulse.pulse_id === exportB.json.pulse.pulse_id);
  const bCandidate = stateB.candidates.find((item) => item.pulse.pulse_id === exportA.json.pulse.pulse_id);
  if (aCandidate && bCandidate) ok("both sides hold each other's candidate (manual only)");
  else fail(`candidate mismatch A=${Boolean(aCandidate)} B=${Boolean(bCandidate)}`);

  const codeA = await requestJson(PORT_A, "/api/pet-social/resonance/code", "POST", {
    pulse_id: exportB.json.pulse.pulse_id,
  });
  const codeB = await requestJson(PORT_B, "/api/pet-social/resonance/code", "POST", {
    pulse_id: exportA.json.pulse.pulse_id,
  });
  if (codeA.status === 200 && codeB.status === 200 && codeA.json.code === codeB.json.code) {
    ok(`safety code matches without relay (${codeA.json.code})`);
  } else {
    fail(`safety codes differ A=${codeA.json && codeA.json.code} B=${codeB.json && codeB.json.code}`);
  }

  const publish = await requestJson(PORT_A, "/api/pet-social/resonance/publish", "POST", { status_code: "break" });
  if (publish.status === 502) ok("network publish fails explicitly (502) while manual path still works");
  else fail(`expected 502 publish without relay, got ${publish.status}`);

  const aFile = path.join(WORK, "social-a", "resonance_state.json");
  const bFile = path.join(WORK, "social-b", "resonance_state.json");
  if (fs.existsSync(aFile) && fs.existsSync(bFile)) ok("both resonance_state.json persisted");
  else fail("resonance_state.json missing");

  const confirmB = await requestJson(PORT_B, "/api/pet-social/resonance/confirm", "POST", {
    pulse_id: exportA.json.pulse.pulse_id,
  });
  if (confirmB.status === 200 && confirmB.json.status && confirmB.json.status.self_confirmed) {
    ok(`B local confirmation recorded (receipt_sent=${confirmB.json.receipt_sent})`);
  } else {
    fail(`B confirm failed ${confirmB.status}: ${confirmB.text.slice(0, 160)}`);
  }
}

try {
  await main();
} catch (err) {
  fail(err.message);
  console.log("[manual-e2e] electron A tail:\n" + logs.A.join("").split(/\r?\n/).slice(-20).join("\n"));
  console.log("[manual-e2e] electron B tail:\n" + logs.B.join("").split(/\r?\n/).slice(-20).join("\n"));
} finally {
  stopProcess(appA);
  stopProcess(appB);
  await sleep(600);
  if (!KEEP) {
    try {
      fs.rmSync(WORK, { recursive: true, force: true });
    } catch {}
  } else {
    console.log(`[manual-e2e] kept work dir ${WORK}`);
  }
  if (failed === 0) {
    console.log("[manual-e2e] RESULT PASS");
    process.exit(0);
  } else {
    console.log(`[manual-e2e] RESULT FAIL (${failed})`);
    process.exit(1);
  }
}