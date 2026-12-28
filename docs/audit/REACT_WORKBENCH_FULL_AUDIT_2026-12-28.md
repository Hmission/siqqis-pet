# 硅炁轻量 ReAct 工作台 · 全链路复查与方案报告

> 审计基线：`F:\SiqqisPet` @ `9e0f2c5` / v0.6.1 · 日期：2026-12-28 · 审计方式：只读排查（整改前基线；整改结果见 §7）
> 关联：[REACT_SELF_MANAGEMENT_PLAN.md](../design/REACT_SELF_MANAGEMENT_PLAN.md) · [EMBODIMENT_CHAT_SESSION_CONTRACT.md](../ui/EMBODIMENT_CHAT_SESSION_CONTRACT.md) · [EMBODIMENT_CHAT_CONTRACT.md](../ui/EMBODIMENT_CHAT_CONTRACT.md) · [CORE_RUNTIME.md](../design/CORE_RUNTIME.md)

## 0. 结论先行（整改前基线）

**主干能力已落地、门禁与实机主路径全绿；但“W0–W4 全部规划项均已落地”不成立。**

> **整改后状态（2026-12-28）**：§4 的 P0/P1/P2 已全量落地，见 §7；后续以 §7 与契约/测试实测为准。

- **已闭环（可宣称）**：会话 SQLite 持久化、8 条会话/审批路由、多会话工作台（新建/切换/重命名/置顶/归档恢复/搜索/两次确认删除/新对话）、ReAct 推理/工具循环（8 轮/6 工具/确定性兜底）、reasoning/usage 捕获、持久审批跨 core 重启、手动/自动上下文压缩与检查点、收口/交接摘要 API、右抽屉（待办/概览/活动记录）、消息/历史/runs 链路、旧接口兼容与写闸门。
- **部分闭环/未闭环**：停止与总超时、`autonomous` 权限、模式/权限 UI 与审计、目标/计划、UI 分页加载、记忆候选确认写入、交接导出、审批卡完整交互、全局用量汇总、会话事件协议、星图器官登记与路由清单、模型摘要生成。
- **结构性问题**：审批存在“DB + 内存”双台账与两处执行逻辑；`goal_json/plan_json` 为死字段；`chat_tools.py`/`chat_session_store.py`/`chat_client.js` 体量偏大；`starmap_query.py` 在单包缺少数据不可运行，`audit_release.py` 仍审旧 `ui/body.js/chat.js` 而非桌宠工作台。
- **优先级建议**：先修 4 个 P0（停止/超时、审批单源、权限落地、模式/权限 UI+审计与能力登记），再做 P1 契约补齐与文档纠偏，最后做 P2 减臃肿/旧兜底清理。在此之前不建议把方案文档标成“W0–W4 全部完成”。

---

## 1. 审计方法（6D × 星图/KG × 门禁/实机）

| 维度 | 使用能力 | 本次实测结果 |
|---|---|---|
| 星图 / 能力地图 | `docs/design/organ_manifest.json`、`ORGAN_MASTER_TREE.md`、`CAPABILITY_MATRIX.md`、`starmap_query.py` | `starmap_query.py summary/health` 抛 `data/starmap/nodes.jsonl not found`，单包星图不可运行；`organ_manifest.json` 的 `chat.m1` 仅登记旧 3 条路由、`api_routes` 中会话/审批路由数 = 0；`audit_release.py` 仍读旧 `ui/body.js`/`ui/chat.js`（返回 manifest 缺 17 条历史 full 面路由） |
| 洋葱知识图谱 | `engine/scripts/search/kg_preflight.py`、`kg_query.py --node/--impact` | `kg_preflight "轻量ReAct工作台 链路复查"` → `kg_sufficient`，confidence 0.95，graph 418 nodes/1044 edges（`built_at=2026-12-27T18:53:54Z`，含新模块/新测试/新文档）；`kg_query --node` 可定位 `chat_session_store.py`/`chat_session_router.py`/`chat_client.js` |
| 门禁/测试 | `test:core` / `npm test` / `test:chat` / `test:panels` / `test:ui` / `test:home-guard` / `verify:core` / `release:check` / preflight / acceptance | 基线：118 Python OK、82 Node、chat 29 PASS、panels 16 PASS、ui/home-guard PASS、release 7/7、preflight 7/7、acceptance 8/8；`verify` PASS |
| 实机 | 桌宠 2456 + core 8899（真实模型） | 建会话→系统/治理/待办多步工具链→消息/历史/runs→compact→close→改名/置顶/归档/purge；持久审批跨 core 重启后取消成功；测试会话已 purge |
| 6D 六维 | 链 / 簇 / 面 / 锚 / 态 / 策 | 见 §2，定位到具体文件与行号 |

