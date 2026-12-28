# 硅炁轻量 ReAct 自我管理工作台方案

> 状态：W0–W4 + 审计 P0/P1/P2 整改已实施（2026-12-28；以实机/打包证据封版） · 基线：`F:\SiqqisPet` / v0.6.1 · 日期：2026-12-28
> 关联：[CORE_RUNTIME.md](CORE_RUNTIME.md) · [SINGLE_RELEASE_PACKAGE.md](SINGLE_RELEASE_PACKAGE.md) · [EMBODIMENT_CHAT_CONTRACT.md](../ui/EMBODIMENT_CHAT_CONTRACT.md) · [CAPABILITY_MATRIX.md](CAPABILITY_MATRIX.md) · [PET_INTERACTION_AUDIT.md](../ui/PET_INTERACTION_AUDIT.md) · [窗口变更记录](../handoff/2026-12-28-chat-workbench-window.md)

## 0. 结论先行

**做法：在存量基础设施上迭代升级，不重写、不另起 Node Harness、不做 DSH 兼容。**

1. **定位**：桌宠对话窗升级为“轻量 IDE 式硅炁自我管理工作台”——用 ReAct 多步对话管理硅炁自身（系统、治理、防壁、连仓项目、记忆、知识图谱、待办、邮件、成长、天眼），并具备 IDE 级会话管理与全生命周期治理。
2. **路线**：保留现有 Electron 桌宠 + Python `siqqis-core`（8899）单栈；新增 3 个 core 模块 + 1 个 SQLite 会话库 + 会话 API + 工作台 UI；现有 P0/P1/P2 对话工具链、SSE 协议、写闸门、审计全部复用。
3. **不做的**：不复制/兼容 DSH，不搬 DSH 会话格式/Cordis 插件/子代理工作流；不加代码文件编辑/终端/Shell 工具；不新增第二个常驻运行时。
4. **结果**：会话真实落盘、多会话工作台、ReAct 步骤与推理可见、待办/压缩/收口/交接导出、记忆候选确认、持久审批单源、停止/总超时、模式/权限选择与事件审计；对话回答仍只读/受控写，安全边界不破。

---

## 1. 决策：升级还是迭代？

### 1.1 三条路线对比

| 路线 | 做法 | 代价/风险 | 结论 |
|---|---|---|---|
| A. 重写新 Agent 运行时 | 新建 Node/Python Harness，替换 `llm_router`/`chat_body`/UI | 丢掉已沉淀的 47 路由、核心单测/Node/Electron 门禁、P0/P1/P2 工具链、写闸门与审计；双运行时运维 | 不选 |
| B. 搬 DSH / 做兼容 | 引入 DSH 内核/会话 v4/插件体系 | 244MB 桌面壳、许可与版本漂移、旧病（串行钩子、上下文只增不减）一起搬入，偏离“轻量自我管理” | 不选 |
| C. 存量迭代升级 | 原栈加模块：SQLite 会话库 + ReAct 编排 + 上下文引擎 + 会话 API + 工作台 UI | 需做路由/契约同步与 UI 扩展，但改动收敛、可逐波验收、可回滚 | **选** |

### 1.2 “迭代升级”的四层定义

- **架构迭代（additive）**：在 `siqqis_core/services/siqqis/` 新增 `chat_session_store.py`、`chat_context.py`、`chat_react.py`；现有 `chat_tools.py`、`chat_body.py`、`chat_projection.py`、`llm_router.py`、`core_scheduler.py` 增量改造；不引入新运行时/新语言栈。
- **接口升级（向后兼容）**：保留 `/api/siqqis/chat/stream`、`/api/siqqis/chat/history`、`/api/llm/ask`、`/api/llm/think-stream` 请求形态与既有 SSE 字段；新增字段与路由只做加法。
- **数据增量迁移**：新增 `engine/data/chat/chat.db`，不迁移/不改写 `siqqis_core.db`、`memories.db`；旧会话/旧 localStorage `session_id` 无历史时诚实降级。
- **UI 渐进升级**：保留小窗聊天；对话面板可展开为工作台（左会话栏 / 中对话 / 右治理抽屉），不改桌宠其余面板与左栏结构。

### 1.3 借鉴 DSH 的边界

只借鉴其被验证的 Agent 工作台范式：ReAct 步骤循环、会话生命周期与统计、目标/计划/待办、上下文压力与压缩、token 用量、权限/审批、稳定前缀保缓存、进程内钩子。**不借鉴**：DSH 兼容/导入、插件宿主、子代理/工作流/技能市场、代码编辑/终端工具链、双运行时。

---

## 2. 现有基础设施盘点（2026-12-28 基线）

### 2.1 运行形态与启动链

| 设施 | 现状 | 对方案的支撑 |
|---|---|---|
| 桌宠壳 | Electron [`apps/pet/main.js`](../../apps/pet/main.js) + `apps/pet/public/*`；本机 API 端口 `2456`；页面注入每进程 `x-pet-token` 写闸门 | 直接承载工作台 UI 与会话代理；写操作继续过写闸门 |
| 核心进程 | `python -m siqqis_core.api.serve serve --profile siqqis-core --host 127.0.0.1 --port 8899`；只监听回环 | ReAct 与会话 API 全部挂此进程 |
| 监督器 | [`engine/scripts/ops/siqqis_core_supervisor.py`](../../engine/scripts/ops/siqqis_core_supervisor.py)：原子单实例锁、崩溃自动拉起（上限 3 次）、`/healthz` 轮询 | 会话运行中途崩了由它拉起；`chat_runs` 启动时把 `running` 标 `interrupted` |
| 启动/安装 | `launch.py`（身体窗口 8888 + 确保 core 8899）、`install.py`（升级覆盖代码、保留 `engine/data/`、自动 verify） | 会话库落 `engine/data`，升级/回滚天然保留 |
| 发布链 | `scripts/package.mjs`（git tracked 清单 + 资产裁剪）、`scripts/release_check.py`（7 项）、`siqqis_release_preflight.py`（7 项）、`siqqis_release_acceptance.py`（8 项） | 新模块/测试/文档需同步 payload 与门禁 |
| 版本 | `.version` / `package.json` / `siqqis.plugin.json` 当前 0.6.1 | 波次完成后按既有语义版本节奏推进 |

### 2.2 Core 运行时与路由

