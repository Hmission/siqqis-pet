"use strict";
// 具身桥 W6 契约测试：对话参数校验/净化（buildChatPayload）——有界、白名单、不信任渲染层入参。

const test = require("node:test");
const assert = require("node:assert/strict");

const bridge = require("../apps/pet/embodiment/embodiment_bridge.js");

test("buildChatPayload：合法入参 trim + 透传 history/session_id", () => {
  const built = bridge.buildChatPayload({
    message: "  在吗  ",
    history: [
      { role: "user", content: "上一句" },
      { role: "assistant", content: "上一答" },
    ],
    session_id: "sess-1",
  });
  assert.equal(built.ok, true);
  assert.deepEqual(built.payload, {
    message: "在吗",
    history: [
      { role: "user", content: "上一句" },
      { role: "assistant", content: "上一答" },
    ],
    session_id: "sess-1",
  });
});

test("buildChatPayload：空消息 / 超 4000 字 / 非法 session_id → 明确拒绝", () => {
  assert.deepEqual(bridge.buildChatPayload({ message: "   " }), { ok: false, reason: "empty_message" });
  assert.deepEqual(bridge.buildChatPayload({}), { ok: false, reason: "empty_message" });
  assert.deepEqual(bridge.buildChatPayload({ message: "x".repeat(4001) }), { ok: false, reason: "message_too_long" });
  assert.equal(bridge.buildChatPayload({ message: "x".repeat(4000) }).ok, true);
  for (const bad of ["../etc", "a b", "x".repeat(81), "sess/1", "sess;1"]) {
    assert.deepEqual(bridge.buildChatPayload({ message: "hi", session_id: bad }), { ok: false, reason: "invalid_session_id" }, bad);
  }
  assert.equal(bridge.buildChatPayload({ message: "hi", session_id: "" }).ok, true);
  assert.equal(bridge.buildChatPayload({ message: "hi", session_id: "chat_20261223:01" }).ok, true);
});

test("buildChatPayload：history 净化（坏角色/空内容丢弃、超长截断、最多 24 条保留最近）", () => {
  const many = [];
  for (let i = 0; i < 30; i += 1) many.push({ role: i % 2 === 0 ? "user" : "assistant", content: `m${i}` });
  const built = bridge.buildChatPayload({
    message: "hi",
    history: [
      ...many,
      { role: "system", content: "不应进入" },
      { role: "user", content: "   " },
      "not-an-object",
      { role: "assistant", content: "a".repeat(5000) },
    ],
  });
  assert.equal(built.ok, true);
  assert.equal(built.payload.history.length, 24);
  assert.equal(built.payload.history[0].content, "m7", "过滤坏项后保留最近 24 条有效记录");
  assert.equal(built.payload.history[23].role, "assistant");
  assert.equal(built.payload.history[23].content.length, 4000, "超长内容截到 4000");
  assert.equal(built.payload.history.some((m) => m.role === "system"), false);
});

test("buildChatPayload：history 非数组 / 整体非对象 → 安全降级为空历史", () => {
  const a = bridge.buildChatPayload({ message: "hi", history: "oops" });
  assert.equal(a.ok, true);
  assert.deepEqual(a.payload.history, []);
  const b = bridge.buildChatPayload(null);
  assert.deepEqual(b, { ok: false, reason: "empty_message" });
  const c = bridge.buildChatPayload({ message: "hi", history: [{ role: "user" }, { content: "x" }] });
  assert.deepEqual(c.payload.history, []);
});
