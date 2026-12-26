"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const { createIdentity, unlockIdentity, publicIdentity } = require("../identity");

const secretBox = {
  encrypt: (text) => Buffer.from(String(text), "utf8").toString("base64"),
  decrypt: (b64) => Buffer.from(String(b64), "base64").toString("utf8"),
};

test("createIdentity: 生成 Ed25519 + X25519，私钥不落明文", () => {
  const identity = createIdentity({ displayName: "硅炁", avatarPack: "pack-a", secretBox });
  assert.equal(identity.schema, "siqqis.pet.identity.v1");
  assert.match(identity.pet_id, /^ed25519:/);
  assert.ok(identity.signing_public_key);
  assert.ok(identity.exchange_public_key);
  assert.ok(identity.encrypted_private_keys);
  assert.equal(identity.display_name, "硅炁");
  assert.equal(identity.avatar_pack, "pack-a");
  assert.equal(identity.show_presence, false);
  assert.ok(!identity.encrypted_private_keys.includes("BEGIN PRIVATE KEY"));
});

test("unlockIdentity: 能签能验", () => {
  const identity = createIdentity({ displayName: "A", avatarPack: "p", secretBox });
  const keys = unlockIdentity(identity, secretBox);
  const msg = Buffer.from("hello-siqqis", "utf8");
  const sig = crypto.sign(null, msg, keys.signingPrivateKey);
  assert.equal(crypto.verify(null, msg, keys.signingPublicKey, sig), true);
});

test("publicIdentity: 不暴露加密私钥", () => {
  const identity = createIdentity({ displayName: "A", avatarPack: "p", secretBox });
  const pub = publicIdentity(identity);
  assert.equal(pub.encrypted_private_keys, undefined);
  assert.equal(pub.pet_id, identity.pet_id);
  assert.equal(pub.display_name, "A");
});