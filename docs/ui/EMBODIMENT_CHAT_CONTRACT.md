# 具身桥 · 对话 / 指令契约（W6 · W9 · 2026-12-27 P0/P1/P2 · 2026-12-28 工作台修订）

> 波次：W6（见 [EMBODIMENT_CAPABILITIES_ROADMAP](EMBODIMENT_CAPABILITIES_ROADMAP.md)）。
> **W9 修订（2026-12-23）**：对话面板**复用桌宠原有 `apps/pet/public/chat_client.js` + `chat.css`**（Markdown / 思考折叠 / 工具状态行 / 确认条 / 续跑条 / 历史会话），淘汰 W6 手写简版气泡面板；链路仍走本机写闸门 `/api/pet/chat/stream`，新增只读历史代理 `GET /api/pet/chat/history`；可见品牌统一为「硅炁」。
> **2026-12-27 全量对话能力修订**：单发行包 `siqqis-core` 自带对话运行时（不再依赖母仓 `king_console/context_711`）：
> - **P0**：每轮注入实时只读系统快照（主机 CPU/内存/磁盘 + 治理 + 调度 + 防壁 + 记忆/图谱 + 连仓 + 收件箱）。
> - **P1**：只读工具链（确定性意图兜底 + OpenAI-compatible `tools` 循环，最多 4 轮）。
> - **P2**：白名单受控动作（二次确认 → 执行 → 审计），覆盖防壁/项目/记忆/图谱/收件箱/演化审批/治理体检。
> **2026-12-28 轻量 ReAct 工作台修订**：会话持久化到 `engine/data/chat/chat.db`（SQLite）+ 多会话侧栏/右抽屉 + ReAct 引擎（`chat_react.py`/`chat_context.py`）+ 持久审批 + 计划待办/摘要压缩/收口交接；详见 [EMBODIMENT_CHAT_SESSION_CONTRACT.md](EMBODIMENT_CHAT_SESSION_CONTRACT.md)。core 路由 38→47（会话工作台 9 条含 stop）。

## 0. 安全边界（先于实现冻结）

- **唯一上游**：`POST {SIQQIS_CORE_URL}/api/siqqis/chat/stream`（compact SSE）；桌宠不直连模型/8099。
- **写闸门**：`POST /api/pet/chat/stream` 必须同源 `Origin` + `Content-Type: application/json` + `x-pet-token`（同 W1–W3 写闸门）；`chat_client.js` 通过 `<meta name="pet-local-token">` 回带令牌。
- **仅显式发送**：只有用户点击「发送」或输入框 Enter 才发起请求；面板打开/轮询/启动绝不自动调用。
- **有界**：`message` 非空且 ≤ 4000 字（`maxlength=4000`）；`history` 最多 24 条（仅 `role∈{user,assistant}`，每条 content ≤ 4000；客户端只带前轮、不重复当前消息）；`session_id` 为空或匹配 `^[A-Za-z0-9_.:-]{1,80}$`（防路径注入）。超限/非法 → 400 `{ok:false, reason:"empty_message|message_too_long|invalid_session_id"}`，不发上游。
- **上游超时**：主进程 330s；客户端单轮 45s 无数据 watchdog 中断（原客户端逻辑）。
- **说明行收敛**：面板顶部不再常驻成本/副作用说明行；未配置模型时仍显示引导条与「模型设置」入口，写操作确认条与审批风险提示保留。
- **会话单真源**：会话/消息/运行/步骤/审批/待办/检查点/事件/用量落 `engine/data/chat/chat.db`（SQLite WAL，env `SIQQIS_CHAT_DB` 可隔离）；桌宠仅 localStorage 记当前 `session_id`，打开时经 `GET /api/pet/chat/sessions*` 只读还原（旧 `GET /api/pet/chat/history` 仅兼容保留，UI 不再回退消费）；`/api/pet/chat/sessions*` 写方法（POST/PATCH/DELETE，含 stop/purge）均过本机写闸门。
- **工具边界（2026-12-27）**：
  - 只读工具只读 psutil 与 core 既有数据/服务构建器；**不提供任意 shell、文件读写或网络请求工具**。
  - 写动作只来自白名单 handler；不直接执行：先入持久审批 `chat_approvals`（按 `session_id`，TTL 1800s；同时兼容内存台账），用户发送「确认 / 确认执行 / 同意」、点击「✅ 确认执行」或调审批决定接口后才执行；「取消」标 rejected；core 重启后待确认仍可恢复。
  - 每次确认执行写审计 `engine/data/chat/actions.jsonl`（会话、工具、参数、结果、`confirmed:true`，单文件超 2MB 轮转 `.1`），不记录 API Key。
  - 数据缺失/不可读 → 工具返回 `available:false + reason`，系统上下文写「未知」，模型不得补 0 或编造。
