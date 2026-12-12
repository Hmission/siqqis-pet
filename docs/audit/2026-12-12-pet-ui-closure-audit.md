# 桌宠 V1 · 闭环审计报告（2026-12-12 · 本窗口视角）

> 审计窗口：本窗（桌宠 UI 统一 P1–P5 + 第二轮收口 + 重启器）
> 范围：**只审骨架与链路，不碰角色渲染资产**（大王正在调）
> 口径：门禁 → 专工 → 6D/星图/KG 三线并查；**只出报告，不动代码**
> 证据基准：`F:\SiqqisPet` HEAD = `9ff781b`；本窗提交 `e29de1b` / `d75747d` / `ed7bea4`

---

## 0. 结论（先看这三句）

1. **本窗规划的 12 项开发，11 项真闭环，1 项只闭环了一半**（通知栈 → 契约/测试没跟上，见 P0-2）。
2. **最要命的不是代码，是门**：`tests/pet` 三份契约测试的靶子还钉在**旧仓** `F:\Cursor\LLM_Local\deploy\siqqis_pet_spike`，所以「61 passed」验的不是我们在卖的东西——**门是绿的，但验错了靶**（P0-1）。
3. 产品面上的「不锋利」集中在两类：**V26/V27 下线只删了 DOM，CSS 与 JS 留着**；**旧对话链路被 `display:none` 藏起来却还在跑**。清这两类，再加一道「死代码门」，链路就干净了。

---

## 1. 本窗交付判定（逐条对证据）

| # | 规划项 | 判定 | 证据 |
|---|---|---|---|
| 1 | 左上胶囊按内容伸缩 | ✅ | `ui_layout` A1：五种文案 + 展开态均不切「脑」 |
| 2 | 皮肤卡 268→204 + 高度收口 | ✅ | A2：宽 204、高 333–426（≤441） |
| 3 | 二级卡片外点收起 | ✅ | A3 真鼠标点击空白 → 全收 |
| 4 | 小宠两档可见 + 15s 粘滞 + 胶囊统一 | ✅ | A4：4 只可见、2 只 `process`/「未活动」、4/4 `.ui-chip` |
| 5 | 小宠画布定尺 + 气泡上移 | ✅ | A5/A5b：`--art-rise` 118px、气泡间隙 3px |
| 6 | 小宠头顶气泡下线 + 本地 tooltip | ✅ | A5：默认 0 个 `.pet-bubble` |
| 7 | 通知栈（3 条/合并/分流/动效） | ⚠️ **半闭环** | 功能全绿（A6/A6b），但**契约 V29 与契约测试仍按旧单气泡写**（P0-2） |
| 8 | 对话窗上移收窄 | ✅ | A8：top 196 / 宽 340 / 不压小宠 |
| 9 | 音效总线 + 8 槽 | ✅ | A9：8 槽就位；`tools/gen_sfx.py` 可复现 |
| 10 | 去卡片投影 | ✅ | B1：8 类卡片 `box-shadow` 全 `none` |
| 11 | 装饰只留深海女仆工坊 | ✅ | B2（非 maid mask 全关）／B3（maid 保留） |
| 12 | 共振补让位 + 记忆下线 | ✅ | B4 让位 133–198px 且归位；B5 入口/面板已移除 |

**与规划有出入的 4 处（如实登记，不算闭环）**

| 偏差 | 说明 | 处置建议 |
|---|---|---|
| 左栏状态区未并入 `.ui-chip` | 计划 §2.3 写「rail-badge 也换」，实际只换了小宠/事件卡/引擎脑 | 要么并成一块芯片，要么在契约里写明 rail 例外 |
| 配饰开关反馈仍走 toast | 计划写「就地 inline」，实现成了 `notify(system)` | 改 inline，或删掉这条计划 |
| 音效开关落在「皮肤卡」 | 计划写「成长卡」 | 以现状为准，改文档 |
| A7「动作零气泡」没进自动化 | 靠删代码 + 人工 grep 判的 | 补一条断言（触发动作前后栈计数不变） |

