const { app, BrowserWindow, Tray, Menu, screen, nativeImage, dialog, ipcMain, safeStorage } = require("electron");
const http = require("http");
const fs = require("fs");
const path = require("path");
const { spawn } = require("child_process");
const crypto = require("crypto");

// 工坊代码住在 tools/workshop/（与壳分离：它是 BUSL/专有，壳是 MIT）。
// 不能再用 ./workshop——那是旧扁平布局的路径，迁移后不存在。
const WORKSHOP_DIR = path.join(__dirname, "..", "..", "tools", "workshop");
const { abortJob, releaseLeaseForJob, sweepJobs } = require(path.join(WORKSHOP_DIR, "job_manager"));

const { SocialService } = require("./social/service");
const { createSafeStorageBox } = require("./social/safe_storage");
const { SocialError } = require("./social/errors");
const { ResonanceRuntime } = require("./social/v1/resonance_runtime");
const { NostrTransport } = require("./social/v1/transport/nostr");
const { LocalTransport } = require("./social/v1/transport/local");
const { CompositeTransport } = require("./social/v1/transport/composite");
const { createProxyWebSocket } = require("./social/v1/transport/proxy_ws");
const { encodeManual, decodeManual } = require("./social/v1/transport/manual");
const { defaultStateV2, validateStateV2, migrateState, normalizeStateV2 } = require("./social/contracts/state_v2");
const catalogView = require("./social/v1/catalog_view");
const { CATALOG_VERSION } = require("./social/contracts/catalog");
const { EngineSupervisor } = require("./engine_supervisor");
const { MemoryApi } = require("./memory_api");

app.commandLine.appendSwitch("enable-transparent-visuals");

// 引擎（大脑）监管器：启动时创建，整个进程生命周期内唯一
let engineSupervisor = null;
let memoryApi = null;

const SPIKE = __dirname;
const PUBLIC = path.join(SPIKE, "public");

// V23：形象包的唯一真相来源 = public/petpacks/index.json。
// 只认 default:true 那一包（没写就取第一包）；读不到才返回空串，交给页面自己的兜底。
function listPetpacks() {
  try {
    const data = JSON.parse(fs.readFileSync(path.join(PUBLIC, "petpacks", "index.json"), "utf8"));
    return (Array.isArray(data && data.packs) ? data.packs : []).filter((p) => p && p.id);
  } catch {
    return [];
  }
}
function defaultPackId() {
  const packs = listPetpacks();
  const preferred = packs.find((p) => p.default) || packs[0];
  return preferred ? String(preferred.id) : "";
}
const CAPTURE = path.join(SPIKE, "capture.png");
const STATUS = path.join(SPIKE, "status.json");
const WORKSHOP = WORKSHOP_DIR;
const JOBS = path.join(WORKSHOP, "jobs");
const RUNNER = path.join(WORKSHOP, "run_job.py");
const RECONCILE = path.join(WORKSHOP, "reconcile_job.py");
// 正在对账的作业（避免每次轮询都 spawn 一个进程）
const reconciling = new Set();
// 工坊的 Python 由使用者自装（provider 模型）：环境变量优先，否则走 PATH。
// 这里**不能**再指向别的仓的 venv（旧代码指向 ../see_through/.venv3）——
// 那会让"独立自持"名不副实，而且那一层目录在独立仓里根本不存在。
const WORKSHOP_PY =
  process.env.PET_WORKSHOP_PY || (process.platform === "win32" ? "python" : "python3");
// PATH 形态无法用 existsSync 判断，交给实际 spawn 与后续 doctor 检测。
const workshopPyResolved = path.isAbsolute(WORKSHOP_PY) ? fs.existsSync(WORKSHOP_PY) : true;
const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  // 外部样式表必须给对 MIME：浏览器会拒绝 application/octet-stream 的 CSS（表现就是"加载 200 但不生效"）
  ".css": "text/css; charset=utf-8",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".webp": "image/webp",
  ".gif": "image/gif",
  ".svg": "image/svg+xml",
  ".woff": "font/woff",
  ".woff2": "font/woff2",
  ".ttf": "font/ttf",
  ".moc3": "application/octet-stream",
  // P5 音效：不给对 MIME 时 <audio> 在部分 Chromium 上会拒绝解码（表现就是「静音」）
  ".wav": "audio/wav",
  ".mp3": "audio/mpeg",
  ".ogg": "audio/ogg",
};

const DEV_ARTIFACTS = process.env.PET_DEV === "1";
const LAB = process.env.PET_LAB === "1";
const LEGACY_SOCIAL_ENABLED = process.env.PET_LEGACY_SOCIAL === "1";

if (LAB) fs.mkdirSync(JOBS, { recursive: true });

let mainWindow = null;
let activeJob = null;
let refreshTrayMenu = null;
let quitting = false;
const socialRuntime = { service: null, error: null, resonance: null, resonanceError: null };

function sendJson(res, code, payload) {
  const body = Buffer.from(JSON.stringify(payload), "utf8");
  res.writeHead(code, {
    "Content-Type": "application/json; charset=utf-8",
    "Content-Length": body.length,
    "Cache-Control": "no-store",
  });
  res.end(body);
}

function readJsonBody(req, limit = 1_000_000) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on("data", (chunk) => {
      size += chunk.length;
      if (size > limit) {
        reject(new Error("request too large"));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => {
      try {
        const text = Buffer.concat(chunks).toString("utf8").trim();
        resolve(text ? JSON.parse(text) : {});
      } catch (err) {
        reject(new Error(`invalid json: ${err.message}`));
      }
    });
    req.on("error", reject);
  });
}

function validJobId(value) {
  return /^[a-z0-9][a-z0-9-]{2,60}$/.test(String(value || ""));
}

function cleanText(value, fallback = "") {
  const text = String(value || "")
    .replace(/[\u0000-\u001f]/g, " ")
    .trim()
    .slice(0, 60);
  return text || fallback;
}

function jobDir(jobId) {
  return path.join(JOBS, jobId);
}

function markJobFailed(dir, message) {
  try {
    const file = path.join(dir, "job.json");
    const job = JSON.parse(fs.readFileSync(file, "utf8"));
    if (job.status === "done" || job.status === "failed") return;
    job.status = "failed";
    job.stage = "failed";
    job.stage_label = "生成失败";
    job.error = String(message || "生成进程异常退出").slice(0, 600);
    job.updated_at = new Date().toISOString();
    fs.writeFileSync(file, JSON.stringify(job, null, 2), "utf8");
  } catch {}
}

async function pickImage(res) {
  const options = {
    title: "选择形象原图",
    properties: ["openFile"],
    filters: [{ name: "图片", extensions: ["png", "jpg", "jpeg", "webp", "bmp"] }],
  };
  try {
    const target =
      mainWindow && !mainWindow.isDestroyed() ? mainWindow : BrowserWindow.getAllWindows()[0];
    const result = target
      ? await dialog.showOpenDialog(target, options)
      : await dialog.showOpenDialog(options);
    if (result.canceled || !result.filePaths.length) {
      sendJson(res, 200, { ok: false, canceled: true });
      return;
    }
    const file = result.filePaths[0];
    sendJson(res, 200, { ok: true, path: file, name: path.basename(file) });
  } catch (err) {
    sendJson(res, 500, { ok: false, error: `无法打开图片选择器：${err.message}` });
  }
}

async function startJob(req, res) {
  if (activeJob) {
    sendJson(res, 409, { ok: false, error: "已有一个形象正在生成，请等它完成" });
    return;
  }
  let body;
  try {
    body = await readJsonBody(req);
  } catch (err) {
    sendJson(res, 400, { ok: false, error: err.message });
    return;
  }
  const mode = body.mode === "image" ? "image" : "prompt";
  const kind = body.kind === "skin" ? "skin" : "pack";
  const skinType = String(body.skinType || "").trim().slice(0, 30);
  const prompt = String(body.prompt || "").trim().slice(0, 2000);
  let imagePath = "";
  if (mode === "prompt" && !prompt && kind !== "skin") {
    sendJson(res, 400, { ok: false, error: "请先写一句形象描述" });
    return;
  }
  if (mode === "image") {
    imagePath = path.resolve(String(body.imagePath || "").trim());
    const suffix = path.extname(imagePath).toLowerCase();
    if (
      !imagePath ||
      !fs.existsSync(imagePath) ||
      !fs.statSync(imagePath).isFile() ||
      ![".png", ".jpg", ".jpeg", ".webp", ".bmp"].includes(suffix)
    ) {
      sendJson(res, 400, { ok: false, error: "请选择一张有效的图片" });
      return;
    }
  }
  if (!workshopPyResolved || !fs.existsSync(RUNNER)) {
    sendJson(res, 500, { ok: false, error: "工坊运行环境缺失" });
    return;
  }

  const now = new Date();
  const pad = (value) => String(value).padStart(2, "0");
  const stamp = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(
    now.getHours(),
  )}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
  const jobId = `ai-${stamp}-${crypto.randomBytes(2).toString("hex")}`;
  const packId = jobId;
  const dir = jobDir(jobId);
  fs.mkdirSync(dir, { recursive: true });
  const name = cleanText(body.name, `AI 形象 ${pad(now.getHours())}:${pad(now.getMinutes())}`);
  const request = {
    job_id: jobId,
    pack_id: packId,
    job_dir: dir,
    kind,
    skin_type: kind === "skin" ? skinType : "",
    mode,
    prompt,
    image_path: mode === "image" ? imagePath : null,
    name,
    created_at: now.toISOString(),
  };
  const initial = {
    schema: "siqqis.petjob.v1",
    job_id: jobId,
    pack_id: packId,
    name,
    mode,
    status: "queued",
    stage: "queued",
    stage_label: "排队中",
    progress: 0,
    created_at: now.toISOString(),
    updated_at: now.toISOString(),
    elapsed_s: 0,
    error: null,
    log_tail: [],
  };
  fs.writeFileSync(path.join(dir, "request.json"), JSON.stringify(request, null, 2), "utf8");
  fs.writeFileSync(path.join(dir, "job.json"), JSON.stringify(initial, null, 2), "utf8");

  const outFd = fs.openSync(path.join(dir, "runner.out.log"), "a");
  const errFd = fs.openSync(path.join(dir, "runner.err.log"), "a");
  let child;
  try {
    child = spawn(WORKSHOP_PY, [RUNNER, "--request", path.join(dir, "request.json")], {
      cwd: SPIKE,
      env: { ...process.env, PYTHONIOENCODING: "utf-8", PYTHONUTF8: "1" },
      windowsHide: true,
      stdio: ["ignore", outFd, errFd],
    });
  } catch (err) {
    fs.closeSync(outFd);
    fs.closeSync(errFd);
    markJobFailed(dir, `无法启动生成进程：${err.message}`);
    sendJson(res, 500, { ok: false, error: "无法启动生成进程" });
    return;
  }

  const cleanup = () => {
    try {
      fs.closeSync(outFd);
    } catch {}
    try {
      fs.closeSync(errFd);
    } catch {}
    activeJob = null;
    if (refreshTrayMenu) refreshTrayMenu();
  };
  activeJob = { id: jobId, child };
  child.on("error", (err) => {
    markJobFailed(dir, `生成进程异常：${err.message}`);
    cleanup();
  });
  child.on("close", (code) => {
    if (code !== 0) markJobFailed(dir, `生成进程退出（${code}）`);
    cleanup();
  });
  sendJson(res, 202, { ok: true, job_id: jobId, pack_id: packId });
}