- `api/serve.py` 有 `full`（8888 全量）与 `siqqis-core` 两个剖面；core 由 `api/siqqis_core_router.py` 显式组装，只挂消费面路由，不加载 8 个 dev body（`mind_body`/`north_star_body`/`blocks_body`/`nodes_body`/`model_health_body`/`organization_health_body`/`life_chain_body`/`dashboard_snapshot`）。
- 当前 `siqqis-core` 路由 **47 条**（`/healthz` + 44 数据路由 + 2 条 LLM 路由）：
  - 观测/状态：`observation`、`skyeye`、`vitals`、`knowledge/overview`
  - 治理动作：`firewall/situation`、`firewall/control/{status,confirm,apply}`、`evolution/{pending,accept,reject}`、`outbox/*`、`subrepos/*`、`memory/*`、`kg/*`
  - 对话：`/api/siqqis/chat/{stream,history}` + 会话工作台 9 条（`sessions`、`sessions/{id}`、`messages`、`runs`、`todos`、`compact`、`close`、`stop`、`approvals/{id}/decide`）+ `/api/llm/{ask,think-stream}`
  - 防壁诱饵：`/api/honey/*` 3 条
- 路由契约真源：`CORE_EXACT_PATHS`（`api/siqqis_core_router.py`）+ `tests/test_core_profile.py` + `test_llm_router.py`/`test_core_memory.py`/`test_product_kg.py` 的 `len(paths)==47` 断言 + `product_invariants_probe.py` 的 `routes_subset` + `docs/design/organ_manifest.json::core_routes` 双向校验。
- 核心后台：`core_scheduler.py` 每周期（默认 2h）跑治理快检、8 条产品硬不变量、反馈健康、连仓脉动、知识图谱刷新、防壁 detector、宿主记忆导入（6h due）、周度复盘（7d due）、RSI 五相位、收件箱周期摘要；状态落 `engine/data/runtime/siqqis_core_scheduler_state.json`。

### 2.3 数据面

| 存储 | 内容 | 现状/边界 |
|---|---|---|
| `engine/data/siqqis_core.db` | SQLite：`feedback_events` / `hourly_agg` / `metric_snapshots` / `daily_agg` / `core_outbox_items` / `core_evolution_suggestions` / `core_evolution_triage_events` / `core_mind_health_scores` + `_siqqis_migration_meta` | 产品状态镜像库；哨兵只读校验 |
| `engine/data/agent_memory/memories.db` | SQLite `core_memories`（用户/项目记忆；软删） | 记忆 SSOT；实测活跃约 109 条（动态） |
| `engine/data/knowledge_graph.json` + `doc_index.json` + `kg_slices/` | 产品知识图谱与文档索引（`build_product_kg.py` 派生） | 只读派生，保留完整文件 |
| `engine/data/runtime/` | `siqqis_core_scheduler_state.json`、`repo_pulse.json`、`pet_activity*`、supervisor lock、防壁令牌 | 运行态与锁；不混业务表 |
| `engine/data/firewall/` | `arsenal.runtime.yaml`、`latest_verdict.json`、`attack_log.jsonl`、`honeypot` 产物 | 运行期覆盖/审计 |
| `engine/data/chat/` | `actions.jsonl`（动作审计）+ `chat.db`（会话/消息/运行/步骤/审批/待办/检查点/事件/用量，W1 已落地） | 会话库为唯一真源；WAL + `schema_migrations` |
| `engine/data/session*`、`engine/data/session_context/` | 母仓历史遗留数据/桥接文件 | 不在 product core 主链，不作为新会话真源 |

**数据层决策**：新增独立 `engine/data/chat/chat.db`（SQLite WAL，单写者），不改 `siqqis_core.db`/`memories.db`；`actions.jsonl` 保留为动作审计，不替代会话库。

### 2.4 现有对话链路与缺口

已具备（`584a54d`）：

- **链路**：`chat_client.js` → `POST /api/pet/chat/stream`（写闸门）→ core `/api/siqqis/chat/stream`（`chat_body.py`）→ `/api/llm/think-stream`（`llm_router.py`）。
- **P0 快照**：每轮注入实时系统上下文（CPU/内存/磁盘/进程 + 治理/调度/防壁/记忆图谱/连仓/收件箱），≤2400 字。
- **P1 只读工具（14）**：`system_status`、`governance_status`、`firewall_status`、`projects_status`、`knowledge_status`、`memory_search`、`kg_search`、`outbox_status`、`todos_status`、`evolution_status`、`growth_status`、`skyeye_status`、`services_status`、`capabilities_status`；确定性意图兜底 + 原生 `tools` 循环 ≤4 轮。
- **P2 受控动作（12）**：防壁控制、项目登记/移除/脉动、记忆增改删导入、图谱重建、收件箱已读、演化审批、治理体检；写动作需确认，确认后执行并写 `actions.jsonl`。
- **前端**：`chat_client.js` 支持思考折叠、工具动作行、工具徽章、确认条、继续条、Markdown、`session_id` localStorage；`index.html` 对话面板内嵌模型设置、未配置自动展开并禁用发送、API Key 粘贴不被刷新清空。
- **契约/门禁**：`docs/ui/EMBODIMENT_CHAT_CONTRACT.md`；Python 103 OK、Node 82 pass、`test:chat` 21 PASS、`verify`/`verify:core` PASS、`release:check` 7/7。

已确认缺口：

1. **历史未真正落盘**：`chat_body.chat_history` 仍依赖 `king_console.chat_store`（PostgreSQL，单包默认 JSON 模式），实测 `/api/siqqis/chat/history?session_id=...` 返回 `messages: [] / empty_reason: no_data_yet`；`chat_body` 流式入口不写 user/assistant 消息。
2. **单会话**：前端只存一个 `session_id`；无列表/新建/切换/重命名/置顶/归档/删除/搜索/分页。
3. **审批不持久**：`chat_tools` 待确认台账在进程内 dict（TTL 300s），core 重启即丢；无持久 approval 记录。
4. **ReAct 仅简版**：循环内联在 `llm_router`（4 轮上限）、未捕获 DS4.1 `reasoning_content`、无 run/step/usage 落盘、无“到限/超时→检查点续跑”、无会话互斥/取消状态、无计划/待办/目标。
5. **上下文无治理**：靠客户端回传最近 20 条 `history`，无 token 预算、摘要/自动压缩、检查点、用量统计。
6. **UI 未成工作台**：对话面板无会话侧栏、无计划/待办/上下文/活动记录抽屉；`chat_client.js` 中 `_expanded=false`（富视图未启用）。
7. **已有可借鉴但未接入的母仓副本**：`engine/king_console/{chat_store.py,thinking_loop.py,context_711.py}`、`engine/scripts/session/session_manager.py` 存在于单包，但基于 PG/母仓重依赖/外部工具（shell/文件写），**只借设计不直接接入**。

### 2.5 前端与交互

