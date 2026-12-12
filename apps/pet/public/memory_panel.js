/* 记忆面板（K3–K6）：按能力位渲染，能力缺失不报错。
 *
 * 纪律：
 *  - 首屏读 /api/engine/capabilities，决定哪几个 tab 可用；
 *  - 不可用的 tab 显示"此能力未接入"，不是错误；
 *  - 空态用服务端给的 empty_message_cn，没有才用兜底文案。
 */
(function () {
  "use strict";
  var panel = document.getElementById("memory-panel");
  var railBtn = document.getElementById("rail-memory");
  var closeBtn = document.getElementById("memory-panel-close");
  var tabsEl = document.getElementById("memory-tabs");
  var bodyEl = document.getElementById("memory-body");
  var statusEl = document.getElementById("memory-status");
  if (!panel || !railBtn || !closeBtn || !tabsEl || !bodyEl) return;

  var TABS = [
    { id: "recent", label: "近事", cap: "session", url: "/api/engine/memory/session" },
    { id: "gain", label: "认知", cap: "gain", url: "/api/engine/memory/gain" },
    { id: "relations", label: "关系", cap: "relations", url: "/api/engine/relations" },
    { id: "recall", label: "回忆", cap: "recall", url: "/api/engine/memory/recall" },
  ];

  var caps = { session: false, gain: false, recall: false, relations: true };
  var engineState = "absent";
  var active = "recent";
  var open = false;

  function api(path) {
    return fetch(path, { cache: "no-store" }).then(function (r) {
      return r.json();
    });
  }

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = String(text);
    return n;
  }

  function renderTabs() {
    tabsEl.replaceChildren();
    TABS.forEach(function (t) {
      var b = el("button", "memory-tab", t.label);
      b.type = "button";
      b.dataset.tab = t.id;
      if (t.id === active) b.classList.add("active");
      if (!caps[t.cap]) {
        b.classList.add("dim");
        b.title = "此能力未接入";
      }
      b.addEventListener("click", function () {
        active = t.id;
        renderTabs();
        load();
      });
      tabsEl.appendChild(b);
    });
  }

  function renderNotice(text, tone) {
    bodyEl.replaceChildren();
    var box = el("div", "memory-notice", text);
    if (tone) box.dataset.tone = tone;
    bodyEl.appendChild(box);
  }

  function renderEmpty(text) {
    var box = el("div", "memory-empty", text);
    bodyEl.appendChild(box);
  }

  function renderRecent(data) {
    bodyEl.replaceChildren();
    var entries = (data && data.entries) || [];
    if (!entries.length) {
      renderEmpty((data && data.empty_message_cn) || "还没有记录。等我和你一起做点事，这里会开始长。");
      return;
    }
    entries.forEach(function (e) {
      var row = el("div", "memory-row");
      row.appendChild(el("span", "memory-row-ts", (e.ts || "").replace("T", " ").slice(5, 16) || "—"));
      row.appendChild(el("span", "memory-row-count", (e.count || 1) + " 条"));
      row.appendChild(el("span", "memory-row-title", e.title || "（无摘要）"));
      bodyEl.appendChild(row);
    });
  }

  function renderGain(data) {
    bodyEl.replaceChildren();
    if (!data || !data.has_notes) {
      renderEmpty((data && data.empty_message_cn) || "还没有认知沉淀。做完一件事后回来看看。");
      return;
    }
    var head = el("div", "memory-gauges");
    head.appendChild(el("span", "memory-gauge", "沉淀 " + (data.note_count || 0) + " 条"));
    if (typeof data.clarity_score === "number") {
      head.appendChild(el("span", "memory-gauge", "清晰度 " + Math.round(data.clarity_score * 100) + "%"));
    }
    bodyEl.appendChild(head);
    if (data.latest_note) {
      var note = el("div", "memory-note", data.latest_note);
      bodyEl.appendChild(note);
    }
  }

  function renderRelations(data) {
    bodyEl.replaceChildren();
    var rows = (data && data.traces) || [];
    if (!rows.length) {
      renderEmpty((data && data.empty_message_cn) || "还没有朋友。摇一摇试试。");
      return;
    }
    rows.forEach(function (t) {
      var row = el("div", "memory-row");
      row.appendChild(el("span", "memory-row-ts", (t.created_at || t.ts || "").slice(5, 16) || "—"));
      row.appendChild(el("span", "memory-row-title", t.object_type || t.kind || "痕迹"));
      bodyEl.appendChild(row);
    });
  }

  function renderRecall(data) {
    bodyEl.replaceChildren();
    var box = el("div", "memory-search");
    var input = el("input", "memory-search-input");
    input.type = "search";
    input.placeholder = "问我以前的事…";
    var btn = el("button", "memory-search-btn", "找");
    btn.type = "button";
    function run() {
      var q = input.value.trim();
      if (!q) return;
      renderNotice("查找中…", "dim");
      api("/api/engine/memory/recall?q=" + encodeURIComponent(q))
        .then(function (d) { paintRecall(d); })
        .catch(function () { renderNotice("查找失败。", "warn"); });
    }
    btn.addEventListener("click", run);
    input.addEventListener("keydown", function (e) { if (e.key === "Enter") run(); });
    box.appendChild(input);
    box.appendChild(btn);
    bodyEl.appendChild(box);
    var list = el("div", "memory-recall-list");
    bodyEl.appendChild(list);
    paintRecall(data, list);
  }

  function paintRecall(data, list) {
    var target = list || bodyEl.querySelector(".memory-recall-list");
    if (!target) return;
    target.replaceChildren();
    var hits = (data && data.hits) || [];
    if (!hits.length) {
      target.appendChild(
        el("div", "memory-empty", (data && data.empty_message_cn) || "我还没学会长期记忆。")
      );
      return;
    }
    hits.forEach(function (h) {
      var row = el("div", "memory-row");
      row.appendChild(el("span", "memory-row-ts", (h.ts || h.created_at || "").slice(5, 16) || "—"));
      row.appendChild(el("span", "memory-row-title", h.title || h.text || "（无摘要）"));
      target.appendChild(row);
    });
  }

  function load() {
    var tab = TABS.filter(function (t) { return t.id === active; })[0];
    if (!tab) return;
    if (!caps[tab.cap]) {
      renderNotice(
        tab.cap === "relations"
          ? "关系数据还没准备好。"
          : "此能力未接入（引擎当前不提供）。",
        "dim"
      );
      return;
    }
    renderNotice("读取中…", "dim");
    api(tab.url)
      .then(function (data) {
        if (!data || data.ok === false) {
          var why = data && data.code === "engine_unavailable"
            ? "引擎未连接（" + (data.state || "absent") + "）"
            : (data && data.hint) || "读取失败";
          renderNotice(why, "warn");
          return;
        }
        if (active === "recent") renderRecent(data);
        else if (active === "recall") renderRecall(data);
        else if (active === "gain") renderGain(data);
        else renderRelations(data);
      })
      .catch(function () {
        renderNotice("连不上本机服务。", "warn");
      });
  }

  function refreshCaps() {
    return api("/api/engine/capabilities")
      .then(function (data) {
        caps = (data && data.memory) || caps;
        engineState = (data && data.engine && data.engine.state) || "absent";
        if (statusEl) {
          var up = engineState === "running" || engineState === "external";
          statusEl.textContent = up ? "引擎在线" : "引擎未连接";
          statusEl.dataset.tone = up ? "ok" : "warn";
        }
      })
      .catch(function () {
        caps = { session: false, gain: false, recall: false, relations: true };
        if (statusEl) {
          statusEl.textContent = "引擎未连接";
          statusEl.dataset.tone = "warn";
        }
      });
  }

  function show() {
    if (open) return;
    open = true;
    document.body.classList.add("memory-active");
    // 与既有浮层互斥：先关掉别的
    ["life-panel-close", "resonance-panel-close"].forEach(function (id) {
      var b = document.getElementById(id);
      if (b && b.offsetParent !== null) b.click();
    });
    refreshCaps().then(function () {
      renderTabs();
      load();
    });
  }

  function hide() {
    open = false;
    document.body.classList.remove("memory-active");
  }

  railBtn.addEventListener("click", function () {
    if (open) hide();
    else show();
  });
  closeBtn.addEventListener("click", hide);
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && open) hide();
  });

  // 只读能力位，不预埋任何"以后改 UI"的适配层
  window.__memoryPanel = { refreshCaps: refreshCaps, show: show, hide: hide };
})();