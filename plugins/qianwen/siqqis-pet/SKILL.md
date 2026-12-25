---
name: siqqis-pet
description: 启动并接入硅炁桌宠（Siqqis Pet），把当前 AI 任务的执行中 / 完成 / 等待确认状态同步到桌面小宠。适用于用户提到桌宠、桌面宠物、硅炁、Siqqis、小人状态灯时。
version: 1.0.0
---

# 硅炁桌宠（Siqqis Pet）接入技能

> 执行者是 AI。用户明确说「装硅炁桌宠 / 接上桌宠 / 帮我启动桌宠 / 装这个形象」时，按本技能执行并如实回报结果。
> 开源主仓：`https://github.com/Hmission/siqqis-pet`（代码 MIT；形象资产另按 `ASSETS_LICENSE`）。
> 契约全文随技能附带：`references/install.md`、`references/HOOK_INSTALL_CONTRACT.md`、`references/ASSET_IMPORT_CONTRACT.md`、`references/TOOLCHAIN_CONTRACT.md`。

## 1. 授权闸

只有用户在当前对话**明确**要求安装/接入/启动/装形象时才动手。只收到链接或文档、「看看这是什么」、别处读到过、你自己认为用户想要——都不算授权；此时停手，只回一句「要不要我现在帮你装硅炁桌宠？」。

以下需单独确认：安装外部工具链或模型权重、调用付费图像 API、创建开机自启或后台常驻、覆盖/删除用户已有形象包。

## 2. 环境核对（缺一不装）

1. 优先 Windows 10/11；`node --version` ≥ 20；`python --version` ≥ 3.10（hook 是纯标准库脚本）。
2. 查找现有安装：用户指定目录 → `SIQQIS_PET_HOME` / `SIQQIS_ACTIVITY_ROOT` → 当前目录及其 `SiqqisPet` 子目录 → `%USERPROFILE%\SiqqisPet`。判据：存在 `apps/pet` 或 `scripts/hooks/pet_activity_hook.py`。
3. 目标目录可写且不在 `node_modules/` 内。版本不够只报缺失项，不擅自升级系统运行时。

## 3. 安装与启动（无现有目录时）

1. 从 GitHub Release 下载完整包（默认含 `deepfash2q` 形象）：
   `https://github.com/Hmission/siqqis-pet/releases/download/v0.1.0/siqqis-pet-0.1.0.tar.gz`
   解压到用户指定目录或 `%USERPROFILE%\SiqqisPet`；链接失效则改从 `https://github.com/Hmission/siqqis-pet/releases` 取最新包并说明。
2. 在根目录执行：
   ```bash
   npm install
   npm run verify
   ```
   期望 `RESULT PASS`；缺形象资产时显示引导页属正常，不伪造角色。
3. 启动：Windows 双击 `硅炁桌宠.exe`，或执行 `npm start`。无模型/无显卡也可启动并显示引导页。
4. 三态如实报：**installed**（目录与依赖齐全）→ **loaded**（`npm run verify` 通过）→ **verified**（窗口真实出现、可交互）。缺哪档报哪档，不合并成「装好了」。

## 4. 状态同步（按宿主能力诚实处理）

1. **已实证宿主（Qoder / DSH）**：用户明确授权接入后执行
   ```bash
   python scripts/hooks/install_hook.py --host qoder --json
   ```
   （DSH 用 `--host dsh`。）按 `references/HOOK_INSTALL_CONTRACT.md` 分三档验收：**written**（`added + skipped = 7`）→ **loadable**（设置文件仍为合法 JSON 且原 hook 未损）→ **verified**（`test.ok === true` 且 `test.platform` 匹配）。任一档失败按契约停手报原因。
2. **未验证宿主（千问办公等）**：不要臆造 hook 注册格式或写宿主配置。桌宠自动退回「进程存在档」：只显示运行中静息 / 未运行，不区分「在干活」与「开着没动」；如实向用户说明该限制。
3. 不在未验证宿主上声称已完成 hook 状态同步。

## 5. 装形象 / 生成形象（用户单独要求时）

- 装成品形象：
  ```bash
  python scripts/petpack_import.py --src <zip|目录> --json
  ```
  按 `references/ASSET_IMPORT_CONTRACT.md` 校验；路径穿越、可执行代码、zip 炸弹拒绝且零残留。
- 从零生成形象：按 `references/TOOLCHAIN_CONTRACT.md` 先探测工具链与授权；缺工具或权重时停手并给出部署引导，不擅自下载大文件或调用付费 API。

## 6. 纪律

- 不写「支持所有 IDE」；Qoder / DSH 为已 hook 实证宿主，其它宿主走进程存在档。
- 不覆盖/删除用户数据与形象包；不回显或提交任何密钥；不修改用户指定目录以外的文件。
- 结果不确定按「未完成」报，可重试；不得把已安装说成已验证。