- 左栏 11 个功能入口按四组：日常（待办/邮件/对话）· 守护（防壁/成长）· 本地资产（项目/知识）· 外观与创作（形象/工坊/主题/声音）+ 底部锁定/隐宠。
- 复用的聊天 DOM：`#chat-panel` → `.chat-card` → `.chat-head`（标题/状态/会话标题 + 工作台/模型设置/关闭；工作台展开显示模式/权限/上下文/模型芯片）+ `#chat-model-settings` + `#dws-chat-panel`（消息区/输入区）。
- 文案已完成去开发术语（`PET_UI_MICROCOPY_AUDIT.md`）；新工作台继续沿用用户面中文，不暴露 `recon/exec/run/FSM/chat_tools` 等内部词。
- 桌宠交互门：`test:chat`（21 PASS，含工具动作行/工具徽章/确认条点击）、`test:panels`（16 PASS）、`test:ui`、`test:home-guard`（24 PASS）、`test:growth`（10 PASS）、`e2e:clean-boot`。

### 2.6 安全、审计与诚实边界

- 桌宠写入口：同源 `Origin` + `Content-Type: application/json` + `x-pet-token`（每进程令牌）；`main.js` 各写路由均过 `passLocalWriteGate`。
- core 防壁写：Bearer 管理员令牌 + 120s 一次性 confirm_token + 动作绑定；运行期配置与种子隔离。
- 对话写动作：白名单 handler + 确认 + `actions.jsonl`；不提供任意 shell/文件读写/网络请求。
- 记忆：`memories.db` 单库，默认软删；宿主 `MEMORY.md` 只读不写。
- 路由/品牌/纯度：`scan_purity.py`、`verify_engine.py`、`release_check.py`、`product_invariants_probe.py`。
- 诚实规则：缺数据 `available:false + reason`，不补 0/不假绿；`model_not_configured` 等错误明确中文提示。

### 2.7 调度、观测与治理

- 观测面：`observation_projection`（audience 门控）、`skyeye`、`vitals`、`knowledge/overview`、`core_scheduler` 状态、`product_invariants_probe` 8 条硬不变量。
- 治理动作：防壁控制、演化审批、收件箱、连仓、记忆、知识图谱重建、治理体检（对话工具已接）。
- 缺观测项（本方案补齐）：会话数/活跃会话/上下文压力/会话 token 与耗时/审批积压/ReAct 步数/压缩次数/取消/失败率。

### 2.8 构建、测试与发布

- Python：`python -m unittest discover -s tests -q` → **103 OK**（含 `test_chat_tools.py`、`test_llm_router.py`、`test_core_profile.py` 等）。
- Node：`npm test` → **82 pass**；`npm run verify` / `verify:core` PASS；`npm run test:chat` 21 PASS；`test:panels` 16 PASS；`test:ui` / `home-guard` / `growth` PASS。
- 发布：`release:check` **7/7 PASS**；`package/siqqis-pet-0.6.1-no-assets.tar.gz` 当前 2232 files / 62.1 MiB（`584a54d` 后重建）；安装器升级保留 `engine/data`。
- 约束：`install.py`/`package.mjs` 按 git tracked 生成 payload → 新文件必须纳入提交后再打包；新增路由必须同步 5 处路由契约/探针与文档。

### 2.9 基础设施结论

**现有底座足够承载轻量 ReAct 自我管理工作台**：单 core、单数据根、单桌宠壳、工具注册表、SSE、写闸门、审计、调度、终端观测门与发布链都已具备；缺口集中在“对话会话域”——用 3 个 core 模块 + 1 个 SQLite 库 + 一组会话路由 + 工作台 UI 增量补齐即可，无需重构其他器官。

---

## 3. 目标架构

### 3.1 总体结构

```
桌宠工作台 (Electron, apps/pet)
  ├─ 左：会话列表 / 搜索 / 新建 / 归档
  ├─ 中：ReAct 对话流（思考/动作/结果/审批/继续/引用）
  └─ 右：计划待办 / 会话概览 / 活动记录
          │  /api/pet/chat/*  (本机写闸门 + token)
          ▼
siqqis-core (FastAPI, 127.0.0.1:8899)
  ├─ chat_session_router.py   会话 CRUD/消息/运行/待办/压缩/收口/审批
  ├─ chat_react.py            ReAct 编排（思考→行动→观察→反思→答复）
  ├─ chat_context.py          上下文装配 / 预算 / 压缩 / 使用统计
  ├─ chat_tools.py            现有 14 读 + 12 受控写 + 新会话治理工具
  ├─ chat_body.py             流式代理 / 兼容旧 endpoint / SSE 映射
  ├─ chat_projection.py       公开投影（脱敏）
  └─ 既有能力面：skyeye/vitals/observation/firewall/projects/memory/kg/outbox/evolution/growth...
          │
          ├─ SQLite: engine/data/chat/chat.db（会话/消息/运行/步骤/审批/待办/检查点/用量）
          ├─ JSON/SQLite 既有数据：governance / runtime / memories.db / knowledge_graph / firewall ...
          └─ data/chat/actions.jsonl（系统动作审计，继续保留）
```

### 3.2 新增/改造模块

| 文件 | 动作 | 职责 |
|---|---|---|
| `engine/siqqis_core/src/siqqis_core/services/siqqis/chat_session_store.py` | 新增 | SQLite schema/迁移、sessions/messages/runs/steps/approvals/todos/checkpoints/usage 的原子 CRUD、分页、搜索、会话锁 |
| `.../chat_context.py` | 新增 | 上下文拼装（系统提示+模式+摘要+最近消息+记忆+快照）、token 估算、压力计算、摘要/检查点、用量聚合 |
| `.../chat_react.py` | 新增 | ReAct 引擎：reasoning/tool loop、审批暂停/恢复、继续/取消、会话锁、run/steps/usage 落库、SSE 事件 |
| `.../chat_session_router.py` | 新增 | `/api/siqqis/chat/sessions*`、`/api/siqqis/chat/approvals/{id}/decide` 路由 |
| `.../chat_tools.py` | 增量 | 工具元数据（risk/preview/approval）+ 新增 `session_status/session_search/usage_status/session_plan/session_compact/session_handoff/session_close/session_rename/session_archive` |
| `.../chat_body.py` | 增量 | 流式入口委托 `chat_react`；历史/append/poll 切到 `chat_session_store`；保留旧 SSE 字段兼容 |
| `.../chat_projection.py` | 增量 | 公开投影历史读取切新库；不暴露内部路径/密钥/推理详情（推理仅按契约展示） |
| `.../llm_router.py` | 增量 | 保留模型解析与 `/api/llm/ask|think-stream` 兼容入口；主要调用链迁入 `chat_react` |
| `.../core_scheduler.py` | 轻量增量 | 可选的会话过期/孤儿 run 清理（只标记 interrupted，不自动删内容）；会话统计写入调度摘要 |
| `apps/pet/main.js` | 增量 | `/api/pet/chat/sessions*` 代理；GET 只读、写方法必过 `passLocalWriteGate` |
| `apps/pet/embodiment/embodiment_bridge.js` | 增量 | 会话相关桥函数（列表/详情/消息/改名/归档/删除/待办/审批）与测试接入 |
| `apps/pet/public/chat_client.js` | 增量 | 多会话路由/切换/持久化/ReAct 步骤/审批卡/上下文芯片/继续/取消 |
| `apps/pet/public/index.html` + `chat.css` | 增量 | 对话面板工作台化：左会话栏、右抽屉、顶栏；保留小窗形态与现有 DOM id |
| `apps/pet/public/chat_sessions.js`（可选拆分） | 新增 | 若 `chat_client.js` 超出维护体量，拆出会话管理模块；不引框架 |
| `docs/ui/EMBODIMENT_CHAT_SESSION_CONTRACT.md` | 新增 | 会话/ReAct/审批/上下文/路由/事件/状态机/迁移契约 |
| 既有 `docs/ui/EMBODIMENT_CHAT_CONTRACT.md` | 更新 | 补充新 SSE 字段、会话 API、工具扩展、验收门 |

