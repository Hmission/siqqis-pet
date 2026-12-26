# 2026-12-13 共振社交能力搬迁记录（Lane C · 实现工）

> 桌宠 1.0 瘦身（IDE 状态播报 + 皮肤管理 + AI 生成工坊）后，共振社交能力自
> `F:\SiqqisPet` 完整搬迁至本仓顶层 `social/`，并建立可真实运行的 Node 测试门。
> 本记录全部读数为真跑输出，主窗可独立复跑。

## 0. 摘要

| 项 | 读数 |
|---|---|
| 搬迁文件 | 66（39 实现 + 21 测试 + 2 前端 + 4 e2e）+ LICENSE 副本 = 67 |
| SHA-256 对照 | **67/67 OK，0 MISMATCH**（字节级，含 MIT/LICENSE 副本） |
| Node 测试门 | `cd social && npm test` → **exit 0，tests 193 / pass 193 / fail 0 / skipped 0** |
| 纯净度 | `python scan_purity.py` → **exit 0**，purity ok（详见 §9） |
| 他窗在途改动 | engine 域 shortstat **8 files / 19+ / 20- 与基线完全一致**，11 项分毫未动（§11） |
| 许可 | social/ 子树保留原 MIT；NOTICE 纯追加 58 行（nostr-tools Unlicense + ws MIT） |
| git 操作 | 未 add / 未 commit（主窗统一精确提交） |

## 1. 背景与决策

- 桌宠仓共振代码原为 **MIT**（仓级 LICENSE，Copyright (c) 2026 Hmission and Siqqis Pet contributors）。
  本仓主体为 BUSL-1.1，故 MIT 声明以**子树边界**保留：`social/LICENSE` 全量副本 +
  `social/package.json` 的 `license: "MIT"` + `social/README.md` 显式声明。
- 源文件无逐文件版权头（均以 `"use strict";` 起始，已抽查 service.js / v1/resonance.js /
  test/resonance_v1.test.js / contracts/index.js 并全量 grep copyright/MIT/SPDX 确认），
  MIT 声明在源仓根 LICENSE，随副本完整保留。
- social/ 纯自持、零引擎依赖：不 import 本仓 `engine/` 任何模块；相对 require 全部闭合于
  social/ 内部（已 grep 验证无越界 `../../` 引用）。

## 2. 源 → 目标路径对照

| 源（F:\SiqqisPet） | 目标（F:\siqqis） | 文件数 |
|---|---|---|
| `apps/pet/social/contracts/` | `social/contracts/` | 10 |
| `apps/pet/social/crypto/` | `social/crypto/` | 4 |
| `apps/pet/social/v1/`（含 `transport/`） | `social/v1/` | 18 |
| `apps/pet/social/test/` | `social/test/` | 21 |
| `apps/pet/social/*.js`（envelope/errors/identity/invite/safe_storage/service/store） | `social/*.js` | 7 |
| `apps/pet/public/resonance_panel.js` / `.css` | `social/public/` | 2 |
| `test/e2e_resonance.mjs` / `e2e_focus.mjs` / `e2e_manual.mjs` / `e2e_public.mjs` | `social/e2e/` | 4 |
| `LICENSE`（MIT 全文） | `social/LICENSE` | 1（副本） |

新增门文件（非搬迁物）：`social/package.json`、`social/README.md`、
`social/package-lock.json`（npm install 产物）。`social/node_modules/` 被仓根
`.gitignore:12` 的 `node_modules/` 覆盖（`git check-ignore -v` 实测命中，rc=0），
**.gitignore 本轮零改动**。social/ 落盘总计 70 文件（不含 node_modules）。

## 3. SHA-256 逐文件核对（67/67 OK）

复制后逐文件双端哈希对照，`SUMMARY total=67 match=67 mismatch=0`。全表：

