const { app, BrowserWindow, Tray, Menu, screen, nativeImage, dialog, ipcMain } = require("electron");
const http = require("http");
const fs = require("fs");
const path = require("path");
const { spawn } = require("child_process");
const crypto = require("crypto");

// 工坊代码住在 tools/workshop/（与壳分离：它是 BUSL/专有，壳是 MIT）。
// 不能再用 ./workshop——那是旧扁平布局的路径，迁移后不存在。
const WORKSHOP_DIR = path.join(__dirname, "..", "..", "tools", "workshop");
const { abortJob, sweepJobs } = require(path.join(WORKSHOP_DIR, "job_manager"));
const EMBODIMENT = require(path.join(__dirname, "embodiment", "embodiment_bridge.js"));
const CORE_LIFECYCLE = require(path.join(__dirname, "embodiment", "core_lifecycle.js"));
const MODEL_CONFIG = require(path.join(__dirname, "embodiment", "model_config.js"));
const PANEL_BOUNDS = require(path.join(__dirname, "embodiment", "panel_bounds.js"));
const MEMORY_GUARD = require(path.join(__dirname, "embodiment", "memory_guard.js"));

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

// 上次选中的形象跨重启保留。页面内切换（location.href=/?pack=…）与托盘切换都以导航落地，
// 所以统一在 did-navigate 里记录，渲染层不用改。启动优先序：
// PET_PACK（显式指定，压过一切） > 上次选择 > index.json 的 default。
const PACK_SCHEMA = "siqqis.pet.pack_state.v1";
function packStatePath() {
  return path.join(app.getPath("userData"), "pack_state.json");
}
function packExists(id) {
  if (!id) return false;
  return fs.existsSync(path.join(PUBLIC, "petpacks", String(id), "manifest.json"));
}
function loadPackState() {
  try {
    const raw = JSON.parse(fs.readFileSync(packStatePath(), "utf8"));
    if (raw && raw.schema === PACK_SCHEMA) {
      const id = String(raw.pack || "").trim();
      // 包被删掉（旧选择失效）时回退默认，不白屏
      return packExists(id) ? id : "";
    }
  } catch {
    // 缺文件/坏文件 → 当作没选过
  }
  return "";
}
function savePackState(id) {
  const value = String(id || "").trim();
  if (!packExists(value)) return;
  try {
    const target = packStatePath();
    fs.mkdirSync(path.dirname(target), { recursive: true });
    const tmp = `${target}.tmp`;
    fs.writeFileSync(
      tmp,
      JSON.stringify({ schema: PACK_SCHEMA, pack: value, updated_at: new Date().toISOString() }, null, 2),
      { encoding: "utf8", mode: 0o600 },
    );
    fs.renameSync(tmp, target);
  } catch (err) {
    console.error("[pack] save state failed", err);
  }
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

if (LAB) fs.mkdirSync(JOBS, { recursive: true });

let mainWindow = null;
// 窗口关闭后，closed 事件、IPC 监听与未清理的定时器仍可能回调到旧引用。
// 统一用它判活，避免 "Object has been destroyed"（退出时报错的根因，4b2e953 引入）。
const winAlive = () => Boolean(mainWindow && !mainWindow.isDestroyed());
let activeJob = null;
let refreshTrayMenu = null;
let quitting = false;
let coreChild = null;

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
  if (String(body.kind || "pack") === "skin") {
    sendJson(res, 410, { ok: false, error: "皮肤装饰生成能力已下线（AI 新形象工坊只保留形象生成）" });
    return;
  }
  const prompt = String(body.prompt || "").trim().slice(0, 2000);
  let imagePath = "";
  if (mode === "prompt" && !prompt) {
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
    kind: "pack",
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

const LOCAL_API_TOKEN = crypto.randomBytes(24).toString("base64url");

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

// 本机写闸门（工坊 POST 与具身桥写操作共用）：同源 + JSON + 一次性令牌。
// 令牌来自 index.html 的 pet-local-token meta（每进程随机），挡住外部页面驱动本机接口。
function passLocalWriteGate(req, res) {
  const origin = req.headers.origin;
  if (origin && origin !== `http://${req.headers.host}`) {
    sendJson(res, 403, { ok: false, code: "origin_forbidden", error: "拒绝非本机页面来源" });
    return false;
  }
  const contentType = String(req.headers["content-type"] || "");
  if (!contentType.startsWith("application/json")) {
    sendJson(res, 415, { ok: false, code: "content_type_required", error: "只接受 application/json" });
    return false;
  }
  if (req.headers["x-pet-token"] !== LOCAL_API_TOKEN) {
    sendJson(res, 403, { ok: false, code: "token_required", error: "缺少本机一次性令牌" });
    return false;
  }
  return true;
}

// 把母仓 /api/siqqis/outbox/stream（SSE）透传给渲染层；上游不可达时诚实 502，不挂空流。
function proxyInboxStream(req, res) {
  const cfg = EMBODIMENT.resolveConfig();
  if (!cfg.enabled) {
    sendJson(res, 503, { ok: false, state: "disabled", reason: "embodiment_disabled" });
    return;
  }
  const client = cfg.baseUrl.startsWith("https:") ? require("https") : http;
  let upstream;
  let upstreamTimer = null;
  try {
    upstream = client.get(
      `${cfg.baseUrl}/api/siqqis/outbox/stream`,
      { headers: { Accept: "text/event-stream" } },
      (up) => {
        clearTimeout(upstreamTimer);
        if (up.statusCode !== 200) {
          up.resume();
          if (!res.headersSent) sendJson(res, 502, { ok: false, state: "unavailable", reason: `http_${up.statusCode}` });
          return;
        }
        res.writeHead(200, {
          "Content-Type": "text/event-stream; charset=utf-8",
          "Cache-Control": "no-cache",
          Connection: "keep-alive",
        });
        res.write(`: connected ${cfg.baseUrl}\n\n`);
        up.on("data", (chunk) => {
          try {
            res.write(chunk);
          } catch {}
        });
        up.on("end", () => {
          try {
            res.end();
          } catch {}
        });
        up.on("error", () => {
          try {
            res.end();
          } catch {}
        });
      },
    );
  } catch {
    sendJson(res, 502, { ok: false, state: "unavailable", reason: "unreachable" });
    return;
  }
  upstreamTimer = setTimeout(() => {
    try {
      upstream.destroy();
    } catch {}
    if (!res.headersSent) sendJson(res, 504, { ok: false, state: "unavailable", reason: "timeout" });
  }, 3000);
  upstream.on("error", () => {
    clearTimeout(upstreamTimer);
    if (!res.headersSent) sendJson(res, 502, { ok: false, state: "unavailable", reason: "unreachable" });
    else {
      try {
        res.end();
      } catch {}
    }
  });
  req.on("close", () => {
    clearTimeout(upstreamTimer);
    try {
      upstream.destroy();
    } catch {}
  });
}

// W6 对话 SSE 代理（受控）：仅接受有界的 {message, history, session_id}，原样透传母仓 compact SSE；
// 客户端断开/关闭面板 → 销毁上游，防裸模型调用在后台继续烧。
function proxyChatStream(req, res) {
  const cfg = EMBODIMENT.resolveConfig();
  if (!cfg.enabled) {
    sendJson(res, 503, { ok: false, state: "disabled", reason: "embodiment_disabled" });
    return;
  }
  readJsonBody(req, 300000)
    .then((body) => {
      const built = EMBODIMENT.buildChatPayload(body || {});
      if (!built.ok) {
        sendJson(res, 400, { ok: false, state: "connected", reason: built.reason });
        return;
      }
      const payload = Buffer.from(JSON.stringify(built.payload), "utf8");
      const client = cfg.baseUrl.startsWith("https:") ? require("https") : http;
      let target;
      try {
        target = new URL(`${cfg.baseUrl}/api/siqqis/chat/stream`);
      } catch {
        sendJson(res, 502, { ok: false, state: "unavailable", reason: "bad_base_url" });
        return;
      }
      const upstreamReq = client.request(
        {
          hostname: target.hostname,
          port: target.port || (target.protocol === "https:" ? 443 : 80),
          path: target.pathname + target.search,
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "Content-Length": payload.length,
            Accept: "text/event-stream",
          },
        },
        (up) => {
          if (up.statusCode !== 200) {
            let raw = "";
            up.on("data", (c) => {
              if (raw.length < 600) raw += c.toString("utf8");
            });
            up.on("end", () => {
              if (res.headersSent) return;
              let detail = raw.slice(0, 200);
              try {
                const parsed = JSON.parse(raw);
                if (parsed && (parsed.detail || parsed.message || parsed.error)) {
                  detail = String(parsed.detail || parsed.message || parsed.error).slice(0, 200);
                }
              } catch {}
              sendJson(res, 502, {
                ok: false,
                state: "unavailable",
                reason: `http_${up.statusCode}`,
                detail,
              });
            });
            return;
          }
          res.writeHead(200, {
            "Content-Type": "text/event-stream; charset=utf-8",
            "Cache-Control": "no-cache",
            Connection: "keep-alive",
          });
          up.on("data", (chunk) => {
            try {
              res.write(chunk);
            } catch {}
          });
          up.on("end", () => {
            try {
              res.end();
            } catch {}
          });
          up.on("error", () => {
            try {
              res.end();
            } catch {}
          });
        },
      );
      upstreamReq.setTimeout(330000, () => {
        try {
          upstreamReq.destroy(new Error("timeout"));
        } catch {}
      });
      upstreamReq.on("error", () => {
        if (!res.headersSent) sendJson(res, 502, { ok: false, state: "unavailable", reason: "unreachable" });
        else {
          try {
            res.end();
          } catch {}
        }
      });
      res.on("close", () => {
        try {
          upstreamReq.destroy();
        } catch {}
      });
      upstreamReq.write(payload);
      upstreamReq.end();
    })
    .catch((err) => sendJson(res, 400, { ok: false, error: err.message }));
}


// W6/W9 对话历史只读代理：GET /api/pet/chat/history?session_id= → 母仓 /api/siqqis/chat/history
function proxyChatHistory(req, res, url) {
  const cfg = EMBODIMENT.resolveConfig();
  if (!cfg.enabled) {
    sendJson(res, 503, { ok: false, state: "disabled", reason: "embodiment_disabled" });
    return;
  }
  const sid = String((url && url.searchParams.get("session_id")) || "").trim();
  if (sid && !/^[A-Za-z0-9_.:-]{1,80}$/.test(sid)) {
    sendJson(res, 400, { ok: false, reason: "invalid_session_id" });
    return;
  }
  let target;
  try {
    target = new URL(`${cfg.baseUrl}/api/siqqis/chat/history${sid ? `?session_id=${encodeURIComponent(sid)}` : ""}`);
  } catch {
    sendJson(res, 502, { ok: false, state: "unavailable", reason: "bad_base_url" });
    return;
  }
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 3000);
  fetch(target, { signal: controller.signal })
    .then(async (up) => {
      clearTimeout(timer);
      const text = await up.text();
      if (!up.ok) {
        if (!res.headersSent) sendJson(res, 502, { ok: false, state: "unavailable", reason: `http_${up.status}` });
        return;
      }
      try {
        res.writeHead(200, { "Content-Type": "application/json; charset=utf-8" });
        res.end(text);
      } catch {}
    })
    .catch(() => {
      clearTimeout(timer);
      if (!res.headersSent) sendJson(res, 502, { ok: false, state: "unavailable", reason: "unreachable" });
    });
}

