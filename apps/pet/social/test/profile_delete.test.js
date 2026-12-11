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

function mkService(name) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "siqqis-profile-"));
  const service = new SocialService({
    baseDir: dir,
    secretBox,
    displayName: name,
    avatarPack: `pack-${name}`,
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

test("profile: 改名后 state 与新邀请都使用新名字", () => {
  const a = mkService("A");
  const updated = a.updateProfile({ displayName: "小银" });
  assert.equal(updated.display_name, "小银");
  assert.equal(a.getState().identity.display_name, "小银");
  const invite = a.createInvite();
  const parsed = JSON.parse(Buffer.from(invite.token.slice("SIQQIS1.".length), "base64url").toString("utf8"));
  assert.equal(parsed.payload.display_name, "小银");
});

test("delete: 本地删除好友后对方仍在，但来访被拒绝", () => {
  const a = mkService("A");
  const b = mkService("B");
  const rel = pair(a, b);
  const bRel = b.listFriends()[0];
  assert.equal(a.listFriends().length, 1);
  assert.equal(b.listFriends().length, 1);

  a.deleteRelationship(rel.relationship_id);
  assert.equal(a.listFriends().length, 0);
  assert.equal(b.listFriends().length, 1);

  const visit = b.createVisit({
    relationshipId: bRel.relationship_id,
    activity: "tea",
    text: "还在吗",
  });
  assert.throws(() => a.receiveVisit({ token: visit.token }), /好友|relationship|找不到/);
});

test("delete: 重复删除幂等", () => {
  const a = mkService("A");
  const b = mkService("B");
  const rel = pair(a, b);
  assert.deepEqual(a.deleteRelationship(rel.relationship_id), { ok: true });
  assert.deepEqual(a.deleteRelationship(rel.relationship_id), { ok: true });
  assert.equal(a.listFriends().length, 0);
});