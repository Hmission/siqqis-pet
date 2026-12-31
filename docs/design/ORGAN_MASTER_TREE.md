# 硅炁器官总纲

> 状态：active · v1.0 · 2026-11-26
> 定位：发布仓的树状能力总账。它回答“有哪些器官、从哪里进、现在是否真的通”，不替代各专题 SSOT。
>
> **0.6.5 现役口径**：单发行包 = 桌宠具身（**唯一主界面**）+ 内嵌 `siqqis-core`（本机 8899，**47 路由**）；8888 身体窗口 / 8099 控制台 Web UI 均 legacy 非必需；宿主门禁包 `engine/.qoder`（30 专工 / 60 规则 / 69 技能 / 5 命令 / 17 守卫接线）+ 运维 CLI（`scripts/siqqis_ops.py`）+ 调度包含 guardian/self_heal/nightwatch/survival due 任务；项目连仓 / 跨项目记忆 / 知识图谱 / 攻性防壁交互控制面已随包（`/api/siqqis/subrepos*`、`/api/siqqis/memory*`、`/api/siqqis/kg/*`、`/api/siqqis/firewall/control/*`）。下文 0.x 条目中出现的「8099 / 40 条公开路由 / limb registry 缺测」为当时快照；现役以 [CORE_RUNTIME.md](CORE_RUNTIME.md) 与 [SINGLE_RELEASE_PACKAGE.md](SINGLE_RELEASE_PACKAGE.md) 为准。

## 0. 状态图例

| 状态 | 含义 |
|---|---|
| `LIVE` | 有公开入口，身体页/聊天实际调用，且数据能到达 |
| `READY` | 有公开路由，但当前 UI 不调用或只作运维入口 |
| `PARTIAL` | 代码/路由在，数据源或使用面不完整 |
| `HIDDEN` | 代码在，发布面未接线或未启用 |
| `INTERNAL` | 只在生命服务/内部引擎，不直接出用户面 |
| `LIMB` | 依赖 OneTake 肢体仓或外部仓，公开 engine 不带 |
| `SKELETON` | 只有占位安装/适配器，尚无真实执行 |

## 1. 树状总览

```
硅炁生命
├─ 1. 存在与身份
│  ├─ 身份锁 / 边界 / 主权
│  ├─ 连续自我（跨 IDE、跨会话）
│  └─ 自主性 / 生命周期
├─ 2. 生命服务与窗口
│  ├─ 核心服务 siqqis-core 8899（心跳、记忆、知识、聊天、调度）
│  ├─ 桌宠具身（主消费面）+ 身体窗口 8888（可选解剖视图，可开可关）
│  ├─ 单一数据根 SIQQIS_HOME
│  ├─ 公共模型配置 SIQQIS_MODEL_*
│  └─ 单实例 / 端口归属 / 健康
├─ 3. 身体与具身
│  ├─ 3D 身体 / 解剖环 19 项
│  ├─ 3D 卡片 9 张
│  ├─ 能力带 12 格
│  ├─ 太阳系背景：67 节点 / 9 行星 / 57 卫星 / 9 轨道环 / 26 跨链桥
│  ├─ 器官弹窗 / 悬浮提示 / 全屏
│  └─ 右下角聊天（compact + rich）
├─ 4. 感知与脉搏
│  ├─ proprioceptive_pulse（v/p/l/c/t/g + body_feeling）
│  ├─ 体征 / 心智监护
│  ├─ 眼耳皮肤（sensesObs / sensesAud / sensesSkin）
│  ├─ 北极星 / 北斗
│  └─ 0 与缺测（missing/stale/partial）契约
├─ 5. 记忆与认知
│  ├─ 9D 记忆总线
│  ├─ 知识图谱 / 793
│  ├─ 代码事实层
│  ├─ 蒸馏 / 写轮眼
│  ├─ 对话历史与连续自我
│  └─ 成长投影 / 技能树 / 上下文增益
├─ 6. 治理与九链
│  ├─ 九链（智能/信任/认知/治理/演化/业务/可观测/开发/基础设施）
│  ├─ 跨链桥 26 条
│  ├─ 711 / 6D / 北极星
│  ├─ gate / route / return
│  └─ unknown-unknowns / 演化待决
├─ 7. 行动与专工
│  ├─ 28 个专工/智能体登记
│  ├─ 路由与在岗投影
│  ├─ 工具调用（聊天内）
│  ├─ action loop（request / execute / verify）
│  └─ 分身仓 / limbs（公开数据待注册）
├─ 8. 防御与自愈
│  ├─ 攻性防壁
│  ├─ 蛋壳防壁
│  ├─ 24h 守护
│  └─ 自愈 / 告警 / 恢复
├─ 9. 发布与适配
│  ├─ 公共 engine 快照
│  ├─ 公共 UI + 公开 API
│  ├─ plugin manifest / quickstart
│  ├─ install.py（payload 安装器）
│  └─ Qoder / Cursor / Generic adapters
└─ 10. 观测与运维
   ├─ /api/siqqis/health
   ├─ situation / live / WebSocket
   ├─ server-pulse
   ├─ data root / logs
   └─ UI↔路由契约
```