### 3.3 SQLite 数据模型（`engine/data/chat/chat.db`）

```
chat_sessions(
  id TEXT PK, title TEXT, title_source TEXT DEFAULT 'auto',
  mode TEXT DEFAULT 'assistant',            -- assistant|governance|readonly|patrol
  permission TEXT DEFAULT 'standard',       -- readonly|standard
  status TEXT DEFAULT 'active',             -- active|archived
  pinned INTEGER DEFAULT 0,
  summary TEXT, summary_until_message_id INTEGER,
  message_count INTEGER DEFAULT 0, context_tokens_est INTEGER DEFAULT 0,
  last_run_at TEXT, closed_at TEXT, archived_at TEXT, deleted_at TEXT,
  created_at TEXT, updated_at TEXT, metadata_json TEXT
)

chat_session_events(
  id TEXT PK, session_id TEXT, event TEXT, payload_json TEXT, created_at TEXT
)

chat_messages(
  id INTEGER PK AUTOINCREMENT, session_id TEXT, role TEXT, content TEXT,
  reasoning TEXT, model TEXT, metadata_json TEXT, created_at TEXT
)

chat_runs(
  id TEXT PK, session_id TEXT, user_message_id INTEGER, assistant_message_id INTEGER,
  phase TEXT, status TEXT,                      -- running|waiting_approval|completed|interrupted|failed|continued
  iterations INTEGER DEFAULT 0, tool_calls INTEGER DEFAULT 0, approval_count INTEGER DEFAULT 0,
  usage_json TEXT, checkpoint_json TEXT, duration_ms INTEGER,
  created_at TEXT, updated_at TEXT
)

chat_steps(
  id INTEGER PK AUTOINCREMENT, run_id TEXT, session_id TEXT, seq INTEGER,
  kind TEXT, tool TEXT, args_json TEXT, result_text TEXT, duration_ms INTEGER, created_at TEXT
)

chat_approvals(
  id TEXT PK, session_id TEXT, run_id TEXT, tool TEXT, args_json TEXT,
  summary TEXT, risk TEXT DEFAULT 'medium', status TEXT DEFAULT 'pending',
  expires_at TEXT, decided_at TEXT, result_json TEXT, created_at TEXT
)

chat_todos(
  id TEXT PK, session_id TEXT, run_id TEXT, text TEXT,
  status TEXT DEFAULT 'pending',                -- pending|in_progress|done|cancelled
  source TEXT DEFAULT 'assistant', created_at TEXT, updated_at TEXT
)

chat_checkpoints(
  id TEXT PK, session_id TEXT, kind TEXT,      -- auto_compact|manual_compact|closeout|handoff
  summary TEXT, covers_until_message_id INTEGER,
  tokens_before INTEGER, tokens_after INTEGER, metadata_json TEXT, created_at TEXT
)

schema_migrations(version INTEGER PK, applied_at TEXT, note TEXT)
```

- 索引：`chat_messages(session_id, id)`、`chat_runs(session_id, created_at)`、`chat_steps(run_id, seq)`、`chat_approvals(session_id, status)`、`chat_todos(session_id, status)`、`chat_sessions(status, updated_at)`。
- 单写者：所有写操作走 `chat_session_store` 事务；`PRAGMA journal_mode=WAL`、`busy_timeout=5000`；不允许多个直接连接写。
- 会话锁：进程内 + DB 轻锁（`chat_runs.status='running'` 唯一约束检查），同一会话同时只允许一个活跃 run；冲突返回 `409 session_busy`。
- 迁移：`schema_migrations` 管理；旧库不存在自动建表；只增不删列；任何失败不静默。
- 与 `actions.jsonl` 分工：`chat_approvals` = 对话内待确认/审批状态；`actions.jsonl` = 所有系统动作执行审计（保留不替代）。

### 3.4 事件协议（SSE 兼容加法）

保留现有 compact SSE 全部字段，增量新增：

- `meta`：加 `run_id`、`session_title?`、`mode`、`permission`、`context_tokens_est`、`context_budget`、`context_percent`。
- 思考：`{"type":"thinking","kind":"reasoning","content":"...","duration_ms":N,"step":N}`（`chat_body` 仍映射为现有 `set kind=thinking`/`thinking` 兼容形态）。
- 动作/结果：`tool_call{tool,args,step,pending,approval_id?}`、`tool_result{tool,ok,result,error,step}`。
- 审批：`approval{approval_id,session_id,run_id,tool,summary,risk,expires_at}` + `done{phase:"recon",needs_confirmation:true,approval_id}`；确认/取消可沿用文本词（兼容旧前端）或走审批决定接口。
- 会话/上下文事件：会话事件落 `chat_session_events`（created/title_updated/mode_changed/permission_changed/status_changed/pinned_changed/compacted/closed/stopped）；SSE 发 `session{event:"title_updated|stopped"}`、`context{event:"compacted",percent,tokens,budget}`、`approval{...}`；待办通过 `/todos` API/`session_plan` 工具读写（不设独立 goal/plan 字段）。
- `done`：保留 `ok,response,phase,needs_confirmation,tool_calls,iterations,tool_fire,needs_continue,artifacts,duration_ms`；新增 `run_id,approval_id?,context_percent?,usage?`。
- 错误：`error{message,code?}`，保持现有失败诚实与中文映射。