---

## 2. 6D 全链路诊断

### 2.1 链（Chain：请求 → 会话 → ReAct → 工具 → 审批 → 审计 → UI）

已通主链：`chat_client.js` → `/api/pet/chat/stream` / `/api/pet/chat/sessions*`（写闸门）→ `chat_body.py` / `chat_session_router.py` → `chat_react.py` → `chat_context.py` → `chat_tools.py` → `llm_router.py` → `chat.db` / `actions.jsonl`；实机与 29 项真机门通过。

断点：
1. **停止/取消/总超时未闭环**：`chat_react.py:26` 定义 `TOTAL_TIMEOUT_S` 但全文件仅此一处引用（未执行总超时）；没有 `CancelledError`/`finally` 将 run 标 `interrupted`；`chat_client.js` 无停止按钮（仅发送按钮与内部 watchdog），客户端 abort/关闭连接后 run 可停在 `running`，后续同会话发送变 `session_busy` 直到 core 重启/恢复调用。与计划 §3.5“取消→interrupted”、§7.3“前端停止/关闭发取消”、契约 §4“单轮总超时 120s、到限/超时写检查点”不符。
2. **审批双轨**：`chat_react.py:399,551` 仍调用 `tools.stage_pending` 同步内存台账，`:239,282,332` 调 `tools.pop_pending`；计划 §7.3 明确“旧内存台账移除”。DB `chat_approvals` 与 `chat_tools` 内存 `_PENDING` 可能漂移。
3. **两套审批执行逻辑**：`chat_react._execute_pending_approval` 与 `chat_session_router.decide_approval`（`chat_session_router.py:245`）各写一套执行/落库/回复逻辑，步骤记录与状态更新不一致（后者仅写 `tool_call` 步骤、未走 engine 同构路径），属补丁式分叉。
4. **模式/权限链路只通后端**：`chat_react.MODE_PROMPTS` 与 `chat_session_store` 支持 mode/permission，但 UI 无选择器，PATCH 也不写会话事件/审计，实际默认只能跑 `assistant` + `standard`（或外部直接调 API）。
5. **`autonomous` 假能力**：`chat_react.py` 全文无 `autonomous` 逻辑；所有写动作仍一律 `create_approval` 等确认。契约 §2/计划 §3.8 宣称“自动批准但逐条记录”，当前为**文档承诺、代码未实现**。
6. **记忆候选未闭环**：`chat_context.closeout_session` 返回 `memory_candidates`，UI `closeCurrent` 仅显示“会话已收口”，`chat_client.js` 无 `memory_candidates` 消费，也无确认写入 `memories.db` 的入口；计划 §3.7/契约 §2 宣称“默认展示、勾选确认后写入”未落地。
7. **交接导出未闭环**：`handoffCurrent`（`chat_client.js:902`）只追加一条系统提示文本，无复制/导出 Markdown/JSON；计划 §3.7/契约 §5 宣称导出未落地。
8. **分页加载未闭环**：后端 `GET .../messages` 支持 `before_id/has_more`，但 `chat_client.js:730` 固定 `?limit=100`，无“加载更早”入口；计划 §3.7“分页加载”与契约 §5 宣称未落地。

### 2.2 簇（Cluster：模块边界/职责与体量）

