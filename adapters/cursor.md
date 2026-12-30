# Cursor 宿主安装指南

> 状态：仅 payload 安装可用；Cursor 扩展注册 / hook API **未真机验证**，本仓不提供 `.cursor` 投影与守卫（0.6.5 收窄声明）。

## 可用能力

1. `python install.py --host cursor` 安装 payload 到宿主扩展目录并写入回执；
2. 启动桌宠 `npm start`（或 `硅炁桌宠.exe`），core 自动监听 `127.0.0.1:8899`；
3. 进程存在态（T2）：桌宠按进程名报 idle/offline。

## 不提供

- hook 注册（`install_hook.py --host cursor` 明确拒绝，不猜格式）；
- 项目级 `.cursor` 规则 / 专工 / 技能 / 守卫投影。

## 待验证

- Cursor 扩展与 hook 适配需真机验证后再决定是否恢复支持。