| source (F:/SiqqisPet) | target (F:/siqqis) | SHA-256 | match |
|---|---|---|---|
| apps/pet/social/contracts/attention.js | social/contracts/attention.js | 9bcd11cc6266af516e7d34036dc86aa1c134fad1e8ee6b07841c942319df5455 | OK |
| apps/pet/social/contracts/catalog.js | social/contracts/catalog.js | d47f26216cff50a0d3cd917db953513716c29bd89be63489b59d8b7334c758e9 | OK |
| apps/pet/social/contracts/focus.js | social/contracts/focus.js | 8dc188079a3d72314f25d1fbefc62c10dc289da5d767c8c130a1118702e97b3f | OK |
| apps/pet/social/contracts/help_package.js | social/contracts/help_package.js | 6b97285da44d14cb5991f15e1153f22525ecd25c4abf4a7ca071198da5f29ed9 | OK |
| apps/pet/social/contracts/index.js | social/contracts/index.js | 99ac0c9b3c0a9319f784d9d88d290a07db348533102b54e2eb300ef90d2ac6c0 | OK |
| apps/pet/social/contracts/pulse.js | social/contracts/pulse.js | c35785f97ee3b769d57882bd26b35871fa98e5ebfb6b77c0857d309ddfabf851 | OK |
| apps/pet/social/contracts/receipt.js | social/contracts/receipt.js | e98db8e10f1e9785dbef6a3ffc217f72c174b14bd1774085de78d197ad9579d1 | OK |
| apps/pet/social/contracts/state_v2.js | social/contracts/state_v2.js | 8c05573ddd5e2b116b86ab8b2d34e4c32d67cb41c28a6c77d230eeadb5b0e618 | OK |
| apps/pet/social/contracts/trace.js | social/contracts/trace.js | 45ce112a2aba743654b9691d615907dde986065034dc05798050cdd9c982c324 | OK |
| apps/pet/social/contracts/transport.js | social/contracts/transport.js | daedefb5a491627e4d886430a1c65ba73d260f83ffe0069730ba0789d6c95236 | OK |
| apps/pet/social/crypto/index.js | social/crypto/index.js | 1d951dcb5e4b2778c014a9eb35945d8c367d514cc7ac45c47768dac1c4a0dd9e | OK |
| apps/pet/social/crypto/pulse.js | social/crypto/pulse.js | 7ed95e42a0272f6b568bb122b7028b05e755318f7182027f7872bb8941105b83 | OK |
| apps/pet/social/crypto/receipt.js | social/crypto/receipt.js | ba67247b28be4c3db186c3e05ee49ef0353a118a96cd8514d09b35d015c37785 | OK |
| apps/pet/social/crypto/session.js | social/crypto/session.js | ca117f728d810b05f0816264ed5c63fbe8ecf03300a200e914604cd24097df8c | OK |
| apps/pet/social/envelope.js | social/envelope.js | f7de88e32a81562b8d5b2428856910339b83c07cb072677739795c69214309aa | OK |
| apps/pet/social/errors.js | social/errors.js | 7bdc1938382c22c1309eb0ae1e3ccc4dd0b8023f4e3020bb90b9c3b18e4f0a16 | OK |
| apps/pet/social/identity.js | social/identity.js | 76b6e81796ba9cd1f26de9176918f372e812207ea06433ab85ab2e274477990e | OK |
| apps/pet/social/invite.js | social/invite.js | c32bf0372408d8c7385a6a637cc1ebdfd42aba55fd341025d8afbf9f1b3ab015 | OK |
| apps/pet/social/safe_storage.js | social/safe_storage.js | deb2ccc20bbf2e4cb3e0032081957f2a8c8a0463f21e6c87ab96434c1fb81a7b | OK |
| apps/pet/social/service.js | social/service.js | 97c70a62631caede0ef5a9b64f600986d7184df9bf9c1669440e0fe7a79f9b5e | OK |
| apps/pet/social/store.js | social/store.js | 2e74a1ecc1e6d2b35a77e02c46cbcdf492512a6b310a9994b445b8b897558681 | OK |
| apps/pet/social/test/catalog_formal.test.js | social/test/catalog_formal.test.js | f3c20d1dfe8f75af4d3af49263caf50772c6bf5b9c853268b2a037f1d75e7dc2 | OK |
| apps/pet/social/test/composite_transport.test.js | social/test/composite_transport.test.js | cfb0cf3502d8568c9128b36ded53ed4f9e1da0e63fd16681803c76fa366617d0 | OK |
| apps/pet/social/test/contracts.test.js | social/test/contracts.test.js | 5cab1cb78e311907582249408e7a9be54ffeb9d9f16232562d857dfbfc59d7d9 | OK |
| apps/pet/social/test/crypto_v1.test.js | social/test/crypto_v1.test.js | 6092d088f6a296c1e69a6847583ff8f6b254209dc94dbd9e8d7b590906460229 | OK |
| apps/pet/social/test/identity.test.js | social/test/identity.test.js | f50dc24fd33ca40e40f4cb647bc74c8685bdb8c9d6e3024638f11f5468401637 | OK |
| apps/pet/social/test/invite.test.js | social/test/invite.test.js | 5d8767e2e46cd1af3d7dcb49b01641fa8f1da93101fd351b36fda116c3366595 | OK |
| apps/pet/social/test/local_transport.test.js | social/test/local_transport.test.js | abeac939c47f470012596f82d700be9644de68435eae95dca59a365879db771d | OK |
| apps/pet/social/test/pairing.test.js | social/test/pairing.test.js | cbd70ccb0ec8321a42574ecbff6308e04a2536f2dd6c4cd63e99029abeaf96c3 | OK |
| apps/pet/social/test/pow.test.js | social/test/pow.test.js | e1bef06712023e7115ceeecee3a999eed090aa7ea3ca05129e96b6a4ed29d5ab | OK |
| apps/pet/social/test/profile_delete.test.js | social/test/profile_delete.test.js | fd164c8e552efeac74679c489936b71966e29409085ce3b801951a2c36f29450 | OK |
| apps/pet/social/test/proxy_ws.test.js | social/test/proxy_ws.test.js | db294bff64f75f17c3e8743d50fb491fab37ced7adf57ea10ddf4d7569ed05b0 | OK |
| apps/pet/social/test/resonance_confirmation.test.js | social/test/resonance_confirmation.test.js | 787a593d53376eb726051c1f4c1eee60adf66976c03342747e60227982f81407 | OK |
| apps/pet/social/test/resonance_runtime.test.js | social/test/resonance_runtime.test.js | cad208cb1383d23c4fe5938d0b300a872c5fae848d85af3c457766c64ea009ad | OK |
| apps/pet/social/test/resonance_v1.test.js | social/test/resonance_v1.test.js | cd6774600d770d5fca4ecbf879cd0df3349e14becc64bd6c370b5c7e5e5ec783 | OK |
| apps/pet/social/test/services_v1.test.js | social/test/services_v1.test.js | e1b9c1255a5499dd65f4db40a5052298e504f26e844a11a6d5df70504cc1c905 | OK |
| apps/pet/social/test/state_v2.test.js | social/test/state_v2.test.js | 3db4d655e6a1c17de53cee19a5bff05e0bf98dad0a3be12e9bad19cf185ad930 | OK |
| apps/pet/social/test/store.test.js | social/test/store.test.js | 979145635ba8d7ea1379dc17819a40e225d7b4d9f0f0b3996c34591c1b2bc236 | OK |
| apps/pet/social/test/trace_v1.test.js | social/test/trace_v1.test.js | 33a48b3b607188003c51d0af4de04577df7d1602474058331103757d01449f0e | OK |
| apps/pet/social/test/transport_v1.test.js | social/test/transport_v1.test.js | 4ad91441e0dfc085c853e20ba5c6564cdc7850042910f870d7270acd076502cb | OK |
| apps/pet/social/test/v1_engine.test.js | social/test/v1_engine.test.js | f950966d093073fdf9b1b1f962adb34d61924e2b9f269639e7e04d7c526c0cfa | OK |
| apps/pet/social/test/visit.test.js | social/test/visit.test.js | 8cc1d3624da99d245403772c5495ad2514053114a848a8016d3435ac0deb16c4 | OK |
| apps/pet/social/v1/attention_state.js | social/v1/attention_state.js | 111cc3c22db6bc4c3b6f56fe61f4a59f0373559b4e235b36caadbe03a0d56973 | OK |
| apps/pet/social/v1/catalog_view.js | social/v1/catalog_view.js | d57aa56621153b9f72cc3bc73ff66145852bf74e642f1b7d7f4701334bd225fb | OK |
| apps/pet/social/v1/focus_service.js | social/v1/focus_service.js | 707cd192545ba6d4bdadb7712821add0fce044721db1077509221c437a45fcdc | OK |
| apps/pet/social/v1/help_package_service.js | social/v1/help_package_service.js | bad2282e0bb240e5cb22e3d7caa3b5de0b6010fa01813f333d0da45bbc7d1daf | OK |
| apps/pet/social/v1/index.js | social/v1/index.js | f4b4810c9055a354e6411b2de45ac2f96a6191d04dcf3489f56fb7c8d42e1997 | OK |
| apps/pet/social/v1/object_sign.js | social/v1/object_sign.js | b19da488191c1835f580c2adf5a1f22903328108b348ad09e4a3ba9f5982b855 | OK |
| apps/pet/social/v1/pow.js | social/v1/pow.js | abe68a37c0d87f9e2799735b1dc831d66ce355f4d9d27cb0a241b5e1ac2260c7 | OK |
| apps/pet/social/v1/resonance.js | social/v1/resonance.js | 7a0c2753af62918d2ad22c909fa8bdc3648027a5bbf80c4e3db1b74ba49f2890 | OK |
| apps/pet/social/v1/resonance_runtime.js | social/v1/resonance_runtime.js | 60997de800cc064b791820cb31b826fe858b58b12474acc1d05ab8f3abc3ce2d | OK |
| apps/pet/social/v1/time_bucket.js | social/v1/time_bucket.js | d359d618cf33490054975bcddc5dbe073fd74aefc64e8f0e0fb6434ab8315df8 | OK |
| apps/pet/social/v1/trace_service.js | social/v1/trace_service.js | bfeb0fc75be66397560a8d8c6abcf7c8b6ff2d14dcf1590d34307e62af82052e | OK |
| apps/pet/social/v1/trace_store.js | social/v1/trace_store.js | 5287ba382dbe3e08ec39f7b4f779cfe09749477646eca84940d1c552faddedc6 | OK |
| apps/pet/social/v1/transport/composite.js | social/v1/transport/composite.js | 8b63b1c88b76dba974be864c954b6aaeef988d4569ec541547a0a3c3ff59c4c7 | OK |
| apps/pet/social/v1/transport/index.js | social/v1/transport/index.js | 35b52c222ed36764ce507dcaaf09a8c9219edc792fba9cdebf69a589a2f3096b | OK |
| apps/pet/social/v1/transport/local.js | social/v1/transport/local.js | 73373236ae9db8170b246b22aeaecfb71265df339c816c26ffe224147eefe545 | OK |
| apps/pet/social/v1/transport/manual.js | social/v1/transport/manual.js | 21fe3e7ebf2124fcf5d3adb74d00b12b8ba42d151881f87ac8e2fbf8abc90074 | OK |
| apps/pet/social/v1/transport/nostr.js | social/v1/transport/nostr.js | 0d9304c3c28ff13f5a3b8ed70d25ce80e4ff1589a3523bf6f1c87ae859b71335 | OK |
| apps/pet/social/v1/transport/proxy_ws.js | social/v1/transport/proxy_ws.js | d11de229ba654addc6b1dec1af6cd2d6369abe42c33b0ad84a60d75e949da101 | OK |
| apps/pet/public/resonance_panel.js | social/public/resonance_panel.js | 2672e760f1d7d64ea4cc96ebf58a0b92a8181d8f59ade8502eccc5335f177284 | OK |
| apps/pet/public/resonance_panel.css | social/public/resonance_panel.css | 9ba0d6931ba70017b6af91502282ad354e705473b3ec0a13ee0cd4da75ccfa00 | OK |
| test/e2e_resonance.mjs | social/e2e/e2e_resonance.mjs | c71806a9add8ce2eb8b1ecd0407c5fdf0f5825a0053a0328ba2efd221ce63c55 | OK |
| test/e2e_focus.mjs | social/e2e/e2e_focus.mjs | 77220642e6b98e4b7937f097c84c91e481db5d1ea2832650901d75f0e27d902f | OK |
| test/e2e_manual.mjs | social/e2e/e2e_manual.mjs | 1734a2e7b932a1a37166cc9f97f741b98b669fb667b3ba94625b905982f68d13 | OK |
| test/e2e_public.mjs | social/e2e/e2e_public.mjs | 1635cc9e98e01e8f96578dd76118e906f8b920bf17789143cbc286682504e773 | OK |
| LICENSE | social/LICENSE | e0a4b58b8273bbae6938e4a4d398adec0c0274bbd1c41480ebb95bbf84032b48 | OK |