- 新增链路清晰：`chat_session_store`（存储）→ `chat_context`（上下文/摘要）→ `chat_react`（编排）→ `chat_session_router`（API）→ `chat_tools`（既有工具集扩展）→ 桌宠 UI/代理；依赖方向无环，KG 检查可定位。
- 体量与边界风险：`chat_tools.py` **1639 行**、`chat_session_store.py` **1066 行**、`chat_client.js` **1445 行**、`index.html` 9842 行；`session_*` 工具/审批/生命周期都堆进 `chat_tools.py`，后续容易变成“补丁仓库”。
- 重复实现：审批执行两处（见 2.1-3）；`chat_react` 兼容旧内存 pending（见 2.1-2）；`chat_session_router.patch_session` 允许写 `goal/plan` 但无消费者，`chat_session_store.goal_json/plan_json`（`:124-125,248-249`）为死字段。
- 旧路径：`chat_client.loadSessionMessages` 保留旧 `/api/pet/chat/history` 回退；`chat_body` 保留旧 `/api/chat/{history,poll,append}` 非 core 路由；`_expanded=false` 的 rich 分支、`_strip_public_question_for_history` 兼容壳仍在。部分为兼容必需，部分应定“保留一个版本后删除”，否则产品臃肿。

### 2.3 面（Surface：API / UI / 入口）

- 后端 8 条路由 + 桌面代理 + 桥函数齐全；core 路由 46 与测试/preflight spot 检查已对齐。
- **未登记到能力地图/星图**：`docs/design/organ_manifest.json` 的 `chat.m1.routes` 只有旧 3 条；`api_routes` 无 `/api/siqqis/chat/sessions*`、`/api/siqqis/chat/approvals/*`（session/approval route count = 0）；`ORGAN_MASTER_TREE.md`/`CAPABILITY_MATRIX.md` 未描述工作台/ReAct/会话库；`audit_release.py` 的 `manifest_missing_in_engine` 17 条为旧 full 面遗留，无法证明工作台已入册。
- 路由/口径文档漂移：`organ_manifest.json` 与 `ORGAN_MASTER_TREE.md:178` 仍写“46 路由（/healthz + 35 数据 + 2 LLM）”，实际应是 **43 数据 + 2 LLM + /healthz**（`CORE_RUNTIME.md` 已写 43，但计划文档 `REACT_SELF_MANAGEMENT_PLAN.md:56` 仍是 35 数据旧拆分）；`EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT.md` 仍残留“核心路由 38 条”。
- UI 缺口（除上述分页/导出/记忆候选/停止）：顶栏无模式/权限选择器（契约 §5 写明“顶栏：模式/权限选择”）；审批卡无“取消”按钮（只有确认执行/改方案，取消需手输文本），也不展示 `risk/expires_at/approval_id`；删除只做软删，无“彻底删除”UI 入口（API `purge=true` 已有）；右抽屉“计划与待办”只有待办，没有目标/计划。
- `starmap_query.py` 在单包运行即失败（缺 `data/starmap/nodes.jsonl`）；真正的产品图谱查询由 `kg_query.py`/`knowledge_graph.json` 承担，但星图 CLI/数据未闭环。

### 2.4 锚（Anchor / SSOT：文档、计划、契约、状态）

- **状态过度宣称**：`REACT_SELF_MANAGEMENT_PLAN.md` 顶部写“已实施（W0–W4）”，§9 写“已实现”；但 W3 的目标/计划、记忆候选确认、导出、模型摘要、全局用量等未闭环，W2 的停止/超时/权限未闭环。应改为“W1/W2 主体闭环，W3 部分”，或在完成 P0/P1 后再封版。
- **计划与契约互相打架**：
  - 摘要：计划 §3.6 写“模型生成（失败本地抽取）”；实现 `chat_context.summarize_messages` 只做本地抽取，契约也写 `local_extract`；
  - 会话工具：计划 §3.2 列出 `session_search`/`session_handoff`，契约与 `chat_tools` 均无；`session_plan` 实际写 todos 而非 plan；
  - 审批：计划 §7.3 写“旧内存台账移除”，实现仍保留；
  - 权限：计划/契约写 `autonomous` 自动批准，实现无逻辑；
  - 路由拆分：计划 `:56` 仍 35 数据。
