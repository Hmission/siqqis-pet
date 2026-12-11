/* 硅炁观测雨幕 · 零依赖 ES module。
 * 数据口：GET /api/siqqis/observation（siqqis.observation.v1）。
 * 铁律：missing/warming/synthetic/offline 一律灰显，未知永不绿；呼吸只认 guardian_live。
 * 性能：30fps 上限、字形图集、隐藏暂停、密集帧自适应降列。
 */
const CHARS = "01ｱｲｳｴｵｶｷｸｹｺｻｼｽｾｿﾀﾁﾂﾃﾄ炁巡治检稳态息醒归衡静";
const COLORS = {
  cyan: "rgba(34, 211, 238, ",
  amber: "rgba(245, 158, 11, ",
  red: "rgba(248, 113, 113, ",
  gray: "rgba(203, 213, 225, ",
};
const CELL_W = 22;
const CELL_H = 28;
const TRAIL_LEVELS = 6;
const EDGE_COLOR = "#020a19";
const ATLAS_BASE = [34, 211, 238];
const ATLAS_DARK = [2, 10, 25];
const FONT = '14px "Cascadia Mono", Consolas, "Microsoft YaHei", monospace';
const MAX_FPS = 30;
const FETCH_TIMEOUT_MS = 8000;

function statusColor(channel) {
  if (!channel) return "gray";
  if (channel.status === "offline") return "red";
  if (channel.status === "missing" || channel.status === "warming") return "gray";
  const value = channel.value || {};
  if ((value.fail_count || 0) > 0 || (value.weak_count || 0) > 0 || (value.broken_count || 0) > 0) {
    return "amber";
  }
  return "cyan";
}

function channelText(channel) {
  if (!channel) return "";
  const value = channel.value;
  if (!value || channel.status !== "measured") {
    if (channel.status === "warming") return `${channel.label} 预热中`;
    if (channel.status === "offline") return `${channel.label} 断流`;
    return `${channel.label} 缺测`;
  }
  switch (channel.id) {
    case "governance": {
      let text = `治理 ${value.score}`;
      if (value.failed) text += ` · ${value.failed}异常`;
      return text;
    }
    case "patrol": {
      let text = `巡检 ${value.checks_total ?? "—"}项`;
      if (value.fail_count) text += ` · ${value.fail_count}异常`;
      else if (value.warn_count) text += ` · ${value.warn_count}关注`;
      return text;
    }
    case "vitals": {
      let text = `心 ${value.bpm ?? "—"}`;
      if (value.alerts_count) text += ` · 热 ${value.alerts_count}`;
      return text;
    }
    case "loop":
      return `演化 ${value.active_count ?? "—"}/${value.stages_total ?? "—"}`;
    case "self":
      return `自我 ${value.evidence_quality || "—"}`;
    case "growth": {
      const section = value.skill_tree || {};
      return `成长 ${section.total_score ?? "—"}`;
    }
    default:
      return channel.label;
  }
}

function buildAtlas(dpr) {
  const atlas = document.createElement("canvas");
  atlas.width = CHARS.length * CELL_W * dpr;
  atlas.height = TRAIL_LEVELS * CELL_H * dpr;
  const ctx = atlas.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.font = FONT;
  ctx.textBaseline = "middle";
  ctx.textAlign = "center";
  for (let level = 0; level < TRAIL_LEVELS; level += 1) {
    const t = level / (TRAIL_LEVELS - 1);
    const r = Math.round(ATLAS_BASE[0] + (ATLAS_DARK[0] - ATLAS_BASE[0]) * t);
    const g = Math.round(ATLAS_BASE[1] + (ATLAS_DARK[1] - ATLAS_BASE[1]) * t);
    const b = Math.round(ATLAS_BASE[2] + (ATLAS_DARK[2] - ATLAS_BASE[2]) * t);
    const fill = `rgb(${r}, ${g}, ${b})`;
    for (let i = 0; i < CHARS.length; i += 1) {
      const cx = i * CELL_W + CELL_W / 2;
      const cy = level * CELL_H + CELL_H / 2;
      ctx.lineWidth = 3;
      ctx.strokeStyle = EDGE_COLOR;
      ctx.strokeText(CHARS[i], cx, cy);
      ctx.fillStyle = fill;
      ctx.fillText(CHARS[i], cx, cy);
    }
  }
  atlas.fontPx = 14;
  return atlas;
}