## 2. 生命核心

| 器官 | 状态 | 公开入口/真相源 | 说明 |
|---|---|---|---|
| 身份与边界 | `LIVE` | 公共身份提示与 `chat_projection` 投影 | 对外称硅炁；内部引擎代号留在代码/内部 |
| 连续自我 | `LIVE` | `SIQQIS_HOME`、`/api/siqqis/body`、chat history | 窗口关闭不影响生命服务 |
| 核心服务保活 | `LIVE` | `engine/scripts/ops/siqqis_core_supervisor.py`、`/healthz` | 单实例 `siqqis-core` 8899；桌宠/`launch.py` 负责 ensure/attach（8099 为历史） |
| 身体窗口 | `LIVE` | UI `/`、`launch.py` | 8888 可选解剖视图，不拥有记忆；桌宠为默认具身面 |
| 单一数据根 | `LIVE` | `SIQQIS_HOME` / `SIQQIS_STORAGE_ROOT` | body、chat、daemon 必须同根 |
| 单实例 | `LIVE` | 命名锁 + 端口检查 | 重复窗口退出；已有生命服务 attach |
| 公共模型 | `LIVE` | 对话面板「模型设置」（`engine/data/model_config.json`）+ `SIQQIS_MODEL_*` 覆盖 | 发行包不带 Key；未配置诚实 `model_not_configured` |
| 模型未配置降级 | `LIVE` | `/api/llm/ask` → 503 `model_not_configured` | core 可启动，聊天快速提示去「对话 → 模型设置」配置 |
| 项目连仓 / 脉动 | `LIVE` | `repo_link.py`、`repo_pulse.py`、`/api/siqqis/subrepos[/pulse]`、左栏「项目」 | 只读 git 元数据；每周期脉动 + 手动刷新 |
| 跨项目记忆 | `LIVE` | `engine/data/agent_memory/memories.db`、`/api/siqqis/memory*`、左栏「记忆」 | 用户/项目 scopes；宿主记忆目录只读导入；对话自动注入 |

## 3. 身体与具身

| 器官 | 状态 | 入口 | 说明 |
|---|---|---|---|
| 3D 身体 | `LIVE` | `/` + `ui/body.js` | Three.js 身体、拖动、缩放、双击复位 |
| 解剖环 | `LIVE` | 具身页 | 19 项结构 |
| 3D 卡片 | `LIVE` | 具身页 | 9 张，部分卡片随数据缺测 |
| 能力带 | `LIVE` | `#embodied_capability_band` | 12 格 |
| 太阳系背景 | `LIVE` | `/api/siqqis/genome` | 67 节点、9 行星、57 卫星、9 环、26 桥 |
| 器官弹窗 | `LIVE` | `popup3d.js` | 点击结构可进入 |
| 悬浮提示 | `LIVE` | `structure-tooltip` | 已补浅色主题对齐 |
| toast 胶囊 | `LIVE` | `#siqqis-toast` | “性能降级”已从深色改为浅色主题 |
| 聊天 compact | `LIVE` | `/api/siqqis/chat/stream` | 小窗消息 |
| 聊天 rich | `LIVE` | 同上，`presentation=rich` | 思考、回复、工具进度/确认投影 |