- **文档与运行数据**：live `engine/data/chat/chat.db` 已由测试会话 purge 回 0 sessions，但 `chat_session_store` 保留 `goal_json/plan_json` 死字段；历史 `docs/ui/EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT.md` 仍写 38 路由（历史契约未跟着标注基线变化）。

### 2.5 态（State / Runtime / 测试）

- 已闭环状态：会话锁（running 唯一）、审批过期、软删/purge、启动恢复（`recover_interrupted_runs` 仅在首次进入 engine 时触发）、usage 估算/供应商返回累计、检查点、自动压缩阈值、收口 `closed_at`、旧库兼容。
- 状态缺口：
  - 超时/取消状态缺失（见 2.1-1）；`chat_runs` 可能长期 `running`。
  - `goal/plan` 无写入路径；`chat_session_router.patch_session` 可改但无审计。
  - 全局用量汇总无独立 API/UI（仅会话详情聚合）；`input/output/cache` 中 cache tokens 未采集；`usage.json` 估算标记混在会话里无独立观测面。
  - 审批卡/决定接口与 engine 路径状态不一致（`update_run` 的 `phase`、`approval_count`、step 类型不统一）。
- 测试缺口：现有 118 Python/82 Node/29 Electron 门禁主要覆盖 happy path；**未覆盖**：停止/取消/总超时、autonomous（因为未实现）、模式/权限切换与审计、目标/计划、UI 分页/导出/记忆候选确认/彻底删除、星图/manifest 校验、审批双路径等价性。测试绿不等于这些规划项已实现。

### 2.6 策（Strategy：下一步收敛顺序）

1. **先修 P0（产品可诚实宣称闭环的前提）**：停止/超时/取消状态机、审批单源、权限与模式 UI+审计、能力地图/星图登记与文档口径。
2. **再补 P1（让 W3 与契约对齐）**：目标/计划决策（实现或删列删文档）、分页加载、记忆候选确认、交接导出、审批卡完整交互、会话事件/SSE 对齐、本地/模型摘要决策、彻底删除 UI、`session_search/session_handoff` 增删决策。
3. **最后做 P2（锋利化）**：拆出 `chat_session_tools.py`/`chat_approval_service.py`、瘦身 `chat_client`/`chat_tools`、清理旧内存 pending 与历史兼容壳、星图数据/工具二选一、把 `audit_release.py` 指向桌宠工作台或明确其仅审旧 full UI。
4. 每项完成后更新计划状态与证据；**不要先改状态为“全部完成”再补洞**。

---

## 3. 规划落地判定总表

