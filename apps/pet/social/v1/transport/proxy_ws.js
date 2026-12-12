"use strict";

const net = require("node:net");
const tls = require("node:tls");
const { SocialError } = require("../../errors");

const MAX_PROXY_HEADER_BYTES = 16 * 1024;
const DEFAULT_CONNECT_TIMEOUT_MS = 12000;

function parseProxyUrl(raw) {
  if (typeof raw !== "string" || !raw.trim()) {
    throw new SocialError("proxy_invalid", "代理地址必须是非空字符串", 400);
  }
  let url;
  try {
    url = new URL(raw.trim());
  } catch (err) {
    throw new SocialError("proxy_invalid", `代理地址无法解析: ${raw}`, 400);
  }
  if (url.protocol !== "http:") {
    throw new SocialError("proxy_invalid_scheme", "V1 只支持 http:// 形式的 CONNECT 代理", 400);
  }
  const port = Number(url.port || 80);
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new SocialError("proxy_invalid_port", "代理端口不合法", 400);
  }
  return {
    host: url.hostname,
    port,
    auth: url.username ? `${decodeURIComponent(url.username)}:${decodeURIComponent(url.password)}` : null,
  };
}

function connectViaProxy(proxy, targetHost, targetPort, timeoutMs = DEFAULT_CONNECT_TIMEOUT_MS) {
  return new Promise((resolve, reject) => {
    const socket = net.connect({ host: proxy.host, port: proxy.port });
    let settled = false;
    const fail = (err) => {
      if (settled) return;
      settled = true;
      try {
        socket.destroy();
      } catch {}
      reject(err);
    };
    socket.setTimeout(timeoutMs, () => fail(new SocialError("proxy_connect_timeout", `代理 ${proxy.host}:${proxy.port} CONNECT 超时`, 504)));
    socket.once("error", (err) => fail(new SocialError("proxy_connect_failed", `代理连接失败: ${err.message}`, 502)));
    socket.once("connect", () => {
      const auth = proxy.auth ? `Proxy-Authorization: Basic ${Buffer.from(proxy.auth, "utf8").toString("base64")}\r\n` : "";
      socket.write(`CONNECT ${targetHost}:${targetPort} HTTP/1.1\r\nHost: ${targetHost}:${targetPort}\r\n${auth}\r\n`);
    });
    let buffer = "";
    const onData = (chunk) => {
      buffer += chunk.toString("latin1");
      const end = buffer.indexOf("\r\n\r\n");
      if (end < 0) {
        if (buffer.length > MAX_PROXY_HEADER_BYTES) {
          fail(new SocialError("proxy_invalid_response", "代理 CONNECT 响应头过大", 502));
        }
        return;
      }
      socket.removeListener("data", onData);
      socket.removeAllListeners("timeout");
      socket.removeAllListeners("error");
      const statusLine = buffer.split("\r\n")[0] || "";
      const match = /^HTTP\/1\.[01] (\d{3})/.exec(statusLine);
      if (!match || Number(match[1]) !== 200) {
        fail(new SocialError("proxy_connect_rejected", `代理拒绝 CONNECT: ${statusLine}`, 502));
        return;
      }
      const rest = buffer.slice(end + 4);
      if (rest) socket.unshift(Buffer.from(rest, "latin1"));
      settled = true;
      resolve(socket);
    };
    socket.on("data", onData);
  });
}

// 生成一个与 ws 构造函数兼容的子类：wss 走 HTTP CONNECT 代理，ws 保持直连（本机 relay 永不出代理）。
function createProxyWebSocket(WebSocketImpl, proxyRaw) {
  if (typeof WebSocketImpl !== "function") {
    throw new SocialError("proxy_ws_missing_impl", "缺少 WebSocket 实现", 500);
  }
  const proxy = parseProxyUrl(proxyRaw);
  class ProxiedWebSocket extends WebSocketImpl {
    constructor(address, protocols, options) {
      let opts = options;
      let protos = protocols;
      if (protos && typeof protos === "object") {
        opts = protos;
        protos = undefined;
      }
      let url = null;
      try {
        url = new URL(address);
      } catch {}
      if (!url || url.protocol !== "wss:") {
        super(address, protos, opts);
        return;
      }
      const host = url.hostname;
      const port = Number(url.port || 443);
      const connect = (createOpts, callback) => {
        connectViaProxy(proxy, host, port)
          .then((socket) => {
            const tlsSocket = tls.connect({ socket, servername: host });
            callback(null, tlsSocket);
          })
          .catch((err) => callback(err));
      };
      super(address, protos, { ...(opts || {}), createConnection: connect });
    }
  }
  return ProxiedWebSocket;
}

module.exports = {
  parseProxyUrl,
  connectViaProxy,
  createProxyWebSocket,
};
