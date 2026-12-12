"use strict";

/**
 * 契约 siqqis.memory.v1 + 数据源优先级链。
 *
 * 接入规则（不枚举环境，只定规则）：
 *
 *   取数优先级
 *     P1 本地链日志  <engineRoot>/data/chain_logs/*.jsonl   ← 干净设备唯一可用，主源
 *     P2 引擎接口    /api/dawangshan/context-gain|session-memory
 *                    （引擎可能把它透传到 8888 具身观测面；8888 是否可用由引擎决定）
 *
 *   规则：
 *     - P1 有数据就用 P1；P1 无数据才问 P2；两者都空 → 返回空态（不是错误）。
 *     - 能力位（capabilities）表达"通道是否可用"，不表达"有没有数据"。
 *       有通道无数据 = 空态；无通道 = capability_missing / engine_unavailable。
 *     - 8888 只是 P2 的上游之一，**不是唯一来源**，也不是必需依赖。
 *
 *   写入规则
 *     - 唯一写入口：POST /api/engine/memory/event
 *     - 落点：<engineRoot>/data/chain_logs/<YYYY-MM-DD>.jsonl（与既有消费端同构）
 *     - 只写"发生了什么"（≤5 条、每条 ≤200 字），不写原文、不出本机。
 */

const fs = require("node:fs");
const path = require("node:path");

const SCHEMA = "siqqis.memory.v1";
const CAP_SCHEMA = "siqqis.capabilities.v1";
const EVENT_SCHEMA = "siqqis.memory.event.v1";
const PROBE_TTL_MS = 15000;
const MAX_NOTES = 5;
const MAX_NOTE_LEN = 200;

const SESSION_UPSTREAM = "/api/dawangshan/session-memory";
const GAIN_UPSTREAM = "/api/dawangshan/context-gain/snapshot";
const RECALL_UPSTREAM = "/api/dawangshan/memory/recall";

function engineUnavailable(engine) {
  return {
    ok: false,
    code: "engine_unavailable",
    schema: SCHEMA,
    state: (engine && engine.state) || "absent",
    hint: "启动：npm run launch:engine；或检查 <产品根>/engine 是否已安装",
  };
}

function capabilityMissing(capability, hint) {
  return {
    ok: false,
    code: "capability_missing",
    schema: SCHEMA,
    capability,
    hint: hint || "引擎暂未提供该能力",
  };
}

function httpJson(host, port, urlPath, timeout = 4000) {
  const http = require("node:http");
  return new Promise((resolve) => {
    const req = http.request({ host, port, path: urlPath, method: "GET", timeout }, (res) => {
      let body = "";
      res.on("data", (c) => {
        body += c;
        if (body.length > 512 * 1024) res.destroy();
      });
      res.on("end", () => {
        let json = null;
        try {
          json = JSON.parse(body);
        } catch {
          /* 上游非 JSON */
        }
        resolve({ status: res.statusCode, json });
      });
    });
    req.on("timeout", () => {
      req.destroy();
      resolve({ status: 0, json: null });
    });
    req.on("error", () => resolve({ status: 0, json: null }));
    req.end();
  });
}

function chainLogDir(engineRoot) {
  return path.join(engineRoot, "data", "chain_logs");
}

function listChainLogFiles(engineRoot) {
  const dir = chainLogDir(engineRoot);
  try {
    return fs
      .readdirSync(dir)
      .filter((f) => f.endsWith(".jsonl"))
      .sort()
      .reverse()
      .map((f) => path.join(dir, f));
  } catch {
    return [];
  }
}

function normalizeNotes(raw) {
  if (raw == null || raw === "" || (Array.isArray(raw) && raw.length === 0)) return [];
  if (Array.isArray(raw)) {
    const out = [];
    for (const item of raw) {
      const text = String(item).trim();
      if (text && !out.includes(text)) out.push(text.slice(0, MAX_NOTE_LEN));
      if (out.length >= MAX_NOTES) break;
    }
    return out;
  }
  const text = String(raw).trim();
  return text ? [text.slice(0, MAX_NOTE_LEN * 2)] : [];
}