| 能力 | 判定 | 证据 |
|---|---|---|
| SQLite 会话库 + 8 条会话/审批路由（38→46） | **已闭环** | `chat_session_store.py`/`chat_session_router.py`；`test_chat_session_store` 6 项；core profile/46 路由测试；preflight route_surface 46 |
| 会话持久化 + 旧 history 兼容 + 消息分页 API | **已闭环（API）** | live 多轮记录/legacy history 4 条；`/messages` `has_more` |
| 多会话工作台左栏（新建/切换/重命名/置顶/归档恢复/两次删除/搜索） | **已闭环** | `test:chat` 29 PASS + live |
| ReAct 循环（8 轮/6 工具/reasoning/usage/确定性兜底） | **已闭环（主路径）** | `chat_react.py`；`test_chat_react`；live 工具链 |
| 持久审批 + 跨重启确认/取消 | **已闭环** | `chat_approvals`；live 重启后取消；`test_chat_react` |
| 上下文压缩/检查点/收口 API | **已闭环（本地摘要）** | `chat_context.py`；手动/自动测试；live compact/close |
| 右抽屉：待办/概览/活动记录 | **已闭环（基础）** | `test:chat` H 组；live |
| 停止/取消/总超时 | **未闭环（P0）** | `chat_react.py:26` 仅声明；无 CancelledError；UI 无停止；计划 `:281/:451`、契约 `:63` |
| 权限 `autonomous` | **未闭环（P0）** | `chat_react.py` 无 `autonomous`；契约 `:37`、计划 `:328` 宣称自动批准 |
| 模式/权限选择 UI + 变更审计 | **未闭环（P0）** | 后端有 mode/perm；`index.html`/`chat_client.js` 无选择器；PATCH 无审计；计划 `:330/:358` |
| 审批单源 + 单一执行入口 | **未闭环（P0）** | `chat_react.py:399/551` 内存同步；`chat_session_router.py:245` 重复执行逻辑；计划 `:453` 说已移除 |
| 目标 Goal / 计划 Plan | **未闭环（P1）** | `goal_json/plan_json` 仅 schema/parse/PATCH；无写入/UI；仅 Todo 可用 |
| 消息分页 UI “加载更早” | **未闭环（P1）** | `chat_client.js:730` 固定 limit=100；无 before_id |
| 记忆候选展示 + 确认写 `memories.db` | **未闭环（P1）** | `/close` 返回候选；UI 不消费；无确认入口 |
| 交接摘要复制/导出 MD/JSON | **未闭环（P1）** | `chat_client.js:902` 仅系统提示；计划 `:310` |
| 审批卡完整交互（取消/风险/TTL/id） | **部分（P1）** | 只有确认执行/改方案；取消需手输；审批事件只映射状态条 |
| 会话事件协议 `title_updated|compacted|closed|archived/plan/usage` | **部分（P1）** | 只发 `title_updated` + `context compacted`；计划 `:249` |
| 模型生成摘要（失败本地） | **未闭环（P1）** | 仅 `local_extract`；计划 `:294` |
| 全局用量汇总 / cache tokens | **未闭环（P1）** | 仅 `session_usage`；计划 `:297` 全局汇总；契约只写会话汇总 |
| 彻底删除 purge UI | **部分（P1）** | API 支持 `?purge=true`；UI 只有软删 |
| `session_search`/`session_handoff` 工具 | **文档/代码不一致（P1）** | 计划 `:167` 列出；实现/契约无 |
| 星图/器官/能力地图登记 | **未闭环（P0/P1）** | `organ_manifest.chat.m1` 仅旧 3 路由；`api_routes` 0 会话路由；`CAPABILITY_MATRIX` 仍旧“公共聊天 M1”；`starmap_query` 缺 nodes.jsonl |
| 文档口径与计划状态 | **漂移（P1）** | 计划 `:3/:56`、`ORGAN_MASTER_TREE:178`、`organ_manifest` notes 35 数据；`EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT` 38 路由；计划状态“已实施 W0–W4”过满 |
| 模块体量/旧兜底清理 | **待收敛（P2）** | `chat_tools.py` 1639 行、`chat_session_store.py` 1066 行、`chat_client.js` 1445 行；旧 history 回退、旧内存 pending、`_expanded` legacy |

---

## 4. 全面整改方案（建议按此顺序执行）

### P0 · 产品链路安全与诚实（必须闭环后再宣称 W0–W4）

1. **停止 / 取消 / 总超时状态机**
   - `chat_react.py`：用 `asyncio.timeout(TOTAL_TIMEOUT_S)`（或 wait_for）包住整轮；捕获 `asyncio.CancelledError`/超时/异常，统一 `finally` 将当前 run 标 `interrupted`（或到限 `waiting_continue`）+ checkpoint + 记录 assistant 系统消息；所有工具/模型 await 可取消。
   - `chat_client.js`：发送中提供「停止」按钮（AbortController.abort 后显示已停止/保留历史）；关闭面板或切会话时显式中断并提示；`done`/error 清理。
   - 测试：`test_chat_react` 新增取消/总超时/客户端断开模拟；Electron chat 门新增停止后同会话可继续发送（不 `session_busy`）。
2. **审批单源化**
   - 新建 `chat_approvals_service.py`（或收拢到 store 层）：唯一负责创建/过期/决定/执行/写步骤/更新 run/审计/回复文案；`chat_react` 与 `chat_session_router.decide_approval` 都只调它。
   - 生产链移除内存 `stage_pending/pop_pending` 双写（`chat_tools` 只保留无状态白名单 handler；测试同步改为 DB）；审批接口与 stream「确认」行为完全一致。
   - 测试：两条入口同结果；重复确认/过期/取消；审计只写一次。
