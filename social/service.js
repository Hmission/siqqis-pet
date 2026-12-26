"use strict";

const { SocialError } = require("./errors");
const { createIdentity, unlockIdentity, publicIdentity } = require("./identity");
const {
  createInvite,
  parseInvite,
  createAccept,
  parseAccept,
  createConfirm,
  parseConfirm,
  parseToken,
} = require("./invite");
const { SocialStore } = require("./store");
const {
  createVisitToken,
  parseVisitEnvelope,
  parseVisitToken,
  cleanVisitActivity,
} = require("./envelope");

const RELATIONSHIP_SCHEMA = "siqqis.pet.relationship.v1";
const VISIT_LIMIT = 30;

class SocialService {
  constructor({
    baseDir,
    secretBox,
    displayName = "硅炁",
    avatarPack = "ai-20261208-arm-skel",
    now = () => Date.now(),
    focusGraceMs = 2 * 60 * 1000,
  } = {}) {
    if (!baseDir) throw new SocialError("store_dir_missing", "社交数据目录未配置", 500);
    if (!secretBox) throw new SocialError("secret_box_missing", "系统密钥库适配器不可用", 500);
    this.baseDir = baseDir;
    this.secretBox = secretBox;
    this.displayName = displayName;
    this.avatarPack = avatarPack;
    this.now = now;
    this.focusGraceMs = Math.max(1000, Number(focusGraceMs) || 2 * 60 * 1000);
    this.store = null;
    this.identity = null;
    this.keys = null;
  }

  init() {
    this.store = new SocialStore(this.baseDir);
    this.store.init();
    this.identity = this.store.getIdentity();
    if (!this.identity) {
      this.identity = createIdentity({
        displayName: this.displayName,
        avatarPack: this.avatarPack,
        secretBox: this.secretBox,
        now: this.now(),
      });
      this.store.setIdentity(this.identity);
      this.store.save();
    }
    this.keys = unlockIdentity(this.identity, this.secretBox);
    return this;
  }

  publicIdentity() {
    return publicIdentity(this.identity);
  }

  updateProfile({ displayName, avatarPack } = {}) {
    if (displayName !== undefined) {
      this.identity.display_name = String(displayName || "").trim().slice(0, 40) || this.identity.display_name;
    }
    if (avatarPack !== undefined) {
      this.identity.avatar_pack = String(avatarPack || "").trim().slice(0, 120) || this.identity.avatar_pack;
    }
    this.store.setIdentity(this.identity);
    this.store.save();
    return this.publicIdentity();
  }

  createInvite() {
    const { token, invite } = createInvite({
      identity: this.identity,
      keys: this.keys,
      now: this.now(),
    });
    this.store.addPendingInvite({
      invite_id: invite.invite_id,
      token,
      invite,
      created_at: invite.issued_at,
      expires_at: invite.expires_at,
    });
    this.store.save();
    return { token, invite_id: invite.invite_id, expires_at: invite.expires_at };
  }

  pair(token) {
    const parsed = parseToken(token);
    if (parsed.kind === "invite") return this.acceptInvite(token);
    if (parsed.kind === "accept") return this.confirmAccept(token);
    if (parsed.kind === "confirm") return this.completeConfirm(token);
    throw new SocialError("invalid_token", "未知的邀请码类型", 400);
  }

  acceptInvite(token) {
    const { payload: invite } = parseInvite(token, { now: this.now() });
    if (invite.from === this.identity.pet_id) {
      throw new SocialError("self_pair", "不能和自己配对（self）", 400);
    }
    const existingActive = this.store
      .listRelationships()
      .find((item) => item.state === "active" && item.peer && item.peer.pet_id === invite.from);
    if (existingActive) {
      throw new SocialError("already_friends", "你们已经是好友", 409);
    }
    const accepted = createAccept({
      invite,
      identity: this.identity,
      keys: this.keys,
      now: this.now(),
    });
    const relationship = {
      schema: RELATIONSHIP_SCHEMA,
      relationship_id: accepted.relationship_id,
      peer: {
        pet_id: invite.from,
        signing_public_key: invite.signing_public_key,
        exchange_public_key: invite.exchange_public_key,
        display_name: invite.display_name,
        avatar_pack: invite.avatar_pack,
      },
      state: "pending",
      direction: "incoming",
      created_at: new Date(this.now()).toISOString(),
      safety_code: accepted.safety_code,
      invite_id: invite.invite_id,
      pending_token: accepted.token,
      pending_token_kind: "accept",
      handshake: { invite, accept: accepted.accept },
    };
    this.store.upsertRelationship(relationship);
    this.store.save();
    return {
      step: "accept",
      token: accepted.token,
      safety_code: accepted.safety_code,
      relationship: this.publicRelationship(relationship),
      message: "接受码已生成。把它发回给发起方，并核对双方安全码。",
    };
  }

