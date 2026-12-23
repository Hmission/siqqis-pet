# 具身桥 · 治理交互 / 复盘（演化闭环）契约（W5）

> **W8 撤回（2026-12-23）**：复盘属治理记账，桌面入口已撤下（留 8888 控制台）：`getEvolution` / `GET /api/pet/evolution` / rail / 面板四件同删。本文档仅作历史契约留档。

> 波次：W5（见 [EMBODIMENT_CAPABILITIES_ROADMAP](EMBODIMENT_CAPABILITIES_ROADMAP.md)）。
> 目标：把 dawangshan 的**演化复盘**以只读方式搬进桌宠：闭环九段健康 + 演化统计 + 近期时间线。
> 只读：不写谱系、不触发复盘/演化动作；缺测/失败如实显示，不补 0。

## 1. 上游真源（只读）

| 端點 | 用到的字段 |
|---|---|
| `GET /api/dawangshan/evolution/loop-status` | `generated_at`、`loop_health{overall,active_count,total_stages,completeness_pct,broken_stages,weak_stages}` |
| `GET /api/dawangshan/evolution/stats` | `total,pending,accepted,rejected,applied,evaluated,acceptance_rate_pct,application_rate_pct,evaluation_rate_pct` |
| `GET /api/dawangshan/evolution-timeline` | `events[{type,timestamp,title,detail}]`、`total` |

- 三路并发；主源 = `loop-status`（失败 → 整个 `unavailable`）；`stats` / `timeline` 失败 → 各自字段级降级（`null` / `[]` + `stats_reason` / `timeline_reason`）。
- 实测：loop 20ms / stats 117ms / timeline 26ms。数值缺测为 `null`，不补 0。

## 2. 冻结响应 `siqqis.pet.evolution.v1`

`GET /api/pet/evolution`（只读）：

```json
{
  "ok": true,
  "schema": "siqqis.pet.evolution.v1",
  "state": "connected",
  "reason": null,
  "generated_at": "2026-12-23T13:00:00Z",
  "base_url": "http://127.0.0.1:8888",
  "loop": {
    "overall": "healthy",
    "active_count": 9,
    "total_stages": 9,
    "completeness_pct": 100.0,
    "broken_stages": [],
    "weak_stages": []
  },
  "loop_reason": null,
  "stats": {
    "total": 68, "pending": 44, "accepted": 24, "rejected": 0,
    "applied": 8, "evaluated": 18,
    "acceptance_rate_pct": 100.0, "application_rate_pct": 33.3, "evaluation_rate_pct": 75.0
  },
  "stats_reason": null,
  "events": [
    { "type": "alert", "timestamp": "2026-12-23T12:50:13Z", "title": "告警", "detail": "" }
  ],
  "timeline_total": 15,
  "timeline_reason": null
}
```

- 失败/关闭形态：`{ok:false, schema, state:"unavailable"|"disabled", reason, base_url, loop:null, loop_reason:null, stats:null, stats_reason:null, events:[], timeline_total:null, timeline_reason:null}`。
- `events` 最多 20 条；字符串统一 `String`；数组字段原样透传（空即 `[]`）。
- 错误 `reason` 与 W1–W4 同口径：`unreachable` / `timeout` / `http_<code>` / `invalid_json` / `bad_payload` / `embodiment_disabled`。

## 3. 聚合快照扩展

`GET /api/pet/embodiment` 的 `capabilities` 新增：

```json
"evolution": { "available": true, "reason": null, "loop_overall": "healthy", "pending": 44, "applied": 8, "timeline_total": 15 }
```

## 4. 呈现与交互（`apps/pet/public/index.html`）

- **入口**：左栏 rail「复盘」按钮 + 托盘「复盘（演化闭环）」。
- **面板**：标题「🌱 演化 · 复盘」+ 状态胶囊 + 关闭按钮；只读分块：
  1. **闭环健康**：`overall`（healthy/其他用警示色）+ `active_count / total_stages` + `completeness_pct%` + broken/weak 列表（空写「无」）。
  2. **演化统计**：总/待审/已接受/已应用/已评估 + 接受率/应用率/评估率。
  3. **近期时间线**：`events`（标题 + 详情 + 时间 · 类型）；空写「暂无事件」；`timeline_reason` 非空写原因。
  4. 任何子块降级（`stats:null` 等）显示「未知（reason）」，不写 0。
- **不可达/关闭**：面板写「未连上 dawangshan（reason）。演化复盘未知，不做估算。」/「具身模式已关闭（PET_EMBODIMENT=off）。」
- **刷新**：随 15s 具身轮询（`capabilities.evolution`）；面板打开时调 `/api/pet/evolution`。
- **归属**：`#evolution-panel` 纳入点击穿透交互区、Esc、外点保持、`closeOtherPanels` 互斥。

## 5. 验收门

| 门 | 命令 | 覆盖 |
|---|---|---|
| 桥契约单测 | `node --test test/embodiment_evolution.test.js` | 三路成功归一 / loop 失败 unavailable / stats·timeline 字段级降级 / 坏 JSON / disabled 零请求 / snapshot 汇总 |
| 真机具身门 | `npm run test:evolution` | Electron + mock：三分块渲染、降级与空态、不可达/关闭态零请求 |
| 全量门 | `npm run verify` + `npm run test:ui` + W1–W4 真机回归 | 新文件/路由/DOM 入册 + 既有门不回归 |

## 6. 回滚

`PET_EMBODIMENT=off` → disabled 零请求；W5 全为新增块，不影响 W1–W4 与 1.0 三能力。只读能力无写路径。
