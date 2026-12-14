"use strict";
// siqqis.platforms reader — 三档证据，强档优先（移植自 engine/.../siqqis/platform_activity.py，T1 档 1.0 移除）。
//
// 字段来源（照抄 C1 来源表，依 data-contract-smoke 规则）：
// - platforms[].state (T0) ← scripts/hooks/pet_activity_hook.py → <root>/data/runtime/pet_activity.json
//   判据：ts ≤ t0_max_age_sec 才采信；状态映射 thinking→working、waiting→idle（t0_state_map）。
// - platforms[].events ← 同上 → pet_activity_events.jsonl，每平台 ≤ events_per_platform 条，读尾 events_read_tail_lines 行。
// - platforms[].state (T2) ← process_probe.js 进程名枚举：命中→idle；未命中→offline；枚举失败(null)→unknown。永不 working。
// - platforms.status / freshness.tier ← 聚合：全 offline/unknown→missing；有 T0→measured；否则 partial。
//
// T1（读母仓 king_evolution/chain_logs 治理日志）1.0 移除：不依赖母仓。后果如实——未装 hook 的平台最多 idle，不假亮 working。
// 阈值与映射一律从 config/status_contract.json 读，禁在本文件硬编码第二份（C4b）。

const fs = require("node:fs");
const path = require("node:path");

const SOURCE = "platform_activity";
const REPO_ROOT = path.resolve(__dirname, "..", "..", "..");

function loadContract() {
  return JSON.parse(fs.readFileSync(path.join(REPO_ROOT, "config", "status_contract.json"), "utf8"));
}

function runtimePaths(root, contract) {
  const dir = path.join(root, contract.activity_root_layout);
  return {
    activityPath: path.join(dir, contract.activity_file),
    eventsPath: path.join(dir, contract.events_file),
  };
}

// 无时区后缀按 UTC 处理（与母仓 _age_sec 一致）；解析失败 → null，绝不拿坏时间戳造活动证据。
function ageSec(value) {
  if (value === null || value === undefined || value === "") return null;
  let s = String(value).trim();
  if (!s) return null;
  if (!/[zZ]$|[+-]\d{2}:?\d{2}$/.test(s)) s += "Z";
  const t = Date.parse(s);
  if (Number.isNaN(t)) return null;
  return Math.max(0, Math.floor((Date.now() - t) / 1000));
}

function readT0(activityPath, contract) {
  let data;
  try {
    if (!fs.existsSync(activityPath)) return null;
    data = JSON.parse(fs.readFileSync(activityPath, "utf8"));
  } catch {
    return null;
  }
  if (!data || typeof data !== "object" || Array.isArray(data)) return null;
  const platformId = data.platform;
  const rawState = String(data.state || "").trim().toLowerCase();
  const age = ageSec(data.ts);
  const map = contract.t0_state_map;
  // 分状态保鲜：回合内没有心跳事件，working 用长窗口（覆盖长任务/纯思考段），
  // done/waiting/error 是短回执，仍用基窗口。缺配置回落基窗口，不静默改语义。
  const byState = contract.t0_max_age_sec_by_state || {};
  const ttl = Number.isFinite(byState[rawState]) ? byState[rawState] : contract.t0_max_age_sec;
  if (
    typeof platformId !== "string" || !platformId.trim() ||
    !(rawState in map) || age === null || age > ttl
  ) {
    return null;
  }
  return {
    platform: platformId.trim().toLowerCase(),
    state: rawState,
    age_sec: age,
    event: String(data.label || "").trim(),
  };
}

// 每平台最近事件（newest last）；文件缺失/损坏 → 空 map，逐行容错，坏时间戳丢弃。
function readRecentEvents(eventsPath, contract) {
  const tail = {};
  let lines;
  try {
    lines = fs.readFileSync(eventsPath, "utf8").split(/\r?\n/);
  } catch {
    return tail;
  }
  const map = contract.t0_state_map;
  for (const line of lines.slice(-contract.events_read_tail_lines)) {
    let rec;
    try { rec = JSON.parse(line); } catch { continue; }
    if (!rec || typeof rec !== "object" || Array.isArray(rec)) continue;
    const pid = String(rec.platform || "").trim().toLowerCase();
    const event = String(rec.label || "").trim();
    const age = ageSec(rec.ts);
    if (!pid || !event || age === null) continue;
    const rawState = String(rec.state || "").trim().toLowerCase();
    const state = (rawState in map) ? map[rawState] : rawState;
    (tail[pid] = tail[pid] || []).push({ event, state, age_sec: age });
  }
  const out = {};
  for (const pid of Object.keys(tail)) out[pid] = tail[pid].slice(-contract.events_per_platform);
  return out;
}