---

## 2. 债清单（按锋利度排序）

### P0-1 契约测试靶子指错仓：门是绿的，验的是旧代码

- `tests/pet/test_skin_contract.py:8`、`test_motion_contract.py`、`test_character_pipeline.py` 三份都硬编码
  `PET_ROOT = F:\Cursor\LLM_Local\deploy\siqqis_pet_spike`（**旧仓**）。
- 旧仓 `public/index.html` 仍有 `border-radius: 20px 20px 20px 7px`、无 `rail-memory` → 所以
  `python -m pytest tests/pet -q` 报 **61 passed / 5 skipped**（5 个 skip 是旧仓缺 `model.moc3`）。
- 结论：**产品仓 `F:\SiqqisPet` 的 UI 契约没有任何测试覆盖**；今天删掉的记忆面板、改掉的气泡形状，门都看不见。

### P0-2 契约漂移：文档/测试写的还是「旧气泡 + 两入口」

- `2026-12-10-pet-contract-v1.md` V28：左栏应只有 `["rail-growth","rail-skin"]`；实际是 **成长/皮肤/共振 三个**（记忆已删）。
- 同文 V29：角色气泡 `border-radius: 20 20 20 7` + `#bubble::after` 尾巴 + `font: 13.5px`；
  实际 `#bubble` 已是**通知栈容器**（216px / 最多 3 条 / speech 档才有尾巴）。
- `tests/pet/test_skin_contract.py:535-547` 逐字断言上述旧样式 → **一旦把靶子指向新仓必红**。
- 结论：本窗功能闭环了，**契约没闭环**。契约是产品的「锚」，锚不跟船走，下一次改必然踩空。

### P1-1 僵尸代码：V26/V27 下线只删了 DOM

- `index.html` 里 CSS 有、DOM 无（脚本实测 7 个）：`#motion-panel`、`#acc-menu`、`#system-board`(+`-body`/`-toggle`)、`#ai-btn`、`#bubble-scroll`。
- `$()` 取不到（JS 死块 3 个）：`dance-btn`、`motion-btn`、`motion-panel`。
- 未加载但随包发布的文件：`friend_panel.js`(23KB)、`friend_panel.css`(9KB)、`obs_rain.js`(16KB)。

> 这是「产品要锋利不要臃肿」的正面靶子：**不需要兜底，需要删除**。

### P1-2 旧对话链路假死：藏起来了，但还在跑

- `chat.css` 明文：「旧日志与会话列表退役（结构还在，避免旧处理器报错）」——**补丁式兜底**。
- `#chat-log / #chat-sessions / #chat-history-btn` 被 `display:none !important` 永久隐藏；
  但 `sendChatLegacy()`、`appendChatMessage()`、`replayChatSession()`、`startNewChat()` 仍在写这块隐藏 DOM。
- 结果：「会话记录」**入口不存在**，代码却维护着它；`/api/siqqis/chat/*` 也只剩这条死链在用。
- 活的对话是 `chat_client.js`（`/api/chat/history` + `/api/dawangshan/chat*`）。**两套并存 = 必然腐化**。

### P1-3 兜底与开关：产品方案点名要清的三样还在

| 项 | 位置 | 现状 |
|---|---|---|
| `PET_LAB` 产品开关 | `main.js:90`、`start_pet.cmd:13`、**`scripts/restart_pet.ps1:84`（本窗新加）** | 工坊能否出现取决于环境变量 = 产品被开关绑架 |
| `reconcile` 对账补丁 | `main.js:57/332/369/1706/1710` 等 7 处 | 产品方案明写「无 reconcile 补丁」 |
| 硬编码默认主机 | `main.js:371/1725` `process.env.LLM_MONITOR OR http://127.0.0.1:3400` | 兜底默认值，断线与无数据同形 |

> 我自己在重启器里也写了 `PET_LAB=1` —— 这是**本窗新加的兜底痕迹**，应随 PET_LAB 整体退役一起清掉。

### P1-4 母仓指针过期 + 前端不在交付门