不产生 `governance/routing` 假事件；如未来接入硅炁路由再按既有字段扩展。

### 3.5 ReAct 流程

```
用户消息
  │
  ▼
[0] 会话锁 + 解析 session（无则创建/落库 user 消息）
  │
[1] 上下文装配：系统提示 + 模式 + 会话摘要 + 最近消息 + 相关记忆 + 实时快照
  │
[2] recon 循环（max 8 iterations）：
      DS4.1 流式返回 reasoning_content + content + tool_calls
      → emit thinking(reasoning)
      → 只读工具：并行执行（上限 6/轮），写 chat_steps，emit tool_call/tool_result
      → 写动作：不执行；写 chat_approvals(pending) + emit done{needs_confirmation,phase:recon}
                用户确认（UI 按钮 / “确认”文本 / approvals decide）
                → 执行白名单动作 + actions.jsonl 审计 → 回填 tool_result → 继续循环
      → 无 tool_calls → 最终答复
  │
[3] 收口：写 assistant 消息、run 终态、usage、自动标题、待办/计划更新、摘要
  │
[4] 到限/超时：写 checkpoint + done{needs_continue:true}；用户“继续”恢复同一 run
```

- 确定性意图兜底保留（现有 `detect_action`/`detect_read_tools`）：即使模型不支持原生 tools 或用本地小模型，系统状态查询/受控动作仍可用；原生 `tools` 循环失败自动降级。
- 写动作永不直接执行；权限只保留 `readonly`（拒绝写动作）与 `standard`（写动作必须持久审批 + 用户确认），默认 `standard`。
- 取消：前端 abort/关闭或“取消”词 → run 标 `interrupted`；已执行动作不回滚（在摘要写明）。

### 3.6 上下文与用量

- **装配顺序**：
  1. 稳定系统提示 + 工具定义（固定前缀，保缓存）
  2. 模式提示（日常/治理/只读/巡检）
  3. 会话摘要（`summary`，无则空）
  4. 最近消息窗口（按 token 预算裁剪，保留本轮 user）
  5. 相关长期记忆（`memory_bridge.build_context`，≤3 条/≤1200 字）
  6. 实时系统快照（复用 `chat_tools.build_system_context`，≤2400 字）
  7. 当前问题 + 必要工具结果
- **预算**：默认 32k tokens（`SIQQIS_CHAT_CONTEXT_BUDGET_TOKENS` 可覆盖；模型配置可扩展 `context_window`）；估算规则：中英混合字符/token 近似 + 工具结果/思考/消息分项。
- **自动压缩**：超过预算 70% 时，将较早消息（保留最近 8 轮）摘要为 `session.summary` + `chat_checkpoints`；本版摘要仅本地抽取（`source=local_extract`，不冒充模型生成），不编造；完整消息仍保留，UI 可翻页加载更早。
- **手动压缩**：顶栏会话菜单「整理上下文」/ 对话命令「整理上下文」触发；返回压缩前后 token、保留轮数、检查点 id。
- **用量**：每轮记录 `input/output/cache_tokens`（供应商返回优先，解析 prompt_cache_hit_tokens/cached_tokens；否则估算并标 `estimated:true`）、耗时、工具次数、审批次数；会话详情与会话列表 `usage` 全局汇总可查；不记 API Key/原文外泄。
- **稳定前缀**：压缩不重写 system/tool 定义；只在摘要区更新，尽量保 provider KV cache。

### 3.7 会话生命周期与“全生命周期治理”

- 状态机：`新对话(前端草稿)` → `active` → [`compact` 检查点] → [`closed` 收口] → `archived` ⇄ `active` → `deleted`（软删，`deleted_at`）→ 彻底删除（显式确认、二次输入/按钮）。
- 生命周期动作：
  - 新建（首次发送落库；空会话不占列表）
  - 自动标题（首条用户消息截前 20 字；用户可改名，`title_source=user` 后不再自动覆盖）
  - 重命名 / 置顶 / 搜索 / 分页加载
  - 归档 / 恢复
  - 删除（软删）/ 彻底删除（`purge=true`，二次确认）
  - 压缩（自动/手动，检查点）
  - 收口（生成结构化摘要：目标/决策/已做动作/未决/待办/产物）
  - 交接摘要（`handoff`：复制/导出 Markdown/JSON，供新会话或人看）
  - 记忆候选（从收口摘要提取候选，**默认只展示，用户勾选确认后写 `memories.db`**）
- 每个会话概览：标题、模式、权限、消息数、最近活动、摘要、待办完成度、上下文占用、token/缓存用量、审批数、活动轨迹与近期事件。
- 审计：run/steps/approvals 全量留存；收口/删除/权限变更写会话事件；`actions.jsonl` 留系统动作审计。

### 3.8 模式与权限

| 模式（会话级） | 系统提示侧重 | 工具范围 |
|---|---|---|
| 日常助手（默认） | 简洁问答 + 当前状态/待办 | 全部只读 + 受控写 |
| 治理专员 | 治理评分/异常/防壁/演化/巡检建议 | 只读 + 受控写；默认给出治理步骤 |
| 只读顾问 | 只回答不改状态 | 只读工具；不提供写动作 |
| 巡检分析 | 多步巡检/汇总/收口 | 只读工具 + 明确确认的治理动作 |

| 权限（会话级，默认 standard） | 行为 |
|---|---|
| `readonly` | 仅只读工具；写动作直接拒绝并说明 |
| `standard` | 读工具直接执行；写动作必须持久化审批 + 用户确认 |

切换模式/权限需在会话头显式操作并写会话事件/审计；不静默提升。

### 3.9 Core API 与桌宠代理

核心接口（实测 38 → 47；工作台 9 条路径含 stop）：

