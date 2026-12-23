# 具身桥 · 对话 / 指令契约（W6）

> 波次：W6（见 [EMBODIMENT_CAPABILITIES_ROADMAP](EMBODIMENT_CAPABILITIES_ROADMAP.md)）。
> 目标：把 dawangshan 对话（模型 + 门禁/路由/工具链）以**受控**方式接回桌宠。1.0 曾删聊天面（死控件），本轮按安全边界重新设计。

## 0. 安全边界（先于实现冻结）

- **唯一上游**：`POST {PET_DAWANGSHAN_URL}/api/dawangshan/chat/stream`（compact SSE）；桌宠不直连模型/8099。
- **写闸门**：`POST /api/pet/chat/stream` 必须同源 `Origin` + `Content-Type: application/json` + `x-pet-token`（同 W1–W3 写闸门）。
- **仅显式发送**：只有用户点击「发送」或输入框 Enter 才发起请求；面板打开/轮询/启动绝不自动调用。
- **有界**：`message` 非空且 ≤ 4000 字；`history` 最多 24 条（仅 `role∈{user,assistant}`，每条 content ≤ 4000）；`session_id` 为空或匹配 `^[A-Za-z0-9_.:-]{1,80}$`（防路径注入）。超限/非法 → 400 `{ok:false, reason:"empty_message|message_too_long|invalid_session_id"}`，不发上游。
- **可中止**：渲染层「停止」/关闭面板 → abort → 主进程销毁上游连接；上游超时 330s。
- **成本/副作用告知**：面板顶部常驻说明「发送会调用 dawangshan 思考链（模型/专工），可能产生模型费用或触发任务」。
- **不落第二份聊天历史**：桌宠内存仅保留本次会话最近 12 条（供 `history` 回传）；持久化只走母仓 chat_store（由母仓 `chat/stream` 负责）。`PET_EMBODIMENT=off` → 零请求。
- **失败诚实**：上游不可达/HTTP 错误/SSE `error` 事件 → 助手气泡显示「发送失败：<reason>」，不造回复、不重试。

## 1. 上游 SSE（compact，母仓 `chat_body.py`）

事件 `data: {json}`：`meta{session_id?,model?}`、`routing{agent_name?,agent_self?,display_text?}`、`governance{event,display_text?}`、`tool_call{tool?}`、`set{kind:"response"|"thinking",content}`、`error{message}`、`done{session_id?,response?,model?}`。

## 2. 桌宠本机端点

`POST /api/pet/chat/stream`（过写闸门）：

- 请求：`{ "message": "…", "history": [{"role":"user|assistant","content":"…"}], "session_id": "" }`
- 200：`text/event-stream; charset=utf-8`，**原样透传**母仓 compact SSE；客户端重置连接/关闭时销毁上游。
- 400：`{ok:false, state:"connected"|"unavailable", reason:"empty_message|message_too_long|invalid_session_id|invalid_json"}`
- 502：`{ok:false, state:"unavailable", reason:"unreachable|http_<code>", detail?}`
- 503：`{ok:false, state:"disabled", reason:"embodiment_disabled"}`

无独立 GET 列表端点：会话历史以母仓返回为准，桌宠不新增持久化。

## 3. 呈现与交互（`apps/pet/public/index.html`）

- **入口**：左栏 rail「对话」按钮 + 托盘「对话（大王山）」。
- **面板**：标题「💬 对话」+ 状态胶囊（已连/未连接/已关闭）+ 关闭；顶部常驻成本/副作用说明；消息列表（用户/大王山气泡，助手回复按 marked+DOMPurify 渲染、不可用回退纯文本）；状态行（连接中/在岗 xx/流程 xx/工具 xx/思考中/完成/已停止/失败）；输入框（maxlength 4000，Enter 发送，Shift+Enter 换行）+「发送」+（流中显示）「停止」。
- **状态机**：发送中禁用发送并显示停止；点击停止 abort → 气泡「（已停止）」；失败气泡带原因；成功后把本轮 user/assistant 追加进 `history`（截 12 条）并记住 `session_id`。
- **状态胶囊**：随 15s 具身轮询顶层 `state` 更新（connected/unavailable/disabled）。
- **归属**：`#chat-panel` 纳入点击穿透交互区、Esc、外点保持、`closeOtherPanels` 互斥；关闭面板时中止流。

## 4. 验收门

| 门 | 命令 | 覆盖 |
|---|---|---|
| 桥契约单测 | `node --test test/embodiment_chat.test.js` | `buildChatPayload`：合法/trim/历史净化与截断/空消息/超长/非法 session_id/坏 history |
| 真机具身门 | `npm run test:chat` | Electron + mock SSE：写闸门 403、参数 400、面板发送/流式渲染/历史回传/session 复用、SSE error 失败诚实、不可达/关闭零请求 |
| 全量门 | `npm run verify` + `npm run test:ui` + W1–W5 真机回归 | 新文件/路由/DOM 入册 + 既有门不回归 |

## 5. 回滚

`PET_EMBODIMENT=off` → 503 disabled 零请求；W6 为新增块（`buildChatPayload`、`/api/pet/chat/stream`、对话面板），不影响 W1–W5 与 1.0 三能力。聊天为唯一有模型调用成本的波次：无自动触发、无自动重试、可随时中止。