- `config/siqqis_pet_limb.json` → `body_revision.commit = 66a97f9`；产品仓实际 `9ff781b`（**落后 5 个提交**）。
  产品升级方案 check 项「`sync_siqqis_pet_limb.py` 资产哈希一致；release 指针可复现」仍未打勾。
- `npm run verify` 只查 `main.js` 接线 + 文件存在 + social 测试；**不跑 `test/ui_layout.check.mjs`**（只挂了 `npm run test:ui`）。

### P2-1 静默异常 35 处 `catch {}`

多为防御性（合理），但一律吞掉会让「断线与无数据同形」——本轮就吃过这个亏（life 404 与真离线长得一样）。
建议：吞可以，**但必须落一个可观测计数**。

### P2-2 命名与结构债

- `#bubble` 已不是气泡而是**通知栈**，id 名与语义脱节。
- `window.__petBubble → showBubble → notify` 三层兼容壳，外部无消费者（桌宠仓 6 处引用全自查、母仓 0 处），属「为兼容而兼容」。

---

## 3. 6D 六面诊断

| 面 | 读数 | 断点 |
|---|---|---|
| **链**（产品链） | 启动→形象→状态→通知→交互→对话→共振→工坊→发布，九段七通 | 对话段「会话记录」假死；发布段「契约门/前端门」未接产品仓 |
| **簇**（代码簇） | 前端单文件 + 皮肤 + 工具链 + 后端路由 | 死 CSS/JS 簇、未加载 WIP 文件簇（3 个 48KB） |
| **面**（用户可见） | 左栏/卡片/气泡/小宠/对话/共振 六面 | 「记录」面缺失；rail 芯片与其它芯片不同族（唯一不统一处） |
| **锚**（契约） | petpack v2 / skin.json / social v1 / visit v1 均稳 | **V28/V29 与代码漂移**；契约测试锚在旧仓 |
| **态**（运行态） | 在线/离线/断流/降级 | `/api/*` 兜底反代把「没这个接口」与「引擎没起来」混成 `engine_upstream_error` |
| **策**（取舍） | 已砍：动作/跳舞/好友入口、记忆、投影、非 maid 装饰 | 未砍：僵尸样式/JS、旧对话链路、PET_LAB、reconcile |

---

## 4. 方案（出报告不动手，确认后按 A→C 走）

### A. 先把门修对（P0，半天）

1. **靶子归位**：`tests/pet/*` 的 `PET_ROOT` 改为 `os.environ.get("SIQQIS_PET_HOME", r"F:\SiqqisPet")`；旧仓只读归档，测试不许再指它。
2. **契约升版**：
   - `2026-12-10-pet-contract-v1.md` 增 **V30（左栏三入口：成长/皮肤/共振）**、**V31（通知栈：216px/3 条/七类/无投影/speech 尾巴）**、**V32（记忆下线：内部能力不外显）**；
   - 同步改 `test_skin_contract.py`：删 `#bubble{border-radius 20 20 20 7}` / `#bubble::after` / `.pet-state` 单点断言，换成「`.toast` 宽 ≤240、栈内 ≤3、`box-shadow:none`、speech 才有尾巴」。
3. **先红后绿**：让测试先在新仓上红，再改断言，不许「因为红了就删测试」。

### B. 砍到锋利（P1，1 天）

| 动作 | 对象 |
|---|---|
| 删 | `#motion-panel`/`#acc-menu`/`#system-board`/`#ai-btn`/`#bubble-scroll` 的 CSS+JS 死块 + `TRANSIENT_PANELS` 里的 `#motion-panel` |
| 删或移出发布包 | `friend_panel.js/.css`、`obs_rain.js`（要留就进 `docs/wip/`，别放 `public/`） |
| 删旧对话链路 | `sendChatLegacy`/`appendChatMessage`/`replayChatSession`/`startNewChat`/`#chat-log`/`#chat-sessions`/`#chat-history-btn` + `/api/siqqis/chat/*` 引用；记录能力由 `chat_client.js` 独占 |
| 去开关 | 删 `PET_LAB`：工坊转正（或由 `/api/engine/capabilities` 决定），`start_pet.cmd` / `restart_pet.ps1` 一起去 |
| 去补丁 | `reconcile` 要么升成契约能力（写明作业对账是产品行为），要么删；`LLM_MONITOR` 默认值改为「必须显式配置，缺了明确报错」 |
| 去兼容壳 | `showBubble` 收成 `notify` 单一出口；`#bubble` 更名 `#toast-stack`（同步契约） |

