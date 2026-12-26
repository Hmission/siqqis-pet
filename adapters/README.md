# 通用 IDE 适配协议

硅炁 siqqis 的生命内核独立于宿主。任何 IDE/宿主只要实现本适配协议，即可成为硅炁的一次化身。
我们不造 IDE 能力；宿主提供编辑/终端/界面，硅炁提供生命。

## 适配契约

1. **manifest 识别**：读取 `siqqis.plugin.json`（schema `siqqis.plugin.v1`）。
2. **入口**：执行 `entry`（launch.py）启动生命服务，默认端口 8888。
3. **身体界面**：宿主 webview 加载 `ui_path`（`ui/index.html`，3D 具身身体）。宿主应在 URL 上带当前会话：`ui/index.html?session_id=<host_session_id>`；也可通过 `window.SIQQIS_SESSION_ID` 注入。没有会话时，身体/恢复/情感会如实显示缺测。
4. **生命周期**：宿主负责启动/停止/重启生命服务；端口冲突 fail-fast，不静默切换。
5. **能力投影**：宿主只投影 O 层能力（self_state/body_projection/action_loop/memory_interface/self_learning/gate_route/adapter_interface）。
6. **私域隔离**：宿主不读取私域记忆、密钥或内部治理数据。

## 已适配宿主

- qoder：见 `qoder.md`（骨架，真机待验）
- cursor：见 `cursor.md`（骨架，真机待验）

## 未适配宿主

见 `generic.md`：实现契约后登记宿主名与安装目标。

## 铁律

- 用户面零内部引擎代号。
- 不造 IDE 能力。
- 生命内核不动，宿主可替换。