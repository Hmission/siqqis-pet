# 硅炁桌宠 · Siqqis Pet — Qoder 插件

把硅炁桌宠接入 Qoder：安装/启动桌宠主程序、注册 Qoder 状态 hook，干活时桌面小宠实时亮起「执行中 / 干完了 / 等你确认」。

## 包含内容

- `.qoder-plugin/plugin.json`：Qoder 插件清单
- `skills/siqqis-pet/SKILL.md`：安装 / 接入 / 状态 / 形象导入的完整 Agent 工作流
- `skills/siqqis-pet/references/`：主仓四份 AI 契约全文（`install.md`、`HOOK_INSTALL_CONTRACT.md`、`ASSET_IMPORT_CONTRACT.md`、`TOOLCHAIN_CONTRACT.md`）
- `assets/logo.png`：插件图标（来自硅炁桌宠官方图标）
- `LICENSE`：MIT（代码）；形象资产另按主仓 `ASSETS_LICENSE`

## 来源与许可

- 主仓：<https://github.com/Hmission/siqqis-pet>
- 本插件仅打包接入契约与技能说明，不包含 Electron 桌宠主程序与形象资产；主程序从 GitHub Release 获取。
- 代码许可 MIT；「siqqis / 硅炁」商标保留。

## 安装与使用

在 Qoder 中导入本插件 ZIP 后，对 Agent 说「帮我接上硅炁桌宠」或「帮我安装硅炁桌宠」即可按技能执行；核心步骤为：

1. 核对环境（Windows、Node ≥20、Python ≥3.10）
2. 获取并启动桌宠主程序（GitHub Release）
3. 运行 `python scripts/hooks/install_hook.py --host qoder --json` 并三态验收
4. 可选：调用 `python scripts/petpack_import.py --src <zip|dir> --json` 导入形象

## 验证

离线校验（本插件打包时已通过）：

```bash
python validate_qoder_plugin.py <plugin-root-or-zip>
```