- **失败诚实**：上游不可达/HTTP 错误/SSE `error` 事件 → 助手气泡显示「发送失败：<中文原因>」，不造回复、不自动重试。`chat_body` 优先取 `event.error or event.message`；`chat_client.zhChatError` 将 `model_not_configured` / `model_config_error` / `llm_unavailable` 映射为中文可操作提示。`PET_EMBODIMENT=off` → 零上游请求。
  - 例外：若本轮已得到真实只读工具结果但模型调用失败，stream 降级返回「模型服务暂时不可用，以下为实时工具读取结果」，不伪装模型回答。

## 1. 上游 SSE（compact，core `chat_body.py`）

事件 `data: {json}`：
- `meta{session_id,run_id?,model,intent,memory_used,tools_enabled,session_title,mode,permission,context_tokens_est,context_budget,context_percent}`
- `session{event:"title_updated",title}` / `context{event:"compacted",tokens_before,tokens_after,checkpoint_id?,percent}` / `approval{approval_id,session_id,run_id,tool,summary,risk,expires_at}`
- `thinking{kind:"reasoning",content,duration_ms,step}`（`chat_body` 映射为既有 `set kind=thinking`）
- `tool_call{tool,args?,pending?,approval_id?,run_id?,step?}` / `tool_result{tool,ok,result?,error?,step?}`
- `set{kind:"response"|"thinking",content}`（core `response` / `thinking` 映射）
- `response{content}`（核心事件，经 `chat_body` 映射为 `set kind=response`）
- `governance{event,display_text?}` / `routing{agent_name?,agent_self?,display_text?}`（保留母仓兼容投影，单包默认不产生）
- `error{message}`
- `done{session_id,run_id?,response?,model?,ok?,phase?,needs_confirmation?,approval_id?,tool_calls?,iterations?,tool_fire?,needs_continue?,artifacts?,duration_ms?,context_percent?,usage?}`

确认流：写动作的 `tool_call{pending:true}` + `approval{...}` + `done{needs_confirmation:true, phase:"recon", approval_id}` → 前端出现确认条/审批卡；用户确认后发送字面「确认」或审批接口 `POST /api/siqqis/chat/approvals/{approval_id}/decide` → `tool_call`（真实执行）+ `tool_result` + `response` + `done{tool_fire:true}`。

## 1.5 单包对话工具链（P0/P1/P2）

实现：`chat_session_store.py` + `chat_context.py` + `chat_react.py` + `chat_approval_service.py` + `chat_session_router.py` + `chat_tools.py`/`chat_session_tools.py` + `llm_router.py`。core 路由 38→47（会话/审批 9 条含 stop）。

### 只读工具（16）
| 工具 | 读取内容 |
|---|---|
| `system_status` | 实时主机指标（CPU/内存/磁盘/前五进程）+ 治理/调度/防壁/记忆图谱/项目/收件箱/服务快照 |
| `governance_status` | 治理评分/通过失败/失败检查名 + 核心不变量 + 调度/RSI/反馈健康 |
| `firewall_status` | 防壁判词、边界盾、攻性层、触发记录、控制自检与最近动作 |
| `projects_status` | 连仓注册表、脉动快照、仓库清单 |
| `knowledge_status` | 记忆库、知识图谱数量/置信度、9D 状态、治理告警 |
| `memory_search` | 记忆检索（关键词/范围/项目/类型） |
| `kg_search` | 知识图谱节点检索 |
| `outbox_status` | 邮件收件箱未读与最近条目 |
| `todos_status` | 待确认待办（演化建议审批项） |
| `evolution_status` | 演化待审列表与谱系统计 |
| `growth_status` | `/api/siqqis/observation` 通道（成长/治理/巡察/体征等，沿用 8888 观测投影） |
| `skyeye_status` | 天眼全局态势（九链/桥/热点/成熟度/脱钩/自述覆盖） |
| `services_status` | 核心进程、守护锁、调度配置与状态 |
| `capabilities_status` | 当前可用只读能力与需确认受控动作清单 |
| `session_status` | 当前会话摘要、待办、用量、待确认审批、最近运行 |
| `usage_status` | 当前会话 token/耗时用量与上下文压力 |

