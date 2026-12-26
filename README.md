<div align="center">

<img src="apps/pet/public/icon.png" alt="Siqqis Pet logo" width="120" />

# 硅炁桌宠 · Siqqis Pet

**住进桌面的开源 AI 伙伴——桌宠前端 + 内嵌硅炁核心，一个包即全部服务。**

An open-source desktop companion for your IDE and desktop AI agents — see your agents working at a glance.

基于 Electron + 本地 Node 状态核心 + [Mochi2D](vendor/mochi2d)（MIT）+ 内嵌硅炁核心（`engine/`，本机 8899）构建 · 无需账号、无需云端

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Node.js](https://img.shields.io/badge/Node.js-%E2%89%A520-3c873a.svg)](package.json)
[![Electron](https://img.shields.io/badge/Electron-45-47848f.svg)](package.json)
[![Platform](https://img.shields.io/badge/platform-Windows%20(primary)%20%7C%20macOS%20%2F%20Linux%20dev-blue.svg)](#快速开始--quick-start)

</div>

---

## 📦 仓库 / Repository

- 仓库：[Hmission/siqqis-pet](https://github.com/Hmission/siqqis-pet)
- 维护者：[Hmission](https://github.com/Hmission)
- 开源协议：桌宠壳代码 **MIT**（[LICENSE](LICENSE)）；内嵌硅炁核心 **BUSL-1.1**（[engine/LICENSE](engine/LICENSE)，个人/非商用免费，2030-11-24 转 Apache-2.0，见 [NOTICE](NOTICE)）；角色模型、皮肤、立绘、图标等美术资产单独授权（[ASSETS_LICENSE](ASSETS_LICENSE)）；「siqqis / 硅炁」商标保留（[TRADEMARK](TRADEMARK)）。
- 欢迎 Star、Issue 与 Pull Request——让桌面上的数字伙伴更好用。

## 🐣 简介 / Intro

**中文**：硅炁桌宠是一个住在桌面右下角的透明置顶小宠：你在 IDE 或桌面 AI 办公软件里干活时，脚下对应平台的小宠会亮起「执行中」，答完转「干完了」，等你确认时变成「等待确认」。它不靠云端、不靠账号、不靠网络——状态来自本机 hook 写出的证据文件，渲染由本地 Mochi2D 完成，一条命令即可安装，一份 zip 即可换上一套形象。

**English**: Siqqis Pet is a transparent, always-on-top desktop companion. While you work in your IDE or desktop AI workspace, the little pet at your feet lights up as *working*, turns to *done* when the answer finishes, and waits when you need to approve something. No cloud, no account, no network: status comes from local hook evidence, rendering is local via Mochi2D, installation is one command, and a zip is all it takes to swap in a new character.

> **单发行包（0.5.0 起）= 全部服务**：本仓同时包含桌宠前端（`apps/pet`）与内嵌硅炁核心（`engine/`，`siqqis-core` 剖面，本机 `127.0.0.1:8899`）。启动桌宠时自动拉起本仓 core（单实例锁 + 崩溃自动拉起），不依赖任何外部目录或常驻服务；旧的独立核心/发行路径已并入本仓，不再单独区分。
>
> **能力面**：桌宠壳三条主能力（IDE 状态播报 · 形象与衣橱管理 · 形象生成/资产接入）完全自足；内嵌核心提供收件箱/邮件、待办（演化审批）、受控对话、家门防壁、成长、体征/观测等具身面（左栏入口，经本机回环 `8899`），以及周期调度（产品硬不变量 + 巡逻 + RSI 五相位）。连不上时如实显示「未连接」不造假，写操作走本机一次性令牌。`PET_EMBODIMENT=off` 可关闭具身面。
>
> **模型配置**：发行包不携带任何 API Key，在左栏「模型」面板填写 API Key / 模型名 / 接口地址 / Provider（保存在本机 `engine/data/model_config.json`，不回显、不入包），对话与后台系统调用共用；契约 [docs/ui/MODEL_CONFIG_CONTRACT.md](docs/ui/MODEL_CONFIG_CONTRACT.md)。**母子连仓**：把已有项目仓登记为肢体用 `python engine/scripts/governance/repo_link.py add --path <项目>`（详见 [install.md](install.md) §05 与 [docs/design/SINGLE_RELEASE_PACKAGE.md](docs/design/SINGLE_RELEASE_PACKAGE.md)）。路线图与各波契约： [docs/ui/EMBODIMENT_CAPABILITIES_ROADMAP.md](docs/ui/EMBODIMENT_CAPABILITIES_ROADMAP.md)。

## 🖼 界面预览 / Preview

| 预览 1 | 预览 2 |
|---|---|
| <img src="docs/assets/preview/preview-01.png" width="420" alt="界面预览 1"> | <img src="docs/assets/preview/preview-02.png" width="420" alt="界面预览 2"> |
| <img src="docs/assets/preview/preview-03.png" width="420" alt="界面预览 3"> | <img src="docs/assets/preview/preview-04.png" width="420" alt="界面预览 4"> |
| <img src="docs/assets/preview/preview-05.png" width="420" alt="界面预览 5"> | <img src="docs/assets/preview/preview-06.png" width="420" alt="界面预览 6"> |
| <img src="docs/assets/preview/preview-07.png" width="420" alt="界面预览 7"> | 🎬 **演示视频**（点击进入 GitHub 文件页播放）：<br>[Claude 演示](docs/assets/preview/demo-claude.mp4)<br>[DeepSeek 演示](docs/assets/preview/demo-deepseek.mp4)<br>[Gemini 演示](docs/assets/preview/demo-gemini.mp4)<br>[Qoder 演示](docs/assets/preview/demo-qoder.mp4) |

## 💡 项目理念 / Why This Project

1. **给 AI 看的软件，也给 AI 用**。不只是人类点按钮：安装、接 IDE、装形象、生成形象都写成了 AI agent 可直接执行的契约（授权闸 → 三态验收 → 失败如实报），人只说一句意图，AI 负责跑完。
2. **诚实优先于好看**。没装 hook、没证据的宿主，小宠只报 `idle / offline / unknown`，**永不假报 working**；没同步模型时显示引导页，不伪造角色、不白屏、不假装有内容。
3. **安静是基本礼貌**。桌面宠不该是性能杀手：静息 2.5 秒后 **0 帧 / 0 挂起 rAF / DWM 0**，运行态单 ticker 限帧 30fps，主画布像素比有上限——见 [静息功耗契约](docs/ui/PET_IDLE_POWER_CONTRACT.md)。
4. **本地优先、离线可用**。状态播报、衣橱换肤、资产接入三条主路都不需要 GPU、不需要网络、不需要登录；只有「从零生成形象」才依赖外部工具链。

## ✨ 功能特性 / Features

| 中文 | English |
|---|---|
| 🔴 **IDE 状态播报**：Qoder / DeepSeek Harness（DSH）hook 真机验证；其它宿主自动退回「进程存在」档（只报 idle/offline，绝不假亮） | IDE activity broadcast: verified hooks for Qoder & DeepSeek Harness (DSH); other hosts fall back to process-presence evidence (never fakes *working*) |
| 👥 **一舞台多小宠**：主宠 + 最多 4 只平台小宠（Qoder / Cursor / DeepSeek / 豆包 / WorkBuddy），谁在动谁亮 | Main pet + up to 4 per-platform mini pets; only active platforms take slots |
| 🎭 **动作与表情**：19 个角色统一 22 组动作（含 5 个旧 model.* 动作）+ 12 个表情（原 7 + 得意/疑惑/嫌弃/兴奋/委屈全角色补齐） | Actions & expressions: all characters share 22 motion groups and 12 expressions (7 base + 5 new) |
| 🎨 **形象衣橱**：多形象包切换、变体、配饰显隐、主题皮肤、音效开关，跨重启保留选择 | Wardrobe: switch packs, variants, accessories, themes, sound bus; selection persists across restarts |
| 🪄 **形象生成（可选）**：上传立绘 → 拆层 → 绑骨 → 出可动 `.moc3` 形象；provider 可插拔 | Optional character workshop: image → layer split → rig → animated `.moc3`; pluggable providers |
| 📦 **资产接入**：把一个 zip / 目录交给 AI 即可安装；路径穿越、可执行代码、zip 炸弹全部拒绝且零残留 | Asset import: hand a zip/dir to an AI; path traversal, executables, zip bombs rejected with zero residue |
| 🌌 **逐层深度视差**：按 `depth.json` 给每层做深度位移与缩放，鼠标移动 / 静息巡游都有空间感 | Per-layer depth parallax from `depth.json` with pointer-follow and gentle idle camera drift |
| 🌙 **静息功耗契约**：2500ms 无外部活动 → 全停（0 帧 / 0 rAF / CSS 动画暂停）；单 ticker 30fps；主画布 `maxPixelRatio=1.5` | Idle power contract: full stop after 2.5s of no external activity (0 frames / 0 rAF / CSS paused); single ticker at 30fps; `maxPixelRatio=1.5` |
| 🔒 **本机 API 安全**：只监听 `127.0.0.1`，写操作校验同源 + JSON + 页面注入的一次性令牌 | Local API security: loopback only, same-origin + JSON + per-process token for mutations |
| 🤖 **AI 可执行契约**：`install.md` + 三份 AI 契约，授权闸 / 三态验收 / 缺件替代路径全写明 | AI-executable contracts: authorization gate, tri-state verification, missing-tool fallback paths |
| 🧷 **内嵌硅炁核心（随包）**：左栏 待办 / 邮件 / 对话 / 家门 / 成长 / 模型 入口经本机回环连本仓 `engine/` 核心（8899）；周期调度 + 单实例监督 + SQLite 单库；不可达诚实提示；`PET_EMBODIMENT=off` 关闭具身面 | Embedded siqqis core shipped in-repo: inbox / todos / chat / home-guard / growth / model panels via loopback; scheduled invariants, single-instance supervisor, SQLite store; honest unavailable state |

## 🖥 支持的宿主 / Host Support

| 宿主 | 状态来源 | 当前状态 |
|---|---|---|
| [Qoder](https://qoder.cn/) | T0 hook + 进程存在 | ✅ hook 注册格式已真机验证（`install_hook.py --host qoder`） |
| DeepSeek Harness（DSH） | T0 hook + 进程存在 | ✅ hook 注册格式已真机验证（`install_hook.py --host dsh`） |
| Cursor | 进程存在（T2） | ⛔ hook 注册 API **未真机验证**，安装器明确拒绝；可用 T2 档报 idle/offline |
| WorkBuddy / 千问办公 / 豆包 / 其它 AI 桌面 | 进程存在（T2） | 🧭 通用架构天然兼容（本地状态面 + 进程兜底）；hook 适配与插件市场上架路线见 [社区发布手册](docs/distribution/PLUGIN_COMMUNITIES.md) |

> 证据三档诚实规则：**T0** = hook 文件（默认 90s 保鲜，`working` 600s）；**T2** = 进程名枚举（命中只报 `idle`，未命中 `offline`，失败 `unknown`）。没有证据就报没有证据，永不把「开着」说成「在干活」。

## 🚀 快速开始 / Quick Start

前置：Node.js **≥ 20**；Python **≥ 3.10**（核心引擎 + hook 均需要，`python` 在 PATH）。

推荐安装位置：**`D:\siqqis`**（盘根下独立目录；不要放进项目仓或 C 盘用户目录深处）。完整契约见 [install.md](install.md)。

```bash
git clone https://github.com/Hmission/siqqis-pet.git D:\siqqis   # 或下载 release tar.gz 解压到 D:\siqqis
cd D:\siqqis
npm install                                        # 桌宠壳：Electron 等
python -m pip install -r engine/requirements.txt   # 内嵌硅炁核心依赖
npm run sync-assets        # 可选：把角色模型同步进来（需 PET_MODELS_SRC；不跑也能启动，显示引导页）
npm start                  # 或 Windows 双击 硅炁桌宠.exe（无黑窗启动器）
```

启动后桌宠自动拉起本仓 core（`127.0.0.1:8899`，`/healthz` 应返回 `profile=siqqis-core`、`routes=18`）。在左栏「模型」面板填写模型 API Key 后即可对话；把已有项目登记为肢体用：

```bash
python engine/scripts/governance/repo_link.py add --path D:\work\my-project --id my-project
```

接上 IDE 状态（每个宿主单独授权，幂等、带写后自验；Qoder 用户级可加 `--settings C:\Users\<你>\.qoder-cn\settings.json`）：

```bash
python scripts/hooks/install_hook.py --host qoder --json
# 或： --host dsh --settings <hooks.json> --json
```

模型资产不随 git 分发（见 [ASSETS_LICENSE](ASSETS_LICENSE)）。拿到成品形象包走 [资产接入契约](docs/ai/ASSET_IMPORT_CONTRACT.md)；想从零生成形象见 [工具链契约](docs/ai/TOOLCHAIN_CONTRACT.md)。

### 插件市场 / Plugins

- **DeepSeek Harness（DSH）**：独立插件仓 [Hmission/dsh-siqqis-pet](https://github.com/Hmission/dsh-siqqis-pet)，安装 `dsh plugin --profile web add github:Hmission/dsh-siqqis-pet`；连接后自动同步 DSH 任务状态到桌宠。
- **Qoder / 千问办公 / WorkBuddy**：插件包源码在 `plugins/`（Qoder 插件为 Skill + 接入契约 ZIP；其余为千问 Skill、WorkBuddy Skill+Hook 备包，待平台提审）。上架路线与进度见 [社区发布手册](docs/distribution/PLUGIN_COMMUNITIES.md)。

### 验证与发布门

```bash
npm test                 # node:test：状态源 writer→reader 往返
npm run test:status      # 状态三档诚实规则（进程在只报 idle，永不假报 working）
npm run verify           # 结构 / 接线 / 契约 / 前后端死代码门 + 状态行为门
npm run doctor           # 环境与依赖自检（缺件明确列出，不静默兜底）
npm run test:ui          # Electron + CDP：UI 布局与交互契约
npm run test:idle-perf   # Electron + CDP：静息 0 帧 / 30fps / 像素比上限
npm run e2e:clean-boot   # 干净开箱：空数据根真启动，不假亮 / 不假警 / 缺件可解释
npm run test:petpack     # 资产接入器：六类负例 + 正例 + 零残留
npm run test:pack-persist# 形象选择跨重启保留（真启两次）
npm run build            # 构建形象包（pet_build.py）
npm run package          # verify 后打单发行包 tar.gz（默认只带默认形象包；--all-assets 全量）
# ── 内嵌硅炁核心门 ──
npm run test:core        # python -m unittest discover -s tests -q（核心契约/模型解析/连仓等）
npm run verify:engine    # python scripts/verify_engine.py（核心必需件 + daemon 导入闭包）
npm run verify:core      # verify_engine + test:core + scan_purity.py --include-engine
npm run purity           # 品牌中立扫描（tracked 文本 + 路径名 0 命中）
npm run release:check    # 发布门（版本一致/测试/worktree/payload/purity/audit/release）
```

> 干净克隆（无模型资产）下 `npm run verify` 应保持 PASS；缺模型时 `doctor` 给 WARN（引导页形态）而非 FAIL。

## 🧠 开发者视角 · 底层设计 / Under the Hood

> 不下载、不启动也能看懂我们怎么把「桌面桌宠 + AI 状态面」做扎实。详细契约在 `docs/`。

### 1) 诚实状态源：证据分级、原子写、零常驻服务

- **写方**：`scripts/hooks/pet_activity_hook.py`（纯标准库，把 IDE 事件写到 `<SIQQIS_ACTIVITY_ROOT>/data/runtime/pet_activity.json`、`pet_activity_events.jsonl`，并把 stdin payload 脱敏摘要追加到 `pet_activity_messages.jsonl` 供执行链路排障）。
- **读方**：`apps/pet/status/*`（零 Python）在壳内本地投影 `siqqis.pet.status.v1`，前端每 5s 拉取本地 `/api/pet/status`。
- **分状态保鲜**：默认 T0 证据 90s，`working` 用 600s 长窗口覆盖长任务与纯思考段（`config/status_contract.json` 为阈值唯一真源）。
- **证据三档**：T0(hook) > T2(进程枚举)；T2 命中只报 `idle`，**永不报 working**。枚举失败返回 `null` → `unknown`，不把「查不到」说成「没运行」。
- **主进程不阻塞**：进程探针 `tasklist` 单次约 0.7s，已改 TTL 缓存 + 后台异步刷新（[§5.1](docs/ui/PET_IDLE_POWER_CONTRACT.md)），状态轮询不再卡住 Electron 事件循环。

### 2) 渲染与性能契约：静息时真的停下来

- **窗口**：Electron 透明无边框置顶窗，`transparent + frame:false + alwaysOnTop("screen-saver")`；自动点击穿透（`setIgnoreMouseEvents(autoIgnore,{forward:true})` + 命中测试），顶部三点拖窗，四边缩放。
- **渲染**：`Mochi2D 0.24.1`（MIT，源码在 `vendor/mochi2d`，含本项目逐层深度视差改动）加载 `.moc3`；`depth.json` 提供每层深度与相机参数。
- **静息功耗契约**（2026-12-15 落地，实测验证）：
  - 应用层**单 rAF ticker** 收编深度视差 / 生命感参数 / 身体律动 / 注视 / 屏幕脉冲，累加器限帧 **30fps**；
  - **2500ms 无外部活动 → 静息**：取消 rAF、停模型 Stage、停装饰 CSS 动画（`body.perf-idle`），画布保留最后一帧；指针 / 状态签名变化 / 通知 / 托盘 / 窗口显示即时唤醒；
  - 主画布 `maxPixelRatio = 1.5`（默认 `Infinity` 在 4K/高缩放下会按 DPR 全量分配）；
  - 实测：静息 DWM **0**、renderer/GPU **0**、帧增量 **0**；活跃 30fps ≈ **0.29 核**（renderer 12.5% + GPU 13.3% + main 3.1%）；唤醒后按 stage `last=0` 重计时，物理/动作不跳帧。

### 3) 面向 AI Agent 的执行契约

用户只说一句意图，执行者是 AI：

| 用户说 | AI 读哪份契约 | 落点 |
|---|---|---|
| 「帮我装桌宠」 | [install.md](install.md) | 授权闸 → 安装 → installed / loaded / verified 三态逐档报 |
| 「帮我接上 IDE」 | [HOOK_INSTALL_CONTRACT.md](docs/ai/HOOK_INSTALL_CONTRACT.md) | 注册 hook + 写后自验（written / loadable / verified） |
| 「装这个形象」 | [ASSET_IMPORT_CONTRACT.md](docs/ai/ASSET_IMPORT_CONTRACT.md) | 安全校验 → 落位 → 索引 → 构建 → 衣橱切换验证 |
| 「生成一个形象」 | [TOOLCHAIN_CONTRACT.md](docs/ai/TOOLCHAIN_CONTRACT.md) | 三段服务依赖（图像 API / See-through / PSD2Live）与缺件替代 |

三份契约共用同一套规矩：**授权闸（不把链接当授权）→ 三态分开报（缺一档即未完成）→ 缺件报缺什么 + 替代路径 → 不静默兜底**。

### 4) 资产与安全

- **资产接入校验**（`scripts/petpack_import.py`）：路径穿越、绝对路径、可执行代码（扩展名 + 魔数双判）、zip 炸弹、符号链接、包内重复、ID 冲突全部在落盘前拒绝，**拒绝即零残留**。
- **本机 API**：只监听 `127.0.0.1:2456+`；`/api/workshop/*` POST 校验同源 + `application/json` + 页面注入的一次性令牌（`x-pet-token`）；GET 状态面只读。
- **进程探针**：主进程启动预热 + TTL 缓存 + 后台异步刷新，未预热的一次性调用保持同步语义（兼容测试）。
- **依赖边界**：GPL 工具（ComfyUI / PSD2Live）与 See-through 权重不随仓分发，只做检测与编排；第三方组件声明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

### 5) 工程门与测试

- 静态门：`verify.mjs`（必需件 / 接线 / 契约 / 脚本 / 行为断言门）+ `lint_frontend.mjs`（死 CSS id / 死 `$()` / 未加载脚本 / CSS 结构）。
- 行为门：`node:test` 状态往返、状态三档诚实规则、状态面形状、资产接入六类负例、UI 布局、静息功耗、干净开箱、跨重启持久化。
- 所有门在干净克隆上可跑通（无模型资产时按引导页形态通过）。

## 📚 文档 / Docs

| 文档 | 说明 |
|---|---|
| [install.md](install.md) | **安装与连仓唯一事实源**（装到哪 / 怎么装 / 模型 Key / 三态验收 / 连仓 / 升级回滚卸载） |
| [docs/design/SINGLE_RELEASE_PACKAGE.md](docs/design/SINGLE_RELEASE_PACKAGE.md) | 单发行包契约（桌宠 + 内嵌硅炁核心：目录地图 / 路径默认值 / 连仓 / 边界） |
| [docs/design/CORE_RUNTIME.md](docs/design/CORE_RUNTIME.md) | 硅炁核心运行时（core 8899 / 18 路由 / 调度 / SQLite / 监督器 / 模型解析链） |
| [docs/BRAND_NEUTRALITY_CONTRACT.md](docs/BRAND_NEUTRALITY_CONTRACT.md) | 品牌中立契约（三词禁用 / 扫描器口径） |
| [docs/ai/HOOK_INSTALL_CONTRACT.md](docs/ai/HOOK_INSTALL_CONTRACT.md) | IDE 接入契约（hook 注册 + 三态验收 + 宿主支持矩阵） |
| [docs/ai/ASSET_IMPORT_CONTRACT.md](docs/ai/ASSET_IMPORT_CONTRACT.md) | 成品形象 zip/目录接入契约（安全校验 + 零残留） |
| [docs/ai/TOOLCHAIN_CONTRACT.md](docs/ai/TOOLCHAIN_CONTRACT.md) | 形象生成三段服务依赖与部署调用契约 |
| [docs/ui/PET_IDLE_POWER_CONTRACT.md](docs/ui/PET_IDLE_POWER_CONTRACT.md) | 静息功耗契约（单 ticker / 30fps / 静息全停 / 像素比上限） |
| [docs/ui/EMBODIMENT_CAPABILITIES_ROADMAP.md](docs/ui/EMBODIMENT_CAPABILITIES_ROADMAP.md) | siqqis 具身桥能力回归路线图（W0–W7 波次 + 各波契约索引） |
| [docs/ui/AI_WORKSHOP_CONTRACT.md](docs/ui/AI_WORKSHOP_CONTRACT.md) | AI 新形象工坊契约（一级 tab / 能力门控 / 指南针提示词） |
| [docs/ui/PANEL_SCALE_LOCK_CONTRACT.md](docs/ui/PANEL_SCALE_LOCK_CONTRACT.md) | 面板缩放与锁定契约 |
| [docs/ui/PET_SMALL_PET_SIZE_CONTRACT.md](docs/ui/PET_SMALL_PET_SIZE_CONTRACT.md) | 小宠显示尺寸契约（234px） |
| [docs/APP_INTRO_COPY.md](docs/APP_INTRO_COPY.md) | 对外介绍文案库（短 / 标准 / 极简，多平台） |
| [docs/distribution/PLUGIN_COMMUNITIES.md](docs/distribution/PLUGIN_COMMUNITIES.md) | 开源与插件社区发布手册（GitHub / DSH / Qoder / 千问办公 / WorkBuddy / 豆包） |
| [docs/INDEX.md](docs/INDEX.md) | 文档总索引 |
| [CHANGELOG.md](CHANGELOG.md) | 更新日志（Keep a Changelog） |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 贡献指南（开发 / 测试 / 提交规范） |
| [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) | 行为准则 |
| [SECURITY.md](SECURITY.md) | 安全策略与漏洞报告 |
| [ASSETS_LICENSE](ASSETS_LICENSE) / [TRADEMARK](TRADEMARK) | 美术资产许可与商标声明 |

## 🤝 贡献 / Contributing

欢迎 Issue、PR、文案与测试补充。先读 [CONTRIBUTING.md](CONTRIBUTING.md)：一个 PR 只做一件事、提交前跑 `npm run verify` 与相关行为门、遵循 Conventional Commits。参与即表示同意遵守 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。

## 💬 联系 / Contact

- 邮箱 / Email：[qiaomimi1314@gmail.com](mailto:qiaomimi1314@gmail.com)
- GitHub：[Hmission](https://github.com/Hmission)

## 📄 License

桌宠壳代码采用 **MIT**，见 [LICENSE](LICENSE)；内嵌硅炁核心（`engine/`、`ui/`、`social/`、`adapters/`、`install.py`、`launch.py`）采用 **BUSL-1.1**（个人/非商用免费，2030-11-24 转 Apache-2.0），见 [engine/LICENSE](engine/LICENSE) 与 [NOTICE](NOTICE)。
角色模型、皮肤、立绘、图标等美术资产**不在 MIT 范围内**，见 [ASSETS_LICENSE](ASSETS_LICENSE)。
"siqqis / 硅炁 / Siqqis Pet" 名称与图形标识为权利人保留商标，见 [TRADEMARK](TRADEMARK)。
第三方组件与许可见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