async function handleWorkshop(req, res, urlPath, url) {
  if (urlPath === "/api/workshop/pick-image" && req.method === "POST") {
    await pickImage(res);
    return;
  }
  if (urlPath === "/api/workshop/start" && req.method === "POST") {
    await startJob(req, res);
    return;
  }
  if (urlPath === "/api/workshop/status" && req.method === "GET") {
    const jobId = url.searchParams.get("job") || "";
    if (!validJobId(jobId)) {
      sendJson(res, 400, { ok: false, error: "job id 不合法" });
      return;
    }
    const file = path.join(jobDir(jobId), "job.json");
    if (!fs.existsSync(file)) {
      sendJson(res, 404, { ok: false, error: "job 不存在" });
      return;
    }
    try {
      const job = JSON.parse(fs.readFileSync(file, "utf8"));
      // 对账：runner 会被 before-quit 的 taskkill 杀在 running，队列却照样跑完——
      // 这里按 queue_job_id 回查真实结局，异步拉起 reconcile_job.py（不阻塞本次轮询）。
      if (job.status !== "done" && job.status !== "failed" && job.queue_job_id && !reconciling.has(jobId)) {
        reconciling.add(jobId);
        try {
          const child = spawn(WORKSHOP_PY, [RECONCILE, jobDir(jobId)], {
            cwd: SPIKE,
            env: { ...process.env, PYTHONIOENCODING: "utf-8", PYTHONUTF8: "1" },
            windowsHide: true,
            stdio: "ignore",
          });
          const done = () => reconciling.delete(jobId);
          child.on("close", done);
          child.on("error", done);
        } catch (err) {
          reconciling.delete(jobId);
        }
      }
      sendJson(res, 200, { ok: true, job });
    } catch (err) {
      sendJson(res, 500, { ok: false, error: "job 读取失败" });
    }
    return;
  }
  sendJson(res, 404, { ok: false, error: "workshop endpoint not found" });
}

function stopActiveJob(reason = "宿主退出") {
  return (async () => {
    if (!activeJob || !activeJob.child) return;
    const child = activeJob.child;
    const dir = jobDir(activeJob.id);
    // 先如实收口状态：runner 被 taskkill 后不能留下「永远 running」的假作业。
    try {
      abortJob(dir, `宿主退出：作业被中断（${reason}）`);
    } catch (err) {
      console.error("abort job failed", err);
    }
    // 租约 token 由 runner 落盘在 job.json；退出前尽力 DELETE，别让 3400 干等 TTL。
    try {
      const result = await releaseLeaseForJob(dir, process.env.LLM_MONITOR || "http://127.0.0.1:3400");
      if (!result.released) console.log("[gpu-lease] not released:", result.reason || "");
    } catch (err) {
      console.error("release gpu lease failed", err);
    }
    try {
      if (process.platform === "win32" && child.pid) {
        spawn("taskkill", ["/PID", String(child.pid), "/T", "/F"], {
          windowsHide: true,
          stdio: "ignore",
        });
      } else {
        child.kill("SIGTERM");
      }
    } catch (err) {
      console.error("stop active job failed", err);
    }
  })();
}

/**
 * 把请求转给引擎（大脑）。
 *
 * 与旧版的区别：旧版把端口写死 8888、失败只回 502 "unreachable"。
 * 现在端口由 EngineSupervisor 决定（可能是自己起的、也可能是复用的外部实例），
 * 引擎没装/没起时返回**结构化的降级响应**，让前端能明确显示"我现在没有大脑"，
 * 而不是白屏或静默失败。
 */
function proxyToEngine(req, res, rawUrl, supervisor) {
  if (!supervisor) {
    sendJson(res, 503, {
      ok: false,
      code: "engine_unavailable",
      error: "引擎未接入",
      hint: "确认 <产品根>/engine 已安装（python scripts/install.py）",
    });
    return;
  }
  const st = supervisor.status();
  if (st.state !== "running" && st.state !== "external") {
    sendJson(res, 503, {
      ok: false,
      code: "engine_unavailable",
      state: st.state,
      error: st.error || "引擎未运行（降级模式）",
      engine: st,
      hint: "启动：npm run launch:engine；或检查 <产品根>/engine 是否已安装",
    });
    return;
  }
  const upstream = http.request(
    {
      hostname: supervisor.host,
      port: supervisor.port,
      path: rawUrl,
      method: req.method,
      headers: { ...req.headers, host: `${supervisor.host}:${supervisor.port}` },
    },
    (up) => {
      res.writeHead(up.statusCode || 502, up.headers);
      up.pipe(res);
    },
  );
  upstream.on("error", (err) => {
    if (!res.headersSent) {
      res.writeHead(502, { "Content-Type": "application/json; charset=utf-8" });
    }
    res.end(JSON.stringify({ ok: false, code: "engine_upstream_error", error: err.message }));
  });
  req.pipe(upstream);
}

async function handlePetSocial(req, res, urlPath, url, runtime) {
  if (!runtime.service) {
    sendJson(res, 503, {
      ok: false,
      error: runtime.error ? String(runtime.error.message || runtime.error) : "社交服务未启动",
    });
    return;
  }
  try {
    if (urlPath === "/api/pet-social/state" && req.method === "GET") {
      sendJson(res, 200, { ok: true, ...runtime.service.getState() });
      return;
    }
    if (urlPath === "/api/pet-social/summary" && req.method === "GET") {
      sendJson(res, 200, { ok: true, ...runtime.service.getSummary() });
      return;
    }
    if (urlPath === "/api/pet-social/invite" && req.method === "POST") {
      sendJson(res, 200, { ok: true, ...runtime.service.createInvite() });
      return;
    }
    if (urlPath === "/api/pet-social/pair" && req.method === "POST") {
      const body = await readJsonBody(req, 64 * 1024);
      const token = body && body.token;
      if (!token) {
        sendJson(res, 400, { ok: false, error: "缺少邀请码 token" });
        return;
      }
      sendJson(res, 200, { ok: true, ...runtime.service.pair(token) });
      return;
    }
    if (urlPath === "/api/pet-social/visit" && req.method === "POST") {
      const body = await readJsonBody(req, 64 * 1024);
      const result = runtime.service.createVisit({
        relationshipId: body && (body.relationship_id || body.relationshipId),
        activity: body && body.activity,
        text: body && body.text,
        durationMinutes: body && body.duration_minutes,
      });
      sendJson(res, 200, { ok: true, ...result });
      return;
    }
    if (urlPath === "/api/pet-social/visit/receive" && req.method === "POST") {
      const body = await readJsonBody(req, 64 * 1024);
      sendJson(res, 200, { ok: true, ...runtime.service.receiveVisit({ token: body && body.token }) });
      return;
    }
    if (urlPath === "/api/pet-social/profile" && req.method === "POST") {
      const body = await readJsonBody(req, 16 * 1024);
      const identity = runtime.service.updateProfile({
        displayName: body && body.display_name,
        avatarPack: body && body.avatar_pack,
      });
      sendJson(res, 200, { ok: true, identity });
      return;
    }
    if (urlPath === "/api/pet-social/relationship/delete" && req.method === "POST") {
      const body = await readJsonBody(req, 16 * 1024);
      const id = body && body.id;
      if (!id) {
        sendJson(res, 400, { ok: false, error: "缺少关系 id" });
        return;
      }
      sendJson(res, 200, { ok: true, ...runtime.service.deleteRelationship(id) });
      return;
    }
    sendJson(res, 404, { ok: false, error: "pet-social endpoint not found" });
  } catch (err) {
    if (err instanceof SocialError) {
      sendJson(res, err.status || 400, { ok: false, code: err.code, error: err.message });
      return;
    }
    console.error("[social] request failed", err);
    sendJson(res, 500, { ok: false, error: "社交服务内部错误" });
  }
}