export function mountObsRain(options = {}) {
  if (typeof document === "undefined") return null;
  const api = options.api || "/api/siqqis/observation";
  const pollMs = options.pollMs || 30000;
  const maybeMock = options.mockLoader || null;
  const feedMode = options.feed === true;
  const showChannels = !feedMode && options.channels !== false;

  const canvas = document.createElement("canvas");
  canvas.id = "siqqis-obs-rain";
  canvas.setAttribute("aria-hidden", "true");
  Object.assign(canvas.style, {
    position: "fixed",
    inset: "0",
    width: "100vw",
    height: "100vh",
    zIndex: "-1",
    pointerEvents: "none",
  });
  document.body.insertBefore(canvas, document.body.firstChild);
  const ctx = canvas.getContext("2d");

  let dpr = Math.min(2, window.devicePixelRatio || 1);
  let atlas = buildAtlas(dpr);
  let width = 0;
  let height = 0;
  let columns = [];
  let maxColumns = 0;
  let state = { offline: true, headline: { text: "观测断流", severity: "warn" }, channels: [] };
  let typeState = new Map();
  let raf = null;
  let lastFrame = 0;
  let slowFrames = 0;
  let stopped = false;
  let timer = null;
  let pulse = 0;
  let lastPulse = 0;
  let feedEvents = [];
  const stats = { frames: 0, totalMs: 0, lastMs: 0 };

  function resize() {
    width = window.innerWidth;
    height = window.innerHeight;
    dpr = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    canvas.style.width = width + "px";
    canvas.style.height = height + "px";
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    atlas = buildAtlas(dpr);
    if (!feedMode) {
      maxColumns = Math.max(12, Math.floor(width / (CELL_W * 1.7)));
      columns = Array.from({ length: maxColumns }, () => ({
        x: Math.random() * width,
        y: Math.random() * height,
        speed: 28 + Math.random() * 46,
        trail: 4 + Math.floor(Math.random() * 6),
      }));
    }
  }

  function pushFeedEvent(text, severity = "info") {
    const value = String(text || "").trim().slice(0, 80);
    if (!value) return false;
    const color = severity === "alert" ? "red" : severity === "warn" ? "amber" : "cyan";
    ctx.font = '13px "Cascadia Mono", Consolas, "Microsoft YaHei", monospace';
    const textWidth = ctx.measureText(value).width;
    const maxX = Math.max(12, width - textWidth - 12);
    feedEvents.push({
      text: value,
      color,
      x: Math.round(12 + Math.random() * Math.max(0, maxX - 12)),
      y: -24,
      speed: 42 + Math.random() * 26,
      born: performance.now(),
      ttl: 7000,
    });
    if (feedEvents.length > 8) feedEvents.shift();
    if (reducedMotion) drawFeed(0, performance.now());
    else startLoop();
    return true;
  }

  function drawFeed(dt, now) {
    ctx.save();
    ctx.font = '13px "Cascadia Mono", Consolas, "Microsoft YaHei", monospace';
    ctx.textBaseline = "middle";
    ctx.textAlign = "left";
    for (const event of feedEvents) {
      event.y += event.speed * dt;
      const age = now - event.born;
      const alpha = Math.max(0, 1 - age / event.ttl);
      if (alpha <= 0 || event.y > height + 30) continue;
      ctx.globalAlpha = Math.min(1, alpha * 1.2);
      ctx.lineWidth = 3;
      ctx.strokeStyle = "rgba(2, 10, 25, 0.82)";
      ctx.strokeText(event.text, event.x, event.y);
      ctx.fillStyle = COLORS[event.color] + "0.95)";
      ctx.fillText(event.text, event.x, event.y);
    }
    ctx.restore();
    ctx.globalAlpha = 1;
    feedEvents = feedEvents.filter(
      (event) => now - event.born < event.ttl && event.y < height + 60,
    );
  }

  function getFeedEvents() {
    const now = performance.now();
    return feedEvents
      .filter((event) => now - event.born < event.ttl)
      .map((event) => event.text);
  }

  function setState(next) {
    state = next;
    for (const channel of state.channels || []) {
      const text = channelText(channel);
      const prev = typeState.get(channel.id);
      if (!prev || prev.target !== text) {
        typeState.set(channel.id, { target: text, shown: 0, at: performance.now() });
      }
    }
  }

  function offlineState(err) {
    return {
      offline: true,
      headline: { text: "观测断流", severity: "warn" },
      channels: [],
      lastError: err ? String(err) : null,
    };
  }

  async function fetchObservation() {
    if (maybeMock) {
      try {
        setState(await maybeMock());
      } catch (err) {
        console.warn("[obs_rain] mock observation failed:", err);
        setState(offlineState(err));
      }
      return;
    }
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
    try {
      const res = await fetch(api, { cache: "no-store", signal: controller.signal });
      if (!res.ok) throw new Error(`observation ${res.status}`);
      const data = await res.json();
      if (!data || !Array.isArray(data.channels)) throw new Error("bad observation payload");
      setState({
        offline: false,
        audience: data.audience,
        headline: data.headline || { text: "观测就绪", severity: "info" },
        channels: data.channels,
        fetchedAt: performance.now(),
      });
    } catch (err) {
      console.warn("[obs_rain] observation offline:", err);
      setState(offlineState(err));
    } finally {
      clearTimeout(timeout);
    }
  }

  function liveBpm() {
    const vitals = (state.channels || []).find((c) => c.id === "vitals");
    if (!vitals || vitals.status !== "measured") return null;
    const value = vitals.value || {};
    if (value.liveness_feed !== "guardian_live") return null;
    return typeof value.bpm === "number" && value.bpm > 0 ? value.bpm : null;
  }

  function drawRain(dt, bpm) {
    const speedScale = 1;
    ctx.save();
    ctx.globalAlpha = 0.7 + pulse * 0.3;
    for (const column of columns) {
      column.y += column.speed * dt * speedScale;
      if (column.y - column.trail * CELL_H > height) {
        column.y = -Math.random() * height * 0.4;
        column.x = Math.random() * width;
        column.speed = 28 + Math.random() * 46;
      }
      for (let i = 0; i < column.trail; i += 1) {
        const y = column.y - i * CELL_H;
        if (y < -CELL_H || y > height) continue;
        const level = Math.min(
          TRAIL_LEVELS - 1,
          Math.floor((i / Math.max(1, column.trail - 1)) * (TRAIL_LEVELS - 1)),
        );
        const idx = Math.floor((Math.random() * CHARS.length));
        const sx = idx * CELL_W * dpr;
        const sy = level * CELL_H * dpr;
        ctx.drawImage(atlas, sx, sy, CELL_W * dpr, CELL_H * dpr, column.x, y, CELL_W, CELL_H);
      }
    }
    ctx.restore();
    ctx.globalAlpha = 1;
    if (bpm) {
      lastPulse += dt;
      pulse = 0.5 + 0.5 * Math.sin(lastPulse * (bpm / 60) * Math.PI * 2);
    } else {
      pulse = 0.25;
    }
  }

  function channelPositions(channels) {
    const ids = channels.map((c) => c.id);
    const left = ["governance", "patrol", "vitals"].filter((id) => ids.includes(id));
    const right = ["loop", "self", "growth"].filter((id) => ids.includes(id));
    const slots = [];
    left.forEach((id, i) => slots.push({ id, x: 14, y: Math.round(height * 0.26) + i * 30 }));
    right.forEach((id, i) => slots.push({ id, x: Math.round(width * 0.66), y: Math.round(height * 0.26) + i * 30 }));
    return slots;
  }

  function drawChannels(now) {
    const channels = state.channels || [];
    ctx.font = '13px "Cascadia Mono", Consolas, "Microsoft YaHei", monospace';
    ctx.textBaseline = "middle";
    ctx.textAlign = "left";
    for (const slot of channelPositions(channels)) {
      const channel = channels.find((c) => c.id === slot.id);
      if (!channel) continue;
      const typeInfo = typeState.get(channel.id);
      if (!typeInfo) continue;
      const elapsed = now - typeInfo.at;
      const shown = Math.min(typeInfo.target.length, Math.floor(elapsed / 33));
      if (shown > typeInfo.shown) typeInfo.shown = shown;
      const text = typeInfo.target.slice(0, typeInfo.shown);
      const color = statusColor(channel);
      ctx.lineWidth = 3;
      ctx.strokeStyle = "rgba(2, 10, 25, 0.82)";
      ctx.strokeText("▍" + text, slot.x, slot.y);
      ctx.fillStyle = COLORS[color] + "0.95)";
      ctx.fillText("▍" + text, slot.x, slot.y);
      if (typeInfo.shown < typeInfo.target.length || Math.floor(now / 600) % 2 === 0) {
        const cursorX = slot.x + ctx.measureText("▍" + text).width;
        ctx.fillStyle = COLORS[color] + "0.55)";
        ctx.fillRect(cursorX, slot.y - 6, 6, 12);
      }
    }
  }

  function drawHeadline(now) {
    const headline = state.headline || { text: "", severity: "info" };
    const color = state.offline ? "red" : headline.severity === "warn" ? "amber" : "cyan";
    ctx.font = '12px "Cascadia Mono", Consolas, "Microsoft YaHei", monospace';
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.lineWidth = 3;
    ctx.strokeStyle = "rgba(2, 10, 25, 0.82)";
    ctx.strokeText(headline.text, width / 2, 58);
    ctx.fillStyle = COLORS[color] + "0.9)";
    ctx.fillText(headline.text, width / 2, 58);
    if (!state.offline && Math.floor(now / 700) % 2 === 0) {
      ctx.fillText("·", width / 2, 74);
    }
  }

  const reducedMotion = typeof window.matchMedia === "function"
    && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function render(now) {
    if (stopped) return;
    const dt = Math.min(0.08, (now - (lastFrame || now)) / 1000);
    if (now - lastFrame < 1000 / MAX_FPS) {
      raf = requestAnimationFrame(render);
      return;
    }
    lastFrame = now;
    const renderStart = performance.now();
    if (dt > 0.05) slowFrames += 1; else slowFrames = Math.max(0, slowFrames - 1);
    if (slowFrames > 30 && columns.length > 12) {
      columns = columns.slice(0, Math.max(12, Math.floor(columns.length * 0.75)));
      maxColumns = columns.length;
      slowFrames = 0;
    }
    ctx.clearRect(0, 0, width, height);
    if (feedMode) {
      drawFeed(dt, now);
      stats.lastMs = performance.now() - renderStart;
      stats.frames += 1;
      stats.totalMs += stats.lastMs;
      raf = requestAnimationFrame(render);
      return;
    }
    if (!reducedMotion) drawRain(dt, liveBpm());
    if (showChannels) {
      drawChannels(now);
      drawHeadline(now);
    }
    stats.lastMs = performance.now() - renderStart;
    stats.frames += 1;
    stats.totalMs += stats.lastMs;
    raf = requestAnimationFrame(render);
  }

  function startLoop() {
    if (raf || reducedMotion) return;
    lastFrame = 0;
    raf = requestAnimationFrame(render);
  }

  function stopLoop() {
    if (raf) cancelAnimationFrame(raf);
    raf = null;
  }

  function onVisibility() {
    if (document.hidden) stopLoop();
    else startLoop();
  }

  function startPolling() {
    if (feedMode) return;
    fetchObservation();
    if (maybeMock) return;
    timer = setInterval(fetchObservation, pollMs);
  }

  resize();
  window.addEventListener("resize", resize);
  document.addEventListener("visibilitychange", onVisibility);
  startPolling();
  if (reducedMotion) {
    setState(state);
    const drawOnce = () => {
      ctx.clearRect(0, 0, width, height);
      if (showChannels) {
        drawChannels(performance.now() + 10000);
        drawHeadline(performance.now());
      }
    };
    const originalSetState = setState;
    setState = (next) => { originalSetState(next); drawOnce(); };
  } else {
    startLoop();
  }

  return {
    refresh: fetchObservation,
    pushEvent: pushFeedEvent,
    getEvents: getFeedEvents,
    stop() {
      stopped = true;
      stopLoop();
      if (timer) clearInterval(timer);
      window.removeEventListener("resize", resize);
      document.removeEventListener("visibilitychange", onVisibility);
      canvas.remove();
    },
    getState() {
      return JSON.parse(JSON.stringify(state));
    },
    getStats() {
      return {
        frames: stats.frames,
        lastMs: Math.round(stats.lastMs * 100) / 100,
        avgMs: stats.frames ? Math.round((stats.totalMs / stats.frames) * 100) / 100 : 0,
      };
    },
  };
}

if (typeof window !== "undefined" && window.SIQQIS_OBS_AUTO !== false) {
  const boot = () => {
    if (!window.__siqqisObsRain) {
      const options = window.SIQQIS_OBS_OPTIONS
        || (window.SIQQIS_OBS_CHANNELS === false ? { channels: false } : {});
      window.__siqqisObsRain = mountObsRain(options);
    }
  };
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
}