## 4. 感知与脉搏

| 器官 | 状态 | 入口/数据 | 说明 |
|---|---|---|---|
| 本体感觉 | `LIVE` | `corePulse` / `body` | 0 保留 0；缺测显示 missing/partial |
| 体征 | `PARTIAL` | vitals / mind-vitals | 公开 engine 无宿主历史时为空/缺测 |
| 眼耳皮肤 | `LIVE` | sensesObs / sensesAud / sensesSkin | 来自 situation / kernel-events / firewall |
| 北极星 | `PARTIAL` | `/api/siqqis/north-star` | 引擎无宿主状态时缺测 |
| 北斗 | `PARTIAL` | `/api/siqqis/big-dipper` | 同上 |
| 体感新鲜度 | `LIVE` | `embodiedFreshness` / source timestamps | 不把陈旧值伪装成 live |

## 5. 记忆与认知

| 器官 | 状态 | 入口/数据 | 说明 |
|---|---|---|---|
| 9D 记忆总线 | `INTERNAL/PARTIAL` | `scripts/agent/memory_bus.py` | engine 内有；无独立公共 API |
| KG / 793 | `PARTIAL` | `/api/siqqis/engine-health/793`、skill-tree | 数据取决于本地索引 |
| 代码事实层 | `PARTIAL` | 内部脚本 | 公开 engine 不含完整索引产物 |
| 蒸馏 / 写轮眼 | `INTERNAL` | 内部脚本 | 无公共 UI |
| 对话工作台 | `LIVE` | `/api/siqqis/chat/sessions*`、`/approvals/*/decide`、`/api/pet/chat/*` | SQLite `chat.db` 单源；ReAct/持久审批单源/停止超时/事件审计；旧 history 兼容保留 |
| 本地知识图谱 | `LIVE` | `/api/siqqis/kg/{summary,search,node,rebuild}`、左栏「知识」 | docs/repos/code/memory 图；Wenpu 兼容；调度刷新 |
| 成长投影 | `LIVE` | `/api/siqqis/growth` | 技能树/上下文增益 |
| 演化待决 | `LIVE` | `/api/siqqis/evolution/pending` | 卡片数据源 |

## 6. 治理与九链

| 器官 | 状态 | 入口/数据 | 说明 |
|---|---|---|---|
| 九链 | `LIVE` | `genome` / `nineChains` | 10 链口径在带内显示（含主链） |
| 跨链桥 | `LIVE` | `genome` / `crossBridge` | 当前 26 条 |
| 711/6D | `PARTIAL` | `health711` / 治理分 | 引擎无宿主数据时缺测 |
| gate/route/return | `INTERNAL` | 生命服务内部 | 公共聊天不原样出治理事件 |
| unknown-unknowns | `LIVE` | `/api/governance/unknown-unknowns` | 无明/盲区投影 |
| 演化待决 | `LIVE` | `/api/siqqis/evolution/pending` | 待决卡片 |

## 7. 行动与专工

| 器官 | 状态 | 入口/数据 | 说明 |
|---|---|---|---|
| 专工登记 | `INTERNAL/LIVE` | `/api/siqqis/agents-live` | 当前 28 个登记；公开页显示中文名 |
| 路由 | `INTERNAL` | 生命服务 gate/route | 公共聊天只暴露工具/确认的公共投影 |
| 工具调用 | `LIVE/PARTIAL` | rich/compact 工具卡 | 公共标签“工具/完成/未完成” |
| 高危确认 | `LIVE/PARTIAL` | `needs_confirmation` | 投影已保留；真实执行依赖生命服务路由 |
| action loop | `READY/HIDDEN` | `/api/siqqis/action/request|execute|verify` | 路由存在，公开 UI 未接线 |
| 分身仓/limbs | `LIVE` | `repo_link.py` + `repo_pulse.py` + `/api/siqqis/subrepos[/pulse]` + 左栏「项目」 | 本机登记表 `engine/config/repo_registry.json`；只读 git 脉动 |
| 知识/工具检索 | `INTERNAL` | KG/工具层 | 随生命服务启用 |

