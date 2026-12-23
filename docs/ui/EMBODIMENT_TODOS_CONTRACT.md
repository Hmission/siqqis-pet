# 具身桥 · 待办 / 审批（演化待决策）契约（W3）

> 波次：W3（见 [EMBODIMENT_CAPABILITIES_ROADMAP](EMBODIMENT_CAPABILITIES_ROADMAP.md)）。
> 目标：把 dawangshan 的**待大王审批的演化建议**搬进桌宠：只读列表 + 显式两段式确认的 接受 / 拒绝。
> 语义锚点（已核实母仓实现）：`accept` 只把谱系条目标为 `accepted`（`approved_by=cli_accept`），**不会自动执行**（应用仍需 `--apply`）；`reject` 标为 `rejected`。1 人审批铁律 → 只有大王在桌宠上的显式确认才发写请求。

## 1. 上游真源（只读 + 受控写）

| 端點 | 语义 |
|---|---|
| `GET /api/dawangshan/evolution/pending` | `{ok, pending_count, pending:[{suggestion_id, created_at, source, metrics_snapshot, parent_id, human_summary, decision_level, decision_label}]}` |
| `POST /api/dawangshan/evolution/accept/{suggestion_id}` | `{ok, action:"accept", suggestion_id}` / `{ok:false, error}` |
| `POST /api/dawangshan/evolution/reject/{suggestion_id}` | `{ok, action:"reject", suggestion_id}` / `{ok:false, error}` |

- 仅本机回环；写操作在桌宠侧必须过写闸门（同源 + JSON + `x-pet-token`）+ **两段式确认**（点「接受/拒绝」→ 出现确认条 → 再点「确认」才发请求）。
- `suggestion_id` 必须匹配 `^[A-Za-z0-9_-]{1,80}$`，防路径注入；`action` 只允许 `accept` / `reject`。

## 2. 冻结响应 `siqqis.pet.todos.v1`

`GET /api/pet/todos`（只读）：

```json
{
  "ok": true,
  "schema": "siqqis.pet.todos.v1",
  "state": "connected",
  "reason": null,
  "generated_at": "2026-12-23T12:50:00Z",
  "base_url": "http://127.0.0.1:8888",
  "pending_count": 3,
  "items": [
    {
      "id": "360fa7e1-...",
      "summary": "星图双向对齐：total_drifts=2（见 starmap_alignment_report）",
      "source": "starmap_drift",
      "created_at": "2026-12-23T06:01:14.519793+00:00",
      "decision_level": "system",
      "decision_label": "系统可自决",
      "recommendation": "星图双向对齐：total_drifts=2（见 starmap_alignment_report）"
    }
  ]
}
```

- 失败/关闭形态：`{ok:false, schema, state:"unavailable"|"disabled", reason, base_url, pending_count:null, items:[]}`。
- 上游 `ok!==true` → `unavailable` + 透传 `error`；`pending` 非数组 → `bad_payload`；数值缺测为 null，不补 0。

### 写操作

`POST /api/pet/todos/decide`（过写闸门）：

```json
{ "id": "<suggestion_id>", "action": "accept" | "reject" }
```

- 成功：`{ok:true, state:"connected", reason:null, action, suggestion_id}` → 界面随后重读列表与快照（不乐观假删除）。
- 失败：`{ok:false, state:"unavailable"|"connected", reason}`（`http_<code>` / 上游 `error` / `invalid_id` / `invalid_action`），界面弹告警气泡，条目保留。

## 3. 聚合快照扩展

`GET /api/pet/embodiment` 的 `capabilities` 新增：

```json
"todos": { "available": true, "reason": null, "pending_count": 3 }
```

`getSnapshot()` 并发拉取 inbox / situation / todos（母仓 `/pending` 实测 ~90ms）。顶层 `state` 仍为「任一能力可用即 connected」。

## 4. 呈现与交互（`apps/pet/public/index.html`）

- **入口**：左栏 rail「待办」按钮（琥珀色计数徽章 = `pending_count`；0/未知隐藏）+ 托盘「待办（演化待决策）」。
- **面板**：标题「📋 待你确认」+ 状态胶囊 + 关闭按钮；每项显示 `summary`、`decision_label`、`source`、时间；`recommendation` 与 summary 不同时补一行说明。
- **两段式确认**：点「接受」或「拒绝」→ 条目内出现确认条（文案明确「接受只记录审批，不会自动执行（仍需 apply）」/「拒绝将把该建议标为 rejected」）→ 点「确认」才发 `POST /api/pet/todos/decide`；点「取消」还原。
- **刷新**：随 15s 具身轮询更新徽章与（打开时的）面板；成功写入后重读列表与快照；失败弹告警不删条目。
- **新待办提醒**：首载静默；仅 `pending_count` 上升时报「有 N 条演化建议待你确认」（`notify` kind=waiting）。
- **不可达/关闭**：面板写「未连上 dawangshan（reason）。待决策列表未知，不做估算。」/「具身模式已关闭（PET_EMBODIMENT=off）。」（`#todos-panel` 纳入点击穿透交互区、Esc、外点保持、`closeOtherPanels` 互斥。）

## 5. 验收门

| 门 | 命令 | 覆盖 |
|---|---|---|
| 桥契约单测 | `node --test test/embodiment_todos.test.js` | pending 透传/归一 / 上游失败 unavailable / 非数组 bad_payload / disabled 零请求 / decide 合法与非法入参 / accept·reject 转发 / snapshot 汇总 |
| 真机具身门 | `npm run test:todos` | Electron + mock：徽章、列表、两段式确认接受/拒绝、失败保留、不可达/关闭诚实态 |
| 全量门 | `npm run verify` + `npm run test:ui` | 新文件/路由/DOM 入册 + 既有门不回归 |

## 6. 回滚

`PET_EMBODIMENT=off` → disabled 零请求；W3 全部为新增块（`getTodos`/`decideSuggestion`/`/api/pet/todos*`/待办面板），不影响 W1/W2 与 1.0 三能力。**真实谱系写操作只在用户于面板显式两次确认后发生**。
