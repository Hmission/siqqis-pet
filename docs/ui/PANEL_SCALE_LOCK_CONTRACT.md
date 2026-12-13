# 面板缩放 / 锁定契约（桌宠主窗口）

> 判词与确认：大王 2026-12-13。（规划→确认→实施：自由拖拽缩放 + 三合一锁定）
> 本文件是这两个功能的唯一文档落点。改行为必须同步改这里并在 commit message 写明。

---

## 1. 缩放（自由拖拽）

| 项 | 契约 |
|---|---|
| 入口 | 窗口**左边缘中部竖把手**（12×72px，**常显淡痕 ⋮（22%），悬停加深到 90% 并出底色**），拖动缩放；Ctrl+滚轮微调（±5%） |
| 方向 | **向左拖 = 放大**，向右拖 = 缩小（窗口右下角锚定，桌宠贴屏幕右下，永不拖出屏） |
| 范围 | 50%–200%（`panelScaleBounds` clamp），且上限自动按屏幕工作区收 —— 1440 屏实际约 180% |
| 实现 | 窗口 `setBounds(560×s, 760×s)` + `webContents.setZoomFactor(s)` 同步，整面板等比（大宠/小宠/通知/卡片全跟随） |
| 跟随 | 与拖窗同一套 16ms 光标轮询（主进程 `scaleSession`）；松手写盘 |
| **Chromium 坑** | zoomFactor 按 origin 持久化：页面加载完成后会把上次 zoom 恢复回来。**必须在 did-finish-load 里再压一次**，否则窗口 bounds 与内容缩放错位、整个 CSS 坐标漂移 |

## 2. 小宠联动

- 面板缩放 **< 80%** 时：`body.panel-small` → `#platform-pets` 隐藏（只留大宠），事件卡自动收起。
- ≥80% 恢复。阈值 80% 是 2026-12-13 大王确认的默认值。
- 小宠图像设计值 234px 不变（见 PET_SMALL_PET_SIZE_CONTRACT.md）；缩放是用户主动的整体等比，不改设计契约。

## 3. 锁定（三合一）

| 项 | 契约 |
|---|---|
| 语义 | **位置锁 + 尺寸锁 + 鼠标穿透**：拖不动、缩不了、整面板点不到（点击直接落桌面） |
| 入口 | 工具栏「锁定」按钮（点击即锁）+ 托盘菜单「锁定面板」勾选项 |
| **唯一解锁** | **托盘右键菜单**（穿透态面板点不到，这是设计）；锁定后托盘 tooltip 变「已锁定 — 右键托盘解锁」 |
| 持久化 | `userData/panel_state.json`：`{schema, scale, locked, updated_at}`，tmp+rename 原子写，主进程唯一写者 |
| 启动恢复 | 读 panel_state.json → 应用窗口尺寸/zoom/锁定（锁定态启动即穿透） |
| 坏文件 | 缺失/损坏 → 默认 100% 未锁，不崩不弹错 |

## 4. 实现落点

- `apps/pet/main.js`：`panelState` 读写、`panelScaleBounds`、缩放会话 IPC（`siqqis:panel-scale-start/end`）、`siqqis:panel-lock`、`siqqis:panel-state-get`、托盘菜单（面板缩放状态行 / 重置 100% / 锁定勾选）、`applyMouseMode` 融合锁定穿透
- `apps/pet/preload.js`：`panelScaleStart/panelScaleEnd/panelLock/panelStateGet/onPanelScale/onPanelLocked`
- `apps/pet/public/index.html`：`#panel-scale-handle` 把手、`#rail-lock` 按钮、`body.panel-small` / `body.panel-locked` 样式与状态镜像

## 5. 实测验收（2026-12-13）

| 项 | 结果 |
|---|---|
| 拖把手向左 98px | 560×760 → 658×893（scale 1.175），右下角锚定，state 落盘 |
| 拖把手向右 295px | → 363×493（scale 0.648），`body.panel-small`、小宠 display:none |
| 点锁定 | `panel-locked`、把手隐藏、WindowFromPoint 穿透到桌面、locked=true 落盘 |
| 重启 | 窗口/缩放/锁定全部恢复（363×493 + 锁定 + 穿透 + 小宠隐藏） |
| 解锁（托盘等价 IPC） | 类名移除、按钮回「锁定」、locked=false 落盘 |
| 门 | `lint_frontend` PASS；`ui_layout` **32 项全 PASS**（A6b 随数据链修复自愈） |

### 5.1 可发现性修正（2026-12-13 大王反馈）

- 大王反馈「悬浮到边缘不显示缩放按钮，不知道缩放怎么触发」。CDP 实测（独立实例）：
  把手几何 `left:0, top:50%, 12×72` 正确、命中测试通过、悬停后 `⋮` 透明度 0.9 —— **功能正常**。
- 真因是**可发现性**：把手完全隐形、只有垂直正中 72px 窄带，且原悬停底色仅 7% 白，几乎看不出。
- 处置：`⋮` 改**常显 22% 淡痕**，悬停加深到 0.9；尺寸/位置/拖拽方向/范围/阈值全不变。
- 修正测得的触发方式（给用户看的）：左边缘垂直中部按住拖动（向左放大）、或 Ctrl+滚轮 ±5%、锁定后只能托盘右键解锁。

## 6. 修改纪律

改动以上任何一条（阈值 80%、范围 50–200%、锁定语义、解锁入口）→ 必须更新本文件 + commit 写明 + 大王确认。