复跑方式：对每对 (源, 目标) 计算 `hashlib.sha256(bytes)` 比对；本轮 0  mismatch，
未对任何搬迁文件做内容修改（纯净度预检零命中，无需清理，见 §9）。

## 4. Node 测试门（Lane C 核心交付）

`social/package.json`：

```json
{
  "name": "siqqis-social",
  "version": "0.2.0",
  "private": true,
  "description": "Nostr resonance social capability migrated from SiqqisPet. Self-contained, zero engine dependencies. Lane C Node test gate.",
  "license": "MIT",
  "scripts": { "test": "node --test test/*.test.js" },
  "dependencies": { "nostr-tools": "^2.26.1", "ws": "^8.18.0" },
  "engines": { "node": ">=18" }
}
```

真跑读数（环境：Node v25.2.1 / npm 11.6.2 / win32）：

```
cd /f/siqqis/social && npm install --no-audit --no-fund
→ npm_install_rc=0，added 8 packages in 16s
  （nostr-tools 2.26.1、ws 8.23.2、@noble/*、@scure/*；ws ^8.18.0 解析到 8.23.2，semver 兼容）

cd /f/siqqis/social && npm test
→ npm_test_rc=0
ℹ tests 193
ℹ suites 0
ℹ pass 193
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
ℹ duration_ms 473.4576
```

