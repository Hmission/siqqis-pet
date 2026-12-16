# 桌宠静息功耗契约（单 ticker · 30fps · 静息全停）

> 契约值：**单 rAF ticker**；运行帧率上限 **30fps**；**2500ms 无外部活动 → 静息（0 帧 / 0 rAF，停 CSS 动画）**；
> 主宠画布 `maxPixelRatio` 上限 **1.5**。
> 判词来源：2026-12-15 性能核查（源码逐行核验后修正的报告）。
> 本文件是静息/功耗行为的唯一文档落点。改阈值、改调度形态必须同步改这里。

---

## 1. 为什么有这个契约

核查结论：桌宠 CPU 不是主要问题，真正的问题是**每帧持续产帧**，让透明置顶窗口持续向 DWM 提交新画面；
DWM 对透明窗口无法遮挡剔除，于是整块桌面合成每 vsync 重复做一次。

实际产帧链（2026-12-15 源码核验，改动前）：

| 链 | 位置 | 行为 |
|---|---|---|
| ① 深度视差 rAF | `index.html` `depthFrame` | 每帧 `setDepthCamera`；鼠标静止时相机自走正弦巡游 |
| ② 生命感参数 rAF | `index.html` `paramLayerFrame` | 每帧写 15 个 `setParameter` 正弦 → 参数永远变化 → 脏检查永远失效 |
| ③ 身体律动 rAF | `index.html` `bodyMotionLoop` | 每帧改 `#model` 的 CSS transform |
| ④ 模型渲染 rAF | `mochi2d.js` Stage loop | 每帧 `model.update(dt)` + 重绘；Mochi2D 自带 `needsRedraw` 只对「参数没变」有效 |
| ⑤ 模型自身动作链 | `index.html` `motionend`→`setTimeout`→再 `startMotion`、`scheduleIdleVariety` | 空闲动作（Blink/Idle 等）持续产生参数变化 |
| ⑥ 装饰 CSS 动画 | `index.html` `#sparkles`、`.rail-btn.dancing`、小宠 slot 等 | 无限 keyframes 自己产合成帧 |
| ⑦ 小宠 MochiView | `index.html` `mountPlatformModel` | 每个小宠一个 `autoStart` 的独立 Stage rAF |

**成立**：参数/相机每帧变化 → `runtime.evaluate` 每帧跑 → `instance.evaluations` 每帧自增 →
`ModelRender.changed=true` → `needsRedraw()` 恒真 → 60fps 重绘。
**不成立/已排除**：`setAlwaysOnTop(true,"screen-saver")` 级别本身不是性能杠杆（只影响 z-order/盖不盖全屏应用），
本契约不改置顶级别；`setIgnoreMouseEvents(..., {forward:true})` 是自动点击穿透命中检测的输入通道，
移除会打断悬停变可点，保留不删；`mochi2d.js` 内核不动（单编辑器/单测试面仍在应用层）。

## 2. 状态机

```
   boot / 唤醒事件
        │
        ▼
   ┌─────────┐   2500ms 无外部活动   ┌──────────┐
   │ AWAKE   │ ────────────────────▶ │ ASLEEP   │
   │ 单ticker │                       │ 无 rAF   │
   │ ≤30fps  │ ◀──────────────────── │ 无 stage │
   └─────────┘   外部唤醒事件         └──────────┘
```

- **AWAKE**：唯一 rAF ticker 驱动全部产物（见 §3）。ticker 内按 1000/30ms 累加器限帧，
  两个渲染帧之间只做一次时间判断（不跑模型/GL/DOM 写）。
- **ASLEEP**：取消 ticker rAF；主宠与小宠 Stage 都不再被驱动（首帧由 ticker 调用 `stage.frame(t)`，
  Stage 自己从不 `start()`）；暂停 `scheduleIdleVariety` 定时器；`body.classList.add("perf-idle")`
  让 CSS keyframes 进入 `animation-play-state: paused`。画布保留最后一帧。

### 2.1 外部活动（唤醒 + 重置静息计时）

只有「外部」事件算活动；**内部 idle 动作重播（Blink/Idle 链）不算**，否则永远睡不下去。

| 来源 | 落点 |
|---|---|
| 指针移动 / 按下 / 滚轮 / 键盘 | `index.html` pointermove 既有监听 + 全局 `pointerdown/wheel/keydown` |
| 状态数据实质变化 | `applyLife()` 的 `lifeActivitySignature(data)` 变化（state/task/platforms/events/notification/patrol/freshness） |
| 通知/气泡 | `notify()` 入口 |
| 屏幕脉冲 | `screenPulse()` 入口 |
| 托盘动作/显示窗口 | `main.js` `runInPage()` 注入 `window.siqqisPet.perf.wake("tray")`；`win.show` 后唤醒 |
| 诊断/测试 | `window.siqqisPet.perf.wake(reason)` |

### 2.2 静息判定

`performance.now() - lastActivityAt >= PERF_IDLE_MS`（默认 2500ms，模块级常量）。
ticker 每帧检查一次；到期即 `perfSleep("idle")`，不再画最后一帧。
显式 `perf.sleep()` 可立即进入静息（诊断/测试用）。

## 3. 单 ticker 帧序（每帧 ≤ 30fps）

