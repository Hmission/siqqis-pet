# 硅炁桌宠 = siqqis 具身 · 能力回归路线图（Embodiment Capabilities Roadmap）

> 定位：桌宠是 siqqis 的**具身**（身体/窗口），能力真源在本仓 `engine/`（单发行包 0.5.x 起；原「母仓」为历史语境）。
>
> **0.6.1 现役口径**：单发行包（桌宠壳 + 内嵌 `siqqis-core` 8899，47 路由）；W0–W9 中提到的 8099 思考链/母仓真源为当时快照；0.5.x 新增 W3-a/b/c 三支柱——[项目 · 连仓](EMBODIMENT_PROJECTS_CONTRACT.md)、[跨项目记忆](EMBODIMENT_MEMORY_CONTRACT.md)、[知识图谱](EMBODIMENT_KNOWLEDGE_GRAPH_CONTRACT.md)；0.6.1 起三支柱 + 攻性防壁均支持完整交互生命周期，盘点见 [PET_INTERACTION_AUDIT](PET_INTERACTION_AUDIT.md)。
> 1.0 为发行瘦身回滚的能力，按本路线图**一波一冻结契约、V1 一次成型**依次接回；每波独立验收门，可单独回滚。
> 总原则：**不复制真源**（不在桌宠建第二收件箱/第二记忆/第二任务表）、**三态诚实**（connected / unavailable / disabled，未知为 null 不报 0）、**可选连接**（`PET_EMBODIMENT=off` 时行为=1.0，离线三能力零回归）。

## 0. 具身桥（W0，已落地 84e429e）

`apps/pet/embodiment/embodiment_bridge.js` 经本机回环消费母仓 HTTP；主进程暴露 `/api/pet/*`，渲染层只读本机端点。

| 环境变量 | 默认 | 语义 |
|---|---|---|
| `PET_EMBODIMENT` | `auto` | `off`/`0`/`false`/`disabled` 关闭（零请求） |
| `SIQQIS_CORE_URL` | `http://127.0.0.1:8899` | 母仓 siqqis HTTP 基址 |
| `PET_EMBODIMENT_TIMEOUT_MS` | `1500` | 单次上游超时 |

写操作统一走写闸门：同源 `Origin` + `Content-Type: application/json` + `x-pet-token`。`GET /api/pet/embodiment` 为能力聚合快照（`siqqis.pet.embodiment.v1`），`capabilities` 随波次扩展。

## 1. 波次总表