**193/193，与桌宠仓基线一致**；21 个测试文件全数执行，未改任何测试、未删任何用例。
全部文件落盘（NOTICE / 本记录）后复跑再确认：`npm_test_final_rc=0`，
tests 193 / pass 193 / fail 0 / skipped 0（duration_ms 523.7374）。
依赖加载方式：`v1/transport/nostr.js:27/:37` 动态 `import("nostr-tools")` /
`import("nostr-tools/pool")`；`test/transport_v1.test.js:19` 同样动态 import。
ws 不被 social 代码直接 require（注入式，见 §8.2）。

**遗留登记**：本仓发布门 `scripts/release_check.py:52` 只跑
`python -m unittest discover -s tests -q`（Python 栈），不会执行 social/ 的 node:test。
把 `cd social && npm test` 接线进发布门属 `scripts/` 改动，**不在本轮 artifact 边界内**，
登记为主窗后续项。在此之前 Node 门需手动/独立 CI 调用。

## 5. 端点清单（28 = 8 legacy + 20 resonance）

提取自桌宠仓 `apps/pet/main.js`（行号为该文件真跑 grep 读数）。这些 HTTP 端点由
桌宠宿主接线层暴露，social/ 本体不含 HTTP 服务器；清单供日后接回时对照。

### legacy（8）

