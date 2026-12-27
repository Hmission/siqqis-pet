# 具身工作台 · 会话 / ReAct / 生命周期契约（2026-12-28）

> 关联：[EMBODIMENT_CHAT_CONTRACT.md](EMBODIMENT_CHAT_CONTRACT.md) · [REACT_SELF_MANAGEMENT_PLAN.md](../design/REACT_SELF_MANAGEMENT_PLAN.md) · [CORE_RUNTIME.md](../design/CORE_RUNTIME.md)
> 目标：在现有 `siqqis-core` + Electron 单栈上，把桌宠对话升级为轻量 ReAct 自我管理工作台：会话真实落盘、多会话工作台、ReAct 思考/动作/观察、持久审批、计划待办、上下文压缩与用量、收口/交接。

## 0. 边界

- 不新增 Node/DSH 运行时；不兼容/导入 DSH；不提供任意 shell、文件读写、网络请求工具。
- 写入仍受两层保护：桌宠本机写闸门（同源 + JSON + `x-pet-token`）+ core 持久审批（`chat_approvals`）+ 系统动作审计 `engine/data/chat/actions.jsonl`。
- 缺数据/失败诚实：`available:false + reason`、`unknown`，不补 0、不假绿；API Key 不落任何会话表/日志。
- 旧接口兼容：`/api/siqqis/chat/stream`、`/api/siqqis/chat/history`、`/api/llm/ask`、`/api/llm/think-stream` 请求形态与既有 SSE 字段保持，新增字段只做加法。

## 1. 数据层（SQLite，唯一会话真源）

路径：`engine/data/chat/chat.db`（env `SIQQIS_CHAT_DB` 可覆盖，测试隔离用）；SQLite WAL、`busy_timeout=5000`、单写者事务；独立于 `siqqis_core.db`/`memories.db`。`data/chat/actions.jsonl` 仍为系统动作审计，不替代会话库。

| 表 | 关键字段 |
|---|---|
| `chat_sessions` | `id, title, title_source(auto|user), mode(assistant|governance|readonly|patrol), permission(readonly|standard|autonomous), status(active|archived), pinned, summary, summary_until_message_id, goal_json, plan_json, message_count, context_tokens_est, last_run_at, closed_at, archived_at, deleted_at, created_at, updated_at, metadata_json` |
| `chat_messages` | `id, session_id, role(user|assistant|system), content, reasoning, model, metadata_json, created_at` |
| `chat_runs` | `id, session_id, user_message_id, assistant_message_id, phase, status(running|waiting_approval|waiting_continue|completed|interrupted|failed|continued), iterations, tool_calls, approval_count, usage_json, checkpoint_json, duration_ms, created_at, updated_at` |
| `chat_steps` | `id, run_id, session_id, seq, kind(reasoning|plan|tool_call|tool_result|approval|response|error), tool, args_json, result_text, duration_ms, created_at` |
| `chat_approvals` | `id, session_id, run_id, tool, args_json, summary, risk, status(pending|approved|rejected|expired|executed|failed), expires_at, decided_at, result_json, created_at` |
| `chat_todos` | `id, session_id, run_id, text, status(pending|in_progress|done|cancelled), source(user|assistant), created_at, updated_at` |
| `chat_checkpoints` | `id, session_id, kind(auto_compact|manual_compact|closeout|handoff), summary, covers_until_message_id, tokens_before, tokens_after, metadata_json, created_at` |
| `schema_migrations` | `version, applied_at, note` |

- 会话锁：同一 `session_id` 同时只允许一个 `running` run；冲突 → HTTP 409 `{ok:false, error:"session_busy"}`；core 启动/首次调用把遗留 `running` 标 `interrupted`。
- 软删：`DELETE` 默认写 `deleted_at`；`?purge=true` 彻底删除并级联消息/运行/步骤/审批/待办/检查点。
- 移动端/升级：`install.py` 保留 `engine/data/`，升级不丢会话；db 缺失自动建表。

## 2. 会话生命周期与权限