| 方法/路径 | 作用 |
|---|---|
| `GET /api/siqqis/chat/sessions` | 列表（`status=active|archived`、`q`、`limit`、`offset`、排序）+ 全局 `usage`（含 `cache_tokens`） |
| `POST /api/siqqis/chat/sessions` | 创建会话（可选 title/mode/permission） |
| `GET /api/siqqis/chat/sessions/{session_id}` | 会话详情（摘要/待办/用量/事件/待确认审批/最近 run/检查点） |
| `PATCH /api/siqqis/chat/sessions/{session_id}` | 改名/置顶/归档/恢复/模式/权限 |
| `DELETE /api/siqqis/chat/sessions/{session_id}` | 软删；`?purge=true` 彻底删除（需二次确认参数/UI） |
| `GET /api/siqqis/chat/sessions/{session_id}/messages` | 分页消息（`before_id` / `limit`，返回 `has_more`、`total`） |
| `GET /api/siqqis/chat/sessions/{session_id}/runs` | 运行/步骤/审批/用量（只读活动记录） |
| `GET/PATCH /api/siqqis/chat/sessions/{session_id}/todos` | 读取/更新待办（`PATCH` 仅状态/文本） |
| `POST /api/siqqis/chat/sessions/{session_id}/compact` | 手动整理上下文（摘要+检查点） |
| `POST /api/siqqis/chat/sessions/{session_id}/close` | 收口（`handoff=true` 同时生成交接摘要；`archive=true` 可选归档；返回记忆候选） |
| `POST /api/siqqis/chat/sessions/{session_id}/stop` | 停止当前 running run（置 `interrupted` + 检查点 reason=user_stop + assistant 提示） |
| `POST /api/siqqis/chat/approvals/{approval_id}/decide` | 持久审批决定（`approve|reject`）；与 stream 确认/取消共用 `chat_approval_service` 单源执行/步骤/审计/回复 |

- 兼容旧端点：`POST /api/siqqis/chat/stream`（可带/不带 session_id；无 id 时首次发送创建并 `meta.session_id` 返回）、`GET /api/siqqis/chat/history`（有 id 返回新库消息，无 id 返回会话摘要列表/旧行为兼容）、`/api/llm/ask`、`/api/llm/think-stream`。
- 桌宠代理新增 `/api/pet/chat/sessions*`（GET 只读透传；POST/PATCH/DELETE 必过同源+JSON+`x-pet-token` 写闸门）；会话 id 校验 `^[A-Za-z0-9_.:-]{1,80}$`；消息 ≤4000 字、history 兼容上限不变。
- 路由契约同步清单：`CORE_EXACT_PATHS`、`tests/test_core_profile.py`、`test_llm_router.py`、`test_core_memory.py`、`test_product_kg.py`、`engine/scripts/governance/product_invariants_probe.py`（routes_subset）、`scripts/siqqis_release_preflight.py`（如涉及 route_surface）、`docs/design/CORE_RUNTIME.md`、`EMBODIMENT_CHAT_CONTRACT.md`、README/INDEX。

### 3.10 工作台 UI

- 小窗默认保留现有对话卡片；点击「展开工作台」进入三栏：
  - **左栏会话**：`新对话` 按钮、搜索框（标题/摘要/正文/思考/工具记录全文）、筛选（活跃/已归档）、会话项（标题、时间、消息数、置顶/归档标记）；每行 `⋯` 菜单向下展开操作卡片：重命名/置顶/归档恢复/删除（软删两段确认）/彻底删除（两段确认）；底部显示全局用量；顶栏 `☰` 独立折叠/展开（状态记 localStorage）。
  - **顶栏**：会话标题（可点改）、工作台展开后模式选择/权限档（只读/标准）/模型芯片/上下文占用/左右栏折叠（`☰`/`☷`）、工作台开关、模型设置、关闭；窄窗仅保留标题/状态/会话标题 + 工作台/模型设置/关闭。
  - **中栏**：消息流（Markdown）、加载更早（`before_id` 分页合并）、思考折叠（含耗时）、动作/结果行、审批卡片（确认执行/取消/改方案 + 风险/有效至）、继续条、上下文整理事件条、错误气泡、输入区（发送/停止；停止调用 `/stop` 并中止流）。
  - **右抽屉**（四 tab，工作台内默认显示，可由 `☷` 独立折叠）：`计划待办`（待办勾选/状态）、`会话概览`（摘要、消息数、上下文/用量/缓存、模式/权限、近期事件）、`活动记录`（run/steps/审批只读）、`交接`（摘要预览/复制/导出 Markdown/JSON + 记忆候选确认保存到记忆库）；收口/交接自动展开右栏。
- 空态/缺源/未配置模型/关闭态沿用现有诚实规则与中文文案；不出现 `recon/exec/run/FSM` 等内部术语（可显示「思考中/执行步骤/等待确认/已整理」）。
- 页面窄时左栏/右抽屉改浮层；不影响桌宠其他面板与左栏排序。

---

## 4. 兼容、迁移与回滚

- **旧接口**：保留现有 `/api/siqqis/chat/stream` 请求/SSE 字段；旧前端不发新字段也能工作；`session_id` 为空按旧行为创建会话并在 `meta` 返回。
- **旧历史**：`GET /api/siqqis/chat/history` 改为读 `chat.db`；无记录返回 `messages: []` + `empty_reason` 诚实；不伪造历史。
- **旧 localStorage**：`king_current_session_id` 仍可读；加载不到会话时清空为草稿新对话，不报错。旧会话恢复为空不影响使用。
- **旧审批**：`chat_tools` 进程内待确认台账已移除；审批唯一入口 `chat_approval_service`（SQLite `chat_approvals` 单源）；stream 与 HTTP 决定同构执行/步骤/审计/回复。
- **旧工具**：既有工具名与语义不变；会话 3 读 + 6 写工具拆至 `chat_session_tools.py` 并注册（17 读/18 写，共 35 个工具）；`capabilities_status` 输出更新。
- **迁移安全**：`chat.db` 自动建表/版本迁移；异常不破坏其他库；`engine/data` 升级保留；无 DSH/外部数据导入。
- **回滚**：W1–W3 各波保持旧 `/api/llm/*` 入口可退；如新会话库异常可停用新路由回退到旧 `llm_router`（旧代码保留在 git 历史，不物理删除）；`actions.jsonl` 不受影响。
- **路由/契约同步**：每波改路由必须同步测试与 `product_invariants_probe`；未同步不得提交。

---

## 5. 实施波次

