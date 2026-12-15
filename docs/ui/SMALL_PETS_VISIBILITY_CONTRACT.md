# 小宠显隐与消息路由契约（SMALL_PETS_VISIBILITY_CONTRACT）

> 判词来源：大王 2026-12-15（锁定按钮升级为双按钮条；隐藏小宠后其消息提示转大宠右上角气泡）
> 本文件是小宠显隐、左栏按钮条与消息转投的唯一文档落点。改行为必须同步改这里。

---

## 1. 左栏双按钮条

左侧栏展开态底部（分隔线之后）是一个双按钮条 `.rail-pair`，横排等宽两个按钮：

| 按钮 | 文案 | 行为 |
|---|---|---|
| `#rail-lock` | `锁定` → `已锁` | 点击一次锁定面板（位置/尺寸/鼠标穿透）；解锁仍走托盘右键 |
| `#rail-pets` | `隐宠` → `显宠` | 切换小宠显示/隐藏；隐藏态带 `aria-pressed=true` 与 `.active` |

- 左栏展开内宽约 92px，两按钮各约 44px、高 30px、间距 4px；折叠态整组隐藏。
- 锁定期间两按钮置 `disabled`（穿透态本就无法点击）；托盘解锁后恢复，隐宠状态保留。
- 按钮 tooltip 明确：隐藏期间消息提示转大宠右上角。

## 2. 隐藏状态与持久化

- 状态源：`localStorage["siqqis_pet_small_hidden"] = "1"`（默认 `"0"` / 未设置为显示）。
- 启动读取后立即应用 `body.small-pets-hidden`，避免先显示再隐藏的闪烁。
- 隐藏态跨重启、切皮肤、切主题保持；只影响小宠显示与提示去向，不改变平台状态源。
- 有效不可见条件：`用户隐藏（small-pets-hidden） ∨ 面板缩到 80% 以下（panel-small）`。

## 3. 隐藏/显示时的行为

- 隐藏：关闭小宠事件卡与悬停提示，清理小宠气泡计时器，保留平台状态轮询（仍需接收事件）。
- 隐藏：`perfRunFrame` 跳过 `smallPetViews` 的 `stage.frame(now)`；已挂载视图保留，避免反复重建 WebGL 上下文。
- 隐藏：`renderPlatformPets` 不再更新槽位 DOM，但继续检测平台事件并转投大宠通知栈。
- 显示：清除隐藏 class，重置 `platformPetsKey` 触发一次完整渲染，重置小宠 `stage.last = 0` 后恢复每帧渲染。
- 隐藏瞬间正在显示的小宠气泡会补发一次到大宠通知栈，随后移除小宠气泡，消息不丢。

## 4. 消息路由

- 统一出口 `announcePlatformEvent`，同一 `state|last_event` 签名跨显隐去重（`platformEventSeen`）。
- 小宠可见：保持现状——仅开启 `siqqis_pet_slot_bubble=1` 时显示小宠头顶气泡，不重复通知大宠。
- 小宠不可见（手动隐宠或 `panel-small`）：走大宠右上角 `notify()` 通知栈：
  - 标题：`<平台名> · <事件文案>`（如 `Qoder · 等待确认`）
  - `tag`：平台名；`key`：`platform:<id>`（同平台 30s 内合并 ×N）
  - `ttl`：4200ms
  - `kind`：`waiting → waiting`、`error → alert`、`done → done`、其余 → `info`
- 遵循通知栈既有约束：最多 3 条、同 key 合并、同类 1.2s 限流、点击收起；显隐切换不重复弹出已见事件。

## 5. 验收

- `test/ui_layout.check.mjs`：
  - 左栏展开底部双按钮条含 `rail-lock` / `rail-pets` 两个按钮，文案初值 `锁定` / `隐宠`；
  - 点击 `rail-pets` → `#platform-pets` 计算样式 `display:none`，按钮变 `显宠` 且 `aria-pressed=true`；
  - 隐藏态注入平台状态变化 → `#bubble .toast` 出现带平台 tag 的通知，重复同事件不重复；
  - 点击 `rail-pets` 恢复 → 小宠行可见，不补发重复大宠通知；
  - 默认可见态保留 A5「小宠头顶气泡默认下线，不与大宠重复提示」。
- `npm run verify` PASS；前端死代码 lint PASS。