### C. 加固（P2，半天）

1. **前端入门**：`test/ui_layout.check.mjs` 进 `npm run verify`（或 `package.mjs` 前置），否则它永远只是「顺手跑跑」。
2. **死代码门**：把今天用的两个扫描固化成 `scripts/lint_frontend.mjs`——①CSS 有、DOM 无的 id；②`$("id")` 取不到；③未被 `<script>`/`import` 引用的 `public/*.js`。零依赖、零误报，直接进 verify。
3. **母仓指针**：`siqqis_pet_limb.json` 的 `body_revision.commit` 提交后自动写；或加 `sync_siqqis_pet_limb.py --check` 进 CI。
4. **可观测**：`catch {}` 落计数（`window.__uiErrors` 或通知栈 system 类），保证「断线」与「没数据」不同形。

---

## 5. 需要大王拍板（3 件，其余按上表执行）

1. **会话记录**：① 直接删（推荐，记录交给大窗/控制台）；② 保留并把入口放出来（接到 `chat_client`）。
2. **工坊开关**：① 工坊转正、删 `PET_LAB`（推荐）；② 保留为实验特性，但由能力接口决定，不用环境变量。
3. **旧仓**：① 归档只读、测试改指新仓（推荐）；② 继续双仓并行（不推荐：契约测试会一直验错靶）。

---

## 6. 附：本轮回卷证据（可复跑）

```
python -m pytest tests/pet -q            # 61 passed / 5 skipped —— 但验的是旧仓
npm test                                 # 193/193
npm run verify                           # RESULT PASS（不覆盖前端）
node test/ui_layout.check.mjs            # 30 PASS（本窗 13 项 UI 契约）
```

死代码/死样式扫描（一次性脚本，建议固化为门）：
CSS 有 DOM 无 **7 个 id**；`$()` 取不到 **3 个 id**；`public/` 未被引用 JS **3 个文件**。

---

## 7. 附：审计中撞到的元问题（守卫自身）

本轮 `write` 工具被 `gate-guard` 连续拦 3 次，理由是「门禁会话过期（≈17899s > 3600s）」，
但同轮已用 `agent_router.py gate` 拿到 3 次 `agent_active`（`act-5e80b4ae / act-6b03b230`）。
说明守卫记时用的不是 router 的 gate 状态（疑似读 `route_detail-*.json` 的 mtime），**守卫与 router 的门禁时钟不同源**。
本次按 §3「逃生仅限 hook 自身 bug」用 `AIOS_SKIP_GATE_GUARD=1` 落盘。建议把守卫的时钟锚到 `gate_full_packet.json`。

---

## 8. 执行结果（2026-12-12 晚 · 按大王拍板 A→C）

> 拍板：工坊「保留实验但由能力决定」、旧仓「归档只读 + 测试改指新仓」、范围「全做」。

### 8.1 A 修门（已闭环）

| 动作 | 结果 |
|---|---|
| 契约测试靶子 | `tests/pet/conftest.py` → `scripts/pet/pet_paths.py`（旧仓兜底已删）；三份测试不再硬编码 |
| 改前 / 改后 | 61 passed（**验旧仓**）→ **64 passed / 5 skipped（验产品仓）** |
| 契约升版 | V30 三入口 / V31 通知栈+无投影 / V32 记忆下线 / V33 对话窗上锚定 / **V34 工坊能力化** |
| 旧仓 | `READONLY_ARCHIVED.md` 已落；写入由 `pet-repo-moved-guard.py` 拦截 |

### 8.2 B 砍到锋利（部分闭环）

