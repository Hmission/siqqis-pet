# 桌宠前端 UI 统一方案 v1（待确认）

> **施工状态：P1–P5 已落地（2026-12-12）。**
> 验收探针 `node test/ui_layout.check.mjs`（`npm run test:ui`）22 项全绿，覆盖 A1–A9。
> 与方案的三处偏差：①小宠可见性改「T2 灰显占位 + 15s 粘滞」（方案默认值，已实现）；
> ②音效素材改为**本仓纯合成**（`tools/gen_sfx.py`）而非下载第三方包 —— 商用限制为零、可复现，
> 文件名契约不变，日后换 BOOTH 包同名覆盖即可（见 `docs/ui/sfx-credits.md`）；
> ③皮肤卡高度同步收到 56vh（13 个形象包时原规则会撑到 690px 盖住角色），`npm run test:shot` 可复现对照图。

- 日期：2026-12-12
- 范围：`F:\SiqqisPet\apps\pet\public\`（`index.html` 单文件 CSS/JS + `chat.css` + `skins/maid-atelier/skin.css`）
- 状态：**只出方案，未改一行代码**。确认后按 §7 分 5 批施工。
- 基线：窗口 560×760（`apps/pet/main.js:1333`），非 resize。

---

## 0.1 UI 信息架构（2026-12-12 定稿 · 大王判词）

**用户可见的一级入口只有三个：成长 / 皮肤 / 共振。**

| 原设计 | 决定 | 理由 |
|---|---|---|
| 记忆（近事·认知·关系）面板 | **下线** | 「记忆不需要让用户可看呀？」记忆是内部能力，不是用户的档案柜；能力缺失时静默降级，不弹「未接入」 |
| 记忆作为能力位展示 | 改为**行为外显** | 「记得住」靠它自己提起上次的事，不靠面板 |

> 废止记录写在 `F:\SIQQIS_CORE\docs\superpowers\plans\2026-12-12-memory-panel-plan.md` §10；
> 前端已删：`#rail-memory`、`#memory-panel`、`.memory-*`、`body.memory-active`、`memory_panel.js`。

**视觉纪律（同轮定稿）**

1. **所有弹窗/卡片一律无投影**（含深海女仆工坊皮肤自带的投影），用 `box-shadow: none !important` 一处压平。
2. **像素图 / SVG 叠加装饰只属于「深海女仆工坊」主题**（`body.skin-maid`）；星海夜航 / 月白观测 / 绯红档案三个主题保持纯净。
3. 左上工具栏下面那条蕾丝垂饰位置跑位，**直接删除**（不在任何主题保留）。
4. 工坊生成的底边蕾丝（`#skin-lace`）属像素图叠加，非 maid 主题不显示。

---

## 0. 一句话结论

大王报的 9 条，不是 9 个 bug，是 **5 个根因**：

| 根因 | 涉及条目 | 本质 |
|---|---|---|
| R1 尺寸写死 | ①② | 宽高是常量，不跟内容/角色走 |
| R2 浮层各写各的 | ⑥⑦ | 通知、hover、动作提示挤在同一个 `showBubble` 单例里 |
| R3 小宠渲染口径不稳 | ④⑤ | 可见性靠证据闸 + 缓存键；尺寸靠挂载顺序 |
| R4 交互没收口 | ③⑧ | 只有 Esc 能收；聊天窗还用旧锚点 |
| R5 没有声音 | ⑨ | 全仓零 UI 音效（只有 mochi2d 的模型 wav 通道） |

方案 = 抽 **3 个组件**（状态胶囊 / 通知栈 / 声音总线） + **1 套浮层分层规则**，再把 9 条挂上去。不逐条打补丁。

---

## 0.2 第二轮收口（2026-12-12 · 同日晚）

大王四条判词，已全部落地（探针 `npm run test:ui` 30 项全绿，B1–B5 为本轮新增）：

