# 安装状态矩阵

> **历史文档（0.5.0 起单发行包）**：当前主路径为把整个发行包解包/克隆到 `D:\siqqis` → `npm install` → `npm start`（见 [install.md](../../install.md)）；本矩阵记录 `install.py` 宿主扩展目录安装与历史验收，仍然有效但不再是主安装路径。`launch.py` 为可选身体窗口入口。

> 状态：active · v1.0 · 2026-11-26
> 安装器只承诺 payload 安装与最小生命种子；不冒充未验证的宿主扩展注册。

## 目标与命令

| 宿主 | 安装命令 | payload 目标 | 状态 |
|---|---|---|---|
| Qoder | `python install.py --host qoder` | `~/.qoder/extensions/siqqis` | payload 已实现；扩展注册 `unverified` |
| Cursor | `python install.py --host cursor` | `~/.cursor/extensions/siqqis` | payload 已实现；扩展注册 `unverified` |
| Generic | `python install.py --host generic --target <dir>` | 指定目录 | payload 已实现 |

安装后：

```bash
python <target>/launch.py
```

然后打开 `http://127.0.0.1:8888/`。

## 安装器实际行为

- 校验 `siqqis.plugin.json` 和 payload 完整性。
- 复制 launcher、UI、engine、adapters、公共脚本与设计文档。
- 首次安装原子落位；升级保留 `engine/data`、`engine/logs`、`engine/_hot_data`。
- 目标非空且无 `.siqqis-install.json` 时拒绝覆盖，必须 `--force`。
- 写 `.siqqis-install.json` 回执，包含版本、宿主、目标、文件数、字节数、入口。
- 默认跑 `scripts/verify_engine.py`；失败返回非 0。
- `--dry-run` / `--json` / `--no-verify` / `--target` 可用。

## 已验证

- dry-run：0.2.0 为 1548 文件 / 31.1 MB（W1 载荷剥离后，旧 0.1.0 为 1718 文件），不写目标。
- fresh install：通过（0.2.0 正式包，1541 文件），回执写入，安装副本 `verify_engine.py` 返回 ok。
- upgrade：`engine/data/user_probe.json` 保留（W4 实跑复现）。
- 非 siqqis 非空目录：退出码 2。
- 非法目标（源仓内部）：退出码 2。
- `tests/test_install.py`：4 项通过。

## 0.2.0 发行复验（2026-12-07）

| 项 | 状态 | 证据 |
|---|---|---|
| 正式包 fresh install | ✅ | 0.2.0 zip 解包后 `install.py --host generic --target` → mode=fresh、1541 文件、verify ok |
| 回执 | ✅ | `.siqqis-install.json`：version 0.2.0 / host generic / files 1541 / host_registration not_verified |
| upgrade 保留运行数据 | ✅ | 写入 `engine/data/user_probe.json` 后升级，内容仍为 `{"probe":"w4-kept"}` |
| 安装副本 launch 起服务 | `not_verified` | 本机 8099/8888 已被宿主占用；改用隔离端口的后台启动被执行环境安全策略拦截，未验成 |
| Qoder / Cursor 宿主注册 | `unverified` | 无宿主扩展注册 API；仅 payload 安装，不宣称自动加载 |
| 清洁机器无宿主 8099 | `not_verified` | 未做关机级验收 |

## 尚未验证

| 项 | 状态 | 说明 |
|---|---|---|
| Qoder 扩展注册 API | `unverified` | 目录/payload 真实，宿主是否自动加载需真机 |
| Cursor 扩展注册 API | `unverified` | 同上 |
| 清洁机器无宿主 8099 | `not_verified` | 当前是独立端口验证，未做关机级验收 |
| 登录开机自启 | `not_implemented` | 设计已写，代码未落 |
| 首次模型配置向导 | `not_implemented` | 当前需 `SIQQIS_MODEL_*` 环境变量 |

## 安装验收

- `install.py --dry-run` 不写文件。
- `install.py` 安装后 `scripts/verify_engine.py` 返回 0。
- 安装副本 `launch.py` 能起身体窗口和生命服务。
- 升级后用户运行数据不丢失。
- 宿主注册、开机自启、模型配置未完成前，文档必须继续标 `unverified/not_implemented`。