| 波 | 能力 | 母仓真源（只读消费） | 桌宠呈现 | 状态 |
|---|---|---|---|---|
| W0 | 具身桥地基 | — | 连接三态 / 能力聚合快照 | ✅ 已落地（84e429e） |
| W1 | 收件箱 / 邮件（读/已读/归档恢复/SSE） | `/api/siqqis/outbox*`（含 `/stream`） | 左栏「邮件」+未读徽章 + 粉色信纸面板 | ✅ 已落地（84e429e）· [契约](EMBODIMENT_INBOX_CONTRACT.md) |
| **W2** | **体征 / 治理态势** | `/api/siqqis/skyeye`、`/api/siqqis/vitals` | **W8 收口**：大面板撤下 → 状态胶囊一句话（治理分/失败数/心跳）+ `/api/pet/situation` 退役 | ✅ 已落地 → W8 收口 · [契约](EMBODIMENT_SITUATION_CONTRACT.md) |
| **W3** | **待办 / 审批（演化待决策）** | `/api/siqqis/evolution/pending`、`accept/{id}` / `reject/{id}` | 左栏「待办」+计数徽章 + 面板（两段式确认 接受/拒绝） | ✅ 本轮落地 · [契约](EMBODIMENT_TODOS_CONTRACT.md) |
| **W4** | **记忆 / 会话（只读）** | `/api/siqqis/session-memory` + `/api/siqqis/mind-full` | **W8 撤下**（内部自省，留 8899 控制台）：rail/面板/路由/桥函数四件同删 | ⛔ W8 撤回 · [契约](EMBODIMENT_MIND_CONTRACT.md) |
| **W5** | **治理交互 · 复盘（演化闭环，只读）** | `/api/siqqis/evolution/loop-status` + `/evolution/stats` + `/evolution-timeline` | **W8 撤下**（治理记账，留 8899 控制台）：rail/面板/路由/桥函数四件同删 | ⛔ W8 撤回 · [契约](EMBODIMENT_EVOLUTION_CONTRACT.md) |
| **W6** | **对话 / 指令（受控）** | `POST /api/siqqis/chat/stream`（compact SSE，经 core 思考链；原 8099 为历史） | 左栏「对话」+ 面板（流式回复/状态行/停止/成本告知） | ✅ 本轮落地 · [契约](EMBODIMENT_CHAT_CONTRACT.md) |
| **W7** | **成长（只读）/ 共振（未就绪）** | 成长：`/api/siqqis/observation` 的 `growth` 通道（`/api/siqqis/growth` 已退役）；共振：siqqis 侧无 HTTP 真源 | **W8 精简**：只留成长摘要 / 技能树总分 / 思维节点；上下文增益·演化·共振不再展示 | ✅ 已落地 → W8 精简 · [契约](EMBODIMENT_GROWTH_CONTRACT.md) |
| **W8** | **暴露面收口 + 攻性防壁**（原「家门防壁」） | `GET /api/siqqis/firewall/situation`（`siqqis_core.firewall.situation.v1`） | 具身 5 入口（待办/邮件/对话/防壁/成长精简）+ 状态胶囊；撤下记忆/复盘/态势大面板 | ✅ W8 落地 → 0.6.1 升交互版 · [契约](EMBODIMENT_HOME_GUARD_CONTRACT.md) |
| **W9** | **品牌统一 + 中文映射 + 复用原聊天客户端** | 同 W1–W8 + `GET /api/chat/history` | 可见品牌统一「硅炁」；待办摘要等英文词前端中文化；对话恢复原 `chat_client.js/chat.css`（单层卡片，修皮肤旧规则双层） | ✅ 本轮落地 · [契约](EMBODIMENT_CHAT_CONTRACT.md) |
| **W10** | **攻性防壁交互控制面 + 面板全生命周期 + 交互盘点**（0.6.1） | `/api/siqqis/firewall/control/{status,confirm,apply}`、`/api/siqqis/subrepos/{register,remove}`、`/api/siqqis/memory/{update,delete}`、`/api/siqqis/kg/node` | 左栏「家门」→「防壁」、详情卡→「攻性防壁」；SVG 布防图谱/档位/核级开关/二次确认；项目登记+移除；记忆编辑+软删；知识节点详情+邻居跳转 | ✅ 0.6.1 本轮落地 · [防壁契约](EMBODIMENT_HOME_GUARD_CONTRACT.md) · [盘点](PET_INTERACTION_AUDIT.md) |
| **W11** | **防壁 P0：默认档位澄清 + 配置隔离 + Eggshell 真挂载 + Detector 巡检 + 五态自检**（0.6.1） | `firewall/mount.py`、`firewall/paths.py`、`arsenal_toggle.reset_defaults`、`situation.{boundary,offensive_*,capabilities}`、`control.{checks,recent_actions}` | 边界盾与攻性 7 项分组；出厂攻性全关/边界影子开；种子只读+运行期覆盖；六形态真实中间件；探测器调度巡检；图谱五态明细+自检 6 项+审计+恢复出厂 | ✅ 0.6.1 P0 落地 · [防壁契约](EMBODIMENT_HOME_GUARD_CONTRACT.md) · [盘点](PET_INTERACTION_AUDIT.md) |
| **W12** | **侧边栏治理 + 生命周期总览**（0.6.1） | `GET /api/siqqis/knowledge/overview`、`GET /api/pet/knowledge/overview`、`#knowledge-panel` 三 tab | 对话内嵌模型（未配置自动展开+禁用发送）；知识合并记忆/图谱 + 总览图形化（记忆池/图谱/生命周期流/治理健康）；AI 工坊→工坊；左栏四组排序（13→11 入口） | ✅ 0.6.1 落地 · [总览契约](EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT.md) · [盘点](PET_INTERACTION_AUDIT.md) |

