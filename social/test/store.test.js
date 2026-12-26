"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { SocialStore } = require("../store");

function tmpDir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "siqqis-social-store-"));
}

test("store: 身份/关系/邀请原子落盘与重载", () => {
  const dir = tmpDir();
  const store = new SocialStore(dir);
  store.init();
  store.setIdentity({ pet_id: "ed25519:x", display_name: "A" });
  store.upsertRelationship({ relationship_id: "r1", state: "pending" });
  store.addPendingInvite({ invite_id: "i1", token: "t1" });
  store.save();

  assert.ok(fs.existsSync(path.join(dir, "state.json")));
  assert.deepEqual(
    fs.readdirSync(dir).filter((name) => name.includes(".tmp-")),
    [],
  );

  const again = new SocialStore(dir);
  again.init();
  assert.equal(again.getIdentity().pet_id, "ed25519:x");
  assert.equal(again.getRelationship("r1").state, "pending");
  assert.equal(again.getPendingInvite("i1").token, "t1");

  again.deleteRelationship("r1");
  again.removePendingInvite("i1");
  again.save();
  assert.equal(again.getRelationship("r1"), undefined);
  assert.equal(again.getPendingInvite("i1"), undefined);
});

test("store: 坏 state 失败关闭", () => {
  const dir = tmpDir();
  fs.writeFileSync(path.join(dir, "state.json"), "{bad", "utf8");
  const store = new SocialStore(dir);
  assert.throws(() => store.init(), /state|JSON|损坏/);
});