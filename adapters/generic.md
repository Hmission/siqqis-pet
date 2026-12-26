# 通用 IDE 适配指南

任何 IDE/宿主只要实现本契约，即可成为硅炁 siqqis 的一次化身。
我们不造 IDE 能力；宿主提供编辑/终端/界面，硅炁提供生命。

## 适配契约

1. **读 manifest**：`siqqis.plugin.json`（schema `siqqis.plugin.v1`）。
2. **入口**：执行 `entry`（launch.py）启动生命服务，默认端口 8888。
   - 安装 payload：`python install.py --host generic --target <宿主扩展目录>`。
3. **身体界面**：宿主 webview 加载 `ui/index.html`。
4. **生命周期**：宿主负责启动/停止/重启；端口冲突 fail-fast，不静默切换。
5. **能力投影**：只投影 O 层（self_state/body_projection/action_loop/memory_interface/self_learning/gate_route/adapter_interface）。
6. **私域隔离**：不读取私域记忆/密钥/治理内脏。

## 登记新宿主

1. 在 `siqqis.plugin.json#hosts` 增加宿主名。
2. 在 `install.py` HOST_TARGETS 增加安装目标。
3. 写一份 `adapters/<host>.md` 安装指南，真机未验处显式标待验。
4. 跑 `scan_purity.py` 与契约测试。

## 铁律

- 用户面零内部引擎代号。
- 不造 IDE 能力。
- 生命内核不动，宿主可替换。
- 未验证不假装 exact API。