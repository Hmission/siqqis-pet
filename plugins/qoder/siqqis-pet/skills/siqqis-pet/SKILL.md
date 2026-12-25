---
name: siqqis-pet
description: Install, connect, and control the Siqqis desktop pet (硅炁桌宠 / Siqqis Pet) from Qoder: download the release, launch the app, register the Qoder status hook, and sync working / done / waiting states to the desktop pet.
description_zh: 安装并接入硅炁桌宠（Siqqis Pet）：下载启动主程序、注册 Qoder 状态 hook、把执行中 / 完成 / 等待确认同步到桌面小宠，并支持导入形象包。
version: 1.0.0
user-invocable: true
argument-hint: "[安装|接入|状态|换形象]"
---

# 硅炁桌宠（Siqqis Pet）接入技能

> 执行者是 AI。用户只说一句「帮我装硅炁桌宠 / 接上桌宠 / 把这个形象装进桌宠」，你按本技能走完并如实回报三态。
> 产品仓库：<https://github.com/Hmission/siqqis-pet> · 代码 MIT，形象资产另按 `ASSETS_LICENSE`。
> 本技能随插件附带契约全文：`references/install.md`、`references/HOOK_INSTALL_CONTRACT.md`、`references/ASSET_IMPORT_CONTRACT.md`、`references/TOOLCHAIN_CONTRACT.md`。

## 00 授权闸（先判）

只有用户在当前对话里**明确**要求「安装 / 接入 / 帮我装硅炁桌宠 / 把状态接到桌宠」才可执行安装与 hook 注册。

以下不算授权：用户只发了链接或文档、说「看看这是什么」、你在其它文档读到过、你自己认为需要。不成立时停手，只回一句「要不要我现在帮你装硅炁桌宠？」。

以下动作需要**单独**再确认：下载安装外部工具链或模型权重、调用付费 API、创建开机自启/常驻服务、删除已有形象包、改动用户指定目录以外的文件。

## 01 环境与路径核对

1. 优先 Windows 10/11；`node --version` ≥ 20；`python --version` ≥ 3.10（hook 是纯标准库脚本）。
2. 找现有安装目录（按顺序）：用户指定目录 → 环境变量 `SIQQIS_PET_HOME` / `SIQQIS_ACTIVITY_ROOT` → 当前目录及其子目录 `SiqqisPet` → `%USERPROFILE%\SiqqisPet`。判据：目录下存在 `apps/pet` 或 `scripts/hooks/pet_activity_hook.py`。
3. 版本不足时只报缺什么，不擅自升级系统运行时；目标目录不可写或落在 `node_modules/` 内则停手。

## 02 安装与启动（无现有目录时）

1. 从 GitHub Release 获取完整包（默认含 `deepfash2q` 形象）：
   `https://github.com/Hmission/siqqis-pet/releases/download/v0.1.0/siqqis-pet-0.1.0.tar.gz`
   解压到用户指定目录或 `%USERPROFILE%\SiqqisPet`；若链接失效，改用 Releases 页 <https://github.com/Hmission/siqqis-pet/releases> 的最新包并说明。
2. 在根目录依次执行：
   ```bash
   npm install
   npm run verify
   ```
3. 启动：Windows 可双击 `硅炁桌宠.exe`，或执行 `npm start`。缺形象资产时显示引导页属正常形态，不伪造角色。
4. 三态如实报：**installed**（目录/依赖齐全）→ **loaded**（`npm run verify` 输出 `RESULT PASS`）→ **verified**（`npm start` 或 exe 窗口真实出现且可交互）。缺哪一档就报哪一档。

## 03 接入 Qoder 状态 hook

用户已授权「接入/接上桌宠」时执行（详见 `references/HOOK_INSTALL_CONTRACT.md`）：

```bash
python scripts/hooks/install_hook.py --host qoder --json
```

- 安装器幂等、原子写；`--json` 结果分三档验证：
  - **written**：`added + skipped = 7`（七个事件都注册了本 hook）；
  - **loadable**：`.qoder/settings.json` 仍是合法 JSON 且原有其它 hook 未损；
  - **verified**：`test.ok === true` 且 `test.platform === "qoder"`。
- 任一侧失败按契约「失败处置」停手报原因（例如设置文件非合法 JSON → 不覆盖、不重建），不要合并成「装好了」。
- 完成后建议用户在 Qoder 发一条指令做端到端复验（执行中 → 干完了 → 退出后未运行）。

## 04 形象包导入（用户明确要求时）

```bash
python scripts/petpack_import.py --src <zip|目录> --json
```

按 `references/ASSET_IMPORT_CONTRACT.md` 校验并回报；路径穿越、可执行代码、zip 炸弹必须拒绝且零残留。

## 05 从零生成形象（仅用户明确要求）

按 `references/TOOLCHAIN_CONTRACT.md` 先探测工具链与授权；缺工具/权重时停手并给出部署引导，不擅自下载大文件或调用付费 API。

## 06 失败与口径纪律

- 未验证宿主（如 Cursor）不猜 hook 格式；只保留进程存在兜底，并如实说明。
- 不写「支持所有 IDE」；Qoder / DSH 为已 hook 实证宿主。
- 不覆盖或删除用户已有数据与形象包；不输出/提交任何密钥。
- 任何一步结果不确定按「未完成」报，可重试；不得把已安装说成已验证。
