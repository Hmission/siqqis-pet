# Siqqis Pet

桌面桌宠：Electron 壳 + 本地 Node 核心 + Mochi2D 渲染（含逐层深度视差）。

**代码 MIT；美术资产单独授权；"siqqis / 硅炁" 商标保留。** 详见 `LICENSE`、`ASSETS_LICENSE`、`TRADEMARK`、`THIRD_PARTY_NOTICES.md`。

---

## 快速开始

```bash
npm install
npm run sync-assets     # 把角色模型从模型仓同步到 public/petpacks（模型不进 git）
npm start               # 或双击 PetLauncher.exe（无黑窗启动器）
```

没有模型也能启动，但会显示引导页而不是角色——这是有意的（不白屏、不假装有内容）。

## 模型资产从哪来

**角色模型不随本仓分发**，也不在任何 git 历史里。它是外部资源，来自模型部署仓。

同步来源由环境变量指定：

```bash
# Windows PowerShell
$env:PET_MODELS_SRC = "D:\path\to\your\petpacks"
npm run sync-assets
```

必须显式提供来源（`PET_MODELS_SRC` 或 `--src`）；本仓不再默认指向旧仓。缺省时 `sync-assets` 会明确报错退出，不静默拷贝。

同步会把 `<包名>/` 与 `index.json` 拷到 `apps/pet/public/petpacks/`，并打印每个包的 SHA-256 供核对。该目录被 `.gitignore` 排除，**永远不会被误提交**。

## 目录结构

```
apps/pet/
  main.js  preload.js        Electron 壳（窗口/托盘/穿透/IPC）
  social/                    Nostr 社交（身份/邀请/串门/回执）
  public/                    UI + 唯一资产真源
    index.html  mochi2d.js
    skins/maid-atelier/      UI 皮肤
    petpacks/index.json      形象包清单（模型实体不入库）
tools/workshop/              工坊编排（BUSL/专有；不含 GPL 二进制）
vendor/mochi2d/              渲染引擎源码（MIT，含本项目视差改动）
scripts/                     sync_assets / verify / doctor
providers/registry.json      工坊能力与依赖清单（doctor 消费）
```

## 工坊（可选）

上传图片 → 自动拆层 → 绑骨骼 → 出形象，靠的是外部工具链：ComfyUI、PSD2Live、See-through。
**这些工具不随本仓分发**，由使用者自装；`scripts/doctor.mjs` 只做检测，不支持时明确报错，不静默兜底。

Python 由使用者提供，通过 `PET_WORKSHOP_PY` 指定（缺省走 `PATH` 里的 `python`）。

## 测试与发布门

```bash
npm test              # node:test：契约/加密/共振/专注/帮助/痕迹/互认
npm run verify        # 结构/接线/行为/发布链自检（含 social 全量测试）
npm run doctor        # 环境与依赖自检（relay 直连不通为 WARN，不阻塞）
npm run build:verify  # 校验 dist 构建产物指纹
npm run e2e:resonance # 本地双机：共振/候选/预算/落盘
npm run e2e:focus     # 本地双机：安全码/专注/帮助包/收据
npm run e2e:manual    # 无 relay：仅手动码完成共振
npm run e2e:dom       # CDP 真 DOM：面板/卡片/互认/键盘/点击穿透/ reduced-motion
PET_RESONANCE_PROXY=http://127.0.0.1:7897 E2E_PUBLIC_RELAYS="wss://relay.damus.io,wss://nos.lol" npm run e2e:public
npm run package       # verify 后打 tar.gz（含模型；--no-assets 供 CI）
```

## 共振网络配置

| 变量 | 说明 |
| --- | --- |
| `PET_RESONANCE_RELAYS` | 逗号分隔的 relay 列表；未设置时用面板里保存的 relay，首次默认 damus/nos.lol/nostr.band |
| `PET_RESONANCE_PROXY` | HTTP CONNECT 代理（如 Clash `http://127.0.0.1:7897`）；wss 走代理，本机 ws:// 直连 |
| `PET_RESONANCE_POW_BITS` | PoW 难度，默认 16；本地/测试可用 4–8 |
| `PET_RESONANCE_PUBLISH_COOLDOWN_MS` | 发脉冲冷却，默认 600000（10 分钟）；测试设 0 |
| `PET_LOCAL_GROUP` / `PET_LOCAL_PORT` | 本地组播组/端口（默认 239.255.42.99:41234），设置页可开关，默认关 |
| `PET_SOCIAL_DIR` | 社交状态目录（默认 userData/social） |

本机 API 只接受同源 + `application/json` + 页面注入的一次性令牌（`x-pet-token`）；跨源页面无法发起 mutation。

V1 边界：没有好友列表/好友请求/私聊；消息只有固定状态/手势/邀请/帮助包；无自由文本/图片/文件/链接。

## 与上游的关系

渲染引擎是 [Mochi2D](https://github.com/)（MIT）的 vendor 副本，本项目在其上加了逐层深度视差：按每层深度改写 `uView` 实现视差与近大远小。改动在 `vendor/mochi2d/src`，可自行 `node scripts/build-lib.mjs` 重建 `public/mochi2d.js`。未启用深度时，渲染与官方 runtime 逐像素一致。