// 扁平事件流水（events.recent 用）：不按注册表过滤——未登记平台的事件也须可见（修 F9）。
function readRecentEventList(eventsPath, contract) {
  let lines;
  try {
    lines = fs.readFileSync(eventsPath, "utf8").split(/\r?\n/);
  } catch {
    return [];
  }
  const textMap = contract.event_text || {};
  const recent = [];
  for (const line of lines.slice(-contract.events_read_tail_lines)) {
    let rec;
    try { rec = JSON.parse(line); } catch { continue; }
    if (!rec || typeof rec !== "object" || Array.isArray(rec)) continue;
    const platform = String(rec.platform || "").trim().toLowerCase();
    const kind = String(rec.label || "").trim();
    const age = ageSec(rec.ts);
    if (!platform || !kind || age === null) continue;
    recent.push({ kind, ts: String(rec.ts), title: textMap[kind] || kind, platform });
  }
  return recent;
}

function processPresent(names, keyword) {
  const needle = String(keyword || "").toLowerCase();
  if (!needle) return false;
  return names.some((n) => String(n || "").toLowerCase().includes(needle));
}

function makeEntry(id, label, tier, state, detail, age, event) {
  const entry = { id, label, state, evidence: { tier, detail }, freshness: { tier, age_sec: age } };
  if (event) entry.last_event = event;
  return entry;
}

function entryFor(spec, { t0, names, probeAvailable, contract }) {
  const id = spec.id;
  const label = spec.label;
  // T0：hook 文件可指向任一平台，命中才采信。
  if (t0 && t0.platform === id) {
    const mapped = contract.t0_state_map[t0.state];
    const detail = t0.state === mapped ? "hook 直连" : `hook 直连（${t0.state}→${mapped}）`;
    return makeEntry(id, label, "T0_hook", mapped, detail, t0.age_sec, t0.event || "");
  }
  // T2 进程兜底（T1 已移除）。枚举失败 → unknown，绝不冒充 offline。
  if (!probeAvailable) return makeEntry(id, label, "T2_process", "unknown", "进程枚举失败", null, "");
  const keywords = spec.process_keywords || [];
  if (keywords.some((k) => processPresent(names, k))) {
    return makeEntry(id, label, "T2_process", "idle", "进程在，无活动证据", null, "");
  }
  return makeEntry(id, label, "T2_process", "offline", "进程未运行", null, "");
}

function aggregateStatus(entries, contract) {
  const agg = contract.aggregate_status;
  const states = entries.map((e) => e.state);
  if (states.every((s) => s === "offline" || s === "unknown")) return agg.all_offline_or_unknown;
  if (entries.some((e) => e.evidence.tier === "T0_hook")) return agg.any_t0;
  return agg.else;
}

function readPlatforms({ root, registry, probe }) {
  const contract = loadContract();
  const { activityPath, eventsPath } = runtimePaths(root, contract);
  const t0 = readT0(activityPath, contract);
  const eventsByPlatform = readRecentEvents(eventsPath, contract);
  const names = probe();
  const probeAvailable = names !== null && names !== undefined;
  const enabled = (registry.platforms || []).filter((p) => p.enabled);
  const entries = enabled.map((spec) => {
    const entry = entryFor(spec, { t0, names, probeAvailable, contract });
    const events = eventsByPlatform[spec.id];
    if (events && events.length) entry.events = events;
    return entry;
  });
  return { status: aggregateStatus(entries, contract), platforms: entries, source: SOURCE };
}

module.exports = {
  SOURCE,
  loadContract,
  runtimePaths,
  ageSec,
  readT0,
  readRecentEvents,
  readRecentEventList,
  readPlatforms,
};