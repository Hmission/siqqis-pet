/**
 * 桌宠 UI 布局断言（P1–P5 回归探针）
 *
 * 用 Electron + CDP 起真实页面，逐条量：
 *   A1 左上状态胶囊按内容伸缩（「等待确认」不被切）
 *   A2 皮肤卡宽度 ≤ 204，右侧不再空 1/3
 *   A3 二级卡片外点收起
 *   A4 只显示「在动」的平台（空闲不占位），状态胶囊是 .ui-chip
 *   A5 小宠气泡按 --art-rise 上移，不压画布
 *   A6 通知栈最多 3 条 + 「还有 N 条」
 *   A9 音效总线 8 槽可用
 *
 * 用法： node test/ui_layout.check.mjs
 */
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { spawn, spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import WebSocket from "ws";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const DEBUG_PORT = Number(process.env.UI_CHECK_DEBUG_PORT || 9333);
const KEEP = process.env.UI_CHECK_KEEP === "1";
const WORK = fs.mkdtempSync(path.join(os.tmpdir(), "siqqis-ui-check-"));
// 工坊能力夹具：独立本机配置（就绪态）→ 测试 ready UI；稍后改空文件测 blocked UI
const WORKSHOP_LOCAL_CFG = path.join(WORK, "workshop.local.json");
const WS_SEE_DIR = path.join(WORK, "ws-see");
fs.mkdirSync(WS_SEE_DIR, { recursive: true });
const WS_SEE_PY = path.join(WS_SEE_DIR, "python.exe");
const WS_PSD = path.join(WORK, "PSD2Live.exe");
fs.writeFileSync(WS_SEE_PY, "");
fs.writeFileSync(WS_PSD, "");
const READY_WORKSHOP_CFG = JSON.stringify({
  schema: "siqqis.workshop.v1",
  image_provider: "local_monitor",
  providers: { local_monitor: { monitor_base: "http://127.0.0.1:3400", repo_id: "pet" } },
  toolchain: {
    see_through_dir: WS_SEE_DIR,
    see_through_python: WS_SEE_PY,
    psd2live_exe: WS_PSD,
    model_cache_dir: WS_SEE_DIR,
  },
}, null, 2);
const EMPTY_WORKSHOP_CFG = JSON.stringify({ schema: "siqqis.workshop.v1", image_provider: null, providers: {}, toolchain: {} });
fs.writeFileSync(WORKSHOP_LOCAL_CFG, READY_WORKSHOP_CFG);

let failed = 0;
const ok = (msg) => console.log(`[ui] PASS ${msg}`);
const fail = (msg) => {
  failed += 1;
  console.log(`[ui] FAIL ${msg}`);
};
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function electronExe() {
  if (process.platform === "win32") {
    return path.join(ROOT, "node_modules", "electron", "dist", "electron.exe");
  }
  return path.join(ROOT, "node_modules", ".bin", "electron");
}

function httpJson(url) {
  return new Promise((resolve) => {
    const req = http.get(url, (res) => {
      let body = "";
      res.on("data", (chunk) => (body += chunk));
      res.on("end", () => {
        try {
          resolve(JSON.parse(body));
        } catch {
          resolve(null);
        }
      });
    });
    req.on("error", () => resolve(null));
    req.setTimeout(2000, () => {
      req.destroy();
      resolve(null);
    });
  });
}

async function waitForPage(timeoutMs = 40000) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    const list = await httpJson(`http://127.0.0.1:${DEBUG_PORT}/json/list`);
    if (Array.isArray(list)) {
      const page = list.find((one) => one && one.type === "page" && one.webSocketDebuggerUrl);
      if (page) return page;
    }
    await sleep(250);
  }
  return null;
}

class Cdp {
  constructor(ws) {
    this.ws = ws;
    this.id = 0;
    this.pending = new Map();
    ws.on("message", (raw) => {
      let msg = null;
      try {
        msg = JSON.parse(raw.toString());
      } catch {
        return;
      }
      if (msg && msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(msg.error.message || "cdp error"));
        else resolve(msg.result);
      }
    });
  }
  static async connect(url) {
    const ws = new WebSocket(url, { perMessageDeflate: false });
    await new Promise((resolve, reject) => {
      ws.once("open", resolve);
      ws.once("error", reject);
    });
    return new Cdp(ws);
  }
  send(method, params = {}) {
    const id = ++this.id;
    this.ws.send(JSON.stringify({ id, method, params }));
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          reject(new Error(`cdp timeout: ${method}`));
        }
      }, 15000);
    });
  }
  async evaluate(expression) {
    const result = await this.send("Runtime.evaluate", {
      expression,
      awaitPromise: true,
      returnByValue: true,
      userGesture: true,
    });
    if (result && result.exceptionDetails) {
      const text =
        (result.exceptionDetails.exception && result.exceptionDetails.exception.description) ||
        result.exceptionDetails.text ||
        "evaluate failed";
      throw new Error(text);
    }
    return result && result.result ? result.result.value : undefined;
  }
  close() {
    try {
      this.ws.close();
    } catch {}
  }
}

function assert(condition, passMsg, failMsg) {
  if (condition) ok(passMsg);
  else fail(failMsg);
}

async function shot(cdp, name) {
  if (process.env.UI_CHECK_SHOT !== "1") return;
  const data = await cdp.send("Page.captureScreenshot", { format: "png", captureBeyondViewport: false });
  const out = path.join(ROOT, "tmp", name);
  fs.mkdirSync(path.dirname(out), { recursive: true });
  fs.writeFileSync(out, Buffer.from(data.data, "base64"));
  ok(`截图 ${name}`);
}