| 方法 | 路径 | main.js 行号 |
|---|---|---|
| GET | /api/pet-social/state | 452 |
| GET | /api/pet-social/summary | 456 |
| POST | /api/pet-social/invite | 460 |
| POST | /api/pet-social/pair | 464 |
| POST | /api/pet-social/visit | 474 |
| POST | /api/pet-social/visit/receive | 485 |
| POST | /api/pet-social/profile | 490 |
| POST | /api/pet-social/relationship/delete | 499 |

### resonance（20）

| 方法 | 路径 | main.js 行号 |
|---|---|---|
| GET | /api/pet-social/resonance/health | 783 |
| GET | /api/pet-social/resonance/state | 805 |
| POST | /api/pet-social/resonance/refresh | 805 |
| POST | /api/pet-social/resonance/code | 836 |
| POST | /api/pet-social/resonance/confirm | 846 |
| POST | /api/pet-social/resonance/publish | 863 |
| POST | /api/pet-social/resonance/manual/export | 880 |
| POST | /api/pet-social/resonance/manual/import | 891 |
| POST | /api/pet-social/resonance/focus/start | 902 |
| POST | /api/pet-social/resonance/focus/cancel | 922 |
| POST | /api/pet-social/resonance/help/send | 937 |
| POST | /api/pet-social/resonance/help/accept | 959 |
| POST | /api/pet-social/resonance/help/ignore | 959 |
| POST | /api/pet-social/resonance/help/return | 959 |
| POST | /api/pet-social/resonance/traces/delete | 991 |
| POST | /api/pet-social/resonance/traces/clear | 1006 |
| POST | /api/pet-social/resonance/settings | 1012 |
| POST | /api/pet-social/resonance/ignore | 1073 |
| POST | /api/pet-social/resonance/report | 1073 |
| POST | /api/pet-social/resonance/interest | 1073 |

