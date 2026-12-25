---
name: siqqis-pet
description: 给 WorkBuddy 配一只硅炁桌宠（Siqqis Pet）：安装启动桌宠主程序、导入形象包，并在支持 hook 的宿主上把任务状态同步到桌面小宠。适用于用户提到桌宠、桌面宠物、硅炁、Siqqis 时。
version: 1.0.0
---

# 硅炁桌宠（Siqqis Pet）· WorkBuddy Skill + Hook 包

> 执行者是 AI。用户明确说「装硅炁桌宠 / 接上桌宠 / 帮我启动桌宠 / 装这个形象」时，按本技能执行并如实回报。
> 主仓：`https://github.com/Hmission/siqqis-pet`（代码 MIT；形象资产另按 `ASSETS_LICENSE`）。
> 契约全文：`references/install.md`、`references/HOOK_INSTALL_CONTRACT.md`、`references/ASSET_IMPORT_CONTRACT.md`、`references/TOOLCHAIN_CONTRACT.md`。

## 1. 授权闸

只有用户当前对话**明确**要求安装/接入/启动/装形象才动手；只发链接、「看看这是什么」不算授权。此时停手只问一句「要不要我现在帮你装硅炁桌宠？」。

需单独确认：安装外部工具链/模型权重、调用付费 API、创建开机自启或后台常驻、覆盖或删除用户已有形象包。

## 2. 环境核对

1. Windows 10/11 优先；`node --version` ≥ 20；`python --version` ≥ 3.10。
2. 查找现有安装：用户指定目录 → `SIQQIS_PET_HOME` / `SIQQIS_ACTIVITY_ROOT` → 当前目录及 `SiqqisPet` 子目录 → `%USERPROFILE%\SiqqisPet`（判据：存在 `apps/pet` 或 `scripts/hooks/pet_activity_hook.py`）。
3. 目标目录可写且不在 `node_modules/` 内；缺运行时只报缺失项，不擅自升级。

## 3. 安装与启动（无现有目录时）

1. 从 GitHub Release 下载完整包：
   `https://github.com/Hmission/siqqis-pet/releases/download/v0.1.0/siqqis-pet-0.1.0.tar.gz`
   解压到用户指定目录或 `%USERPROFILE%\SiqqisPet`；失效时从 `https://github.com/Hmission/siqqis-pet/releases` 取最新包并说明。
2. 根目录执行：
   ```bash
   npm install
   npm run verify
   ```
3. 启动：Windows 双击 `硅炁桌宠.exe` 或 `npm start`。缺形象资产显示引导页属正常，不伪造角色。
4. 三态如实报：**installed** → **loaded**（`npm run verify` 输出 `RESULT PASS`）→ **verified**（窗口真实出现可交互）。

## 4. 状态同步（按宿主实证程度诚实处理）

- 本包附带 `hooks/pet_activity_hook.py`（纯标准库，落盘 `<root>/data/runtime/pet_activity.json` + 事件流水），与主仓 `scripts/hooks/pet_activity_hook.py` 同版本。
- Qoder / DSH 为已实证宿主：接入命令 `python scripts/hooks/install_hook.py --host qoder --json` 或 `--host dsh --json`，按 `references/HOOK_INSTALL_CONTRACT.md` 三态验收（written / loadable / verified）。
- WorkBuddy 的 Hook 注册格式尚未在本仓真机验证；不要臆造格式写入 WorkBuddy 用户配置。未接入前桌宠按「进程存在档」只显示运行中静息 / 未运行，不假报执行中；如实告知用户该限制。
- 如 WorkBuddy 支持第三方插件市场地址或本地导入，可按包内结构分发；公开商店自助入口待官方确认后再提审。

## 5. 装形象 / 生成形象（用户单独要求时）

- 成品形象：`python scripts/petpack_import.py --src <zip|目录> --json`，按 `references/ASSET_IMPORT_CONTRACT.md` 校验；异常包拒绝且零残留。
- 生成形象：按 `references/TOOLCHAIN_CONTRACT.md` 先探测工具链与授权；缺件停手给引导，不擅自下载权重或调用付费 API。

## 6. 纪律

- 不写「支持所有 IDE」；只陈述 Qoder / DSH 已 hook 实证。
- 不覆盖/删除用户数据与形象包；不回显密钥；不改用户指定目录以外的文件。
- 不确定按「未完成」报，可重试；不得把已安装说成已验证。