| 动作 | 结果 |
|---|---|
| 死样式 | 删 **38 条**死选择器（`#motion-panel`/`#acc-menu`/`#system-board`/`#ai-btn`/`#bubble-scroll`/`.acc-item`/`.motion-item`） |
| 死 JS | 删 **161 行**（动作面板 + 跳舞整块）+ `danceMode` 守卫 + 4 处引用 |
| WIP 文件 | `friend_panel.js/.css`、`obs_rain.js` 移出 `public/` → `docs/wip/`（不再随包发布） |
| 通知 | 满栈从「挤掉最旧」改为「排队 + 还有 N 条」，不丢消息、语义与文案一致 |
| 工坊（V34） | `/api/workshop/*` 常驻；`capabilities.workshop.available` 由「Python + 工坊脚本齐备」算出；前端切 `.no-workshop`；`start_pet.cmd` / `restart_pet.ps1` 不再设 `PET_LAB` |
| 旧对话链路（B3） | `#chat-log` / `#chat-sessions` / `#chat-history-btn` / `#chat-panel-hit` + `sendChatLegacy` / `appendChatMessage` / `replayChatSession` / `startNewChat` + 旧 CSS 全删；消息渲染唯一由 `chat_client.js` 负责（契约 V35） |

### 8.3 C 加固（已闭环）

| 动作 | 结果 |
|---|---|
| 死代码门 | 新增 `scripts/lint_frontend.mjs`（死 CSS id / 死 `$()` / 未加载 js），已接进 `npm run verify` |
| 发布门 | 新增 `npm run verify:release` = verify + `test/ui_layout.check.mjs` |
| 母仓指针 | `config/siqqis_pet_limb.json` 已跟上产品仓 HEAD |

### 8.4 B3 旧对话链路退役（已闭环）

`#chat-log` / `#chat-sessions` / `#chat-history-btn` 被 `display:none` 藏着、`sendChatLegacy` 一族还在写它 —— 现在整套删掉：

| 删了什么 | 数量 |
|---|---|
| DOM | `#chat-log`、`#chat-sessions`（含新对话按钮/列表）、`#chat-history-btn`、`#chat-panel-hit` |
| JS 函数 | `sendChatLegacy`、`appendChatMessage`、`dropChatPlaceholder`、`chatScrollToEnd`、`loadChatSessions`、`upsertChatSession`、`formatChatTime`、`renderChatSessions`、`showChatSessions`、`hideChatSessions`、`replayChatSession`、`startNewChat` |
| 状态/常量 | `chatMessages`、`currentSessionTitle`、5 个 DOM 常量 |
| 监听/分支 | 记录+新对话按钮监听、旧滚轮监听、Esc 里的会话分支 |
| CSS | `#chat-log`、`.chat-msg*`、`.chat-sessions*`、`#chat-sessions-list`、`#chat-panel-hit`（18 条选择器） |
| chat.css | 「旧日志与会话列表退役（结构还在，避免旧处理器报错）」这段兜底注释整段删除 |

活路径不变：`sendChat` → `agentSendText` → `chat_client.js`（`/api/dawangshan/chat*`）。

**顺带修掉两个真问题**（都是做完 B3 复跑时暴露的）：
1. `--art-rise` 只量一次，小宠只数变化（4→2）导致缩放变化时气泡偏低压脸 → 改成挂载后量三次（rAF/+120ms/+400ms），实测间隙回到 4px；
2. `e2e:dom` 的「面板按钮命中」基线本来就红（共振卡改卡内滚动后按钮不在首屏）→ 测试里先 `scrollIntoView` 再命中，`RESULT PASS`。

### 8.5 本轮回卷读数

```
node test/ui_layout.check.mjs   # 30 PASS（含 A1–A9 / B1–B5）
node scripts/lint_frontend.mjs  # PASS 无死样式/死 $()/未加载脚本
npm test                        # 193/193
npm run verify                  # RESULT PASS（内含死代码门）
pytest tests/pet                # 64 passed / 5 skipped（靶子=产品仓）
```