另有前缀兜底处理：main.js:1165（`/api/pet-social/resonance/` startsWith）与
main.js:1171（`/api/pet-social/` startsWith），为 404/405 兜底，不计入 28。

## 6. 唯一跨文件耦合

`social/public/resonance_panel.js:114-120`（源仓同位）：

```js
function bubble(text) {
  try {
    if (window.siqqisPet && typeof window.siqqisPet.showBubble === "function") {
      window.siqqisPet.showBubble(text, { mini: true });
    }
  } catch {}
}
```

- 这是搬迁物中唯一指向宿主（桌宠页面运行时）的调用点；有存在性守卫 + try/catch，
  宿主缺失时**静默降级**，面板其余功能不受影响。
- 其余耦合均为标准注入/动态 import（§8），无隐藏全局依赖。

## 7. e2e 路径假设登记（本轮只登记，不改产品逻辑）

共性：4 个脚本均以 `ROOT = 脚本目录/..` 定位仓根
（e2e_resonance/focus/manual 第 9 行、e2e_public 第 5 行）。
源仓中 `test/` → ROOT=桌宠仓根；本仓落在 `social/e2e/` → ROOT=`social/`，
所有 ROOT 相对引用随之位移。且 e2e 依赖**桌宠 Electron 宿主**（electron 二进制、
应用入口、PET_* env 契约），本仓均不存在。

| 文件 | 行号 | 假设 | 本仓现状 |
|---|---|---|---|
| e2e_resonance.mjs | 57/59 | `ROOT/node_modules/electron/dist/electron.exe`（win32）或 `ROOT/node_modules/.bin/electron` | electron 非 social 依赖，缺失 |
| e2e_resonance.mjs | 64, 235/242 | `cwd: ROOT` + 启动参数 `"."` → ROOT 须为桌宠应用包（Electron main 入口） | social/ 不是应用包，缺失 |
| e2e_resonance.mjs | 205 | `ROOT/test/support/local_nostr_relay.mjs` | 支持文件不在 66 文件清单，未搬迁，缺失 |
| e2e_resonance.mjs | 10-12 | 端口 7777/2464/2465（E2E_RELAY_PORT / E2E_PORT_A / E2E_PORT_B 可覆盖） | 端口本身可配，非阻塞项 |
| e2e_resonance.mjs | 213-230 | PET_RESONANCE_RELAYS / POW_BITS / PUBLISH_COOLDOWN_MS / PET_GEO_BAND / PET_SOCIAL_DIR / PET_RESONANCE_TAGS 由桌宠 main.js 消费 | social/ 不读这些 env，需宿主接线 |
| e2e_focus.mjs | 44-45, 50, 204/209 | 同上 electron + `cwd: ROOT` + `"."` | 缺失 |
| e2e_focus.mjs | 191 | `ROOT/test/support/local_nostr_relay.mjs` | 缺失 |
| e2e_focus.mjs | 10-12 | 端口 7788/2484/2485 **硬编码**（无 env 覆盖） | 跑前需确认端口空闲 |
| e2e_manual.mjs | 31-32, 37, 165-173 | electron + `cwd: ROOT` + 双实例启动 | 缺失 |
| e2e_manual.mjs | 10-11 | 端口 2524/2525（E2E_MANUAL_PORT_A/B 可覆盖）；155 行故意指向不可达 relay（手动码闭环），无本地 relay 依赖 | 端口可配 |
| e2e_public.mjs | 5, 17 | spawn `ROOT/test/e2e_resonance.mjs` → 假设 e2e 位于 `test/` 目录 | 实际在 `social/e2e/`，**兄弟引用路径错位**（补齐宿主后此行仍需适配） |
| e2e_public.mjs | 6-15 | 必须显式 `E2E_PUBLIC_RELAYS=wss://...`，拒绝回落本地 relay；提示代理 `PET_RESONANCE_PROXY=http://127.0.0.1:7897` | 外部网络前提，非路径问题 |

