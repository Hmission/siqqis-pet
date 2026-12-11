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
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "siqqis-social-svc-"));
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

test("双端手动配对：invite -> accept -> confirm -> active", () => {
  const a = mkService("A");
  const b = mkService("B");

  const invite = a.createInvite();
  assert.match(invite.token, /^SIQQIS1\./);

  const accepted = b.pair(invite.token);
  assert.equal(accepted.step, "accept");
  assert.ok(accepted.token);

  const confirmed = a.pair(accepted.token);
  assert.equal(confirmed.step, "confirm");
  assert.equal(confirmed.safety_code, accepted.safety_code);

  const active = b.pair(confirmed.token);
  assert.equal(active.step, "active");
  assert.equal(active.safety_code, accepted.safety_code);

  const af = a.listFriends();
  const bf = b.listFriends();
  assert.equal(af.length, 1);
  assert.equal(bf.length, 1);
  assert.equal(af[0].peer.display_name, "B");
  assert.equal(bf[0].peer.display_name, "A");
  assert.equal(af[0].relationship_id, bf[0].relationship_id);
});

test("不能和自己配对", () => {
  const a = mkService("A");
  const invite = a.createInvite();
  assert.throws(() => a.pair(invite.token), /自己|self/);
});

test("过期邀请被拒绝", () => {
  let t = 1_000;
  const a = mkService("A", () => t);
  const invite = a.createInvite();
  t += 8 * 24 * 60 * 60 * 1000;
  const b = mkService("B", () => t);
  assert.throws(() => b.pair(invite.token), /过期|expired/);
});

test("篡改 token 被拒绝", () => {
  const a = mkService("A");
  const b = mkService("B");
  const invite = a.createInvite();
  const bad = invite.token.slice(0, -4) + "AAAA";
  assert.throws(() => b.pair(bad), /签名|signature|invalid|格式/);
});