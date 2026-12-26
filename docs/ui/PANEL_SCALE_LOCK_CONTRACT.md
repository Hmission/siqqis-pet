# 面板缩放 / 锁定契约（桌宠主窗口）

> 判词与确认：大王 2026-12-13。（规划→确认→实施：自由拖拽缩放 + 三合一锁定）
> 本文件是这两个功能的唯一文档落点。改行为必须同步改这里并在 commit message 写明。

---

## 1. 缩放（自由拖拽）

| 项 | 契约 |
|---|---|
| 入口 | **6 个命中区：左 / 右 / 底 + 右上 / 左下 / 右下**（顶部中间是移动抓手，**不放缩放**）。**平时完全不可见**；鼠标进入某边/角的命中区时，**对应边缘整条柔化亮起**（青色渐变，0.18s 过渡）：边为**圆角**渐隐带（向内渐隐 + 两端 26%/74% 遮罩衰减 → 中段最亮、两端自然收细），角为定半径**圆光**（多停靠点，78% 前淡完，无方角硬边）。命中区：左 12px 全高 / 右 16px 全高 / 底 16px 全宽 / 角 28×28。向外拖＝放大；拖动保对边不动。另支持 Ctrl+滚轮微调（±5%） |
| 方向 | **向外拖＝放大，向内拖＝缩小**（按起始框保对边不动：拖左边钉右边、拖上边钉下边、拖角钉对角）。拖出屏幕时按**窗口当前所在显示器**的工作区夹紧（多屏不写死主屏）；未拖动时出厂位仍贴主屏右下 |
| 范围 | 50%–200%（`panelScaleBounds` clamp），且上限自动按**窗口所在显示器**的工作区收 —— 1440 屏实际约 180% |
| 实现 | 窗口 `setBounds(560×s, 760×s)` + `webContents.setZoomFactor(s)` 同步，整面板等比（大宠/小宠/通知/卡片全跟随） |
| 跟随 | 与拖窗同一套 16ms 光标轮询（主进程 `scaleSession`）；松手写盘 |
| **Chromium 坑** | zoomFactor 按 origin 持久化：页面加载完成后会把上次 zoom 恢复回来。**必须在 did-finish-load 里再压一次**，否则窗口 bounds 与内容缩放错位、整个 CSS 坐标漂移 |

## 2. 小宠联动

- 面板缩放 **< 80%** 时：`body.panel-small` → `#platform-pets` 隐藏（只留大宠），事件卡自动收起。
- ≥80% 恢复。阈值 80% 是 2026-12-13 大王确认的默认值。
- 左栏另有「隐宠/显宠」手动开关（2026-12-15 新增），与 `panel-small` 叠加：任一不可见条件成立即隐藏小宠，且隐藏期间平台事件提示统一转投大宠右上角通知栈。详见 [SMALL_PETS_VISIBILITY_CONTRACT](SMALL_PETS_VISIBILITY_CONTRACT.md)。
- 小宠图像设计值 234px 不变（见 PET_SMALL_PET_SIZE_CONTRACT.md）；缩放是用户主动的整体等比，不改设计契约。

## 3. 锁定（三合一）

| 项 | 契约 |
|---|---|
| 语义 | **位置锁 + 尺寸锁 + 鼠标穿透**：拖不动、缩不了、整面板点不到（点击直接落桌面） |
| 入口 | 左栏底部双按钮条左键「锁定」（点击即锁，与「隐宠」并排）+ 托盘菜单「锁定面板」勾选项；锁定期间双按钮置 disabled |
| **唯一解锁** | **托盘右键菜单**（穿透态面板点不到，这是设计）；锁定后托盘 tooltip 变「已锁定 — 右键托盘解锁」 |
| 持久化 | `userData/panel_state.json`：`{schema, scale, locked, updated_at}`，tmp+rename 原子写，主进程唯一写者 |
| 启动恢复 | 读 panel_state.json → 应用窗口尺寸/zoom/锁定（锁定态启动即穿透） |
| 坏文件 | 缺失/损坏 → 默认 100% 未锁，不崩不弹错 |

## 4. 实现落点

- `apps/pet/main.js`：`panelState` 读写、`panelScaleBounds`、缩放会话 IPC（`siqqis:panel-scale-start/end`）、`siqqis:panel-lock`、`siqqis:panel-state-get`、托盘菜单（面板缩放状态行 / 重置 100% / 锁定勾选）、`applyMouseMode` 融合锁定穿透
- `apps/pet/preload.js`：`panelScaleStart/panelScaleEnd/panelLock/panelStateGet/onPanelScale/onPanelLocked`
- `apps/pet/public/index.html`：`#panel-scale-handle` 把手、`#rail-lock` / `#rail-pets` 双按钮条、`body.panel-small` / `body.panel-locked` / `body.small-pets-hidden` 样式与状态镜像

