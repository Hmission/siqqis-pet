# Siqqis Pet

桌面桌宠：Electron 壳 + 本地 Node 核心 + Mochi2D 渲染（含逐层深度视差）。

**代码 MIT；美术资产单独授权；"siqqis / 硅炁" 商标保留。** 详见 `LICENSE`、`ASSETS_LICENSE`、`TRADEMARK`、`THIRD_PARTY_NOTICES.md`。

---

## 快速开始

```bash
npm install
npm run sync-assets     # 把角色模型从模型仓同步到 public/petpacks（模型不进 git）
npm start               # 或双击 start_pet.cmd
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

未指定时默认读本机开发路径（见 `scripts/sync_assets.mjs` 顶部），第一次用请显式设置。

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

## 测试

```bash
npm test          # node:test，社交与状态机
npm run verify    # 启动/渲染/资产/许可 四项自检
```

## 与上游的关系

渲染引擎是 [Mochi2D](https://github.com/)（MIT）的 vendor 副本，本项目在其上加了逐层深度视差：按每层深度改写 `uView` 实现视差与近大远小。改动在 `vendor/mochi2d/src`，可自行 `node scripts/build-lib.mjs` 重建 `public/mochi2d.js`。未启用深度时，渲染与官方 runtime 逐像素一致。