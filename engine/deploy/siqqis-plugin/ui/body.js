/* 硅炁 siqqis community body shell. O-layer projection only; missing != healthy. */
(function () {
  "use strict";

  function text(id, value) {
    var el = document.getElementById(id);
    if (el) el.textContent = value;
  }

  function renderField(id, field) {
    if (!field || field.status === "missing" || field.data == null) {
      text(id, "缺测");
      return;
    }
    if (field.status === "stale") {
      text(id, "陈旧");
      return;
    }
    var data = field.data;
    text(id, typeof data === "object" ? JSON.stringify(data) : String(data));
  }

  function loadBrand() {
    fetch("/api/siqqis/brand", { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (b) {
        if (!b) return;
        text("brand-name", b.product_zh + " " + b.product_en);
        text("brand-tagline", b.tagline_zh);
        document.title = b.product_zh + " " + b.product_en + " · 身体";
      })
      .catch(function () {});
  }

  function loadBody() {
    fetch("/api/siqqis/body", { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (b) {
        if (!b) return;
        var self = b.self || {};
        text("self-state", self.evidence_quality || "缺测");
        var fresh = (self.freshness || {}).tier || "missing";
        text("self-freshness", "鲜度 " + fresh);
        renderField("body-state", b.body);
        renderField("recovery-state", b.recovery);
        renderField("emotion-state", b.emotion);
        var pulse = document.getElementById("pulse");
        if (pulse) pulse.className = "pulse " + fresh;
      })
      .catch(function () {});
  }

  function requestAction(actionType) {
    fetch("/api/siqqis/action/request", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        action_type: actionType,
        intent: "community_body:" + actionType,
        precondition: "community_shell",
        requires_king: actionType === "ask_king"
      })
    })
      .then(function (r) { return r.ok ? r.json() : r.json().then(function (e) { throw new Error(e.detail || r.status); }); })
      .then(function (rec) { text("action-status", "已登记 " + rec.action_id + " · 待验证"); })
      .catch(function (err) { text("action-status", "登记失败：" + err.message); });
  }

  document.addEventListener("DOMContentLoaded", function () {
    loadBrand();
    loadBody();
    setInterval(loadBody, 15000);
    var buttons = document.querySelectorAll("[data-action]");
    for (var i = 0; i < buttons.length; i++) {
      (function (btn) {
        btn.addEventListener("click", function () { requestAction(btn.getAttribute("data-action")); });
      })(buttons[i]);
    }
  });
})();