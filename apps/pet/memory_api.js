"use strict";

/**
 * 契约 siqqis.memory.v1 · **单源**（2026-12-12 链路修复 D3/D4/E）
 *
 * 取数：桌宠对引擎只有一条路径，就是 supervisor 指向的那个引擎进程（8099/18099）。
 *
 *   session  → GET /api/dawangshan/session-memory
 *   gain     → GET /api/dawangshan/context-gain/snapshot
 *   recall   → GET /api/dawangshan/memory/recall（capability 位决定有没有）
 *   relations→ 本地（**唯一例外**：社交数据不经引擎，见下）
 *
 * 为什么不再读 <engineRoot>/data/chain_logs（D3）：
 *   那是**引擎自己的数据**。绕开引擎直读＝第二条取数路径，会在干净设备上
 *   制造"引擎没起但记忆有数据"的假象，把真断链藏起来；也会让"引擎在跑但没挂该路由"
 *   这种故障永远暴露不出来。单源之后，引擎不写在面板上就没有——这是特性，不是缺陷。
 *
 * 错误语义（D-3 · 报错不是兜底）：
 *   - 引擎没起（absent/stopped/crashed） → engine_unavailable（明说，不换源、不编数据）
 *   - 引擎起了但没这个能力（404/501）    → capability_missing（明说缺哪个）
 *   - 有通道、没数据                     → 空态（不是错误）
 *   任何情况下都不存在"引擎不行就本地读"的分支。
 *
 * 写入（不变）：POST /api/engine/memory/event → <engineRoot>/data/chain_logs/<day>.jsonl
 *   - 与引擎消费端同构（extra.context_gain_notes），落盘后由**引擎**投影出来给面板读；
 *   - 写是本机事实采集，读必须过引擎，两者不混。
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

function engineUnavailable(engine, detail) {
  return {
    ok: false,
    code: "engine_unavailable",
    schema: SCHEMA,
    state: (engine && engine.state) || "absent",
    detail: detail || null,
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
    empty_message_cn: count
      ? null
      : src.empty_message_cn || "还没有认知沉淀。做完一件事后回来看看。",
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
    if (!this.supervisor || !this.supervisor.port) return false;
    const st = this.supervisor.status();
    return st.state === "running" || st.state === "external";
  }

  engineState() {
    return this.supervisor ? this.supervisor.status() : null;
  }

  /**
   * 能力位：只问引擎。
   *
   * 语义是"通道是否可用"，不是"有没有数据"：
   *   引擎没起 → 全 false（relations 除外，那是本地社交数据）
   *   引擎起了 → 逐接口探 HTTP 200
   * 没有任何"本地可读"参与判定（D4 删掉的就是这一条）。
   */
  async _probeCapabilities() {
    const now = Date.now();
    if (this._probe && now - this._probeAt < PROBE_TTL_MS) return this._probe;

    const caps = { session: false, gain: false, recall: false, relations: true };

    if (this.engineUsable()) {
      const { host, port } = this.supervisor;
      const [s, g, r] = await Promise.all([
        httpJson(host, port, SESSION_UPSTREAM),
        httpJson(host, port, GAIN_UPSTREAM),
        httpJson(host, port, RECALL_UPSTREAM),
      ]);
      caps.session = s.status === 200;
      caps.gain = g.status === 200;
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
        engine: this.engineUsable(),
        relations: "local",
        note: "单源：session/gain/recall 只问引擎；relations 是本地社交数据（唯一例外）",
      },
      memory,
    };
  }

  async _get(upstream) {
    const { host, port } = this.supervisor;
    return httpJson(host, port, upstream);
  }

  /** 引擎没起 / 起了但取数失败时的统一出口——全都明说，不换源。 */
  _failure(capability, res) {
    if (!this.engineUsable()) return engineUnavailable(this.engineState());
    if (res && res.status === 0) {
      return engineUnavailable(this.engineState(), `${capability} 上游无响应（连接失败）`);
    }
    return capabilityMissing(
      capability,
      `引擎返回 ${res ? res.status : "无状态"}${res && res.json && res.json.hint ? "：" + res.json.hint : ""}`
    );
  }

  async gain() {
    const caps = await this._probeCapabilities();
    if (!this.engineUsable()) return engineUnavailable(this.engineState());
    if (!caps.gain) return capabilityMissing("gain", "引擎没有 /api/dawangshan/context-gain/snapshot");
    const res = await this._get(GAIN_UPSTREAM);
    if (res.status !== 200 || !res.json) return this._failure("gain", res);
    return normalizeGain(res.json);
  }

  async session() {
    const caps = await this._probeCapabilities();
    if (!this.engineUsable()) return engineUnavailable(this.engineState());
    if (!caps.session) return capabilityMissing("session", "引擎没有 /api/dawangshan/session-memory");
    const res = await this._get(SESSION_UPSTREAM);
    if (res.status !== 200 || !res.json) return this._failure("session", res);
    return normalizeSession(res.json);
  }

  async recall(q) {
    const caps = await this._probeCapabilities();
    if (!this.engineUsable()) return engineUnavailable(this.engineState());
    if (!caps.recall) return capabilityMissing("recall", "我还没学会长期记忆。");
    const suffix = q ? `?q=${encodeURIComponent(q)}` : "";
    const res = await this._get(`${RECALL_UPSTREAM}${suffix}`);
    if (res.status !== 200 || !res.json) return this._failure("recall", res);
    return normalizeRecall({ ...res.json, query: q || "" });
  }

  /** 唯一写入口：追加到 <engineRoot>/data/chain_logs/<day>.jsonl（由引擎投影出来） */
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
    this._probe = null; // 让能力位下一次重新探测（引擎可能刚起来）
    return { ok: true, appended: 1, day };
  }

  /** 本地社交数据（单源的唯一例外：不经引擎） */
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
  chainLogDir,
  capabilityMissing,
  engineUnavailable,
};