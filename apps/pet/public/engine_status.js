/* 引擎（大脑）状态：让"我有没有大脑"成为用户看得见的一句话。
 *
 * 三条纪律：
 *  1. 首载静默——第一轮只记状态，不弹气泡（与既有通知预算一致）。
 *  2. 只在**变差**时打扰（live/weak → alert），恢复时不喧哗。
 *  3. 缺引擎不是错误，是事实；文案要说清"你现在能做什么、怎么补"。
 */
(function () {
  "use strict";
  var chip = document.getElementById("engine-chip");
  if (!chip) return;

  var POLL_MS = 20000;
  var firstPoll = true;
  var lastTone = null;

  var TONES = { running: "live", external: "live", starting: "weak", stopped: "offline" };

  function toneOf(state) {
    return TONES[state] || "alert";
  }

  function humanize(st) {
    var state = st.state || "absent";
    if (state === "running") return "大脑在线（我起的" + (st.pid ? "，pid " + st.pid : "") + "）";
    if (state === "external") return "大脑在线（复用已有实例，端口 " + (st.port || "-") + "）";
    if (state === "starting") return "大脑正在启动…";
    if (state === "degraded") return "大脑端口通了，但健康检查没过";
    if (state === "crashed") return "大脑崩溃了：" + (st.error || "未知原因");
    if (state === "stopped") return "大脑已停止";
    return "大脑未安装：" + (st.error || st.engine_root || "找不到引擎目录");
  }

  function detail(st) {
    var lines = [humanize(st)];
    if (st.state === "absent") {
      lines.push("现在还能：聊天外壳、共振、皮肤动作。");
      lines.push("不能：记忆、门禁、上下文感知。");
      lines.push("补法：python scripts/install.py");
    } else if (toneOf(st.state) === "alert") {
      lines.push("启动：npm run launch:engine");
    }
    if (st.port) lines.push("端口 " + st.port);
    if (st.error && toneOf(st.state) !== "alert") lines.push(st.error);
    return lines.join("\n");
  }

  function render(st) {
    var tone = toneOf(st.state);
    chip.dataset.tone = tone;
    chip.textContent = tone === "live" ? "脑" : tone === "weak" ? "脑…" : "脑!";
    chip.title = humanize(st);
    return tone;
  }

  function poll() {
    fetch("/api/engine/status", { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        var st = (data && data.engine) || { state: "absent" };
        var tone = render(st);
        // 首载静默；只在变差时打扰
        if (!firstPoll && tone === "alert" && lastTone !== "alert" && window.__petBubble) {
          window.__petBubble(
            st.state === "absent"
              ? "我还没有大脑（引擎未安装）。装好之后，我才记得住你。"
              : "我的大脑没连上，现在只能做最简单的事。点侧栏「脑!」看怎么修。",
            { mini: false }
          );
        }
        lastTone = tone;
        firstPoll = false;
      })
      .catch(function () {
        chip.dataset.tone = "alert";
        chip.textContent = "脑!";
        chip.title = "本机服务未响应";
        lastTone = "alert";
        firstPoll = false;
      });
  }

  chip.addEventListener("click", function () {
    fetch("/api/engine/status", { cache: "no-store" })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        var st = (data && data.engine) || { state: "absent" };
        render(st);
        if (window.__petBubble) window.__petBubble(detail(st), { mini: false });
      })
      .catch(function () {
        if (window.__petBubble) window.__petBubble("连不上本机服务，请检查桌宠是否正常运行。", { mini: false });
      });
  });

  poll();
  setInterval(poll, POLL_MS);
})();