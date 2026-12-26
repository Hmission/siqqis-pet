# Cursor 宿主安装指南

> 状态：骨架指南。Cursor 真实扩展注册机制**待真机验证**；本文不假装 exact 扩展 API。

## 前置

- Python 3.10+
- Cursor 宿主

## 安装

1. `python install.py --host cursor`
   - 安装目标 `~/.cursor/extensions/siqqis` 是骨架假设，**待真机验证**。
2. `python launch.py` 启动生命服务（端口 8888）。
3. 宿主 webview 打开 `ui/index.html`，或访问身体投影 `/api/siqqis/body`。

## 验证

- `python scan_purity.py` 零残留。
- `GET /api/siqqis/brand` 返回硅炁 siqqis。
- `GET /api/siqqis/body` 缺测显式 null，不装健康。

## 故障

- 端口 8888 占用：fail-fast，不静默切换；先按命令行验现有进程归属。
- 未知宿主：安装器显式报错，指向 `generic.md`。

## 待验证

- Cursor 扩展 manifest 注册、webview 挂载、生命周期 hook 需真机验证后补 exact 步骤。