- 状态：`草稿（前端新对话）→ active → archived ⇄ active → deleted(软删) → purge(彻底删)`；`closed_at` 标记收口，不阻止继续对话。
- 动作：首次发送落库创建会话；自动标题（首条用户消息前 20 字，用户改名后 `title_source=user` 锁定）；列表/搜索/分页/切换/改名/置顶/归档/恢复/删除；手动/自动压缩；收口/交接摘要；记忆候选（默认只展示，用户确认后写 `memories.db`）。
- 模式（会话级）：`assistant`（日常助手，默认）、`governance`（治理专员）、`readonly`（只读顾问）、`patrol`（巡检分析）；只影响提示侧重与工具范围提示，不绕过权限。
- 权限（会话级）：`readonly`（拒绝写动作）、`standard`（默认：写动作需确认）、`autonomous`（显式开启：写动作自动批准但仍逐条记录审批/审计）。切换写会话事件。

## 3. Core API（预计路由 38→46）

| 方法/路径 | 说明 |
|---|---|
| `GET /api/siqqis/chat/sessions` | 列表；query `status=active|archived`、`q`、`limit`、`offset`；按 pinned/updated_at 倒序；返回 `sessions,total` |
| `POST /api/siqqis/chat/sessions` | 创建会话（body 可选 `title/mode/permission`） |
| `GET /api/siqqis/chat/sessions/{session_id}` | 详情：会话 + 摘要 + 待办 + 用量 + 待确认审批 + 最近 run |
| `PATCH /api/siqqis/chat/sessions/{session_id}` | 改名/置顶/归档/恢复/模式/权限 |
| `DELETE /api/siqqis/chat/sessions/{session_id}?purge=true|false` | 软删（默认）/彻底删除 |
| `GET /api/siqqis/chat/sessions/{session_id}/messages?before_id=&limit=` | 消息分页（按 id 升序返回），`has_more,total` |
| `GET /api/siqqis/chat/sessions/{session_id}/runs?limit=` | run + steps + approvals 只读活动记录，含 usage 汇总 |
| `GET/PATCH /api/siqqis/chat/sessions/{session_id}/todos` | 读取/更新待办（`{id,status,text}` 单条；`{items:[...]}` 全量替换） |
| `POST /api/siqqis/chat/sessions/{session_id}/compact` | 手动整理上下文：摘要 + 检查点；返回 tokens_before/after、checkpoint_id |
| `POST /api/siqqis/chat/sessions/{session_id}/close` | 收口：摘要/记忆候选/检查点；`handoff=true` 生成交接摘要；`archive=true` 归档 |
| `POST /api/siqqis/chat/approvals/{approval_id}/decide` | 持久审批决定 `{decision:"approve|reject"}` |

- session_id 校验：`^[A-Za-z0-9_.:-]{1,80}$`；非法 400 `invalid_session_id`；不存在 404 `session_not_found`。
- 旧 `/api/siqqis/chat/history?session_id=` 改为读 `chat.db`；有 id 返回 `{ok,session_id,messages,data_source:"chat_store",empty_reason}`；无 id 保持兼容空响应（新 UI 使用 `/sessions`）。
- 桌宠代理：`/api/pet/chat/sessions*` 全部代理到 core；GET 直通，POST/PATCH/DELETE 过 `passLocalWriteGate`。

## 4. ReAct 与 SSE（兼容加法）

流程：用户消息 → 会话锁/落库 → 上下文装配（摘要 + 最近消息 + 记忆 + 实时快照）→ recon 循环（思考/推理 → 工具调用 → 观察；写动作暂停待审批）→ 审批确认后执行 → 最终答复 → 收口/用量/标题/待办。