## 2. 每波交付模板（缺一不算完成）

1. **文档先行**：本路线图更新 + 该波契约文档（冻结 schema / 三态 / 端点 / 交互 / 门 / 回滚）。
2. **桥模块**：`embodiment_bridge.js` 新增能力函数（三态诚实，字段级缺测为 null，失败带 reason）。
3. **主进程**：`/api/pet/<capability>*` 路由（必须排在 `/api/` catch-all 之前；写操作走写闸门）。
4. **渲染层**：显式消费入口（rail / 托盘）+ 面板/气泡 + 交互；未知/不可达必须有诚实文案。
5. **门**：`node --test` 契约单测 + `npm run verify` + Electron 真机门（mock 母仓）+ `npm run test:ui` 不回归。
6. **治理收尾**：精确路径提交；母仓若因本波引入写者/新产物，必须登记 `SHARED_ARTIFACT_SINKS` 等治理清单。

### 3.9 第十一波（0.6.1）：攻性防壁交互 + 面板全生命周期 + 交互盘点（2026-12-26）

- [x] 核心控制面：`firewall_router` 令牌本地 0600 按需生成（env `SIQQIS_FIREWALL_ADMIN_TOKEN` 优先）+ `ensure_admin_token/_control_status`；`tests/test_firewall_control.py` 全动作/双闸/401/422/409 隔离测试
- [x] 数据面补齐：`/api/siqqis/subrepos/{register,remove}`、`/api/siqqis/memory/{update,delete}`、桥 `registerProject/removeProject/memoryUpdate/memoryDelete/getKgNode/controlFirewall`，core 路由 27→34
- [x] 桌宠主进程：写闸门新增 `/api/pet/firewall/control`、`/api/pet/projects/{add,remove}`、`/api/pet/memory/{update,delete}`、`/api/pet/kg/node`（全部排在 `/api/` catch-all 之前）
- [x] 前端：家门→防壁 / 详情卡→攻性防壁；攻性防壁面板重做为 SVG 布防图谱 + 档位步进 + 核级开关 + 二次确认条 + 状态行；项目表单登记/两次点击移除；记忆编辑预填/更新/两次点击删除；知识节点详情/入出边/邻居跳转；修复记忆操作按钮恒灰
- [x] 文档与门：`PET_INTERACTION_AUDIT.md` 全量盘点；四份契约 + CORE_RUNTIME + SINGLE_RELEASE_PACKAGE + install/README/quickstart + organ_manifest 同步；`test:panels` 真机门 + `test:home-guard` 升交互版 + `test:ui` B5d + verify 新路由/needle

### 3.10 第十二波（0.6.1 P0）：防壁真实化——默认档位 / 配置隔离 / Eggshell 挂载 / Detector 巡检 / 五态自检（2026-12-27）