async function main() {
  // 宿主的 shell 可能带着 ELECTRON_RUN_AS_NODE=1（那会把 electron 当 node 跑，app 就是 undefined）
  const childEnv = { ...process.env };
  delete childEnv.ELECTRON_RUN_AS_NODE;
  delete childEnv.ELECTRON_NO_ATTACH_CONSOLE;
  const child = spawn(
    electronExe(),
    // 隔离 userData：避免宿主机默认 Electron userData 的 localStorage（如「隐宠」开关）污染断言
    [".", `--remote-debugging-port=${DEBUG_PORT}`, "--disable-gpu", `--user-data-dir=${path.join(WORK, "userdata")}`],
    {
      cwd: ROOT,
      env: {
        ...childEnv,
        SIQQIS_PET_PORT: "",
        SIQQIS_CORE_AUTOSTART: "off",
        PET_LAB: "0",
        PET_DEV: "0",
        PET_SOCIAL_DIR: path.join(WORK, "social"),
        PET_WORKSHOP_LOCAL_CONFIG: WORKSHOP_LOCAL_CFG,
        ELECTRON_DISABLE_SECURITY_WARNINGS: "1",
      },
      stdio: ["ignore", "pipe", "pipe"],
      windowsHide: false,
    },
  );
  const logs = [];
  child.stdout.on("data", (d) => logs.push(d.toString()));
  child.stderr.on("data", (d) => logs.push(d.toString()));

  let cdp = null;
  try {
    const page = await waitForPage();
    if (!page) throw new Error("页面没起来（CDP 没找到 page target）");
    cdp = await Cdp.connect(page.webSocketDebuggerUrl);
    await cdp.send("Runtime.enable");

    // 等页面把 UI 挂好
    const ready = await (async () => {
      for (let i = 0; i < 80; i++) {
        const value = await cdp
          .evaluate("(() => ({ rs: document.readyState, ui: Boolean(window.__siqqisPetUI) }))()")
          .catch(() => null);
        if (value && value.rs === "complete" && value.ui) return true;
        await sleep(250);
      }
      return false;
    })();
    if (!ready) throw new Error("UI 没在 20s 内就绪（window.__siqqisPetUI 缺失）");
    ok("页面就绪，__siqqisPetUI 可用");

    // ---- A1 状态胶囊自适应 ----
    const rail = await cdp.evaluate(`(() => {
      const rail = document.getElementById('left-rail');
      const text = document.getElementById('status-text');
      const badge = rail.querySelector('.rail-badge');
      const cases = ['静息', '执行中', '巡检中', '等待确认', '异常'];
      const before = text.textContent;
      const out = [];
      for (const label of cases) {
        text.textContent = label;
        void rail.offsetWidth;
        const r = rail.getBoundingClientRect();
        const b = badge.getBoundingClientRect();
        out.push({ label, railW: Math.round(r.width), badgeRight: Math.round(b.right), railRight: Math.round(r.right), badgeW: Math.round(b.width), clipped: b.right > r.right - 1 });
      }
      text.textContent = before;
      rail.classList.add('expanded');
      void rail.offsetWidth;
      const er = rail.getBoundingClientRect();
      text.textContent = '等待确认';
      void rail.offsetWidth;
      const eb = badge.getBoundingClientRect();
      const expandedClipped = eb.right > er.right - 1;
      text.textContent = before;
      rail.classList.remove('expanded');
      return { cases: out, expandedClipped };
    })()`);
    const badRail = rail.cases.filter((one) => one.clipped);
    assert(badRail.length === 0, "A1 五种状态文案下胶囊都不被切", `A1 有 ${badRail.length} 种状态被切：${JSON.stringify(badRail)}`);
    assert(rail.cases.every((one) => one.railW <= 210), "A1 胶囊宽度不超上限", `A1 胶囊宽度超上限：${JSON.stringify(rail.cases)}`);
    // 下限不再写死：旧值 74 是按「状态点+文案+脑芯片」三件量出来的，芯片下线后胶囊只裹两件。
    // 改量「胶囊紧贴内容」——差值恒定即说明宽度真随文案伸缩，没有余白也没有塌陷。
    assert(new Set(rail.cases.map((one) => one.railW - one.badgeW)).size === 1, "A1 胶囊紧贴内容、宽度随文案伸缩", `A1 胶囊与内容不贴合：${JSON.stringify(rail.cases)}`);
    assert(!rail.expandedClipped, "A1 展开态也不切文案", "A1 展开态仍被切");

    // ---- A2 皮肤卡宽度 ----
    await cdp.evaluate("document.getElementById('rail-skin').click(); true");
    let gallery = null;
    for (let attempt = 0; attempt < 16 && !gallery; attempt++) {
      await sleep(250);
      gallery = await cdp.evaluate(`(() => {
        const g = document.getElementById('gallery');
        if (!g || getComputedStyle(g).display === 'none') return null;
        const box = g.getBoundingClientRect();
        const rows = [...g.querySelectorAll('.skin-form-row')].map((el) => el.getBoundingClientRect());
        const widestRight = rows.length ? Math.max(...rows.map((r) => r.right)) : box.right;
        return { width: Math.round(box.width), right: Math.round(box.right), widestRight: Math.round(widestRight), height: Math.round(box.height), vh: window.innerHeight, maxH: getComputedStyle(g).maxHeight };
      })()`);
      if (!gallery && attempt === 7) {
        // 卡片可能被上一次外点收掉了 / 首次点击丢了，再点一次
        await cdp.evaluate("document.getElementById('rail-skin').click(); true");
      }
    }
    if (!gallery) fail("A2 皮肤卡没打开（rail-skin 点击无效）");
    else {
      assert(gallery.width <= 206, `A2 皮肤卡收窄到 ${gallery.width}px（≤204）`, `A2 皮肤卡仍宽 ${gallery.width}px`);
      assert(gallery.widestRight <= gallery.right - 6, "A2 行内容贴边、右侧不再空 1/3", `A2 行内容右沿 ${gallery.widestRight} 越过 ${gallery.right - 6}`);
      assert(gallery.height <= gallery.vh * 0.93 + 2, `A2 皮肤卡高度 ${gallery.height}px（已放大，≤${Math.round(gallery.vh * 0.93)}）`, `A2 皮肤卡高度 ${gallery.height}px 越窗（max-height=${gallery.maxH}）`);
    }
    await shot(cdp, "ui-01-skin-card.png");

    // ---- A2b 一级 tab 拆分（形象/主题/声音）+ 形象排序 + 选项卡加倍 ----
    const tabInfo = await cdp.evaluate(`(() => {
      const buttons = [...document.querySelectorAll('#left-rail .rail-btn')].map((b) => ({ id: b.id, text: b.textContent.trim(), active: b.classList.contains('active') }));
      const rows = [...document.querySelectorAll('#gallery .skin-form-row')];
      const names = rows.map((r) => r.querySelector('.skin-form-name')?.textContent.trim() || '');
      const heights = rows.map((r) => r.getBoundingClientRect().height);
      return {
        buttons,
        names,
        minH: heights.length ? Math.min(...heights) : 0,
        count: rows.length,
        activeTab: document.getElementById('gallery').dataset.tab || '',
        sections: [...document.querySelectorAll('#gallery .skin-sec .skin-sec-title')].map((el) => el.textContent.trim()),
        skinSlots: document.querySelectorAll('#gallery .skin-slot').length,
        skinActions: document.querySelectorAll('#gallery .skin-action').length,
        pair: [...document.querySelectorAll('#left-rail .rail-pair .rail-btn')].map((b) => ({ id: b.id, text: b.textContent.trim() })),
      };
    })()`);
    const btnMap = Object.fromEntries(tabInfo.buttons.map((b) => [b.id, b.text]));
    assert(
      btnMap["rail-skin"] === "形象" && btnMap["rail-workshop"] === "工坊" && btnMap["rail-theme"] === "主题" && btnMap["rail-sound"] === "声音" && btnMap["rail-lock"] === "锁定" && btnMap["rail-pets"] === "隐宠",
      "A2b 左侧栏形象组：形象/工坊/主题/声音，底部锁定/隐宠双按钮条",
      JSON.stringify(tabInfo.buttons),
    );
    assert(
      !btnMap["rail-model"] && !btnMap["rail-memory"] && !btnMap["rail-kg"] && btnMap["rail-knowledge"] === "知识" && btnMap["rail-chat"] === "对话",
      "A2b 左侧栏合并：无独立模型/记忆/图谱入口，保留对话与知识",
      JSON.stringify(tabInfo.buttons),
    );
    const railOrder = tabInfo.buttons.map((b) => b.id);
    const wantOrder = ["rail-todos", "rail-inbox", "rail-chat", "rail-homeguard", "rail-growth", "rail-projects", "rail-knowledge", "rail-skin", "rail-workshop", "rail-theme", "rail-sound", "rail-lock", "rail-pets"];
    assert(
      JSON.stringify(railOrder) === JSON.stringify(wantOrder),
      "A2b 左侧栏分组排序：日常/守护/资产/外观（形象与工坊相邻）/底部固定",
      JSON.stringify(railOrder),
    );
    assert(
      tabInfo.pair.length === 2 && tabInfo.pair[0].id === "rail-lock" && tabInfo.pair[0].text === "锁定" && tabInfo.pair[1].id === "rail-pets" && tabInfo.pair[1].text === "隐宠",
      "A2b 底部双按钮条为 锁定 + 隐宠",
      JSON.stringify(tabInfo.pair),
    );
    assert(
      tabInfo.activeTab === "forms" && tabInfo.count === 19,
      `A2b 形象 tab 列出全部 ${tabInfo.count} 个形象`,
      JSON.stringify({ activeTab: tabInfo.activeTab, count: tabInfo.count }),
    );
    assert(
      tabInfo.minH >= 36 && tabInfo.minH <= 46,
      `A2b 形象选项卡高度减半（最小 ${Math.round(tabInfo.minH)}px，约 40px）`,
      `A2b 选项卡高度不符（期望约 40px）：${tabInfo.minH}`,
    );
    assert(
      JSON.stringify(tabInfo.sections) === JSON.stringify(["形象"]) && tabInfo.skinSlots === 0 && tabInfo.skinActions === 0,
      "A2b 形象面板只剩形象列表（无配饰区、无开工坊入口）",
      JSON.stringify({ sections: tabInfo.sections, skinSlots: tabInfo.skinSlots, skinActions: tabInfo.skinActions }),
    );
    const allNames = tabInfo.names;
    const isDs = (n) => /^deepfash/i.test(n);
    const isCn = (n) => /^(kimi|qoder|qwen|zcode)/i.test(n);
    const dsNames = allNames.filter(isDs);
    const cnNames = allNames.filter((n) => !isDs(n) && isCn(n));
    const foreignNames = allNames.filter((n) => !isDs(n) && !isCn(n));
    const expectedOrder = [...dsNames, ...cnNames, ...foreignNames];
    assert(
      JSON.stringify(allNames) === JSON.stringify(expectedOrder),
      "A2b 形象排序：DS → 国产 → 国外 分组连续",
      JSON.stringify(allNames),
    );
    const sortedWithin = (arr) =>
      JSON.stringify(arr) === JSON.stringify([...arr].sort((a, b) => a.localeCompare(b, "en", { sensitivity: "base", numeric: true })));
    assert(
      sortedWithin(dsNames) && sortedWithin(cnNames) && sortedWithin(foreignNames),
      "A2b 各组内按字母顺序排序",
      JSON.stringify({ dsNames, cnNames, foreignNames }),
    );
    await cdp.evaluate("document.getElementById('rail-theme').click(); true");
    await sleep(300);
    const themeTab = await cdp.evaluate(`(() => ({
      tab: document.getElementById('gallery').dataset.tab || '',
      themes: document.querySelectorAll('#gallery .skin-theme').length,
      forms: document.querySelectorAll('#gallery .skin-form-row').length,
      activeTheme: document.getElementById('rail-theme').classList.contains('active'),
      activeSkin: document.getElementById('rail-skin').classList.contains('active'),
    }))()`);
    assert(
      themeTab.tab === "theme" && themeTab.themes === 4 && themeTab.forms === 0 && themeTab.activeTheme && !themeTab.activeSkin,
      "A2b 主题一级 tab 只渲染主题面板",
      JSON.stringify(themeTab),
    );
    await cdp.evaluate("document.getElementById('rail-sound').click(); true");
    await sleep(250);
    const soundTab = await cdp.evaluate(`(() => ({
      tab: document.getElementById('gallery').dataset.tab || '',
      slots: document.querySelectorAll('#gallery .skin-slot').length,
      themes: document.querySelectorAll('#gallery .skin-theme').length,
      activeSound: document.getElementById('rail-sound').classList.contains('active'),
      range: !!document.querySelector('#gallery .skin-sound-range'),
      trial: document.querySelectorAll('#gallery .skin-sound-trial').length,
      vol: (document.querySelector('#gallery .skin-sound-range') || {}).value || '',
    }))()`);
    assert(
      soundTab.tab === "sound" && soundTab.slots === 2 && soundTab.themes === 0 && soundTab.activeSound && soundTab.range && soundTab.trial === 1 && Number(soundTab.vol) > 0,
      "A2b 声音一级 tab 只渲染声音面板（含音量滑杆/试听，默认音量 > 0）",
      JSON.stringify(soundTab),
    );
    await cdp.evaluate("document.getElementById('rail-skin').click(); true");
    await sleep(450);
    const backTab = await cdp.evaluate(`(() => ({
      tab: document.getElementById('gallery').dataset.tab || '',
      forms: document.querySelectorAll('#gallery .skin-form-row').length,
      activeSkin: document.getElementById('rail-skin').classList.contains('active'),
    }))()`);
    assert(
      backTab.tab === "forms" && backTab.forms === 19 && backTab.activeSkin,
      "A2b 切回形象一级 tab 恢复形象列表",
      JSON.stringify(backTab),
    );

    // ---- A2c AI 工坊：ready 态（380 / 两 tab / 四边描边 / 无皮肤装饰）与 blocked 门控 ----
    await cdp.evaluate("document.getElementById('rail-workshop').click(); true");
    let wsReady = null;
    for (let i = 0; i < 25 && !wsReady; i++) {
      await sleep(200);
      wsReady = await cdp.evaluate(`(() => {
        const el = document.getElementById('workshop');
        if (!el || !el.classList.contains('open')) return null;
        if (el.dataset.state !== 'ready') return null;
        const card = el.querySelector('.workshop-card');
        const tabs = [...el.querySelectorAll('.workshop-tab')].map((t) => ({
          mode: t.dataset.mode,
          text: t.textContent.trim(),
          active: t.classList.contains('active'),
          hidden: t.hidden,
          borderTop: getComputedStyle(t).borderTopWidth,
          borderBottom: getComputedStyle(t).borderBottomWidth,
          borderLeft: getComputedStyle(t).borderLeftWidth,
          borderRight: getComputedStyle(t).borderRightWidth,
          shadow: getComputedStyle(t).boxShadow,
        }));
        const start = document.getElementById('workshop-start').getBoundingClientRect();
        return {
          state: el.dataset.state,
          width: Math.round(card.getBoundingClientRect().width),
          tabs,
          bodyDisplay: getComputedStyle(document.getElementById('workshop-body')).display,
          gateDisplay: getComputedStyle(document.getElementById('workshop-gate')).display,
          startVisible: start.width > 0 && start.height > 0,
          railActive: document.getElementById('rail-workshop').classList.contains('active'),
        };
      })()`);
    }
    if (!wsReady) fail("A2c 工坊 ready 态未就绪（rail-workshop 打开/能力探测失败）");
    else {
      assert(wsReady.width <= 382, `A2c 工坊卡片收窄到 ${wsReady.width}px（≤380）`, `A2c 宽度仍 ${wsReady.width}px`);
      assert(wsReady.railActive, "A2c AI 工坊一级 tab 打开态高亮", "A2c rail-workshop 未高亮");
      const tabs = wsReady.tabs;
      assert(
        tabs.length === 2 && tabs[0].mode === "prompt" && tabs[0].text === "文字生成"
        && tabs[1].mode === "image" && tabs[1].text === "上传图片",
        "A2c 工坊只剩 文字生成/上传图片 两个 tab（皮肤装饰已删）",
        JSON.stringify(tabs),
      );
      assert(wsReady.bodyDisplay !== "none" && wsReady.startVisible && wsReady.gateDisplay === "none",
        "A2c ready 态显示生成区/开始按钮并隐藏 gate", JSON.stringify(wsReady));
      const activeTab = tabs.find((x) => x.active) || {};
      assert(
        parseFloat(activeTab.borderTop) > 0 && parseFloat(activeTab.borderBottom) > 0
          && parseFloat(activeTab.borderLeft) > 0 && parseFloat(activeTab.borderRight) > 0
          && !String(activeTab.shadow || "").includes("inset"),
        "A2c 选中 tab 四边描边、无底部 inset 下划线",
        JSON.stringify(activeTab),
      );
    }
    // blocked 态：把本机配置换成出厂空配置 → 重新检测
    fs.writeFileSync(WORKSHOP_LOCAL_CFG, EMPTY_WORKSHOP_CFG);
    await cdp.evaluate("document.getElementById('workshop-recheck').click(); true");
    let wsBlocked = null;
    for (let i = 0; i < 25 && !wsBlocked; i++) {
      await sleep(200);
      wsBlocked = await cdp.evaluate(`(() => {
        const el = document.getElementById('workshop');
        if (!el || el.dataset.state !== 'blocked') return null;
        const copy = document.getElementById('workshop-copy-prompt');
        const start = document.getElementById('workshop-start').getBoundingClientRect();
        return {
          title: (document.getElementById('workshop-gate-title').textContent || '').trim(),
          lead: (document.getElementById('workshop-gate-lead').textContent || '').trim(),
          items: [...document.querySelectorAll('#workshop-gate-list li')].map((li) => li.textContent.trim()),
          bodyDisplay: getComputedStyle(document.getElementById('workshop-body')).display,
          copyVisible: copy.getBoundingClientRect().width > 0,
          copyText: copy.textContent.trim(),
          startVisible: start.width > 0 && start.height > 0,
        };
      })()`);
    }
    if (!wsBlocked) fail("A2c 工坊 blocked 态未出现（空配置重检失败）");
    else {
      assert(wsBlocked.title.includes("需要本地部署对应模型"), "A2c blocked 标题说明需部署本地模型", wsBlocked.title);
      assert(
        wsBlocked.lead.includes("点击按钮复制提示词") && wsBlocked.lead.includes("粘贴到你的 AI 工具") && wsBlocked.lead.includes("才能使用此功能"),
        "A2c blocked 说明文案完整（复制提示词→AI 工具→安装后可用）",
        wsBlocked.lead,
      );
      assert(wsBlocked.items.length === 3 && wsBlocked.items.some((x) => x.includes("拆层")) && wsBlocked.items.some((x) => x.includes("绑骨")),
        `A2c blocked 阶段清单 3 项（${wsBlocked.items.join(" / ")}）`, JSON.stringify(wsBlocked.items));
      assert(wsBlocked.bodyDisplay === "none" && !wsBlocked.startVisible && wsBlocked.copyVisible && wsBlocked.copyText === "复制部署提示词",
        "A2c blocked 隐藏生成区、只给复制部署提示词", JSON.stringify(wsBlocked));
      await cdp.evaluate(`(() => {
        window.__copiedPrompt = "";
        try { Object.defineProperty(navigator, "clipboard", { value: { writeText: async (t) => { window.__copiedPrompt = t; } }, configurable: true }); } catch {}
        document.getElementById("workshop-copy-prompt").click();
        return true;
      })()`);
      await sleep(200);
      const copied = await cdp.evaluate("window.__copiedPrompt || ''");
      assert(
        copied.length > 200 && copied.includes("docs/ai/TOOLCHAIN_CONTRACT.md") && copied.includes("config/workshop.local.json") && copied.includes("config/workshop.json"),
        `A2c 复制的是指南针提示词（${copied.length} 字，指向仓内文档）`,
        `A2c 复制内容异常：${String(copied).slice(0, 120)}`,
      );
      const copyBtnText = await cdp.evaluate("document.getElementById('workshop-copy-prompt').textContent.trim()");
      assert(copyBtnText.includes("已复制"), `A2c 复制后按钮反馈「${copyBtnText}」`, `A2c 复制反馈缺失：${copyBtnText}`);
    }
    // 恢复 ready 配置并关闭工坊
    fs.writeFileSync(WORKSHOP_LOCAL_CFG, READY_WORKSHOP_CFG);
    await cdp.evaluate("document.getElementById('workshop-close').click(); true");
    await sleep(200);

    // ---- A3 外点收起（用真实鼠标事件；落点动态找一块"真空地"，别固定坐标——
    //      小宠会在左下角出现，固定点会点到 .pet-slot 上（那是 KEEP 名单，本来就不该收卡片）----
    const blank = await cdp.evaluate(`(() => {
      const KEEP = '#left-rail,#bubble,#workshop,#drag,.pet-slot,#pet-tip,#gallery,#life-panel,#pet-card';
      for (let y = 40; y < window.innerHeight - 20; y += 24) {
        for (let x = 12; x < window.innerWidth - 12; x += 24) {
          const el = document.elementFromPoint(x, y);
          if (!el) continue;
          if (el.closest(KEEP)) continue;
          if (el.id === 'model' || el === document.body || el === document.documentElement) return { x, y, id: el.id || el.tagName };
        }
      }
      return null;
    })()`);
    if (!blank) fail("A3 找不到可点击的空白区（全被面板/小宠盖住了）");
    else {
      await cdp.send("Input.dispatchMouseEvent", { type: "mousePressed", x: blank.x, y: blank.y, button: "left", clickCount: 1, pointerType: "mouse" });
      await cdp.send("Input.dispatchMouseEvent", { type: "mouseReleased", x: blank.x, y: blank.y, button: "left", clickCount: 1, pointerType: "mouse" });
    }
    await sleep(320);
    const galleryClosed = await cdp.evaluate("(() => { const g = document.getElementById('gallery'); return !g || getComputedStyle(g).display === 'none'; })()");
    assert(galleryClosed, "A3 点空白处皮肤卡自动收起", `A3 点空白处皮肤卡仍开着（落点=${blank ? blank.id + "@" + blank.x + "," + blank.y : "none"}）`);

    // ---- A4 只显示「在动」的平台（空闲/离線不占位）----
    // 设计口径：docs/superpowers/specs/2026-12-09-platform-pets.md §6「非活动平台不占位」；
    // 2026-12-13 大王重申「有几个在运行就显示几个」。此前把「只有进程」的平台灰显占位
    // （断言写死 4 只），属实现漂移，已随实现同步纠正。
    const pets = await cdp.evaluate(`(() => {
      const hook = window.__siqqisPetUI;
      if (!hook || !hook.renderPlatforms) return null;
      hook.renderPlatforms({ platforms: [
        { id: 'qoder', label: 'Qoder', state: 'working', evidence: { tier: 'T1_log' }, last_event: 'UserPromptSubmit' },
        { id: 'workbuddy', label: 'WorkBuddy', state: 'waiting', evidence: { tier: 'T0_hook' }, last_event: 'PermissionRequest' },
        { id: 'deepseek', label: 'DeepSeek', state: 'idle', evidence: { tier: 'T2_process' } },
        { id: 'doubao', label: '豆包', state: 'idle', evidence: { tier: 'T2_process' } }
      ] });
      const slots = [...document.querySelectorAll('#platform-pets .pet-slot.active')];
      const all = [...document.querySelectorAll('#platform-pets .pet-slot')];
      return {
        count: slots.length,
        ids: slots.map((s) => s.dataset.platform),
        petCount: document.getElementById('platform-pets').dataset.petCount,
        idleActive: all.filter((s) => ['deepseek', 'doubao'].includes(s.dataset.platform) && s.classList.contains('active')).length,
        chips: slots.filter((s) => s.querySelector('.pet-state.ui-chip')).length,
        tones: slots.map((s) => s.dataset.tone)
      };
    })()`);
    if (!pets) fail("A4 注入钩子不可用（renderPlatforms 缺失）");
    else {
      assert(pets.count === 2, `A4 只有两只在动的小宠占位（${pets.count}）`, `A4 占位数异常：${JSON.stringify(pets)}`);
      assert(pets.chips === 2, "A4 状态胶囊全部走 .ui-chip", `A4 只有 ${pets.chips}/2 用了 .ui-chip`);
      assert(pets.idleActive === 0, "A4 空闲平台不占位", `A4 空闲平台仍占位：${pets.idleActive}`);
      assert(
        pets.tones.includes('live') && pets.tones.includes('weak'),
        "A4 working→live / waiting→weak 色调",
        `A4 色调异常：${JSON.stringify(pets.tones)}`,
      );
    }
    // A4b 全部空闲/离线 → 小宠行清空（设计：底部要保持干净）
    const petsCleared = await cdp.evaluate(`(() => {
      const hook = window.__siqqisPetUI;
      hook.renderPlatforms({ platforms: [
        { id: 'qoder', label: 'Qoder', state: 'idle', evidence: { tier: 'T2_process' } },
        { id: 'deepseek', label: 'DeepSeek', state: 'offline', evidence: { tier: 'T2_process' } }
      ] });
      const el = document.getElementById('platform-pets');
      return { active: el.querySelectorAll('.pet-slot.active').length, hasPets: el.classList.contains('has-pets') };
    })()`);
    assert(
      petsCleared.active === 0 && !petsCleared.hasPets,
      "A4b 全部空闲时小宠行清空",
      `A4b 未清空：${JSON.stringify(petsCleared)}`,
    );

    // ---- A5 气泡上移（--art-rise） ----
    // 自带夹具且每轮重贴：页面每 5s 会用真实状态重渲染，夹具不重贴会被冲掉；
    // 形象是异步挂载的，要等 --art-rise 真正量出来（0px/空 都算没量到）。
    const rise = await cdp.evaluate(`(async () => {
      const hook = window.__siqqisPetUI;
      const fixture = { platforms: [
        { id: 'qoder', label: 'Qoder', state: 'working', evidence: { tier: 'T1_log' }, last_event: 'UserPromptSubmit' },
        { id: 'deepseek', label: 'DeepSeek', state: 'waiting', evidence: { tier: 'T0_hook' } }
      ] };
      const deadline = Date.now() + 10000;
      let slots = [], rises = [], bubbles = 0;
      while (Date.now() < deadline) {
        hook.renderPlatforms(fixture);
        await new Promise((r) => setTimeout(r, 250));
        slots = [...document.querySelectorAll('#platform-pets .pet-slot.active')];
        rises = slots.map((s) => getComputedStyle(s).getPropertyValue('--art-rise').trim());
        bubbles = document.querySelectorAll('#platform-pets .pet-bubble').length;
        if (slots.length && rises.every((v) => v !== '')) break;
      }
      const pp = document.getElementById('platform-pets');
      return { count: slots.length, rises, bubbles, platBottom: parseFloat(getComputedStyle(pp).bottom) || 0 };
    })()`);
    assert(
      rise.count > 0 && rise.rises.every((v) => v !== ""),
      `A5 每只小宠都算出画布溢出量（${JSON.stringify(rise.rises)}）`,
      `A5 --art-rise 缺失或没有活跃小宠：${JSON.stringify(rise)}`,
    );
    assert(rise.bubbles === 0, "A5 小宠头顶气泡默认下线（不与大宠重复提示）", `A5 仍有 ${rise.bubbles} 个头顶气泡`);
    assert(
      Math.abs(rise.platBottom - 84) <= 1,
      `A5 小宠行底距 ${rise.platBottom}px（与大宠底部基线对齐，契约值 84px）`,
      `A5 小宠行底距异常：${rise.platBottom}px（期望 84px）`,
    );

    // A5b：开了开关之后，气泡必须落在画布顶上，而不是压在画布脸上
    const bubbleGeom = await cdp.evaluate(`(async () => {
      localStorage.setItem('siqqis_pet_slot_bubble', '1');
      const hook = window.__siqqisPetUI;
      const fixture = { platforms: [
        { id: 'qoder', label: 'Qoder', state: 'working', evidence: { tier: 'T1_log' }, last_event: 'UserPromptSubmit' },
        { id: 'workbuddy', label: 'WorkBuddy', state: 'waiting', evidence: { tier: 'T0_hook' }, last_event: 'PermissionRequest' }
      ] };
      // 形象挂载是异步的（moc3 加载），预热点火后要给它时间；每轮重贴夹具防 5s 真实轮询冲掉。
      // 但「气泡必须在画布上方」这条判据不放松。
      const deadline = Date.now() + 10000;
      let slots = [];
      let geom = [];
      const readGeom = () => slots.map((slot) => {
        const bubble = slot.querySelector('.pet-bubble');
        const art = slot.querySelector('canvas.pet-canvas') || slot.querySelector('img');
        if (!bubble || !art) return null;
        // 判的是「气泡显示时」的位置：隐藏态 CSS 带 translateY(4px) 滑入偏移，不先显示会量出偏低 4px
        bubble.classList.add('show');
        const b = bubble.getBoundingClientRect();
        const a = art.getBoundingClientRect();
        return { id: slot.dataset.platform, bubbleBottom: Math.round(b.bottom), artTop: Math.round(a.top), gap: Math.round(a.top - b.bottom) };
      }).filter(Boolean);
      while (Date.now() < deadline) {
        hook.renderPlatforms(fixture);
        await new Promise((r) => setTimeout(r, 250));
        slots = [...document.querySelectorAll('#platform-pets .pet-slot.active')];
        geom = readGeom();
        if (geom.length) break;
      }
      if (geom.length) {
        // measureSlotArtRise 在挂载后还会于 +120ms/+400ms 复量；等它 settle 再读，避免读到初值
        await new Promise((r) => setTimeout(r, 700));
        slots = [...document.querySelectorAll('#platform-pets .pet-slot.active')];
        geom = readGeom();
      }
      const diag = slots.map((slot) => ({
        id: slot.dataset.platform,
        tone: slot.dataset.tone,
        bubble: Boolean(slot.querySelector('.pet-bubble')),
        art: slot.querySelector('canvas.pet-canvas') ? 'canvas' : slot.querySelector('img') ? 'img' : slot.querySelector('.pet-mark') ? 'mark' : '-',
        kids: [...slot.children].map((c) => c.tagName + '.' + String(c.className || '').slice(0, 24)),
        hasModel: Boolean(slot.dataset.petModel),
        hasImg: Boolean(slot.dataset.hasImg),
      }));
      return { geom, diag, flag: localStorage.getItem('siqqis_pet_slot_bubble') };
    })()`);
    if (!bubbleGeom.geom.length) fail(`A5b 开关打开后没有生成头顶气泡：${JSON.stringify(bubbleGeom)}`);
    else {
      const bad = bubbleGeom.geom.filter((one) => one.gap < 0);
      assert(
        bad.length === 0,
        `A5b 头顶气泡在画布上方（间隙 ${bubbleGeom.geom.map((o) => o.gap).join("/")}px）`,
        `A5b 气泡压住画布：${JSON.stringify(bad)}`,
      );
    }
    // 复原默认（下线）
    await cdp.evaluate("(() => { localStorage.removeItem('siqqis_pet_slot_bubble'); window.__siqqisPetUI.renderPlatforms({ platforms: [] }); return true; })()");

    // ---- A5c 隐宠双按钮条 + 隐藏后消息转投大宠通知栈 ----
    const petsToggle = await cdp.evaluate(`(async () => {
      const ui = window.__siqqisPetUI;
      const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
      localStorage.removeItem('siqqis_pet_slot_bubble');
      localStorage.removeItem('siqqis_pet_small_hidden');
      document.getElementById('left-rail').classList.add('expanded');
      const pair = document.querySelector('#left-rail .rail-pair');
      const pairGrid = pair ? getComputedStyle(pair).display : '';
      const btn = document.getElementById('rail-pets');
      const visibleFixture = { platforms: [
        { id: 'qoder', label: 'Qoder', state: 'working', evidence: { tier: 'T1_log' }, last_event: 'UserPromptSubmit' },
      ] };
      ui.renderPlatforms(visibleFixture);
      const beforeDisplay = getComputedStyle(document.getElementById('platform-pets')).display;
      for (let i = 0; i < 20 && Date.now() - ui.debug().lastAt < 400; i++) await sleep(120);
      ui.hideBubble();
      btn.click();
      await sleep(80);
      const afterHide = {
        bodyClass: document.body.classList.contains('small-pets-hidden'),
        display: getComputedStyle(document.getElementById('platform-pets')).display,
        btnText: btn.textContent.trim(),
        pressed: btn.getAttribute('aria-pressed'),
        stored: localStorage.getItem('siqqis_pet_small_hidden'),
      };
      ui.renderPlatforms({ platforms: [
        { id: 'qoder', label: 'Qoder', state: 'waiting', evidence: { tier: 'T0_hook' }, last_event: 'PermissionRequest' },
      ] });
      let hiddenToasts = [];
      for (let i = 0; i < 15 && !hiddenToasts.length; i++) {
        await sleep(120);
        hiddenToasts = [...document.querySelectorAll('#bubble .toast[data-key="platform:qoder"]')].map((el) => ({
          title: (el.querySelector('.toast-text') || {}).textContent || '',
          tag: (el.querySelector('.toast-tag') || {}).textContent || '',
          kind: el.dataset.kind || '',
          key: el.dataset.key || '',
        }));
      }
      ui.renderPlatforms({ platforms: [
        { id: 'qoder', label: 'Qoder', state: 'waiting', evidence: { tier: 'T0_hook' }, last_event: 'PermissionRequest' },
      ] });
      await sleep(120);
      const repeatCount = document.querySelectorAll('#bubble .toast[data-key="platform:qoder"]').length;
      btn.click();
      // 条件等待（原固定 sleep(160) 在高负载下会抖：显宠后异步重绘尚未落地就取值）
      for (let i = 0; i < 15; i++) {
        const d = getComputedStyle(document.getElementById('platform-pets')).display;
        if (d !== 'none' && !document.body.classList.contains('small-pets-hidden')) break;
        await sleep(100);
      }
      const afterShow = {
        bodyClass: document.body.classList.contains('small-pets-hidden'),
        display: getComputedStyle(document.getElementById('platform-pets')).display,
        btnText: btn.textContent.trim(),
        pressed: btn.getAttribute('aria-pressed'),
        stored: localStorage.getItem('siqqis_pet_small_hidden'),
      };
      ui.hideBubble();
      ui.renderPlatforms({ platforms: [] });
      localStorage.removeItem('siqqis_pet_small_hidden');
      return { pairGrid, beforeDisplay, afterHide, hiddenToasts, repeatCount, afterShow };
    })()`);
    assert(petsToggle.pairGrid === "grid", `A5c 双按钮条展开为 grid 布局（${petsToggle.pairGrid}）`, `A5c 双按钮条未并排：${petsToggle.pairGrid}`);
    assert(petsToggle.beforeDisplay !== "none", "A5c 默认小宠行可见", `A5c 默认被隐藏：${petsToggle.beforeDisplay}`);
    assert(
      petsToggle.afterHide.bodyClass && petsToggle.afterHide.display === "none"
        && petsToggle.afterHide.btnText === "显宠" && petsToggle.afterHide.pressed === "true"
        && petsToggle.afterHide.stored === "1",
      "A5c 点击隐宠立即隐藏小宠并持久化、按钮变显宠",
      JSON.stringify(petsToggle.afterHide),
    );
    assert(
      petsToggle.hiddenToasts.length >= 1
        && petsToggle.hiddenToasts[0].title.includes("Qoder")
        && petsToggle.hiddenToasts[0].title.includes("等你确认")
        && petsToggle.hiddenToasts[0].tag === "Qoder"
        && petsToggle.hiddenToasts[0].kind === "waiting",
      `A5c 隐藏期间小宠事件转投大宠通知栈（${JSON.stringify(petsToggle.hiddenToasts)}）`,
      `A5c 未转投大宠通知：${JSON.stringify(petsToggle.hiddenToasts)}`,
    );
    assert(petsToggle.repeatCount === 1, "A5c 隐藏期间同平台同事件不重复提示", `A5c 重复提示：${petsToggle.repeatCount}`);
    assert(
      !petsToggle.afterShow.bodyClass && petsToggle.afterShow.display !== "none"
        && petsToggle.afterShow.btnText === "隐宠" && petsToggle.afterShow.pressed === "false"
        && petsToggle.afterShow.stored === "0",
      "A5c 点击显宠恢复小宠行与按钮状态",
      JSON.stringify(petsToggle.afterShow),
    );

    // ---- A6 通知栈 ----
    const stack = await cdp.evaluate(`(async () => {
      const ui = window.__siqqisPetUI;
      // 页面自己会周期性冒「断流」告警，先等跨类限流窗口空出来
      for (let i = 0; i < 10 && Date.now() - ui.debug().lastAt < 300; i++) {
        await new Promise((r) => setTimeout(r, 120));
      }
      ui.hideBubble();
      const kinds = ['task', 'info', 'alert', 'social', 'done'];
      for (let i = 0; i < 6; i++) {
        ui.notify({ kind: kinds[i % kinds.length], title: '第 ' + (i + 1) + ' 条通知·链路修复升级方案交付' });
        await new Promise((r) => setTimeout(r, 320)); // 跨过 250ms 跨类缝隙，别被限流吃掉
      }
      const items = [...document.querySelectorAll('#bubble .toast')];
      const more = document.querySelector('#bubble .toast-more');
      const rects = items.map((el) => el.getBoundingClientRect());
      return {
        count: items.length,
        more: more ? more.textContent : '',
        kinds: ui.kinds(),
        left: rects.length ? Math.round(Math.min(...rects.map((r) => r.left))) : 0,
        lines: items.map((el) => Math.round(el.getBoundingClientRect().height)),
        width: rects.length ? Math.round(rects[0].width) : 0,
      };
    })()`);
    assert(stack.count <= 3, `A6 通知栈最多 3 条（当前 ${stack.count}）`, `A6 通知栈堆了 ${stack.count} 条`);
    assert(stack.count > 0, "A6 新通知能进栈", "A6 通知没进栈");
    assert(Boolean(stack.more), `A6 溢出发「${stack.more}」角标`, "A6 溢出没有角标");
    assert(stack.left >= 330, `A6 气泡左沿 ${stack.left}px 不越角色中线`, `A6 气泡左沿 ${stack.left}px 压脸`);
    assert(stack.width <= 240, `A6 气泡宽度 ${stack.width}px 受控`, `A6 气泡宽度 ${stack.width}px 过宽`);

    // A6b：同 key 合并成 ×N（先等过限流窗口，否则两条都被限流、测的就不是合并）
    await sleep(1400);
    const merged = await cdp.evaluate(`(async () => {
      const ui = window.__siqqisPetUI;
      // 页面自己会周期性地冒「生命服务断流」告警，会占掉跨类限流窗口；
      // 先等到窗口空出来，再把两条同 key 一次性打进去（同一个 tick，中间不可能被插队）。
      for (let attempt = 0; attempt < 4; attempt++) {
        for (let i = 0; i < 8; i++) {
          if (Date.now() - ui.debug().lastAt > 400) break;
          await new Promise((r) => setTimeout(r, 120));
        }
        ui.hideBubble();
        ui.notify({ kind: 'social', tag: '来信', title: '同一条来信', key: 'dup-check' });
        ui.notify({ kind: 'social', tag: '来信', title: '同一条来信', key: 'dup-check' });
        const same = document.querySelectorAll('#bubble .toast[data-key="dup-check"]');
        const badge = same.length ? same[0].querySelector('.toast-count') : null;
        if (badge) {
          return { same: same.length, badge: badge.textContent, attempt, total: document.querySelectorAll('#bubble .toast').length };
        }
      }
      const sameRetry = document.querySelectorAll('#bubble .toast[data-key="dup-check"]');
      return { same: sameRetry.length, badge: '', debug: ui.debug() };
    })()`);
    assert(merged.same === 1 && merged.badge === "×2", `A6b 同 key 合并成「${merged.badge}」（1 条）`, `A6b 合并失败：${JSON.stringify(merged)}`);
    await shot(cdp, "ui-02-toasts.png");

    // ---- B1 卡片一律无投影 ----
    const shadows = await cdp.evaluate(`(() => {
      const ui = window.__siqqisPetUI;
      ui.hideBubble();
      ui.notify({ kind: 'info', tag: '通知', title: '影子检查' });
      const sels = ['#left-rail', '#gallery', '#life-panel', '#pet-card', '#bubble .toast'];
      const out = {};
      for (const sel of sels) {
        const el = document.querySelector(sel);
        out[sel] = el ? getComputedStyle(el).boxShadow : 'missing';
      }
      return out;
    })()`);
    const shadowBad = Object.entries(shadows).filter(([, v]) => v !== "none" && v !== "missing");
    assert(shadowBad.length === 0, "B1 所有卡片/气泡无投影", `B1 仍有投影：${JSON.stringify(shadowBad)}`);

    // ---- B2 非 maid 主题：叠加装饰全部关闭 ----
    const decorPlain = await cdp.evaluate(`(() => {
      document.body.classList.remove('skin-maid');
      document.body.dataset.theme = 'star-sea';
      const grab = (sel) => {
        const el = document.querySelector(sel);
        if (!el) return { content: 'missing', mask: 'missing' };
        const cs = getComputedStyle(el, '::before');
        return { content: cs.content, mask: cs.maskImage || cs.webkitMaskImage || 'none' };
      };
      return { life: grab('#life-panel'), rail: grab('#left-rail') };
    })()`);
    // 判据用 mask：蝴蝶结/蕾丝都是 mask 画的；空 content 的 1px 分隔线不算装饰。
    // 元素不存在时 grab 返回 {content:'missing', mask:'missing'} —— 没有元素就没有装饰可判，须跳过。
    // 注意：原实现写成 v !== "missing"，但 v 是对象，该条件恒真 → 死条件，元素一被移除就误报（与 B1 口径对齐）。
    const decorLeak = Object.entries(decorPlain).filter(([, v]) => v.mask && v.mask !== "none" && v.mask !== "missing");
    assert(decorLeak.length === 0, "B2 非深海女仆主题下没有任何叠加装饰（mask 全关）", `B2 装饰仍在：${JSON.stringify(decorPlain)}`);
    // 非 maid 主题：工坊蕾丝也不显示
    const lace = await cdp.evaluate(`(() => {
      const el = document.getElementById('skin-lace');
      el.classList.add('on');
      const none = getComputedStyle(el).display === 'none';
      el.classList.remove('on');
      return none;
    })()`);
    assert(lace, "B2 非深海女仆主题下工坊蕾丝不显示", "B2 非 maid 主题仍显示工坊蕾丝");

    // ---- B3 maid 皮肤仍挂载 ----
    // 原 B3 探的是聊天面板标题的伪元素装饰；该面板已随聊天面移除，且 #skin-lace 在
    // maid 主题下被 skins/maid-atelier/skin.css:385 有意隐藏（皮肤自带的更高优先级规则）。
    // 故不再找"装饰载体"，改守皮肤挂载管线本身：skin-ready 已置 + --sk-* 尺寸变量已注入。
    const skinMount = await cdp.evaluate(`(() => {
      document.body.classList.add('skin-maid');
      document.body.dataset.theme = 'maid';
      const cs = getComputedStyle(document.documentElement);
      const rail = document.getElementById('left-rail');
      const railCs = getComputedStyle(rail);
      const rb = getComputedStyle(rail, '::before');
      const ra = getComputedStyle(rail, '::after');
      return {
        ready: document.body.classList.contains('skin-ready'),
        surfaceTop: cs.getPropertyValue('--sk-surface-top').trim(),
        railBg: railCs.backgroundImage,
        railBeforeContent: rb.content,
        railBeforeBg: rb.backgroundImage,
        railAfterContent: ra.content,
        railAfterBg: ra.backgroundImage,
      };
    })()`);
    assert(
      skinMount.ready && skinMount.surfaceTop !== "",
      "B3 深海女仆工坊皮肤仍挂载（skin-ready + 尺寸变量已注入）",
      `B3 皮肤未挂载：${JSON.stringify(skinMount)}`,
    );
    const railDecor = [skinMount.railBg, skinMount.railBeforeContent, skinMount.railBeforeBg, skinMount.railAfterContent, skinMount.railAfterBg];
    assert(
      skinMount.railBg === "none"
        && (skinMount.railBeforeContent === "none" || skinMount.railBeforeBg === "none")
        && (skinMount.railAfterContent === "none" || skinMount.railAfterBg === "none"),
      "B3 maid 左侧栏不再叠加图片纹样（伪元素/背景图全空）",
      `B3 左侧栏仍有图片纹样：${JSON.stringify(skinMount)}`,
    );

    // ---- B4 皮肤卡也要让位 ----
    await cdp.evaluate("(() => { const g = document.getElementById('gallery'); if (g) g.style.display = 'none'; document.body.classList.remove('life-active'); return true; })()");
    await sleep(700);
    const shift = await cdp.evaluate(`(async () => {
      const view = window.siqqisPet && window.siqqisPet.view;
      const read = () => (view && view.viewTransform ? Number(view.viewTransform.x) : NaN);
      const ppu = view && view.viewTransform ? Number(view.viewTransform.pixelsPerUnit) || 0 : 0;
      const gallery = document.getElementById('gallery');
      const railSkin = document.getElementById('rail-skin');
      const isOpen = () => Boolean(gallery) && getComputedStyle(gallery).display !== 'none';
      const waitState = async (open) => {
        for (let i = 0; i < 40; i++) {
          if (isOpen() === open) return true;
          await new Promise((r) => setTimeout(r, 50));
        }
        return isOpen() === open;
      };
      // 走真实入口（rail-skin 点击）而不是直接改 style：让位链路挂在面板观察器上。
      await waitState(false);
      await new Promise((r) => setTimeout(r, 600));
      const before = read();
      railSkin.click();
      await waitState(true);
      await new Promise((r) => setTimeout(r, 700));
      const opened = read();
      railSkin.click();
      await waitState(false);
      await new Promise((r) => setTimeout(r, 700));
      const closed = read();
      // view.x 是模型单位，换算成屏幕像素才好判大小
      return { before, opened, closed, ppu, px: (before - opened) * ppu, hasView: Boolean(view) };
    })()`);
    if (!shift.hasView || !Number.isFinite(shift.before)) fail("B4 拿不到 view.viewTransform，无法判定让位");
    else {
      assert(shift.px > 60, `B4 皮肤卡打开后角色让位 ${Math.round(shift.px)}px`, `B4 皮肤卡打开让位不足：${JSON.stringify(shift)}`);
      assert(Math.abs(shift.closed - shift.before) <= 2, "B4 皮肤卡关闭后角色归位", `B4 关闭未归位：${JSON.stringify(shift)}`);
    }

    // ---- B5 知识合并面板（总览 / 记忆 / 知识图谱；旧独立记忆/图谱入口不得回流）----
    const knowledgePresence = await cdp.evaluate(`(() => ({
      rail: Boolean(document.getElementById('rail-knowledge')),
      panel: Boolean(document.getElementById('knowledge-panel')),
      tabs: [...document.querySelectorAll('#knowledge-panel .knowledge-tab')].map((b) => (b.textContent || '').trim()),
      memoryPane: Boolean(document.getElementById('memory-pane')),
      kgPane: Boolean(document.getElementById('kg-pane')),
      overview: Boolean(document.getElementById('knowledge-overview')),
      legacyRail: Boolean(document.getElementById('rail-mind')),
      legacyPanel: Boolean(document.getElementById('mind-panel')),
      oldMemoryRail: Boolean(document.getElementById('rail-memory')),
      oldKgRail: Boolean(document.getElementById('rail-kg')),
      oldModelRail: Boolean(document.getElementById('rail-model')),
    }))()`);
    assert(knowledgePresence.rail && knowledgePresence.panel && knowledgePresence.overview, "B5 知识入口与合并面板就位", `B5 知识入口/面板缺失：${JSON.stringify(knowledgePresence)}`);
    assert(knowledgePresence.tabs.join(',') === '总览,记忆,知识图谱' && knowledgePresence.memoryPane && knowledgePresence.kgPane, "B5 知识面板三 tab（总览/记忆/知识图谱）就位", JSON.stringify(knowledgePresence));
    assert(!knowledgePresence.legacyRail && !knowledgePresence.legacyPanel && !knowledgePresence.oldMemoryRail && !knowledgePresence.oldKgRail && !knowledgePresence.oldModelRail, "B5 旧独立记忆/图谱/模型入口未回流", JSON.stringify(knowledgePresence));
    await cdp.evaluate("document.getElementById('rail-knowledge').click(); true");
    await new Promise((r) => setTimeout(r, 300));
    const knowledgeOpen = await cdp.evaluate(`(() => {
      const panel = document.getElementById('knowledge-panel');
      return {
        open: Boolean(panel && panel.classList.contains('open') && !panel.hidden),
        railActive: Boolean(document.getElementById('rail-knowledge') && document.getElementById('rail-knowledge').classList.contains('active')),
        style: panel ? getComputedStyle(panel).display : ''
      };
    })()`);
    assert(knowledgeOpen.open && knowledgeOpen.railActive && knowledgeOpen.style !== 'none', "B5 知识面板可打开", `B5 知识面板打开失败：${JSON.stringify(knowledgeOpen)}`);
    await cdp.evaluate("document.getElementById('knowledge-tab-memory').click(); true");
    await new Promise((r) => setTimeout(r, 200));
    const memPane = await cdp.evaluate(`(() => { const p = document.getElementById('memory-pane'); return Boolean(p && !p.hidden); })()`);
    assert(memPane, "B5 记忆 tab 可切换并显示记忆分栏", "B5 记忆分栏未显示");
    await cdp.evaluate("document.getElementById('knowledge-close').click(); true");
    await new Promise((r) => setTimeout(r, 150));
    const knowledgeClosed = await cdp.evaluate(`(() => {
      const panel = document.getElementById('knowledge-panel');
      return Boolean(panel && !panel.classList.contains('open') && panel.hidden);
    })()`);
    assert(knowledgeClosed, "B5 知识面板可关闭", "B5 知识面板关闭失败");

    // ---- B5b 连仓项目面板可开可关 ----
    const projectsPresence = await cdp.evaluate(`(() => ({
      rail: Boolean(document.getElementById('rail-projects')),
      panel: Boolean(document.getElementById('projects-panel'))
    }))()`);
    assert(projectsPresence.rail && projectsPresence.panel, "B5b 项目入口与面板就位", `B5b 项目入口/面板缺失：${JSON.stringify(projectsPresence)}`);
    await cdp.evaluate("document.getElementById('rail-projects').click(); true");
    await new Promise((r) => setTimeout(r, 300));
    const projectsOpen = await cdp.evaluate(`(() => {
      const panel = document.getElementById('projects-panel');
      return {
        open: Boolean(panel && panel.classList.contains('open') && !panel.hidden),
        railActive: Boolean(document.getElementById('rail-projects') && document.getElementById('rail-projects').classList.contains('active')),
        style: panel ? getComputedStyle(panel).display : ''
      };
    })()`);
    assert(projectsOpen.open && projectsOpen.railActive && projectsOpen.style !== 'none', "B5b 项目面板可打开", `B5b 项目面板打开失败：${JSON.stringify(projectsOpen)}`);
    await cdp.evaluate("document.getElementById('projects-close').click(); true");
    await new Promise((r) => setTimeout(r, 150));
    const projectsClosed = await cdp.evaluate(`(() => {
      const panel = document.getElementById('projects-panel');
      return Boolean(panel && !panel.classList.contains('open') && panel.hidden);
    })()`);
    assert(projectsClosed, "B5b 项目面板可关闭", "B5b 项目面板关闭失败");

    // ---- B5c 知识面板图谱 tab 可开可关 ----
    await cdp.evaluate("document.getElementById('rail-knowledge').click(); true");
    await new Promise((r) => setTimeout(r, 250));
    await cdp.evaluate("document.getElementById('knowledge-tab-kg').click(); true");
    await new Promise((r) => setTimeout(r, 250));
    const kgOpen = await cdp.evaluate(`(() => {
      const panel = document.getElementById('knowledge-panel');
      const pane = document.getElementById('kg-pane');
      return {
        open: Boolean(panel && panel.classList.contains('open') && !panel.hidden),
        paneVisible: Boolean(pane && !pane.hidden),
        railActive: Boolean(document.getElementById('rail-knowledge') && document.getElementById('rail-knowledge').classList.contains('active')),
        style: panel ? getComputedStyle(panel).display : ''
      };
    })()`);
    assert(kgOpen.open && kgOpen.paneVisible && kgOpen.railActive && kgOpen.style !== 'none', "B5c 知识图谱 tab 可打开", `B5c 知识图谱 tab 打开失败：${JSON.stringify(kgOpen)}`);
    await cdp.evaluate("document.getElementById('knowledge-close').click(); true");
    await new Promise((r) => setTimeout(r, 150));
    const kgClosed = await cdp.evaluate(`(() => {
      const panel = document.getElementById('knowledge-panel');
      return Boolean(panel && !panel.classList.contains('open') && panel.hidden);
    })()`);
    assert(kgClosed, "B5c 知识面板可关闭（图谱 tab）", "B5c 知识面板关闭失败");

    // ---- B5d 攻性防壁面板（改名/可开可关/二次确认条与图谱容器就位）----
    const guardPresence = await cdp.evaluate(`(() => ({
      rail: Boolean(document.getElementById('rail-homeguard')),
      panel: Boolean(document.getElementById('homeguard-panel')),
      railText: ((document.getElementById('rail-homeguard') || {}).textContent || '').trim(),
      headText: ((document.querySelector('#homeguard-panel .homeguard-head h3') || {}).textContent || ''),
      confirmBar: Boolean(document.getElementById('homeguard-confirm')),
      statusLine: Boolean(document.getElementById('homeguard-status')),
    }))()`);
    assert(guardPresence.rail && guardPresence.panel && guardPresence.confirmBar && guardPresence.statusLine, "B5d 攻性防壁入口/面板/确认条/状态行就位", `B5d 攻性防壁结构缺失：${JSON.stringify(guardPresence)}`);
    assert(guardPresence.railText === '防壁' && guardPresence.headText.includes('攻性防壁'), "B5d 改名：左栏=防壁 · 标题=攻性防壁", `B5d 改名不符：${JSON.stringify({ rail: guardPresence.railText, head: guardPresence.headText })}`);
    await cdp.evaluate("document.getElementById('rail-homeguard').click(); true");
    await new Promise((r) => setTimeout(r, 300));
    const guardOpen = await cdp.evaluate(`(() => {
      const panel = document.getElementById('homeguard-panel');
      return {
        open: Boolean(panel && panel.classList.contains('open') && !panel.hidden),
        railActive: Boolean(document.getElementById('rail-homeguard') && document.getElementById('rail-homeguard').classList.contains('active')),
        style: panel ? getComputedStyle(panel).display : ''
      };
    })()`);
    assert(guardOpen.open && guardOpen.railActive && guardOpen.style !== 'none', "B5d 攻性防壁面板可打开", `B5d 攻性防壁面板打开失败：${JSON.stringify(guardOpen)}`);
    await cdp.evaluate("document.getElementById('homeguard-close').click(); true");
    await new Promise((r) => setTimeout(r, 150));
    const guardClosed = await cdp.evaluate(`(() => {
      const panel = document.getElementById('homeguard-panel');
      return Boolean(panel && !panel.classList.contains('open') && panel.hidden);
    })()`);
    assert(guardClosed, "B5d 攻性防壁面板可关闭", "B5d 攻性防壁面板关闭失败");

    // ---- A9 音效总线 ----
    const sfx = await cdp.evaluate(`(() => {
      const s = window.siqqisSfx;
      if (!s) return null;
      return { slots: s.slots(), muted: s.isMuted(), volume: s.getVolume(), played: s.preview('info') };
    })()`);
    if (!sfx) fail("A9 siqqisSfx 未加载（pet_sfx.js 没挂上）");
    else {
      assert(sfx.slots.length === 8, `A9 音效 8 槽就位（${sfx.slots.join(",")}）`, `A9 槽位异常：${JSON.stringify(sfx.slots)}`);
      assert(typeof sfx.played === "boolean", "A9 preview() 有明确返回值", "A9 preview() 返回值异常");
      assert(sfx.volume > 0, `A9 默认音量非 0（${sfx.volume}）`, `A9 默认音量为 0（提示音永远不会出声）`);
    }

    // ---- A10 缩放把手：左/右/底 + 右上/左下/右下（顶部中间是移动抓手，不放缩放） ----
    const grips = await cdp.evaluate(`(() => {
      const nodes = [...document.querySelectorAll('#panel-scale-handle, .panel-scale-edge, .panel-scale-corner')];
      const box = (el) => { const r = el.getBoundingClientRect(); return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) }; };
      return nodes.map((el) => ({ edge: el.dataset.edge || '', cursor: getComputedStyle(el).cursor, box: box(el), inner: [innerWidth, innerHeight] }));
    })()`);
    const edgeSet = new Set(grips.map((g) => g.edge));
    const EXPECT_EDGES = ["left", "right", "bottom", "top-right", "bottom-left", "bottom-right"];
    for (const want of EXPECT_EDGES) {
      assert(edgeSet.has(want), `A10 缩放把手存在：${want}`, `A10 缺少把手：${want}（现有 ${[...edgeSet].join(",")}）`);
    }
    assert(!edgeSet.has("top") && !edgeSet.has("top-left"), "A10 顶部不放缩放把手（那里是移动抓手）", `A10 顶部出现缩放把手：${[...edgeSet].join(",")}`);
    assert(edgeSet.size === EXPECT_EDGES.length, `A10 把手数量为 ${EXPECT_EDGES.length}`, `A10 实际 ${edgeSet.size} 个：${[...edgeSet].join(",")}`);
    const cursorOf = (edge) => (grips.find((g) => g.edge === edge) || {}).cursor || "";
    assert(cursorOf("left") === "ew-resize" && cursorOf("right") === "ew-resize", "A10 左右边 ew-resize", `A10 左右光标：${cursorOf("left")}/${cursorOf("right")}`);
    assert(cursorOf("bottom") === "ns-resize", "A10 底边 ns-resize", `A10 底边光标：${cursorOf("bottom")}`);
    const corners = ["top-right", "bottom-left", "bottom-right"].map(cursorOf);
    assert(corners.every((c) => c === "nwse-resize" || c === "nesw-resize"), "A10 三角为对角光标", `A10 角光标：${corners.join(",")}`);
    // 命中区要够大（大王：手柄要醒目、命中要扩大）
    for (const g of grips) {
      if (g.edge === "left" || g.edge === "right") {
        assert(g.box.w >= 12 && g.box.h >= 120, `A10 侧边命中区够大：${g.edge} ${g.box.w}x${g.box.h}`, `A10 侧边命中区偏小：${JSON.stringify(g)}`);
      } else if (g.edge === "bottom") {
        assert(g.box.h >= 16 && g.box.w >= 160, `A10 底边命中区够大：${g.box.w}x${g.box.h}`, `A10 底边命中区偏小：${JSON.stringify(g)}`);
      } else if (g.edge.includes("-")) {
        assert(g.box.w >= 28 && g.box.h >= 28, `A10 角命中区够大：${g.edge} ${g.box.w}x${g.box.h}`, `A10 角命中区偏小：${JSON.stringify(g)}`);
      }
    }
    // 角必须真贴窗口角（±2px）
    for (const g of grips.filter((x) => x.edge.includes("-"))) {
      const [w, h] = g.inner;
      const atX = g.edge.endsWith("left") ? Math.abs(g.box.x) <= 2 : Math.abs(g.box.x + g.box.w - w) <= 2;
      const atY = g.edge.startsWith("top") ? Math.abs(g.box.y) <= 2 : Math.abs(g.box.y + g.box.h - h) <= 2;
      assert(atX && atY, `A10 角位贴合：${g.edge}`, `A10 角位偏移：${JSON.stringify(g)}`);
    }
    // 柔化亮起层：悬停反馈靠整条边泛光，不是画小图标（大王 2026-12-13 定稿）
    const glows = await cdp.evaluate(`(() => [...document.querySelectorAll('.grip-glow')].map((el) => ({
      edge: el.dataset.glow || '',
      opacity: getComputedStyle(el).opacity,
      bg: getComputedStyle(el).backgroundImage,
      pointer: getComputedStyle(el).pointerEvents,
    })))()`);
    assert(glows.length === EXPECT_EDGES.length, `A10 亮起层 ${EXPECT_EDGES.length} 个`, `A10 亮起层数量异常：${glows.length}`);
    for (const g of glows) {
      assert(g.opacity === "0", `A10 亮起层默认不亮：${g.edge}`, `A10 ${g.edge} 默认已亮：${g.opacity}`);
      assert(g.bg && g.bg !== "none", `A10 亮起层有泛光渐变：${g.edge}`, `A10 ${g.edge} 无渐变：${g.bg}`);
      assert(g.pointer === "none", `A10 亮起层不接事件：${g.edge}`, `A10 ${g.edge} 拦截了事件：${g.pointer}`);
    }
  } catch (err) {
    fail(`探针异常：${err.message}`);
    if (logs.length) console.log("[ui] electron tail:\n" + logs.join("").split(/\r?\n/).slice(-25).join("\n"));
  } finally {
    if (cdp) cdp.close();
    if (!KEEP) {
      // 先按进程树杀（electron 有 renderer/gpu 子进程，只 kill 主进程会留下孤儿窗口）
      if (child.pid) spawnSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], { stdio: "ignore" });
      try {
        child.kill();
      } catch {}
      await sleep(400);
    }
    try {
      fs.rmSync(WORK, { recursive: true, force: true });
    } catch {}
  }

  console.log(failed ? `[ui] ${failed} 项未通过` : "[ui] 全部通过");
  process.exit(failed ? 1 : 0);
}

main();