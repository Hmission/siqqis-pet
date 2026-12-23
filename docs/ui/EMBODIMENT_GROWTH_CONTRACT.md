# 具身桥 · 成长 / 共振契约（W7）

> **W8 精简（2026-12-23）**：桌面成长面板只留「成长摘要 / 技能树总分 / 思维框架」三块；上下文增益、成长侧演化、共振不再展示（桥与 `/api/pet/growth` 响应字段不变）。

> 波次：W7（见 [EMBODIMENT_CAPABILITIES_ROADMAP](EMBODIMENT_CAPABILITIES_ROADMAP.md)）。
> 结论先行的真源核实（2026-12-23）：`/api/siqqis/growth` **已退役**（零消费，`body_projection.py:56` 注明成长信号只经 observation 的 growth 通道）；
> 在役真源 = **`GET /api/siqqis/observation`** 的 `channels[id=growth]`（`schema: siqqis.observation.v1`，audience=king）。
> **共振（social）无 HTTP 真源**（`F:\siqqis\social` 为客户端 JS 库，无服务端路由）→ 本轮不造假卡，如实标「未就绪（待 siqqis 侧 HTTP 接口）」。

## 1. 上游真源（只读）

| 端點 | 用到的字段 |
|---|---|
| `GET /api/siqqis/observation` | `schema`、`generated_at`、`headline`、`channels[]` 中 `id=="growth"` 的 `{status,label,value{skill_tree,thinking,context_gain,evolution},empty_reason,freshness{age_sec,tier}}` |

- 单路请求；无 growth 通道 → `unavailable` + `reason:"growth_channel_missing"`；observation 请求失败 → `unavailable` + 统一 reason。
- 通道 `status`（measured/warming/missing…）原样透传，不把 warming/missing 改写成 measured；字段缺测为 `null`，不补 0。

## 2. 冻结响应 `siqqis.pet.growth.v1`

`GET /api/pet/growth`（只读）：

```json
{
  "ok": true,
  "schema": "siqqis.pet.growth.v1",
  "state": "connected",
  "reason": null,
  "generated_at": "2026-12-23T13:10:00Z",
  "base_url": "http://127.0.0.1:8888",
  "channel": { "status": "measured", "empty_reason": null, "freshness_tier": "unknown", "age_sec": null },
  "skill_tree": { "status": "available", "total_score": 41.5, "total_max": 0, "percentage": null, "data_available": true },
  "thinking": { "status": "available", "verdict": "active", "nodes_total": 18, "edges_total": 22, "usage_total": 5366 },
  "context_gain": { "status": "available", "note_count": 7, "item_count": 7, "clarity_score": 0.857, "has_notes": true },
  "evolution": { "status": "available", "total": 2, "pending": 2, "accepted": 0, "rejected": 0, "acceptance_rate_pct": null }
}
```

- 失败/关闭形态：`{ok:false, schema, state:"unavailable"|"disabled", reason, base_url, channel:null, skill_tree:null, thinking:null, context_gain:null, evolution:null}`。
- 错误 `reason` 与 W1–W6 同口径：`unreachable` / `timeout` / `http_<code>` / `invalid_json` / `bad_payload` / `growth_channel_missing` / `embodiment_disabled`。

## 3. 聚合快照扩展

`GET /api/pet/embodiment` 的 `capabilities` 新增：

```json
"growth": { "available": true, "reason": null, "channel_status": "measured", "skill_tree_score": 41.5, "thinking_nodes": 18, "clarity_score": 0.857 }
```

## 4. 呈现与交互（`apps/pet/public/index.html`）

- **入口**：左栏 rail「成长」按钮 + 托盘「成长（siqqis）」。
- **面板**：标题「📈 成长」+ 状态胶囊 + 关闭按钮；只读分块：
  1. **技能树**：`total_score` / `total_max` / `percentage` / `data_available`（缺测写 `?`，不写 0）。
  2. **思维框架**：`verdict` / 节点数 / 边数 / 使用量。
  3. **上下文增益**：笔记数 / 条目数 / `clarity_score` / 是否有笔记。
  4. **成长侧演化**：total / pending / accepted / rejected / 接受率。
  5. 通道状态行：`channel.status` + freshness（age 秒或 `?`）；`empty_reason` 非空时写原因。
  6. **共振（social）**：固定如实说明「未就绪：siqqis 侧暂无 HTTP 接口」。
- **不可达/关闭**：面板写「未连上 dawangshan（reason）。成长数据未知，不做估算。」/「具身模式已关闭（PET_EMBODIMENT=off）。」
- **刷新**：随 15s 具身轮询（`capabilities.growth`）；面板打开时调 `/api/pet/growth`。
- **归属**：`#growth-panel` 纳入点击穿透交互区、Esc、外点保持、`closeOtherPanels` 互斥。

## 5. 验收门

| 门 | 命令 | 覆盖 |
|---|---|---|
| 桥契约单测 | `node --test test/embodiment_growth.test.js` | 连通归一 / 无 growth 通道→growth_channel_missing / observation 失败 unavailable / warming·missing 原样透传 / 缺测 null / disabled 零请求 / snapshot 汇总 |
| 真机具身门 | `npm run test:growth` | Electron + mock：四分块+通道状态+共振未就绪说明、空/缺测诚实、不可达/关闭零请求 |
| 全量门 | `npm run verify` + `npm run test:ui` + W1–W6 真机回归 | 新文件/路由/DOM 入册 + 既有门不回归 |

## 6. 回滚

`PET_EMBODIMENT=off` → disabled 零请求；W7 全为新增块，不影响 W1–W6 与 1.0 三能力。只读无写路径。
`F:\siqqis\social` 待 siqqis 侧提供 HTTP/契约接口后再开「共振」子波次（不提前造 UI 壳）。
