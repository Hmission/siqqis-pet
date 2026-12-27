# 具身桥 · 对话 / 指令契约（W6 · W9 修订）

> 波次：W6（见 [EMBODIMENT_CAPABILITIES_ROADMAP](EMBODIMENT_CAPABILITIES_ROADMAP.md)）。
> **W9 修订（2026-12-23）**：对话面板**复用桌宠原有 `apps/pet/public/chat_client.js` + `chat.css`**（Markdown / 思考折叠 / 工具状态行 / 确认条 / 续跑条 / 历史会话），淘汰 W6 手写简版气泡面板；链路仍走本机写闸门 `/api/pet/chat/stream`，新增只读历史代理 `GET /api/pet/chat/history`；可见品牌统一为「硅炁」。
> 目标：把硅炁思考链（模型 + 门禁/路由/工具链）以**受控**方式接回桌宠；真源在母仓，桌宠不建第二份聊天存储。

## 0. 安全边界（先于实现冻结）

- **唯一上游**：`POST {SIQQIS_CORE_URL}/api/siqqis/chat/stream`（compact SSE）；桌宠不直连模型/8099。
- **写闸门**：`POST /api/pet/chat/stream` 必须同源 `Origin` + `Content-Type: application/json` + `x-pet-token`（同 W1–W3 写闸门）；`chat_client.js` 通过 `<meta name="pet-local-token">` 回带令牌。
- **仅显式发送**：只有用户点击「发送」或输入框 Enter 才发起请求；面板打开/轮询/启动绝不自动调用。
- **有界**：`message` 非空且 ≤ 4000 字（`maxlength=4000`）；`history` 最多 24 条（仅 `role∈{user,assistant}`，每条 content ≤ 4000；客户端只带前轮、不重复当前消息）；`session_id` 为空或匹配 `^[A-Za-z0-9_.:-]{1,80}$`（防路径注入）。超限/非法 → 400 `{ok:false, reason:"empty_message|message_too_long|invalid_session_id"}`，不发上游。
- **上游超时**：主进程 330s；客户端单轮 45s 无数据 watchdog 中断（原客户端逻辑）。
- **成本/副作用告知**：面板顶部常驻说明「发送会交给硅炁思考链（模型 / 专工），可能产生模型费用或触发任务；仅在明确发送时调用」。
- **不落第二份聊天历史**：会话历史以母仓 `chat_store` 为准；桌宠仅 localStorage 记 `session_id` 并在打开时经 `GET /api/pet/chat/history` 只读还原。
- **失败诚实**：上游不可达/HTTP 错误/SSE `error` 事件 → 助手气泡显示「发送失败：<中文原因>」，不造回复、不自动重试。`chat_body` 优先取 `event.error or event.message`（修复此前 `model_not_configured` 被吞成「错误」）；`chat_client.zhChatError` 将 `model_not_configured` / `model_config_error` / `llm_unavailable` 映射为中文可操作提示（如「尚未配置模型：请在「对话 → 模型设置」填写…」）。`PET_EMBODIMENT=off` → 零上游请求。

## 1. 上游 SSE（compact，母仓 `chat_body.py`）

事件 `data: {json}`：`meta{session_id?,model?}`、`routing{agent_name?,agent_self?,display_text?}`、`governance{event,display_text?}`、`tool_call{tool?}`、`set{kind:"response"|"thinking",content}`、`error{message}`、`done{session_id?,response?,model?}`。

## 2. 桌宠本机端点

`POST /api/pet/chat/stream`（过写闸门）：

- 请求：`{ "message": "…", "history": [{"role":"user|assistant","content":"…"}], "session_id": "" }`
- 200：`text/event-stream; charset=utf-8`，**原样透传**母仓 compact SSE；客户端重置连接/关闭时销毁上游。
- 400：`{ok:false, state:"connected"|"unavailable", reason:"empty_message|message_too_long|invalid_session_id|invalid_json"}`
- 502：`{ok:false, state:"unavailable", reason:"unreachable|http_<code>", detail?}`
- 503：`{ok:false, state:"disabled", reason:"embodiment_disabled"}`

`GET /api/pet/chat/history?session_id=<id>`（只读，不过写闸门）：

- 校验 `session_id`（空或同白名单）；代理母仓 `GET /api/chat/history`（空 session_id 取最近会话列表，带 session_id 取该会话消息）。
- 503 `{ok:false, state:"disabled", reason:"embodiment_disabled"}`；502 `{ok:false, state:"unavailable", reason:"unreachable|http_<code>"}`。