| # | 判词 | 落地 |
|---|---|---|
| 1 | 所有弹窗/卡片都有投影，去掉 | 一处 `box-shadow: none !important` 压平：`#left-rail / #chatbar / #chat-panel / #gallery / #life-panel / #resonance-panel / #pet-card / #motion-panel / #acc-menu / #system-board / #workshop / .toast / #pet-tip`（皮肤自带的投影也一起压掉） |
| 2 | 像素图叠加装饰只留深海女仆工坊 | P6f-3 那一整套蕾丝/蝴蝶结伪元素**全部加 `body.skin-maid` 前缀**；左上工具栏下面那条跑位的蕾丝垂饰**直接删除**（skin.css 的 swag 也删）；工坊底边蕾丝非 maid 主题不显示 |
| 3 | 共振没有角色避让 | 真因不是没写进名单，是观察器只盯面板自身 style/class，而共振是 `body.resonance-active` 开关的。改为**同时观察 body class**，且只在「需要让位的面板真开/关」时触发。顺手修两处：让位右沿留白 84→150（否则角色被推出窗口裁掉）、共振卡贴左缘 12px（让出右侧，脸不被盖） |
| 4 | 记忆不需要让用户可看 | 入口/面板/样式/脚本全删（`#rail-memory`、`#memory-panel`、`.memory-*`、`memory_panel.js`）；设计文档废止见 §0.1 |

> 顺带修：共振面板内容高于 `max-height` 时原本会溢出到卡片外（「待收帮助」掉在卡下），已改为卡内滚动。

---

## 1. 实测基线（560×760）

| 控件 | 代码位置 | 现状数值 | 后果 |
|---|---|---|---|
| 左上状态胶囊 | `#left-rail` L154、`.rail-badge` L199、`#engine-chip` L220 | 宽 **96px 写死**，内边距 20，dot 8 + gap 6×2 | 内容盒仅 **74px**；「等待确认」48px + dot 8 + chip 20 = **88px** → `overflow:hidden` 把「脑」切掉 |
| 皮肤卡 | `body #gallery` L1683 | `min(50vw,268px)` = **268px** | 行内容 30 缩略 + 名称 + 徽章 ≈ **180px**，右侧空 ~90px（≈1/3） |
| 右上气泡 | `#bubble` L329 | `right:8`，`max-width:min(56vw,268px)` | 左沿 = 560-8-268 = **284px**，正好压在脸（头中心 280 ±44）上 |
| 小宠槽 | `#platform-pets .pet-slot` L1516/1559 | 4 槽挤在 452px → 每槽 **105px** | 槽比角色窄 2 倍，互相压 |
| 小宠画布 | `.pet-slot canvas` L1574、`mountPlatformModel` L3370 | **234px**（`mounted>=3` 才 140） | 向上溢出 **132px**；且 `mounted` 取 `smallPetViews.size+1` = 挂载顺序，先挂的两只 234、后两只 140 |
| 小宠头顶气泡 | `.pet-bubble` L1644 | `bottom: calc(100% - 6px)`（贴槽顶） | 贴槽顶 → 正落在 132px 溢出的画布上 = 压脸 |
| 小宠状态胶囊 | `.pet-state` L1597 | 半透明语义色底 + 1px 描边 + 圆点，tone=live 用 `--live #22d3ee` | 与 rail 点、事件卡状态标签 **三套写法**，视觉上像「蓝色半透明块」 |
| 聊天窗 | `#chat-panel` L1271 | `left:20% right:20% bottom:100` → x 112–448、y 341–660 | 正压小宠区（底部 48–166）+ 底部 fbar；maid 皮肤又被 `bottom: calc(--sk-card-h…)` 覆盖 |
| 通知 | `showBubble` L2596 / `queueNotify` L2886 | 单例文本节点，26 字任务名硬塞 8 秒 | 无类型、无堆叠、无去重、无动效、无音 |
| 音效 | 全仓 grep | **0** | — |

---

## 2. 设计基座（先立规矩，再改）

### 2.1 浮层分层（z-index 契约）

