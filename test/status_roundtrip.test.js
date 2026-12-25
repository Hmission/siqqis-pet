"use strict";
// writer(hook) → reader(status_projection) 同一套 schema 的 round-trip 冒烟（data-contract-smoke 规则）。
// 真隔离：mkdtemp 临时根 + SIQQIS_ACTIVITY_ROOT 注入，绝不写生产 data 目录；进程枚举用注入假 probe。
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { execFileSync } = require("node:child_process");
const { buildStatus } = require("../apps/pet/status/status_projection.js");
const { loadContract, runtimePaths } = require("../apps/pet/status/activity_reader.js");

const HOOK = path.join(__dirname, "..", "scripts", "hooks", "pet_activity_hook.py");
const REGISTRY = require("../config/platforms.json");

function runHook(root, event, platform) {
  execFileSync("python", [HOOK, event, platform], {
    env: { ...process.env, SIQQIS_ACTIVITY_ROOT: root },
  });
}

test("hook 写 → reader 读：字段齐、类型对、schema 一致", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "petstatus-"));
  try {
    runHook(root, "UserPromptSubmit", "qoder");
    const contract = loadContract();
    const written = runtimePaths(root, contract).activityPath;
    assert.ok(fs.existsSync(written), "hook 未落盘到显式根");
    const doc = JSON.parse(fs.readFileSync(written, "utf8"));
    for (const f of ["platform", "state", "label", "ts"]) assert.ok(f in doc, `缺字段 ${f}`);

    const out = buildStatus({ root, registry: REGISTRY, probe: () => [] });
    assert.strictEqual(out.schema, "siqqis.pet.status.v1");
    const qoder = out.platforms.platforms.find((p) => p.id === "qoder");
    assert.strictEqual(qoder.state, "working");
    assert.strictEqual(qoder.evidence.tier, "T0_hook");
    assert.strictEqual(out.activity.state, "working");
    assert.strictEqual(out.platforms.status, "measured");
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test("hook 两次事件 → 最新态只留最后一条 + 流水两行（事件卡数据源）", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "petstatus-"));
  try {
    runHook(root, "UserPromptSubmit", "deepseek");
    runHook(root, "Stop", "deepseek");
    const contract = loadContract();
    const { activityPath, eventsPath } = runtimePaths(root, contract);
    const latest = JSON.parse(fs.readFileSync(activityPath, "utf8"));
    assert.strictEqual(latest.platform, "deepseek");
    assert.strictEqual(latest.state, "done");
    const rows = fs.readFileSync(eventsPath, "utf8").split(/\r?\n/).filter(Boolean).map((l) => JSON.parse(l));
    assert.strictEqual(rows.length, 2);
    assert.ok(rows.every((r) => r.platform === "deepseek"));

    const out = buildStatus({ root, registry: REGISTRY, probe: () => [] });
    const ds = out.platforms.platforms.find((p) => p.id === "deepseek");
    assert.deepStrictEqual(ds.events.map((e) => e.event), ["UserPromptSubmit", "Stop"]);
    assert.strictEqual(ds.events[ds.events.length - 1].state, "done");
    assert.ok(out.events.recent.some((e) => e.platform === "deepseek" && e.kind === "Stop"));
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test("阶段播报：PermissionRequest → waiting（不得被 t0_state_map 压成 idle）", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "petstatus-"));
  try {
    runHook(root, "PermissionRequest", "qoder");
    const out = buildStatus({ root, registry: REGISTRY, probe: () => [] });
    const qoder = out.platforms.platforms.find((p) => p.id === "qoder");
    assert.strictEqual(qoder.state, "waiting", "等你确认阶段丢失（waiting 被映射成 idle）");
    assert.strictEqual(out.activity.state, "waiting");
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test("回合内心跳：PostToolUse → working（长任务中途不掉线）", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "petstatus-"));
  try {
    runHook(root, "PostToolUse", "qoder");
    const out = buildStatus({ root, registry: REGISTRY, probe: () => [] });
    const qoder = out.platforms.platforms.find((p) => p.id === "qoder");
    assert.strictEqual(qoder.state, "working");
    assert.strictEqual(qoder.evidence.tier, "T0_hook");
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test("分状态保鲜：working 200s 仍采信，done 200s 已过期", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "petstatus-"));
  try {
    const contract = loadContract();
    const { activityPath } = runtimePaths(root, contract);
    fs.mkdirSync(path.dirname(activityPath), { recursive: true });
    const write = (state) =>
      fs.writeFileSync(
        activityPath,
        JSON.stringify({
          platform: "qoder",
          state,
          label: state === "done" ? "Stop" : "UserPromptSubmit",
          ts: new Date(Date.now() - 200000).toISOString(),
        }),
        "utf8",
      );

    write("working");
    const live = buildStatus({ root, registry: REGISTRY, probe: () => [] });
    assert.strictEqual(live.platforms.platforms.find((p) => p.id === "qoder").state, "working");

    write("done");
    const stale = buildStatus({ root, registry: REGISTRY, probe: () => [] });
    assert.notStrictEqual(stale.platforms.platforms.find((p) => p.id === "qoder").state, "done");
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test("F9：未登记/未启用平台不占槽位，但其事件仍进 events.recent", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "petstatus-"));
  try {
    // workbuddy 在注册表里 enabled:false → 不占槽位；事件仍须可见。
    runHook(root, "Stop", "workbuddy");
    const out = buildStatus({ root, registry: REGISTRY, probe: () => [] });
    assert.ok(!out.platforms.platforms.some((p) => p.id === "workbuddy"), "未启用平台不该占槽位");
    assert.ok(out.events.recent.some((e) => e.platform === "workbuddy"), "未登记平台事件被静默丢弃（F9 回归）");
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test("详细消息日志：PostToolUseFailure 落盘工具/会话/错误摘要并脱敏", () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "petstatus-"));
  try {
    const payload = {
      session_id: "sess-test",
      cwd: "F:/SIQQIS_CORE",
      tool_name: "Bash",
      tool_input: { command: "curl --token=secret1234" },
      error: "Authorization: Bearer abcdef123456789",
    };
    execFileSync("python", [HOOK, "PostToolUseFailure", "qoder"], {
      env: { ...process.env, SIQQIS_ACTIVITY_ROOT: root },
      input: JSON.stringify(payload),
      encoding: "utf8",
    });
    const messages = path.join(root, "data", "runtime", "pet_activity_messages.jsonl");
    assert.ok(fs.existsSync(messages), "详细消息日志未落盘");
    const rec = JSON.parse(fs.readFileSync(messages, "utf8").trim().split(/\r?\n/).pop());
    assert.strictEqual(rec.schema, "siqqis.pet.activity_message.v1");
    assert.strictEqual(rec.platform, "qoder");
    assert.strictEqual(rec.event, "PostToolUseFailure");
    assert.strictEqual(rec.state, "error");
    assert.strictEqual(rec.message, "出错了");
    assert.strictEqual(rec.is_error, true);
    assert.strictEqual(rec.tool, "Bash");
    assert.strictEqual(rec.session_id, "sess-test");
    assert.ok(!JSON.stringify(rec).includes("secret1234"), "命令行凭据未脱敏");
    assert.ok(!JSON.stringify(rec).includes("abcdef123456789"), "错误摘要凭据未脱敏");
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});