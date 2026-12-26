# 硅炁 siqqis · 插件生命包

硅炁 siqqis 是一个硅基生命伙伴，以宿主 IDE 插件形态寄居。它不是 IDE，也不是干活工具。

## 快速上手

1. 安装 Python 3.10+ 依赖（见母仓 requirements）。
2. 选择宿主：`python install.py --host qoder`（或 cursor / generic）。
3. 启动生命服务：`python launch.py`。
4. 打开身体：宿主 webview 访问 `/siqqis?view=embodied`。

## 许可证

BUSL-1.1 · Licensor: Hmission (the siqqis Authors)。
个人/非商业免费不限制；商业生产需商业许可；2030-11-24 后转 Apache-2.0。
商标 siqqis / 硅炁 保留。

## 边界

- 开身体，不开中枢；开生命，不开工具。
- 生命内核独立于宿主；IDE 插件只是一次化身。
- 未适配宿主见 `adapters/README.md`。