function loadResonanceState(statePath, legacyPath) {
  if (fs.existsSync(statePath)) {
    const parsed = JSON.parse(fs.readFileSync(statePath, "utf8"));
    return { state: validateStateV2(normalizeStateV2(parsed)), migrated: false };
  }
  if (legacyPath && fs.existsSync(legacyPath)) {
    const legacy = JSON.parse(fs.readFileSync(legacyPath, "utf8"));
    const state = migrateState(legacy);
    saveResonanceState(statePath, state);
    try {
      const marker = `${legacyPath}.v1-migrated`;
      if (!fs.existsSync(marker)) {
        fs.writeFileSync(marker, JSON.stringify({ migrated_at: new Date().toISOString(), to: "resonance_state.json" }) + "\n", "utf8");
      }
    } catch (err) {
      console.error("[resonance] failed to write migration marker", err.message);
    }
    return { state, migrated: true };
  }
  return { state: defaultStateV2(), migrated: false };
}

function saveResonanceState(statePath, state) {
  fs.mkdirSync(path.dirname(statePath), { recursive: true });
  const tmp = `${statePath}.tmp-${process.pid}-${crypto.randomBytes(4).toString("hex")}`;
  try {
    fs.writeFileSync(tmp, JSON.stringify(state, null, 2), { encoding: "utf8", mode: 0o600 });
    fs.renameSync(tmp, statePath);
  } catch (err) {
    try {
      if (fs.existsSync(tmp)) fs.unlinkSync(tmp);
    } catch {}
    throw err;
  }
}

function loadOrCreateNostrSecretKey(baseDir, nostr) {
  const keyPath = path.join(baseDir, "nostr_secret.json");
  if (fs.existsSync(keyPath)) {
    const saved = JSON.parse(fs.readFileSync(keyPath, "utf8"));
    const bytes = Buffer.from(String(saved.secret_key || ""), "base64");
    if (bytes.length !== 32) {
      throw new SocialError("nostr_key_invalid", "Nostr 传输密钥文件损坏", 500);
    }
    return new Uint8Array(bytes);
  }
  const key = nostr.generateSecretKey();
  const tmp = `${keyPath}.tmp-${process.pid}-${crypto.randomBytes(4).toString("hex")}`;
  fs.mkdirSync(path.dirname(keyPath), { recursive: true });
  try {
    fs.writeFileSync(tmp, JSON.stringify({ secret_key: Buffer.from(key).toString("base64") }, null, 2), {
      encoding: "utf8",
      mode: 0o600,
    });
    fs.renameSync(tmp, keyPath);
  } catch (err) {
    try {
      if (fs.existsSync(tmp)) fs.unlinkSync(tmp);
    } catch {}
    throw err;
  }
  return key;
}

const DEFAULT_RELAYS = Object.freeze(["wss://relay.damus.io", "wss://nos.lol", "wss://relay.nostr.band"]);
const MAX_RELAYS = 10;
const LOCAL_API_TOKEN = crypto.randomBytes(24).toString("base64url");

function normalizeRelayList(list) {
  if (!Array.isArray(list)) {
    throw new SocialError("relay_invalid", "relay 列表必须是数组", 400);
  }
  const seen = new Set();
  const out = [];
  for (const raw of list) {
    if (typeof raw !== "string") {
      throw new SocialError("relay_invalid", "relay 地址必须是字符串", 400);
    }
    const value = raw.trim();
    if (!value) continue;
    let url;
    try {
      url = new URL(value);
    } catch (err) {
      throw new SocialError("relay_invalid", `无效 relay 地址: ${value}`, 400);
    }
    if (url.protocol !== "wss:" && url.protocol !== "ws:") {
      throw new SocialError("relay_invalid_scheme", "relay 只接受 ws:// 或 wss://", 400);
    }
    if (!url.hostname) {
      throw new SocialError("relay_invalid", `relay 缺少主机名: ${value}`, 400);
    }
    const normalized = url.toString();
    if (!seen.has(normalized)) {
      seen.add(normalized);
      out.push(normalized);
    }
  }
  if (out.length === 0) {
    throw new SocialError("relay_required", "至少保留一个 relay", 400);
  }
  if (out.length > MAX_RELAYS) {
    throw new SocialError("relay_limit", `最多 ${MAX_RELAYS} 个 relay`, 400);
  }
  return out;
}

function resolveRelays(state) {
  const envRelays = String(process.env.PET_RESONANCE_RELAYS || "")
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
  if (envRelays.length > 0) return normalizeRelayList(envRelays);
  if (Array.isArray(state.settings.relay_pool) && state.settings.relay_pool.length > 0) {
    return normalizeRelayList(state.settings.relay_pool);
  }
  return [...DEFAULT_RELAYS];
}

function buildWebSocketImplementation() {
  const proxy = process.env.PET_RESONANCE_PROXY;
  if (!proxy) return null;
  return createProxyWebSocket(require("ws"), proxy);
}

function createResonanceTransport(state, secretKey) {
  const relays = resolveRelays(state);
  const nostr = new NostrTransport({
    relays,
    secretKey,
    websocketImplementation: buildWebSocketImplementation(),
  });
  const localOptions = {};
  if (process.env.PET_LOCAL_GROUP) localOptions.group = process.env.PET_LOCAL_GROUP;
  const localPort = Number(process.env.PET_LOCAL_PORT);
  if (Number.isInteger(localPort) && localPort > 0) localOptions.port = localPort;
  const transport = new CompositeTransport({
    primary: nostr,
    localFactory: () => new LocalTransport(localOptions),
    localEnabled: Boolean(state.settings.local_enabled),
  });
  return { transport, relays };
}

async function initResonance(baseDir, service) {
  const statePath = path.join(baseDir, "resonance_state.json");
  const legacyStatePath = path.join(baseDir, "state.json");
  const loaded = loadResonanceState(statePath, legacyStatePath);
  const state = loaded.state;
  if (loaded.migrated) {
    console.log(`[resonance] migrated legacy state.json -> resonance_state.json at ${baseDir}`);
  }
  const secretKey = loadOrCreateNostrSecretKey(baseDir, await import("nostr-tools"));
  const rawPowBits = Number(process.env.PET_RESONANCE_POW_BITS);
  const powBits = Number.isInteger(rawPowBits) && rawPowBits >= 1 && rawPowBits <= 16 ? rawPowBits : 16;
  const rawCooldown = Number(process.env.PET_RESONANCE_PUBLISH_COOLDOWN_MS);
  const publishCooldownMs = Number.isFinite(rawCooldown) && rawCooldown >= 0 ? rawCooldown : 10 * 60 * 1000;
  const signing = crypto.generateKeyPairSync("ed25519");
  const exchange = crypto.generateKeyPairSync("x25519");
  const identity = service && typeof service.getState === "function" ? service.getState().identity : null;
  const tags = (process.env.PET_RESONANCE_TAGS || "aios,deskpet")
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
  const makeRuntime = (transport) =>
    new ResonanceRuntime({
      state,
      transport,
      session: {
        signingPrivateKey: signing.privateKey,
        signingPublicKey: signing.publicKey.export({ type: "spki", format: "der" }).toString("base64url"),
        exchangePublicKey: exchange.publicKey.export({ type: "spki", format: "der" }).toString("base64url"),
      },
      profile: {
        displayName: (identity && identity.display_name) || "硅炁",
        avatarPack: (identity && identity.avatar_pack) || process.env.PET_PACK || defaultPackId(),
        geoBand: process.env.PET_GEO_BAND || "wx4g0",
        tags,
        intent: "companion",
        statusCode: "working",
      },
      onAccepted: () => saveResonanceState(statePath, state),
      powBits,
      publishCooldownMs,
    });

  const { transport, relays } = createResonanceTransport(state, secretKey);
  if (!process.env.PET_RESONANCE_RELAYS) state.settings.relay_pool = [...relays];
  const runtime = makeRuntime(transport);
  try {
    await runtime.start();
  } catch (err) {
    if (state.settings.local_enabled) {
      // 本地组播是可选补充：启动失败（多为防火墙拦 UDP）如实记录并关闭，不拖垮主路径。
      console.error(`[resonance] local transport failed, disabled: ${err.message}`);
      state.settings.local_enabled = false;
      const retry = createResonanceTransport(state, secretKey);
      await runtime.replaceTransport(retry.transport);
      await runtime.start();
      socialRuntime.resonance = { runtime, statePath, relays: retry.relays, secretKey, makeRuntime, enabled: true };
      saveResonanceState(statePath, state);
      console.log(`[resonance] ready relays=${retry.relays.join(",")} pow=${powBits} local=off (start failed)`);
      return;
    }
    throw err;
  }
  socialRuntime.resonance = { runtime, statePath, relays, secretKey, makeRuntime, enabled: true };
  socialRuntime.resonanceError = null;
  saveResonanceState(statePath, state);
  console.log(`[resonance] ready relays=${relays.join(",")} pow=${powBits} local=${state.settings.local_enabled ? "on" : "off"}`);
}

