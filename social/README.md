# social/ — Nostr 共振社交能力（搬迁自桌宠仓）

本目录是桌宠 1.0 瘦身时剥离的共振社交能力，完整搬迁自 `F:\SiqqisPet`（2026-12-13，Lane C）。
**纯自持、零引擎依赖**：不 import 本仓 `engine/` 任何模块，可独立测试与演化。

## 许可（重要）

本目录整体保留**原 MIT 许可**（见 `LICENSE`，Copyright (c) 2026 Hmission and Siqqis Pet contributors），
与本仓其余部分的 BUSL-1.1 不同。`package.json` 的 `license` 字段亦为 MIT。
第三方依赖 nostr-tools / ws 的许可声明见仓根 `NOTICE`。

## 目录结构

| 路径 | 内容 | 源路径（F:\SiqqisPet） |
|---|---|---|
| `contracts/` | 协议契约（10 文件） | `apps/pet/social/contracts/` |
| `crypto/` | 加密原语（4 文件） | `apps/pet/social/crypto/` |
| `v1/` | v1 实现含 `transport/`（18 文件） | `apps/pet/social/v1/` |
| `test/` | node:test 单元测试（21 文件，193 用例） | `apps/pet/social/test/` |
| 根 `*.js` | envelope/errors/identity/invite/safe_storage/service/store（7 文件） | `apps/pet/social/` |
| `public/` | 共振面板前端 resonance_panel.js/css | `apps/pet/public/` |
| `e2e/` | 4 个集成脚本（本轮仅登记，不可在本仓跑，见下） | `test/e2e_*.mjs` |

## 测试门（Lane C）

```bash
cd social
npm install
npm test        # node --test test/*.test.js → 193/193
```

- `nostr-tools` 由 `v1/transport/nostr.js` 动态 `import()` 加载（含 `nostr-tools/pool`）。
- `ws` 供宿主适配层使用：`v1/transport/proxy_ws.js` 的 `createProxyWebSocket(WebSocketImpl, proxyRaw)`
  走注入式，social 代码本身不直接 require ws。

## e2e 现状

4 个 e2e 脚本依赖桌宠 Electron 宿主（`ROOT/node_modules/electron`）与
`test/support/local_nostr_relay.mjs`（未随 66 文件清单搬迁），在本仓**不可直接运行**。
路径假设逐行登记见 `docs/design/2026-12-13-social-migration.md` §e2e。

## 与宿主的唯一跨文件耦合

`public/resonance_panel.js:114-120` 调用 `window.siqqisPet.showBubble(text, { mini: true })`
（有 try/catch 与存在性守卫，缺失时静默降级）。日后接回桌宠需适配层，见搬迁记录。

## 端点面

桌宠宿主曾暴露 28 个 `/api/pet-social/*` 端点（8 legacy + 20 resonance），
清单与 main.js 行号见 `docs/design/2026-12-13-social-migration.md`。