3. **权限与模式的真实语义**
   - 决策二选一：`autonomous` 要么在审批服务中实现“白名单低风险自动批准 + 仍写 approvals/actions”，要么从 enum/契约/UI/测试移除；推荐 **v1 先移除 autonomous**（锋利、默认安全），如大王确需再开策略引擎。
   - UI 顶栏加模式/权限选择器（仅 `assistant|governance|readonly|patrol`、`readonly|standard`）；PATCH 时写 `chat_steps`/会话事件/审计（who/when/from→to），并刷新概览。
   - 测试：只读拒写、模式提示生效、切换落审计、重启后保持。
4. **能力登记与口径纠偏**
   - 在 `organ_manifest.json` 增 `chat.workbench` / 更新 `chat.m1` 登记 8 条路由；同步 `ORGAN_MASTER_TREE`、`CAPABILITY_MATRIX`；修正 route 拆分“43 数据 + 2 LLM + /healthz”（计划:56、organ notes:26、ORGAN_MASTER_TREE:178）；清理 `EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT` 的 38 残留（标历史或更新）。
   - 决定星图：要么生成 `data/starmap/nodes.jsonl` 并让 `starmap_query health` 可跑；要么从产品移除 starmap CLI 指向、明确 KG lite 为产品图。`audit_release.py` 改为审桌宠工作台或明确只审旧 full UI。
   - 计划状态先改为“W1/W2 主体闭环，W3 部分”，P0/P1 完成后再更新为完成。

### P1 · 把 W3 与契约补成“文档=代码”

1. **目标/计划**：推荐二选一——要么删 `goal_json/plan_json` 与 PATCH `goal/plan`（只保留 Todo，文档同步删目标/计划承诺）；要么实现 `session_plan` 统一写入 `plan_json` 并在右抽屉显示目标/计划进度。默认推荐**先删除死字段**，保持轻量；需要时再单开薄波。
2. **消息分页 UI**：`loadSessionMessages` 记录 `oldest_id/has_more`，顶部加「加载更早」按钮调 `before_id`，去重合并；测试 100+ 条。
3. **记忆候选确认**：`/close` 在右抽屉展示候选（文本/scope/source message），勾选后调用现有记忆新增接口（或新增受控 `memory_add`）写入 `memories.db`；不勾选不写；补测试。
4. **交接摘要复制/导出**：右抽屉提供「复制摘要」「导出 Markdown/JSON」（前端 Blob 下载或 Electron 保存对话框）；契约保持“导出”承诺。
5. **审批卡完整化**：确认条补「取消」按钮；显示 `risk/TTL/approval_id`；审批事件映射为结构化卡片行；取消调用统一审批服务（不依赖手输文本）；UI 测试确认/取消。
6. **会话事件/SSE 对齐**：`/compact`、`/close`、归档/恢复、模式/权限变更时发/落统一事件；更新契约的 `session/context/plan/usage` 字段（实现该发的，或删未实现的）。
7. **摘要决策**：要么在 `chat_context` 增加可选模型摘要（失败本地抽取，metadata 标 `source`），要么把计划 §3.6 改为“本版仅本地抽取摘要”；不要让计划与契约继续打架。
8. **全局用量**：确认是否要全局汇总；要则新增只读 `/api/siqqis/chat/usage`（按会话/日聚合）并补 cache token 字段，不要则把计划和契约的“全局汇总/cache”措辞删掉。
9. **彻底删除 UI**：会话菜单增加「彻底删除」（二次确认，调用 `?purge=true`），与软删区分提示；补测试。
10. **会话工具对齐**：`session_search`/`session_handoff` 要么实现并登记，要么从计划 §3.2 删除；`session_plan` 语义与 Todo/Plan 决策一致。

### P2 · 锋利与减臃肿