  confirmAccept(token) {
    const parsed = parseToken(token);
    if (parsed.kind !== "accept") {
      throw new SocialError("invalid_token", "这不是接受码（not an accept）", 400);
    }
    const acceptPayload = parsed.payload;
    const pending = this.store.getPendingInvite(acceptPayload.invite_id);
    if (!pending) {
      const existingActive = this.store
        .listRelationships()
        .find((item) => item.state === "active" && item.peer && item.peer.pet_id === acceptPayload.from);
      if (existingActive) {
        return {
          step: "active",
          token: null,
          safety_code: existingActive.safety_code,
          relationship: this.publicRelationship(existingActive),
          message: "配对已完成。",
        };
      }
      throw new SocialError("invite_not_found", "找不到对应的邀请，可能已过期或已确认", 404);
    }
    const { payload: accept } = parseAccept(token, { invite: pending.invite, now: this.now() });
    const confirmed = createConfirm({
      invite: pending.invite,
      accept,
      identity: this.identity,
      keys: this.keys,
      now: this.now(),
    });
    const relationship = {
      schema: RELATIONSHIP_SCHEMA,
      relationship_id: confirmed.relationship_id,
      peer: {
        pet_id: accept.from,
        signing_public_key: accept.signing_public_key,
        exchange_public_key: accept.exchange_public_key,
        display_name: accept.display_name,
        avatar_pack: accept.avatar_pack,
      },
      state: "active",
      direction: "outgoing",
      created_at: new Date(this.now()).toISOString(),
      safety_code: confirmed.safety_code,
      invite_id: pending.invite.invite_id,
      pending_token: confirmed.token,
      pending_token_kind: "confirm",
      handshake: { invite: pending.invite, accept },
    };
    this.store.upsertRelationship(relationship);
    this.store.removePendingInvite(pending.invite.invite_id);
    this.store.save();
    return {
      step: "confirm",
      token: confirmed.token,
      safety_code: confirmed.safety_code,
      relationship: this.publicRelationship(relationship),
      message: "已确认。把确认码发回给对方，对方完成最后一步。",
    };
  }

  completeConfirm(token) {
    const parsed = parseToken(token);
    if (parsed.kind !== "confirm") {
      throw new SocialError("invalid_token", "这不是确认码（not a confirm）", 400);
    }
    const confirmPayload = parsed.payload;
    const pending = this.store
      .listRelationships()
      .find(
        (item) =>
          item.state === "pending" &&
          item.direction === "incoming" &&
          item.invite_id === confirmPayload.invite_id &&
          item.peer &&
          item.peer.pet_id === confirmPayload.from,
      );
    if (!pending) {
      const active = this.store
        .listRelationships()
        .find(
          (item) =>
            item.state === "active" &&
            item.invite_id === confirmPayload.invite_id &&
            item.peer &&
            item.peer.pet_id === confirmPayload.from,
        );
      if (active) {
        return {
          step: "active",
          token: null,
          safety_code: active.safety_code,
          relationship: this.publicRelationship(active),
          message: "配对已完成。",
        };
      }
      throw new SocialError("pending_not_found", "找不到待确认的配对，可能已完成或已删除", 404);
    }
    if (!pending.handshake || !pending.handshake.invite || !pending.handshake.accept) {
      throw new SocialError("handshake_missing", "配对握手数据缺失，请删除后重新添加", 409);
    }
    parseConfirm(token, {
      invite: pending.handshake.invite,
      accept: pending.handshake.accept,
      now: this.now(),
    });
    pending.state = "active";
    pending.pending_token = null;
    pending.pending_token_kind = null;
    pending.activated_at = new Date(this.now()).toISOString();
    delete pending.handshake;
    this.store.upsertRelationship(pending);
    this.store.save();
    return {
      step: "active",
      token: null,
      safety_code: pending.safety_code,
      relationship: this.publicRelationship(pending),
      message: "配对完成。",
    };
  }

  listFriends() {
    return this.store
      .listRelationships()
      .filter((item) => item.state === "active")
      .map((item) => this.publicRelationship(item));
  }

  listPending() {
    return this.store
      .listRelationships()
      .filter((item) => item.state === "pending")
      .map((item) => this.publicRelationship(item));
  }

  deleteRelationship(id) {
    this.store.deleteRelationship(id);
    this.store.save();
    return { ok: true };
  }