| 层 | z | 归属 | 位置策略 |
|---|---|---|---|
| 角色 | 2 | `#model` | — |
| 小宠 | 10 | `#platform-pets` | 底中，锚窗口底 |
| 输入 | 17 | `#chat-fab` / `#chatbar` | 底中 |
| 面板 | 21 | 聊天 / 皮肤 / 成长 / 共振 | 统一 `--panel-top` |
| 状态条 | 22 | `#left-rail` | 左上 |
| 本地提示 | 23 | 小宠事件卡 / hover tooltip | 贴触发物 |
| **通知** | **24** | `#bubble`（改造为通知栈） | 右上，禁压脸区 |
| 模态 | 50 | 工坊 | 居中 |

规则：**同一层只允许一个所有者**；任何新浮层必须声明层级 + 锚点 + 动效三件套，否则不许进 UI。

### 2.2 新增 tokens（`:root`）

```css
:root{
  /* 状态胶囊 */
  --chip-h: 20px; --chip-pad: 0 8px; --chip-gap: 5px; --chip-dot: 5px; --chip-font: 11px;
  /* 通知栈 */
  --toast-w: 216px; --toast-w-speech: 236px; --toast-gap: 6px; --toast-top: 76px;
  /* 面板统一锚点 */
  --panel-top: 196px; --panel-w: min(70vw, 340px);
  /* 小宠画布溢出量（JS 实测写入） */
  --art-rise: 0px;
}
```

### 2.3 统一状态胶囊（一处定义，四处复用）

```css
.ui-chip{
  display:inline-flex; align-items:center; gap:var(--chip-gap); flex:0 0 auto;
  height:var(--chip-h); padding:var(--chip-pad); border-radius:999px;
  border:1px solid color-mix(in srgb, currentColor 32%, transparent);
  background:color-mix(in srgb, currentColor 12%, transparent);
  font:var(--chip-font)/1 var(--font-body); color:var(--dim);
  white-space:nowrap; overflow:hidden; text-overflow:ellipsis; max-width:100%;
}
.ui-chip::before{content:""; flex:0 0 auto; width:var(--chip-dot); height:var(--chip-dot);
  border-radius:50%; background:currentColor}
.ui-chip[data-tone="live"]{color:var(--live)}
.ui-chip[data-tone="weak"]{color:var(--warning)}
.ui-chip[data-tone="done"]{color:var(--success)}
.ui-chip[data-tone="error"]{color:var(--danger)}
.ui-chip[data-tone="calm"]{color:var(--dim)}
```

替换：`.pet-state`、`.pet-card-state`、`#engine-chip`、`.rail-badge` 的文字部分。
语义色**不变**（青=执行 / 琥珀=等待 / 绿=完成 / 红=异常 / 灰=静息），变的是形状、字阶、描边与透明度 —— 四处完全同构，才叫「统一」。

---

## 3. 逐条方案

### ① 左上状态胶囊：按内容伸缩

**根因**：`#left-rail` 宽 96px 写死；`#status-text` 没给 `min-width:0`，flex 收不下去，只能让后面的「脑」溢出被切。

**改法**
```css
#left-rail{ width:max-content; max-width:min(62vw,208px); }
#left-rail.expanded{ width:104px; }           /* 80 → 104，容纳「等待确认 + 脑」 */
.rail-badge{ width:100%; min-width:0; }
#status-text{ flex:1 1 auto; min-width:0; }
#engine-chip{ flex:0 0 auto; }
```
`#status-text` 超过 5 字才省略（`max-width:5em`），正常 2–4 字全显。

**验收**：`静息 / 执行中 / 巡检中 / 等待确认 / 异常` 五种文案下，胶囊宽度 = 内容宽，`#engine-chip` 完整可见且 `getBoundingClientRect().right < #left-rail` 右沿。

---

### ② 皮肤-形象卡片：收窄到内容宽

**根因**：卡片 268px，行内容 ~180px，右侧约 1/3 空白；`.skin-form-name` 用 `flex:1` 把「切换」徽章推到最右。