- [x] 默认档位：种子仅 `eggshell.enabled: true`（shadow 影子 + 安全头 enforce），攻性 7 项 OFF；`offensive_configured_*` 单独聚合；前端「边界盾 · Eggshell」+ 攻性 7 节点分组
- [x] 配置隔离：`paths.py` 三出口；`arsenal_toggle` 写 `arsenal.runtime.yaml`（原子）；seed 只读；`reset_defaults` 删覆盖+清信号
- [x] Eggshell 真挂载：`mount.py` 动态子类中间件（`SIQQIS_EGGSHELL=off` 门控、0600 CSRF 密钥自动生成）；`serve.py` 注入真实 `firewall_runtime_state`
- [x] Detector 巡检：`core_scheduler` 每周期 `detector.py --scan --json` → `latest_verdict.json`/`attack_log.jsonl` + `entry.firewall_detector`
- [x] 面板五态/自检/审计：图谱五态明细 8 行、控制台恢复出厂按钮、自检 6 项与最近 10 条审计；桥白名单透传
- [x] 测试与实机：`tests/test_firewall_runtime.py`（4）+ `test_core_digest` detector 断言；`test:home-guard` 24 PASS；经桌宠写闸门实测 deploy→deploy_full→reset_defaults（seed 不变）

### 3.11 第十三波（0.6.1 P1）：攻性武器真挂载 + 敲门审计 + 诚实外沿（2026-12-27）

- [x] 瓮城 Honeytrap：`/api/honey/{free-login,admin/probe,bait}` 始终挂载（关闭 404、开启假响应），路由契约 34→37 同步测试/preflight/invariants；触陷写 `honey_trap_catches.jsonl` + `attack_log.jsonl (honey_triggered)`
- [x] 语义守卫：`PromptBombFooterMiddleware` 挂载（`semantic_guard ∧ honeytrap` 才加标头）；端点仅在该开关下嵌入提示词弹头
- [x] 伪装层：新增 `firewall/deception.py`（不依赖缺失 human_review）：伪装头 + 假漏洞诱饵页 + `banner_served` 审计；`mount.py` 顺序 Eggshell 最外层 / Deception / PromptBomb / 路由
- [x] 热切换：config / `master_off.signal` / `SIQQIS_HONEY_TRAPS=off` / `teardown` 每请求即时生效；`SIQQIS_EGGSHELL=off` 仅熄边界盾
- [x] 敲门审计：`stranger_attempts` 增 `by_type`/`recent_events`/`latest_event_ts`；桥透传；面板敲门记录来源分布+最近明细，控制台审计区最近敲门审计；`runtime_mount` 自检要求 7 核心挂载
- [x] 诚实外沿：面板文案「仅服务本机环回；外沿（nginx/frpc）未观测，不宣称公网防护」；`immune_learner` 未挂载（deploy_full 后运行确认 6/7）
- [x] 测试与实机：`tests/test_firewall_runtime.py` 扩至 8 项（86 OK）；`test:home-guard` 24 PASS；实机无害环回探针证据 `single_release_0.6.1_p1_runtime_live.json`（探针日志已还原）

### 3.8 第十波：W9 品牌统一 + 中文映射 + 复用原聊天客户端（2026-12-23）

- [x] 品牌统一：桌宠前端可见文本 `硅炁 → 硅炁`（状态胶囊/芯片/空态/提示/托盘/角色标签），页面无旧称
- [x] 全局中文映射：待办摘要/来源英文词映射（`Spot-check→代码抽检`、`skip→跳过`、`high→高`、`spot_check_trace→代码抽检`、`total_drifts→共 N 处漂移` 等）；成长 `no_data_yet` 映射
- [x] 聊天窗双层根因：`skins/maid-atelier/skin.css` 旧 `#chat-panel` 整层定位/描边规则作用于新全屏对齐层 → 改为只作用 `.chat-card`
- [x] 复用原聊天：从历史恢复 `apps/pet/public/chat_client.js` + `chat.css`，改接 `/api/pet/chat/stream`（带 `x-pet-token`）+ 新增 `GET /api/pet/chat/history` 只读代理；只走 compact SSE；`history` 只带前轮；失败文案中文
- [x] 门：`test/chat_embodiment.check.mjs` 改按原客户端 DOM/流程；`todos` 真机门加中文映射断言；各门品牌文案同步；`verify` 增查原客户端接线与无旧上游直连；`chat.css`/`chat_client.js` 入册
- [x] 真机截图核对：聊天卡单层（无背景伪窗）、待办显示「代码抽检：跳过，置信度高，涉及 1 个文件」
- [x] 全门回归 + 精确提交 + 9D 记忆 + `agent_router return` 闭环