### 受控动作（17，全部需确认）
| 动作 | 作用 |
|---|---|
| `firewall_action` | 防壁部署/全面部署/撤防/紧急关闭/清信号/恢复默认/开关防护项（`arsenal_toggle`，source=chat） |
| `register_project` / `remove_project` / `repo_pulse` | 连仓登记/移除/立即脉动 |
| `remember` / `update_memory` / `forget_memory` / `import_memories` | 记忆写入/修改/软删/导入（`memories.db`） |
| `kg_rebuild` | 重建知识图谱 |
| `outbox_ack` | 收件箱单条/全部已读 |
| `evolution_decide` | 接受/拒绝演化建议（`evolution_lineage.py`） |
| `run_governance_check` | 运行一次快速治理体检（固定脚本 `governance_health_check.py --quick --json`，超时 45s） |
| `session_plan` / `session_compact` / `session_close` | 更新本会话待办 / 整理上下文 / 收口（摘要+记忆候选） |
| `session_rename` / `session_archive` | 重命名 / 归档恢复当前会话 |

### 模型调用策略
1. **确定性动作**：自然语言命中写动作（如「部署防壁」「记住：…」「重建知识图谱」）→ 直接入待确认台账，不依赖模型函数调用能力。
2. **确定性只读意图**：命中状态类关键词（系统/治理/防壁/项目/知识/待办/邮件/成长/天眼/服务/能力）→ 直接执行对应只读工具，把结果连同快照交给模型生成自然语言回答。
3. **原生工具循环**：其余问题在 `SIQQIS_CHAT_NATIVE_TOOLS` 默认开启时走 OpenAI-compatible `tools` 循环（最多 8 轮 / 每轮 6 工具；捕获 `reasoning_content`/`usage`；到限写检查点并发 `needs_continue`）；端点拒绝 `tools`（400/404/405/422/501）自动退回普通对话。
4. **单包快照注入**：每轮 `llm_router.build_messages(..., system_context=...)` 注入 ≤2400 字实时快照；`SIQQIS_CHAT_NATIVE_TOOLS=0` 可关闭原生工具循环（确定性意图与确认动作仍工作）。

## 2. 桌宠本机端点

`POST /api/pet/chat/stream`（过写闸门）：

- 请求：`{ "message": "…", "history": [{"role":"user|assistant","content":"…"}], "session_id": "" }`
- 200：`text/event-stream; charset=utf-8`，**原样透传** core compact SSE；客户端重置连接/关闭时销毁上游。
- 400：`{ok:false, state:"connected"|"unavailable", reason:"empty_message|message_too_long|invalid_session_id|invalid_json"}`
- 502：`{ok:false, state:"unavailable", reason:"unreachable|http_<code>", detail?}`
- 503：`{ok:false, state:"disabled", reason:"embodiment_disabled"}`

`GET /api/pet/chat/history?session_id=<id>`（只读，不过写闸门）：

- 校验 `session_id`（空或同白名单）；代理 core `GET /api/chat/history`（空 session_id 取最近会话列表，带 session_id 取该会话消息）。
- 503 `{ok:false, state:"disabled", reason:"embodiment_disabled"}`；502 `{ok:false, state:"unavailable", reason:"unreachable|http_<code>"}`。

## 3. 呈现与交互（`apps/pet/public/index.html` + `chat_client.js` + `chat.css`）

