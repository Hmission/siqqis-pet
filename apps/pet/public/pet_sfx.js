/* Siqqis Pet —— 音效总线（P5）
 *
 * 单一入口：window.siqqisSfx.play(kind)
 * 8 个槽（文件名即契约，换素材不用改代码）：
 *   task / done / waiting / alert / info / social / system / ui
 *
 * 纪律：
 *  - 只在**事件跳变**响（调用方决定）；轮询同状态不许响
 *  - 同类 1.2s 限流，全局 350ms 内最多一声，避免连珠炸耳朵
 *  - 静音 / 音量 / 界面音开关都存 localStorage，跨会话记住
 *  - 首次用户手势前不播（Electron 一般不受限制，但直接用浏览器开页会被 autoplay 拦）
 *  - 任何异常都静默降级：没素材 / 解码失败 = 安静，不许把 UI 弄崩
 */
(function () {
  const SLOTS = ["task", "done", "waiting", "alert", "info", "social", "system", "ui"];
  const KEY_MUTE = "siqqis_pet_mute";
  const KEY_VOLUME = "siqqis_pet_volume";
  const KEY_UI = "siqqis_sfx_ui";
  const SAME_GAP_MS = 1200;
  const ANY_GAP_MS = 350;
  const DEFAULT_VOLUME = 0.35;

  const pools = new Map();
  const lastKindAt = new Map();
  const played = Object.create(null);
  let lastAnyAt = 0;
  let unlocked = false;

  function readBool(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      if (raw == null) return fallback;
      return raw === "1" || raw === "true";
    } catch {
      return fallback;
    }
  }
  function writeBool(key, value) {
    try {
      localStorage.setItem(key, value ? "1" : "0");
    } catch {
      /* 存不了就只影响本次会话 */
    }
  }
  function readNumber(key, fallback) {
    try {
      const raw = localStorage.getItem(key);
      if (raw == null || raw === "") return fallback;
      const value = Number(raw);
      return Number.isFinite(value) ? Math.min(1, Math.max(0, value)) : fallback;
    } catch {
      return fallback;
    }
  }

  let muted = readBool(KEY_MUTE, false);
  let volume = readNumber(KEY_VOLUME, DEFAULT_VOLUME);
  let uiEnabled = readBool(KEY_UI, false); // 面板开合音默认关（吵）

  function ensureAudio(kind) {
    let el = pools.get(kind);
    if (el) return el;
    if (typeof Audio === "undefined") return null;
    try {
      el = new Audio(`/sfx/${kind}.wav`);
      el.preload = "auto";
      el.volume = volume;
      pools.set(kind, el);
    } catch {
      return null;
    }
    return el;
  }
  function unlock() {
    if (unlocked) return;
    unlocked = true;
    for (const kind of SLOTS) {
      const el = ensureAudio(kind);
      if (el && typeof el.load === "function") {
        try { el.load(); } catch { /* 预加载失败不影响后续按需播 */ }
      }
    }
  }
  function play(kind) {
    if (muted) return false;
    if (!SLOTS.includes(kind)) return false;
    if (kind === "ui" && !uiEnabled) return false;
    const now = typeof performance !== "undefined" ? performance.now() : Date.now();
    if (now - (lastKindAt.get(kind) || 0) < SAME_GAP_MS) return false;
    if (kind !== "ui" && now - lastAnyAt < ANY_GAP_MS) return false;
    const el = ensureAudio(kind);
    if (!el) return false;
    lastKindAt.set(kind, now);
    lastAnyAt = now;
    played[kind] = (played[kind] || 0) + 1;
    try {
      el.volume = volume;
      el.currentTime = 0;
      const result = el.play();
      if (result && typeof result.catch === "function") result.catch(() => {});
    } catch {
      return false;
    }
    return true;
  }

  function preview(kind) {
    if (!SLOTS.includes(kind)) return false;
    const el = ensureAudio(kind);
    if (!el) return false;
    try {
      el.volume = volume;
      el.currentTime = 0;
      const result = el.play();
      if (result && typeof result.catch === "function") result.catch(() => {});
      played[kind] = (played[kind] || 0) + 1;
      lastKindAt.set(kind, typeof performance !== "undefined" ? performance.now() : Date.now());
      return true;
    } catch {
      return false;
    }
  }

  const api = {
    slots: () => SLOTS.slice(),
    play,
    preview,
    unlock,
    setMuted(value) {
      muted = Boolean(value);
      writeBool(KEY_MUTE, muted);
      return muted;
    },
    isMuted: () => muted,
    setVolume(value) {
      const next = Number(value);
      if (!Number.isFinite(next)) return volume;
      volume = Math.min(1, Math.max(0, next));
      try { localStorage.setItem(KEY_VOLUME, String(volume)); } catch {}
      for (const el of pools.values()) el.volume = volume;
      return volume;
    },
    getVolume: () => volume,
    setUiSounds(value) {
      uiEnabled = Boolean(value);
      writeBool(KEY_UI, uiEnabled);
      return uiEnabled;
    },
    isUiSounds: () => uiEnabled,
    // 探针/自检用：各槽实际播过几次
    stats: () => ({ ...played }),
  };

  window.siqqisSfx = api;
  document.addEventListener("pointerdown", unlock, { once: true, capture: true });
  document.addEventListener("keydown", unlock, { once: true, capture: true });
})();