/** P1：读本地链日志，返回 { entries: [{ts, notes, session_id}], files } */
function readLocalChain(engineRoot, { maxFiles = 14, maxLines = 4000 } = {}) {
  const files = listChainLogFiles(engineRoot).slice(0, maxFiles);
  const entries = [];
  let scanned = 0;
  for (const file of files) {
    let lines = [];
    try {
      lines = fs.readFileSync(file, "utf8").split("\n");
    } catch {
      continue;
    }
    for (let i = lines.length - 1; i >= 0 && scanned < maxLines; i -= 1) {
      const line = lines[i].trim();
      if (!line) continue;
      scanned += 1;
      let row = null;
      try {
        row = JSON.parse(line);
      } catch {
        continue;
      }
      const extra = row && typeof row.extra === "object" && row.extra ? row.extra : {};
      const notes = normalizeNotes(extra.context_gain_notes);
      if (!notes.length) continue;
      entries.push({
        ts: row.timestamp || row.ts || null,
        session_id: row.session_id || null,
        kind: (extra.siqqis_event_kind || row.task_type || null),
        notes,
      });
    }
  }
  entries.sort((a, b) => String(b.ts || "").localeCompare(String(a.ts || "")));
  return { entries, files: files.length };
}

/** P1 → MemoryGainV1 */
function gainFromLocal(local) {
  const items = local.entries;
  const noteCount = items.reduce((n, e) => n + e.notes.length, 0);
  return {
    ok: true,
    schema: SCHEMA,
    kind: "MemoryGainV1",
    source: "local",
    has_notes: noteCount > 0,
    note_count: noteCount,
    item_count: items.length,
    // 本地直读无法还原上游的清晰度算法 → 如实给 null，不编造
    clarity_score: null,
    latest_note: items.length ? items[0].notes[0] : null,
    latest_ts: items.length ? items[0].ts : null,
    empty_reason: noteCount ? null : "no_notes",
    empty_message_cn: noteCount ? null : "还没有认知沉淀。做完一件事后回来看看。",
  };
}

/** P1 → MemorySessionV1（按日聚合） */
function sessionFromLocal(local) {
  const byDay = new Map();
  for (const e of local.entries) {
    const day = String(e.ts || "").slice(0, 10) || "unknown";
    if (!byDay.has(day)) byDay.set(day, { day, count: 0, title: "" });
    const bucket = byDay.get(day);
    bucket.count += e.notes.length;
    if (!bucket.title) bucket.title = e.notes[0];
  }
  const entries = [...byDay.values()]
    .sort((a, b) => b.day.localeCompare(a.day))
    .map((b) => ({ ts: b.day, title: b.title || `${b.count} 条记录`, count: b.count }));
  return {
    ok: true,
    schema: SCHEMA,
    kind: "MemorySessionV1",
    source: "local",
    date: entries.length ? entries[0].ts : null,
    total: entries.reduce((n, e) => n + e.count, 0),
    entries,
    empty_reason: entries.length ? null : "no_entries",
    empty_message_cn: entries.length ? null : "还没有记录。等我和你一起做点事，这里会开始长。",
  };
}

function normalizeSession(raw) {
  const src = raw || {};
  const entries = Array.isArray(src.entries) ? src.entries : [];
  return {
    ok: true,
    schema: SCHEMA,
    kind: "MemorySessionV1",
    source: "engine",
    date: src.date || null,
    total: Number.isFinite(src.total) ? src.total : entries.length,
    entries: entries.slice(0, 50).map((e) => ({
      ts: e.ts || e.time || e.created_at || null,
      title: e.title || e.summary || e.text || "",
      count: Number.isFinite(e.count) ? e.count : 1,
    })),
    empty_reason: entries.length ? null : src.empty_reason || "no_entries",
    empty_message_cn:
      entries.length ? null : src.empty_message_cn || "还没有记录。等我和你一起做点事，这里会开始长。",
  };
}

function normalizeGain(raw) {
  const src = raw || {};
  const count = Number.isFinite(src.note_count) ? src.note_count : 0;
  return {
    ok: true,
    schema: SCHEMA,
    kind: "MemoryGainV1",
    source: "engine",
    has_notes: !!src.has_notes,
    note_count: count,
    item_count: Number.isFinite(src.item_count) ? src.item_count : 0,
    clarity_score: typeof src.clarity_score === "number" ? src.clarity_score : null,
    latest_note: src.latest_note || null,
    latest_ts: src.latest_ts || null,
    empty_reason: count ? null : "no_notes",
    empty_message_cn: count ? null : "还没有认知沉淀。做完一件事后回来看看。",
  };
}

