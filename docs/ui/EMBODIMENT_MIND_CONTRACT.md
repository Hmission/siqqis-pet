# 具身桥 · 记忆 / 会话契约（W4）

> **W8 撤回（2026-12-23）**：记忆/会话属内部自省，桌面入口已撤下（留 8888 控制台）：`getMind` / `GET /api/pet/mind` / rail / 面板四件同删。本文档仅作历史契约留档。

> 波次：W4（见 [EMBODIMENT_CAPABILITIES_ROADMAP](EMBODIMENT_CAPABILITIES_ROADMAP.md)）。
> 目标：把 dawangshan 的**今日会话记忆**与**心智态**（未兑现承诺 / 身份漂移 / 并行会话 / 上下文利用）以**只读**方式搬进桌宠。
> 只读：不改记忆、不写快照、不建第二记忆真源；缺测/空数据如实显示（不补 0、不造内容）。

## 1. 上游真源（只读）

| 端點 | 用到的字段 |
|---|---|
| `GET /api/dawangshan/session-memory` | `date`、`total`、`entries[{time,summary,agent,status,files}]`、`empty_reason`、`empty_message_cn` |
| `GET /api/dawangshan/mind-full` | `context_utilization{used_ratio,used_tokens_est,window_cap,data_source,quality{status}}`、`unfulfilled_promises{count,items[{id,title,kind}]}`、`mr_violations_recent{count,items[]}`、`identity_drift{drift_index,mirror_snapshot_age_sec,selected_mirror,brief}`、`fork_awareness{peer_count,peers[{sid,agent,last_seen_sec}],stale_entries_count,quality{status}}` |

- 两路并发；主源 = `mind-full`（失败 → 整个 `unavailable`）；`session-memory` 失败 → `session:null` + `session_reason`（字段级诚实）。
- `session-memory` 今日文件未生成属正常空态：`empty_reason="no_data_yet"` + `empty_message` 如实呈现（**不是错误**）。
- 数值缺测为 `null`（如 `context_utilization.used_ratio=null` 且 `quality.status="missing"` → 界面写「上下文利用：上游未暴露」）。

## 2. 冻结响应 `siqqis.pet.mind.v1`

`GET /api/pet/mind`（只读）：

```json
{
  "ok": true,
  "schema": "siqqis.pet.mind.v1",
  "state": "connected",
  "reason": null,
  "generated_at": "2026-12-23T12:55:00Z",
  "base_url": "http://127.0.0.1:8888",
  "session": {
    "date": "2026-12-23",
    "total": 0,
    "entries": [],
    "empty_reason": "no_data_yet",
    "empty_message": "docs/_cursor_session/2026-12-23.md 尚未生成"
  },
  "session_reason": null,
  "mind": {
    "generated_at": "2026-12-23T20:52:13+08:00",
    "context": { "used_ratio": null, "used_tokens_est": null, "window_cap": null, "quality_status": "missing", "data_source": "missing" },
    "promises": { "count": 1, "items": [ { "id": "-", "title": "task_contract 尚未 ready…", "kind": "question" } ] },
    "violations": { "count": 0, "items": [] },
    "drift": { "index": 0.007, "mirror_age_sec": 294, "mirror": "mirror_opus_ccn", "brief": "心跳 OK · …" },
    "peers": { "count": 2, "stale": 4, "items": [ { "sid": "afa6d164", "agent": "nv-yao", "last_seen_sec": 20 } ] }
  },
  "mind_reason": null
}
```

- 失败/关闭形态：`{ok:false, schema, state:"unavailable"|"disabled", reason, base_url, session:null, session_reason, mind:null, mind_reason}`。
- 归一规则：`entries` 最多 30 条透传；`promises.items` / `peers.items` 最多 10 条；字符串统一 `String`；缺测 `null`；`ok!==true` / 非对象 → `bad_payload` 或透传上游 `error`。
- 错误 `reason` 与 W1–W3 同口径：`unreachable` / `timeout` / `http_<code>` / `invalid_json` / `bad_payload` / `embodiment_disabled`。

## 3. 聚合快照扩展

`GET /api/pet/embodiment` 的 `capabilities` 新增：

```json
"mind": { "available": true, "reason": null, "promises_count": 1, "peers_count": 2, "session_total": 0 }
```

## 4. 呈现与交互（`apps/pet/public/index.html`）

- **入口**：左栏 rail「记忆」按钮 + 托盘「记忆（会话与心智）」。
- **面板**：标题「🧠 记忆 · 会话」+ 状态胶囊 + 关闭按钮；内容只读分块：
  1. **今日会话记忆**：日期 + 条目（时间/摘要/专工/状态/文件）；空数据写 `empty_message`（如「今日会话文件尚未生成」）；失败写 `session_reason`。
  2. **待兑现承诺**：`count` + 条目（标题 + kind）；0 条写「无」。
  3. **身份漂移**：`drift_index` + 镜像名 + 快照龄（秒）。
  4. **并行会话**：`peers`（agent / sid / last_seen_sec）+ 陈旧条数（stale）。
  5. **上下文利用**：`used_ratio`/tokens/cap；上游缺失时写「上游未暴露（quality=missing）」，不写 0%。
  6. **MR 违规近况**：`violations.count`（0 → 无）。
- **不可达/关闭**：面板写「未连上 dawangshan（reason）。记忆与心智未知，不做估算。」/「具身模式已关闭（PET_EMBODIMENT=off）。」
- **刷新**：随 15s 具身轮询刷新（`capabilities.mind` 汇总）；面板打开时调 `/api/pet/mind` 重绘。
- **归属**：`#mind-panel` 纳入点击穿透交互区、Esc、外点保持、`closeOtherPanels` 互斥。

## 5. 验收门

| 门 | 命令 | 覆盖 |
|---|---|---|
| 桥契约单测 | `node --test test/embodiment_mind.test.js` | 双路成功归一 / mind 失败 unavailable / session 失败字段级降级 / `no_data_yet` 空态透传 / 缺测为 null / disabled 零请求 / snapshot 汇总 |
| 真机具身门 | `npm run test:mind` | Electron + mock：面板各分块渲染、空态与 null 场景诚实、不可达/关闭态、零上游请求 |
| 全量门 | `npm run verify` + `npm run test:ui` | 新文件/路由/DOM 入册 + 既有门不回归 |

## 6. 回滚

`PET_EMBODIMENT=off` → disabled 零请求；W4 全为新增块，不影响 W1–W3 与 1.0 三能力。只读能力无写路径。
