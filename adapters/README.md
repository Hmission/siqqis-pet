# 通用 IDE 适配协议

硅炁 siqqis 的核心独立于宿主。任何 IDE/宿主只要实现本适配协议，即可成为硅炁的一次化身。
我们不造 IDE 能力；宿主提供编辑/终端/界面，硅炁提供核心服务。

## 适配契约

1. **manifest 识别**：读取 `siqqis.plugin.json`（schema `siqqis.plugin.v1`；`core_port=8899`；`host_support` 声明各宿主档位）。
2. **入口**：桌宠是唯一主界面（`npm start` / `硅炁桌宠.exe`），自动拉起 core `127.0.0.1:8899`；`launch.py` 的 8888 身体窗口仅 legacy 可选诊断。
3. **宿主接线**：`install.py` / `scripts/hooks/sync_root_host_pack.py` 生成工作区根 `.qoder`（Qoder 完整；DSH 仅活动 hook；Cursor 仅 payload + 进程态）。
4. **生命周期**：宿主负责启动/停止桌宠；端口冲突 fail-fast，不静默切换。
5. **私域隔离**：宿主不读取私域记忆、密钥或内部治理数据。

## 已适配宿主与档位

| 宿主 | 安装 | 投影/门禁 | 档位 |
|---|---|---|---|
| Qoder | `install.py --host qoder` | 根 `.qoder` + `install_hook --guards` | 完整 |
| DSH | — | `install_hook --host dsh` 仅活动 hook | 活动状态 |
| Cursor | `install.py --host cursor` | 无 hook/无 `.cursor` 投影 | payload + T2 |
| 其它 | `install.py --host generic --target <dir>` | 通用契约 | 按宿主实现 |

## 铁律

- 用户面零内部引擎代号。
- 不造 IDE 能力。
- 核心内核不动，宿主可替换。
- 未验证不假装 exact API。