**改法**
```css
body #gallery{ width:min(38vw,204px); max-width:min(38vw,204px); }
.skin-form-row{ justify-content:flex-start; }
.skin-form-name{ flex:0 1 auto; }
.skin-form-badge{ margin-left:auto; }
```
四段（形象/配饰/AI 生成/主题）仍是竖排；主题 4 个色块自动换 2 行（宽度刚好）。
`#gallery` 左沿保持 92px，右沿 92+204=296 < 角色让位后的安全线。

**验收**：卡片宽 ≤204，最长行内容距右沿 ≤8px；主题段 2×2 不溢出。

---

### ③ 二级卡片：点空白收起

**根因**：只有 `#pet-card` 做了外点收起（L3527）；成长/皮肤/共振/动作面板全靠 Esc 或再点一次。

**改法**：抽一个 `closeTransientPanels()`，在 `document` capture 阶段 `pointerdown` 统一收口：
```js
const TRANSIENT = ["#gallery","#life-panel","#resonance-panel","#memory-panel","#pet-card","#motion-panel"];
const KEEP = "#left-rail,#chat-panel,#chatbar,#chat-fab,#bubble,#workshop,#drag,.pet-slot";
document.addEventListener("pointerdown", (e) => {
  if (e.button !== 0) return;
  if (e.target.closest(KEEP)) return;
  if (!TRANSIENT.some((s) => isOpen(s))) return;
  closeTransientPanels();
}, true);
```
`isOpen` 按各控件实际判据（`display` / `hidden` / `classList`），不再各写一套；Esc 逻辑复用同一函数。

**验收**：开任一卡片 → 点角色/点空白 → 全收；点卡片内部 → 不收；`railPinned` 保持（固定态不清）。

---

### ④ 小宠：可见性口径 + 状态胶囊统一

**根因（三重）**
1. 证据闸：`renderPlatformPets` L3574 过滤 `evidence.tier === "T2_process"` → 只有进程、没有活动日志的平台**永远不显示**；API 偶发缺 `platforms` 块时 `key` 变化 → 整排消失再出现（「经常性不显示」）。
2. 槽位写死 4 个平台（qoder/workbuddy/deepseek/doubao），API 多给的平台无处显示。
3. 状态胶囊三套写法（见 §2.3），tone=live 的半透明青底被看成「蓝色块」。

**改法**
- **可见性改「两档」**：T0/T1（有活动证据）→ 正常亮；T2（仅进程）→ **灰显占位**，胶囊文案「未活动」，`data-tone="calm"`，不跳不闪。加 localStorage 开关 `siqqis_pet_show_idle`（默认 on），不想要可关回严格证据闸。
- **粘滞**：连续 3 个轮询周期（≈15s）拿不到该平台才撤位；单次缺块不再闪没。
- **槽位动态**：按 API 返回的平台 id 动态补槽（上限 6），保留 4 个默认位做排序基准。
- **胶囊**：换成 `.ui-chip`，与 rail / 事件卡同构（见 §2.3）。

**验收**：模拟 life 返回 4 平台、其中 2 个仅 T2 → 4 只都可见，2 只灰显；断流 15s 内不闪；胶囊视觉与左上角同族。

---

### ⑤ 小宠头顶气泡：跟着画布上移

**根因**：画布 234px 从槽底向上溢出 132px，气泡却锚在槽顶（`bottom: calc(100% - 6px)`）。

**改法**
```css
#platform-pets .pet-slot .pet-bubble{
  bottom: calc(100% + var(--art-rise, 0px) - 6px);
}
```
挂载/换图后用一次 `getBoundingClientRect()` 量出「画布顶 − 槽顶」，写 `slot.style.setProperty("--art-rise", px)`；贴图槽自然为 0，行为不变。
顺带修尺寸抖动：`mounted` 改成按「本次会挂几只」算（`platformPetModels.size` 与槽数取小），1–2 只 → 216px，3–4 只 → 168px，4 只以上 → 150px；**同一轮所有小宠同尺寸**。