  createVisit({ relationshipId, activity, text, durationMinutes } = {}) {
    const relationship = this.store.getRelationship(relationshipId);
    if (!relationship) {
      throw new SocialError("relationship_not_found", "找不到对应的好友关系", 404);
    }
    if (relationship.state !== "active") {
      throw new SocialError("relationship_inactive", "好友关系不是 active，不能发串门", 409);
    }
    const activityValue = cleanVisitActivity(activity);
    const now = this.now();
    const startAt =
      activityValue === "focus" ? new Date(now + this.focusGraceMs).toISOString() : undefined;
    const { token, payload } = createVisitToken({
      relationship,
      identity: this.identity,
      keys: this.keys,
      activity: activityValue,
      text,
      durationMinutes,
      startAt,
      now,
    });
    relationship.visits = Array.isArray(relationship.visits) ? relationship.visits : [];
    relationship.visits.push({
      ...payload,
      direction: "outgoing",
      sent_at: new Date(this.now()).toISOString(),
    });
    relationship.visits = relationship.visits.slice(-VISIT_LIMIT);
    this.store.upsertRelationship(relationship);
    this.store.save();
    return {
      token,
      visit: this.publicVisit(relationship, payload, "outgoing"),
      message: `串门码已生成，发给 ${relationship.peer.display_name || "好友"}。`,
    };
  }

  receiveVisit({ token } = {}) {
    if (!token) {
      throw new SocialError("invalid_token", "缺少串门码 token", 400);
    }
    const envelope = parseVisitEnvelope(token);
    const header = envelope.header;
    let relationship = this.store.getRelationship(header.relationship_id);
    if (!relationship) {
      relationship = this.store
        .listRelationships()
        .find((item) => item.state === "active" && item.peer && item.peer.pet_id === header.from);
    }
    if (!relationship) {
      throw new SocialError("relationship_not_found", "找不到对应的好友关系", 404);
    }
    if (relationship.state !== "active") {
      throw new SocialError("relationship_inactive", "好友关系不是 active，不能收串门", 409);
    }
    const payload = parseVisitToken(token, {
      relationship,
      identity: this.identity,
      keys: this.keys,
      now: this.now(),
    });
    relationship.visits = Array.isArray(relationship.visits) ? relationship.visits : [];
    const existing = relationship.visits.find((item) => item.visit_id === payload.visit_id);
    if (existing) {
      return {
        step: "received",
        already: true,
        visit: this.publicVisit(relationship, existing, existing.direction || "incoming"),
        peer: relationship.peer,
        message: "这串串门码已经收过了。",
      };
    }
    relationship.visits.push({
      ...payload,
      direction: "incoming",
      received_at: new Date(this.now()).toISOString(),
    });
    relationship.visits = relationship.visits.slice(-VISIT_LIMIT);
    relationship.stats = relationship.stats || { visits: 0, postcards: 0, focus_minutes: 0 };
    relationship.stats.visits = (Number(relationship.stats.visits) || 0) + 1;
    this.store.upsertRelationship(relationship);
    this.store.save();
    return {
      step: "received",
      already: false,
      visit: this.publicVisit(relationship, payload, "incoming"),
      peer: relationship.peer,
      message: `收到 ${relationship.peer.display_name || "好友"} 的串门。`,
    };
  }

  publicVisit(relationship, visit, direction) {
    return {
      visit_id: visit.visit_id,
      relationship_id: relationship.relationship_id,
      peer_name: relationship.peer.display_name,
      direction,
      activity: visit.activity,
      text: visit.text,
      created_at: visit.created_at,
      received_at: visit.received_at || null,
      duration_minutes: visit.duration_minutes || null,
      start_at: visit.start_at || null,
    };
  }

  listVisits() {
    const rows = [];
    for (const relationship of this.store.listRelationships()) {
      if (relationship.state !== "active" || !Array.isArray(relationship.visits)) continue;
      for (const visit of relationship.visits) {
        rows.push(this.publicVisit(relationship, visit, visit.direction || "incoming"));
      }
    }
    rows.sort((left, right) => String(right.created_at).localeCompare(String(left.created_at)));
    return rows.slice(0, VISIT_LIMIT);
  }

  getState() {
    return {
      identity: this.publicIdentity(),
      friends: this.listFriends(),
      pending: this.listPending(),
      visits: this.listVisits(),
      invites: this.store.listPendingInvites().map((item) => ({
        invite_id: item.invite_id,
        token: item.token,
        created_at: item.created_at,
        expires_at: item.expires_at,
      })),
    };
  }

  getSummary() {
    return {
      friends: this.listFriends().length,
      pending: this.listPending().length,
      invites: this.store.listPendingInvites().length,
      visits: this.listVisits().length,
    };
  }

  publicRelationship(relationship) {
    const result = {
      relationship_id: relationship.relationship_id,
      peer: relationship.peer,
      state: relationship.state,
      direction: relationship.direction,
      created_at: relationship.created_at,
      safety_code: relationship.safety_code,
    };
    if (relationship.state === "pending" && relationship.pending_token) {
      result.next_token = relationship.pending_token;
      result.next_token_kind = relationship.pending_token_kind || null;
    }
    if (relationship.activated_at) result.activated_at = relationship.activated_at;
    return result;
  }
}

module.exports = { SocialService, RELATIONSHIP_SCHEMA };