**结论：4 个 e2e 本轮在本仓不可运行，状态 UNKNOWN（未真跑，不预判补齐后的行为）。**
可运行前提三件套：① electron devDependency + 宿主应用入口；② 补迁
`test/support/local_nostr_relay.mjs`；③ ROOT/相对路径适配（含 e2e_public.mjs:17）。
本轮按任务边界未做任何 e2e 内容修改（哈希与源一致）。

注：e2e_resonance.mjs:229 `TAGS_A = "siqqis_core,deskpet"` 为**小写频道标签**（多标签回归
保护的协议语义），非内部代号残留；纯净度闸大小写敏感不命中，按字节级保留（§9）。

## 8. 日后接回桌宠所需适配层

social/ 是纯能力库，接回任何宿主需以下适配（原桌宠接线层留在桌宠仓 main.js，未随迁）：

1. **HTTP 接线**：宿主把 §5 的 28 个端点绑到 `social/service.js` 与 `social/v1/*`
   （legacy 面 → service.js；resonance 面 → v1/resonance.js、resonance_runtime.js、
   focus_service.js、help_package_service.js、trace_service.js 等）。
2. **WebSocket 注入**：`v1/transport/proxy_ws.js:81`
   `createProxyWebSocket(WebSocketImpl, proxyRaw)` —— 宿主传入 ws 的 WebSocket 实现；
   social 代码不直接 require ws（package.json 仍列 ws 依赖供适配层使用）。
3. **nostr-tools 解析**：`v1/transport/nostr.js:27/:37` 动态 import，宿主运行目录须能
   解析到 node_modules（social/ 已自带；若宿主从别处加载需保证解析路径）。
4. **面板桥**：宿主页面注入 `window.siqqisPet.showBubble`（§6），或接受静默降级；
   面板需要容器页加载 `public/resonance_panel.js/css` —— 本仓 `ui/index.html` 是
   单页 3D 身体页，**不是社交容器**，不可直接复用，需新建面板宿主页面。
5. **存储/env 契约**：`PET_SOCIAL_DIR`（数据目录）、`SIQQIS_PET_PORT`、`PET_RESONANCE_*`
   （relays / PoW bits / 发布冷却 / tags / geo band）为宿主侧契约；接回时保持同名
   或建映射层，social/ 本体通过函数参数接收配置。
6. **e2e 补齐**：见 §7 三件套。

## 9. 纯净度

- **搬迁前预检**：对 66 个源文件按 `scan_purity.py:16` 的 FORBIDDEN 清单
  （内部代号 / 母仓路径 / 用户目录前缀）逐一 grep → **零命中**
  （social/ 60 文件 Grep 无匹配；前端 2 + e2e 4 grep rc=1）。故字节级落盘即纯净，
  无需任何清理，哈希对照得以 67/67 全等。
- **真跑**：`cd /f/siqqis && python scan_purity.py` → **rc=0**，输出
  `purity ok: user-facing zero internal codename / mother-repo path / secret residue`
  （NOTICE 追加与本记录落盘后复跑确认，读数见 §11）。
