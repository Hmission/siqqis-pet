# 通用 IDE 适配指南

任何 IDE/宿主只要实现本契约，即可成为硅炁 siqqis 的一次化身。
我们不造 IDE 能力；宿主提供编辑/终端/界面，硅炁提供核心服务。

## 适配契约

1. **读 manifest**：`siqqis.plugin.json`（schema `siqqis.plugin.v1`；`core_port=8899`）。
2. **入口**：启动桌宠（`npm start` / `硅炁桌宠.exe`）自动拉起内嵌 core `127.0.0.1:8899`；payload 安装：`python install.py --host generic --target <宿主扩展目录>`。
3. **界面**：桌宠是唯一主界面；`ui/index.html` + `python launch.py` 的 8888 身体窗口仅是 **legacy 可选诊断**，不是必需。
4. **宿主接线**：`python scripts/hooks/sync_root_host_pack.py --json` 生成根 `.qoder`；`install_hook.py` 目前仅支持 qoder/dsh（cursor 拒绝）。
5. **能力面**：core 8899 的公开投影（`/healthz`、`/api/siqqis/*`）；私域隔离，不读密钥/私域记忆。

## 登记新宿主

1. 在 `siqqis.plugin.json#hosts` 增加宿主名，并在 `host_support` 标明能力档位；
2. 在 `install.py` HOST_TARGETS 增加安装目标；
3. 写一份 `adapters/<host>.md` 安装指南，未验证处显式标待验；
4. 跑 `scan_purity.py` 与契约测试。

## 铁律

- 用户面零内部引擎代号。
- 不造 IDE 能力。
- 核心内核不动，宿主可替换。
- 未验证不假装 exact API。
