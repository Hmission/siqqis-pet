"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { SocialError } = require("../errors");
const { parseProxyUrl } = require("../v1/transport/proxy_ws");

test("proxy: 解析 http 代理地址与鉴权", () => {
  assert.deepEqual(parseProxyUrl("http://127.0.0.1:7897"), { host: "127.0.0.1", port: 7897, auth: null });
  assert.deepEqual(parseProxyUrl("http://user:pass@proxy.local:8080"), {
    host: "proxy.local",
    port: 8080,
    auth: "user:pass",
  });
  assert.deepEqual(parseProxyUrl("http://proxy.local"), { host: "proxy.local", port: 80, auth: null });
});

test("proxy: 非法地址、非 http 协议、非法端口一律拒绝", () => {
  for (const bad of ["", "not a url", "socks5://127.0.0.1:1080", "https://127.0.0.1:443", "http://127.0.0.1:99999"]) {
    assert.throws(() => parseProxyUrl(bad), (err) => err instanceof SocialError, `expected reject: ${bad}`);
  }
});