**验收**：任意只数下，气泡底沿 ≥ 画布顶 + 4px；四只同轮尺寸一致；气泡不遮眼睛（截图对照）。

---

### ⑥ 大宠 / 小宠提示分工

**根因**：小宠 hover 走 `showPlatformHover → showBubble`（L3560），把「平台·执行中·T1」塞进大宠右上气泡；小宠头顶又冒自己的事件气泡 → 同一件事两处显示。

**改法**
- **小宠头顶气泡下线**（按大王判词）。小宠状态只由「状态胶囊 + 点开事件卡」承担。
- **hover 改本地 tooltip**：新增 `.pet-tip`（z 23，贴槽顶上方，160px，1 行），不进通知栈。
- 想留「事件级提示」就开 `siqqis_pet_slot_bubble`（默认 off）：只在 `PermissionRequest / Stop / PostToolUseFailure` 冒，且 4.2s 自收；与通知栈互斥（同事件不双发）。

**验收**：hover 小宠只出本地 tip；通知栈里不再出现平台文案；关掉开关后小宠头顶零气泡。

---

### ⑦ 右上浮动气泡：重做成「通知栈」（单一调度）

**根因**：`showBubble` 是单例，32 个调用点语义混着（任务/巡检/来信/告警/动作/错误/配饰/皮肤）；`queueNotify` 只能串行一条，26 字任务名直接铺满，压脸。

**改法：一个总线，五条规矩**

```js
notify({ kind, title, detail, key, ttl, silent })
// kind: speech | task | info | waiting | social | alert | system | done
```
1. **尺寸**：栈宽 216px（说话态 236px），最多 3 行，超出省略；`title` 截 18 字，全文进 `title` attr。
2. **堆叠**：`#bubble` 变成 `display:flex; flex-direction:column`，最多 3 条；第 4 条进来 → 顶部最旧一条 **上移淡出**，其余自然上滚，新条从底部滑入。溢出显示「+N」角标，点开置顶。
3. **动效**：入场 `translateY(6px)+opacity 0→1`，180ms `cubic-bezier(.2,.8,.2,1)`；出场反向 160ms；重排用 FLIP（记录前后 `top`，`--dy` 过渡），不抖。
4. **去重/限流**：同 `key` 30s 内合并为「×N」；全局 1.2s 一条；同类 5s 内不重复。
5. **分流**（哪些不再进气泡）：
   - 状态类（巡检进行中 / 等待确认）→ **不弹**，已在胶囊上；仅「需要大王动手」的弹一次。
   - **动作播放 → 全部不弹**（`actionPulse` 里的 `showBubble` 删除，保留屏幕脉冲与 rail 微光）。
   - hover → 本地 tooltip（见 ⑥）。
   - 配饰开关/舞蹈失败 → 就地 inline 提示（`aria-live` 小字），不占通知层。
   - 真正该弹的：任务进入 / 任务完成 / 告警 / 大王消息未读 / 来信 / 服务断流 / 新形象入橱。

**分流对照表（32 → 7）**

| 原调用点 | 现语义 | 新归属 |
|---|---|---|
| L2916 任务 | 大气泡 | `notify(task)` |
| L2918 巡检待处理 | 同上 | `notify(info)`（合并计数） |
| L2921 来信 | 同上 | `notify(social)` |
| L2924 大王消息 | 同上 | `notify(info)` + 音 |
| L2928 告警 | 同上 | `notify(alert)` + 音 |
| L2930 巡检进行中 | 同上 | 删除（状态已在胶囊） |
| L2932 等待确认 | 同上 | `notify(waiting)` + 音，3min 限 1 次 |
| L3044 动作 mini | mini 气泡 | 删除 |
| L3092 缺动作 | mini | `notify(system)`（低频） |
| L3560 小宠 hover | 大气泡 | 本地 `.pet-tip` |
| L4107 任务完成 | 大气泡 | `notify(done)` + 音 |
| L4254/4456/4497/4509/4519 服务不可用 | persist | `notify(alert, persist)` + 音 |
| L4413 聊天记录不可用 | 气泡 | `notify(system)` |
| L4636/4646 配饰 | 气泡 | inline 小字 |
| L4804 皮肤卡打不开 | 气泡 | `notify(alert)` |
| L4865/4870/4891/4900/4919/4921 舞蹈/动作 | 气泡 ×6 | 删除 |
| L5108 实验室未开 | 气泡 | `notify(system)` |
| L5222 新形象入橱 | 气泡 | `notify(done)` |

