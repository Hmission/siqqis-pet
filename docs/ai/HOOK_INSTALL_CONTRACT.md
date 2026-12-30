# 桌宠 · IDE 接入契约（hook 安装）

> **消费者：AI agent。** 用户只说一句「帮我接上 IDE」，执行者是 AI，不是用户手动跑命令或改配置。
> 本文件写清：需要什么、怎么装、怎么验、失败怎么办、哪些事不授权。读到它按它做，就有确定结果。
> 范式对齐 `install.md`（授权闸 / 三态验收 / 失败处置 / 不授权的事）。

---

## 00 授权闸（不可跳过）

**只有用户在当前对话明确要求「接上 IDE / 接入桌宠状态 / 帮我装 hook」才动手。**

以下都不算授权：把本文件或链接发给 AI、说「看看这是什么」、别处读到过、AI 自己认为用户想要。

不成立 → 停手，只回一句「要不要我现在接上 IDE 监控？」，不跑任何命令。

---

## 01 它做什么

把桌宠的 hook 注册进宿主（Qoder / DSH）的对应事件上。之后你在 IDE 里干活，桌宠脚下对应的平台小宠会亮：

| 宿主事件 | 状态 | 小宠文案 |
|---|---|---|
| SessionStart | working | 上线了 |
| UserPromptSubmit | working | 收到指令 |
| PostToolUse | working | 干活中 |
| Stop | done | 干完了 |
| PermissionRequest | waiting | 等你确认 |
| PostToolUseFailure | error | 出错了 |
| SessionEnd | idle | 下线了 |

> `PostToolUse` 是**回合内心跳**：T0 证据默认 90 秒保鲜，`working` 分状态长窗口为 600 秒
> （`config/status_contract.json`）。带上心跳，长任务全程都有新鲜证据、不留空窗。

**不需要**任何常驻服务、模型、GPU、网络。只需 Python ≥3.10（hook 是纯标准库脚本）。

---

## 02 前置核对（缺一不装）

1. `python --version` ≥ 3.10
2. 桌宠仓根存在 `scripts/hooks/pet_activity_hook.py`
3. 目标宿主设置文件可写且是合法 JSON（不是则停手，报路径与错误，不猜）

---

## 03 安装（一条命令，幂等）

```bash
python scripts/hooks/install_hook.py --host qoder --json
```

| 参数 | 作用 |
|---|---|
| `--host qoder\|dsh` | 目标宿主；格式已在本仓验证 |
| `--settings <path>` | 覆盖设置文件路径（默认 `qoder → <仓>/.qoder/settings.json`、`dsh → <仓>/.dsh/hooks.json`） |
| `--python <exe>` | 写进 hook 命令的解释器绝对路径（默认当前解释器） |
| `--guards` | 同时注册引擎门禁守卫（`engine/.qoder/settings.json` 模板 → 绝对路径写入；仅 `qoder`；会 exit 2 硬阻断，显式选择） |
| `--dry-run` | 只报将要改什么，不写盘 |
| `--json` | 机器可读输出，供 04 与 AI 消费 |

**幂等**：同一 hook 命令已存在则跳过，重复执行不会重复注册。
**原子写**：tmp + replace，失败不破坏原设置文件。
**platform 由注册方显式传入**（`... SessionStart qoder` / `... SessionStart deepseek`）——历史教训：靠环境变量猜宿主会把 DSH 的活记成 Qoder。

**活动根解析（0.5.0 单发行包）**：`pet_activity_hook.py` 写入根优先 `SIQQIS_ACTIVITY_ROOT` 环境变量 → 其次读本仓 `launcher.env` 的 `SIQQIS_ACTIVITY_ROOT` → 最后回退 `<本仓根>/engine`（与 core 数据根及桌宠壳默认同源；`main.js` 同样默认 `<repo>/engine`）。IDE 拉起 hook 时通常不继承 `launcher.env` 的环境；默认值一致即可避免「hook 写旧根 / 桌宠读产品根」导致小宠无活动证据不显示。`--settings` 可把 hook 装到宿主用户级设置，覆盖所有工作区。

---

## 04 三态验收（分开报，缺一档就是没装完）

