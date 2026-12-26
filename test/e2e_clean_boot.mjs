// 干净开箱门：真启一个实例（空数据根 + 空 userData），验证 1.0 的"开箱即可用、缺件如实说"。
//
// 四条断言（对应方案 Task 7 Step 1）：
//   A1 无假告警：干净根下 activity.state 不得为 alert，页面不得出现"生命服务暂时不可用"这类常驻假警
//   A2 不假亮：小宠槽位数 = 注册表 enabled 数；无 hook 证据时没有任何槽亮成 live/weak/done/error
//   A3 证据到位就亮：真跑一次 hook 写新鲜证据 → 对应槽变 live 且文案为「执行中」（端到端，不 mock）
//   A4 工坊门控：一级 tab「AI 工坊」打开即部署引导（说明+状态+复制指南针提示词），未就绪隐藏生成区
//
// 为什么必须真启：单测能盖住投影函数，盖不住"空根冷启动时 UI 会不会自己造一条告警"。
import fs from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { spawn, spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import WebSocket from "ws";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const PY = process.env.PET_PYTHON || (process.platform === "win32" ? "python" : "python3");

let fail = 0;
const ok = (m) => console.log(`PASS ${m}`);
const bad = (m, d) => {
  console.log(`FAIL ${m}${d ? " — " + d : ""}`);
  fail++;
};

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function electronExe() {
  if (process.platform === "win32") return path.join(ROOT, "node_modules", "electron", "dist", "electron.exe");
  return path.join(ROOT, "node_modules", ".bin", "electron");
}

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on("error", reject);
    srv.listen(0, "127.0.0.1", () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
  });
}

async function waitFor(fn, timeoutMs, label, intervalMs = 400) {
  const deadline = Date.now() + timeoutMs;
  let last = null;
  while (Date.now() < deadline) {
    try {
      const v = await fn();
      if (v) return v;
      last = "falsy";
    } catch (err) {
      last = err.message;
    }
    await sleep(intervalMs);
  }
  throw new Error(`${label} 超时（${timeoutMs}ms，最后：${last}）`);
}