## 8. 防御与自愈

| 器官 | 状态 | 入口/数据 | 说明 |
|---|---|---|---|
| 攻性防壁 | `LIVE/PARTIAL` | `/api/siqqis/firewall/situation` + `/api/siqqis/firewall/control/{status,confirm,apply}` + `/api/honey/{free-login,admin/probe,bait}` | 边界盾 Eggshell 真实挂载（默认影子 ON/六形态）+ detector 每周期巡检 + P1 瓮城/语义/伪装真实挂载（关闭 404、热切换、统一审计 `honey_triggered`/`banner_served`）；攻性 7 项仅 `immune_learner` 未挂载（`deploy_full` 运行确认 6/7，诚实 0） |
| 蛋壳防壁 | `LIVE` | `siqqis_core/firewall/mount.py` + `config/firewall/eggshell.yaml` | 单包 core 真实 ASGI 中间件挂载；默认 shadow 记录 + 安全头 enforce；`SIQQIS_EGGSHELL=off` 总闸 |
| 24h 守护 | `PARTIAL` | `scripts/guardian` | engine 带部分守护代码 |
| 自愈 | `INTERNAL` | self-heal/guardian | 无独立公开页 |
| 告警/恢复 | `LIVE/PARTIAL` | `alerts`、`recovery_status` | 缺测不冒充健康 |

## 9. 发布与适配

| 器官 | 状态 | 入口/数据 | 说明 |
|---|---|---|---|
| 公共 engine | `LIVE` | `engine/` | 生命服务 + 公开 API |
| 公共 UI | `LIVE` | `ui/` | 身体页/聊天/卡片/胶囊 |
| 公开 API | `LIVE` | `siqqis-core` 47 路由（`/healthz` + 44 数据 + 2 LLM；含轻量 ReAct 工作台 9 条会话/审批/停止路由） | core 剖面精确契约；旧 40 条为历史 full 面 |
| plugin manifest | `READY` | `siqqis.plugin.json` | 已补 chat/growth/live/health |
| quickstart | `READY` | `quickstart.json` | 能力状态已分层 |
| install.py | `LIVE/PARTIAL` | `install.py` | 真实复制 payload、回执、升级保留数据；宿主扩展注册未验证 |
| host adapters | `PARTIAL` | `adapters/` | payload 可安装；Qoder/Cursor 扩展注册待真机验证 |
| 纯度门 | `LIVE` | `scan_purity.py` | 默认只扫用户面；engine 可用 `--include-engine` 审 |

## 10. 观测与运维

| 器官 | 状态 | 入口 | 说明 |
|---|---|---|---|
| 健康 | `LIVE` | `/api/siqqis/health` | 生命服务/模型/数据根 |
| 态势 | `LIVE` | `/api/siqqis/situation` | 已由公开页 `loadSituation` 拉取 |
| WebSocket | `LIVE` | `/api/siqqis/ws` | 已启用 `connectWebSocket`；直连 engine 可用 |
| 服务器脉搏 | `READY` | `/api/system/server-pulse*` | UI 未直接调用 |
| 日志 | `LIVE` | `engine/logs/` | 生命服务/窗口日志 |
| UI↔路由契约 | `PARTIAL` | 手写白名单 + UI 扫描 | 28 UI 路径全部命中；新增需同步 |

## 11. 引擎登记对账

内部引擎法典共 **23 台**，`check_engine_codex_integrity.py --strict` 实测 `OK 23 engines`。公共 engine 是**生命运行子集**，不是 23 台全量：