### 3.7 第九波：W8 暴露面收口 + 攻性防壁（2026-12-23）

- [x] 依据 `UI_EXPOSURE_AUDIT.md` §5 执行：具身入口收口为 **待办 / 邮件 / 对话 / 攻性防壁（0.6.1 更名防壁）/ 成长（精简）**，态势压成状态胶囊一句话
- [x] 新写 `EMBODIMENT_HOME_GUARD_CONTRACT.md`（`siqqis.pet.home_guard.v1` + 空/缺测/null 不补 0 + 回滚），路线图 / 审计 / INDEX / CHANGELOG 同步
- [x] `embodiment_bridge.js`：新增 `getHomeGuard()` + `HOME_GUARD_SCHEMA`；`getSnapshot().capabilities` = inbox/situation/todos/growth/home_guard；删 `getMind/getEvolution` 及 schema
- [x] `main.js`：新增 `GET /api/pet/home-guard`；删 `GET /api/pet/{situation,mind,evolution}`；托盘删三项加「攻性防壁」（0.6.1 更名）；`interactiveSelector` 更新
- [x] `index.html`：rail 重排为 待办/邮件/对话/防壁/成长；新增 `#dw-capsule` 状态胶囊 + `#homeguard-panel` 三块（0.6.1 升交互版）；撤下 W2 大面板/W4 记忆/W5 复盘（DOM+CSS+JS+托盘四件同删）；成长精简为 3 块；`ZH_TEXT` 补 `posture/data_quality/verdict/reason`
- [x] 门：`test/embodiment_home_guard.test.js` + `test/home_guard_embodiment.check.mjs`；重写 `test/situation_embodiment.check.mjs`（胶囊收口）；更新 `test/growth_embodiment.check.mjs`（三分块）；删 4 个旧测试；`scripts/verify.mjs` 加负向回潮守卫（旧 rail/panel 出现即红）
- [x] 真机/全门回归 + 精确提交 + 9D 记忆 + `agent_router return` 闭环

### 3.6 收尾验证：全量门禁回归（2026-12-23）

- **1.0 全门实跑**：`npm run verify` PASS；`npm run test:status` 六条行为断言全过；`npm run test:petpack` 全部通过；`npm run test:pack-persist` 全部通过；`npm run test:idle-perf` 全部通过；`npm run e2e:clean-boot` 全部通过；`npm run test:ui` 全部通过；`npm run doctor` PASS（fails=0 warns=0）。
- **具身桥各波门**：单测 47 passed（bridge/situation/todos/mind/evolution/chat/growth 等）；真机门 `test:inbox` 13 / `test:situation` 9 / `test:todos` 13 / `test:mind` 8 / `test:evolution` 8 / `test:chat` 12 / `test:growth` 8 断言 PASS。
- **结论**：W0–W7 接入后 1.0 原有行为门零回归；`social/`（本仓内） 复核为纯客户端库（无服务端/HTTP、无在役数据源）→ 共振仍如实标「未就绪」，待 siqqis 侧提供接口再开子波次。

### 3.5 第八波：W7 成长 / 共振（2026-12-23）

