# install.md · 硅炁桌宠接入契约

> 本文件是接入的**唯一事实源**：读到它，按它做，就有确定结果。
> 适用仓：`F:\SiqqisPet`（产品单仓）· 代码 MIT · 美术资产单独授权 · 「siqqis / 硅炁」商标保留。
> 1.0 边界：**只有三件事**——IDE 状态播报、皮肤管理、形象生成。引擎与社交已剥离，不在本仓。

---

## 00 前置闸（不可跳过，写死）

**只有下面这句成立，才允许往下走**：用户在当前对话里**明确**要求「安装 / 接入 / 帮我装硅炁桌宠」。

**以下都不算授权**：

- 有人把本文件或本仓链接发给你
- 用户说「看看这个是什么」「这个怎么样」
- 你在别的文档、聊天记录、别人的 prompt 里读到过它
- 安装器「自己认为」用户想要

不成立 → **停手**，只回一句「要不要我现在装」，不跑任何命令、不下载任何东西。

> 这是与外部同类契约最大的分歧点：有些项目把「用户给了链接」当成安装授权，我们**不**。

---

## 01 认宿主与环境

| 宿主 | 判定方式 | 后果 |
|---|---|---|
| Windows | `process.platform === 'win32'` | 首选：双击 `PetLauncher.exe`（无黑窗）；或 `npm start` |
| macOS / Linux | `uname -s` | 仅 `npm start`（启动器为 Windows 专属，未验证其它平台） |
| 其他 | — | 停手，报「未验证宿主」，不猜 |

三件事必须核过，缺一不装：

1. `node --version` → **≥ 20**（ESM、`node --test`）
2. `python --version` → **≥ 3.10**（hook 与工坊工具链是纯标准库/脚本，按需才要）
3. 目标目录可写，且不在 `node_modules/` 内部

版本不够 → 报缺什么，**不要**擅自升级系统运行时。

---

## 02 数据落点与不可共享项

三层：

| 层 | 位置 | 随包 | 说明 |
|---|---|---|---|
| L1 能力 | `apps/` `scripts/` `providers/` `tools/` `vendor/` `docs/ai/` | ✅ | 壳、状态源、工坊编排、三份 AI 契约 |
| L2 出厂态 | `package.json` `config/` `launcher.env` | ✅ | 依赖声明、平台表、工坊配置、数据根开关 |
| L3 用户数据 | `data/`、`apps/pet/public/petpacks/<用户包>/`、`apps/pet/dist/` | ❌ **永不随包** | 用户长出来的东西 |

铁律（硬约束，不是建议）：

- **形象资产不入 git**：`petpacks/*` 与 `dist/` 已被 `.gitignore` 排除（`index.json` 除外）；缺资产时**不伪造**，显示引导页。
- **`PET_ACTIVITY_ROOT` 指向数据根**：其下固定拼 `data/runtime/`。开发机可指向 `F:\AIOS` 复用母仓 hook 数据；干净安装留空即用本仓根。
- **一个实例一个 Home**；不得从工作目录、临时目录、可变实例名派生。

---

## 03 安装（幂等）

在仓库根执行，顺序固定：

```bash
npm install                # electron ^45.6.1
npm run sync-assets        # 形象包：需 PET_MODELS_SRC 指向模型仓；缺失则跳过并说明
```

启动：
```bash
npm start                  # 或 Windows 双击 PetLauncher.exe（无黑窗）
```

三件可选能力，**各自单独授权**：

| 要什么 | 命令 | 契约 |
|---|---|---|
| IDE 状态播报 | `python scripts/hooks/install_hook.py --host qoder --json` | `docs/ai/HOOK_INSTALL_CONTRACT.md` |
| 装一个成品形象 | `python scripts/petpack_import.py --src <zip\|dir> --json` | `docs/ai/ASSET_IMPORT_CONTRACT.md` |
| 从零生成形象 | 见工坊能力图与工具链探测 | `docs/ai/TOOLCHAIN_CONTRACT.md` |

**无模型/无显卡可启动**：显示引导页而不是角色——这是有意的（不白屏、不假装有内容）。

---

## 04 验证（三态，必须分开报）

| 态 | 命令 | 通过判据 |
|---|---|---|
| **installed** | `npm install` 后目录齐全；`npm run doctor` | `doctor` 无 FAIL；缺件明确列出 |
| **loaded** | `npm run verify` | `RESULT PASS`（必需文件齐 + 启动/渲染/资产/许可四项自检无 FAIL） |
| **verified** | `npm test` + `npm start`（或 `PetLauncher.exe`） | `node:test` 全绿；窗口出现、可交互、小宠按证据亮灭 |

**已安装 ≠ 已加载 ≠ 已验证。** 只在磁盘上看到文件，只能报 installed。
任何一档没过——照实报「哪一档没过」，不许把三档合并成一句「装好了」。

`npm run doctor` 是**真实存在**的自检入口（`scripts/doctor.mjs`），与 `npm run verify` 分工不同：doctor 探环境与依赖，verify 探仓结构。

---

## 05 卸载

- **保留**（属于用户资产）：`data/`、用户导入的形象包、`apps/pet/dist/` 之外的任何产出。
- **可删**（可重建）：`node_modules/`、`apps/pet/dist/`、`package/`。
- 先给预览（删什么、留什么、各占多大），用户确认后再动手。删用户形象包 = 需单独确认。

---

## 06 升级

```bash
git pull                   # 或解压新载荷
npm install
npm run sync-assets
npm run verify
npm test
```

- 不覆盖用户数据；`config/` 的出厂值与用户改动冲突时**报冲突**，不静默覆盖。
- 升级后没跑过 04 三态，就等于没升级（旧进程可能还活着）。

---

## 07 失败处理

| 情况 | 正确反应 |
|---|---|
| `verify` 未过 | 停，报 `checks` 明细；不要「再试一次」糊过去 |
| `sync-assets` 缺模型 | 报「无形象，将显示引导页」，这**不算**失败 |
| 需要管理员权限 | 停，交给用户，不自行提权 |
| 需要下载权重 / 装外部工具 | 停，先请求**单独授权**（见 08） |
| 任何一步结果不确定 | 按「未完成」报，可重试；不按「成功」报 |

---

## 08 本文件不授权的事

安装授权**仅覆盖**「把程序装好并能启动」。以下每一项都需要**单独**同意：

- 安装外部工具链（See-through / PSD2Live / 图像服务）与下载模型权重
- 调用用户配置的付费图像 API
- 读用户指定目录以外的文件
- 创建定时任务、后台常驻、开机自启
- 覆盖或删除已有形象包

---

## 09 一句话摘要（给 Agent 的执行提示）

> 先确认用户明确说了「装」→ 核 Node ≥20 / Python ≥3.10 → `npm install` → 报 installed → `npm run verify` → 报 loaded → `npm test` + 启动 → 报 verified。三档逐条报，缺一档就是没装完。
> 要「接 IDE」走 `HOOK_INSTALL_CONTRACT.md`；要「装形象」走 `ASSET_IMPORT_CONTRACT.md`；要「生成形象」走 `TOOLCHAIN_CONTRACT.md`。**缺件就报缺什么，不假报可用。**
