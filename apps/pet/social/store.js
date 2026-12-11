"use strict";

const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const { SocialError } = require("./errors");

const STATE_SCHEMA = "siqqis.pet.social.state.v1";

function defaultState() {
  return {
    schema: STATE_SCHEMA,
    identity: null,
    relationships: {},
    pending_invites: {},
    settings: { version: 1 },
  };
}

class SocialStore {
  constructor(baseDir) {
    if (!baseDir) throw new SocialError("store_dir_missing", "社交数据目录未配置", 500);
    this.baseDir = path.resolve(baseDir);
    this.statePath = path.join(this.baseDir, "state.json");
    this.state = null;
  }

  init() {
    fs.mkdirSync(this.baseDir, { recursive: true });
    if (!fs.existsSync(this.statePath)) {
      this.state = defaultState();
      this.save();
      return this;
    }
    let parsed;
    try {
      parsed = JSON.parse(fs.readFileSync(this.statePath, "utf8"));
    } catch (err) {
      throw new SocialError("state_corrupt", `state 文件损坏，拒绝覆盖（state JSON 损坏：${err.message}）`, 500);
    }
    if (!parsed || parsed.schema !== STATE_SCHEMA) {
      throw new SocialError("state_corrupt", "state 文件版本不正确，拒绝覆盖（state schema invalid）", 500);
    }
    this.state = {
      ...defaultState(),
      ...parsed,
      relationships: parsed.relationships && typeof parsed.relationships === "object" ? parsed.relationships : {},
      pending_invites: parsed.pending_invites && typeof parsed.pending_invites === "object" ? parsed.pending_invites : {},
    };
    return this;
  }

  save() {
    if (!this.state) throw new SocialError("store_not_initialized", "社交存储尚未初始化", 500);
    const tmp = path.join(
      this.baseDir,
      `state.json.tmp-${process.pid}-${crypto.randomBytes(4).toString("hex")}`,
    );
    try {
      fs.writeFileSync(tmp, JSON.stringify(this.state, null, 2), { encoding: "utf8", mode: 0o600 });
      fs.renameSync(tmp, this.statePath);
    } catch (err) {
      try {
        if (fs.existsSync(tmp)) fs.unlinkSync(tmp);
      } catch {}
      throw new SocialError("state_write_failed", `社交状态写入失败：${err.message}`, 500);
    }
    return this;
  }

  getIdentity() {
    return this.state ? this.state.identity : null;
  }

  setIdentity(identity) {
    this.state.identity = identity;
    return this;
  }

  upsertRelationship(relationship) {
    if (!relationship || !relationship.relationship_id) {
      throw new SocialError("relationship_invalid", "关系记录缺少 relationship_id", 500);
    }
    this.state.relationships[relationship.relationship_id] = relationship;
    return this;
  }

  getRelationship(id) {
    return this.state.relationships[String(id)];
  }

  listRelationships() {
    return Object.values(this.state.relationships);
  }

  deleteRelationship(id) {
    delete this.state.relationships[String(id)];
    return this;
  }

  addPendingInvite(record) {
    if (!record || !record.invite_id) {
      throw new SocialError("invite_invalid", "待确认邀请缺少 invite_id", 500);
    }
    this.state.pending_invites[record.invite_id] = record;
    return this;
  }

  getPendingInvite(inviteId) {
    return this.state.pending_invites[String(inviteId)];
  }

  removePendingInvite(inviteId) {
    delete this.state.pending_invites[String(inviteId)];
    return this;
  }

  listPendingInvites() {
    return Object.values(this.state.pending_invites);
  }
}

module.exports = { SocialStore, STATE_SCHEMA };