- [x] 核 siqqis 侧真源：`/api/siqqis/growth` 已退役（零消费）；在役真源 = `/api/siqqis/observation` 的 `growth` 通道；`social/`（本仓内） 为客户端库无 HTTP 接口 → 共振如实标「未就绪」
- [x] 新写 `EMBODIMENT_GROWTH_CONTRACT.md`（`siqqis.pet.growth.v1` + 缺测/空态诚实 + 共振未就绪说明），更新路线图 / INDEX / CHANGELOG
- [x] `embodiment_bridge.js`：`getGrowth()`（observation→growth 通道归一）+ `getSnapshot().capabilities.growth`
- [x] `main.js`：`GET /api/pet/growth` + 托盘「成长（siqqis）」
- [x] `index.html`：左栏「成长」+ 面板（技能树/思维框架/上下文增益/演化/通道状态/共振未就绪说明）
- [x] 门：`test/embodiment_growth.test.js` + `test/growth_embodiment.check.mjs` + verify/test:ui/W1–W6 回归
- [x] 真机只读对表：`/api/pet/growth` 与母仓 observation.growth 一致
- [x] 精确提交 + 9D 记忆 + `agent_router return` 闭环

### 3.4 第七波：W6 对话 / 指令（2026-12-23）

- [x] 核清语义：`/api/siqqis/chat/stream` compact SSE（meta/routing/governance/tool_call/set/error/done）→ 经 core 思考链（会调模型/专工/工具）；8099 为历史架构
- [x] 安全边界冻结进契约：写闸门 + 仅显式发送 + 可中止 + 长度/历史/session_id 限额 + 成本告知 + 失败诚实 + 不落第二份历史
- [x] 新写 `EMBODIMENT_CHAT_CONTRACT.md`，更新路线图 / INDEX / CHANGELOG
- [x] `embodiment_bridge.js`：`buildChatPayload()`（校验+净化）；`main.js`：`POST /api/pet/chat/stream` SSE 代理 + 托盘入口
- [x] `index.html`：左栏「对话」+ 面板（消息气泡/状态行/输入/发送/停止/成本说明）
- [x] 门：`test/embodiment_chat.test.js` + `test/chat_embodiment.check.mjs` + verify/test:ui/W1–W5 回归
- [x] 真机只读探测：只用无害消息确认流式链路可用（或仅以 mock 验证，真机不触发重任务）
- [x] 精确提交 + 9D 记忆 + `agent_router return` 闭环

### 3.3 第六波：W5 治理交互 · 复盘（2026-12-23）

- [x] 核母仓真源：母仓无独立 feedback/retrospect HTTP 端点 → 取演化复盘三件套（loop-status / stats / evolution-timeline），全程只读
- [x] 新写 `EMBODIMENT_EVOLUTION_CONTRACT.md`（`siqqis.pet.evolution.v1` + 字段级降级 + 回滚），更新路线图 / INDEX / CHANGELOG
- [x] `embodiment_bridge.js`：`getEvolution()`（三路并发归一）+ `getSnapshot().capabilities.evolution`
- [x] `main.js`：`GET /api/pet/evolution` + 托盘「复盘（演化闭环）」
- [x] `index.html`：左栏「复盘」+ 面板（闭环健康 / 演化统计 / 近期时间线）
- [x] 门：`test/embodiment_evolution.test.js` + `test/evolution_embodiment.check.mjs` + verify/test:ui/W1–W4 回归
- [x] 真机只读对表：`/api/pet/evolution` 与母仓 loop/stats/timeline 一致
- [x] 精确提交 + 9D 记忆 + `agent_router return` 闭环

### 3.2 第五波：W4 记忆 / 会话（2026-12-23）

- [x] 核母仓真源：`session-memory`（今日会话日志，空态 `no_data_yet` 正常）+ `mind-full`（承诺/漂移/并行会话/上下文利用）；全程只读
- [x] 新写 `EMBODIMENT_MIND_CONTRACT.md`（`siqqis.pet.mind.v1` + 字段级降级 + 诚实缺测），更新路线图 / INDEX / CHANGELOG
- [x] `embodiment_bridge.js`：`getMind()`（双路并发归一，主源 mind-full，session 可降级）+ `getSnapshot().capabilities.mind`
- [x] `main.js`：`GET /api/pet/mind` + 托盘「记忆（会话与心智）」
- [x] `index.html`：左栏「记忆」+ 面板（今日会话/待兑现承诺/身份漂移/并行会话/上下文利用/MR 违规）
- [x] 门：`test/embodiment_mind.test.js` + `test/mind_embodiment.check.mjs`（Electron + mock）+ verify/test:ui 回归
- [x] 真机只读对表：`/api/pet/mind` 与母仓 `session-memory` + `mind-full` 一致（不对真实数据做任何写）
- [x] 精确提交 + 9D 记忆 + `agent_router return` 闭环

