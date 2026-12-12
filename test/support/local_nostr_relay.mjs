import { WebSocketServer } from "ws";
import { verifyEvent } from "nostr-tools";

const port = Number(process.argv[2] || 7777);
const wss = new WebSocketServer({ host: "127.0.0.1", port });
const subscriptions = new Map();
const events = [];

const MAX_EVENTS = 500;

function send(ws, message) {
  if (ws.readyState === 1) ws.send(JSON.stringify(message));
}

// NIP-01: kind 30000-39999 是“可寻址事件”，按 kind + pubkey + d 唯一，
// relay 只保留最新一条。缺少 d tag 时 d 为空串 —— 这正是本地 relay 之前漏掉的语义。
function isAddressable(kind) {
  return Number.isInteger(kind) && kind >= 30000 && kind < 40000;
}

function dTagOf(event) {
  const tag = Array.isArray(event.tags) ? event.tags.find((t) => Array.isArray(t) && t[0] === "d") : null;
  return tag && typeof tag[1] === "string" ? tag[1] : "";
}

// NIP-40: ["expiration", "<unix seconds>"]，过期事件既不存也不回放。
function isExpired(event, nowSeconds) {
  if (!Array.isArray(event.tags)) return false;
  const tag = event.tags.find((t) => Array.isArray(t) && t[0] === "expiration");
  if (!tag) return false;
  const at = Number(tag[1]);
  return Number.isFinite(at) && at <= nowSeconds;
}

function storeEvent(event, nowSeconds) {
  const index = events.findIndex((item) => item.id === event.id);
  if (index !== -1) {
    // 同 id 重复投递 = duplicate，不改变存储
    return { stored: false, reason: "duplicate: already have this event" };
  }
  if (isAddressable(event.kind)) {
    const d = dTagOf(event);
    for (let i = events.length - 1; i >= 0; i -= 1) {
      const item = events[i];
      if (item.kind === event.kind && item.pubkey === event.pubkey && dTagOf(item) === d) {
        events.splice(i, 1);
      }
    }
  }
  events.push(event);
  while (events.length > MAX_EVENTS) events.shift();
  return { stored: true, reason: "" };
}

function matches(event, filter, nowSeconds) {
  if (isExpired(event, nowSeconds)) return false;
  if (filter.kinds && !filter.kinds.includes(event.kind)) return false;
  const wantedTags = filter["#t"];
  if (wantedTags) {
    const eventTags = event.tags.filter((tag) => Array.isArray(tag) && tag[0] === "t").map((tag) => tag[1]);
    if (!wantedTags.some((tag) => eventTags.includes(tag))) return false;
  }
  return true;
}

wss.on("connection", (ws) => {
  subscriptions.set(ws, new Map());
  console.log("[local-relay] client connected");
  ws.on("message", (raw) => {
    let message;
    try {
      message = JSON.parse(raw.toString());
    } catch {
      send(ws, ["NOTICE", "invalid json"]);
      return;
    }
    if (!Array.isArray(message)) return;
    const nowSeconds = Math.floor(Date.now() / 1000);
    if (message[0] === "EVENT") {
      const event = message[1];
      console.log("[local-relay] EVENT", event && event.id, event && event.tags);
      let valid = false;
      try {
        valid = Boolean(event && verifyEvent(event));
      } catch {
        valid = false;
      }
      if (!valid) {
        send(ws, ["OK", event && event.id ? event.id : "", false, "invalid: bad signature"]);
        return;
      }
      if (isExpired(event, nowSeconds)) {
        send(ws, ["OK", event.id, false, "invalid: expired event"]);
        return;
      }
      const stored = storeEvent(event, nowSeconds);
      send(ws, ["OK", event.id, true, stored.reason]);
      if (!stored.stored) return;
      for (const [client, clientSubs] of subscriptions) {
        for (const [subId, filters] of clientSubs) {
          if (filters.some((filter) => matches(event, filter, nowSeconds))) {
            console.log("[local-relay] deliver", event.id, "sub", subId);
            send(client, ["EVENT", subId, event]);
          }
        }
      }
      return;
    }
    if (message[0] === "REQ") {
      const subId = message[1];
      const filters = message.slice(2).filter((filter) => filter && typeof filter === "object");
      console.log("[local-relay] REQ", subId, JSON.stringify(filters));
      subscriptions.get(ws).set(subId, filters);
      for (const event of events) {
        if (filters.some((filter) => matches(event, filter, nowSeconds))) {
          send(ws, ["EVENT", subId, event]);
        }
      }
      send(ws, ["EOSE", subId]);
      return;
    }
    if (message[0] === "CLOSE") {
      subscriptions.get(ws).delete(message[1]);
    }
  });
  ws.on("close", () => {
    console.log("[local-relay] client closed");
    subscriptions.delete(ws);
  });
});

console.log(`[local-relay] ws://127.0.0.1:${port}`);
process.on("SIGINT", () => wss.close(() => process.exit(0)));
process.on("SIGTERM", () => wss.close(() => process.exit(0)));