function normalizeRecall(raw) {
  const src = raw || {};
  const hits = Array.isArray(src.hits) ? src.hits : [];
  return {
    ok: true,
    schema: SCHEMA,
    kind: "MemoryRecallV1",
    source: "engine",
    query: src.query || "",
    total: Number.isFinite(src.total) ? src.total : hits.length,
    hits: hits.slice(0, 30),
    empty_reason: hits.length ? null : src.empty_reason || "unsupported",
    empty_message_cn: hits.length ? null : src.empty_message_cn || "我还没学会长期记忆。",
  };
}

class MemoryApi {
  constructor({ supervisor, socialRuntime, engineRoot } = {}) {
    this.supervisor = supervisor || null;
    this.socialRuntime = socialRuntime || {};
    this.engineRoot = engineRoot || (supervisor && supervisor.root) || null;
    this._probe = null;
    this._probeAt = 0;
  }

  engineUsable() {
    if (!this.supervisor) return false;
    const st = this.supervisor.status();
    return st.state === "running" || st.state === "external";
  }

  engineState() {
    return this.supervisor ? this.supervisor.status() : null;
  }

  /**
   * 本地源是否"可读"。
   *
   * 判据是**引擎根存在**，不是"链日志目录里有文件"——
   * 装好的引擎第一次启动时链日志本来就是空的，那是**空态**，不是故障。
   * 把空态误判成不可用，会让面板第一次打开就报错。
   */
  localAvailable() {
    if (!this.engineRoot) return false;
    try {
      return fs.statSync(this.engineRoot).isDirectory();
    } catch {
      return false;
    }
  }

  async _probeCapabilities() {
    const now = Date.now();
    if (this._probe && now - this._probeAt < PROBE_TTL_MS) return this._probe;

    const local = this.localAvailable();
    const usable = this.engineUsable();
    const caps = { session: local, gain: local, recall: false, relations: true };

    if (usable) {
      const { host, port } = this.supervisor;
      const [s, g, r] = await Promise.all([
        httpJson(host, port, SESSION_UPSTREAM),
        httpJson(host, port, GAIN_UPSTREAM),
        httpJson(host, port, RECALL_UPSTREAM),
      ]);
      caps.session = caps.session || s.status === 200;
      caps.gain = caps.gain || g.status === 200;
      caps.recall = r.status === 200;
    }
    this._probe = caps;
    this._probeAt = now;
    return caps;
  }

  async capabilities() {
    const memory = await this._probeCapabilities();
    const st = this.engineState();
    return {
      ok: true,
      schema: CAP_SCHEMA,
      engine: { state: st ? st.state : "absent", port: st ? st.port : null },
      sources: {
        local: this.localAvailable(),
        engine: this.engineUsable(),
        note: "P1 本地链日志为主源；P2 引擎接口为备源（可能透传 8888 具身观测面）",
      },
      memory,
    };
  }

  async _get(upstream) {
    const { host, port } = this.supervisor;
    return httpJson(host, port, upstream);
  }

  async gain() {
    const caps = await this._probeCapabilities();
    if (!caps.gain) {
      return this.engineUsable() || this.localAvailable()
        ? capabilityMissing("gain", "本地无链日志且引擎无该接口")
        : engineUnavailable(this.engineState());
    }
    // P1 优先
    const local = readLocalChain(this.engineRoot);
    if (local.entries.length) return gainFromLocal(local);

    // P2 兜底
    if (this.engineUsable()) {
      const res = await this._get(GAIN_UPSTREAM);
      if (res.status === 200 && res.json) return normalizeGain(res.json);
    }
    return gainFromLocal(local); // 空态（非错误）
  }

  async session() {
    const caps = await this._probeCapabilities();
    if (!caps.session) {
      return this.engineUsable() || this.localAvailable()
        ? capabilityMissing("session", "本地无链日志且引擎无该接口")
        : engineUnavailable(this.engineState());
    }
    const local = readLocalChain(this.engineRoot);
    if (local.entries.length) return sessionFromLocal(local);

    if (this.engineUsable()) {
      const res = await this._get(SESSION_UPSTREAM);
      if (res.status === 200 && res.json) return normalizeSession(res.json);
    }
    return sessionFromLocal(local);
  }