| 波次 | 目标 | 主要文件/产物 | 验收 |
|---|---|---|---|
| **W0 契约冻结** | 冻结会话/ReAct/审批/上下文/路由/权限/迁移 | 新增 `docs/ui/EMBODIMENT_CHAT_SESSION_CONTRACT.md`；更新 `EMBODIMENT_CHAT_CONTRACT.md`、本方案状态；路由清单与测试计划 | 文档评审通过；旧接口兼容清单明确；无代码改动 |
| **W1 会话库 + 多会话工作台** | 会话真实落盘 + 完整 CRUD + 左栏/顶栏 | `chat_session_store.py`、`chat_session_router.py`、`chat_body.py` 历史/流式落盘、`main.js` 代理、`chat_client.js`/`index.html`/`chat.css`、`embodiment_bridge.js` | `test_chat_session_store.py`（建表/CRUD/分页/搜索/软删/并发/迁移）；Electron 多会话新建/切换/改名/置顶/归档/删除/搜索/刷新持久；旧 history 不报错；路由契约 38→47 同步 |
| **W2 ReAct 引擎 + 持久审批 + 上下文初版** | 统一引擎、步骤可视、断点续跑 | `chat_react.py`、`chat_context.py`、`chat_tools.py` 审批/工具元数据、`llm_router.py` 委托、前端步骤链/审批卡/继续/停止/上下文芯片 | `test_chat_react.py`（reasoning/tool loop/8 轮/6 工具上限/审批暂停恢复/重启后确认/继续/取消/超时/会话锁/确定性兜底）；DS4.1 实机多步工具链；现有 `test:chat` 21 项回归 + 新增用例 |
| **W3 生命周期治理** | 待办、压缩检查点、收口/交接、记忆候选确认、交接导出、会话治理工具、右抽屉/活动记录/全局用量 | `chat_session_store.py` 扩展、`chat_context.py` 摘要/压缩、`chat_tools.py` 会话工具、`chat_session_router.py` compact/close/todos、前端右抽屉/菜单/摘要/待办/导出 | 自动/手动压缩前后完整历史可回放；检查点/摘要正确；待办/审批与 run 关联；收口/记忆候选确认/导出/审计一致；缺源诚实；Python 单测新增通过 |
| **W4 回归与发布** | 全量门禁、实机、文档、打包 | 更新 README/INDEX/CORE_RUNTIME/CAPABILITY_MATRIX/`PET_INTERACTION_AUDIT`、`CORE_RUNTIME` 路由数、`product_invariants_probe`/preflight/acceptance 文案、打包 | `test:core`、`npm test`、`verify`、`verify:core`、`test:chat`、`test:panels`、`test:ui`、`test:home-guard`、release_check 7/7、实机长跑+重启持久、重建 0.6.1 无资产包与证据 |

### W1 新增文件与测试清单（细化）

- 新增：
  - `engine/siqqis_core/src/siqqis_core/services/siqqis/chat_session_store.py`
  - `engine/siqqis_core/src/siqqis_core/services/siqqis/chat_session_router.py`
  - `tests/test_chat_session_store.py`
  - `docs/ui/EMBODIMENT_CHAT_SESSION_CONTRACT.md`
  - `test/chat_sessions_embodiment.check.mjs`（或扩展 `chat_embodiment.check.mjs`）
- 修改：
  - `chat_body.py`、`chat_projection.py`、`chat_tools.py`、`llm_router.py`、`api/siqqis_core_router.py`
  - `apps/pet/main.js`、`embodiment_bridge.js`、`public/chat_client.js`、`public/index.html`、`public/chat.css`
  - `tests/test_core_profile.py`、`test_llm_router.py`、`test_core_memory.py`、`test_product_kg.py`
  - `engine/scripts/governance/product_invariants_probe.py`、`scripts/siqqis_release_preflight.py`（按需）
  - `docs/design/CORE_RUNTIME.md`、`docs/ui/EMBODIMENT_CHAT_CONTRACT.md`、`docs/INDEX.md`、`README.md`（W4）
- 保留不动：`siqqis_core.db` 表结构、`memories.db` schema、`knowledge_graph.json` 格式、`firewall` 配置/令牌、`actions.jsonl` 路径与语义、`kv`/outbox/etc 既有路由。

---

## 6. 验收门与实机矩阵

| 类别 | 命令/用例 | 覆盖 |
|---|---|---|
| Python 单测 | `python -m unittest discover -s tests -q` | 现有 103 + 会话库/ReAct/上下文/审批/待办/路由契约新增项 |
| Node 单测 | `npm test` | 桥契约新增会话函数；现有 82 项回归 |
| 静态/引擎 | `npm run verify`、`npm run verify:core`、`python scripts/verify_engine.py`、`python scan_purity.py --include-engine` | 路由顺序、DOM/接线、引擎导入闭包、品牌/秘密 |
| Electron 真机 | `npm run test:chat`（21 现有 + 新会话/ReAct/审批/上下文）、`npm run test:panels`、`npm run test:ui`、`npm run test:home-guard`、`npm run test:growth` | 旧功能不回归 + 新工作台交互 |
| 发布 | `PYTHONIOENCODING=utf-8 npm run release:check`（7/7）、`npm run package -- --no-assets` | 提交后 worktree clean/payload/纯度/审计；新文件入包 |
| 实机核心（DS4.1） | 经桌宠 `/api/pet/chat/stream` 与 `/api/pet/chat/sessions*` | 新会话创建→多步「系统+治理+待办」问答→思考/工具链可见→部署防壁进入持久审批→取消/确认→切换/重开→压缩→收口；重启 core/桌宠后会话/审批/步骤仍在 |
| 故障/诚实 | 模型未配置/不可达；SQLite 锁冲突；会话 ID 非法；审批过期；压缩失败；缺摘要 | 明确中文错误/状态恢复，不假绿、不重复执行动作 |

---

## 7. 边界、默认值、风险

### 7.1 非目标（本方案不做）

- DSH 兼容/导入/插件、Cordis、子代理/工作流/技能市场。
- 代码文件编辑、终端/Shell、任意网络请求工具。
- 多租户/云同步/多端实时协同。
- 自动持久记忆写入（只做候选+确认写入）。
- 大而全的通用 IDE；只做硅炁自我管理所需的轻量工作台。

### 7.2 默认值（可配置）

| 项 | 默认 |
|---|---|
| 会话库 | `engine/data/chat/chat.db`（SQLite WAL） |
| ReAct 上限 | 8 轮 / 每轮 6 工具调用 / 单轮总超时 120s |
| 上下文 | 预算 32k；≥70% 自动压缩；保留最近 8 轮；手动压缩可覆盖 |
| 审批 | TTL 30 分钟；持久化；过期需重新确认 |
| 权限/模式 | 权限 `standard`；模式 `assistant` |
| 删除 | 默认软删；彻底删除需显式确认 |
| 标题 | 首条用户消息前 20 字自动生成；用户改名后锁定 |
| 推理展示 | DS4.1 `reasoning_content` 仅会话内折叠显示，不写公开投影/不落外部 |

### 7.3 风险与对策