- **入口**：左栏 rail「对话」按钮 + 托盘「对话（硅炁）」；不再有独立「模型」左栏入口。
- **外壳**：`#chat-panel` + `.chat-card`；头部含状态胶囊、当前会话标题 `#chat-session-title`、上下文芯片 `#chat-context-chip`、工作台展开后显示模式选择 `#chat-session-mode`、权限选择 `#chat-session-permission`、上下文芯片 `#chat-context-chip`、模型状态 `#model-state-chip`，以及左右栏折叠按钮 `#chat-toggle-sessions`/`#chat-toggle-side`；窄窗仅保留标题/状态/会话标题 + 工作台/模型设置/关闭 `#chat-workbench-toggle`（`.chat-card.workbench` 展开三栏）、模型芯片/设置、关闭；`.chat-body` 内为左会话栏 `#chat-session-drawer` + 中 `.chat-main`（原 `#dws-chat-panel`/`#chat-model-settings`） + 右治理抽屉 `#chat-side-drawer`；模型设置内嵌可折叠；主脚本 `chat_sessions.js`（展示/交接工具）+ `chat_client.js`。
- **原客户端复用**：发送 → `POST /api/pet/chat/stream`（compact SSE）；`set kind=response` 经 marked+DOMPurify（缺失回退自研 Markdown）渲染进 `.dws-reply-body`；`kind=thinking` 折叠块；`tool_call` 动作行；`tool_result` 结果行；`governance`/`routing` 状态条；`done` 持久化 `session_id`，`needs_confirmation + phase=recon` 弹确认行动条、`tool_fire` 显示工具徽章；失败气泡 `.dws-chat-bubble.is-error`。
- **角色标签**：用户「你」/ 助手「硅炁」/ 系统「系统」。
- **历史会话（工作台）**：左栏 `新对话` + 搜索（覆盖标题/摘要/正文/思考/工具记录）+ 进行中/已归档筛选 + 会话项（每行「⋯」菜单展开重命名/置顶/归档恢复/软删与彻底删除两次确认）+ 全局用量；左右两栏在顶栏可独立折叠；选中会话经 `GET /api/pet/chat/sessions/{id}/messages` 分页加载并支持「加载更早」（`before_id` 合并）；顶栏模式/权限选择器 PATCH 落事件；中栏审批条支持确认/取消/改方案并显示风险/有效至，发送中可停止（`/stop` + 中止流）；右抽屉「计划待办 / 会话概览（含缓存/近期事件）/ 活动记录 / 交接（复制、导出 Markdown/JSON、记忆候选确认保存）」+ 整理上下文/交接摘要/收口按钮；`GET /api/pet/chat/history` 兼容保留（UI 不消费）。
- **品牌与中文**：界面可见文本统一「硅炁」；枚举与摘要中的英文词由前端映射为中文。
- **皮肤冲突修复**：`skins/maid-atelier/skin.css` 的旧 `#chat-panel` 整层定位/描边规则改为只作用于 `.chat-card`。
- **模型配置（内联合并）**：面板打开/轮询时读本机 `/api/pet/model-config`；未配置时自动展开 `#chat-model-settings`、显示 `#chat-model-hint` 提示条 +「去配置模型」按钮（点击在对话面板内展开并聚焦 API Key 输入）、禁用输入框与发送按钮；配置成功后面板内保存、折叠设置并恢复输入；清除配置后重新展开并禁用发送。`#chat-model-settings` 包含 API Key/模型名/接口地址/Provider/保存/清除与状态行，后端 `/api/pet/model-config` 与 `engine/data/model_config.json` 不变。
- **状态胶囊**：随 15s 具身轮询顶层 `state` 更新；不额外发请求。
- **归属**：`#chat-panel` 纳入点击穿透交互区、Esc、外点保持、`closeOtherPanels` 互斥；`window.siqqisPet.openChat/closeChat` 驱动外层，内层打开/关闭由 `#dws-chat-btn/#dws-chat-close` 触发。

## 4. 验收门

| 门 | 命令 | 覆盖 |
|---|---|---|
| 工具链单测 | `python -m unittest tests.test_chat_tools tests.test_llm_router -q` | 工具白名单/无 shell、写动作未确认拒绝、确认执行+审计、待确认 TTL、意图识别、缺源诚实、记忆工具临时库、确定性只读事件流、确认流、原生只读循环、原生写动作转确认、`/ask` 工具元数据 |
| 桥契约单测 | `node --test test/embodiment_chat.test.js` | `buildChatPayload`：合法/trim/历史净化与截断/空消息/超长/非法 session_id/坏 history |
| 真机具身门 | `npm run test:chat` | Electron + mock SSE（39 PASS）：写闸门 403、参数 400、原客户端打开/发送/Markdown 流式渲染/历史回传/session 复用、可见品牌为「硅炁」、SSE error 失败诚实、未配置模型中文错误 + API Key 粘贴不被刷新清空 + 内嵌「模型设置」自动展开 + 输入/发送禁用 + 「去配置模型」面板内展开、工具动作行 + 工具徽章 + 确认条点击发送字面「确认」、工作台会话侧栏折叠/切换/⋯菜单（重命名/置顶/归档恢复/两次确认删除/彻底删除）/新对话/右抽屉折叠/待办概览活动/整理上下文、停止执行、审批取消、模式权限、消息分页、交接导出、记忆候选保存、不可达中文文案、关闭零请求 |
| 全量 Python 门 | `npm run test:core` | 全部 core 单测（129 OK：含工具链、会话库/ReAct/审批/超时取消/缓存用量/事件/全文检索、路线 47 条、manifest 双向、导入闭包、存储/防壁/知识总览等） |
| 静态门 | `npm run verify` | index 含原客户端 DOM/脚本/样式接线；`chat_client.js` 走 `/api/pet/chat/*` 且无旧上游直连；后端路由含 history 且排在 catch-all 前 |
| 全量门 | `npm run test:ui` + W1–W5/W7/W8 真机回归 | 既有门不回归 |

## 5. 回滚

`PET_EMBODIMENT=off` → 503 disabled 零请求；对话仍为唯一有模型调用成本的波次：无自动触发、无自动重试、有界入参与 45s 空闲 watchdog。`SIQQIS_CHAT_NATIVE_TOOLS=0` → 关闭模型原生工具循环（确定性只读工具/确认动作仍工作）。若需回退 W9：git 恢复 W6 简版面板与 index 对应块；`chat_client.js/chat.css` 可随附删除。若需回退 P0/P1/P2：恢复 `llm_router.py` 原版并移除 `chat_tools.py`。