**兼容**：`window.__petBubble = showBubble` 保留，`showBubble(text,{mini,persist})` 变薄封装 → `notify({kind:'speech'|'system', …})`；`#bubble` id 保留（`e2e_dom.mjs:502` 的点击穿透探针仍命中）。

**验收**：连续灌 6 条不同类别 → 屏幕同时最多 3 条、旧的上滚淡出、有「+N」；同标题 30s 内只 1 条 +「×2」；26 字任务名不越 `x=334` 安全线；动作播放（点头/跳舞/挥手）零气泡。

---

### ⑧ 「说句话」对话窗：上移 + 收窄

**根因**：`left:20% right:20% bottom:100` 锚在底部，正压小宠区；maid 皮肤又用 `bottom: calc(--sk-card-h + …)` 再锚一次，两套口径。

**改法**：改成**上锚定 + 居中收窄**，与底部小宠/输入条彻底解耦：
```css
#chat-panel{
  left:50%; right:auto; transform:translateX(-50%);
  top:var(--panel-top); bottom:auto;
  width:var(--panel-w);            /* min(70vw,340px) → 560 下 340 */
  max-height:min(46vh,380px);
}
/* 皮肤里追加，压过 bottom 锚 */
body.skin-maid #chat-panel{ top:var(--panel-top); bottom:auto; }
```
落位：x 110–450、y 196–546；底部到小宠顶（≈594）留 **48px** 安全缝；压住大宠 —— 大王已批。
内部：`#dws-chat-messages` 自己滚（已有），头部固定，`max-height` 跟着容器。

**验收**：窗不压小宠、不压输入条；消息多时只在窗内滚；maid / star-sea / moon / crimson 四主题位置一致。

---

### ⑨ 音效：状态 → 声音映射

**根因**：全仓没有 UI 音效层（`mochi2d.js` 的 `playSound` 只服务模型自带 wav，且没有资源）。

**设计：声音总线 `pet_sfx.js`**（新文件，~80 行）

```js
sfx.play(kind)   // 单一入口，内部做：静音判断 / 频率限流 / 音量 / 预加载
sfx.setVolume(v) // 0–1，默认 0.35
sfx.setMuted(b)  // localStorage siqqis_pet_mute
```
- 实现：`<audio>` 池预加载（不用 WebAudio 图，省电、无 autoplay 解锁问题）；首次用户手势后 `unlock()`。
- 限流：同类 1.2s 一条；全局 2s 内最多 1 声；同一通知 key 合并时不重复响。
- 静音：`Ctrl/Cmd+Shift+M` 或成长卡里一个开关（皮肤卡已满，不塞）。
- 只在**事件跳变**响，轮询同状态不响。

**该响的状态（8 个槽）**

| # | 状态 / 触发 | 槽位 | 音色方向 | 时长 | 理由 |
|---|---|---|---|---|---|
| 1 | 新任务进入 / 任务焦点变化 | `task` | 双音「嗒嗒」上行 | 180ms | 该抬头看一眼 |
| 2 | 任务完成 / 闭环 / 新形象入橱 | `done` | 三音「哆啦♪」大调上行 | 600ms | 正反馈，值得一声 |
| 3 | 需要大王确认（PermissionRequest / waiting） | `waiting` | 单音「啾」轻挑，3min 限 1 | 220ms | 不响会漏掉 |
| 4 | 告警 / 失败 / 服务断流 | `alert` | 低音「咚·咚」下行 | 480ms | 必须被听见 |
| 5 | 大王消息未读 +1 | `info` | 柔和铃「叮」 | 260ms | 通知类 |
| 6 | 来信 / 好友 | `social` | 泡泡「啵嘤」 | 200ms | 区分来信 |
| 7 | 小宠上线 / 下线 | `system` | 极轻「ぽん」 | 120ms | 可关 |
| 8 | 面板开 / 合 | `ui` | 纸片「嗞」 | 90ms | **默认关**（吵） |

