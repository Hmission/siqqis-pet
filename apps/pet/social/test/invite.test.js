"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { createIdentity, unlockIdentity } = require("../identity");
const {
  createInvite,
  parseInvite,
  createAccept,
  parseAccept,
  createConfirm,
  parseConfirm,
  parseToken,
} = require("../invite");

const secretBox = {
  encrypt: (text) => Buffer.from(String(text), "utf8").toString("base64"),
  decrypt: (b64) => Buffer.from(String(b64), "base64").toString("utf8"),
};

function mk(name) {
  const identity = createIdentity({ displayName: name, avatarPack: `pack-${name}`, secretBox });
  return { identity, keys: unlockIdentity(identity, secretBox) };
}

test("invite -> accept -> confirm：两端安全码/关系 ID 一致", () => {
  const A = mk("A");
  const B = mk("B");
  const { token: inviteToken, invite } = createInvite({
    identity: A.identity,
    keys: A.keys,
    now: 1_000,
    ttlMs: 10_000,
  });
  assert.match(inviteToken, /^SIQQIS1\./);
  const parsedInvite = parseInvite(inviteToken, { now: 2_000 });
  assert.equal(parsedInvite.payload.invite_id, invite.invite_id);
  assert.equal(parsedInvite.payload.from, A.identity.pet_id);

  const accepted = createAccept({
    invite: parsedInvite.payload,
    identity: B.identity,
    keys: B.keys,
    now: 3_000,
  });
  const parsedAccept = parseAccept(accepted.token, { invite: parsedInvite.payload, now: 4_000 });
  assert.equal(parsedAccept.payload.from, B.identity.pet_id);
  assert.equal(parsedAccept.safety_code, accepted.safety_code);
  assert.equal(parsedAccept.relationship_id, accepted.relationship_id);

  const confirmed = createConfirm({
    invite: parsedInvite.payload,
    accept: parsedAccept.payload,
    identity: A.identity,
    keys: A.keys,
    now: 5_000,
  });
  const parsedConfirm = parseConfirm(confirmed.token, {
    invite: parsedInvite.payload,
    accept: parsedAccept.payload,
    now: 6_000,
  });
  assert.equal(parsedConfirm.payload.from, A.identity.pet_id);
  assert.equal(confirmed.safety_code, accepted.safety_code);
  assert.equal(confirmed.relationship_id, accepted.relationship_id);
});

test("过期邀请被拒绝", () => {
  const A = mk("A");
  const { token } = createInvite({ identity: A.identity, keys: A.keys, now: 1_000, ttlMs: 10_000 });
  assert.throws(() => parseInvite(token, { now: 20_000 }), /过期|expired/);
});

test("篡改邀请被拒绝", () => {
  const A = mk("A");
  const { token } = createInvite({ identity: A.identity, keys: A.keys, now: 1_000, ttlMs: 10_000 });
  const bad = token.slice(0, -4) + "AAAA";
  assert.throws(() => parseInvite(bad, { now: 2_000 }), /签名|signature|invalid|格式/);
});

test("parseToken 能识别 kind", () => {
  const A = mk("A");
  const { token } = createInvite({ identity: A.identity, keys: A.keys, now: 1_000, ttlMs: 10_000 });
  const parsed = parseToken(token);
  assert.equal(parsed.kind, "invite");
  assert.equal(parsed.payload.from, A.identity.pet_id);
});