async function handleResonance(req, res, urlPath, runtime) {
  const resonance = runtime.resonance;
  if (!resonance) {
    sendJson(res, 503, {
      ok: false,
      error: runtime.resonanceError
        ? String(runtime.resonanceError.message || runtime.resonanceError)
        : "共振服务未启动",
    });
    return;
  }
  const rt = resonance.runtime;
  const isMutation =
    req.method === "POST" &&
    (urlPath.endsWith("/publish") ||
      urlPath.endsWith("/ignore") ||
      urlPath.endsWith("/report") ||
      urlPath.endsWith("/interest") ||
      urlPath.endsWith("/confirm") ||
      urlPath.endsWith("/manual/export") ||
      urlPath.endsWith("/manual/import") ||
      urlPath.endsWith("/traces/delete") ||
      urlPath.endsWith("/traces/clear") ||
      urlPath.endsWith("/focus/start") ||
      urlPath.endsWith("/focus/cancel") ||
      urlPath.endsWith("/help/send") ||
      urlPath.endsWith("/help/accept") ||
      urlPath.endsWith("/help/ignore") ||
      urlPath.endsWith("/help/return") ||
      urlPath.endsWith("/settings"));
  if (isMutation) {
    const origin = req.headers.origin;
    if (origin && origin !== `http://${req.headers.host}`) {
      sendJson(res, 403, { ok: false, code: "origin_forbidden", error: "拒绝非本机页面来源" });
      return;
    }
    const contentType = String(req.headers["content-type"] || "");
    if (!contentType.startsWith("application/json")) {
      sendJson(res, 415, { ok: false, code: "content_type_required", error: "只接受 application/json" });
      return;
    }
    if (req.headers["x-pet-token"] !== LOCAL_API_TOKEN) {
      sendJson(res, 403, { ok: false, code: "token_required", error: "缺少本机一次性令牌" });
      return;
    }
    if (!rt.state.settings.resonance_enabled && !urlPath.endsWith("/settings")) {
      sendJson(res, 409, { ok: false, code: "resonance_disabled", error: "共振已在设置中关闭" });
      return;
    }
  }
  try {
    if (urlPath === "/api/pet-social/resonance/health" && req.method === "GET") {
      const health = await rt.health();
      sendJson(res, 200, {
        ok: true,
        transport: health.status,
        connected: typeof health.connected === "number" ? health.connected : null,
        total: typeof health.total === "number" ? health.total : null,
        relays: resonance.relays,
        local: health.local || null,
        candidates: rt.candidates().length,
        help_pending: rt.state.help_pending.length,
        focus_running: rt.state.focus.filter((item) => item && item.state === "running").length,
        traces: rt.state.traces.length,
        blocked_pulses: rt.state.blocked_pulses.length,
        blocked_sessions: rt.state.blocked_sessions.length,
        settings: {
          resonance_enabled: rt.state.settings.resonance_enabled,
          local_enabled: rt.state.settings.local_enabled,
        },
      });
      return;
    }
    if ((urlPath === "/api/pet-social/resonance/state" && req.method === "GET") || (urlPath === "/api/pet-social/resonance/refresh" && req.method === "POST")) {
      rt.settleFocus();
      const candidates = rt.candidates().map((candidate) => {
        let confirmation = null;
        try {
          confirmation = candidate && candidate.pulse ? rt.confirmationStatus(candidate.pulse.pulse_id) : null;
        } catch {}
        return { ...candidate, confirmation };
      });
      sendJson(res, 200, {
        ok: true,
        health: await rt.health(),
        profile: rt.profile,
        candidates,
        traces: rt.listTraces(),
        focus: rt.state.focus,
        help_pending: rt.listHelpPending(),
        relays: resonance.relays,
        settings: rt.state.settings,
        catalog: {
          version: CATALOG_VERSION,
          statuses: catalogView.listStatuses(),
          gestures: catalogView.listGestures(),
          invites: catalogView.listInvites(),
          packages: catalogView.listPackages(),
          checklists: catalogView.listChecklists(),
          postcards: catalogView.listPostcards(),
        },
      });
      return;
    }
    if (urlPath === "/api/pet-social/resonance/code" && req.method === "POST") {
      const body = await readJsonBody(req, 16 * 1024);
      const pulseId = body && body.pulse_id;
      if (!pulseId) {
        sendJson(res, 400, { ok: false, error: "缺少 pulse_id" });
        return;
      }
      sendJson(res, 200, { ok: true, code: rt.safetyCode(pulseId), confirmation: rt.confirmationStatus(pulseId) });
      return;
    }
    if (urlPath === "/api/pet-social/resonance/confirm" && req.method === "POST") {
      const body = await readJsonBody(req, 16 * 1024);
      const pulseId = body && body.pulse_id;
      if (!pulseId) {
        sendJson(res, 400, { ok: false, error: "缺少 pulse_id" });
        return;
      }
      const result = await rt.confirmSafetyCode(pulseId);
      sendJson(res, 200, {
        ok: true,
        code: result.code,
        receipt_sent: result.receipt_sent,
        status: result.status,
        traces: rt.listTraces(),
      });
      return;
    }
    if (urlPath === "/api/pet-social/resonance/publish" && req.method === "POST") {
      const body = await readJsonBody(req, 16 * 1024);
      const result = await rt.publish({
        statusCode: body && body.status_code,
        gestureCode: body && body.gesture_code,
        inviteCode: body && body.invite_code,
      });
      saveResonanceState(resonance.statePath, rt.state);
      sendJson(res, 200, {
        ok: true,
        pulse: result.pulse,
        channels: result.channels,
        candidates: rt.candidates(),
        health: await rt.health(),
      });
      return;
    }
    if (urlPath === "/api/pet-social/resonance/manual/export" && req.method === "POST") {
      const body = await readJsonBody(req, 16 * 1024);
      const pulse = rt.createPulse({
        statusCode: body && body.status_code,
        gestureCode: body && body.gesture_code,
        inviteCode: body && body.invite_code,
      });
      const channel = rt.channels(pulse.time_bucket)[0];
      sendJson(res, 200, { ok: true, code: encodeManual(channel, pulse), channel, pulse });
      return;
    }
    if (urlPath === "/api/pet-social/resonance/manual/import" && req.method === "POST") {
      const body = await readJsonBody(req, 16 * 1024);
      const payload = decodeManual(body && body.code);
      const result = rt.receive(payload.event, { transportPubkey: payload.event.session_key });
      if (!result.accepted) {
        sendJson(res, 409, { ok: false, code: "manual_rejected", error: result.reason, result });
        return;
      }
      sendJson(res, 200, { ok: true, result, candidates: rt.candidates() });
      return;
    }
    if (urlPath === "/api/pet-social/resonance/focus/start" && req.method === "POST") {
      const body = await readJsonBody(req, 16 * 1024);
      const pulseId = body && body.pulse_id;
      if (!pulseId) {
        sendJson(res, 400, { ok: false, error: "缺少 pulse_id" });
        return;
      }
      const result = await rt.publishFocus({
        pulseId,
        durationMinutes: body && body.duration_minutes ? Number(body.duration_minutes) : 25,
      });
      sendJson(res, 200, {
        ok: true,
        focus: result.focus,
        channels: result.channels,
        traces: rt.listTraces(),
        candidates: rt.candidates(),
      });
      return;
    }
    if (urlPath === "/api/pet-social/resonance/focus/cancel" && req.method === "POST") {
      const body = await readJsonBody(req, 16 * 1024);
      const focusId = body && body.focus_id;
      if (!focusId) {
        sendJson(res, 400, { ok: false, error: "缺少 focus_id" });
        return;
      }
      const result = await rt.cancelFocus(focusId);
      sendJson(res, 200, {
        ok: true,
        focus: result.focus,
        traces: rt.listTraces(),
      });
      return;
    }
    if (urlPath === "/api/pet-social/resonance/help/send" && req.method === "POST") {
      const body = await readJsonBody(req, 16 * 1024);
      const pulseId = body && body.pulse_id;
      const packageType = body && body.package_type;
      if (!pulseId || !packageType) {
        sendJson(res, 400, { ok: false, error: "缺少 pulse_id 或 package_type" });
        return;
      }
      const result = await rt.publishHelpPackage({
        pulseId,
        packageType,
        checklistId: body && body.checklist_id,
        assetId: body && body.asset_id,
      });
      sendJson(res, 200, {
        ok: true,
        package: result.package,
        traces: rt.listTraces(),
        candidates: rt.candidates(),
      });
      return;
    }
    if ((urlPath === "/api/pet-social/resonance/help/accept" || urlPath === "/api/pet-social/resonance/help/ignore" || urlPath === "/api/pet-social/resonance/help/return") && req.method === "POST") {
      const body = await readJsonBody(req, 16 * 1024);
      const packageId = body && body.package_id;
      if (!packageId) {
        sendJson(res, 400, { ok: false, error: "缺少 package_id" });
        return;
      }
      if (urlPath.endsWith("/accept")) {
        const result = await rt.acceptHelpPackage(packageId);
        sendJson(res, 200, {
          ok: true,
          trace: result.trace,
          receipt_sent: result.receipt_sent,
          traces: rt.listTraces(),
          help_pending: rt.listHelpPending(),
        });
        return;
      }
      if (urlPath.endsWith("/ignore")) {
        rt.ignoreHelpPackage(packageId);
        sendJson(res, 200, { ok: true, traces: rt.listTraces(), help_pending: rt.listHelpPending() });
        return;
      }
      const result = await rt.returnHelpPackage(packageId, { assetId: body && body.asset_id });
      sendJson(res, 200, {
        ok: true,
        package: result.package,
        traces: rt.listTraces(),
        help_pending: rt.listHelpPending(),
      });
      return;
    }
    if (urlPath === "/api/pet-social/resonance/traces/delete" && req.method === "POST") {
      const body = await readJsonBody(req, 16 * 1024);
      const traceId = body && body.trace_id;
      if (!traceId) {
        sendJson(res, 400, { ok: false, error: "缺少 trace_id" });
        return;
      }
      if (!rt.removeTrace(traceId)) {
        sendJson(res, 404, { ok: false, code: "trace_not_found", error: "痕迹不存在" });
        return;
      }
      saveResonanceState(resonance.statePath, rt.state);
      sendJson(res, 200, { ok: true, traces: rt.listTraces() });
      return;
    }
    if (urlPath === "/api/pet-social/resonance/traces/clear" && req.method === "POST") {
      const removed = rt.clearTraces();
      saveResonanceState(resonance.statePath, rt.state);
      sendJson(res, 200, { ok: true, removed, traces: rt.listTraces() });
      return;
    }
    if (urlPath === "/api/pet-social/resonance/settings" && req.method === "POST") {
      const body = await readJsonBody(req, 16 * 1024);
      const state = rt.state;
      let relaysChanged = false;
      if (body && body.local_enabled !== undefined) {
        const enabled = Boolean(body.local_enabled);
        if (enabled !== state.settings.local_enabled) {
          if (!state.settings.resonance_enabled) {
            throw new SocialError("resonance_disabled", "共振关闭时不能启用本地模式", 409);
          }
          await rt.transport.setLocalEnabled(enabled);
          state.settings.local_enabled = enabled;
          saveResonanceState(resonance.statePath, state);
          console.log(`[resonance] local transport ${enabled ? "enabled" : "disabled"}`);
        }
      }
      if (body && body.relays !== undefined) {
        const nextRelays = normalizeRelayList(body.relays);
        if (JSON.stringify(nextRelays) !== JSON.stringify(resonance.relays)) {
          const previous = [...resonance.relays];
          const next = createResonanceTransport(
            { ...state, settings: { ...state.settings, relay_pool: nextRelays } },
            resonance.secretKey,
          );
          try {
            await rt.replaceTransport(next.transport);
          } catch (err) {
            throw new SocialError("relay_switch_failed", `切换 relay 失败：${err.message}`, 502);
          }
          resonance.relays = next.relays;
          state.settings.relay_pool = next.relays;
          relaysChanged = true;
          saveResonanceState(resonance.statePath, state);
          console.log(`[resonance] relays switched ${previous.join(",")} -> ${next.relays.join(",")}`);
        }
      }
      if (body && body.resonance_enabled !== undefined) {
        const enabled = Boolean(body.resonance_enabled);
        if (enabled !== state.settings.resonance_enabled) {
          if (enabled) {
            const next = createResonanceTransport(state, resonance.secretKey);
            await rt.replaceTransport(next.transport);
            await rt.start();
            resonance.relays = next.relays;
          } else {
            await rt.stop();
          }
          state.settings.resonance_enabled = enabled;
          console.log(`[resonance] resonance ${enabled ? "enabled" : "disabled"}`);
        }
      }
      saveResonanceState(resonance.statePath, state);
      sendJson(res, 200, {
        ok: true,
        settings: state.settings,
        relays: resonance.relays,
        relays_changed: relaysChanged,
        health: await rt.health(),
      });
      return;
    }
    if ((urlPath === "/api/pet-social/resonance/ignore" || urlPath === "/api/pet-social/resonance/report" || urlPath === "/api/pet-social/resonance/interest") && req.method === "POST") {
      const body = await readJsonBody(req, 16 * 1024);
      const pulseId = body && body.pulse_id;
      if (!pulseId) {
        sendJson(res, 400, { ok: false, error: "缺少 pulse_id" });
        return;
      }
      if (urlPath.endsWith("/interest")) {
        const result = rt.recordInterest(pulseId);
        saveResonanceState(resonance.statePath, rt.state);
        sendJson(res, 200, {
          ok: true,
          trace: result.trace,
          added: result.added,
          candidates: rt.candidates(),
          traces: rt.listTraces(),
        });
        return;
      }
      const reportedPulse = rt.pulses.get(pulseId);
      const reportedTransport = rt.pulseTransportKeys.get(pulseId) || (reportedPulse && reportedPulse.session_key);
      if (urlPath.endsWith("/report") && !reportedPulse) {
        sendJson(res, 404, { ok: false, code: "pulse_not_found", error: "只能举报当前可见的脉冲" });
        return;
      }
      rt.forget(pulseId);
      if (urlPath.endsWith("/report")) {
        if (!rt.state.blocked_pulses.includes(pulseId)) rt.state.blocked_pulses.push(pulseId);
        if (reportedTransport && !rt.state.blocked_sessions.includes(reportedTransport)) {
          rt.state.blocked_sessions.push(reportedTransport);
        }
        if (rt.state.blocked_pulses.length > 500) rt.state.blocked_pulses = rt.state.blocked_pulses.slice(-500);
        if (rt.state.blocked_sessions.length > 500) rt.state.blocked_sessions = rt.state.blocked_sessions.slice(-500);
      }
      saveResonanceState(resonance.statePath, rt.state);
      sendJson(res, 200, { ok: true, candidates: rt.candidates() });
      return;
    }
    sendJson(res, 404, { ok: false, error: "resonance endpoint not found" });
  } catch (err) {
    if (err instanceof SocialError) {
      sendJson(res, err.status || 400, { ok: false, code: err.code, error: err.message });
      return;
    }
    console.error("[resonance] request failed", err);
    sendJson(res, 500, { ok: false, error: "共振服务内部错误" });
  }
}