async function getJson(port, urlPath) {
  const res = await fetch(`http://127.0.0.1:${port}${urlPath}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`${urlPath} → HTTP ${res.status}`);
  return res.json();
}

class CDP {
  constructor(url) {
    this.ws = new WebSocket(url);
    this.nextId = 0;
    this.pending = new Map();
    this.ready = new Promise((resolve, reject) => {
      this.ws.once("open", resolve);
      this.ws.once("error", reject);
    });
    this.ws.on("message", (raw) => {
      let msg = null;
      try {
        msg = JSON.parse(raw.toString());
      } catch {
        return;
      }
      if (!msg || !msg.id || !this.pending.has(msg.id)) return;
      const entry = this.pending.get(msg.id);
      this.pending.delete(msg.id);
      if (msg.error) entry.reject(new Error(msg.error.message || "cdp error"));
      else entry.resolve(msg.result);
    });
  }

  send(method, params = {}) {
    return new Promise((resolve, reject) => {
      const id = (this.nextId += 1);
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
      setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          reject(new Error(`cdp ${method} timeout`));
        }
      }, 20000);
    });
  }

  async evaluate(expression) {
    const result = await this.send("Runtime.evaluate", {
      expression,
      awaitPromise: true,
      returnByValue: true,
      userGesture: true,
    });
    if (result && result.exceptionDetails) throw new Error(result.exceptionDetails.text || "evaluate exception");
    return result && result.result ? result.result.value : undefined;
  }

  close() {
    try {
      this.ws.close();
    } catch {}
  }
}

const WORK = fs.mkdtempSync(path.join(os.tmpdir(), "pet-cleanboot-"));
const DATA_ROOT = path.join(WORK, "activity-root");
const USER_DATA = path.join(WORK, "user-data");
fs.mkdirSync(DATA_ROOT, { recursive: true });

let app = null;
let cdp = null;
const logs = [];

function stopAll() {
  if (cdp) cdp.close();
  if (app && !app.killed) {
    if (process.platform === "win32") spawnSync("taskkill", ["/PID", String(app.pid), "/T", "/F"], { stdio: "ignore" });
    else app.kill("SIGTERM");
  }
  try {
    fs.rmSync(WORK, { recursive: true, force: true });
  } catch {}
}

async function main() {
  const PORT = await freePort();
  const DBG = await freePort();
  const env = {
    ...process.env,
    SIQQIS_PET_PORT: String(PORT),
    SIQQIS_ACTIVITY_ROOT: DATA_ROOT,
    SIQQIS_CORE_AUTOSTART: "off",
    PET_WORKSHOP_LOCAL_CONFIG: path.join(WORK, "missing-workshop.local.json"),
  };
  delete env.ELECTRON_RUN_AS_NODE;

  app = spawn(
    electronExe(),
    [".", `--user-data-dir=${USER_DATA}`, "--disable-gpu", `--remote-debugging-port=${DBG}`],
    { cwd: ROOT, env, stdio: ["ignore", "pipe", "pipe"], windowsHide: true },
  );
  app.stdout.on("data", (c) => logs.push(c.toString()));
  app.stderr.on("data", (c) => logs.push(c.toString()));

  await waitFor(() => getJson(PORT, "/api/pet/status").catch(() => null), 60000, "status API 起来", 500);
  ok(`实例已启动（SIQQIS_PET_PORT=${PORT}）`);

  // ── A1 无假告警 ──
  const contract = JSON.parse(fs.readFileSync(path.join(ROOT, "config", "status_contract.json"), "utf8"));
  const st = await getJson(PORT, "/api/pet/status");
  if (st.schema === contract.status_schema) ok(`A1 status schema = ${st.schema}`);
  else bad("A1 status schema 不符", `${st.schema} != ${contract.status_schema}`);

  if (st.activity && st.activity.state !== "alert") ok(`A1 干净根 activity.state=${st.activity.state}（非 alert）`);
  else bad("A1 冷启动即报 alert（假告警）", JSON.stringify(st.activity));

  // ── A2 槽位与不假亮 ──
  const caps = await getJson(PORT, "/api/pet/capabilities");
  const enabled = caps.status && caps.status.platforms_enabled;
  const targets = await (
    await fetch(`http://127.0.0.1:${DBG}/json/list`, { cache: "no-store" })
  ).json();
  const page = targets.find((t) => t.type === "page" && String(t.url).includes(`127.0.0.1:${PORT}`)) ||
    targets.find((t) => t.type === "page");
  if (!page) throw new Error("找不到渲染页 target");
  cdp = new CDP(page.webSocketDebuggerUrl);
  await cdp.ready;
  ok("渲染页已挂 CDP");

  await waitFor(
    () => cdp.evaluate("document.querySelectorAll('#platform-pets .pet-slot').length > 0"),
    20000,
    "小宠槽位渲染",
  );
  // 设计口径（renderPlatformPets）：只有「在动」的平台占位，空闲/离线/未知不占——
  // 即"空闲为空"。所以干净根下正确行为是零占位 + 零亮起，而不是四只灰宠常驻。
  await sleep(2500);
  const slotInfo = await cdp.evaluate(`(() => {
    const box = document.querySelector('#platform-pets');
    const slots = [...document.querySelectorAll('#platform-pets .pet-slot')];
    return {
      declared: Number(box.dataset.petCount || 0),
      total: slots.length,
      tones: slots.map(s => s.dataset.tone || null),
      texts: slots.map(s => (s.querySelector('.pet-state') || {}).textContent || ''),
    };
  })()`);
  if (enabled >= 1) ok(`A2 注册表可读（enabled=${enabled}）`);
  else bad("A2 注册表 enabled 数为 0，状态面无从判据", String(enabled));

  if (slotInfo.declared === 0) ok("A2 无证据时零占位（空闲为空）");
  else bad("A2 无证据却占了槽位", `declared=${slotInfo.declared}`);

  const litTones = slotInfo.tones.filter((t) => t && !["calm"].includes(t));
  if (litTones.length === 0) ok("A2 无 hook 证据时无任何槽假亮");
  else bad("A2 无证据却有槽亮起", JSON.stringify(litTones));

  const bodyText = await cdp.evaluate("document.body.innerText");
  if (!String(bodyText).includes("生命服务")) ok("A1 页面无常驻「生命服务」假警");
  else bad("A1 页面出现「生命服务」告警文案", String(bodyText).slice(0, 200));

  // ── A3 真 hook 证据 → 亮起来 ──
  const hook = path.join(ROOT, "scripts", "hooks", "pet_activity_hook.py");
  const r = spawnSync(PY, [hook, "UserPromptSubmit", "qoder"], {
    cwd: ROOT,
    env: { ...process.env, SIQQIS_ACTIVITY_ROOT: DATA_ROOT, PYTHONIOENCODING: "utf-8" },
    encoding: "utf8",
  });
  if (r.status === 0) ok("A3 hook 写入新鲜证据");
  else bad("A3 hook 执行失败", (r.stderr || r.stdout || "").slice(0, 160));

  const working = await waitFor(async () => {
    const s = await getJson(PORT, "/api/pet/status");
    const hit = (s.platforms && s.platforms.platforms || []).find((p) => p.id === "qoder");
    return hit && hit.state === "working" ? hit : null;
  }, 15000, "A3 status 投影出现 qoder working");
  ok(`A3 状态投影已采信 hook 证据（${working.label} / ${working.state} / ${working.evidence && working.evidence.tier}）`);

  const domLit = await waitFor(async () => {
    const v = await cdp.evaluate(`(() => {
      const s = [...document.querySelectorAll('#platform-pets .pet-slot')].find(e => e.dataset.platform === 'qoder');
      if (!s) return null;
      const t = s.querySelector('.pet-state');
      return { tone: s.dataset.tone || null, text: t ? t.textContent : '' };
    })()`);
    return v && v.tone === "live" && v.text === "执行中" ? v : null;
  }, 20000, "A3 页面对应槽亮为 live/执行中");
  ok(`A3 页面槽已亮：tone=${domLit.tone} text=${domLit.text}`);

  // ── A3a 槽里必须真有画面（不是"透明的壳"）──
  // 背景：mountPlatformModel 在模型加载前就设 data-has-img=1 并挂 visibility:hidden 的画布；
  // 若加载后画布空白，槽位在 DOM 里、tone 也对，但**肉眼看不见**——只断言 tone 会漏掉这种假亮。
  const art = await waitFor(
    async () => {
      const v = await cdp.evaluate(`(() => {
        const s = [...document.querySelectorAll('#platform-pets .pet-slot')].find(e => e.dataset.platform === 'qoder');
        if (!s) return { missing: true };
        const cv = s.querySelector('canvas.pet-canvas');
        const img = s.querySelector('img');
        const mark = s.querySelector('.pet-mark');
        return {
          hasImgFlag: s.dataset.hasImg || null,
          model: s.dataset.petModel || null,
          canvas: cv ? { visibility: getComputedStyle(cv).visibility, w: cv.width, h: cv.height } : null,
          img: img ? { complete: img.complete, naturalW: img.naturalWidth } : null,
          mark: mark ? mark.textContent : null,
        };
      })()`);
      const drawn =
        (v.img && v.img.complete && v.img.naturalW > 0) ||
        (v.canvas && v.canvas.visibility !== "hidden" && v.canvas.w > 10) ||
        Boolean(v.mark);
      return drawn ? v : null;
    },
    25000,
    "A3a 槽内出现可见画面",
  );
  ok(`A3a 槽内有画面：model=${art.model} canvas=${JSON.stringify(art.canvas)} img=${JSON.stringify(art.img)} mark=${art.mark}`);

  // ── A3b 错误证据 → 仍要占位（error 也在 ACTIVE 集合里），并亮成 error ──
  {
    const r2 = spawnSync(PY, [hook, "PostToolUseFailure", "qoder"], {
      cwd: ROOT,
      env: { ...process.env, SIQQIS_ACTIVITY_ROOT: DATA_ROOT, PYTHONIOENCODING: "utf-8" },
      encoding: "utf8",
    });
    if (r2.status === 0) ok("A3b hook 写入 error 证据");
    else bad("A3b hook 执行失败", (r2.stderr || "").slice(0, 160));

    const errDom = await waitFor(
      async () => {
        const v = await cdp.evaluate(`(() => {
          const box = document.querySelector('#platform-pets');
          const s = [...box.querySelectorAll('.pet-slot')].find(e => e.dataset.platform === 'qoder');
          if (!s) return null;
          const t = s.querySelector('.pet-state');
          const cs = getComputedStyle(s);
          return {
            tone: s.dataset.tone || null,
            text: t ? t.textContent : '',
            active: s.classList.contains('active'),
            display: cs.display,
            boxDisplay: getComputedStyle(box).display,
            boxCount: box.dataset.petCount || null,
          };
        })()`);
        return v && v.tone === "error" ? v : null;
      },
      20000,
      "A3b 出错态占位",
    );
    ok(`A3b 出错态仍占位：tone=${errDom.tone} text=${errDom.text} display=${errDom.display} box=${errDom.boxDisplay}`);
    if (errDom.display === "none" || errDom.boxDisplay === "none") {
      bad("A3b 出错态槽位被隐藏（应当可见）", JSON.stringify(errDom));
    }
  }

  // ── A4 工坊门控：一级 tab 打开即部署引导（空配置夹具 → blocked 态） ──
  await cdp.evaluate(`(() => {
    const rail = document.querySelector('#left-rail');
    rail.dispatchEvent(new MouseEvent('mouseenter', { bubbles: false }));
    return true;
  })()`);
  const railBtn = await cdp.evaluate(`(() => {
    const b = document.querySelector('#rail-workshop');
    return b ? { exists: true, visible: b.getBoundingClientRect().width > 0, text: b.textContent.trim() } : { exists: false };
  })()`);
  if (railBtn.exists && railBtn.visible && railBtn.text === "AI 工坊") ok("A4 一级 tab「AI 工坊」可见");
  else bad("A4「AI 工坊」一级 tab 不可见", JSON.stringify(railBtn));

  await cdp.evaluate("document.querySelector('#rail-workshop').click()");
  await waitFor(
    () => cdp.evaluate("document.querySelector('#workshop')?.dataset.state === 'blocked'"),
    20000,
    "A4 工坊进入 blocked 态",
  );
  ok("A4 工坊打开即部署引导（blocked）");

  const gate = await cdp.evaluate(`(() => {
    const el = document.querySelector('#workshop');
    const startBtn = document.querySelector('#workshop-start')?.getBoundingClientRect();
    const copy = document.querySelector('#workshop-copy-prompt');
    return {
      state: el.dataset.state,
      title: (document.querySelector('#workshop-gate-title')?.textContent || '').trim(),
      lead: (document.querySelector('#workshop-gate-lead')?.textContent || '').trim(),
      items: [...document.querySelectorAll('#workshop-gate-list li')].map((li) => li.textContent.trim()),
      bodyDisplay: getComputedStyle(document.querySelector('#workshop-body')).display,
      gateDisplay: getComputedStyle(document.querySelector('#workshop-gate')).display,
      copyText: copy ? copy.textContent.trim() : '',
      copyVisible: Boolean(copy && copy.getBoundingClientRect().width > 0),
      startVisible: Boolean(startBtn && startBtn.width > 0 && startBtn.height > 0),
      errorText: (document.querySelector('#workshop-error')?.textContent || '').trim(),
    };
  })()`);
  if (gate.title.includes("需要本地部署对应模型")) ok(`A4 门控标题：${gate.title}`);
  else bad("A4 门控标题不清", JSON.stringify(gate));
  if (gate.lead.includes("点击按钮复制提示词") && gate.lead.includes("粘贴到你的 AI 工具") && gate.lead.includes("才能使用此功能")) {
    ok("A4 门控说明文案完整");
  } else {
    bad("A4 门控说明文案不符", gate.lead);
  }
  if (gate.items.length === 3 && gate.items.some((x) => x.includes("拆层")) && gate.items.some((x) => x.includes("绑骨"))) {
    ok(`A4 阶段清单如实：${gate.items.join(" / ")}`);
  } else {
    bad("A4 阶段清单缺失", JSON.stringify(gate.items));
  }
  if (gate.gateDisplay !== "none" && gate.bodyDisplay === "none" && gate.copyVisible && !gate.startVisible && gate.errorText === "") {
    ok("A4 未就绪只显示引导（无输入/开始按钮、无红字拼盘）");
  } else {
    bad("A4 blocked 态泄漏生成区或红字拼盘", JSON.stringify(gate));
  }
  await cdp.evaluate(`(() => {
    window.__copiedPrompt = "";
    try { Object.defineProperty(navigator, "clipboard", { value: { writeText: async (t) => { window.__copiedPrompt = t; } }, configurable: true }); } catch {}
    document.getElementById("workshop-copy-prompt").click();
    return true;
  })()`);
  await sleep(250);
  const copied = await cdp.evaluate("window.__copiedPrompt || ''");
  if (copied.length > 200 && copied.includes("docs/ai/TOOLCHAIN_CONTRACT.md") && copied.includes("config/workshop.local.json")) {
    ok(`A4 复制指南针提示词成功（${copied.length} 字）`);
  } else {
    bad("A4 复制提示词内容异常", String(copied).slice(0, 120));
  }
}

main()
  .catch((err) => bad("执行异常", err.message))
  .finally(() => {
    if (fail !== 0) {
      const tail = logs.join("").split("\n").slice(-25).join("\n");
      if (tail.trim()) console.log(`\n--- electron 日志尾部 ---\n${tail}`);
    }
    stopAll();
    console.log(fail === 0 ? "\n[clean-boot] 全部通过" : `\n[clean-boot] ${fail} 项失败`);
    process.exit(fail === 0 ? 0 : 1);
  });