| 态 | 判据 | 怎么看 |
|---|---|---|
| **written** | 设置文件里七个事件都有本 hook 命令 | `--json` 输出的 `added` + `skipped`，二者之和 = 7 |
| **loadable** | 设置文件仍是合法 JSON，且原有其它 hook 未被破坏 | 解析成功 + 既有键仍在 |
| **verified** | 真跑一条测试事件，落盘文件的 `platform` 与注册的一致 | `--json` 的 `test.ok === true`，`test.platform` 匹配 |

安装器**自带 verified 一档**：写完设置后立刻执行一次 `SessionStart` 并回读 `data/runtime/pet_activity.json`。`ok:false` 时按「未完成」报，不许合并成「装好了」。

**端到端复验**（推荐做一次）：
1. 在目标 IDE 发一条指令 → 对应小宠应亮「执行中」
2. 等它答完 → 转「干完了」
3. 关掉 IDE → 转「未运行」

---

## 05 支持的宿主与验证状态

| 宿主 | 设置文件 | platform 参数 | 支持能力 |
|---|---|---|---|
| Qoder | `.qoder/settings.json` | `qoder` | ✅ 活动 hook + `--guards` 门禁守卫（完整） |
| DSH | `.dsh/hooks.json` | `deepseek` | 🟡 仅活动 hook；`--guards` 明确拒绝（工具名映射未验证） |
| Cursor | — | `cursor` | ⛔ **未验证**：安装器拒绝注册；仅有 payload 安装 + T2 进程态 |

---

## 06 Cursor：为什么拒绝，怎么补齐

Cursor 的 hook 注册 API 本仓**尚未真机验证**。按契约「未验证宿主 → 停手、报未验证宿主、不猜」——**不把猜的格式写进用户配置**。

补齐步骤（需要真机）：
1. 在 Cursor 官方文档/扩展 API 里确认 lifecycle hook 的注册位置与 payload 形状
2. 写一条最小探针，确认事件能触发、payload 里有可用的会话标识
3. 在 `install_hook.py` 的 `HOSTS` 表里加 `cursor` 条目，并把 `UNVERIFIED` 里的 `cursor` 移除
4. 补一条真机验收记录（命令 + 原始读数）

在此之前，Cursor 用户仍可用**进程存在**档：桌宠会按进程名报「静息/未运行」，只是无法区分「在干活」与「开着没动」。

---

## 07 失败处置

| 情况 | 正确反应 |
|---|---|
| 设置文件不是合法 JSON | 停手，报路径与解析错误；不覆盖、不重建 |
| `hooks` 不是对象 / 某事件不是数组 | 停手，报结构异常；不猜着改 |
| 测试事件未通过 | 报「设置已写入但链路未验证」，按未完成算；给出 `test.error` |
| 宿主未验证（cursor 等） | 报未验证并停手；不写用户配置 |
| 需要管理员权限 | 停手，交给用户 |

---

## 08 本文件不授权的事

- 卸载/清理用户已有的其它 hook
- 修改宿主除 hook 注册外的任何配置
- 联网、下载、安装外部工具
- 创建开机自启或常驻服务

---

## 09 给 AI 的一句话摘要

> 先确认用户明确说了「接上 IDE」→ 核 Python ≥3.10 与 hook 文件存在 → `python scripts/hooks/install_hook.py --host <qoder|dsh> --json` → 报 written（added+skipped=7）/ loadable（JSON 合法且原 hook 未损）/ verified（test.ok 且 platform 匹配），三档分开报 → 建议用户在 IDE 里发一条指令做端到端复验。**cursor 未验证就拒绝，不猜格式。**

---

## 10 项目级宿主接线（0.6.3 新增）

除 `install_hook.py` 的用户级 hook 注册外，项目级（工作区根）接线由三条命令组成，契约详见 [OPERATIONS_CLI_CONTRACT](OPERATIONS_CLI_CONTRACT.md) §3：

```bash
python scripts/hooks/sync_root_host_pack.py --json          # engine/.qoder → <root>/.qoder（agents/skills/rules/commands + settings 路径改写）
python scripts/install_git_hooks.py --json                  # git config --local core.hooksPath .githooks
python engine/scripts/config/mcp_ssot_sync.py generate      # SSOT → <root>/.mcp.json + <root>/.qoder/mcp.json
```

- 生成物不入 git（根 `.qoder/`、`.mcp.json` 均运行时生成；随仓源仍是 `engine/.qoder/` 与 `engine/config/mcp_ssot.json`）。
- `install.py` 安装成功后会依次调用这三条（无 `.git` 时跳过 git hooks 并如实报 `skipped`）。
