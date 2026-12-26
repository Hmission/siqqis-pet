# Cursor 宿主安装指南

> 状态：payload 安装已实现；Cursor 扩展注册 API **待真机验证**。本文不假装 exact 扩展 API。

## 前置

- Python 3.10+
- Cursor 宿主

## 安装

1. `python install.py --host cursor`
   - 安装器把 `launch.py`、`ui/`、`engine/`、adapters 与公共脚本复制到 `~/.cursor/extensions/siqqis`，并写入安装回执。
2. `python ~/.cursor/extensions/siqqis/launch.py` 启动生命服务与身体窗口（默认 8888）。
3. 打开 `http://127.0.0.1:8888/`，或由宿主 webview 加载安装目录的 `ui/index.html`。

## 验证

- `python scan_purity.py` 零残留。
- `GET /api/siqqis/brand` 返回硅炁 siqqis。
- `GET /api/siqqis/body` 缺测显式 null，不装健康。

## 故障

- 端口 8888 占用：fail-fast，不静默切换；先按命令行验现有进程归属。
- 未知宿主：安装器显式报错，指向 `generic.md`。

## 待验证

- Cursor 扩展 manifest 注册、webview 挂载、生命周期 hook 需真机验证后补 exact 步骤。