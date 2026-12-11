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

app.commandLine.appendSwitch("enable-transparent-visuals");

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
};

const DEV_ARTIFACTS = process.env.PET_DEV === "1";
const LAB = process.env.PET_LAB === "1";

if (LAB) fs.mkdirSync(JOBS, { recursive: true });

let mainWindow = null;
let activeJob = null;
let refreshTrayMenu = null;
let quitting = false;
const socialRuntime = { service: null, error: null };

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

function proxyToLife(req, res, rawUrl) {
  const upstream = http.request(
    {
      hostname: "127.0.0.1",
      port: 8888,
      path: rawUrl,
      method: req.method,
      headers: { ...req.headers, host: "127.0.0.1:8888" },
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
    res.end(JSON.stringify({ ok: false, error: "life service unreachable", detail: err.message }));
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
    const server = http.createServer((req, res) => {
      const rawUrl = req.url || "/";
      const urlPath = decodeURIComponent(rawUrl.split("?")[0]);
      const url = new URL(rawUrl, "http://127.0.0.1");
      if (LAB && urlPath.startsWith("/api/workshop/")) {
        handleWorkshop(req, res, urlPath, url).catch((err) => {
          if (!res.headersSent) sendJson(res, 500, { ok: false, error: err.message });
        });
        return;
      }
      if (urlPath.startsWith("/api/pet-social/")) {
        handlePetSocial(req, res, urlPath, url, socialRuntime).catch((err) => {
          if (!res.headersSent) sendJson(res, 500, { ok: false, error: err.message });
        });
        return;
      }
      if (urlPath.startsWith("/api/")) {
        proxyToLife(req, res, rawUrl);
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

function createWindow(port) {
  const display = screen.getPrimaryDisplay();
  const winW = 560;
  const winH = 760;
  const margin = 24;
  const bounds = {
    x: Math.round(display.workArea.x + display.workArea.width - winW - margin),
    y: Math.round(display.workArea.y + display.workArea.height - winH - margin),
    width: winW,
    height: winH,
  };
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
  win.webContents.on("did-finish-load", () => {
    win.webContents
      .executeJavaScript(
        `(() => {
          if (window.siqqisAutoThrough) return;
          window.siqqisAutoThrough = true;
          const interactiveSelector = "button, input, textarea, select, a, #drag, #chat-fab, #chatbar, #bubble, #gallery, #acc-menu, #status, #life-dot, #life-panel, #left-rail, #chat-panel, #friend-panel, #pet-card, #workshop .workshop-card";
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
  tray.setToolTip("硅炁桌宠 spike");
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
  try {
    const baseDir = process.env.PET_SOCIAL_DIR || path.join(app.getPath("userData"), "social");
    const secretBox = createSafeStorageBox(safeStorage);
    const service = new SocialService({
      baseDir,
      secretBox,
      displayName: "硅炁",
      avatarPack: process.env.PET_PACK || defaultPackId(),
      focusGraceMs: Number(process.env.PET_FOCUS_GRACE_MS) || undefined,
    });
    service.init();
    socialRuntime.service = service;
    console.log(`[social] ready at ${baseDir}`);
  } catch (err) {
    socialRuntime.error = err;
    console.error("[social] init failed", err);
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
  // 等作业收口 + 租约释放再真正退出；没有活动作业时 stopActiveJob 立即返回。
  event.preventDefault();
  stopActiveJob("窗口退出").finally(() => app.quit());
});

app.on("window-all-closed", () => app.quit());