1. 拆模块（不引框架、不改协议）：`chat_session_tools.py`（session_* 工具从 `chat_tools.py` 分离）、`chat_approval_service.py`（统一审批）、前端 `public/chat_sessions.js`（会话栏/右抽屉从 `chat_client.js` 分离）；控制 `chat_tools.py`/`chat_client.js` 行数回落。
2. 定兼容退场表：旧 `/api/pet/chat/history` 回退、旧 `/api/chat/*` 非 core 路由、`_expanded` rich 分支、`_strip_public_question_for_history`、旧内存 pending——标明“保留至 0.7.0 删除”或直接删除，避免永久补丁。
3. 增加结构门：`organ_manifest.api_routes` 与 core 路由集合双向校验（当前只知道 core 子集、未校验 manifest 多出/缺少）；建立 `starmap` 或 KG 数据新鲜度门；`audit_release.py` 增加桌宠工作面检查。
4. 测试补洞：停止/超时/取消、模式/权限/审计、目标计划决策、UI 分页/导出/记忆候选/彻底删除、审批双入口等价、星图/manifest 一致性；保持 `test:core`/`test:chat`/preflight/acceptance 全绿。

---

## 5. 可重跑证据

- 门禁/测试：`npm run test:core`（118 OK）、`npm test`（82 pass）、`npm run test:chat`（29 PASS）、`npm run test:panels`（16 PASS）、`npm run test:ui` / `npm run test:home-guard` PASS、`PYTHONIOENCODING=utf-8 npm run release:check`（7/7 PASS）、`python scripts/siqqis_release_preflight.py --json`（7/7）、`python scripts/siqqis_release_acceptance.py --json`（8/8）。
- 实机：`single_release_0.6.1_workbench_live.json` / `single_release_0.6.1_package_workbench.json`（基线 commit `9e0f2c5`，包 `sha256=8974779d...`）。
- KG：`python engine/scripts/search/kg_preflight.py "轻量ReAct工作台 链路复查" --json` → `kg_sufficient / confidence 0.95 / 418 nodes / 1044 edges`；`kg_query.py --node` 可定位新模块。
- 星图问题复现：`python engine/scripts/governance/starmap_query.py summary` → `cannot locate repo root (data/starmap/nodes.jsonl not found)`；`python scripts/audit_release.py` → manifest/旧 UI 口径（57 manifest / 41 old engine routes）。

---

## 6. 本次审计声明（历史基线）

- 本报告 §0–§5 为整改前只读复查记录（基线 `9e0f2c5`）；整改后代码/文档/测试状态见 §7，后续顶栏/折叠栏/操作菜单/全文搜索与 DSH 0.4.0 观察见 [窗口变更记录](../handoff/2026-12-28-chat-workbench-window.md)。
- 结论基于 2026-12-28 基线 `9e0f2c5` 的代码、文档、测试、KG 与实机证据；修复后按 §4 的 P0→P1→P2 逐项复验，不能仅凭历史测试绿灯宣称“全量闭环”。

---

## 7. 整改结果（2026-12-28 · P0/P1/P2 全量）