### 3.1 第四波：W3 待办 / 审批（2026-12-23）

- [x] 读清母仓语义：`accept` 仅置 `accepted`（不自动执行，仍需 `--apply`）；`reject` 置 `rejected`；仅本机回环
- [x] 新写 `EMBODIMENT_TODOS_CONTRACT.md`（`siqqis.pet.todos.v1` + 写操作两段式确认 + 回滚），更新路线图 / INDEX / CHANGELOG
- [x] `embodiment_bridge.js`：`getTodos()` 归一、`decideSuggestion(id, action)`（id 白名单校验）、`getSnapshot().capabilities.todos`
- [x] `main.js`：`GET /api/pet/todos`、`POST /api/pet/todos/decide`（写闸门）+ 托盘「待办（演化待决策）」
- [x] `index.html`：左栏「待办」+ 琥珀计数徽章 + 面板（summary/decision_label/recommendation；接受/拒绝→确认条→确认；失败保留）
- [x] 门：`test/embodiment_todos.test.js` + `test/todos_embodiment.check.mjs`（Electron + mock，含不可达/关闭零请求）+ verify/test:ui
- [x] 真机只读探测：/api/pet/todos pending_count 与母仓 `/evolution/pending` 一致（不对真实建议做任何写）
- [x] 精确提交 + 9D 记忆 + `agent_router return` 闭环

## 3. 长链执行清单（2026-12-23 第三波）

- [x] 读路线图/契约（W0+W1 已落）、核对母仓 siqqis 可用端点与响应形状（skyeye 7ms / vitals 48ms）
- [x] 新写 `EMBODIMENT_CAPABILITIES_ROADMAP.md` + `EMBODIMENT_SITUATION_CONTRACT.md`，更新 `INDEX.md` / `CHANGELOG.md` / W1 契约快照说明
- [x] `embodiment_bridge.js` 增 `getSituation()` 与 `getSnapshot().capabilities.situation`
- [x] `main.js` 增 `GET /api/pet/situation` + 写闸门/路由顺序不破
- [x] `index.html` 增左栏「态势」入口 + 态势面板（治理分/九链/体征/守护/热点/专工待办）+ 刷新轮询
- [x] 单测 `embodiment_bridge.test.js` 补 situation 用例；Electron 真机门 `test/situation_embodiment.check.mjs`（mock 母仓）
- [x] 母仓治理债：`utils/writer_liveness.py` 登记 `agent_inbox_utils.py::_resolve_king_outbox_by_dedup_key`（W1 消警写者）并复跑 `shared_artifact_sinks` 复核
- [x] 全门：`npm test` / `npm run verify` / `npm run test:inbox` / `npm run test:situation` / `npm run test:ui` + 真机连 8899 读数对表
- [x] 精确提交（桌宠仓 + 母仓各自 scoped commit）+ 9D 记忆 + `agent_router return` 闭环

## 4. 全局风险与回滚

- `PET_EMBODIMENT=off` → 所有具身端点 `disabled` 零上游请求；页面徽章/小标隐藏、面板诚实写「具身模式已关闭」，1.0 三能力不变。
- 桥模块与端点均为新增段，不改 1.0 状态/衣橱/工坊路径。
- 母仓端点缺失/变更 → 该能力 `unavailable(reason)`，不崩溃、不降级成假 0；面板显示原因。
- 未来写操作（W3/W5/W6）必须先冻结授权/确认语义并走写闸门，禁止未经理解的自动提交。