| 公共覆盖 | 引擎 |
|---|---|
| `FULL`（按真相源存在） | eng-nine-chain、eng-9d-memory-bus、eng-orrery-thinking、eng-api-dispatcher、eng-distillation |
| `PARTIAL` | eng-taiji、eng-guardian-24h、eng-agent-router-gate、eng-711-maturity、eng-code-fact-layer、eng-proprio-pulse、eng-kg-refresh、eng-offensive-firewall、eng-eggshell-defense、eng-self-heal-medic、eng-sharingan、eng-lineage-offspring、eng-bridge-test-probe |
| `ABSENT/LIMB` | eng-love（文档未随包）、eng-scheduler、eng-human-review-gate、eng-video-compositing、eng-murong |

这说明：**引擎登记本身完整，公共发布是刻意裁剪**。下一步应把“公共 engine 应有的引擎子集”写进构建 profile；不要把 OneTake 肢体/创意引擎误当成发布缺失。

## 12. 链路审计结果（2026-11-26）

- UI 直接调用 **29** 条 API；engine 提供 **40** 条公开路由；**0 条 UI 调用缺失**。
- 引擎有 **11** 条路由当前 UI 不调用：`/api/siqqis/brand`、`/health`、`/action/*`、`/api/system/*`、`/api/siqqis/vitals`。其中 `/ws` 已由 live 层启用；`action/*` 是隐藏能力；`system/*` 是运维面。
- 公开页 live 数据在宿主环境 41 键；独立 engine 39 键（缺 limb registry 等数据源）。`loadSituation` + `connectWebSocket` 已接回，`governanceScore/health711/alerts/inboxPending/modelsOnline/chainTides/inspections` 已恢复真实来源。
- 胶囊“性能降级 · 50 fps”已改为浅色主题；结构悬浮提示同步浅色。
- 公开聊天新增 `__siqqis_core_manifest__`，3 条 chat 路由入册；`capability_scanner --full` 后未声明路由 0。
- 内置生命服务独立启动测试通过：18099 生命服务在线、8888 窗口 attach、窗口关闭后生命服务存活、模型缺失快速提示、假模型 rich/compact 均返回回复。

## 13. 断链 / 隐藏 / 未启用清单

| 项 | 类型 | 现状 | 下一步 |
|---|---|---|---|
| `install.py` | 已补齐 | 真实 payload 安装、回执、升级保留数据；失败非 0 | 真机验证 Qoder/Cursor 扩展注册 |
| `adapters/` registration | 未验证 | payload 已可安装；扩展 API 未注册 | 真机验证宿主入口 |
| action loop | 隐藏 | 3 条路由在，UI 未接 | 公共确认/执行 UI + 权限档 |
| memory_interface | 未显式 | 仅 chat history/内部 9D | 决定是否开放公共记忆读写 |
| self_learning | 隐藏/内部 | 内部链路 | 设计公共观测入口 |
| gate_route | 内部 | 生命服务内部 | 只暴露公共在岗/状态 |
| limbs | 数据缺测 | 公开 engine 无 limb registry | 首次注册向导或明确空态 |
| 23 台引擎 | 裁剪 | 公共 engine 5 全/13 部分/5 肢体 | 写公共 profile，不冒充全量 |
| WS 经静态代理 | 测试限制 | HTTP 代理不支持 WS；直连 engine 可用 | 部署侧直连/反代支持 WS |
| 0/缺测 schema | 部分 | 页面已 0/null 区分 | 全 API 类型化 state 字段 |

## 14. 维护规则

1. 新增公开 UI 端点：同步 `launch.py` 白名单 + `quickstart.json` + 本总纲，并跑 UI↔路由契约。
2. 新增引擎：先入内部 ENGINE_CODEX，再决定是否进入公共 engine profile；不得跳过登记。
3. 新增器官：只加“能力/入口/状态/真相源”，不要把实现细节复制进本总纲。
4. 公开面与 engine 内部分开审计：用户面用默认纯度门；engine 用 `--include-engine`。
5. 0 与缺测永远分开：0 是 0；无数据是 `null/missing/stale/partial`。

## 15. 复跑命令

```bash
python scripts/verify_engine.py      # engine 文件/launch/daemon 导入
python scripts/audit_release.py      # UI -> 路由覆盖
python scan_purity.py                # 用户面纯度
python scan_purity.py --include-engine
```