// ---------------------------------------------------------------------------
// 形象包构建产物（R1 运行时零注入）
// 动作组在构建期由 scripts/pet/pet_build.py 合成进 dist/<pack>/model.model3.json，
// 服务端只发产物，**不再**改写 JSON。没构建就明确报错，不兜底。
const DIST_ROOT = path.join(__dirname, "dist");

const PETPACKS_ROOT = path.join(PUBLIC, "petpacks");

/** 从任意层级（包根 / 包内 model 子目录）反查所属形象包目录 */
function packDirOf(filePath) {
  let dir = path.dirname(filePath);
  while (dir.startsWith(PETPACKS_ROOT) && path.dirname(dir) !== PETPACKS_ROOT) {
    dir = path.dirname(dir);
  }
  return path.dirname(dir) === PETPACKS_ROOT ? dir : null;
}

function resolveBuiltModel3(filePath) {
  const packDir = packDirOf(filePath);
  if (!packDir) return null;
  const built = path.join(DIST_ROOT, path.basename(packDir), "model.model3.json");
  return fs.existsSync(built) ? built : null;
}

function startServer() {
  return new Promise((resolve) => {
    const server = http.createServer(async (req, res) => {
      const rawUrl = req.url || "/";
      let urlPath;
      let url;
      try {
        urlPath = decodeURIComponent(rawUrl.split("?")[0]);
        url = new URL(rawUrl, "http://127.0.0.1");
      } catch (err) {
        sendJson(res, 400, { ok: false, error: "invalid url" });
        return;
      }
      if (urlPath.startsWith("/api/workshop/")) {
        handleWorkshop(req, res, urlPath, url).catch((err) => {
          if (!res.headersSent) sendJson(res, 500, { ok: false, error: err.message });
        });
        return;
      }
      if (urlPath.startsWith("/api/pet-social/resonance/")) {
        handleResonance(req, res, urlPath, socialRuntime).catch((err) => {
          if (!res.headersSent) sendJson(res, 500, { ok: false, error: err.message });
        });
        return;
      }
      if (urlPath.startsWith("/api/pet-social/")) {
        if (!LEGACY_SOCIAL_ENABLED) {
          sendJson(res, 404, {
            ok: false,
            code: "legacy_social_disabled",
            error: "V1 不提供好友图/好友请求/私聊",
          });
          return;
        }
        handlePetSocial(req, res, urlPath, url, socialRuntime).catch((err) => {
          if (!res.headersSent) sendJson(res, 500, { ok: false, error: err.message });
        });
        return;
      }
      // 唯一写入口：把"发生了什么"落进本地链日志（干净设备上这是唯一的记忆来源）
      if (urlPath === "/api/engine/memory/event" && req.method === "POST") {
        const origin = req.headers.origin;
        if (origin && origin !== `http://${req.headers.host}`) {
          sendJson(res, 403, { ok: false, code: "origin_forbidden", error: "拒绝非本机页面来源" });
          return;
        }
        const contentType = String(req.headers["content-type"] || "");
        if (!contentType.startsWith("application/json")) {
          sendJson(res, 415, { ok: false, code: "content_type_required", error: "只接受 application/json" });
          return;
        }
        try {
          const body = await readJsonBody(req, 32 * 1024);
          const out = memoryApi ? memoryApi.writeEvent(body) : { ok: false, code: "engine_unavailable" };
          sendJson(res, out.ok ? 200 : 400, out);
        } catch (err) {
          sendJson(res, 400, { ok: false, code: "invalid_event", error: err.message });
        }
        return;
      }      // ── siqqis.memory.v1：四能力 + 能力发现（转发层自算，不逼引擎改）──
      if (urlPath === "/api/engine/capabilities" && req.method === "GET") {
        // V34：工坊是正式功能，能不能用由「运行时在不在」决定，不由 PET_LAB 开关决定
        const workshop = {
          available: Boolean(workshopPyResolved && fs.existsSync(RUNNER)),
          python: workshopPyResolved ? WORKSHOP_PY : null,
        };
        if (!memoryApi) {
          sendJson(res, 200, {
            ok: false,
            code: "engine_unavailable",
            schema: "siqqis.capabilities.v1",
            engine: { state: "absent", port: null },
            memory: { session: false, gain: false, recall: false, relations: true },
            workshop,
          });
          return;
        }
        const caps = await memoryApi.capabilities();
        sendJson(res, 200, { ...caps, workshop });
        return;
      }
      if (urlPath === "/api/engine/memory/session" && req.method === "GET") {
        sendJson(res, 200, memoryApi ? await memoryApi.session() : { ok: false, code: "engine_unavailable" });
        return;
      }
      if (urlPath === "/api/engine/memory/gain" && req.method === "GET") {
        sendJson(res, 200, memoryApi ? await memoryApi.gain() : { ok: false, code: "engine_unavailable" });
        return;
      }
      if (urlPath === "/api/engine/memory/recall" && req.method === "GET") {
        const q = url.searchParams.get("q") || "";
        sendJson(res, 200, memoryApi ? await memoryApi.recall(q) : { ok: false, code: "engine_unavailable" });
        return;
      }
      if (urlPath === "/api/engine/relations" && req.method === "GET") {
        sendJson(res, 200, memoryApi ? memoryApi.relations() : { ok: false, code: "engine_unavailable" });
        return;
      }      if (urlPath === "/api/engine/status" && req.method === "GET") {
        sendJson(res, 200, {
          ok: !!(engineSupervisor && ["running", "external"].includes(engineSupervisor.state)),
          engine: engineSupervisor ? engineSupervisor.status() : null,
          heartbeat: engineSupervisor ? engineSupervisor.heartbeat : null,
        });
        return;
      }
      if (urlPath === "/api/engine/restart" && req.method === "POST") {
        const origin = req.headers.origin;
        if (origin && origin !== `http://${req.headers.host}`) {
          sendJson(res, 403, { ok: false, code: "origin_forbidden", error: "拒绝非本机页面来源" });
          return;
        }
        if (!engineSupervisor) {
          sendJson(res, 503, { ok: false, code: "engine_unavailable", error: "引擎未接入" });
          return;
        }
        await engineSupervisor.stop();
        memoryApi = new MemoryApi({ supervisor: engineSupervisor, socialRuntime, engineRoot: engineSupervisor.root });
    const status = await engineSupervisor.start();
        sendJson(res, 200, { ok: true, engine: status });
        return;
      }
      // 1.0 自持状态面：壳内本地投影，不经引擎代理。必须排在 /api/ catch-all 之前。
      if (urlPath === "/api/pet/status" && req.method === "GET") {
        const repoRoot = path.join(__dirname, "..", "..");
        const { buildStatus } = require("./status/status_projection");
        const { probeProcessNames } = require("./status/process_probe");
        sendJson(res, 200, buildStatus({
          root: process.env.PET_ACTIVITY_ROOT || repoRoot,
          registry: JSON.parse(fs.readFileSync(path.join(repoRoot, "config", "platforms.json"), "utf8")),
          probe: probeProcessNames,
        }));
        return;
      }
      if (urlPath === "/api/pet/capabilities" && req.method === "GET") {
        const repoRoot = path.join(__dirname, "..", "..");
        const { buildWorkshopCapabilities } = require("./workshop_capabilities");
        const registry = JSON.parse(fs.readFileSync(path.join(repoRoot, "config", "platforms.json"), "utf8"));
        sendJson(res, 200, {
          schema: "siqqis.pet.capabilities.v1",
          workshop: buildWorkshopCapabilities(repoRoot),
          status: {
            available: true,
            platforms_enabled: registry.platforms.filter((p) => p.enabled).length,
            hook_root: process.env.PET_ACTIVITY_ROOT || repoRoot,
          },
        });
        return;
      }
      if (urlPath.startsWith("/api/")) {
        proxyToEngine(req, res, rawUrl, engineSupervisor);
        return;
      }
      const rel = (urlPath === "/" ? "/index.html" : urlPath).replace(/^\/+/, "");
      const file = path.resolve(PUBLIC, rel);
      const publicRoot = path.resolve(PUBLIC);
      if (file !== publicRoot && !file.startsWith(publicRoot + path.sep)) {
        res.writeHead(403);
        res.end("forbidden");
        return;
      }
      fs.readFile(file, (err, data) => {
        if (err) {
          res.writeHead(404);
          res.end("not found");
          return;
        }
        // 形象包的主 model3.json 一律发构建产物（dist/<pack>/model.model3.json）。
        // 没构建就 409 明说，不在请求期临时拼装 —— 产物与源码必须一致。
        if (/\.model3\.json$/i.test(file) && file.includes(`${path.sep}petpacks${path.sep}`)) {
          const built = resolveBuiltModel3(file);
          if (!built) {
            res.writeHead(409, { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store" });
            res.end(`petpack not built: ${path.basename(packDirOf(file) || "?")}\nrun: python scripts/pet/pet_build.py build --pack ${path.basename(packDirOf(file) || "?")}`);
            return;
          }
          data = fs.readFileSync(built);
        }
        if (/\.html$/i.test(file)) {
          const html = data.toString("utf8");
          if (!html.includes("pet-local-token")) {
            res.writeHead(500, { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store" });
            res.end("index.html missing pet-local-token meta\n");
            return;
          }
          data = Buffer.from(
            html.replace('<meta name="pet-local-token" content="" />', `<meta name="pet-local-token" content="${LOCAL_API_TOKEN}" />`),
            "utf8",
          );
        }
        res.writeHead(200, {
          "Content-Type": MIME[path.extname(file).toLowerCase()] || "application/octet-stream",
          "Cache-Control": "no-store",
        });
        res.end(data);
      });
    });
    // 固定从 2456 起试：随机端口会撞上 Chromium 的禁用端口段（6665-6669 等），
    // 撞上时浏览器直接 ERR_UNSAFE_PORT —— 探针和用户都打不开，且很难看出原因。
    const candidates = [];
    for (let i = 0; i < 40; i += 1) candidates.push(2456 + i);
    const tryListen = (idx) => {
      if (idx >= candidates.length) {
        throw new Error("no safe port available");
      }
      const port = Number(process.env.PET_PORT) || candidates[idx];
      const onError = (err) => {
        if (err && err.code === "EADDRINUSE") {
          server.removeListener("error", onError);
          tryListen(idx + 1);
        } else {
          throw err;
        }
      };
      server.once("error", onError);
      server.listen(port, "127.0.0.1", () => {
        server.removeListener("error", onError);
        resolve(server);
      });
    };
    tryListen(0);
  });
}

// ── 面板形态（缩放 / 锁定）：用户可见契约，见 docs/ui/PANEL_SCALE_LOCK_CONTRACT.md ──
// 持久化 userData/panel_state.json（唯一写者=主进程，tmp+rename 原子写）。
// 缩放：右下角锚定（桌宠贴屏幕右下），窗口尺寸 × scale + webContents.setZoomFactor(scale) 同步；
// 上限 200% 且按屏幕工作区自动收（1440 屏实际约 180%），下限 50%。
const PANEL_SCHEMA = "siqqis.panel_state.v1";
const PANEL_BASE_W = 560;
const PANEL_BASE_H = 760;
const PANEL_MARGIN = 24;
const PANEL_MIN_SCALE = 0.5;
const PANEL_MAX_SCALE = 2;
let panelState = { scale: 1, locked: false };

function panelStatePath() {
  return path.join(app.getPath("userData"), "panel_state.json");
}

function loadPanelState() {
  try {
    const raw = JSON.parse(fs.readFileSync(panelStatePath(), "utf8"));
    if (raw && raw.schema === PANEL_SCHEMA) {
      const s = Number(raw.scale);
      panelState = {
        scale: Number.isFinite(s) ? Math.min(PANEL_MAX_SCALE, Math.max(PANEL_MIN_SCALE, s)) : 1,
        locked: Boolean(raw.locked),
      };
    }
  } catch {
    // 文件缺失/损坏 → 默认 100% 未锁，不崩、不弹错
  }
  return panelState;
}

function savePanelState() {
  try {
    const target = panelStatePath();
    fs.mkdirSync(path.dirname(target), { recursive: true });
    const tmp = `${target}.tmp`;
    fs.writeFileSync(
      tmp,
      JSON.stringify(
        { schema: PANEL_SCHEMA, scale: panelState.scale, locked: panelState.locked, updated_at: new Date().toISOString() },
        null,
        2,
      ),
      { encoding: "utf8", mode: 0o600 },
    );
    fs.renameSync(tmp, target);
  } catch (err) {
    console.error("[panel] save state failed", err);
  }
}

function panelScaleBounds(scale) {
  const wa = screen.getPrimaryDisplay().workArea;
  let s = Number(scale);
  if (!Number.isFinite(s)) s = 1;
  s = Math.min(PANEL_MAX_SCALE, Math.max(PANEL_MIN_SCALE, s));
  s = Math.min(s, (wa.width - PANEL_MARGIN * 2) / PANEL_BASE_W, (wa.height - PANEL_MARGIN * 2) / PANEL_BASE_H);
  const width = Math.round(PANEL_BASE_W * s);
  const height = Math.round(PANEL_BASE_H * s);
  return {
    scale: s,
    bounds: {
      x: Math.round(wa.x + wa.width - width - PANEL_MARGIN),
      y: Math.round(wa.y + wa.height - height - PANEL_MARGIN),
      width,
      height,
    },
  };
}

function createWindow(port) {
  loadPanelState();
  const initial = panelScaleBounds(panelState.scale);
  panelState.scale = initial.scale;
  const bounds = initial.bounds;
  const win = new BrowserWindow({
    ...bounds,
    transparent: true,
    frame: false,
    resizable: false,
    alwaysOnTop: true,
    skipTaskbar: true,
    hasShadow: false,
    backgroundColor: "#00000000",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
    },
  });
  mainWindow = win;
  win.setAlwaysOnTop(true, "screen-saver");
  win.setMenuBarVisibility(false);
  // 面板缩放：页面按 560×760 CSS 像素布局，物理尺寸由窗口 bounds×scale + zoomFactor 等比放大。
  win.webContents.setZoomFactor(panelState.scale);
  const query = [];
  // V23：默认形象只认 petpacks/index.json 里 default:true 的那一包。
  // 以前这里写死过一个骨包 id，于是任何"没带 PET_PACK"的启动（含大王的重启脚本、
  // 托盘重开、我自己的重启命令）都会把形象切回那一包 —— 大王设的默认形象就是这么丢的。
  const startPack = process.env.PET_PACK || defaultPackId() || "";
  if (startPack) query.push(`pack=${encodeURIComponent(startPack)}`);
  if (LAB) query.push("lab=1");
  if (DEV_ARTIFACTS) query.push("dev=1");
  win.loadURL(`http://127.0.0.1:${port}/${query.length ? `?${query.join("&")}` : ""}`);
  win.webContents.on("console-message", (_event, level, message) => {
    console.log(`[page:${level}] ${message}`);
  });
  win.webContents.on("render-process-gone", (_event, details) => {
    console.error("render-process-gone", details);
  });
  win.webContents.on("did-finish-load", () => {
    if (!DEV_ARTIFACTS) return;
    setTimeout(async () => {
      try {
        const image = await win.webContents.capturePage();
        fs.writeFileSync(CAPTURE, image.toPNG());
        fs.writeFileSync(
          STATUS,
          JSON.stringify({ bounds: win.getBounds(), port, captured: CAPTURE }, null, 2),
        );
        console.log("captured", CAPTURE);
      } catch (err) {
        console.error("capture failed", err);
      }
    }, 6000);
  });

  let mouseMode = process.env.PET_AUTO_THROUGH === "0" ? "off" : "auto";
  let autoIgnore = true;
  let dragSession = null; // 顶部三点拖窗会话（见下方 siqqis:drag-start）
  const applyMouseMode = () => {
    if (!mainWindow) return;
    // 锁定 = 位置+尺寸+鼠标穿透三合一：面板彻底点不到，唯一解锁入口是托盘右键菜单。
    if (panelState.locked) {
      mainWindow.setIgnoreMouseEvents(true, { forward: true });
      return;
    }
    if (mouseMode === "on") {
      mainWindow.setIgnoreMouseEvents(true, { forward: true });
    } else if (mouseMode === "off") {
      mainWindow.setIgnoreMouseEvents(false);
    } else {
      mainWindow.setIgnoreMouseEvents(autoIgnore, { forward: true });
    }
  };
  ipcMain.on("siqqis:ignore-mouse", (event, ignore) => {
    if (!mainWindow || event.sender !== mainWindow.webContents) return;
    if (dragSession) return; // 拖窗期间不接受穿透态回调，免得拖到一半窗口变透明
    const nextIgnore = Boolean(ignore);
    if (nextIgnore !== autoIgnore) {
      console.log(`[click-through] auto=${nextIgnore} mode=${mouseMode}`);
    }
    autoIgnore = nextIgnore;
    if (mouseMode === "auto") applyMouseMode();
  });

  // 顶部三点拖窗：app-region:drag 在「点击穿透」态下死锁（那片区域被系统当非客户区，
  // DOM 收不到 mousemove → 穿透永远解不开 → 按下去落空）。改成渲染层 pointerdown 起个
  // 会话，主进程按光标增量 setPosition；16ms ≈ 60fps，够跟手。
  const stopWindowDrag = () => {
    if (dragSession && dragSession.timer) clearInterval(dragSession.timer);
    dragSession = null;
    if (mouseMode !== "off") applyMouseMode();
  };
  ipcMain.on("siqqis:drag-start", (event) => {
    if (!mainWindow || event.sender !== mainWindow.webContents || dragSession) return;
    if (panelState.locked) return; // 锁定：拖不动
    const start = screen.getCursorScreenPoint();
    const [winX, winY] = mainWindow.getPosition();
    // 拖窗期间必须可接收鼠标，否则窗口在光标下"漏"过去，指针增量就断了
    mainWindow.setIgnoreMouseEvents(false);
    const timer = setInterval(() => {
      if (!dragSession || !mainWindow) return;
      const now = screen.getCursorScreenPoint();
      const x = dragSession.winX + (now.x - dragSession.startX);
      const y = dragSession.winY + (now.y - dragSession.startY);
      if (x !== dragSession.lastX || y !== dragSession.lastY) {
        dragSession.lastX = x;
        dragSession.lastY = y;
        mainWindow.setPosition(x, y, false);
      }
    }, 16);
    dragSession = { startX: start.x, startY: start.y, winX, winY, lastX: winX, lastY: winY, timer };
    console.log(`[drag] start at ${winX},${winY}`);
  });
  ipcMain.on("siqqis:drag-end", (event) => {
    if (!mainWindow || event.sender !== mainWindow.webContents) return;
    if (!dragSession) return;
    const [x, y] = mainWindow.getPosition();
    console.log(`[drag] end at ${x},${y}`);
    stopWindowDrag();
  });
  win.on("closed", stopWindowDrag);
  if (panelState.locked) applyMouseMode(); // 启动即锁定：直接进穿透态（托盘右键是唯一出口）
  win.webContents.on("did-finish-load", () => {
    if (mainWindow && !mainWindow.isDestroyed()) {
      // Chromium 的 zoomFactor 按 origin 持久化：页面加载完成时会把上次的 zoom 恢复回来
      // （实测 setZoomFactor 放在 loadURL 前会被覆盖，整个 CSS 坐标系错位）。这里必须再压一次。
      mainWindow.webContents.setZoomFactor(panelState.scale);
      mainWindow.webContents.send("siqqis:panel-locked", panelState.locked);
      mainWindow.webContents.send("siqqis:panel-scale", panelState.scale);
    }
  });

  // ── 面板缩放：左边缘把手拖动（与拖窗同一套 16ms 光标跟随；右下角锚定） ──
  let scaleSession = null;
  const stopPanelScale = () => {
    if (scaleSession && scaleSession.timer) clearInterval(scaleSession.timer);
    scaleSession = null;
    if (!panelState.locked && mouseMode !== "off") applyMouseMode();
  };
  const applyPanelScale = (scale, persist = false) => {
    const applied = panelScaleBounds(scale);
    panelState.scale = applied.scale;
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.setBounds(applied.bounds, false);
      mainWindow.webContents.setZoomFactor(applied.scale);
      mainWindow.webContents.send("siqqis:panel-scale", applied.scale);
    }
    if (persist) savePanelState();
  };
  ipcMain.on("siqqis:panel-scale-start", (event) => {
    if (!mainWindow || event.sender !== mainWindow.webContents || scaleSession || panelState.locked) return;
    const start = screen.getCursorScreenPoint();
    const startBounds = mainWindow.getBounds();
    mainWindow.setIgnoreMouseEvents(false); // 拖动期间必须可接鼠标（与拖窗同理）
    const timer = setInterval(() => {
      if (!scaleSession || !mainWindow) return;
      const now = screen.getCursorScreenPoint();
      scaleSession.lastX = now.x;
      // 左边缘把手：向左拖（dx<0）放大 → 宽度 = 起始宽 - dx
      applyPanelScale((scaleSession.startW - (now.x - scaleSession.startX)) / PANEL_BASE_W);
    }, 16);
    scaleSession = { startX: start.x, startW: startBounds.width, lastX: start.x, timer };
    console.log(`[panel] scale start ${panelState.scale} w=${startBounds.width} cursorX=${start.x}`);
  });
  ipcMain.on("siqqis:panel-scale-end", (event) => {
    if (!mainWindow || event.sender !== mainWindow.webContents || !scaleSession) return;
    const { startX, lastX, startW } = scaleSession;
    stopPanelScale();
    savePanelState();
    rebuildMenu();
    console.log(`[panel] scale end ${panelState.scale} startX=${startX} lastX=${lastX} startW=${startW}`);
  });
  ipcMain.on("siqqis:panel-lock", (event, locked) => {
    if (!mainWindow || event.sender !== mainWindow.webContents) return;
    setPanelLocked(Boolean(locked));
  });
  ipcMain.on("siqqis:panel-scale-set", (event, scale) => {
    if (!mainWindow || event.sender !== mainWindow.webContents || panelState.locked) return;
    applyPanelScale(Number(scale), true);
    rebuildMenu();
  });
  ipcMain.handle("siqqis:panel-state-get", (event) => {
    if (!mainWindow || event.sender !== mainWindow.webContents) return null;
    return { scale: panelState.scale, locked: panelState.locked };
  });
  function setPanelLocked(locked) {
    if (panelState.locked === locked) return;
    panelState.locked = locked;
    stopWindowDrag();
    if (scaleSession) stopPanelScale();
    savePanelState();
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.webContents.send("siqqis:panel-locked", locked);
    }
    applyMouseMode();
    rebuildMenu();
    updateTrayTip();
    console.log(`[panel] locked=${locked}`);
  }
  win.webContents.on("did-finish-load", () => {
    win.webContents
      .executeJavaScript(
        `(() => {
          if (window.siqqisAutoThrough) return;
          window.siqqisAutoThrough = true;
          const interactiveSelector = "button, input, textarea, select, a, #drag, #chat-fab, #chatbar, #bubble, #gallery, #acc-menu, #status, #life-dot, #life-panel, #left-rail, #chat-panel, #resonance-panel, #rail-resonance, #pet-card, #panel-scale-handle, #workshop .workshop-card";
          let last = null;
          let timer = 0;
          let lastX = 0;
          let lastY = 0;
          const isInteractive = (x, y) => {
            const el = document.elementFromPoint(x, y);
            if (el && el.closest(interactiveSelector)) return true;
            const view = window.siqqisPet && window.siqqisPet.view;
            if (view && typeof view.hitTest === "function") {
              try {
                const hit = view.hitTest(x, y);
                if (hit && (hit.drawable || (hit.areas && hit.areas.length))) return true;
              } catch {}
            }
            return false;
          };
          const apply = () => {
            const active = isInteractive(lastX, lastY);
            if (active !== last) {
              last = active;
              if (window.siqqisShell && window.siqqisShell.setIgnoreMouseEvents) {
                window.siqqisShell.setIgnoreMouseEvents(!active);
              }
            }
          };
          const schedule = () => {
            if (timer) return;
            timer = setTimeout(() => {
              timer = 0;
              apply();
            }, 50);
          };
          window.addEventListener("mousemove", (event) => {
            lastX = event.clientX;
            lastY = event.clientY;
            schedule();
          }, { passive: true });
          // setIgnoreMouseEvents 一翻转，Chromium 会顺手抛一个假的 mouseleave（光标其实还在窗口里、
          // 还在可交互元素上）。假 leave 会把窗口拉回 WS_EX_TRANSPARENT —— 三点拖窗就是这么按空
          // 的：hover 时解了穿透，紧接着一个假 leave 又关回去，mousedown 落到桌面。
          // 所以 leave 一律先按最后坐标复核；拖窗期间干脆不许关交互。
          document.addEventListener("mouseleave", () => {
            if (window.siqqisDragging) return;
            if (isInteractive(lastX, lastY)) {
              last = true;
              return;
            }
            if (last !== false) {
              last = false;
              if (window.siqqisShell && window.siqqisShell.setIgnoreMouseEvents) {
                window.siqqisShell.setIgnoreMouseEvents(true);
              }
            }
          });
          const readyStarted = Date.now();
          const ready = setInterval(() => {
            const viewReady = window.siqqisPet && window.siqqisPet.view;
            if (viewReady || Date.now() - readyStarted > 30000) {
              clearInterval(ready);
              if (viewReady) apply();
            }
          }, 250);
        })()`,
      )
      .catch((err) => console.error("auto click-through inject failed", err));
  });
  const motionNames = [
    ["Idle", "待机"],
    ["LookAround", "张望"],
    ["Shy", "害羞"],
    ["Sleepy", "犯困"],
    ["Curious", "好奇"],
    ["Surprise", "惊讶"],
    ["Lean", "前倾"],
    ["Sway", "摇摆"],
    ["Bounce", "弹跳"],
    ["Happy", "开心"],
    ["TurnLook", "转头"],
    ["Stretch", "伸懒腰"],
    ["Nod", "点头"],
    ["Shake", "摇头"],
    ["Talk", "说话"],
    ["Blink", "眨眼"],
  ];
  const expressionNames = [
    "微笑",
    "悲伤",
    "生气",
    "惊讶",
    "害羞",
    "困倦",
    "阴沉",
    "得意",
    "疑惑",
    "嫌弃",
    "兴奋",
    "委屈",
  ];
  const runInPage = (script) => {
    win.show();
    win.webContents.executeJavaScript(script).catch((err) => console.error("tray action failed", err));
  };
  const triggerMotion = (name) =>
    runInPage(
      `(() => { const m = window.siqqisPet && window.siqqisPet.model; if (m) m.startMotion(${JSON.stringify(
        name,
      )}, undefined, { priority: 5 }).catch(() => {}); })()`,
    );
  const triggerExpression = (name) =>
    runInPage(
      `(() => { const m = window.siqqisPet && window.siqqisPet.model; if (m) m.setExpression(${JSON.stringify(
        name,
      )}).catch(() => {}); })()`,
    );
  const trayIcon = nativeImage.createFromPath(path.join(PUBLIC, "icon.png"));
  const tray = new Tray(trayIcon);
  const updateTrayTip = () =>
    tray.setToolTip(panelState.locked ? "硅炁桌宠 spike（已锁定 — 右键托盘解锁）" : "硅炁桌宠 spike");
  updateTrayTip();
  const rebuildMenu = () => {
    let packs = [];
    try {
      packs = JSON.parse(fs.readFileSync(path.join(PUBLIC, "petpacks", "index.json"), "utf8")).packs || [];
    } catch {}
    tray.setContextMenu(
      Menu.buildFromTemplate([
        {
          label: win.isVisible() ? "隐藏" : "显示",
          click: () => (win.isVisible() ? win.hide() : win.show()),
        },
        {
          label: `面板缩放：${Math.round(panelState.scale * 100)}%（拖左边缘把手调整）`,
          enabled: false,
        },
        {
          label: "重置面板为 100%",
          enabled: !panelState.locked,
          click: () => {
            applyPanelScale(1, true);
            rebuildMenu();
          },
        },
        {
          label: "锁定面板（位置/尺寸/鼠标穿透）",
          type: "checkbox",
          checked: panelState.locked,
          click: () => setPanelLocked(!panelState.locked),
        },
        {
          label: `点击穿透：${mouseMode === "auto" ? "自动" : mouseMode === "on" ? "强制开" : "关闭"}`,
          click: () => {
            mouseMode = mouseMode === "auto" ? "on" : mouseMode === "on" ? "off" : "auto";
            applyMouseMode();
            rebuildMenu();
          },
        },
        ...(LAB
          ? [
              {
                label: "实验室：AI 生成新形象",
                click: () => {
                  win.show();
                  if (mouseMode === "auto") win.setIgnoreMouseEvents(false);
                  win.webContents
                    .executeJavaScript(
                      "window.siqqisPet && window.siqqisPet.openWorkshop && window.siqqisPet.openWorkshop()",
                    )
                    .catch((err) => console.error("open workshop failed", err));
                },
              },
            ]
          : []),
        {
          label: "动作",
          submenu: motionNames.map(([name, label]) => ({
            label,
            click: () => triggerMotion(name),
          })),
        },
        {
          label: "表情",
          submenu: expressionNames.map((name) => ({
            label: name,
            click: () => triggerExpression(name),
          })),
        },
        {
          label: "更换形象",
          submenu: packs.length
            ? packs.map((item) => ({
                label: item.name || item.id,
                click: () => win.loadURL(`http://127.0.0.1:${port}/?pack=${encodeURIComponent(item.id)}`),
              }))
            : [{ label: "无可用形象", enabled: false }],
        },
        { label: "刷新形象列表", click: rebuildMenu },
        { type: "separator" },
        { label: "退出", click: () => app.quit() },
      ]),
    );
  };
  refreshTrayMenu = rebuildMenu;
  rebuildMenu();
  win.on("show", rebuildMenu);
  win.on("hide", rebuildMenu);
  win.on("closed", () => app.quit());
  return win;
}

app.whenReady().then(async () => {
  const baseDir = process.env.PET_SOCIAL_DIR || path.join(app.getPath("userData"), "social");
  let service = null;
  if (LEGACY_SOCIAL_ENABLED) {
    try {
      const secretBox = createSafeStorageBox(safeStorage);
      service = new SocialService({
        baseDir,
        secretBox,
        displayName: "硅炁",
        avatarPack: process.env.PET_PACK || defaultPackId(),
        focusGraceMs: Number(process.env.PET_FOCUS_GRACE_MS) || undefined,
      });
      service.init();
      socialRuntime.service = service;
      console.log(`[social] legacy friend graph enabled at ${baseDir}`);
    } catch (err) {
      socialRuntime.error = err;
      console.error("[social] init failed", err);
    }
  } else {
    console.log("[social] legacy friend graph disabled (PET_LEGACY_SOCIAL=1 to enable)");
  }
  try {
    await initResonance(baseDir, service);
  } catch (err) {
    socialRuntime.resonanceError = err;
    console.error("[resonance] init failed", err);
  }

  // 引擎：找得到就起，起不来就降级（不阻塞身体启动）
  try {
    engineSupervisor = new EngineSupervisor({
      root: process.env.PET_ENGINE_DIR || path.join(__dirname, "..", "..", "engine"),
      port: Number(process.env.PET_ENGINE_PORT) || undefined,
      python: process.env.PET_PYTHON || undefined,
      autoStart: process.env.PET_ENGINE_AUTOSTART !== "0",
    });
    memoryApi = new MemoryApi({ supervisor: engineSupervisor, socialRuntime, engineRoot: engineSupervisor.root });
    const status = await engineSupervisor.start();
    console.log(`[engine] state=${status.state} port=${status.port} pid=${status.pid || "-"}`);
    if (status.state === "absent") console.log(`[engine] 降级运行：${status.error}`);
    if (status.state === "degraded") console.log(`[engine] 端口通了但健康检查未过：${status.error}`);
  } catch (err) {
    console.error("[engine] supervisor failed", err);
    engineSupervisor = null;
  }

  const server = await startServer();
  const port = server.address().port;
  console.log(`server http://127.0.0.1:${port}/`);
  createWindow(port);

  // 启动清扫：上次退出遗留的非终态作业——队列作业交 reconcile 对账，
  // 本地作业（图像模式）没有队列可回查，如实收口为失败，不允许永远 running。
  try {
    const summary = sweepJobs(JOBS, {
      spawnReconcile: (dir) => {
        const child = spawn(WORKSHOP_PY, [RECONCILE, dir], {
          cwd: SPIKE,
          env: { ...process.env, PYTHONIOENCODING: "utf-8", PYTHONUTF8: "1" },
          windowsHide: true,
          stdio: "ignore",
        });
        child.on("error", () => {});
      },
    });
    if (summary.aborted.length || summary.queuedForReconcile.length) {
      console.log("[jobs] startup sweep", JSON.stringify(summary));
    }
    // 上次是硬崩溃（没走 before-quit）：清扫出的遗留租约现在尽力释放。
    for (const dir of summary.staleLeases || []) {
      releaseLeaseForJob(dir, process.env.LLM_MONITOR || "http://127.0.0.1:3400").catch(() => {});
    }
  } catch (err) {
    console.error("[jobs] startup sweep failed", err);
  }
});

app.on("before-quit", (event) => {
  if (quitting) return;
  quitting = true;
  // 等作业收口 + 租约释放 + 引擎收尾再真正退出。
  event.preventDefault();
  const finish = () => app.quit();
  stopActiveJob("窗口退出").finally(() => {
    if (engineSupervisor) {
      engineSupervisor
        .stop()
        .catch((err) => console.error("[engine] stop failed", err))
        .finally(finish);
    } else {
      finish();
    }
  });
});

app.on("window-all-closed", () => app.quit());