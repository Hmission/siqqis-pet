# Siqqis Pet

<p><img src="apps/pet/public/icon.png" width="96" alt="Siqqis Pet logo"></p>

桌面桌宠：Electron 壳 + 本地 Node 核心 + Mochi2D 渲染（含逐层深度视差）。

**代码 MIT；美术资产单独授权；"siqqis / 硅炁" 商标保留。** 详见 `LICENSE`、`ASSETS_LICENSE`、`TRADEMARK`、`THIRD_PARTY_NOTICES.md`。

> 1.0 边界：**只做三件事**——IDE 状态播报、皮肤管理、形象生成。引擎与社交已剥离（社交能力在 `F:\siqqis`），不在本仓。

---

## 快速开始

```bash
npm install
npm run sync-assets     # 把角色模型从模型仓同步到 apps/pet/public/petpacks（模型不进 git）
npm start               # 或双击 PetLauncher.exe（无黑窗启动器）
```

没有模型也能启动，但会显示引导页而不是角色——这是有意的（不白屏、不假装有内容）。

## 能做什么

| 能力 | 需要什么 | 一句话 |
|---|---|---|
| **IDE 状态播报** | 无服务、无 GPU；只需 Python ≥3.10 装一个 hook | 在 IDE 里干活，脚下对应平台的小宠亮"执行中"，答完转"干完了" |
| **皮肤管理 / 衣橱** | 无外部服务、无 GPU | 切换已装形象；无资产时显示引导页 |
| **形象生成（从零）** | 图像 API + See-through + PSD2Live（三段独立） | 任一段缺件就走"资产接入" |
| **资产接入（已有成品）** | **无服务、无 GPU** | 把一个 zip 丢给 AI，说"装这个形象" |

## 交给 AI 做的事

安装、接入、装形象、补工具链，**执行者是 IDE 里的 AI，不是用户**。用户只说一句意图：

| 用户说 | AI 读哪份契约 | 落点 |
|---|---|---|
| 「帮我装桌宠」 | `install.md` | 装好 + 三态验收 |
| 「帮我接上 IDE」 | `docs/ai/HOOK_INSTALL_CONTRACT.md` | 注册 hook + 真跑一条事件验证 |
| 「装这个形象」（丢一个 zip/目录） | `docs/ai/ASSET_IMPORT_CONTRACT.md` | `scripts/petpack_import.py` 校验→落位→登记 |
| 「生成一个形象」 | `docs/ai/TOOLCHAIN_CONTRACT.md` | 三段服务依赖与缺件替代路径 |

三份契约都遵守同一套规矩：**授权闸 → 缺件就报缺什么 + 替代路径 → 三态（installed / loaded / verified）分开报**。缺一档就是没做完。

## 目录结构

```
apps/pet/
  main.js  preload.js        Electron 壳（窗口/托盘/穿透/IPC/local API）
  status/                    Node 状态源（activity_reader / process_probe / status_projection）
  workshop_capabilities.js   工坊能力图（与 Python 侧逐项对照）
  public/                    UI + 唯一资产真源
    index.html
    skins/                   UI 皮肤
    petpacks/index.json      形象包清单（模型实体不入库）
  dist/                      构建产物（壳强制改发此处，未构建即 409）
config/                      platforms / status_contract / workshop / petpack_import（阈值真源）
docs/ai/                     AI 消费侧三份契约
docs/ui/                     UI 契约（静息功耗 / 面板缩放锁定 / 小宠尺寸）
providers/registry.json      工坊能力与依赖清单
scripts/
  hooks/                     pet_activity_hook.py + install_hook.py
  pet_build.py               rig / build / verify（形象构建与指纹）
  petpack_import.py          外部成品资产接入
  verify.mjs  doctor.mjs  package.mjs  lint_frontend.mjs
  moc3_mesh.py  sync_assets.mjs
tools/                       工坊编排（不含 GPL 二进制）
vendor/mochi2d/              渲染引擎源码（MIT，含本项目视差改动）
```

## 模型资产从哪来

**角色模型不随本仓分发**，也不在任何 git 历史里。它是外部资源，来自模型部署仓。

```bash
# Windows PowerShell
$env:PET_MODELS_SRC = "D:\path\to\your\petpacks"
npm run sync-assets
```

必须显式提供来源（`PET_MODELS_SRC` 或 `--src`）；缺省时 `sync-assets` 明确报错退出，不静默拷贝。

同步会把 `<包名>/` 与 `index.json` 拷到 `apps/pet/public/petpacks/`，并打印每个包的 SHA-256 供核对。该目录被 `.gitignore` 排除，**永远不会被误提交**。

用户自己拿到的成品形象不必进模型仓——走 `docs/ai/ASSET_IMPORT_CONTRACT.md` 直接接入。

## 测试与发布门

```bash
npm test              # node:test：状态源 writer→reader 往返
npm run test:status   # 三档诚实规则（进程在只报 idle，永不假报 working）
npm run verify        # 结构/接线/契约/发布链自检
npm run verify:release# verify + UI 契约
npm run doctor        # 环境与依赖自检（缺件明确列出，不静默兜底）
npm run test:ui       # UI 布局契约
npm run e2e:dom       # CDP 真 DOM：穿透/皮肤/通知
npm run e2e:clean-boot# 干净开箱：空数据根真启动，验证不假亮/不假警/缺件可解释
npm run test:petpack  # 资产接入器：六类负例 + 零残留
npm run test:pack-persist # 形象选择跨重启保留（真启两次）
npm run build         # pet_build.py build --all
npm run build:verify  # 校验 dist 构建产物指纹
npm run package       # verify 后打 tar.gz（默认只带默认形象包；--all-assets 全量）
```

## 工坊（可选）

上传图片 → 自动拆层 → 绑骨骼 → 出形象，靠外部工具链：图像 API、See-through、PSD2Live。
**这些工具不随本仓分发**，由使用者自装；`scripts/doctor.mjs` 只做检测，缺件时明确报错并给替代路径，不静默兜底。

Python 由使用者提供，通过 `PET_WORKSHOP_PY` 指定（缺省走 `PATH` 里的 `python`）。

## 安全

本机 API 只接受同源 + `application/json` + 页面注入的一次性令牌（`x-pet-token`）；跨源页面无法发起 mutation。
形象包接入只收声明式资产：路径穿越、可执行代码（扩展名 + 魔数双判）、zip 炸弹一律拒绝，且**拒绝即零残留**。

## 与上游的关系

社交/共振能力已搬迁至 `F:\siqqis\social\`（保留原 MIT 声明），桌宠 1.0 不消费。状态、皮肤、生成三条能力完全自足，不依赖任何常驻服务。