## 5. 实测验收（2026-12-13）

| 项 | 结果 |
|---|---|
| 拖把手向左 98px | 560×760 → 658×893（scale 1.175），右下角锚定，state 落盘 |
| 拖把手向右 295px | → 363×493（scale 0.648），`body.panel-small`、小宠 display:none |
| 点锁定 | `panel-locked`、把手隐藏、WindowFromPoint 穿透到桌面、locked=true 落盘 |
| 重启 | 窗口/缩放/锁定全部恢复（363×493 + 锁定 + 穿透 + 小宠隐藏） |
| 解锁（托盘等价 IPC） | 类名移除、按钮回「锁定」、locked=false 落盘 |
| 门 | `lint_frontend` PASS；`ui_layout` **32 项全 PASS**（A6b 随数据链修复自愈） |

### 5.1 可见性定稿（两轮反馈后，2026-12-13）

- 第一轮：大王「悬浮到边缘不显示、不知道缩放怎么触发」。CDP 实测功能正常（几何/命中/hover 都对），
  奴家误判成"看不见"，改成了**常显淡痕 22%** —— 方向错了。
- 第二轮：大王「颜色很淡吧？而且常亮了？难道不是悬停才出现？」→ 确认要的是**平时隐形、悬停浮现且清楚**。
- 定稿：`opacity: 0` 默认；`:hover` 时左 ⋮ `opacity:1` + `rgba(127,127,127,.22)` 中性底 + 近白字色
  （`--plate-ink`）+ 文字阴影；边线/角点 `opacity:.95` 近白。**不做常显淡痕**。
- CDP 三态实测：默认 `left=0 / bottom=0`；悬停左 `hovered=true, opacity=1, bg=rgba(127,127,127,0.22)`；
  悬停下 `opacity=0.95`。
- 触发方式（给用户看的）：任一边/角向外拖放大；Ctrl+滚轮 ±5%；锁定后只能托盘右键解锁。

### 5.2 把手提示定稿：边缘柔化亮起（四轮反馈，2026-12-13）

- 一轮：大王「悬浮到边缘不显示、不知道缩放怎么触发」→ 奴家误做成常显淡痕（错）。
- 二轮：「颜色很淡？而且常亮了？难道不是悬停才出现？」→ 改回悬停浮现。
- 三轮：「顶部不要加缩放手柄（顶中有移动抓手）；手柄不清晰，要醒目、扩大命中」→
  去掉顶边与左上角，只留 6 个；加大标记与命中区。
- 四轮（定稿）：「提示设计不好……更好的方式是鼠标到位置之后，桌宠界面对应边缘有一个柔化的亮起」
  → **不再在边上画任何图标**，改为独立泛光层：进入命中区时对应边缘整条渐亮。
- 实现：`.grip-glow` ×6（left/right/bottom/三个角），`pointer-events:none`，默认 `opacity:0`，
  悬停加 `.on` → `opacity:1`；拖动期间 `pointerleave` 不清（`siqqisDragging` 守卫），
  松手 `clearGripGlows()`。锁定态整组隐藏。
- 门：`ui_layout` **A10** 同时断言 6 个命中区（位置/光标/尺寸/角位）与 6 个泛光层
  （默认不亮、有渐变、不接事件）。
- 未变：位置集合（左/右/底 + 右上/左下/右下）、顶部不放、范围 50–200%、阈值 80%、
  锁定三合一、拖角等比缩放、右下出厂位。

## 6. 修改纪律

改动以上任何一条（阈值 80%、范围 50–200%、锁定语义、解锁入口）→ 必须更新本文件 + commit 写明 + 大王确认。

### 5.3 多屏缩放修复（2026-12-26）

- 问题：把桌宠拖到副屏后拖边缩放，窗口跳回主屏边缘（`Ctrl+滚轮` 也会回到主屏右下）。
- 根因：`scaleToSize()` / `panelScaleBounds()` 写死 `screen.getPrimaryDisplay().workArea` 做上限与夹紧，副屏坐标被夹进主屏矩形。
- 修复：几何抽为纯模块 `apps/pet/embodiment/panel_bounds.js`（`scaleToSize(scale, workArea)` / `panelScaleBounds(scale, anchor, workArea)` / `centeredAnchor`）；`main.js` 按 `screen.getDisplayMatching(窗口 bounds)` 取当前所在显示器 workArea（缩放会话在 `panel-scale-start` 时锁定所在显示器）；无锚点的 `Ctrl+滚轮`（`panel-scale-set`）改为以当前窗口中心为锚原地缩放，不再跳屏；启动出厂位仍为主屏右下。
- 门：`test/panel_bounds.test.js` 6 用例（右副屏/左负坐标副屏夹紧、超边界夹紧、中心锚点不漂移、按下限与按副屏收上限）。
