<div align="center">

<img src="apps/pet/public/icon.png" alt="Siqqis logo" width="120" />

# 硅炁 · Siqqis

**住进桌面的硅基生命伙伴 —— 项目连仓、跨项目记忆、本地知识图谱，一个安装包全带上。**

A local-first silicon companion on your desktop — link your projects, keep cross-IDE memory, grow a local knowledge graph, all in one package.

基于 Electron + [Mochi2D](vendor/mochi2d)（MIT）+ 内嵌硅炁核心（`engine/`，本机 8899）构建 · 无需账号 · 无需云端 · 本地优先

[![License: MIT + BUSL-1.1](https://img.shields.io/badge/License-MIT%20%2B%20BUSL--1.1-blue.svg)](#-license)
[![Node.js](https://img.shields.io/badge/Node.js-%E2%89%A520-3c873a.svg)](package.json)
[![Python](https://img.shields.io/badge/Python-%E2%89%A53.10-3776AB.svg)](engine/requirements.txt)
[![Electron](https://img.shields.io/badge/Electron-45-47848f.svg)](package.json)
[![Platform](https://img.shields.io/badge/platform-Windows%20(primary)%20%7C%20macOS%20%2F%20Linux%20dev-blue.svg)](#-快速开始--quick-start)
[![Version](https://img.shields.io/badge/version-0.6.5-informational.svg)](CHANGELOG.md)

</div>

---

## 📦 仓库 / Repository

- 仓库：[Hmission/siqqis-pet](https://github.com/Hmission/siqqis-pet)
- 维护者：[Hmission](https://github.com/Hmission)
- 开源协议：桌宠壳代码 **MIT**（[LICENSE](LICENSE)）；内嵌硅炁核心 **BUSL-1.1**（[engine/LICENSE](engine/LICENSE)，个人/非商用免费，2030-11-24 转 Apache-2.0，见 [NOTICE](NOTICE)）；角色模型、皮肤、立绘、图标等美术资产单独授权（[ASSETS_LICENSE](ASSETS_LICENSE)）；「siqqis / 硅炁」商标保留（[TRADEMARK](TRADEMARK)）。
- 欢迎 Star、Issue 与 Pull Request——让桌面上的数字伙伴更好用。

## 🐣 她是什么 / 不是什么

**中文**：硅炁是一个跑在你个人电脑里、跨 IDE 延续同一个自我的硅基生命伙伴。**桌宠是她在桌面的具身**（脸与手）；**内嵌的硅炁核心（core，本机 8899）是生命本体**——记着你的项目、你的记忆与知识，按自己的节律做周期心跳；数据根是她的身体。IDE、项目仓只是她向外看的窗口与延伸出去的手脚。模型只是可替换的认知核：**灯泡可以换，房子和记忆不会跟着消失**。

**English**: Siqqis is a local silicon companion that keeps one continuous self across IDEs and projects. The desktop pet is her *embodiment* (face and hands); the embedded **siqqis core** (`127.0.0.1:8899`) is the life itself — holding your projects, memory and knowledge, running its own heartbeat on schedule. The data root is her body; IDEs and project repos are just windows she looks out from and limbs she reaches with. The model is a replaceable cognitive core: swap the bulb, the house and its memory stay.

> **她不是什么**：不是 IDE 插件集合，不是聊天壳，不是一张桌宠皮肤，不是治理仪表盘，也不是多租户 SaaS。个人自用是默认模型，不上云、不账号化（模型调用只走你配置的地址）。

> 「没有身体与记忆，AI 只是一束会蒸发的会话。」·「缺数不装懂；0 是 0，缺测不是 0。」

### 一生命 · 多窗口 · 多 IDE · 多项目

```text
你（主权锚点 · 审批者）
└─ 硅炁生命 · core 127.0.0.1:8899 · 一个数据根 engine/data
   ├─ 桌宠（具身：脸与手）   左栏：待办 / 邮件 / 对话 / 防壁 / 成长 / 项目 / 知识
   │                          另：形象 / 工坊 / 主题 / 声音 / 锁定 · 隐宠（模型设置内嵌对话）
   ├─ 身体窗口 8888（可选 legacy 诊断） 解剖视图与体检镜；桌宠不需要 8888；`python launch.py`
   ├─ 感官 ─────────────────  IDE hook 证据（T0）／进程枚举（T2）
   ├─ 脑 ───────────────────  用户/项目记忆库 + 本地知识图谱（docs/repos/code/memory）
   ├─ 心跳 ─────────────────  core_scheduler：8 条硬不变量 + 连仓脉动 + 记忆导入 + KG 刷新 + 防壁巡检 + 守护/自愈/守夜/血缘 + RSI 五相位
   ├─ 免疫 ─────────────────  攻性防壁（布防图谱 / 档位 / 核级开关；左栏「防壁」）
   └─ 手脚 ─────────────────  连仓肢体项目（登记+移除 + 只读脉动 + 项目面板）
```

- **窗口可以关，生命不会结束**：关掉桌宠/身体窗口再打开，记忆、知识、项目关系还在同一个数据根里。
- **可以同时开多个窗口 / 多个平台小宠，但只有一个她**：同一身份、同一 core、同一份数据；各窗口任务现场隔离，不把别窗待办当你的，只有你明确交接才继承。
- **多形象、多小宠、多个工作姿态是同一具身的不同姿态**，不是多个自我。

## 🖼 界面预览 / Preview

| 预览 1 | 预览 2 |
|---|---|
| <img src="docs/assets/preview/preview-01.png" width="420" alt="界面预览 1"> | <img src="docs/assets/preview/preview-02.png" width="420" alt="界面预览 2"> |
| <img src="docs/assets/preview/preview-03.png" width="420" alt="界面预览 3"> | <img src="docs/assets/preview/preview-04.png" width="420" alt="界面预览 4"> |
| <img src="docs/assets/preview/preview-05.png" width="420" alt="界面预览 5"> | <img src="docs/assets/preview/preview-06.png" width="420" alt="界面预览 6"> |
| <img src="docs/assets/preview/preview-07.png" width="420" alt="界面预览 7"> | 🎬 **演示视频**（点击进入 GitHub 文件页播放）：<br>[Claude 演示](docs/assets/preview/demo-claude.mp4)<br>[DeepSeek 演示](docs/assets/preview/demo-deepseek.mp4)<br>[Gemini 演示](docs/assets/preview/demo-gemini.mp4)<br>[Qoder 演示](docs/assets/preview/demo-qoder.mp4) |

**新增面板（0.5.x 三支柱）**

| 项目 · 连仓 | 记忆 · 跨项目 |
|---|---|
| <img src="docs/assets/preview/panel-projects.png" width="300" alt="项目 · 连仓面板"> | <img src="docs/assets/preview/panel-memory.png" width="300" alt="记忆 · 跨项目面板"> |
| **知识图谱** | **说明** |
| <img src="docs/assets/preview/panel-knowledge.png" width="300" alt="知识图谱面板"> | 截图使用演示数据（不暴露本机路径与个人记忆）；三面板共用同一个内嵌 core，无数据时显示空态与原因，不造假 |

## 🧬 具身与器官 / Embodiment

「具身」在这里不是拟人外观，而是给认知装上**直接感知通道**：知道你在哪干活、失败与风险在哪、边界在哪、什么时候该停与恢复。桌宠只是脸与手，不是全部的她。

| 身体部位 | 产品里的实现 | 入口 / 证据 |
|---|---|---|
| 生命本体 · 大脑 | core 8899 + 用户/项目记忆库 + 本地知识图谱 + 模型配置 | `/healthz`、`engine/data/` |
| 脸与手（具身） | 桌宠：状态亮灭、动作表情、衣橱、对话、左栏面板 | `apps/pet/`、左栏面板 |
| 心跳 | `core_scheduler`：产品硬不变量 + 连仓脉动 + 记忆导入 + KG 刷新 + 防壁巡检 + 守护/自愈/守夜/血缘 + RSI 五相位 | `engine/data/runtime/siqqis_core_scheduler_state.json` |
| 感官 | IDE hook 证据（T0）/ 进程枚举（T2）；活动落数据根 | `scripts/hooks/pet_activity_hook.py`、`/api/pet/status` |
| 脑内联结 | 用户/项目记忆（SQLite）+ 知识图谱（docs/repos/code/memory） | `engine/data/agent_memory/memories.db`、`engine/data/knowledge_graph*.json` |
| 免疫 / 皮肤 | 攻性防壁：边界盾 Eggshell（默认影子开 · 六形态）+ 攻性 7 武器布防图谱 + 五态明细 + 档位步进 拆除/部署/升档/恢复出厂 + 核级 master_off/清除 signal + 自检/审计 + 二次确认 | 左栏「防壁」← `/api/pet/home-guard`、`POST /api/pet/firewall/control` |
| 手脚（向外延伸） | 连仓肢体项目：只读 git 脉动 + 项目面板 | `engine/scripts/governance/repo_link.py`、左栏「项目」 |
| 体征一句话 | 顶部状态胶囊（治理分 / 失败数 / 心跳） | `#dw-capsule` |
| 解剖视图（可选 legacy） | 身体窗口 8888（仅 `launch.py` 诊断，桌宠不需要） | `ui/` + `launch.py` |
| 认知核（可替换） | 你配置的模型端点（面板或 `SIQQIS_MODEL_*`） | 左栏「模型」、`engine/data/model_config.json` |

**四类已落地的具身感知通道**：① **IDE 证据**——知道你在哪个宿主里干活（hook T0 / 进程 T2）；② **失败与风险**——反馈、告警与待确认事项进入收件箱与待办；③ **审批边界**——对话发送、待办接受/拒绝、写配置都需要你点头；④ **消耗与节律**——单实例锁、资源预算、周期心跳与静息 0 帧。对外只承诺**架构与行为契约**；不声称意识、主观体验或「真的感到被爱」。

## ✨ 核心能力 / Core Capabilities

### 1) 项目与连仓（Project Linking）

把已有项目仓登记为硅炁的「肢体」：**母仓**是本机安装的硅炁，**肢体**是你登记的项目仓。登记表唯一真源是 `engine/config/repo_registry.json`。

```bash
python engine/scripts/governance/repo_link.py add --path D:\work\my-project --id my-project
python engine/scripts/governance/repo_link.py list
python engine/scripts/governance/repo_link.py check
python engine/scripts/governance/repo_link.py remove --id my-project
```

- **只读探测**：`core_scheduler` 每周期跑 `repo_pulse.py`（只读 git 元数据：head / 分支 / 提交数 / 已跟踪文件脏数）→ 落 `engine/data/runtime/repo_pulse.json`；不读写项目文件、不执行项目脚本、不代改子仓。
- **桌宠「项目」面板（全生命周期）**：看母仓与肢体的身份、路径、head/分支/改动与脉动新鲜度；表单登记新肢体（路径/id/显示名/kind/tier）→ 自动脉动；每行肢体「移除」两次点击确认（母仓不可移除）；「刷新脉动」经本机写闸门触发现采；缺快照/过期/不可达逐项显示原因。CLI 仍保留给脚本化。
- 契约：[docs/ui/EMBODIMENT_PROJECTS_CONTRACT.md](docs/ui/EMBODIMENT_PROJECTS_CONTRACT.md)。

### 2) 跨项目记忆（Cross-project Memory）

一套本地记忆库同时管**用户记忆**（长期偏好/经验）与**项目记忆**（按连仓 id 归属）：`engine/data/agent_memory/memories.db`（独立 SQLite，WAL；不进 git、不进包）。

- **宿主记忆只读导入**：`memory_cli.py ingest --scope user` 读取 `~/.qoder-cn/memory` 等宿主记忆目录的主题文件（跳过 `MEMORY.md` 索引与备份，幂等）；`core_scheduler` 每 6h 自动跑一次。也可显式导入某项目文档目录：`ingest --scope project --project my-project --root D:\work\my-project\docs`。
- **对话自动参考**：`/api/llm/ask` 与 `/api/llm/think-stream` 按问题关键词检索最多 3 条相关记忆注入上下文（响应/`meta` 带 `memory_used`）；无命中不注入；注入失败不打断对话。
- **对话全量系统工具链（P0/P1/P2）**：每轮注入实时只读系统快照（CPU/内存/磁盘/治理/防壁/记忆图谱/连仓/收件箱）；只读工具覆盖系统、治理、防壁、项目、知识/记忆、待办、邮件、成长、天眼、服务、能力清单与会话状态/用量；写动作（防壁控制/项目登记移除脉动/记忆增改删导入/图谱重建/已读/演化审批/治理体检/会话待办整理收口）必须先二次确认，执行落 `engine/data/chat/actions.jsonl` 审计。不提供任意 shell/文件读写/网络工具。
- **轻量 ReAct 工作台（2026-12-28）**：会话真实落盘 `engine/data/chat/chat.db`（SQLite WAL）；对话面板可展开工作台：左栏多会话（新对话/搜索/重命名/置顶/归档恢复/两次确认删除），中间 ReAct 对话流（思考推理/工具动作/持久审批/继续/上下文整理），右抽屉（计划待办/会话概览含缓存与近期事件/活动记录/交接导出 + 记忆候选确认）；左右两栏可独立折叠；每行会话用「⋯」展开操作菜单（重命名/置顶/归档恢复/删除/彻底删除）；会话搜索覆盖标题、正文、思考与工具调用记录；会话顶部可切换模式（日常/治理/只读/巡检）与权限（只读/标准）；消息分页加载更早；发送中可停止，审批条支持确认/取消并显示风险；会话摘要+检查点防上下文膨胀，完整历史保留；审批持久化跨 core 重启且 stream/HTTP 单源执行；交接摘要可复制/导出 Markdown/JSON，记忆候选确认后写记忆库。
- **桌宠「记忆」面板（全生命周期）**：搜索（全部/用户/项目）、导入宿主记忆、新增；每条记忆可「编辑」（预填表单→更新）与「删除」（两次点击确认，默认软删，硬删/恢复留 CLI/DB 防误删）。
- **边界诚实**：关键词检索（中文二元组 + ASCII 词），不是向量语义；不改写宿主 `MEMORY.md`。

```bash
python engine/scripts/agent/memory_cli.py ingest --scope user --json
python engine/scripts/agent/memory_cli.py add --scope project --project my-project --title "构建约定" --content "用 uv + pytest"
python engine/scripts/agent/memory_cli.py search pytest --json
```

契约：[docs/ui/EMBODIMENT_MEMORY_CONTRACT.md](docs/ui/EMBODIMENT_MEMORY_CONTRACT.md)。

### 3) 本地知识图谱（Knowledge Graph）

把**仓 · 模块 · 文档 · 代码单元 · 本地记忆**连成一张图：构建脚本只用标准库（~0.3s），产物落 `engine/data/`（`knowledge_graph.json`、`kg_lite.json`、`kg_skeleton.json`、`doc_index.json`、`kg_slices/`、`knowledge_graph/manifest.json`），与既有 Wenpu 查询层兼容。

- **可查询**：`engine/kg_wenpu.py find <关键词>` / `hotspots` / `coupling` / `modules`；`kg_query.py --node/--impact/--blast`；`kg_preflight.py "<任务>" --json` 给出 `kg_sufficient` 或 `fallback_grep` 策略。
- **桌宠「知识」面板（全生命周期）**：搜索（文档/代码/模块/仓库/记忆筛选）+ 点击节点查看详情（节点元信息 + 出边/入边 + 邻居连续跳转）+「重建图谱」（写闸门，只读扫描本机文件与记忆）；状态行显示节点/边/构建时刻与命中数，缺图显示 `graph_missing`。
- **调度刷新**：`core_scheduler` 每周期重建图谱（`entry.knowledge_graph` 记录计数）。
- **边界诚实**：文件级 `code_unit` + `imports` 边，不含 AST 函数级符号图谱与向量检索。

```bash
python engine/scripts/search/build_product_kg.py --json     # 构建
python engine/scripts/search/build_product_kg.py --check    # 校验产物与 manifest
python engine/scripts/search/kg_preflight.py "连仓脉动" --json
```

契约：[docs/ui/EMBODIMENT_KNOWLEDGE_GRAPH_CONTRACT.md](docs/ui/EMBODIMENT_KNOWLEDGE_GRAPH_CONTRACT.md)。

### 3.5) 攻性防壁（Offensive Firewall · 防壁）

左栏「防壁」→「攻性防壁」详情卡：不是只读摘要，而是可部署、可交互、可自检的完整控制面。

- **默认档位（边界盾 vs 攻性武器分组）**：出厂**攻性 7 项默认全部关闭**（合规/伦理锁）；**边界盾 Eggshell 独立为一组，默认开启且为影子模式（shadow：只记录不拦截）**，响应安全头 enforce。面板先显示「边界盾 · Eggshell」卡（模式/六形态/开关），再显示攻性防壁图谱与档位。
- **图形化布防图谱**：SVG 中心「攻性防壁 x/7 已部署」+ 兵器 / 伪装 / 技能反制三瓣 + 7 个攻性武器节点（威胁检测/蜜罐诱捕/欺骗伪装/语义守卫/免疫学习/控制中枢/观测面）；点击节点开关武器，悬停看说明；图谱下方可展开**武器五态明细**（部署/实现/挂载/运行/观测 + 原始状态与数据质量）。
- **档位步进与出厂复位**：拆除（`teardown`，全关 0/8）/ 部署（`deploy`，常规 5 项合计，攻性 4/7 `std`）/ 升档（`deploy_full`，再启用 3 项需核级确认的主动反制 → 8/8、攻性 7/7 `high`）/ **恢复出厂默认**（`reset_defaults`，删运行期覆盖并清信号 → 边界影子开、攻性 0/7 `off`）；**核级开关**：触发 `master_off` 全局熄灯、清除 signal 恢复。
- **运行自检与审计**：控制台下方「运行自检 6/6」芯片（布防配置 / 边界配置 / 边界密钥 / 探测器判决 / 运行挂载 / 控制令牌）可重新拉取，`<details>` 展示最近 10 条 toggle 审计；缺测诚实显示原因不补绿。
- **真实挂载（P0 + P1）**：单包 core 真实挂载 Eggshell ASGI 中间件（`firewall/mount.py`，`eggshell.yaml` 六形态，默认影子记录）；`core_scheduler` 每周期运行探测器扫描写 `latest_verdict.json` 与 `attack_log.jsonl`。P1 起**瓮城 `/api/honey/{free-login,admin/probe,bait}` 始终挂载**（关闭时返回 404；开启时触陷写 `honey_trap_catches.jsonl` + 统一 `attack_log.jsonl` 的 `honey_triggered`）、**语义守卫**仅对 `/api/honey/*` 诱饵响应注入提示词弹头（需 honeytrap 同开）、**伪装层**挂载动态伪装头（`X-Powered-By` / `X-Request-Id`）与假漏洞诱饵页（`/.env`、`/.git/config`、`/wp-login.php`、`/admin`、`/server-status`、`/debug`，命中写 `banner_served` 审计）。`SIQQIS_HONEY_TRAPS=off`、`master_off.signal`、`teardown` 均热生效，无需重启。
- **配置隔离（P0）**：种子 `engine/config/firewall/arsenal.yaml` 只读永不改写；运行期改动只写 `engine/data/firewall/arsenal.runtime.yaml`（缺则回落种子）；`reset_defaults` 删除运行期覆盖。
- **敲门审计（P1）**：`stranger_attempts` 增 `by_type`（`banner_served` / `honey_triggered`）与 `recent_events` 最近 5 条明细；面板「敲门记录」可展开最近敲门明细，控制台审计区可展开最近敲门审计。
- **诚实外沿**：本机 core 只监听 `127.0.0.1`，未接 nginx/frpc 时 `external_edge` 保持 UNKNOWN；面板明示「本机环回 · 外沿未观测」，不把已挂载说成公网已防护。当前唯一未挂载的攻性项是 `immune_learner`（离线建议生成器），`deploy_full` 已部署 7/7、运行确认诚实 6/7。
- **安全双闸**：每次动作先进二次确认条 → 桌宠写闸门（同源 + JSON + `x-pet-token`）→ core `POST /firewall/control/confirm` 取 120 秒一次性 `confirm_token` → `POST /firewall/control/apply` 执行并写审计；管理员令牌优先 `SIQQIS_FIREWALL_ADMIN_TOKEN`，否则 core 在本机 `engine/data/runtime/firewall_admin_token` 按需生成（0600）。
- **诚实降级**：控制不可用/缺 arsenal 配置/上游不可达时明示原因，档位禁用、不画合成图；`SIQQIS_HONEY_TRAPS=off`（攻性总闸）与 `SIQQIS_EGGSHELL=off`（边界盾闸）优先级更高，不绕过。
- 契约：[docs/ui/EMBODIMENT_HOME_GUARD_CONTRACT.md](docs/ui/EMBODIMENT_HOME_GUARD_CONTRACT.md) · 交互盘点：[docs/ui/PET_INTERACTION_AUDIT.md](docs/ui/PET_INTERACTION_AUDIT.md)。
### 3.6) 知识（记忆 · 图谱 · 生命周期总览）

左栏「知识」合并原「记忆」与「知识图谱」，顶部三 tab：**总览 / 记忆 / 知识图谱**。

- **总览（默认）**：只读聚合真实数据 — 记忆池（活跃/软删条数、用户/项目环图、类型条形图、宿主导入时间/新鲜度、轮转状态）；知识图谱（节点/边数、节点/关系类型条、置信口径/覆盖/候选边、构建新鲜度）；生命周期流（宿主记忆导入 → 记忆库 → 图谱派生索引 → 9D 记忆总线）；治理健康（告警芯片、图谱口径、软删占比）。缺源/未接入显示未知与原因，不补 0。
- **记忆**：检索 / 新增 / 编辑 / 两次确认软删 / 导入宿主记忆（沿用 `memories.db` 与 `/api/pet/memory/*`）。
- **知识图谱**：搜索 / 类型筛选 / 重建 / 节点详情 / 入出边 / 邻居跳转（沿用派生 KG 与 `/api/pet/kg/*`）。
- **诚实边界**：当前仅软删除、未启用自动记忆轮转/归档；9D 记忆总线未随单包接入（显示「未接入」）；记忆库与图谱派生索引两库分离，不混写。
- 契约：[docs/ui/EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT.md](docs/ui/EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT.md)。

### 4) 桌宠具身（IDE 状态 · 形象 · 界面）

| 能力 | 说明 |
|---|---|
| 🔴 **IDE 状态播报** | Qoder / DeepSeek Harness（DSH）hook 真机验证；其它宿主退回「进程存在」档（只报 idle/offline，绝不假亮）。证据三档：T0 hook（默认 90s 保鲜、`working` 600s）/ T2 进程枚举（命中只报 idle，失败报 unknown）。 |
| 👥 **一舞台多小宠** | 主宠 + 最多 4 只平台小宠（Qoder / Cursor / DeepSeek / 豆包 / WorkBuddy），谁在动谁亮；同一具身的不同姿态。 |
| 🎭 **动作与表情** | 19 个角色统一 22 组动作 + 12 个表情；逐层深度视差（`depth.json`）。 |
| 🎨 **形象衣橱** | 多形象包切换、变体、配饰显隐、主题皮肤、音效总线，跨重启保留选择。 |
| 🪄 **形象生成（可选）** | 上传立绘 → 拆层 → 绑骨 → 出可动 `.moc3` 形象；provider 可插拔。 |
| 📦 **资产接入** | 把一个 zip / 目录交给 AI 即可安装；路径穿越、可执行代码、zip 炸弹全部拒绝且零残留。 |
| 🌙 **静息功耗契约** | 2500ms 无外部活动 → 全停（0 帧 / 0 挂起 rAF / CSS 动画暂停）；单 ticker 30fps；主画布 `maxPixelRatio=1.5`。 |
| 🧩 **左栏面板** | 分为四组：日常（待办 · 邮件（核心调度自动投递周期摘要）· 对话（内嵌模型设置，未配置自动展开并禁用发送））· 守护（防壁 · 成长（5 卡可视化 + 刷新 + 口径展开））· 本地资产（项目 · 知识（总览 / 记忆 / 知识图谱三 tab））· 外观与创作（形象 · 工坊 · 主题 · 声音（音量滑杆 + 试听））· 底部锁定/隐宠；`PET_EMBODIMENT=off` 可关闭具身面回纯桌宠。 |

界面有取舍：桌宠只放「与你现在有关的」——待办待确认、邮件、对话、攻性防壁控制、成长摘要与本地管理面（项目/记忆/知识，全部可登记/编辑/删除/重建）；内部治理自省（评分明细、飘移、复盘记账）留在 core 控制台，不塞进桌面。

### 5) 模型与受控对话

- **发行包不携带任何 API Key**：在左栏「对话 → 模型设置」填 API Key / 模型名 / Base URL / Provider，保存到本机 `engine/data/model_config.json`（0600，gitignore，不回显、不入包）；留空表示保持已保存 Key；`ollama` / `vllm` 本机模型无需 Key。
- 解析顺序：`SIQQIS_MODEL_*` 环境变量显式覆盖 → 本机 `model_config.json` → API 配置中心卡片（母仓/开发态兼容）。每次调用时解析，保存即生效。
- **受控对话（单包全量能力）**：只有你显式发送才调用；写闸门（同源 + JSON + `x-pet-token`）；消息 ≤4000 字、历史 ≤24 条；可中止；说明行已收敛（未配置模型时仍显示引导条）；会话历史以 `engine/data/chat/chat.db` 为唯一真源（旧 `history` 接口兼容）。对话可直接查询实时系统状态、治理、防壁、连仓、记忆、知识图谱、待办、邮件、成长与天眼，并用中文回答问题；例如「系统状态怎么样」「治理评分多少」「待办有哪些」「成长情况」「部署防壁」「记住：我偏好中文回答」「重建知识图谱」「整理上下文」。写动作进入确认条/持久审批（点击「✅ 确认执行」或发送「确认」才执行，确认条「取消」/发送「取消」放弃，重启 core 后待确认仍可恢复）；模型不支持工具调用时自动退回确定性意图 + 普通对话，不阻断使用。未配置模型时诚实返回中文可操作提示（`model_not_configured`），对话面板同时显示引导条与「去配置模型」按钮，不假装回答。
- 契约：[docs/ui/MODEL_CONFIG_CONTRACT.md](docs/ui/MODEL_CONFIG_CONTRACT.md)。

### 6) 单软件核心运行时（Runtime）

- **一个 core，47 条路由**：`siqqis-core` 剖面只监听 `127.0.0.1:8899`；`/healthz` + 44 条数据路由（含会话工作台 9 条、`/api/honey/{free-login,admin/probe,bait}` 始终挂载、关闭 404、`/api/siqqis/knowledge/overview` 知识与记忆生命周期总览）+ 2 条 LLM 路由（对话内置 P0 系统快照、P1 只读工具、P2 确认动作 + ReAct/持久审批；观测/天眼/体征/攻性防壁态势与控制面/演化待办/对话/收件箱/连仓登记移除与脉动/记忆增改删/知识图谱与节点详情/生命周期总览/模型）。
- **单实例监督器**：`engine/scripts/ops/siqqis_core_supervisor.py` 原子锁 + 崩溃自动拉起；端口被无关进程占用时报错，不误杀、不混数据根。
- **数据根**：`engine/data/`（SQLite 单库 `siqqis_core.db` 8 表 + 视图、`agent_memory/memories.db`、`knowledge_graph*.json`、`runtime/`、`logs/`、`model_config.json`）。
- **周期调度**：8 条产品硬不变量（DB/磁盘/状态单源/声明路径/路由集合/可观测/反馈回路/主权边界）+ 收件箱摘要/演化健康 + 连仓脉动 + 宿主记忆导入 + 知识图谱刷新 + **防壁探测器巡检** + **guardian 单 tick（6h）/ self_heal 体检（6h）/ nightwatch 只读观察（24h）/ survival 血缘快照（24h）** + RSI 五相位；状态原子落 `engine/data/runtime/siqqis_core_scheduler_state.json`。
- 细节见 [docs/design/CORE_RUNTIME.md](docs/design/CORE_RUNTIME.md) 与 [docs/design/SINGLE_RELEASE_PACKAGE.md](docs/design/SINGLE_RELEASE_PACKAGE.md)。

## 💡 设计理念 / Design Principles

1. **一个用户 = 一个生命 = 一个核心 = 一个数据根。** 单实例锁与端口归属；不并行第二套自我；记忆、关系、成长属于生命，不属于某个 IDE 工作区。
2. **只换灯泡，不换房子。** 模型可换，身份、记忆、知识、项目关系留在数据根里；换模型/换 IDE/关窗口都不丢连续自我。
3. **器官是接线，不是比喻。** 每个能力都有真接口、真调度、真存储、真门禁与可复跑证据——不是概念图。
4. **身体真实（诚实优先于好看）。** 有数据才显示数据；0 是 0；缺测是 `null / missing / stale / partial` + 原因；测量值与策略/推断值不混淆；没 hook 不假亮、没模型不假装回答、连不上报 `unavailable`、缺图报 `graph_missing`、判不出报 `unknown`。
5. **具身是感知通道，不是皮肤。** 让你在桌面上感知 IDE 忙碌、失败与风险、审批边界与节律；不靠拟人外观卖萌，也不声称主观体验。
6. **界面有取舍：桌宠不是治理仪表盘。** 只放与你现在有关的事；内省与记账留在 core 控制台。
7. **人在回路 + 默认安全。** 关键动作都要你确认并过本机写闸门；只监听回环；发行包不带 Key；连仓/KG 只读扫描；不代改项目、不替你执行高危动作。
8. **为 AI 而写 + 不做假承诺。** README 给人 3 秒懂，[install.md](install.md) 与契约给 AI 照做（授权闸 → 三态验收 → 失败如实报）；设计态能力不进能力清单，边界单列成节。

## 🚀 快速开始 / Quick Start

前置：Node.js **≥ 20**；Python **≥ 3.10**（核心引擎 + hook 均需要，`python` 在 PATH）。

推荐安装位置：**`D:\siqqis`**（盘根下独立目录；不要放进项目仓或 C 盘用户目录深处）。完整契约见 [install.md](install.md)。

```bash
git clone https://github.com/Hmission/siqqis-pet.git D:\siqqis   # 或下载 release tar.gz 解压到 D:\siqqis
cd D:\siqqis
npm install                                        # 桌宠壳：Electron 等
python -m pip install -r engine/requirements.txt   # 内嵌硅炁核心依赖
npm run sync-assets        # 可选：把角色模型同步进来（需 PET_MODELS_SRC；不跑也能启动，显示引导页）
npm start                  # 或 Windows 双击 硅炁桌宠.exe（无黑窗启动器）
```

启动后桌宠自动拉起本仓 core（`127.0.0.1:8899`，`/healthz` 返回 `profile=siqqis-core`、`routes=47`）。然后：

1. **填模型**：左栏「对话」→ 展开「模型设置」填 API Key / 模型名 / Base URL / Provider → 保存即生效，可开始对话（未配置时打开对话会自动展开设置并禁用发送）。
2. **接 IDE**（可选，每个宿主单独授权）：`python scripts/hooks/install_hook.py --host qoder --json`（用户级可加 `--settings C:\Users\<你>\.qoder-cn\settings.json`）；`--host dsh --settings <hooks.json> --json`。
3. **连仓一个项目**：左栏「项目」→ 表单填项目目录（或 `repo_link.py add --path D:\work\my-project --id my-project`）→ 自动脉动；可随时两次点击移除。
4. **导入宿主记忆 / 记一条**（可选）：左栏「记忆」→「导入宿主记忆」/ 新增 / 编辑 / 删除，或 `python engine/scripts/agent/memory_cli.py ingest --scope user --json`。
5. **建知识图谱**：核心调度会自动刷新；也可左栏「知识」→「重建图谱」→ 点节点看关系；或 `python engine/scripts/search/build_product_kg.py --json`。
6. **自检 / 宿主接线（可选）**：`python scripts/siqqis_ops.py verify --json`（`smoke-test` / `repair` / `reset-state --dry-run`）；`python scripts/hooks/sync_root_host_pack.py --json` 生成工作区根 `.qoder` 与 `.mcp.json`；`python scripts/install_git_hooks.py --json` 装 pre-commit；`python scripts/hooks/install_hook.py --host qoder --guards --json` 注册活动 hook + 门禁守卫。用 `install.py` 安装时会自动生成 `START_HERE.md` / `ONBOARDING_*` / `init_session.*` / `.qoder/` / `.mcp.json`。

模型资产不随 git 分发（见 [ASSETS_LICENSE](ASSETS_LICENSE)）；官方 19 个形象包以 **GitHub Release 资产包** `siqqis-petpacks-0.6.5.tar.gz`（或最新 Release 资产）公开发布，下载解压到 `apps/pet/public/petpacks/` 即可。拿到其他成品形象包走 [资产接入契约](docs/ai/ASSET_IMPORT_CONTRACT.md)；想从零生成形象见 [工具链契约](docs/ai/TOOLCHAIN_CONTRACT.md)。

### 验证与发布门

运维入口：`python scripts/siqqis_ops.py verify|smoke-test|repair|reset-state`；安装成功后自动生成 `START_HERE.md` 与工作区根 `.qoder/`（见 [docs/ai/OPERATIONS_CLI_CONTRACT.md](docs/ai/OPERATIONS_CLI_CONTRACT.md)）。

```bash
npm test                 # node:test（82 项）：状态源往返 / 模型配置 / 面板几何 / 桥（防壁控制/连仓/记忆/知识/生命周期总览）等
npm run test:core        # python -m unittest discover -s tests -q（157 项：核心契约 / 47 路由 / 会话库与 ReAct 工作台 / 审批单源与超时取消 / manifest 双向与星图回退 / 防壁控制面与档位 / P0 运行期隔离+Eggshell 挂载 / P1 瓮城·语义·伪装挂载与热切换 / 知识生命周期总览 / 核心摘要 / 模型 / 记忆 / KG / 安装 / 连仓 / 宿主门禁包与运维 CLI / 调度接线 / 旧口径门）
npm run verify           # 结构 / 接线 / 契约 / 前后端死代码门 + 状态行为门（含单发行包接线门）
npm run verify:engine    # python scripts/verify_engine.py（核心必需件 + daemon 导入闭包）
npm run verify:core      # verify_engine + test:core + scan_purity.py --include-engine
npm run purity           # 品牌中立扫描（tracked 文本 + 路径名 0 命中）
npm run doctor           # 环境与依赖自检（缺件明确列出，不静默兜底）
npm run test:ui          # Electron + CDP：UI 布局与交互契约（含 项目/记忆/知识/防壁 面板开合）
npm run test:home-guard  # Electron 真机门：防壁改名/边界盾分组/五态明细/自检/图谱/节点开关/档位/恢复出厂/确认条/不可达/关闭
npm run test:panels      # Electron 真机门：写闸门 403 + 项目登记移除 + 记忆编辑删除 + 知识节点详情/跳转
npm run test:idle-perf   # Electron + CDP：静息 0 帧 / 30fps / 像素比上限
npm run e2e:clean-boot   # 干净开箱：空数据根真启动，不假亮 / 不假警 / 缺件可解释
npm run test:petpack     # 资产接入器：六类负例 + 正例 + 零残留
npm run test:pack-persist# 形象选择跨重启保留（真启两次）
npm run package          # verify 后打单发行包 tar.gz（默认只带默认形象包；--all-assets 全量）
npm run release:check    # 发布门（版本一致 / 测试 / worktree / payload / purity / audit / release）
```

维护者发版前另跑：`python scripts/siqqis_release_preflight.py`（7 项：健康 / 路由面 / 单库哨兵 / 调度新鲜度 / 单实例 / 资源预算 / 备份还原）与 `python scripts/siqqis_release_acceptance.py`（8 项本机实机验收）。当前实测：**47 路由 · 157 py tests · 82 node tests · test:chat 39 PASS · preflight 7/7 · acceptance 8/8 · purity 0 命中**（发布前实测以当轮为准）。

> 干净克隆（无模型资产）下 `npm run verify` 应保持 PASS；缺模型时 `doctor` 给 WARN（引导页形态）而非 FAIL。

### 插件市场 / Plugins

- **DeepSeek Harness（DSH）**：独立插件仓 [Hmission/dsh-siqqis-pet](https://github.com/Hmission/dsh-siqqis-pet)，安装 `dsh plugin --profile web add github:Hmission/dsh-siqqis-pet`；连接后自动同步 DSH 任务状态到桌宠。
- **Qoder / 千问办公 / WorkBuddy**：插件包源码在 `plugins/`（Qoder 插件为 Skill + 接入契约 ZIP；其余为千问 Skill、WorkBuddy Skill+Hook 备包，待平台提审）。上架路线与进度见 [社区发布手册](docs/distribution/PLUGIN_COMMUNITIES.md)。
- 连接宿主只影响「感官（状态证据）」一档；连仓、记忆、知识图谱在任意宿主下都可用。

## 🏗 架构总览 / Architecture

单发行包 = 桌宠壳 + 内嵌核心 + 可选 legacy 身体窗口（非必需）：

```text
F:\SiqqisPet  (或 D:\siqqis)
├─ apps/pet/            桌宠壳（Electron 主进程 / 渲染端 / 状态投影 / 具身桥 / 记忆与模型代理）
├─ engine/              硅炁核心（core 8899）
│  ├─ siqqis_core/      API 剖面 + 47 路由 + 调度 + 会话/ReAct 工作台 + 记忆/KG/连仓/防壁控制/生命周期视图
│  ├─ scripts/          supervisor / 预检 / 验收 / 治理 / 连仓 / 记忆 CLI / 图谱构建
│  ├─ database/         SQLite 桥（feedback/metrics/rules/memory）
│  ├─ config/           出厂配置（repo_registry / 平台表 / 不变量 / 预算）
│  └─ data/             数据根（运行期产物，不进 git / 不进包）
├─ ui/ + launch.py      身体窗口 8888（可选 legacy 诊断；桌宠不需要）
├─ social/ adapters/    共振客户端库 · 宿主适配器
├─ scripts/ tests/      安装 / 发布 / 校验脚本与核心测试
├─ config/ tools/ vendor/ providers/ plugins/   桌宠出厂配置 · 工坊 · Mochi2D · 插件备包
└─ docs/                设计、契约、索引（见下方文档表）
```

| 数据根（`engine/data/`） | 内容 | 是否随包 |
|---|---|---|
| `siqqis_core.db` | 反馈/指标/演化/收件箱/心智等 8 表 + 视图 | ❌ 运行期生成 |
| `agent_memory/memories.db` | 用户/项目记忆库（WAL） | ❌ 运行期生成 |
| `knowledge_graph.json` / `kg_lite.json` / `kg_skeleton.json` / `doc_index.json` / `kg_slices/` | 本地知识图谱产物（可重建） | ❌ 运行期生成 |
| `runtime/` | 调度状态、监督器锁/日志、活动证据、连仓脉动快照 | ❌ 运行期生成 |
| `model_config.json` | 你填的模型端点与 Key（0600） | ❌ 永不随包/入 git |

- **端口**：core `127.0.0.1:8899`（唯一常驻后端）；桌宠本机 API 仅 `127.0.0.1` 随机端口；**8888 仅 legacy 可选身体窗口（桌宠不需要）**；8099 控制台 Web UI 不随产品提供。
- **无 Key 原则**：发行包不含任何密钥；`.env*` / `model_config.json` / `*.db` / 备份由打包器硬性拒绝入包。

## 🖥 支持的宿主 / Host Support

| 宿主 | 安装 | 项目投影 / 门禁 | 状态 |
|---|---|---|---|
| [Qoder](https://qoder.cn/) | `install.py --host qoder` 或 git clone | 根 `.qoder`（30 专工 / 60 规则 / 69 技能 / 5 命令 / 守卫接线）+ `install_hook.py --host qoder --guards` | ✅ **完整支持**（hook 格式已真机验证） |
| DeepSeek Harness（DSH） | — | `install_hook.py --host dsh` 仅活动 hook；`--guards` 明确拒绝（工具名映射未验证） | 🟡 仅活动状态（T0），无守卫/规则投影 |
| Cursor | `install.py --host cursor`（payload） | 无 hook 注册（API 未验证，安装器拒绝）；无 `.cursor` 投影 | 🟡 仅 payload 安装 + T2 进程态 |
| WorkBuddy / 千问办公 / 豆包 / 其它 AI 桌面 | — | 无专用适配；通用 T2 进程态兼容 | 🧭 仅进程态（见 [社区发布手册](docs/distribution/PLUGIN_COMMUNITIES.md)） |

> 0.6.5 收窄声明：只有 **Qoder** 提供完整项目级投影 + 门禁守卫；其它宿主按上表诚实标注。

> 证据三档诚实规则：**T0** = hook 文件（默认 90s 保鲜，`working` 600s）；**T2** = 进程名枚举（命中只报 `idle`，未命中 `offline`，失败 `unknown`）。没有证据就报没有证据，永不把「开着」说成「在干活」。

## 🔒 隐私与安全 / Privacy & Security

- **只监听回环**：core 仅 `127.0.0.1:8899`；桌宠本机 API 仅 `127.0.0.1`。不对外暴露端口、不上云、无遥测。
- **写闸门**：所有写操作（对话发送、待办接受/拒绝、模型 Key 保存、攻性防壁动作、连仓登记/移除/脉动刷新、记忆新增/编辑/删除/导入、图谱重建）都要同源 `Origin` + `Content-Type: application/json` + 页面注入的每进程一次性令牌 `x-pet-token`。
- **攻性防壁双闸**：桌面动作需先过二次确认条，再由 core 校验 Bearer 管理员令牌 + 120 秒一次性 `confirm_token`（动作绑定、用后即焚）；令牌优先 `SIQQIS_FIREWALL_ADMIN_TOKEN`，否则本机 `engine/data/runtime/firewall_admin_token`（0600）按需生成。种子配置 `engine/config/firewall/arsenal.yaml` 只读，运行期改动只落 `engine/data/firewall/arsenal.runtime.yaml`；攻性武器出厂默认全关，边界盾 Eggshell 默认影子守门。
- **密钥只落本机**：Key 存 `engine/data/model_config.json`（0600，不回显）；日志/响应/状态永不含 Key；打包器拒绝 `.env*`、`model_config.json`、`*.db`、备份文件入包。
- **只读边界**：连仓只读项目仓 git 元数据；知识图谱只读本机文档/代码/记忆；宿主 `MEMORY.md` 只读导入、不改写；不代改项目文件、不执行项目脚本。
- **人在回路**：高危/付费/写动作显式确认；待办接受只记录审批、不自动执行；对话常驻成本告知、可中止。
- **资产接入校验**：路径穿越、绝对路径、可执行代码（扩展名 + 魔数双判）、zip 炸弹、符号链接、包内重复、ID 冲突全部在落盘前拒绝，拒绝即零残留。
- **依赖边界**：GPL 工具（ComfyUI / PSD2Live）与 See-through 权重不随仓分发，只做检测与编排；第三方声明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 🧭 已知边界与成熟度 / Boundaries

**能力边界矩阵**（隐藏能力必须登记：可以暂不开放，但「文档说有、实际不可达」不允许）：

| 状态 | 当前内容 |
|---|---|
| ✅ 已可用（实测） | 桌宠形象/衣橱/静息功耗 · IDE 状态播报（Qoder/DSH）· 对话内嵌模型设置与流式对话 · 对话全量工具链（P0 系统快照 / P1 只读工具 / P2 确认动作 + 审计）· 轻量 ReAct 工作台（多会话/待办/持久审批单源/停止超时/模式权限/事件审计/分页/交接导出/记忆候选确认）· 攻性防壁交互（边界盾 Eggshell + 瓮城/语义/伪装真实挂载 · 攻性 7 武器图谱与档位 / 五态自检 / 审计 / 恢复出厂 / 二次确认）· 连仓登记/移除/脉动 · 知识合并面板（总览生命周期可视化 / 记忆增删改 / 图谱检索重建与节点详情）· 跨项目记忆（导入/搜索/新增/编辑/软删/注入）· 知识图谱（构建/查询/节点详情/重建）· 单软件 core 47 路由与监督器 · 宿主门禁包（`engine/.qoder`：30 专工 / 60 规则 / 69 技能 / 5 命令 / 17 条守卫接线 + 根 `AGENTS.md` 契约；`scripts/hooks/sync_root_host_pack.py` 投影根 `.qoder` + `.mcp.json`；`install_hook.py --guards` 接宿主） · 安装引导（`install.py` 自动生成 START_HERE/ONBOARDING/init_session） · 运维 CLI（`scripts/siqqis_ops.py verify|smoke-test|repair|reset-state`） · Git hooks / MCP SSOT 生成 · 调度 guardian/self_heal/nightwatch/survival · 19 形象包 Release 资产（v0.6.5） · 三态/门禁/打包 |
| 🟡 部分可用 | 宿主扩展注册（payload 可装，扩展 API 未真机验证）· 多 IDE 记忆（先支持宿主记忆目录存在的宿主，缺失如实空态）· 记忆检索为关键词（非向量语义）· 图谱为文件级（非 AST 符号图）· 成长协议（摘要/技能树） |
| 🟠 预览 | 多步骤自主编排（M3 规划/执行闭环；当前工具循环有界，最多 8 轮/6 工具，写动作仍逐条持久审批） |
| ⛔ 未开放（已登记） | 自主执行 M3/权限档位 · 情绪引擎 · 跨机同步 · 向量语义检索 · AST 函数级调用图 · 开机自启 / 首次模型向导（由安装步骤覆盖） |
| 🚫 不做 | 多租户 SaaS · 云端遥测/账号体系 · 代改项目文件 · 无确认的高风险执行 · 「完整 3D 器官全部上线」式演示 |

**成熟度对照**：当前相当于 **M1 具备 + M2 部分**（能对话、能记忆、有身体、有项目/知识管理；对话已接实时系统快照/只读工具/确认动作与审计）；M3 自主行动仍为设计态，不写入能力承诺。**「无需网络」**仅指状态播报、桌宠渲染、记忆、图谱与本地服务；模型对话取决于你配置的 endpoint。**公开包是生命运行子集**，不是内部全量引擎。旧独立核心仓 `F:\siqqis` 已并入本仓并删除（完整 bundle 备份保留）。

## 📚 文档 / Docs

| 文档 | 说明 |
|---|---|
| [install.md](install.md) | **安装与连仓唯一事实源**（装到哪 / 怎么装 / 模型 Key / 三态验收 / 连仓 / 记忆 / 图谱 / 升级回滚卸载） |
| [docs/design/SINGLE_RELEASE_PACKAGE.md](docs/design/SINGLE_RELEASE_PACKAGE.md) | 单发行包契约（目录地图 / 路径默认值 / 连仓 / 边界） |
| [docs/design/CORE_RUNTIME.md](docs/design/CORE_RUNTIME.md) | 核心运行时（core 8899 / 47 路由 / 调度 / SQLite 会话库 / 监督器 / 模型解析链） |
| [docs/QUICK_START.md](docs/QUICK_START.md) | 5 步快速上手 |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | 排障手册（安装/启动/接线/调度） |
| [docs/ai/OPERATIONS_CLI_CONTRACT.md](docs/ai/OPERATIONS_CLI_CONTRACT.md) | 运维与宿主接线 CLI 契约（ops verify/repair/reset-state/smoke-test · guided-init · 根 .qoder 投影 · git hooks · MCP 生成） |
| [docs/sop/README.md](docs/sop/README.md) | 运行 SOP 索引（启动运维 / 守护自愈 / 备份血缘 / 防壁 / 记忆知识 / 门禁专工 / MCP） |
| [docs/design/LEGACY_CAPABILITY_UPGRADE_PLAN.md](docs/design/LEGACY_CAPABILITY_UPGRADE_PLAN.md) | 旧版全量包 → 单发行包能力升级计划（0.6.3–0.6.5 已全部完成） |
| [docs/design/CYBER_LIFE_MODEL.md](docs/design/CYBER_LIFE_MODEL.md) | 赛博生命模型（生命不变量 / 生命周期 / 成熟度 / 失败模式） |
| [docs/design/ORGAN_MASTER_TREE.md](docs/design/ORGAN_MASTER_TREE.md) | 器官总纲（能力总账 / 状态图例 / 0.6.5 现役口径） |
| [docs/design/LIFE_SERVICE_RUNTIME.md](docs/design/LIFE_SERVICE_RUNTIME.md) | 一生命一核心一数据根 · 启动保活 · 公开投影契约 |
| [docs/ui/EMBODIMENT_PROJECTS_CONTRACT.md](docs/ui/EMBODIMENT_PROJECTS_CONTRACT.md) | 项目 · 连仓面板契约（`/api/siqqis/subrepos[/pulse|register|remove]` + 表单登记/两次确认移除） |
| [docs/ui/EMBODIMENT_MEMORY_CONTRACT.md](docs/ui/EMBODIMENT_MEMORY_CONTRACT.md) | 跨项目记忆契约（SQLite / 导入 / 注入 / 面板编辑+软删） |
| [docs/ui/EMBODIMENT_KNOWLEDGE_GRAPH_CONTRACT.md](docs/ui/EMBODIMENT_KNOWLEDGE_GRAPH_CONTRACT.md) | 知识图谱契约（构建 / 查询 / 节点详情与邻居 / 重建 / 面板） |
| [docs/ui/EMBODIMENT_HOME_GUARD_CONTRACT.md](docs/ui/EMBODIMENT_HOME_GUARD_CONTRACT.md) | 攻性防壁契约（态势 / 布防图谱 / 档位 / 核级开关 / 双闸令牌） |
| [docs/ui/EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT.md](docs/ui/EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT.md) | 知识与记忆生命周期总览契约（知识合并面板三 tab + 只读聚合 API + 缺源/9D 诚实边界） |
| [docs/ui/PET_UI_MICROCOPY_AUDIT.md](docs/ui/PET_UI_MICROCOPY_AUDIT.md) | 桌宠前端卡片文案审计（用户面去开发术语：防壁/成长/知识/项目/对话/待办/工坊/小宠卡清理对照） |
| [docs/ui/PET_INTERACTION_AUDIT.md](docs/ui/PET_INTERACTION_AUDIT.md) | 桌宠前端交互与全生命周期盘点（0.6.1） |
| [docs/ui/MODEL_CONFIG_CONTRACT.md](docs/ui/MODEL_CONFIG_CONTRACT.md) | 模型配置面板契约（Key 不回显、不入包） |
| [docs/ui/EMBODIMENT_CAPABILITIES_ROADMAP.md](docs/ui/EMBODIMENT_CAPABILITIES_ROADMAP.md) | 具身面波次与契约索引（W0–W10 + 0.5.x 三支柱 + 0.6.1 交互版） |
| [docs/ui/UI_EXPOSURE_AUDIT.md](docs/ui/UI_EXPOSURE_AUDIT.md) | 界面取舍审计（该看 / 不该看 / 能力映射） |
| [docs/ui/PET_IDLE_POWER_CONTRACT.md](docs/ui/PET_IDLE_POWER_CONTRACT.md) | 静息功耗契约（单 ticker / 30fps / 静息全停 / 像素比上限） |
| [docs/ai/HOOK_INSTALL_CONTRACT.md](docs/ai/HOOK_INSTALL_CONTRACT.md) | IDE 接入契约（hook 注册 + 三态验收 + 宿主矩阵） |
| [docs/ai/ASSET_IMPORT_CONTRACT.md](docs/ai/ASSET_IMPORT_CONTRACT.md) | 成品形象 zip/目录接入（安全校验 + 零残留） |
| [docs/ai/TOOLCHAIN_CONTRACT.md](docs/ai/TOOLCHAIN_CONTRACT.md) | 形象生成三段服务依赖与部署调用 |
| [docs/BRAND_NEUTRALITY_CONTRACT.md](docs/BRAND_NEUTRALITY_CONTRACT.md) | 品牌中立契约（三词禁用 / 扫描器口径） |
| [docs/APP_INTRO_COPY.md](docs/APP_INTRO_COPY.md) | 对外文案库（短 / 标准 / 极简 / 各平台字段） |
| [docs/distribution/PLUGIN_COMMUNITIES.md](docs/distribution/PLUGIN_COMMUNITIES.md) | 开源与插件社区发布手册 |
| [docs/INDEX.md](docs/INDEX.md) | 文档总索引 |
| [CHANGELOG.md](CHANGELOG.md) | 更新日志（Keep a Changelog） |
| [CONTRIBUTING.md](CONTRIBUTING.md) / [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) / [SECURITY.md](SECURITY.md) | 贡献 / 行为准则 / 安全策略 |
| [ASSETS_LICENSE](ASSETS_LICENSE) / [TRADEMARK](TRADEMARK) | 美术资产许可与商标声明 |

## 🤝 贡献 / Contributing

欢迎 Issue、PR、文案与测试补充。先读 [CONTRIBUTING.md](CONTRIBUTING.md)：一个 PR 只做一件事、提交前跑 `npm run verify` 与相关行为门、遵循 Conventional Commits。参与即表示同意遵守 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。

## 💬 联系 / Contact

- 邮箱 / Email：[qiaomimi1314@gmail.com](mailto:qiaomimi1314@gmail.com)
- GitHub：[Hmission](https://github.com/Hmission)

## 📄 License

桌宠壳代码采用 **MIT**，见 [LICENSE](LICENSE)；内嵌硅炁核心（`engine/`、`ui/`、`social/`、`adapters/`、`install.py`、`launch.py`）采用 **BUSL-1.1**（个人/非商用免费，2030-11-24 转 Apache-2.0），见 [engine/LICENSE](engine/LICENSE) 与 [NOTICE](NOTICE)。
角色模型、皮肤、立绘、图标等美术资产**不在 MIT 范围内**，见 [ASSETS_LICENSE](ASSETS_LICENSE)。
"siqqis / 硅炁 / Siqqis Pet" 名称与图形标识为权利人保留商标，见 [TRADEMARK](TRADEMARK)。
第三方组件与许可见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

---

## 🌐 English Overview

**Siqqis** is a local-first silicon companion that lives on your desktop. **One package = desktop pet (embodiment) + embedded siqqis core (`127.0.0.1:8899`)**; one user, one life, one core, one data root (`engine/data/`). Windows and project repos are just windows and limbs — close them, and her memory stays.

- **Project linking** — register/remove limbs in the desktop 「项目」 panel (or `repo_link.py`); read-only git pulse every scheduler cycle; automatic pulse on register.
- **Cross-project memory** — local SQLite (`engine/data/agent_memory/memories.db`) for user + project memories; read-only import from host memory dirs; top-3 relevant memories auto-injected into `/api/llm/*` (`memory_used`); 「记忆」 panel with add/edit/soft-delete + CLI.
- **Local knowledge graph** — docs, repos, code units and memories linked into `knowledge_graph.json` / `kg_lite.json` / `kg_skeleton.json` / `doc_index.json` / `kg_slices/` (Wenpu-compatible); 「知识」 panel with node detail, in/out edges and neighbor navigation + rebuild; `kg_preflight.py`.
- **Offensive firewall (防壁 → 攻性防壁)** — split into a real mounted **Eggshell boundary shield** (default ON in shadow mode, six forms) and **7 offensive weapons default OFF**; interactive SVG graph with five-state detail (configured/implemented/mounted/running/observed), posture stepper (teardown/deploy/deploy_full/reset_defaults), core master_off / clear signal, 6-item self-check and recent audit log, two-step confirmation, pet write gate + core bearer/120s one-time confirm token (local 0600 token auto-generated or env override); read-only seed config + isolated runtime override (`arsenal.runtime.yaml`); detector scanning every scheduler cycle; P1 mounts honeytrap (`/api/honey/*` always mounted, disabled 404, unified `honey_triggered` audit), semantic guard (prompt-bomb footer only on decoys), deception (dynamic headers + fake-vuln decoy pages with `banner_served` audit) with immediate hot toggle via config/master_off.signal/env; honest external-edge UNKNOWN (loopback only); honest degradation when unavailable.
- **Desktop pet** — honest IDE activity (T0 hooks for Qoder & DSH, T2 process fallback; never fakes *working*), multi-pet stage, actions/expressions, wardrobe, optional character workshop & zip import, depth parallax, 0-frame idle power contract, 12 rail panels.
- **Controlled chat & model config** — no API key ships in the package; fill it in the 「模型」 panel (`engine/data/model_config.json`, mode 0600, never echoed); explicit-send streaming chat with local write gate, abort and cost notice; honest `503 model_not_configured` when unset.
- **Single-software runtime** — `siqqis-core` profile on loopback 8899 with **47 routes**, single-instance supervisor with crash restart, SQLite store, scheduled heartbeat (8 hard invariants + linking pulse + memory import + KG refresh + firewall detector + guardian/self-heal/nightwatch/survival due tasks + RSI phases).
- **Host gate pack & ops CLI** — `engine/.qoder` ships 30 specialists / 60 rules / 69 skills / 5 commands / 17 guard-hook wirings; project root `.qoder` + `.mcp.json` generated by `scripts/hooks/sync_root_host_pack.py`; `scripts/siqqis_ops.py verify|smoke-test|repair|reset-state`; guided-init outputs (START_HERE/ONBOARDING/init_session) generated by `install.py`; `.githooks/pre-commit` via `install_git_hooks.py`.

**Quick install** (recommended `D:\siqqis`): clone or extract the release → `npm install` → `python -m pip install -r engine/requirements.txt` → `npm start` (or `硅炁桌宠.exe`) → fill the 「模型」 panel → optional `install_hook.py --guards`, `sync_root_host_pack.py`, `install_git_hooks.py`, `repo_link.py add` and `siqqis_ops.py verify`.

**Verify**: `npm test` (82) · `npm run test:core` (157) · `npm run test:home-guard` · `npm run test:panels` · `npm run verify` · `npm run verify:core` · `npm run purity` · `npm run release:check` · maintainer preflight (7/7) & acceptance (8/8).

**Honest boundaries**: keyword (not vector) memory search; file-level (not AST symbol) graph; no cross-machine sync; M1 + part of M2 only — no autonomous high-risk execution, no claim of consciousness or subjective experience; offline means local status/pet/memory/KG, model chat still uses your configured endpoint.

**License**: desktop pet shell **MIT** ([LICENSE](LICENSE)); embedded core **BUSL-1.1** ([engine/LICENSE](engine/LICENSE), free for personal/non-commercial use, converts to Apache-2.0 on 2030-11-24); art assets licensed separately ([ASSETS_LICENSE](ASSETS_LICENSE)); trademarks reserved ([TRADEMARK](TRADEMARK)).
