"use strict";

(() => {
  const $ = (id) => document.getElementById(id);

  const els = {
    panel: $("friend-panel"),
    btn: $("friend-btn"),
    close: $("friend-close"),
    sub: $("friend-sub"),
    tabs: Array.from(document.querySelectorAll("[data-friend-tab]")),
    panels: Array.from(document.querySelectorAll("[data-friend-panel]")),
    list: $("friend-list"),
    empty: $("friend-empty"),
    add: $("friend-add"),
    nameInput: $("friend-name"),
    nameSave: $("friend-name-save"),
    homeStatus: $("friend-home-status"),
    status: $("friend-status"),
    inviteCreate: $("friend-invite-create"),
    tokenOut: $("friend-token-out"),
    copy: $("friend-copy"),
    safety: $("friend-safety"),
    safetyCode: $("friend-safety-code"),
    tokenIn: $("friend-token-in"),
    pair: $("friend-pair"),
    visitStatus: $("visit-status"),
    visitFriend: $("visit-friend"),
    visitActivity: $("visit-activity"),
    visitText: $("visit-text"),
    visitCreate: $("visit-create"),
    visitTokenOut: $("visit-token-out"),
    visitCopy: $("visit-copy"),
    visitTokenIn: $("visit-token-in"),
    visitReceive: $("visit-receive"),
    visitMemory: $("visit-memory"),
    visitMemoryEmpty: $("visit-memory-empty"),
    visitDuration: $("visit-duration"),
    focusCard: $("focus-card"),
    focusTitle: $("focus-title"),
    focusClock: $("focus-clock"),
    focusMeta: $("focus-meta"),
    focusBar: $("focus-bar"),
  };

  if (!els.panel || !els.btn) return;

  let currentFocus = null;
  let lastFocusCompletedId = "";
  let focusInitialized = false;

  async function api(path, options = {}) {
    const response = await fetch(`/api/pet-social/${path}`, {
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    let data = null;
    try {
      data = await response.json();
    } catch {}
    if (!response.ok || !data || !data.ok) {
      throw new Error((data && (data.error || data.message)) || `请求失败（${response.status}）`);
    }
    return data;
  }

  function setStatusEl(el, text, tone = "") {
    if (!el) return;
    el.textContent = String(text || "");
    el.classList.toggle("ok", tone === "ok");
    el.classList.toggle("error", tone === "error");
  }

  function setStatus(text, tone = "") {
    setStatusEl(els.status, text, tone);
  }

  function setVisitStatus(text, tone = "") {
    setStatusEl(els.visitStatus, text, tone);
  }

  function setHomeStatus(text, tone = "") {
    setStatusEl(els.homeStatus, text, tone);
  }

  function showFatal(err) {
    const message = err && err.message ? err.message : String(err || "好友服务不可用");
    setStatus(message, "error");
    setVisitStatus(message, "error");
    setHomeStatus(message, "error");
    if (els.empty) {
      els.empty.hidden = false;
      els.empty.textContent = message;
    }
  }

  function setTab(name) {
    els.tabs.forEach((tab) => {
      const active = tab.dataset.friendTab === name;
      tab.classList.toggle("active", active);
      tab.setAttribute("aria-selected", active ? "true" : "false");
    });
    els.panels.forEach((panel) => panel.classList.toggle("active", panel.dataset.friendPanel === name));
  }

  function openPanel(tab = "friends") {
    document.body.classList.add("friend-open");
    setTab(tab);
    refresh().catch(showFatal);
  }

  function closePanel() {
    document.body.classList.remove("friend-open");
  }

  function togglePanel() {
    if (document.body.classList.contains("friend-open")) {
      closePanel();
    } else {
      openPanel("friends");
    }
  }

  function formatSafety(code) {
    const text = String(code || "");
    if (/^\d{6}$/.test(text)) return `${text.slice(0, 3)} ${text.slice(3)}`;
    return text || "—";
  }

  function showSafety(code) {
    if (!els.safety || !els.safetyCode) return;
    const text = String(code || "");
    if (!text) return;
    els.safetyCode.textContent = formatSafety(text);
    els.safety.hidden = false;
  }

  function activityLabel(activity) {
    if (activity === "tea") return "喝茶";
    if (activity === "gift") return "送个礼物";
    if (activity === "focus") return "一起专注";
    return "看看你";
  }

  function formatVisitTime(value) {
    const date = new Date(String(value || ""));
    if (!Number.isFinite(date.getTime())) return "";
    return date.toLocaleString("zh-CN", {
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    });
  }

  function openVisitFor(friend) {
    setTab("visit");
    if (els.visitFriend && friend && friend.relationship_id) {
      const exists = Array.from(els.visitFriend.options).some(
        (option) => option.value === friend.relationship_id,
      );
      if (exists) els.visitFriend.value = friend.relationship_id;
    }
    if (els.visitText) els.visitText.focus();
  }

  function playVisit(peer, visit) {
    try {
      const pet = window.siqqisPet;
      const isFocus = visit && visit.activity === "focus";
      if (pet && pet.model && typeof pet.model.startMotion === "function") {
        pet.model.startMotion(isFocus ? "Happy" : "Wave", undefined, { priority: 5 }).catch(() => {});
      }
      if (pet && typeof pet.showBubble === "function") {
        const name = String(peer || "朋友").slice(0, 10);
        pet.showBubble(isFocus ? `一起专注 · ${name}` : `串门 · ${name}来了`);
      }
    } catch {}
  }

  function formatMMSS(ms) {
    const total = Math.max(0, Math.ceil(Number(ms || 0) / 1000));
    const minutes = Math.floor(total / 60);
    const seconds = total % 60;
    return `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
  }

  function renderFocus(visits) {
    const now = Date.now();
    const focus = (visits || []).find((visit) => {
      if (visit.activity !== "focus") return false;
      const start = Date.parse(visit.start_at);
      const duration = Number(visit.duration_minutes) || 25;
      return Number.isFinite(start) && start + duration * 60000 > now - 10 * 60000;
    });
    currentFocus = focus || null;
    if (!els.focusCard) return;
    if (!currentFocus) {
      els.focusCard.hidden = true;
      return;
    }
    els.focusCard.hidden = false;
    if (els.focusTitle) {
      els.focusTitle.textContent = `和 ${currentFocus.peer_name || "好友"} 一起专注`;
    }
    updateFocusClock();
  }

  function updateFocusClock() {
    if (!currentFocus || !els.focusClock) return;
    const start = Date.parse(currentFocus.start_at);
    const duration = Number(currentFocus.duration_minutes) || 25;
    if (!Number.isFinite(start)) {
      els.focusClock.textContent = "--:--";
      return;
    }
    const end = start + duration * 60000;
    const now = Date.now();
    let phase = "";
    let remain = 0;
    let pct = 0;
    if (now < start) {
      phase = "准备开始";
      remain = start - now;
      pct = 0;
    } else if (now < end) {
      phase = "专注中";
      remain = end - now;
      pct = ((now - start) / (end - start)) * 100;
    } else {
      phase = "已完成";
      remain = 0;
      pct = 100;
    }
    els.focusClock.textContent = formatMMSS(remain);
    if (els.focusMeta) {
      els.focusMeta.textContent = `${phase} · ${duration} 分钟`;
    }
    if (els.focusBar) {
      els.focusBar.style.width = `${Math.max(0, Math.min(100, pct))}%`;
    }
    if (
      now >= end &&
      focusInitialized &&
      now - end < 60 * 1000 &&
      lastFocusCompletedId !== currentFocus.visit_id
    ) {
      lastFocusCompletedId = currentFocus.visit_id;
      try {
        const pet = window.siqqisPet;
        if (pet && typeof pet.showBubble === "function") {
          pet.showBubble(`完成 · ${duration} 分钟`);
        }
        if (pet && pet.model && typeof pet.model.startMotion === "function") {
          pet.model.startMotion("Happy", undefined, { priority: 5 }).catch(() => {});
        }
      } catch {}
    }
  }

  function makeButton(label, className, onClick, { disabled = false, title = "" } = {}) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = className;
    button.textContent = label;
    if (title) button.title = title;
    if (disabled) button.disabled = true;
    if (onClick) button.addEventListener("click", onClick);
    return button;
  }

  function makeRow({ name, meta, tone, actionLabel, actionTitle, onAction, actionDisabled = false, onDelete }) {
    const row = document.createElement("div");
    row.className = "friend-row";

    const avatar = document.createElement("div");
    avatar.className = "friend-avatar";
    avatar.setAttribute("aria-hidden", "true");
    const chars = Array.from(String(name || "友"));
    avatar.textContent = chars[0] || "友";

    const main = document.createElement("div");
    main.className = "friend-main";
    const nameEl = document.createElement("div");
    nameEl.className = "friend-name";
    const dot = document.createElement("span");
    dot.className = `friend-dot ${tone || ""}`.trim();
    nameEl.appendChild(dot);
    nameEl.appendChild(document.createTextNode(String(name || "好友")));
    const metaEl = document.createElement("div");
    metaEl.className = "friend-meta";
    metaEl.textContent = String(meta || "");
    main.appendChild(nameEl);
    main.appendChild(metaEl);

    row.appendChild(avatar);
    row.appendChild(main);
    if (actionLabel) {
      row.appendChild(
        makeButton(actionLabel, "friend-btn", onAction, {
          disabled: actionDisabled,
          title: actionTitle,
        }),
      );
    }
    if (onDelete) {
      let armed = false;
      let timer = 0;
      const deleteBtn = makeButton(
        "删除",
        "friend-btn danger",
        () => {
          if (!armed) {
            armed = true;
            deleteBtn.textContent = "确认删除";
            deleteBtn.classList.add("armed");
            if (timer) clearTimeout(timer);
            timer = window.setTimeout(() => {
              armed = false;
              deleteBtn.textContent = "删除";
              deleteBtn.classList.remove("armed");
              timer = 0;
            }, 3000);
            return;
          }
          if (timer) clearTimeout(timer);
          timer = 0;
          onDelete();
        },
        { title: "先从列表移除；对方不会收到通知" },
      );
      row.appendChild(deleteBtn);
    }
    return row;
  }

  function render(data) {
    const friends = Array.isArray(data.friends) ? data.friends : [];
    const pending = Array.isArray(data.pending) ? data.pending : [];
    const invites = Array.isArray(data.invites) ? data.invites : [];
    const visits = Array.isArray(data.visits) ? data.visits : [];

    if (els.sub && data.identity && data.identity.display_name) {
      els.sub.textContent = `邀请制 · ${data.identity.display_name}`;
    }
    if (els.nameInput && document.activeElement !== els.nameInput) {
      els.nameInput.value = (data.identity && data.identity.display_name) || "";
    }

    if (els.list) {
      els.list.replaceChildren();
      friends.forEach((friend) => {
        const peer = friend.peer || {};
        els.list.appendChild(
          makeRow({
            name: peer.display_name || "好友",
            meta: `已确认 · 安全码 ${formatSafety(friend.safety_code)}`,
            tone: "active",
            actionLabel: "去串门",
            actionTitle: "生成一串加密串门码，发给朋友",
            actionDisabled: false,
            onAction: () => openVisitFor(friend),
            onDelete: () => deleteFriend(friend),
          }),
        );
      });
      pending.forEach((item) => {
        const peer = item.peer || {};
        const waiting = item.direction === "incoming" ? "等待对方确认" : "等待你确认";
        const token = item.next_token;
        els.list.appendChild(
          makeRow({
            name: peer.display_name || "待确认",
            meta: `${waiting} · 安全码 ${formatSafety(item.safety_code)}`,
            tone: "pending",
            actionLabel: token ? "复制待发码" : "等待",
            actionTitle: token ? "复制这串码，发给对方" : "暂时没有可复制的码",
            actionDisabled: !token,
            onAction: token
              ? () => {
                  if (els.tokenOut) els.tokenOut.value = token;
                  copyText(token);
                }
              : null,
          }),
        );
      });
    }

    if (els.visitFriend) {
      const selected = els.visitFriend.value;
      els.visitFriend.replaceChildren();
      if (!friends.length) {
        const option = document.createElement("option");
        option.value = "";
        option.textContent = "还没有好友";
        els.visitFriend.appendChild(option);
        els.visitFriend.disabled = true;
      } else {
        els.visitFriend.disabled = false;
        friends.forEach((friend) => {
          const option = document.createElement("option");
          option.value = friend.relationship_id;
          option.textContent = (friend.peer && friend.peer.display_name) || "好友";
          els.visitFriend.appendChild(option);
        });
        if (friends.some((friend) => friend.relationship_id === selected)) {
          els.visitFriend.value = selected;
        }
      }
    }

    if (els.visitMemory) {
      els.visitMemory.replaceChildren();
      visits.forEach((visit) => {
        const item = document.createElement("div");
        item.className = "friend-visit-item";
        const meta = document.createElement("div");
        meta.className = "friend-visit-meta";
        const direction = visit.direction === "incoming" ? "收到" : "发出";
        const focusSuffix =
          visit.activity === "focus" ? ` · ${Number(visit.duration_minutes) || 25} 分钟` : "";
        meta.textContent = `${direction} · ${visit.peer_name || "好友"} · ${formatVisitTime(
          visit.created_at,
        )} · ${activityLabel(visit.activity)}${focusSuffix}`;
        const text = document.createElement("div");
        text.className = "friend-visit-text";
        text.textContent =
          visit.text ||
          (visit.activity === "focus"
            ? `一起专注 ${Number(visit.duration_minutes) || 25} 分钟`
            : "（没有留言）");
        item.appendChild(meta);
        item.appendChild(text);
        els.visitMemory.appendChild(item);
      });
    }

    if (els.visitMemoryEmpty) {
      els.visitMemoryEmpty.hidden = visits.length > 0;
    }

    renderFocus(visits);

    if (els.empty) {
      els.empty.hidden = friends.length + pending.length > 0;
    }

    if (els.tokenOut && !els.tokenOut.value && invites.length) {
      const latest = invites[invites.length - 1];
      if (latest && latest.token) els.tokenOut.value = latest.token;
    }
  }

  async function refresh() {
    const data = await api("state");
    render(data);
    return data;
  }

  async function copyText(text, { statusEl = els.status, fallbackEl = els.tokenOut } = {}) {
    if (!text) {
      setStatusEl(statusEl, "还没有可复制的码", "error");
      return;
    }
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(String(text));
        setStatusEl(statusEl, "已复制", "ok");
        return;
      }
    } catch {}
    if (fallbackEl) {
      fallbackEl.focus();
      fallbackEl.select();
    }
    setStatusEl(statusEl, "剪贴板不可用，已选中文本，请手动复制", "error");
  }

  async function createInvite() {
    if (!els.inviteCreate) return;
    els.inviteCreate.disabled = true;
    setStatus("正在生成邀请码…");
    try {
      const data = await api("invite", { method: "POST", body: "{}" });
      if (els.tokenOut) els.tokenOut.value = data.token || "";
      setStatus("邀请码已生成。把它发给朋友；对方回码后粘贴到下面。", "ok");
      await refresh();
    } catch (err) {
      setStatus(err.message, "error");
    } finally {
      els.inviteCreate.disabled = false;
    }
  }

  async function pair() {
    if (!els.pair || !els.tokenIn) return;
    const token = els.tokenIn.value.trim();
    if (!token) {
      setStatus("先粘贴朋友发来的码", "error");
      els.tokenIn.focus();
      return;
    }
    els.pair.disabled = true;
    setStatus("正在配对…");
    try {
      const data = await api("pair", {
        method: "POST",
        body: JSON.stringify({ token }),
      });
      if (data.token && els.tokenOut) els.tokenOut.value = data.token;
      if (data.safety_code) showSafety(data.safety_code);
      setStatus(data.message || "已继续", data.step === "active" ? "ok" : "");
      els.tokenIn.value = "";
      await refresh();
    } catch (err) {
      setStatus(err.message, "error");
    } finally {
      els.pair.disabled = false;
    }
  }

  async function saveName() {
    const name = els.nameInput ? els.nameInput.value.trim() : "";
    if (!name) {
      setHomeStatus("宠物名不能为空", "error");
      if (els.nameInput) els.nameInput.focus();
      return;
    }
    if (els.nameSave) els.nameSave.disabled = true;
    setHomeStatus("正在保存…");
    try {
      await api("profile", { method: "POST", body: JSON.stringify({ display_name: name }) });
      setHomeStatus("宠物名已保存。", "ok");
      await refresh();
    } catch (err) {
      setHomeStatus(err.message, "error");
    } finally {
      if (els.nameSave) els.nameSave.disabled = false;
    }
  }

  async function deleteFriend(friend) {
    if (!friend || !friend.relationship_id) return;
    setHomeStatus("正在删除好友…");
    try {
      await api("relationship/delete", {
        method: "POST",
        body: JSON.stringify({ id: friend.relationship_id }),
      });
      setHomeStatus("已删除好友。对方不会收到通知。", "ok");
      await refresh();
    } catch (err) {
      setHomeStatus(err.message, "error");
    }
  }

  async function createVisit() {
    if (!els.visitCreate) return;
    const relationshipId = els.visitFriend ? els.visitFriend.value : "";
    if (!relationshipId) {
      setVisitStatus("先添加一个好友", "error");
      return;
    }
    const activeChip = document.querySelector("[data-visit-activity].active");
    const activity = activeChip ? activeChip.dataset.visitActivity : "hello";
    const isFocus = activity === "focus";
    const durationMinutes =
      isFocus && els.visitDuration ? Number(els.visitDuration.value) || 25 : undefined;
    const text = els.visitText ? els.visitText.value.trim() : "";
    els.visitCreate.disabled = true;
    setVisitStatus("正在生成串门码…");
    try {
      const data = await api("visit", {
        method: "POST",
        body: JSON.stringify({
          relationship_id: relationshipId,
          activity,
          text,
          duration_minutes: durationMinutes,
        }),
      });
      if (els.visitTokenOut) els.visitTokenOut.value = data.token || "";
      setVisitStatus(
        isFocus
          ? "专注码已生成，先发给朋友；双方到点一起开始。"
          : data.message || "串门码已生成，发给朋友。",
        "ok",
      );
      await refresh();
    } catch (err) {
      setVisitStatus(err.message, "error");
    } finally {
      els.visitCreate.disabled = false;
    }
  }

  async function receiveVisit() {
    if (!els.visitReceive || !els.visitTokenIn) return;
    const token = els.visitTokenIn.value.trim();
    if (!token) {
      setVisitStatus("先粘贴朋友发来的串门码", "error");
      els.visitTokenIn.focus();
      return;
    }
    els.visitReceive.disabled = true;
    setVisitStatus("正在收下…");
    try {
      const data = await api("visit/receive", {
        method: "POST",
        body: JSON.stringify({ token }),
      });
      const visit = data.visit || {};
      const peer = visit.peer_name || "朋友";
      const isFocus = visit.activity === "focus";
      setVisitStatus(
        data.already
          ? data.message || "这串串门码已经收过了。"
          : isFocus
            ? `已加入 ${peer} 的一起专注。`
            : data.message || `收到 ${peer} 的串门。`,
        "ok",
      );
      if (!data.already) {
        els.visitTokenIn.value = "";
        playVisit(peer, visit);
      }
      await refresh();
    } catch (err) {
      setVisitStatus(err.message, "error");
    } finally {
      els.visitReceive.disabled = false;
    }
  }

  function bind() {
    els.btn.addEventListener("click", togglePanel);
    if (els.close) els.close.addEventListener("click", closePanel);
    els.tabs.forEach((tab) => {
      tab.addEventListener("click", () => setTab(tab.dataset.friendTab));
    });
    if (els.add) {
      els.add.addEventListener("click", () => {
        setTab("pair");
        if (els.tokenIn) els.tokenIn.focus();
      });
    }
    if (els.nameSave) els.nameSave.addEventListener("click", saveName);
    if (els.nameInput) {
      els.nameInput.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          saveName();
        }
      });
    }
    if (els.inviteCreate) els.inviteCreate.addEventListener("click", createInvite);
    if (els.pair) els.pair.addEventListener("click", pair);
    if (els.copy) {
      els.copy.addEventListener("click", () => copyText(els.tokenOut ? els.tokenOut.value : ""));
    }
    if (els.visitCreate) els.visitCreate.addEventListener("click", createVisit);
    if (els.visitReceive) els.visitReceive.addEventListener("click", receiveVisit);
    if (els.visitCopy) {
      els.visitCopy.addEventListener("click", () =>
        copyText(els.visitTokenOut ? els.visitTokenOut.value : "", {
          statusEl: els.visitStatus,
          fallbackEl: els.visitTokenOut,
        }),
      );
    }
    if (els.visitActivity) {
      els.visitActivity.addEventListener("click", (event) => {
        const chip = event.target.closest("[data-visit-activity]");
        if (!chip) return;
        els.visitActivity
          .querySelectorAll("[data-visit-activity]")
          .forEach((item) => item.classList.toggle("active", item === chip));
        if (els.visitDuration) {
          els.visitDuration.hidden = chip.dataset.visitActivity !== "focus";
        }
      });
    }
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && document.body.classList.contains("friend-open")) {
        closePanel();
      }
    });
    document.addEventListener("click", (event) => {
      if (!document.body.classList.contains("friend-open")) return;
      if (!event.target || !event.target.closest) return;
      if (event.target.closest("#friend-panel, #friend-btn")) return;
      if (
        event.target.closest(
          "#left-rail, #life-panel, #chat-panel, #chatbar, #bubble, #gallery, #acc-menu, #system-board, #workshop",
        )
      ) {
        closePanel();
      }
    });
    if (window.setInterval) {
      window.setInterval(updateFocusClock, 1000);
    }
    refresh()
      .then(() => {
        focusInitialized = true;
      })
      .catch(showFatal);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bind, { once: true });
  } else {
    bind();
  }
})();