- 边界说明：`scan_purity.py` 的 INTERNAL_DIRS 不含 node_modules，故
  `social/node_modules/`（8 包：nostr-tools / ws / @noble/* / @scure/*）也被扫描，
  本轮零命中。
- e2e_resonance.mjs:229 的小写 `siqqis_core` 频道标签为协议语义（§7 注），闸大小写敏感
  不命中；改它会破坏多标签回归保护语义，故保留。

## 10. 许可与 NOTICE

- `social/LICENSE`：源仓 MIT 全文副本（哈希 e0a4b58b…，§3），子树 MIT 边界清晰。
- NOTICE **纯追加 58 行 / 0 删除**（`git diff --numstat -- NOTICE` = `58 0`），
  既有 Three.js 条目与结尾行逐字未动，新条目插在结尾行之前、照 Three.js 格式：
  - **nostr-tools 2.26.1**：实际许可为 **Unlicense（公共领域奉献）**，非 MIT——
    以安装包的 LICENSE 原文为准修正（任务背景未指定其许可种类）。
    SPDX-License-Identifier: Unlicense，全文照录。
  - **ws 8.23.2**：MIT，三位版权人（Einar Otto Stangvik / Arnout Kazemier /
    Luigi Pinca and contributors），SPDX + MIT 全文照录。
- `.gitignore`：第 12 行 `node_modules/` 已覆盖 `social/node_modules/`
  （`git check-ignore -v social/node_modules/ws/package.json` →
  `.gitignore:12:node_modules/`，rc=0），**无需追加，本轮零改动**。

## 11. 他窗基线对照（11 项在途改动分毫未动）

搬迁前基线（`git status --short` 原始输出，11 项 = 8 M + 3 ??）：

```
 M engine/siqqis_core/src/siqqis_core/services/siqqis/body_projection.py
 M engine/siqqis_core/src/siqqis_core/services/siqqis/chat_projection.py
 M engine/config/port_service_registry.json
 M engine/king_console/chat_engine.py
 M engine/king_console/context_711.py
 M engine/king_console/server_chat.py
 M engine/king_console/server_llm.py
 M engine/king_console/thinking_loop.py
?? docs/DESKTOP_PET_PLAN.md
?? engine/siqqis_core/src/siqqis_core/services/siqqis/observation_projection.py
?? engine/config/siqqis_observation.json
```

基线 `git diff --shortstat`：`8 files changed, 19 insertions(+), 20 deletions(-)`。

搬迁后（NOTICE 追加后、本记录落盘前）真跑读数：

- `git status --short`：上述 **11 项逐字不变**，另增本窗两项：` M NOTICE`、`?? social/`
  （本记录落盘后再增 `?? docs/design/2026-12-13-social-migration.md`，即本文件；
  落盘后已复确认：14 项 = 原 11 + 本窗 3）。
- 整体 `git diff --shortstat`：`9 files changed, 77 insertions(+), 20 deletions(-)`
  = 基线 8 files/19+/20- **加上本窗授权的 NOTICE 纯追加 58+/0-**。
  任务验收预期"仍 8 files/19+/20-"只对**他窗改动域**成立：
- **engine 域 scoped shortstat**（`git diff --shortstat -- engine/`）：
  `8 files changed, 19 insertions(+), 20 deletions(-)` —— **与基线完全一致**。
- `.gitignore` 零 diff（`git diff --numstat -- .gitignore` 为空）。
- 禁改区（engine/**、ui/**、install.py、launch.py、README.md、LICENSE、
  tests/test_install.py、tests/test_organ_manifest.py）与源仓 F:\SiqqisPet
  全程只读或未触碰。
- 未执行任何 git add / commit（主窗统一精确提交）。

## 12. 遗留与 UNKNOWN

| 项 | 状态 |
|---|---|
| 4 个 e2e 在本仓可跑性 | **UNKNOWN**（缺 electron 宿主 + support relay + 路径适配，§7；本轮未真跑） |
| `test/support/local_nostr_relay.mjs` | 未搬迁（不在 66 文件清单）；e2e 补齐时需从源仓取 |
| Node 门接进 `scripts/release_check.py` | 后续项（scripts/ 不在本轮 artifact 边界；当前发布门只跑 Python unittest，:52 已核实） |
| 面板容器页 | 本仓 ui/ 为 3D 身体页，共振面板接回需新容器（§8.4），本轮未建 |
| 主窗精确提交 | 待办：social/**（含 package-lock.json，排除 node_modules）+ docs/design/2026-12-13-social-migration.md + NOTICE；.gitignore 无改动 |