  async recall(q) {
    const caps = await this._probeCapabilities();
    if (!caps.recall) {
      return this.engineUsable()
        ? capabilityMissing("recall", "我还没学会长期记忆。")
        : engineUnavailable(this.engineState());
    }
    const suffix = q ? `?q=${encodeURIComponent(q)}` : "";
    const res = await this._get(`${RECALL_UPSTREAM}${suffix}`);
    if (res.status !== 200 || !res.json) return capabilityMissing("recall", "上游返回异常");
    return normalizeRecall({ ...res.json, query: q || "" });
  }

  /** 唯一写入口：追加到 <engineRoot>/data/chain_logs/<day>.jsonl */
  writeEvent(event) {
    if (!this.engineRoot) {
      return { ok: false, code: "engine_unavailable", hint: "引擎根未知，无法落盘" };
    }
    const body = event || {};
    if (body.schema && body.schema !== EVENT_SCHEMA) {
      return { ok: false, code: "invalid_event", hint: `schema 必须是 ${EVENT_SCHEMA}` };
    }
    const notes = normalizeNotes(body.notes);
    if (!notes.length) {
      return { ok: false, code: "invalid_event", hint: "notes 至少一条（≤5 条、每条 ≤200 字）" };
    }
    const ts = body.ts || new Date().toISOString();
    const day = String(ts).slice(0, 10);
    const sessionId = body.session_id || null;
    const kind = body.kind || "conversation";

    const dir = chainLogDir(this.engineRoot);
    const file = path.join(dir, `${day}.jsonl`);

    // 去重：同日同 kind 同 session 同 ts 视为重复
    try {
      const lines = fs.readFileSync(file, "utf8").trimEnd().split("\n").slice(-200);
      for (const line of lines) {
        if (!line) continue;
        try {
          const row = JSON.parse(line);
          const extra = row.extra || {};
          if (row.timestamp === ts && extra.siqqis_event_kind === kind && row.session_id === sessionId) {
            return { ok: true, appended: 0, duplicate: true, day };
          }
        } catch {
          /* 跳过坏行 */
        }
      }
    } catch {
      /* 文件不存在 */
    }

    const row = {
      timestamp: ts,
      agent_id: "siqqis-pet",
      agent_name: "硅炁",
      task_type: kind,
      phase: "n/a",
      session_id: sessionId,
      status: "ok",
      tool_calls: 0,
      iterations: 0,
      duration_ms: Number.isFinite(body.duration_ms) ? body.duration_ms : null,
      usage: { prompt_tokens: 0, completion_tokens: 0, total_tokens: 0, calls: 0 },
      extra: { context_gain_notes: notes, siqqis_event_kind: kind, source: "pet" },
    };
    fs.mkdirSync(dir, { recursive: true });
    fs.appendFileSync(file, JSON.stringify(row) + "\n", "utf8");
    this._probe = null; // 让能力位下一次重新探测
    return { ok: true, appended: 1, day };
  }

  relations() {
    const rt = this.socialRuntime && this.socialRuntime.resonance ? this.socialRuntime.resonance.runtime : null;
    let traces = [];
    try {
      traces = rt && typeof rt.listTraces === "function" ? rt.listTraces() : [];
    } catch {
      traces = [];
    }
    const service = this.socialRuntime ? this.socialRuntime.service : null;
    let visits = [];
    try {
      visits = service && typeof service.listVisits === "function" ? service.listVisits() : [];
    } catch {
      visits = [];
    }
    const total = (Array.isArray(traces) ? traces.length : 0) + (Array.isArray(visits) ? visits.length : 0);
    return {
      ok: true,
      schema: SCHEMA,
      kind: "RelationsV1",
      source: "local",
      traces: Array.isArray(traces) ? traces.slice(0, 50) : [],
      visits: Array.isArray(visits) ? visits.slice(0, 50) : [],
      total,
      empty_reason: total ? null : "no_relations",
      empty_message_cn: total ? null : "还没有朋友。摇一摇试试。",
    };
  }
}

module.exports = {
  SCHEMA,
  CAP_SCHEMA,
  EVENT_SCHEMA,
  MAX_NOTES,
  MAX_NOTE_LEN,
  MemoryApi,
  normalizeSession,
  normalizeGain,
  normalizeRecall,
  normalizeNotes,
  readLocalChain,
  chainLogDir,
  capabilityMissing,
  engineUnavailable,
};