**不响**：静息↔执行中的常规切换、轮询心跳、巡检计数变化（只更新角标）、动作播放、hover。

**素材与许可（我会去拿）**
1. **首选**：BOOTH「かわいい効果音パック40種」（無料・商用OK・クレジット不要，含 UI／通知／チャイム／キラキラ 40 种）— [booth.pm](https://booth.pm/zh-tw/items/9125304)。免费下载需 BOOTH 账号，我先试直连；拿不到就走 2。
2. **兜底 CC0（可直接抓、可商用、无署名义务）**：
   - Kenney *Interface Sounds*（68 个）[kenney.nl](https://kenney.nl/assets/interface-sounds) · CC0
   - Kenney *51 UI sound effects*（`UI_SFX_Set.zip`）[OpenGameArt](https://opengameart.org/content/51-ui-sound-effects-buttons-switches-and-clicks) · CC0
   - Lokif *GUI Sound Effects* [OpenGameArt](https://opengameart.org/content/gui-sound-effects) · CC0
   - rubberduck *UI Sound Effects*（plop/paper/chimes/negative）· CC0
3. **零资产保底**：WebAudio 现场合成 3 音铃（大调五声 + 轻微 pitch bend），不好听但一定能用。

**落盘契约**（换素材不动代码）
```
apps/pet/public/sfx/{task,done,waiting,alert,info,social,system,ui}.wav
```
统一处理：44.1kHz / 16bit / 单声道，峰值 −6 dBFS，去尾静音；单文件 ≤600ms，总计 ≤300KB。
许可登记：`ASSETS_LICENSE` 追加一节 + `docs/ui/sfx-credits.md`（来源/许可/是否需署名）。

---

## 4. 改动清单

| 文件 | 动作 |
|---|---|
| `apps/pet/public/index.html` | CSS：tokens / `.ui-chip` / rail / gallery / chat-panel / pet-bubble / 通知栈 / 动效；JS：`uiChip()` 小工厂、`notify()` 总线、`closeTransientPanels()`、`renderPlatformPets` 两档可见性、`mountPlatformModel` 尺寸、`--art-rise` 实测、删 6 处动作气泡 |
| `apps/pet/public/pet_sfx.js` | **新增**（声音总线 + 预加载 + 限流 + 静音） |
| `apps/pet/public/sfx/*.wav` | **新增**（8 个槽） |
| `apps/pet/public/chat.css` | 补 `#chat-panel` 上锚定后的内部尺寸 |
| `apps/pet/public/skins/maid-atelier/skin.css` | `#chat-panel` 追加 `top` 覆盖；`#bubble` 改栈后清阴影冲突 |
| `apps/pet/public/index.html`（测试钩子） | `window.__siqqisPetUI = { notify, stackCount, chipWidth }` 供探针断言 |
| `test/ui_layout.check.mjs` | **新增**（见下） |
| `test/e2e_dom.mjs` | `#bubble` 选择器语义不变，补通知栈断言 |
| `ASSETS_LICENSE` / `docs/ui/sfx-credits.md` | 音效许可登记 |

---

## 5. 验收（可自动化）

新增 `test/ui_layout.check.mjs`（复用 `e2e_dom.mjs` 的 Electron+CDP 起法）：

| # | 断言 | 口径 |
|---|---|---|
| A1 | 胶囊自适应 | 五种状态文案下 `rail.width === badge.width + 20`，`engineChip.right < rail.right` |
| A2 | 皮肤卡宽度 | `gallery.width ≤ 204`，最右内容 `right ≤ gallery.right - 8` |
| A3 | 外点收起 | 开 5 个面板逐个点空白 → 全 `hidden/display:none`；点面板内不关 |
| A4 | 小宠可见 | 注入 4 平台（2×T1 + 2×T2）→ 4 槽可见，2 槽 `data-tone=calm` |
| A5 | 气泡不压脸 | 小宠气泡 `bottom ≥ canvas.top + 4`；右上 toast `left ≥ 334`（560 窗） |
| A6 | 通知栈 | 灌 6 条 → DOM 内 ≤3 且含「+3」；同 key 30s 内仅 1 条 + ×2 |
| A7 | 动作零气泡 | 触发点头/挥手/跳舞 → 栈计数不变 |
| A8 | 对话窗 | `#chat-panel.bottom < platformPets.top` 且四主题同位 |
| A9 | 音效 | mock `Audio` → 事件序列产生 7 次 play（ui 关时 6 次）；静音 0 次 |

人工对照：四个主题 × 五种状态 × 3 只小宠 的截图组（改前/改后）各一张，附在汇报里。

---

## 6. 风险与兜底

| 风险 | 兜底 |
|---|---|
| maid 皮肤覆盖 30+ 条规则，改 `#chat-panel/#gallery` 位置可能被顶回 | 皮肤规则里同样用 `--panel-top`，位置只认变量；四主题逐一验 |
| 通知栈改成一栈多条 → `notifyBusy` 旧锁（L2890）可能卡死 | 新总线不用 `onHide` 回调锁，改 `ttl` 定时 + 超时兜底（ttl+2s 强制出栈） |
| `updateViewShift` 依赖面板矩形，面板换位置会改角色让位 | 面板矩形变化后 `scheduleViewShift()` 已由 MutationObserver 触发；A8 顺带验让位不抖 |
| 音效首次被 autoplay 拦 | 首次 `pointerdown` 里 `unlock()`；失败静默降级（不报错、不阻塞） |
| 小宠「灰显占位」可能又被判「看着像在线」 | 灰显必须带「未活动」字样 + 45% 透明 + 无呼吸动效，与「静息」明显区分；开关可关 |

---

## 7. 施工分 5 批（每批可独立回滚）

| 批 | 内容 | 条目 | 预估 | 验收 |
|---|---|---|---|---|
| P1 | 胶囊自适应 + 皮肤卡收窄 + 外点收起 | ①②③ | 0.5d | A1–A3 |
| P2 | 小宠两档可见性 + 尺寸统一 + 气泡上移 + 胶囊统一 | ④⑤ | 1d | A4–A5 |
| P3 | 通知栈重做 + 分流表 + 删动作气泡 + 本地 tooltip | ⑥⑦ | 1d | A6–A7 |
| P4 | 对话窗上移收窄（含皮肤覆盖） | ⑧ | 0.25d | A8 |
| P5 | 声音总线 + 8 槽素材 + 静音开关 + 许可登记 | ⑨ | 0.5d | A9 |

合计 ≈ 3.25 人日；实际按单文件改动可压缩到 1 个工作日内跑完 P1–P4，P5 依赖素材下载。

---

## 8. 需要大王拍板的 3 件事（已给默认值，不反对就按默认）

1. **小宠显示口径**：默认 = 「进程在就灰显占位（写未活动），有活动才亮」+ 开关可关；备选 = 维持严格证据闸（等于现状，会继续「经常性不显示」）。
2. **小宠头顶气泡**：默认 = **下线**（大王原话）；备选 = 只留它自己的事件（上线/等你确认/干完了），默认关。
3. **音效默认值**：默认 = **开、音量 35%、只在事件跳变响**；`ui` 开合音默认关。备选 = 全部默认关，想听再开。

---

## 9. 一句话

不是把 9 个地方各调一遍，而是把「尺寸跟着内容走、浮层归一个调度、小宠口径说清、事件该响就响」这四条规矩立进代码，之后每个新控件都得按这套来。