// 轻量 ReAct 工作台：/api/pet/chat/sessions* 与 approvals 代理到 core /api/siqqis/chat/*
function proxyChatSessionApi(req, res, url, urlPath) {
  const cfg = EMBODIMENT.resolveConfig();
  if (!cfg.enabled) {
    sendJson(res, 503, { ok: false, state: "disabled", reason: "embodiment_disabled" });
    return;
  }
  const rest = urlPath.replace(/^\/api\/pet\/chat/, "");
  const allowed = /^\/sessions(?:\/[A-Za-z0-9_.:-]{1,80}(?:\/(?:messages|runs|todos|compact|close|stop))?)?$/.test(rest)
    || /^\/approvals\/[A-Za-z0-9_.:-]{1,80}\/decide$/.test(rest);
  if (!allowed) {
    sendJson(res, 400, { ok: false, error: "invalid_path" });
    return;
  }
  const sendUpstream = (body) => {
    const client = cfg.baseUrl.startsWith("https:") ? require("https") : http;
    let target;
    try {
      target = new URL(`${cfg.baseUrl}/api/siqqis/chat${rest}${url && url.search ? url.search : ""}`);
    } catch {
      sendJson(res, 502, { ok: false, state: "unavailable", reason: "bad_base_url" });
      return;
    }
    const payload = body == null ? null : Buffer.from(JSON.stringify(body), "utf8");
    const headers = { Accept: "application/json" };
    if (payload) {
      headers["Content-Type"] = "application/json";
      headers["Content-Length"] = payload.length;
    }
    const upReq = client.request(
      { hostname: target.hostname, port: target.port || (target.protocol === "https:" ? 443 : 80),
        path: target.pathname + target.search, method: req.method, headers },
      (up) => {
        const chunks = [];
        up.on("data", (c) => chunks.push(c));
        up.on("end", () => {
          if (res.headersSent) return;
          const buf = Buffer.concat(chunks);
          res.writeHead(up.statusCode || 502, {
            "Content-Type": up.headers["content-type"] || "application/json; charset=utf-8",
            "Cache-Control": "no-store",
          });
          res.end(buf);
        });
        up.on("error", () => {
          if (!res.headersSent) sendJson(res, 502, { ok: false, state: "unavailable", reason: "unreachable" });
        });
      },
    );
    upReq.setTimeout(120000, () => {
      try { upReq.destroy(new Error("timeout")); } catch {}
    });
    upReq.on("error", () => {
      if (!res.headersSent) sendJson(res, 502, { ok: false, state: "unavailable", reason: "unreachable" });
    });
    if (payload) upReq.write(payload);
    upReq.end();
  };
  if (req.method === "GET" || req.method === "DELETE") {
    sendUpstream(null);
    return;
  }
  readJsonBody(req, 1024 * 1024)
    .then((body) => sendUpstream(body && typeof body === "object" ? body : {}))
    .catch((err) => sendJson(res, 400, { ok: false, error: err.message }));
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
        // 本机 API 写闸门：工坊 POST 一律要来源同源 + JSON + 一次性令牌。
        // GET /api/workshop/status 是前端轮询读，不过闸。
        if (req.method === "POST" && !passLocalWriteGate(req, res)) return;
        handleWorkshop(req, res, urlPath, url).catch((err) => {
          if (!res.headersSent) sendJson(res, 500, { ok: false, error: err.message });
        });
        return;
      }
      // 1.0 自持状态面：壳内本地投影，不经引擎代理。必须排在 /api/ catch-all 之前。
      if (urlPath === "/api/pet/status" && req.method === "GET") {
        const repoRoot = path.join(__dirname, "..", "..");
        const { buildStatus } = require("./status/status_projection");
        const { probeProcessNames, warmProcessProbe } = require("./status/process_probe");
        warmProcessProbe();
        sendJson(res, 200, buildStatus({
          root: process.env.SIQQIS_ACTIVITY_ROOT || path.join(repoRoot, "engine"),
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
            hook_root: process.env.SIQQIS_ACTIVITY_ROOT || path.join(repoRoot, "engine"),
          },
        });
        return;
      }
      // 具身桥（W0/W1）：收件箱/邮件能力经本机回环代理母仓 siqqis。
      // 必须排在 /api/ catch-all 之前；连不上时如实 unavailable，不产合成 0。
      if (urlPath === "/api/pet/embodiment" && req.method === "GET") {
        EMBODIMENT.getSnapshot()
          .then((snap) => sendJson(res, 200, snap))
          .catch((err) =>
            sendJson(res, 200, {
              ok: false,
              schema: EMBODIMENT.SCHEMA,
              state: "unavailable",
              reason: String((err && err.message) || err),
              capabilities: { inbox: { available: false, reason: "snapshot_error", counts: null } },
            }),
          );
        return;
      }
      if (urlPath === "/api/pet/growth" && req.method === "GET") {
        EMBODIMENT.getGrowth()
          .then((data) => sendJson(res, 200, data))
          .catch((err) =>
            sendJson(res, 200, {
              ok: false,
              schema: EMBODIMENT.GROWTH_SCHEMA,
              state: "unavailable",
              reason: String((err && err.message) || err),
              channel: null,
              skill_tree: null,
              thinking: null,
              context_gain: null,
              evolution: null,
            }),
          );
        return;
      }
      if (urlPath === "/api/pet/chat/sessions" || urlPath.startsWith("/api/pet/chat/sessions/")
          || urlPath.startsWith("/api/pet/chat/approvals/")) {
        if (req.method !== "GET" && req.method !== "DELETE" && !passLocalWriteGate(req, res)) return;
        if (req.method === "DELETE" && !passLocalWriteGate(req, res)) return;
        proxyChatSessionApi(req, res, url, urlPath);
        return;
      }
      if (urlPath === "/api/pet/chat/stream" && req.method === "POST") {
        if (!passLocalWriteGate(req, res)) return;
        proxyChatStream(req, res);
        return;
      }
      if (urlPath === "/api/pet/chat/history" && req.method === "GET") {
        proxyChatHistory(req, res, url);
        return;
      }
      // 知识/记忆生命周期总览（只读聚合：记忆库 + 图谱 + 调度 + 9D 状态）
      if (urlPath === "/api/pet/knowledge/overview" && req.method === "GET") {
        EMBODIMENT.getKnowledgeOverview()
          .then((data) => sendJson(res, 200, data))
          .catch((err) =>
            sendJson(res, 200, {
              ok: false,
              schema: EMBODIMENT.KNOWLEDGE_OVERVIEW_SCHEMA,
              state: "unavailable",
              reason: String((err && err.message) || err),
              memory: null,
              knowledge_graph: null,
              nine_d: null,
              governance: null,
            }),
          );
        return;
      }
      // 知识图谱：GET 检索/概览；POST /rebuild 写闸门触发重建（docs/repos/code/memory）
      if (urlPath === "/api/pet/kg" && req.method === "GET") {
        const q = url.searchParams.get("q") || "";
        const type = url.searchParams.get("type") || "";
        const limit = Number(url.searchParams.get("limit")) || 20;
        EMBODIMENT.getKnowledge({ q, type, limit })
          .then((data) => sendJson(res, 200, data))
          .catch((err) =>
            sendJson(res, 200, {
              ok: false,
              schema: EMBODIMENT.KG_SCHEMA,
              state: "unavailable",
              reason: String((err && err.message) || err),
              graph: null,
              items: [],
              count: 0,
            }),
          );
        return;
      }
      if (urlPath === "/api/pet/kg/node" && req.method === "GET") {
        const nodeId = url.searchParams.get("id") || "";
        EMBODIMENT.getKgNode(nodeId)
          .then((data) => sendJson(res, 200, data))
          .catch((err) =>
            sendJson(res, 200, {
              ok: false,
              schema: EMBODIMENT.KG_NODE_SCHEMA,
              state: "unavailable",
              reason: String((err && err.message) || err),
              node: null,
              out_edges: [],
              in_edges: [],
              counts: null,
            }),
          );
        return;
      }
      if (urlPath === "/api/pet/kg/rebuild" && req.method === "POST") {
        if (!passLocalWriteGate(req, res)) return;
        EMBODIMENT.rebuildKnowledge()
          .then((data) => sendJson(res, 200, data))
          .catch((err) =>
            sendJson(res, 200, {
              ok: false,
              schema: EMBODIMENT.KG_SCHEMA,
              state: "unavailable",
              reason: String((err && err.message) || err),
              rebuilt: false,
              graph: null,
            }),
          );
        return;
      }
      // 跨项目记忆：GET 检索/列表；POST /add 新增；POST /ingest 导入（写走本机闸门）
      if (urlPath === "/api/pet/memory" && req.method === "GET") {
        const scope = url.searchParams.get("scope") || "";
        const q = url.searchParams.get("q") || "";
        const projectId = url.searchParams.get("project_id") || "";
        const limit = Number(url.searchParams.get("limit")) || 50;
        EMBODIMENT.getMemory({ scope, q, project_id: projectId, limit })
          .then((data) => sendJson(res, 200, data))
          .catch((err) =>
            sendJson(res, 200, {
              ok: false,
              schema: EMBODIMENT.MEMORY_SCHEMA,
              state: "unavailable",
              reason: String((err && err.message) || err),
              items: [],
              count: 0,
              stats: null,
            }),
          );
        return;
      }
      if (urlPath === "/api/pet/memory/add" && req.method === "POST") {
        if (!passLocalWriteGate(req, res)) return;
        readJsonBody(req)
          .then(async (body) => sendJson(res, 200, await EMBODIMENT.addMemory(body && typeof body === "object" ? body : {})))
          .catch((err) => sendJson(res, 400, { ok: false, schema: EMBODIMENT.MEMORY_SCHEMA, state: "unavailable", reason: err.message, entry: null }));
        return;
      }
      if (urlPath === "/api/pet/memory/ingest" && req.method === "POST") {
        if (!passLocalWriteGate(req, res)) return;
        readJsonBody(req)
          .then(async (body) => sendJson(res, 200, await EMBODIMENT.ingestMemory(body && typeof body === "object" ? body : {})))
          .catch((err) => sendJson(res, 400, { ok: false, schema: EMBODIMENT.MEMORY_SCHEMA, state: "unavailable", reason: err.message }));
        return;
      }
      if (urlPath === "/api/pet/memory/update" && req.method === "POST") {
        if (!passLocalWriteGate(req, res)) return;
        readJsonBody(req)
          .then(async (body) => sendJson(res, 200, await EMBODIMENT.memoryUpdate(body && typeof body === "object" ? body : {})))
          .catch((err) => sendJson(res, 400, { ok: false, schema: EMBODIMENT.MEMORY_SCHEMA, state: "unavailable", reason: err.message, entry: null }));
        return;
      }
      if (urlPath === "/api/pet/memory/delete" && req.method === "POST") {
        if (!passLocalWriteGate(req, res)) return;
        readJsonBody(req)
          .then(async (body) => sendJson(res, 200, await EMBODIMENT.memoryDelete(body && body.id)))
          .catch((err) => sendJson(res, 400, { ok: false, schema: EMBODIMENT.MEMORY_SCHEMA, state: "unavailable", reason: err.message, entry: null }));
        return;
      }
      // 项目/连仓：GET 读注册表 + repo_pulse 快照；POST 写闸门触发一次只读脉动（不改项目文件）
      if (urlPath === "/api/pet/projects" && req.method === "GET") {
        EMBODIMENT.getProjects()
          .then((data) => sendJson(res, 200, data))
          .catch((err) =>
            sendJson(res, 200, {
              ok: false,
              schema: EMBODIMENT.PROJECTS_SCHEMA,
              state: "unavailable",
              reason: String((err && err.message) || err),
              pulse: null,
              repos: [],
              counts: null,
            }),
          );
        return;
      }
      if (urlPath === "/api/pet/projects/pulse" && req.method === "POST") {
        if (!passLocalWriteGate(req, res)) return;
        EMBODIMENT.pulseProjects()
          .then((data) => sendJson(res, 200, data))
          .catch((err) =>
            sendJson(res, 200, {
              ok: false,
              schema: EMBODIMENT.PROJECTS_SCHEMA,
              state: "unavailable",
              reason: String((err && err.message) || err),
              pulse: null,
              repos: [],
              counts: null,
            }),
          );
        return;
      }
      if (urlPath === "/api/pet/projects/add" && req.method === "POST") {
        if (!passLocalWriteGate(req, res)) return;
        readJsonBody(req)
          .then(async (body) => sendJson(res, 200, await EMBODIMENT.registerProject(body && typeof body === "object" ? body : {})))
          .catch((err) => sendJson(res, 400, { ok: false, schema: EMBODIMENT.PROJECTS_SCHEMA, state: "unavailable", reason: err.message, code: null, error: err.message, repos: [], counts: null }));
        return;
      }
      if (urlPath === "/api/pet/projects/remove" && req.method === "POST") {
        if (!passLocalWriteGate(req, res)) return;
        readJsonBody(req)
          .then(async (body) => sendJson(res, 200, await EMBODIMENT.removeProject(body && body.id)))
          .catch((err) => sendJson(res, 400, { ok: false, schema: EMBODIMENT.PROJECTS_SCHEMA, state: "unavailable", reason: err.message, code: null, error: err.message, repos: [], counts: null }));
        return;
      }
      // 模型配置：读写产品数据根 <SIQQIS_CORE_HOME>/engine/data/model_config.json（密钥不回显；写走本机闸门）
      if (urlPath === "/api/pet/model-config" && req.method === "GET") {
        const coreHome = CORE_LIFECYCLE.resolveCoreConfig(process.env).home || "";
        sendJson(res, 200, MODEL_CONFIG.statusModelConfig(process.env, coreHome));
        return;
      }
      if (urlPath === "/api/pet/model-config" && req.method === "POST") {
        if (!passLocalWriteGate(req, res)) return;
        const coreHome = CORE_LIFECYCLE.resolveCoreConfig(process.env).home || "";
        readJsonBody(req)
          .then((body) => {
            const out = MODEL_CONFIG.saveModelConfig(body && typeof body === "object" ? body : {}, process.env, coreHome);
            sendJson(res, out.ok ? 200 : 400, out);
          })
          .catch((err) => sendJson(res, 400, { ok: false, error: err.message }));
        return;
      }
      if (urlPath === "/api/pet/home-guard" && req.method === "GET") {
        EMBODIMENT.getHomeGuard()
          .then((data) => sendJson(res, 200, data))
          .catch((err) =>
            sendJson(res, 200, {
              ok: false,
              schema: EMBODIMENT.HOME_GUARD_SCHEMA,
              state: "unavailable",
              reason: String((err && err.message) || err),
              verdict: null,
              summary: null,
              posture_level: null,
              layers_on: null,
              layers_total: null,
              live_on: null,
              honey_triggered_24h: null,
              data_quality: null,
              emergency: null,
              control: null,
              external_edge: null,
              detector: null,
              arsenal: null,
              stranger: null,
            }),
          );
        return;
      }
      if (urlPath === "/api/pet/firewall/control" && req.method === "POST") {
        if (!passLocalWriteGate(req, res)) return;
        const coreHome = CORE_LIFECYCLE.resolveCoreConfig(process.env).home || "";
        readJsonBody(req)
          .then(async (body) => {
            const out = await EMBODIMENT.controlFirewall(body && typeof body === "object" ? body : {}, { coreHome });
            sendJson(res, out.ok ? 200 : (out.state === "disabled" ? 409 : 400), out);
          })
          .catch((err) => sendJson(res, 400, { ok: false, schema: EMBODIMENT.FIREWALL_CONTROL_SCHEMA, state: "unavailable", reason: String((err && err.message) || err), action: null, message: null }));
        return;
      }
      if (urlPath === "/api/pet/todos" && req.method === "GET") {
        EMBODIMENT.getTodos()
          .then((data) => sendJson(res, 200, data))
          .catch((err) =>
            sendJson(res, 200, {
              ok: false,
              schema: EMBODIMENT.TODOS_SCHEMA,
              state: "unavailable",
              reason: String((err && err.message) || err),
              pending_count: null,
              items: [],
            }),
          );
        return;
      }
      if (urlPath === "/api/pet/todos/decide" && req.method === "POST") {
        if (!passLocalWriteGate(req, res)) return;
        readJsonBody(req)
          .then(async (body) =>
            sendJson(res, 200, await EMBODIMENT.decideSuggestion(body && body.id, body && body.action)),
          )
          .catch((err) => sendJson(res, 400, { ok: false, error: err.message }));
        return;
      }
      if (urlPath === "/api/pet/inbox" && req.method === "GET") {
        const view = url.searchParams.get("view") || "inbox";
        if (!["inbox", "archived", "all"].includes(view)) {
          sendJson(res, 400, { ok: false, error: "invalid_view" });
          return;
        }
        EMBODIMENT.getInbox(view)
          .then((data) => sendJson(res, 200, data))
          .catch((err) =>
            sendJson(res, 200, {
              ok: false,
              state: "unavailable",
              reason: String((err && err.message) || err),
              view,
              items: [],
              counts: null,
            }),
          );
        return;
      }
      if (urlPath === "/api/pet/inbox/ack-batch" && req.method === "POST") {
        if (!passLocalWriteGate(req, res)) return;
        readJsonBody(req)
          .then(async (body) => sendJson(res, 200, await EMBODIMENT.ackBatch(body && body.ids)))
          .catch((err) => sendJson(res, 400, { ok: false, error: err.message }));
        return;
      }
      if (urlPath === "/api/pet/inbox/ack-all" && req.method === "POST") {
        if (!passLocalWriteGate(req, res)) return;
        readJsonBody(req)
          .then(async () => sendJson(res, 200, await EMBODIMENT.ackAll()))
          .catch((err) => sendJson(res, 400, { ok: false, error: err.message }));
        return;
      }
      if (urlPath === "/api/pet/inbox/restore-batch" && req.method === "POST") {
        if (!passLocalWriteGate(req, res)) return;
        readJsonBody(req)
          .then(async (body) => sendJson(res, 200, await EMBODIMENT.restoreBatch(body && body.action_ids)))
          .catch((err) => sendJson(res, 400, { ok: false, error: err.message }));
        return;
      }
      if (urlPath === "/api/pet/inbox/stream" && req.method === "GET") {
        proxyInboxStream(req, res);
        return;
      }
      if (urlPath.startsWith("/api/")) {
        sendJson(res, 404, { ok: false, code: "endpoint_not_found", error: `未知接口：${urlPath}` });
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
      const port = Number(process.env.SIQQIS_PET_PORT) || candidates[idx];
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
const {
  PANEL_BASE_W, PANEL_BASE_H, PANEL_MARGIN, PANEL_MIN_SCALE, PANEL_MAX_SCALE,
} = PANEL_BOUNDS;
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

// 缩放夹紧/上限按「窗口当前所在显示器」的 workArea 算（多屏时副屏坐标自成体系；
// 旧实现写死 getPrimaryDisplay() → 副屏拖边缩放会把窗口夹回主屏边缘）。
function panelWorkAreaForBounds(bounds) {
  try {
    const d = screen.getDisplayMatching(bounds);
    if (d && d.workArea) return d.workArea;
  } catch {
    /* fallthrough */
  }
  return screen.getPrimaryDisplay().workArea;
}

function createWindow(port) {
  loadPanelState();
  // 启动出厂位：主屏右下（契约「未拖动时出厂位仍贴屏幕右下」）
  const initial = PANEL_BOUNDS.panelScaleBounds(panelState.scale, null, screen.getPrimaryDisplay().workArea);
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
    icon: process.platform === "win32" ? path.join(__dirname, "pet.ico") : path.join(PUBLIC, "icon.png"),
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
  const startPack = process.env.PET_PACK || loadPackState() || defaultPackId() || "";
  if (startPack) query.push(`pack=${encodeURIComponent(startPack)}`);
  if (LAB) query.push("lab=1");
  if (DEV_ARTIFACTS) query.push("dev=1");
  win.loadURL(`http://127.0.0.1:${port}/${query.length ? `?${query.join("&")}` : ""}`);
  // 形象选择跨重启保留：任何带 ?pack= 的导航（衣橱切换 / 托盘切换 / 工坊出图）都记下来。
  win.webContents.on("did-navigate", (_event, url) => {
    try {
      const pack = new URL(String(url)).searchParams.get("pack");
      if (pack) savePackState(pack);
    } catch {
      // 非法 URL：不记录
    }
  });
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
    // 窗口关闭时 closed 事件仍会走到这里，此时引用还在但对象已销毁，
    // 直接解引用会抛 TypeError: Object has been destroyed（退出时报错的根因）。
    if (!winAlive()) return;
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
    if (!winAlive() || event.sender !== mainWindow.webContents) return;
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
    if (!winAlive()) return;
    if (mouseMode !== "off") applyMouseMode();
  };
  ipcMain.on("siqqis:drag-start", (event) => {
    if (!winAlive() || event.sender !== mainWindow.webContents || dragSession) return;
    if (panelState.locked) return; // 锁定：拖不动
    const start = screen.getCursorScreenPoint();
    const [winX, winY] = mainWindow.getPosition();
    // 拖窗期间必须可接收鼠标，否则窗口在光标下"漏"过去，指针增量就断了
    mainWindow.setIgnoreMouseEvents(false);
    const timer = setInterval(() => {
      if (!dragSession || !winAlive()) return;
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
    if (!winAlive() || event.sender !== mainWindow.webContents) return;
    if (!dragSession) return;
    const [x, y] = mainWindow.getPosition();
    console.log(`[drag] end at ${x},${y}`);
    stopWindowDrag();
  });
  win.on("closed", stopWindowDrag);
  if (panelState.locked) applyMouseMode(); // 启动即锁定：直接进穿透态（托盘右键是唯一出口）
  win.webContents.on("did-finish-load", () => {
    if (winAlive()) {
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
  const applyPanelScale = (scale, persist = false, anchor = null, workArea = null) => {
    const current = winAlive() ? mainWindow.getBounds() : null;
    const wa = workArea || (current ? panelWorkAreaForBounds(current) : screen.getPrimaryDisplay().workArea);
    // 无显式锚点（Ctrl+滚轮/菜单）：以当前窗口中心为锚，缩放留在原地不跳屏
    const useAnchor = anchor || (current ? PANEL_BOUNDS.centeredAnchor(current, scale, wa) : null);
    const applied = PANEL_BOUNDS.panelScaleBounds(scale, useAnchor, wa);
    panelState.scale = applied.scale;
    if (winAlive()) {
      mainWindow.setBounds(applied.bounds, false);
      mainWindow.webContents.setZoomFactor(applied.scale);
      mainWindow.webContents.send("siqqis:panel-scale", applied.scale);
    }
    if (persist) savePanelState();
  };
  // 四边 + 四角共用一个缩放会话：edge 指出拖的是哪条边，按起始框保对边不动。
  ipcMain.on("siqqis:panel-scale-start", (event, edge) => {
    if (!winAlive() || event.sender !== mainWindow.webContents || scaleSession || panelState.locked) return;
    const dir = String(edge || "left");
    const start = screen.getCursorScreenPoint();
    const startBounds = mainWindow.getBounds();
    // 以缩放到一半开始时窗口所在显示器为准（拖出边界时也不会被算到别屏）
    const workArea = panelWorkAreaForBounds(startBounds);
    mainWindow.setIgnoreMouseEvents(false); // 拖动期间必须可接鼠标（与拖窗同理）
    const timer = setInterval(() => {
      if (!scaleSession || !winAlive()) return;
      const now = screen.getCursorScreenPoint();
      scaleSession.lastX = now.x;
      const dx = now.x - scaleSession.startX;
      const dy = now.y - scaleSession.startY;
      const horiz = dir.includes("left") || dir.includes("right");
      const vert = dir.includes("top") || dir.includes("bottom");
      // 左/上边向外拖是放大，所以取反；右/下边向外拖本来就是放大。
      const sizeDX = dir.includes("left") ? -dx : dx;
      const sizeDY = dir.includes("top") ? -dy : dy;
      let factor;
      if (horiz && vert) {
        const relX = sizeDX / scaleSession.startW;
        const relY = sizeDY / scaleSession.startH;
        factor = 1 + (Math.abs(relX) >= Math.abs(relY) ? relX : relY);
      } else if (horiz) {
        factor = 1 + sizeDX / scaleSession.startW;
      } else {
        factor = 1 + sizeDY / scaleSession.startH;
      }
      const size = PANEL_BOUNDS.scaleToSize(scaleSession.startScale * factor, scaleSession.workArea);
      let x = startBounds.x;
      let y = startBounds.y;
      if (dir.includes("left")) x = startBounds.x + startBounds.width - size.width;
      if (dir.includes("top")) y = startBounds.y + startBounds.height - size.height;
      applyPanelScale(size.scale, false, { x, y }, scaleSession.workArea);
    }, 16);
    scaleSession = {
      startX: start.x,
      startY: start.y,
      startW: startBounds.width,
      startH: startBounds.height,
      startScale: startBounds.width / PANEL_BASE_W,
      lastX: start.x,
      timer,
      workArea,
    };
    console.log(`[panel] scale start edge=${dir} ${panelState.scale} bounds=${JSON.stringify(startBounds)}`);
  });
  ipcMain.on("siqqis:panel-scale-end", (event) => {
    if (!winAlive() || event.sender !== mainWindow.webContents || !scaleSession) return;
    const { startX, lastX, startW } = scaleSession;
    stopPanelScale();
    savePanelState();
    rebuildMenu();
    console.log(`[panel] scale end ${panelState.scale} startX=${startX} lastX=${lastX} startW=${startW}`);
  });
  ipcMain.on("siqqis:panel-lock", (event, locked) => {
    if (!winAlive() || event.sender !== mainWindow.webContents) return;
    setPanelLocked(Boolean(locked));
  });
  ipcMain.on("siqqis:panel-scale-set", (event, scale) => {
    if (!winAlive() || event.sender !== mainWindow.webContents || panelState.locked) return;
    applyPanelScale(Number(scale), true);
    rebuildMenu();
  });
  ipcMain.handle("siqqis:panel-state-get", (event) => {
    if (!winAlive() || event.sender !== mainWindow.webContents) return null;
    return { scale: panelState.scale, locked: panelState.locked };
  });
  function setPanelLocked(locked) {
    if (panelState.locked === locked) return;
    panelState.locked = locked;
    stopWindowDrag();
    if (scaleSession) stopPanelScale();
    savePanelState();
    if (winAlive()) {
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
          // 只保留仍存在的交互区；#chat-fab/#chatbar/#chat-panel（聊天面）、
          // #life-panel/#life-dot（成长卡）、#acc-menu/#status（更早退役）均无 DOM，
          // 留在名单里是死 token，2026-12-13 一并清。
          const interactiveSelector = "button, input, textarea, select, a, #drag, #bubble, #gallery, #left-rail, #pet-card, #inbox-panel, #todos-panel, #chat-panel, #growth-panel, #homeguard-panel, #panel-scale-handle, .panel-scale-edge, .panel-scale-corner, #workshop .workshop-card";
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
    ["Blink", "眨眼"],
    ["Nod", "点头"],
    ["Shake", "摇头"],
    ["Talk", "说话"],
    ["LookAround", "张望"],
    ["Sway", "摇摆"],
    ["Stretch", "伸懒腰"],
    ["Shy", "害羞"],
    ["Curious", "好奇"],
    ["Live2D_haru_m01", "动作 01"],
    ["Live2D_haru_m02", "动作 02"],
    ["Live2D_haru_m03", "动作 03"],
    ["Live2D_haru_m04", "动作 04"],
    ["Live2D_haru_m05", "动作 05"],
    ["Live2D_haru_m06", "动作 06"],
    ["Live2D_haru_m07", "动作 07"],
    ["Live2D_haru_m08", "动作 08"],
    ["Live2D_haru_m09", "动作 09"],
    ["Live2D_haru_m10", "动作 10"],
    ["Live2D_haru_m11", "动作 11"],
    ["Live2D_haru_m12", "动作 12"],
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
    win.webContents
      .executeJavaScript(
        `(() => { try { window.siqqisPet && window.siqqisPet.perf && window.siqqisPet.perf.wake("tray"); } catch {} })(); ${script}`,
      )
      .catch((err) => console.error("tray action failed", err));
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
  const trayIcon = nativeImage.createFromPath(path.join(PUBLIC, "tray.png"));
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
          label: "邮件（收件箱）",
          click: () => {
            win.show();
            if (mouseMode === "auto") win.setIgnoreMouseEvents(false);
            win.webContents
              .executeJavaScript("window.siqqisPet && window.siqqisPet.openInbox && window.siqqisPet.openInbox()")
              .catch((err) => console.error("open inbox failed", err));
          },
        },
        {
          label: "待办（演化待决策）",
          click: () => {
            win.show();
            if (mouseMode === "auto") win.setIgnoreMouseEvents(false);
            win.webContents
              .executeJavaScript("window.siqqisPet && window.siqqisPet.openTodos && window.siqqisPet.openTodos()")
              .catch((err) => console.error("open todos failed", err));
          },
        },
        {
          label: "对话（硅炁）",
          click: () => {
            win.show();
            if (mouseMode === "auto") win.setIgnoreMouseEvents(false);
            win.webContents
              .executeJavaScript("window.siqqisPet && window.siqqisPet.openChat && window.siqqisPet.openChat()")
              .catch((err) => console.error("open chat failed", err));
          },
        },

        {
          label: "攻性防壁（防壁态势 · 部署与交互）",
          click: () => {
            win.show();
            if (mouseMode === "auto") win.setIgnoreMouseEvents(false);
            win.webContents
              .executeJavaScript("window.siqqisPet && window.siqqisPet.openHomeGuard && window.siqqisPet.openHomeGuard()")
              .catch((err) => console.error("open homeguard failed", err));
          },
        },
        {
          label: "成长（硅炁）",
          click: () => {
            win.show();
            if (mouseMode === "auto") win.setIgnoreMouseEvents(false);
            win.webContents
              .executeJavaScript("window.siqqisPet && window.siqqisPet.openGrowth && window.siqqisPet.openGrowth()")
              .catch((err) => console.error("open growth failed", err));
          },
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
  win.on("show", () => {
    rebuildMenu();
    if (winAlive()) {
      win.webContents
        .executeJavaScript(
          `(() => { try { window.siqqisPet && window.siqqisPet.perf && window.siqqisPet.perf.wake("show"); } catch {} })()`,
        )
        .catch(() => {});
    }
  });
  win.on("hide", rebuildMenu);
  win.on("closed", () => app.quit());
  return win;
}

let memoryGuardTimer = null;
function startMemoryGuard() {
  try {
    const cfg = MEMORY_GUARD.resolveGuardConfig(process.env);
    if (!cfg.enabled) return;
    memoryGuardTimer = setInterval(() => {
      try {
        if (quitting) return;
        const totalMb = MEMORY_GUARD.sumMetricsMb(app.getAppMetrics());
        const res = MEMORY_GUARD.evaluate({ totalMb, thresholdMb: cfg.thresholdMb, busy: Boolean(activeJob) });
        if (res.action === "restart") {
          console.log("[memory-guard] restart", JSON.stringify(res), "pid", process.pid);
          // 只重启桌宠壳；内嵌 core supervisor 独立存活（child），新桌宠直接复用 8899
          try { app.relaunch(); } catch {}
          app.exit(0);
        }
      } catch (err) {
        console.error("[memory-guard] check failed", err && err.message);
      }
    }, cfg.intervalMs);
    if (memoryGuardTimer.unref) memoryGuardTimer.unref();
  } catch (err) {
    console.error("[memory-guard] init failed", err && err.message);
  }
}

app.whenReady().then(async () => {
  // 进程探针预热：tasklist 单次约 0.7s；后台异步跑，避免状态轮询同步阻塞主进程事件循环
  try { require("./status/process_probe").warmProcessProbe(); } catch {}

  // W2：桌宠主进程拉起内嵌 siqqis-core（supervisor 单实例；不阻塞窗口创建，桥自行轮询重连）
  try {
    const coreCfg = CORE_LIFECYCLE.resolveCoreConfig(process.env);
    CORE_LIFECYCLE.ensureCoreRunning(coreCfg)
      .then((res) => {
        if (res && res.spawned && res.pid) coreChild = { pid: res.pid };
        console.log("[core]", JSON.stringify(res));
      })
      .catch((err) => console.error("[core] ensure failed", err && err.message));
  } catch (err) {
    console.error("[core] lifecycle error", err);
  }

  const server = await startServer();
  const port = server.address().port;
  console.log(`server http://127.0.0.1:${port}/`);
  createWindow(port);
  startMemoryGuard();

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
  } catch (err) {
    console.error("[jobs] startup sweep failed", err);
  }
});

app.on("before-quit", (event) => {
  if (quitting) return;
  quitting = true;
  // 等作业收口再真正退出。
  event.preventDefault();
  stopActiveJob("窗口退出").finally(() => {
    try { CORE_LIFECYCLE.stopCore(coreChild); } catch {}
    app.quit();
  });
});

app.on("window-all-closed", () => app.quit());