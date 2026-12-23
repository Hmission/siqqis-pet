# 具身桥 · 体征 / 治理态势契约（W2）

> **W8 收口（2026-12-23）**：态势大面板与 `/api/pet/situation` 已撤下，仅保留 `getSnapshot().capabilities.situation` 摘要 → 前端「状态胶囊」一句话。本文档 §4 面板描述为历史记录，现行见 [EMBODIMENT_HOME_GUARD_CONTRACT](EMBODIMENT_HOME_GUARD_CONTRACT.md)。

> 波次：W2（见 [EMBODIMENT_CAPABILITIES_ROADMAP](EMBODIMENT_CAPABILITIES_ROADMAP.md)）。
> 目标：把 dawangshan 的"身体状况"（治理分 / 九链 / 体征 / 守护 / 热点）搬进桌宠，只读呈现；真源在母仓，桌宠不推导第二套分数。

## 1. 上游真源（只读）

| 端點 | 用到的字段 |
|---|---|
| `GET /api/dawangshan/skyeye` | `governance{score,passed,failed,total}`、`nine_chains{<id>:{score,blind}}`、`weakest_chain`、`bridges{healthy,total}`、`daemon{status}`、`inbox_pending`、`hotspots[]` |
| `GET /api/dawangshan/vitals` | `ecg{bpm,rhythm,freshness_tier,source_age_sec}`、`eeg{dominant}`、`ultrasound{alerts_count}`、`freshness{freshness_tier}` |

- 两路并发请求；单次超时沿用 `PET_EMBODIMENT_TIMEOUT_MS`（默认 1500ms）。
- **skyeye 是主源**：skyeye 失败 → 整个 situation `unavailable`；skyeye 成功而 vitals 失败 → `ok:true` 但 `vitals:null` + `vitals_reason`（字段级诚实，不拖垮主状态，不造 0）。
- 数值字段缺失一律 `null`（未知），不补常量。

## 2. 冻结响应 `siqqis.pet.situation.v1`

`GET /api/pet/situation`（只读，不过写闸门）：

```json
{
  "ok": true,
  "schema": "siqqis.pet.situation.v1",
  "state": "connected",
  "reason": null,
  "generated_at": "2026-12-23T12:34:30Z",
  "base_url": "http://127.0.0.1:8888",
  "governance": { "score": 93, "passed": 45, "failed": 2, "total": 55 },
  "nine_chains": { "intelligence": { "score": 98.0, "blind": false }, "trust": { "score": 88.0, "blind": false } },
  "weakest_chain": "business",
  "bridges": { "healthy": 5, "total": 6 },
  "daemon": { "status": "running" },
  "inbox_pending": 6,
  "hotspots": [ { "type": "weakest_chain", "chain": "business", "score": 65.0 } ],
  "vitals": { "bpm": 65.0, "rhythm": "normal", "dominant": "alpha", "alerts_count": 0, "freshness_tier": "fresh", "source_age_sec": 27 },
  "vitals_reason": null,
  "uptime_hint": null
}
```

- 失败/关闭形态：`{ok:false, schema, state:"unavailable"|"disabled", reason, base_url, governance:null, nine_chains:null, weakest_chain:null, bridges:null, daemon:null, inbox_pending:null, hotspots:[], vitals:null, vitals_reason}`。
- `hotspots` 最多透传 5 条（母仓原始对象）；`nine_chains` 透传 9 链的 `{score,blind}`（不重算）。
- 错误 `reason` 与 W1 同口径：`unreachable` / `timeout` / `http_<code>` / `invalid_json` / `bad_payload` / `embodiment_disabled`。

## 3. 聚合快照扩展

`GET /api/pet/embodiment`（`siqqis.pet.embodiment.v1`）的 `capabilities` 新增：

```json
"situation": {
  "available": true,
  "reason": null,
  "governance": { "score": 93, "failed": 2 },
  "nine_chains_count": 9,
  "weakest_chain": "business",
  "vitals_bpm": 65.0,
  "vitals_freshness": "fresh"
}
```

顶层 `state`：有任一能力可用 → `connected`；全部不可用 → `unavailable`；关闭 → `disabled`。`reason` 取首个失败能力的原因。

## 4. 呈现与交互（`apps/pet/public/index.html`）

- **入口**：左栏 rail「态势」按钮（连接且治理分可得时附小标显示治理分，如 `93`；不可得隐藏）。托盘「态势（大王山）」。
- **面板**：标题「🌌 大王山态势」+ 状态胶囊（已连 dawangshan / 未连接 dawangshan / 具身模式已关闭）+ 关闭按钮。
- **内容区**（全部只读）：
  1. **治理**：`93 / 100` + 通过/失败/总数；失败数 > 0 时用警示色标出。
  2. **九链**：9 格小标（链名 + 分数；最低链高亮为最弱）。
  3. **体征**：心跳 bpm + rhythm + freshness + 脑电主导频段；`vitals:null` → 显示「体征未知（原因）」。
  4. **守护 / 专工待办 / 桥**：daemon.status · inbox_pending · bridges healthy/total。
  5. **热点**：`hotspots` 前 5 条（type + chain/score）。
- **不可达态**：面板写「未连上 dawangshan（reason）」+ 「数据未知」，不显示任何合成 0。
- **刷新**：随 15s 具身轮询刷新小标；面板打开时同步刷新内容（只在面板打开时重绘，避免后台无谓 DOM 写）。
- **归属**：`#situation-panel` 纳入自动点击穿透交互区、外点保持、Esc 关闭与 `closeOtherPanels`（打开任一面板互斥）。

## 5. 验收门

| 门 | 命令 | 覆盖 |
|---|---|---|
| 桥契约单测 | `node --test test/embodiment_bridge.test.js` | W1 用例 + situation：双路成功透传子集 / skyeye 失败 unavailable / vitals 失败字段级降级 / disabled 零请求 / 坏 JSON |
| 真机具身门 | `npm run test:situation` | Electron + mock skyeye/vitals：治理分小标、面板内容、不可达诚实态、关闭态 |
| 全量静态+行为门 | `npm run verify` | 新文件/路由顺序/DOM 入册 + 既有门不回归 |
| UI 回归 | `npm run test:ui` | 左栏/面板/布局既有断言 |

## 6. 回滚

`PET_EMBODIMENT=off` → disabled 零请求；删除 `getSituation`/`/api/pet/situation`/态势面板均为独立新增块，不影响 W1 收件箱与 1.0 三能力。