`perfRunFrame(now, dt)` 顺序执行：

1. `stepPulse(now)`：动作屏幕脉冲（原独立 rAF 收编）
2. `pendingLookPoint` → `view.lookAt()`（原 pointermove 里的独立 rAF 收编，限帧合并）
3. `stepDepth(now, dt)`：`refreshDepthFromPose()` 仍每 6 帧（5Hz）；相机平滑改为 dt 指数（原 0.07/帧@60）
4. `stepParamLayer(now)`：生命感 15 轨正弦（`actionBusy` 时让位，与原行为一致）
5. `stepBodyMotion(now, dt)`：`#model` CSS transform（sway 平滑改 dt 指数，原 0.05/帧@60）
6. `view.stage.frame(now)`：主模型 update + GL 重绘
7. 小宠渲染：`smallPetViews` 同 ticker 驱动（小宠视图构造 `autoStart:false`）；小宠不可见（`body.small-pets-hidden` 或 `body.panel-small`）时跳过小宠 `stage.frame(now)`（见 [SMALL_PETS_VISIBILITY_CONTRACT](SMALL_PETS_VISIBILITY_CONTRACT.md)）

唤醒时重置 `stage.last = 0`（以及小宠各 stage），避免休眠期被 `frame()` 计入 `realDt`；
`PlaybackClock.maxRealStep=0.1` 仍兜底。

## 4. 渲染分辨率（主宠 maxPixelRatio）

- 主宠 `new MochiView($("model"), {...})` 显式传 `maxPixelRatio: 1.5`（原默认 `Infinity`，
  4K/200% 缩放下画布后备像素 = CSS 尺寸 × dpr(含页面缩放) 全量分配）。
- 小宠 `mountPlatformModel` 画布沿用 `min(2, devicePixelRatio)` 不变（尺寸契约见
  `PET_SMALL_PET_SIZE_CONTRACT.md`）。

## 5. 诊断与验收

`window.siqqisPet.perf`：

```
{
  stats(): { frames, sleeps, wakes, sleepReason, wakeReason, asleep, asleepSince, idleMs, frameMs },
  wake(reason), sleep(reason), setIdleMs(ms),
  pixelRatio(): view.stage.maxPixelRatio
}
```

验收（`node test/pet_idle_perf.check.mjs`，Electron + CDP 真机）：

1. 静息：`setIdleMs(700)` 后等待 > 1.5s → `stats().asleep === true`；随后 1.2s 内 `frames` 增量 = 0；
   `body.perf-idle` 存在；`#sparkles .sparkle` 的 `animationPlayState === "paused"`；渲染进程无可见 rAF 活动。
2. 唤醒：派发 `pointermove` → `asleep === false`，1s 内 `frames` 增量 > 0；`perf-idle` 移除；CSS 动画恢复 `running`。
3. 限帧：唤醒后采样 1.5s，`frames/间隔` ≈ 30fps（上限 34fps，下限 > 5fps 证明活着）。
4. 静态：主宠 `maxPixelRatio === 1.5`；小宠 MochiView 无 autoStart 独立循环；`view.stage.isRunning === false`
   （Stage 从未自启，只受 ticker 驱动）。
5. 回归不破：`npm run verify`、`node scripts/lint_frontend.mjs`、`node test/pet_idle_perf.check.mjs` 全绿。

## 5.1 状态轮询链（主进程不阻塞）

渲染层 `setInterval(pollLife, 5000)` 轮询 `/api/pet/status`；主进程 `process_probe.probeProcessNames()`
原实现每次同步 `tasklist /fo csv /nh`（实测 ~0.72s），会把 Electron 主进程事件循环每 5s 阻塞约 0.7s。
2026-12-15 改为 TTL 缓存 + 后台异步刷新（`TTL_MS=15000`，env `PET_PROBE_TTL_MS` 可调）：

- 主进程 `app.whenReady` 与状态路由入口调 `warmProcessProbe()` 预热；此后 `probeProcessNames()` 立即返回缓存，
  过期只在后台 `execFile` 刷新（不占用事件循环）；预热中首次请求返回 null → 平台落 `unknown`（不阻塞等子进程）。
- 未预热的一次性脚本/单测首次调用保持原同步语义与返回值（兼容）。
- 渲染层 `updateStatusChrome` / `setLifeTone` 同值不写 DOM（轮询状态未变时零样式/布局失效）。

实测读数（2026-12-15，本机 5900X，运行态 30fps）：renderer 12.5% 核 + GPU 13.3% 核 + main ~3% 核 ≈ 0.29 核；
静息态：renderer 0% / DWM 0% / GPU ~0–0.5%（偶发合成），主进程修复后仅剩 5s 文件读（<5ms/次）。

## 6. 修改纪律 / 回滚

- 阈值（2500ms / 30fps / 1.5）改任一 → 同步改本文件并在 commit message 写明契约值变化。
- 新增任何 `requestAnimationFrame` 循环必须并入 `perfTick`（禁止再添独立常驻 rAF）；新增外部事件入口
  必须接 `notePerfActivity(reason)`，否则静息判定与唤醒会漏。
- 新增 CSS 无限动画必须纳入 `body.perf-idle` 暂停名单。
- 回滚：`git revert` 本契约对应提交；无数据/状态 schema 变更，无迁移成本。