| 项 | 判定 | 落地证据 |
|---|---|---|
| P0-1 停止/超时/取消 | ✅ 闭环 | `chat_react.py` 总超时（`SIQQIS_CHAT_TURN_TIMEOUT_S` 默认 120s→`waiting_continue`+检查点）、`CancelledError/GeneratorExit`→`interrupted`；`POST /sessions/{id}/stop`；`interrupted` 终态不可覆盖；前端停止按钮（abort+stop）；测试 `test_timeout_marks_waiting_continue` / `test_client_cancel_marks_run_interrupted` / `test_stop_endpoint_interrupts_active_run` + Electron `D1.5 停止` |
| P0-2 审批单源 | ✅ 闭环 | 新增 `chat_approval_service.py`；`chat_react` 与 `chat_session_router.decide_approval` 共用 execute/reject；`chat_tools` 内存 pending 删除；审批接口与 stream 同构落步骤/run/审计/回复；Electron `G 审批取消` |
| P0-3 权限语义 | ✅ 闭环 | `autonomous` 从 store 枚举/文档/UI 移除（仅 `readonly|standard`）；`permission=readonly` 拒写；测试校验 `autonomous` 400 |
| P0-4 模式/权限 UI+审计 | ✅ 闭环 | 顶栏 `#chat-session-mode/#chat-session-permission` PATCH；`chat_session_events` 记录 `mode_changed/permission_changed`；概览展示近期事件；Electron `H 模式/权限` |
| P0-5 能力登记/口径 | ✅ 闭环 | `organ_manifest.json` 新增 `chat.workbench`、更新 `chat.m1`/`core_routes`（47 条）；`test_core_routes_bidirectional_with_runtime`；`starmap_query.py` manifest 回退；`audit_release.py` v2 审 core 双向+桌宠工作台；文档统一 47 路由/44 数据 |
| P1-1 目标/计划 | ✅ 闭环（删除死字段） | schema v2 迁移删除 `goal_json/plan_json` 与 PATCH 字段；仅保留 Todo；文档同步 |
| P1-2 消息分页 UI | ✅ 闭环 | `loadSessionMessages(limit=30)` + `loadOlderMessages(before_id)` + `#chat-load-older`；Electron `H 分页` |
| P1-3 记忆候选确认 | ✅ 闭环 | `/close` 候选展示于右抽屉「交接」；按钮确认写 `/api/pet/memory/add`；不勾选不写；Electron `H 记忆候选` |
| P1-4 交接导出 | ✅ 闭环 | 复制摘要 / 导出 Markdown / JSON；Electron `H 交接导出` |
| P1-5 审批卡完整化 | ✅ 闭环 | 确认条增加取消按钮、风险/有效至展示、approval_id 透传；取消直调统一审批接口 reject；Electron `G 确认条`/`G 审批取消` |
| P1-6 会话事件/SSE | ✅ 闭环 | `chat_session_events` 表 + 详情 `events`；记录 created/title/pinned/status/mode/permission/compacted/closed/stopped；测试 `test_session_events_and_global_usage` |
| P1-7 摘要决策 | ✅ 闭环（文档对齐） | 明确本版仅本地抽取 `local_extract`；计划 §3.6 与契约一致，不再宣称模型摘要 |
| P1-8 全局用量/cache | ✅ 闭环 | `llm_router` 解析 `prompt_cache_hit_tokens`/`cached_tokens`；run usage 含 `cache_tokens`；`global_usage()` 随 sessions 列表返回并在 UI 左栏/概览展示；测试 `test_chat_once_with_tools_parses_cache_usage` / `test_cache_usage_and_global_usage` |
| P1-9 彻底删除 UI | ✅ 闭环 | 会话项「彻底删除」二次确认 → `DELETE ?purge=true`；Electron `H 彻底删除` |
| P1-10 会话工具对齐 | ✅ 闭环 | 新增 `session_search` 读 + `session_handoff` 写并注册（17 读/18 写=35）；`test_session_search_and_handoff_tools` |
| P2-1 拆模块 | ✅ 闭环 | `chat_session_tools.py`（会话工具）、`chat_approval_service.py`（审批单源）、`public/chat_sessions.js`（会话展示/交接纯工具）；`chat_tools.py` 1642→1430 行、`chat_client.js` 1806→1404 行（含新功能） |
| P2-2 兼容退场表 | ✅ 闭环 | 删除内存 pending/`_expanded` 富视图/旧 history UI 回退；`EMBODIMENT_CHAT_SESSION_CONTRACT.md §8` 登记保留至 0.7.0 的旧端点/工具 |
| P2-3 结构门 | ✅ 闭环 | `core_routes` 双向测试、`chat.workbench` 登记测试、starmap manifest 回退测试、`audit_release.py` 工作台面检查；`npm run test:core` 129 OK、`npm test` 82 pass、`test:chat` 39 PASS |
| P2-4 测试补洞 | ✅ 闭环 | 新增超时/取消/停止/审批取消/缓存全局用量/事件/分页/交接导出/记忆候选/模式权限/彻底删除/starmap/manifest 双向；Electron 从 29→39 PASS（含后续折叠栏/⋯菜单断言） |

**残余说明**：`chat_session_store.py` 保持单 SQLite 存储层（schema/CRUD/事件/用量内聚，未再拆）；旧 `/api/pet/chat/history` 与 `/api/chat/*` 端点按退场表保留至 0.7.0；本报告 §0–§5 保留为整改前历史证据。