## 3. 呈现与交互（`apps/pet/public/index.html` + `chat_client.js` + `chat.css`）

- **入口**：左栏 rail「对话」按钮 + 托盘「对话（硅炁）」；不再有独立「模型」左栏入口。
- **外壳**：`#chat-panel`（全屏对齐层，仅在 `.open` 时显示）+ `.chat-card` 卡片（标题「💬 对话」+ 状态胶囊「已连硅炁 / 未连接硅炁 / 具身模式已关闭」+ 模型状态芯片 `#model-state-chip` +「模型设置」开关 `#chat-model-toggle` + 关闭）；顶部常驻成本/副作用说明；卡片内挂原客户端 DOM `#dws-chat-panel`（空态「和硅炁聊聊」/ `#dws-chat-messages` / `.dws-chat-composer` 输入区）；模型设置内嵌在 `#chat-model-settings`（可折叠，未配置时自动展开）。
- **原客户端复用**：发送 → `POST /api/pet/chat/stream`（compact SSE）；`set kind=response` 经 marked+DOMPurify（缺失回退自研 Markdown）渲染进 `.dws-reply-body`；`kind=thinking` 折叠块；`tool_call` 动作行；`governance`/`routing` 状态条；`done` 持久化 `session_id`；失败气泡 `.dws-chat-bubble.is-error`。
- **角色标签**：用户「你」/ 助手「硅炁」/ 系统「系统」。
- **历史会话**：打开时若存在 `session_id`，经 `GET /api/pet/chat/history` 只读还原；`history` 只回传前轮（不重复当前消息）。
- **品牌与中文**：界面可见文本统一「硅炁」（不出现 siqqis / 硅炁）；枚举与摘要中的英文词（如 `Spot-check / skip / high`）由前端映射为中文（「代码抽检 / 跳过 / 置信度高」）。
- **皮肤冲突修复**：`skins/maid-atelier/skin.css` 的旧 `#chat-panel` 整层定位/描边规则改为只作用于 `.chat-card`，不再在聊天卡片背后画出一层「伪聊天窗」。
- **模型配置（内联合并）**：面板打开/轮询时读本机 `/api/pet/model-config`；未配置时自动展开 `#chat-model-settings`、显示 `#chat-model-hint` 提示条 +「去配置模型」按钮（点击在对话面板内展开并聚焦 API Key 输入，不再跳转独立面板）、禁用输入框与发送按钮（自然无法对话）；配置成功后面板内保存、折叠设置并恢复输入；清除配置后重新展开并禁用发送。`#chat-model-settings` 包含 API Key/模型名/接口地址/Provider/保存/清除与状态行，后端 `/api/pet/model-config` 与 `engine/data/model_config.json` 不变。
- **状态胶囊**：随 15s 具身轮询顶层 `state` 更新；不额外发请求。
- **归属**：`#chat-panel` 纳入点击穿透交互区、Esc、外点保持、`closeOtherPanels` 互斥；`window.siqqisPet.openChat/closeChat` 驱动外层，内层打开/关闭由 `#dws-chat-btn/#dws-chat-close` 触发。

## 4. 验收门

| 门 | 命令 | 覆盖 |
|---|---|---|
| 桥契约单测 | `node --test test/embodiment_chat.test.js` | `buildChatPayload`：合法/trim/历史净化与截断/空消息/超长/非法 session_id/坏 history |
| 真机具身门 | `npm run test:chat` | Electron + mock SSE（16 PASS）：写闸门 403、参数 400、原客户端打开/发送/Markdown 流式渲染/历史回传/session 复用、可见品牌为「硅炁」、SSE error 失败诚实、未配置模型中文错误 + 内嵌「模型设置」自动展开 + 输入/发送禁用 + 「去配置模型」面板内展开、不可达中文文案、关闭零请求 |
| 静态门 | `npm run verify` | index 含原客户端 DOM/脚本/样式接线；`chat_client.js` 走 `/api/pet/chat/*` 且无旧上游直连；后端路由含 history 且排在 catch-all 前 |
| 全量门 | `npm run test:ui` + W1–W5/W7/W8 真机回归 | 既有门不回归 |

## 5. 回滚

`PET_EMBODIMENT=off` → 503 disabled 零请求；对话仍为唯一有模型调用成本的波次：无自动触发、无自动重试、有界入参与 45s 空闲 watchdog。若需回退 W9：git 恢复 W6 简版面板与 index 对应块；`chat_client.js/chat.css` 可随附删除。