| 风险 | 对策 |
|---|---|
| 路由数变化打破契约/探针 | W0 统一清单；改 `CORE_EXACT_PATHS` + 4 份测试 + invariants/preflight + 文档同批提交 |
| SQLite 并发/锁/迁移损坏 | WAL + busy_timeout + 单写者 + 事务 + 备份/迁移版本；会话锁 |
| DS4.1 reasoning/tool 字段差异 | 适配层兼容 `reasoning_content/reasoning`；缺则省略不编造；原生 tools 失败降级确定性/普通对话 |
| 流式中断/关闭/重启留下僵尸 run | 启动恢复把 `running` 标 `interrupted`；`checkpoint_json` 支持继续；前端停止/关闭发取消 |
| 压缩丢关键信息 | 完整消息永久保留 SQLite；摘要仅附加；检查点可回看；失败回落本地抽取并如实标注 |
| 审批绕过风险 | 写动作唯一入口 `chat_approvals`（`chat_approval_service`）；旧内存台账已移除；所有动作写 `actions.jsonl`；权限仅 `readonly/standard` |
| 旧 `chat_store` 残留 | 新库为唯一真源；旧 `king_console.chat_store` 不再在 core 主链调用；保留回滚开关 |
| 范围膨胀 | 严格按 W1→W4；每波独立验收；不在本方案加 DSH 兼容/子代理/文件工具 |
| 文件体量 | 会话工具拆 `chat_session_tools.py`、审批拆 `chat_approval_service.py`、前端会话展示/交接工具拆 `chat_sessions.js`；遵守现有代码卫生与测试约束 |

---

## 8. 下一步（已完成）

本方案已按 **W0 → W4 + 审计 P0/P1/P2 整改** 执行完毕；状态与证据见 §9 与审计报告 [REACT_WORKBENCH_FULL_AUDIT_2026-12-28.md](../audit/REACT_WORKBENCH_FULL_AUDIT_2026-12-28.md) §7。后续演进（若需要）单开波次，不把新承诺回填为“已完成”。

---

## 9. 实施记录（2026-12-28，含审计整改 · 窗口闭环见 [窗口变更记录](../handoff/2026-12-28-chat-workbench-window.md)）

- **会话与工作台**：`chat_session_store.py`（SQLite WAL + schema v2 迁移：移除 goal/plan 死字段、新增 `chat_session_events`、usage `cache_tokens`/`global_usage`）；`chat_session_router.py`（工作台 9 条路径 + 全局 usage/事件/停止/审批单源）；`chat_body.py` 切新库并兼容旧接口；`main.js` `/api/pet/chat/sessions*` 写闸门代理（含 stop/purge）；`embodiment_bridge.js` 会话桥函数（含 stop）。
- **ReAct 与安全**：`chat_react.py` 实现 8 轮/6 工具、reasoning/usage（含 cache_tokens）、持久审批（经 `chat_approval_service` 单源）、单轮总超时（`SIQQIS_CHAT_TURN_TIMEOUT_S`，默认 120s → `waiting_continue`+检查点）、客户端取消（`CancelledError/GeneratorExit` → `interrupted`）、会话锁/恢复、readonly 拒写。
- **审批单源**：新增 `chat_approval_service.py`；`chat_tools.py` 移除内存 pending 台账；`chat_session_router.decide_approval` 与 stream 确认/取消共用同一执行/步骤/审计/回复逻辑；`session_status` 等会话工具拆至 `chat_session_tools.py`；工具总数 17 读 + 18 写 = 35（新增 `session_search`/`session_handoff`）。
- **上下文与摘要**：`chat_context.py` 自动/手动压缩 + 检查点 + 收口/记忆候选 + 会话事件集中记录；本版摘要明确为本地抽取（`local_extract`），不冒充模型生成；完整历史保留，UI 分页加载更早。
- **工作台 UI**：`index.html`/`chat.css`/`chat_client.js` + 拆出 `chat_sessions.js`（会话展示/交接工具）；新增停止、消息分页、顶栏模式/权限选择器、审批取消/风险/有效至、交接摘要复制/导出 MD/JSON、记忆候选确认保存、彻底删除（二次确认 purge）、全局用量/近期事件；**左右两栏可独立折叠**（顶栏 `☰`/`☷`，localStorage 持久）；**会话行操作收进 `⋯` 下拉操作卡片**（重命名/置顶/归档恢复/软删/彻底删除）；移除无消费者的 `_expanded` 富视图分支与旧 history 回退。
- **能力登记与口径**：`organ_manifest.json` 新增 `chat.workbench`、更新 `chat.m1` 与 `core_routes`（47 条双向校验），`ORGAN_MASTER_TREE`/`CAPABILITY_MATRIX`/`CORE_RUNTIME`/`SINGLE_RELEASE_PACKAGE`/`EMBODIMENT_CHAT_CONTRACT`/`EMBODIMENT_CHAT_SESSION_CONTRACT`/`EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT` 同步；`starmap_query.py` 在单包回退 `organ_manifest` 生成产品图；`audit_release.py` 改为审 core manifest 双向 + 桌宠工作台面。
- **测试**：Python 全量单测 129 OK（含超时/取消/停止/缓存用量/全局用量/事件/审批单取消/工具搜索交接/全文会话检索/星图/manifest 双向）；Node 82 pass；Electron `test:chat` 39 PASS（新增停止/取消审批/分页/导出/记忆候选/模式权限/彻底删除/左右栏折叠/`⋯`菜单）；其余门禁与实机/打包证据见验收记录。

---

## 10. DSH 0.4.0 参考观察（2026-12-28）

参考官方 Release `dsh-v0.4.0-rc.1`（2026-12-26，候选版；仍为开发者预览）：
- **新增**：会话全文搜索（侧边栏可搜标题、正文、思考、工具调用，模型搜索工具共用索引）；辅助模型按任务配置（标题/翻译/时间线/自动审查）；工作区多本地目录。
- **体验**：长会话加载/滚动/输入/切换流畅度；停止后排队消息可用输入框主按钮恢复；后台任务列表改进；文本引用保留 Markdown；CUA 暂停状态与键鼠改进；插件管理双栏固定搜索；MCP 导入源扩展；输入框统计展示生成速度/轮数/步数。
- **修复/其他**：Windows 并发创建 Session 列表偶发失败、切换会话右侧栏重排、流式时菜单/上下文面板漂移等；调整上下文压缩为更晚触发、生成摘要并保留工具结果/检查点替换已应答历史；Cordis/Agent/Session/Persistence/PTC/Forge 等接口迁移（破坏性，自定义插件事先按升级指南）；移除 workflow/Ralph 工具。
- **本产品采纳**：左右栏可折叠与每行 `⋯` 操作菜单（成熟工作台交互）；会话搜索从标题/正文扩到思考与工具步骤（SQLite LIKE 落地，不引新包/独立索引服务）。
- **本产品不照搬**：多目录工作区、插件/Cordis/子代理体系、破坏性运行时接口迁移、检查点替换全部历史（我们保留完整历史+摘要+检查点）；辅助模型分任务配置、停止后排队消息恢复留待真实产品需求再评估。
