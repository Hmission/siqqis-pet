# siqqis-pet（WorkBuddy Skill + Hook 备包）

给 WorkBuddy 配一只硅炁桌宠：任务进行时桌面上亮起执行中，完成或等你确认都有状态提示，本地运行不联网。

## 结构

- `SKILL.md`：安装 / 启动 / 接入 / 形象导入技能
- `hooks/pet_activity_hook.py`：活动落盘 hook（与主仓 `scripts/hooks/pet_activity_hook.py` 同源）
- `references/`：`install.md` 与三份 AI 契约全文
- `assets/icon.png`：图标（来自主仓）

## 状态与入口说明

- 公开商店自助上架入口截至 2026-12-15 未检索到官方文档；本包按 Skill + Hook 形态备好，可先用 WorkBuddy 的本地导入 / 第三方插件市场地址验证。
- WorkBuddy Hook 注册格式尚未真机验证，包内不写死宿主配置；验证前桌宠走进程存在兜底（静息/未运行），不假报执行中。
- 主仓：<https://github.com/Hmission/siqqis-pet> · 代码 MIT，形象资产另按 `ASSETS_LICENSE`。