- 限制：最多 8 轮迭代、每轮最多 6 个工具；单轮总超时 120s；到限/超时写 `checkpoint_json`，发 `done.needs_continue=true`；用户「继续」续跑。
- 推理：捕获 DS4.1 `reasoning_content`/`reasoning`，发 `thinking{kind:"reasoning",content,duration_ms}`；缺失则跳过不编造。
- 审批：写动作不入执行，写 `chat_approvals(pending)` 并行保持内存兼容台账；`done{phase:"recon",needs_confirmation:true,approval_id}`；确认（「确认/确认执行/同意」或审批接口）后执行并写 `actions.jsonl`；取消（「取消/算了」）→ rejected/expired；非确认新消息自动把旧 pending 标 expired。
- 事件：
  - `meta{session_id,run_id?,model,intent,memory_used,tools_enabled,mode,permission,context_tokens_est,context_budget,context_percent?}`
  - `session{event:"title_updated",title}`
  - `thinking{kind,content,duration_ms,step}`（`chat_body` 映射为既有 `set kind=thinking`）
  - `tool_call{tool,args,step,pending?,approval_id?}` / `tool_result{tool,ok,result?,error?,step}`
  - `approval{approval_id,session_id,run_id,tool,summary,risk,expires_at}`
  - `context{event:"compacted",tokens_before,tokens_after,checkpoint_id?,percent}` / `context{percent,tokens,budget}`
  - `response{content}`（`chat_body` 映射 `set kind=response`）
  - `done{session_id,run_id?,ok?,response?,phase,model?,needs_confirmation?,approval_id?,tool_calls?,iterations?,tool_fire?,needs_continue?,context_percent?,usage?,duration_ms?}`
  - `error{message,code?}`
- 上下文：预算默认 32000 tokens（`SIQQIS_CHAT_CONTEXT_BUDGET_TOKENS` 可覆盖）；≥70% 自动压缩较早消息为 `session.summary` + 检查点，保留最近 16 条消息；完整消息不删除；手动压缩走 `/compact`；摘要来源 `local_extract`（本地抽取，标明不冒充模型摘要）。
- 用量：run 记 `usage_json` `{input_tokens,output_tokens,total_tokens,estimated}`；供应商返回优先，缺失估算并标 `estimated:true`；会话详情汇总输入/输出/耗时/工具/审批数。

## 5. 工作台 UI

- 保留小窗聊天；对话面板内新增左侧会话栏 / 右侧抽屉（可折叠）：
  - 左栏：`新对话`、搜索框、活跃/已归档筛选、会话项（标题/时间/消息数/置顶）、行内操作（重命名/置顶/归档/删除两次确认）。
  - 顶栏：会话标题、模式/权限选择、模型芯片、上下文占用、会话菜单（整理上下文/收口/交接摘要）。
  - 中栏：Markdown 回复、思考折叠（含耗时）、动作/结果行、审批卡片（确认/取消/改方案）、继续条、上下文整理状态线。
  - 右抽屉三 tab：`计划与待办`（待办勾选/状态）、`会话概览`（摘要/用量/模式权限）、`活动记录`（run/steps/批准只读）。
- 可见文案只使用用户语言（对话/历史对话/整理上下文/收口/交接摘要/待确认），不出现内部术语；窄窗左栏/右抽屉浮动。

## 6. 验收门

| 门 | 命令 | 覆盖 |
|---|---|---|
| 会话库单测 | `python -m unittest tests.test_chat_session_store -q` | 迁移/CRUD/分页/搜索/软删/purge/待办/审批过期/运行锁/usage/检查点 |
| ReAct/路由单测 | `python -m unittest tests.test_chat_react tests.test_llm_router tests.test_chat_tools -q` | 8 轮/6 工具、reasoning、持久审批重启恢复、继续/取消、上下文压缩、旧接口兼容 |
| core 全量 | `npm run test:core` | 路由 46 契约、导入闭包、全部既有测试 |
| 静态/引擎 | `npm run verify` / `npm run verify:core` | 路由顺序、DOM/接线、纯度、引擎闭包 |
| Electron 真机 | `npm run test:chat`（扩展）+ `test:panels` / `test:ui` / `test:home-guard` | 多会话 CRUD/切换/刷新、ReAct 动作/审批/继续、旧 21 项回归 |
| 发布 | `npm run release:check` + `npm run package -- --no-assets` | worktree/payload/audit/包内含新模块 |
| 实机 | 桌宠 `/api/pet/chat/*` + 真实 DS4.1 | 多会话持久、多步工具链、审批跨重启、压缩、收口、重启后历史 |

## 7. 回滚

- 旧 `/api/llm/*` 保留为兼容入口；如新会话库异常，可停用新会话路由并回退旧流式实现；`chat.db` 独立文件，失败不影响 `siqqis_core.db`/`memories.db`/`actions.jsonl`。
- 删除会话仅需 `DELETE`/`?purge=true`；备份 `engine/data/chat/chat.db` 即可还原会话。
