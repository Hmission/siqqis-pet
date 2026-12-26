"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { SocialService } = require("../service");

const secretBox = {
  encrypt: (text) => Buffer.from(String(text), "utf8").toString("base64"),
  decrypt: (b64) => Buffer.from(String(b64), "base64").toString("utf8"),
};

function mkService(name, now = () => Date.now()) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "siqqis-visit-"));
  const service = new SocialService({
    baseDir: dir,
    secretBox,
    displayName: name,
    avatarPack: `pack-${name}`,
    now,
  });
  service.init();
  return service;
}

function pair(a, b) {
  const invite = a.createInvite();
  const accepted = b.pair(invite.token);
  const confirmed = a.pair(accepted.token);
  b.pair(confirmed.token);
  return a.listFriends()[0];
}

test("visit: A -> B 加密串门可收下且进纪念", () => {
  const a = mkService("A");
  const b = mkService("B");
  const rel = pair(a, b);
  const outgoing = a.createVisit({
    relationshipId: rel.relationship_id,
    activity: "tea",
    text: "来喝茶",
  });
  assert.match(outgoing.token, /^SIQQIS2\./);
  const received = b.receiveVisit({ token: outgoing.token });
  assert.equal(received.step, "received");
  assert.equal(received.already, false);
  assert.equal(received.visit.text, "来喝茶");
  assert.equal(received.visit.activity, "tea");
  assert.equal(received.visit.peer_name, "A");

  const aState = a.getState();
  const bState = b.getState();
  assert.equal(aState.visits.length, 1);
  assert.equal(bState.visits.length, 1);
  assert.equal(aState.visits[0].direction, "outgoing");
  assert.equal(bState.visits[0].direction, "incoming");
  assert.equal(bState.visits[0].text, "来喝茶");
});

test("visit: 重放不重复入账", () => {
  const a = mkService("A");
  const b = mkService("B");
  const rel = pair(a, b);
  const outgoing = a.createVisit({ relationshipId: rel.relationship_id, activity: "hello", text: "路过" });
  const first = b.receiveVisit({ token: outgoing.token });
  const second = b.receiveVisit({ token: outgoing.token });
  assert.equal(first.already, false);
  assert.equal(second.already, true);
  assert.equal(b.getState().visits.length, 1);
});

test("visit: 篡改 token 被拒绝", () => {
  const a = mkService("A");
  const b = mkService("B");
  const rel = pair(a, b);
  const outgoing = a.createVisit({ relationshipId: rel.relationship_id, activity: "gift", text: "送你" });
  const bad = outgoing.token.slice(0, -4) + "AAAA";
  assert.throws(() => b.receiveVisit({ token: bad }), /签名|invalid|解密|格式|token/);
});

test("visit: 第三方不能收", () => {
  const a = mkService("A");
  const b = mkService("B");
  const c = mkService("C");
  const rel = pair(a, b);
  const outgoing = a.createVisit({ relationshipId: rel.relationship_id, activity: "tea", text: "来喝茶" });
  assert.throws(() => c.receiveVisit({ token: outgoing.token }), /好友|relationship|找不到/);
});

test("visit: 只能给 active 好友发", () => {
  const a = mkService("A");
  assert.throws(
    () => a.createVisit({ relationshipId: "missing", activity: "tea", text: "x" }),
    /好友|relationship|找不到|active/,
  );
});

test("focus: 一起专注带时长/开始时间，可收下", () => {
  const a = mkService("A");
  const b = mkService("B");
  const rel = pair(a, b);
  const out = a.createVisit({
    relationshipId: rel.relationship_id,
    activity: "focus",
    durationMinutes: 25,
    text: "一起写代码",
  });
  assert.equal(out.visit.activity, "focus");
  assert.equal(out.visit.duration_minutes, 25);
  assert.ok(out.visit.start_at);
  const start = Date.parse(out.visit.start_at);
  assert.ok(start > Date.now());
  const received = b.receiveVisit({ token: out.token });
  assert.equal(received.visit.activity, "focus");
  assert.equal(received.visit.duration_minutes, 25);
  assert.equal(received.visit.start_at, out.visit.start_at);
  assert.equal(b.getState().visits[0].activity, "focus");
});

test("focus: 时长只接受 25/45，非法值回落 25", () => {
  const a = mkService("A");
  const b = mkService("B");
  const rel = pair(a, b);
  const out = a.createVisit({
    relationshipId: rel.relationship_id,
    activity: "focus",
    durationMinutes: 10,
    text: "",
  });
  assert.equal(out.visit.duration_minutes, 25);
});