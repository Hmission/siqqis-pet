(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const panel = $("resonance-panel");
  const railBtn = $("rail-resonance");
  const closeBtn = $("resonance-panel-close");
  const statusEl = $("resonance-status");
  const focusEl = $("resonance-focus");
  const focusClockEl = $("resonance-focus-clock");
  const listEl = $("resonance-list");
  const emptyEl = $("resonance-empty");
  const tracesEl = $("resonance-traces");
  const tracesEmptyEl = $("resonance-traces-empty");
  const helpPendingEl = $("resonance-help-pending");
  const helpEmptyEl = $("resonance-help-empty");
  const publishBtn = $("resonance-publish");
  const manualExportBtn = $("resonance-manual-export");
  const manualCodeEl = $("resonance-manual-code");
  const manualCopyBtn = $("resonance-manual-copy");
  const manualImportEl = $("resonance-manual-import");
  const manualAcceptBtn = $("resonance-manual-accept");
  const statusSelect = $("resonance-status-code");
  const gestureSelect = $("resonance-gesture-code");
  const inviteSelect = $("resonance-invite-code");
  const helpTypeSelect = $("resonance-help-type");
  const checklistSelect = $("resonance-checklist-id");
  const postcardSelect = $("resonance-postcard-id");
  const focusCancelBtn = $("resonance-focus-cancel");
  const tracesClearBtn = $("resonance-traces-clear");
  const relaysEl = $("resonance-relays");
  const localEnabledEl = $("resonance-local-enabled");
  const resonanceEnabledEl = $("resonance-enabled");
  const settingsSaveBtn = $("resonance-settings-save");
  const settingsStatusEl = $("resonance-settings-status");
  const tokenMeta = document.querySelector('meta[name="pet-local-token"]');

  if (!panel || !railBtn || !closeBtn || !statusEl || !listEl || !emptyEl || !publishBtn) return;
  if (!focusEl || !focusClockEl) return;
  if (!tracesEl || !tracesEmptyEl || !helpTypeSelect) return;
  if (!helpPendingEl || !helpEmptyEl) return;
  if (!manualExportBtn || !manualCodeEl || !manualCopyBtn || !manualImportEl || !manualAcceptBtn) return;

  const LABELS = {
    status: {},
    gesture: {},
    invite: {},
    package: {},
    checklist: {},
    postcard: {},
  };
  const REASON_LABELS = {
    shared_tags: "同标签",
    same_geo: "同地理带",
    same_bucket: "同时间桶",
    intent_match: "同意图",
  };

  function labelOf(kind, code) {
    return (LABELS[kind] && LABELS[kind][code]) || code || "";
  }

  function fillSelect(select, items, placeholder) {
    if (!select || !Array.isArray(items)) return;
    const previous = select.value;
    select.textContent = "";
    if (placeholder !== undefined) {
      const option = document.createElement("option");
      option.value = "";
      option.textContent = placeholder;
      select.appendChild(option);
    }
    for (const item of items) {
      const option = document.createElement("option");
      option.value = item.code;
      option.textContent = item.label || item.code;
      select.appendChild(option);
    }
    if (previous && [...select.options].some((option) => option.value === previous)) {
      select.value = previous;
    }
  }

  const CATALOG_FIELDS = {
    status: "statuses",
    gesture: "gestures",
    invite: "invites",
    package: "packages",
    checklist: "checklists",
    postcard: "postcards",
  };

  function applyCatalog(catalog) {
    if (!catalog) return;
    for (const [kind, field] of Object.entries(CATALOG_FIELDS)) {
      LABELS[kind] = {};
      for (const item of Array.isArray(catalog[field]) ? catalog[field] : []) {
        if (item && item.code) LABELS[kind][item.code] = item.label || item.code;
      }
    }
    fillSelect(statusSelect, catalog.statuses);
    fillSelect(gestureSelect, catalog.gestures, "无");
    fillSelect(inviteSelect, catalog.invites, "无");
    fillSelect(helpTypeSelect, catalog.packages);
    fillSelect(checklistSelect, catalog.checklists);
    fillSelect(postcardSelect, catalog.postcards);
  }

  let open = false;
  let refreshTimer = null;
  let focusTimer = null;
  let refreshing = false;

  function bubble(text) {
    try {
      if (window.siqqisPet && typeof window.siqqisPet.showBubble === "function") {
        window.siqqisPet.showBubble(text, { mini: true });
      }
    } catch {}
  }

  function setStatus(text, tone) {
    statusEl.textContent = text;
    if (tone) statusEl.dataset.tone = tone;
    else delete statusEl.dataset.tone;
  }

  function healthText(health) {
    if (!health) return "未连接";
    if (health.status === "ok") return `在线 · ${health.connected || 0}/${health.total || 0} relay`;
    if (health.status === "degraded") return `中继降级 · ${health.connected || 0}/${health.total || 0} relay`;
    if (health.status === "closed") return "已关闭";
    if (health.status === "unsupported") return "等待中继";
    return String(health.status || "未连接");
  }

  async function api(path, body) {
    const headers = body ? { "Content-Type": "application/json" } : undefined;
    if (body && tokenMeta && tokenMeta.content) headers["x-pet-token"] = tokenMeta.content;
    const res = await fetch(path, {
      method: body ? "POST" : "GET",
      headers,
      body: body ? JSON.stringify(body) : undefined,
    });
    let data = null;
    try {
      data = await res.json();
    } catch {
      data = null;
    }
    if (!res.ok || !data || data.ok === false) {
      const message = (data && (data.error || data.code)) || `HTTP ${res.status}`;
      throw new Error(message);
    }
    return data;
  }

  function closeOtherPanels() {
    try {
      if (document.body.classList.contains("life-active")) $("life-panel-close")?.click();
      if (document.body.classList.contains("chat-open")) $("chat-panel-close")?.click();
      const gallery = $("gallery");
      if (gallery && gallery.style.display === "flex") gallery.style.display = "none";
      const workshop = $("workshop");
      if (workshop && workshop.classList.contains("open")) $("workshop-close")?.click();
    } catch {}
  }

  function makeButton(label, action, onClick) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    button.dataset.action = action;
    button.addEventListener("click", onClick);
    return button;
  }

  function formatCode(code) {
    return String(code || "").replace(/\D/g, "").slice(0, 6).replace(/(\d{3})(\d{3})/, "$1 $2");
  }

  function renderCard(candidate) {
    const pulse = candidate && candidate.pulse;
    if (!pulse || !pulse.pulse_id) return null;

    const card = document.createElement("div");
    card.className = "resonance-card";
    card.dataset.pulseId = pulse.pulse_id;

    const head = document.createElement("div");
    head.className = "resonance-card-head";
    const name = document.createElement("span");
    name.className = "resonance-name";
    name.textContent = pulse.display_name || "另一只宠物";
    const score = document.createElement("span");
    score.className = "resonance-score";
    score.textContent = `共振 ${Number(candidate.score) || 0}`;
    head.append(name, score);

    const meta = document.createElement("div");
    meta.className = "resonance-meta";
    const bits = [];
    bits.push(labelOf("status", pulse.status_code) || "状态");
    if (pulse.gesture_code) bits.push(labelOf("gesture", pulse.gesture_code));
    if (pulse.invite_code) bits.push(labelOf("invite", pulse.invite_code));
    bits.push(pulse.geo_band || "附近");
    meta.textContent = bits.join(" · ");

    const tags = document.createElement("div");
    tags.className = "resonance-tags";
    for (const tag of Array.isArray(pulse.tags) ? pulse.tags : []) {
      const chip = document.createElement("span");
      chip.className = "resonance-tag";
      chip.textContent = String(tag);
      tags.appendChild(chip);
    }

    const reasons = document.createElement("div");
    reasons.className = "resonance-meta";
    const reasonText = (Array.isArray(candidate.reasons) ? candidate.reasons : [])
      .map((code) => REASON_LABELS[code] || code)
      .join(" / ");
    reasons.textContent = reasonText || "刚好同频";

    const confirmation = candidate.confirmation || null;
    const badge = document.createElement("div");
    badge.className = "resonance-meta resonance-confirmation";
    if (confirmation && confirmation.mutual) badge.textContent = "✓ 双方已确认安全码";
    else if (confirmation && confirmation.self_confirmed) badge.textContent = "已确认 · 等待对方";
    if (!badge.textContent) badge.hidden = true;

    const actions = document.createElement("div");
    actions.className = "resonance-actions";
    const helpBtn = makeButton("送帮助", "help", async () => {
      helpBtn.disabled = true;
      const packageType = helpTypeSelect.value || "companion_25";
      const body = { pulse_id: pulse.pulse_id, package_type: packageType };
      if (packageType === "checklist" && checklistSelect && checklistSelect.value) {
        body.checklist_id = checklistSelect.value;
      }
      if (packageType === "postcard" && postcardSelect && postcardSelect.value) {
        body.asset_id = postcardSelect.value;
      }
      try {
        const data = await api("/api/pet-social/resonance/help/send", body);
        renderTraces(data.traces);
        bubble("帮助包已送出");
        setTimeout(refresh, 800);
      } catch (err) {
        helpBtn.disabled = false;
        bubble(`帮助包发送失败：${err.message}`);
      }
    });
    let focusBtn = null;
    if (pulse.invite_code === "focus_25") {
      focusBtn = makeButton("一起专注", "focus", async () => {
        focusBtn.disabled = true;
        try {
          const data = await api("/api/pet-social/resonance/focus/start", {
            pulse_id: pulse.pulse_id,
            duration_minutes: 25,
          });
          renderFocus([data.focus]);
          bubble("一起专注开始");
          setTimeout(refresh, 800);
        } catch (err) {
          focusBtn.disabled = false;
          bubble(`专注发起失败：${err.message}`);
        }
      });
    }
    const safety = document.createElement("div");
    safety.className = "resonance-safety";
    safety.hidden = true;
    const safetyText = document.createElement("div");
    safetyText.className = "resonance-safety-code";
    const safetyActions = document.createElement("div");
    safetyActions.className = "resonance-safety-actions";
    safety.append(safetyText, safetyActions);

    const interest = makeButton(confirmation && confirmation.self_confirmed ? "已确认" : "共振", "interest", async () => {
      interest.disabled = true;
      try {
        const data = await api("/api/pet-social/resonance/code", { pulse_id: pulse.pulse_id });
        const status = data.confirmation || {};
        safetyText.textContent = status.mutual
          ? `安全码 ${formatCode(data.code)} · 双方已确认`
          : `安全码 ${formatCode(data.code)} · 和对方屏幕一致再确认`;
        safety.hidden = false;
        if (status.mutual) {
          badge.textContent = "✓ 双方已确认安全码";
          badge.hidden = false;
        }
      } catch (err) {
        interest.disabled = false;
        bubble(`取安全码失败：${err.message}`);
      }
    });
    if (confirmation && confirmation.self_confirmed) interest.disabled = true;
    const confirm = makeButton("确认共振", "confirm", async () => {
      confirm.disabled = true;
      try {
        const data = await api("/api/pet-social/resonance/confirm", { pulse_id: pulse.pulse_id });
        const status = data.status || {};
        safety.hidden = false;
        if (status.mutual) {
          safetyText.textContent = `安全码 ${formatCode(data.code)} · 双方已确认`;
          badge.textContent = "✓ 双方已确认安全码";
          bubble("双方已确认安全码");
        } else {
          safetyText.textContent = `安全码 ${formatCode(data.code)} · 已确认，等待对方`;
          badge.textContent = "已确认 · 等待对方";
          bubble(data.receipt_sent ? "已确认 · 等待对方确认" : "已确认（回执未送达）");
        }
        badge.hidden = false;
        interest.textContent = "已确认";
        interest.disabled = true;
        renderTraces(data.traces);
        setTimeout(refresh, 800);
      } catch (err) {
        confirm.disabled = false;
        bubble(`共振失败：${err.message}`);
      }
    });
    const cancel = makeButton("取消", "cancel", () => {
      safety.hidden = true;
      interest.disabled = Boolean(confirmation && confirmation.self_confirmed);
    });
    safetyActions.append(confirm, cancel);
    const ignore = makeButton("忽略", "ignore", async () => {
      ignore.disabled = true;
      try {
        await api("/api/pet-social/resonance/ignore", { pulse_id: pulse.pulse_id });
        card.remove();
        if (!listEl.children.length) emptyEl.hidden = false;
      } catch (err) {
        ignore.disabled = false;
        bubble(`忽略失败：${err.message}`);
      }
    });
    const report = makeButton("举报", "report", async () => {
      report.disabled = true;
      try {
        await api("/api/pet-social/resonance/report", { pulse_id: pulse.pulse_id });
        card.remove();
        if (!listEl.children.length) emptyEl.hidden = false;
        bubble("已举报");
      } catch (err) {
        report.disabled = false;
        bubble(`举报失败：${err.message}`);
      }
    });
    actions.append(helpBtn);
    if (focusBtn) actions.append(focusBtn);
    actions.append(interest, ignore, report);

    card.append(head, meta, tags, reasons, badge, actions, safety);
    return card;
  }

  function renderCandidates(candidates) {
    listEl.textContent = "";
    const items = Array.isArray(candidates) ? candidates : [];
    for (const candidate of items) {
      const card = renderCard(candidate);
      if (card) listEl.appendChild(card);
    }
    emptyEl.hidden = listEl.children.length > 0;
  }

  function renderTraces(traces) {
    tracesEl.textContent = "";
    const items = Array.isArray(traces) ? traces : [];
    for (const trace of items) {
      const row = document.createElement("div");
      row.className = "resonance-trace";
      const label = document.createElement("span");
      const peer = trace.payload && trace.payload.peer_name ? trace.payload.peer_name : "对方";
      let kindLabel = "收到共振";
      if (trace.object_type === "focus") kindLabel = "一起专注";
      else if (trace.object_type === "help_package") {
        kindLabel = `帮助 · ${labelOf("package", trace.payload && trace.payload.package_type) || "固定包"}`;
        const payload = trace.payload || {};
        if (payload.checklist_id) kindLabel += ` · ${labelOf("checklist", payload.checklist_id)}`;
        if (payload.asset_id) kindLabel += ` · ${labelOf("postcard", payload.asset_id)}`;
      } else if (trace.object_type === "receipt") {
        const action = trace.payload && trace.payload.action;
        if (action === "accepted") kindLabel = `对方已收下 · ${labelOf("package", trace.payload.package_type) || "帮助"}`;
        else if (action === "code_confirmed") kindLabel = "安全码确认";
        else if (action === "completed") kindLabel = "专注已完成";
        else if (action === "cancelled") kindLabel = "专注已取消";
        else if (action === "updated") kindLabel = "专注状态更新";
      }
      const time = trace.created_at ? new Date(trace.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "";
      label.textContent = `${peer} · ${kindLabel}${time ? ` · ${time}` : ""}`;
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "resonance-trace-delete";
      remove.textContent = "删除";
      remove.addEventListener("click", async () => {
        remove.disabled = true;
        try {
          const data = await api("/api/pet-social/resonance/traces/delete", { trace_id: trace.trace_id });
          renderTraces(data.traces);
          bubble("痕迹已删除");
        } catch (err) {
          remove.disabled = false;
          bubble(`删除失败：${err.message}`);
        }
      });
      row.append(label, remove);
      tracesEl.appendChild(row);
    }
    tracesEmptyEl.hidden = items.length > 0;
  }

  let activeFocusId = null;

  function renderFocus(focusList) {
    const items = Array.isArray(focusList) ? focusList : [];
    const running = items.find((item) => item && item.state === "running");
    if (focusTimer) {
      clearInterval(focusTimer);
      focusTimer = null;
    }
    if (!running) {
      activeFocusId = null;
      focusEl.hidden = true;
      return;
    }
    activeFocusId = running.focus_id;
    focusEl.hidden = false;
    const start = Date.parse(running.start_at);
    const end = start + Number(running.duration_minutes || 25) * 60 * 1000;
    const tick = () => {
      const left = Math.max(0, end - Date.now());
      const minutes = Math.floor(left / 60000);
      const seconds = Math.floor((left % 60000) / 1000);
      focusClockEl.textContent = left > 0 ? `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}` : "完成";
      if (left <= 0 && focusTimer) {
        clearInterval(focusTimer);
        focusTimer = null;
        bubble("一起专注完成");
        setTimeout(refresh, 1200);
      }
    };
    tick();
    focusTimer = setInterval(tick, 1000);
  }

  let settingsDirty = false;

  function applySettings(settings, relays) {
    if (!settings || settingsDirty) return;
    const list = Array.isArray(relays) && relays.length ? relays : Array.isArray(settings.relay_pool) ? settings.relay_pool : [];
    if (relaysEl && document.activeElement !== relaysEl) relaysEl.value = list.join("\n");
    if (localEnabledEl && document.activeElement !== localEnabledEl) localEnabledEl.checked = Boolean(settings.local_enabled);
    if (resonanceEnabledEl && document.activeElement !== resonanceEnabledEl) {
      resonanceEnabledEl.checked = Boolean(settings.resonance_enabled);
    }
  }

  function renderHelpPending(items) {
    helpPendingEl.textContent = "";
    const list = Array.isArray(items) ? items : [];
    for (const item of list) {
      const row = document.createElement("div");
      row.className = "resonance-help-item";
      const peer = item.peer_name || "对方";
      const type = labelOf("package", item.package_type) || "固定帮助包";
      const time = item.received_at ? new Date(item.received_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "";
      let detail = "";
      if (item.payload && item.payload.checklist_id) detail = ` · ${labelOf("checklist", item.payload.checklist_id)}`;
      if (item.payload && item.payload.asset_id) detail = ` · ${labelOf("postcard", item.payload.asset_id)}`;
      const label = document.createElement("div");
      label.textContent = `${peer} · ${type}${detail}${time ? ` · ${time}` : ""}`;
      const actions = document.createElement("div");
      actions.className = "resonance-help-actions";
      const accept = makeButton("收下", "help-accept", async () => {
        accept.disabled = true;
        try {
          const data = await api("/api/pet-social/resonance/help/accept", { package_id: item.package_id });
          renderHelpPending(data.help_pending);
          renderTraces(data.traces);
          bubble(data.receipt_sent ? "帮助包已收下并回执" : "帮助包已收下（回执未送达）");
        } catch (err) {
          accept.disabled = false;
          bubble(`收下失败：${err.message}`);
        }
      });
      const ignore = makeButton("忽略", "help-ignore", async () => {
        ignore.disabled = true;
        try {
          const data = await api("/api/pet-social/resonance/help/ignore", { package_id: item.package_id });
          renderHelpPending(data.help_pending);
          bubble("已忽略帮助包");
        } catch (err) {
          ignore.disabled = false;
          bubble(`忽略失败：${err.message}`);
        }
      });
      const giveBack = makeButton("回礼", "help-return", async () => {
        giveBack.disabled = true;
        const body = { package_id: item.package_id };
        if (postcardSelect && postcardSelect.value) body.asset_id = postcardSelect.value;
        try {
          const data = await api("/api/pet-social/resonance/help/return", body);
          renderHelpPending(data.help_pending);
          renderTraces(data.traces);
          bubble("已回礼");
        } catch (err) {
          giveBack.disabled = false;
          bubble(`回礼失败：${err.message}`);
        }
      });
      actions.append(accept, ignore, giveBack);
      row.append(label, actions);
      helpPendingEl.appendChild(row);
    }
    helpEmptyEl.hidden = list.length > 0;
  }

  async function refresh() {
    if (refreshing) return;
    refreshing = true;
    setStatus("正在读取…");
    try {
      const data = await api("/api/pet-social/resonance/state");
      const health = data.health || {};
      applyCatalog(data.catalog);
      applySettings(data.settings, data.relays);
      const localOn = health.local && health.local.enabled;
      setStatus(`${healthText(health)}${localOn ? " · 本地" : ""}`, health.status === "ok" ? "ok" : health.status === "degraded" ? "warn" : "bad");
      renderCandidates(data.candidates);
      renderTraces(data.traces);
      renderHelpPending(data.help_pending);
      renderFocus(data.focus);
    } catch (err) {
      setStatus(`未连接：${err.message}`, "bad");
      renderCandidates([]);
    } finally {
      refreshing = false;
    }
  }

  async function publish() {
    publishBtn.disabled = true;
    setStatus("正在广播…");
    try {
      const data = await api("/api/pet-social/resonance/publish", {
        status_code: statusSelect ? statusSelect.value : undefined,
        gesture_code: gestureSelect && gestureSelect.value ? gestureSelect.value : undefined,
        invite_code: inviteSelect && inviteSelect.value ? inviteSelect.value : undefined,
      });
      const health = data.health || {};
      setStatus(`已广播 · ${(data.channels || []).length} 个频道 · ${healthText(health)}`, "ok");
      renderCandidates(data.candidates);
      bubble("已发出共振脉冲");
      setTimeout(refresh, 1600);
    } catch (err) {
      setStatus(`广播失败：${err.message}`, "bad");
      bubble(`广播失败：${err.message}`);
    } finally {
      publishBtn.disabled = false;
    }
  }

  async function exportManual() {
    manualExportBtn.disabled = true;
    try {
      const data = await api("/api/pet-social/resonance/manual/export", {
        status_code: statusSelect ? statusSelect.value : undefined,
        gesture_code: gestureSelect && gestureSelect.value ? gestureSelect.value : undefined,
        invite_code: inviteSelect && inviteSelect.value ? inviteSelect.value : undefined,
      });
      manualCodeEl.value = data.code || "";
      bubble("手动码已生成");
    } catch (err) {
      bubble(`生成失败：${err.message}`);
    } finally {
      manualExportBtn.disabled = false;
    }
  }

  async function copyManual() {
    const code = manualCodeEl.value.trim();
    if (!code) {
      bubble("先生成手动码");
      return;
    }
    try {
      await navigator.clipboard.writeText(code);
      bubble("已复制");
    } catch {
      manualCodeEl.focus();
      manualCodeEl.select();
      bubble("请手动复制");
    }
  }

  async function acceptManual() {
    const code = manualImportEl.value.trim();
    if (!code) {
      bubble("先粘贴对方的手动码");
      return;
    }
    manualAcceptBtn.disabled = true;
    try {
      const data = await api("/api/pet-social/resonance/manual/import", { code });
      manualImportEl.value = "";
      renderCandidates(data.candidates);
      bubble("已收下对方共振");
      setTimeout(refresh, 800);
    } catch (err) {
      bubble(`收下失败：${err.message}`);
    } finally {
      manualAcceptBtn.disabled = false;
    }
  }

  function setOpen(next) {
    open = Boolean(next);
    if (open) {
      closeOtherPanels();
      document.body.classList.add("resonance-active");
      railBtn.classList.add("active");
      refresh();
      if (refreshTimer) clearInterval(refreshTimer);
      refreshTimer = setInterval(refresh, 15000);
    } else {
      document.body.classList.remove("resonance-active");
      railBtn.classList.remove("active");
      if (refreshTimer) clearInterval(refreshTimer);
      refreshTimer = null;
    }
  }

  async function saveSettings() {
    if (!settingsSaveBtn) return;
    settingsSaveBtn.disabled = true;
    if (settingsStatusEl) settingsStatusEl.textContent = "正在保存…";
    const relays = relaysEl
      ? relaysEl.value.split(/\r?\n/).map((item) => item.trim()).filter(Boolean)
      : [];
    const body = {
      relays,
      local_enabled: Boolean(localEnabledEl && localEnabledEl.checked),
      resonance_enabled: Boolean(resonanceEnabledEl && resonanceEnabledEl.checked),
    };
    try {
      const data = await api("/api/pet-social/resonance/settings", body);
      settingsDirty = false;
      if (settingsStatusEl) {
        settingsStatusEl.textContent = `已保存 · ${Array.isArray(data.relays) ? data.relays.length : 0} 个 relay`;
      }
      bubble("设置已保存");
      setTimeout(refresh, 500);
    } catch (err) {
      if (settingsStatusEl) settingsStatusEl.textContent = `保存失败：${err.message}`;
      bubble(`设置保存失败：${err.message}`);
    } finally {
      settingsSaveBtn.disabled = false;
    }
  }

  for (const el of [relaysEl, localEnabledEl, resonanceEnabledEl]) {
    if (!el) continue;
    el.addEventListener("input", () => {
      settingsDirty = true;
    });
    el.addEventListener("change", () => {
      settingsDirty = true;
    });
  }
  if (settingsSaveBtn) settingsSaveBtn.addEventListener("click", saveSettings);
  if (focusCancelBtn) {
    focusCancelBtn.addEventListener("click", async () => {
      if (!activeFocusId) {
        bubble("没有进行中的专注");
        return;
      }
      focusCancelBtn.disabled = true;
      try {
        await api("/api/pet-social/resonance/focus/cancel", { focus_id: activeFocusId });
        bubble("专注已提前结束");
        setTimeout(refresh, 600);
      } catch (err) {
        bubble(`取消失败：${err.message}`);
      } finally {
        focusCancelBtn.disabled = false;
      }
    });
  }
  if (tracesClearBtn) {
    tracesClearBtn.addEventListener("click", async () => {
      tracesClearBtn.disabled = true;
      try {
        const data = await api("/api/pet-social/resonance/traces/clear", {});
        renderTraces(data.traces);
        bubble("痕迹已清空");
      } catch (err) {
        bubble(`清空失败：${err.message}`);
      } finally {
        tracesClearBtn.disabled = false;
      }
    });
  }

  railBtn.addEventListener("click", () => setOpen(!open));
  closeBtn.addEventListener("click", () => setOpen(false));
  publishBtn.addEventListener("click", publish);
  manualExportBtn.addEventListener("click", exportManual);
  manualCopyBtn.addEventListener("click", copyManual);
  manualAcceptBtn.addEventListener("click", acceptManual);
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && open) setOpen(false);
  });

  window.siqqisResonance = {
    open: () => setOpen(true),
    close: () => setOpen(false),
    toggle: () => setOpen(!open),
    isOpen: () => open,
  };
})();