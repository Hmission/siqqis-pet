# 具身桥 · 成长 / 共振契约（W7）

> **0.6.1 结构化重做（2026-12-27）**：桌面成长面板从三行只读摘要升级为 5 张结构化卡片（成长通道 / 技能树进度环 / 思维框架条形图 / 上下文增益 / 演化）+ 「刷新」+ 每卡「查看口径/收起口径」展开；桥与 `/api/pet/growth` 响应字段不变；缺测/缺百分比不伪造；共振仍如实标注未就绪。

> 波次：W7（见 [EMBODIMENT_CAPABILITIES_ROADMAP](EMBODIMENT_CAPABILITIES_ROADMAP.md)）。
> 结论先行的真源核实（2026-12-23）：`/api/siqqis/growth` **已退役**（零消费，`body_projection.py:56` 注明成长信号只经 observation 的 growth 通道）；
> 在役真源 = **`GET /api/siqqis/observation`** 的 `channels[id=growth]`（`schema: siqqis.observation.v1`，audience=king）。
> **共振（social）无 HTTP 真源**（`social/`（本仓内） 为客户端 JS 库，无服务端路由）→ 本轮不造假卡，如实标「未就绪（待 siqqis 侧 HTTP 接口）」。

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
  "base_url": "http://127.0.0.1:8899",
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

- **入口**：左栏 rail「成长」按钮 + 托盘「成长（硅炁）」。
- **面板**：实色卡片（`--surface-solid`）；标题「📈 成长」+ 状态胶囊 + 「刷新」按钮 + 关闭按钮；滚动区为 5 卡 + 更新时间：
  1. **成长通道**（整行卡）：`通道状态 <中文>` 芯片 + `新鲜度 <中文>`（age 秒）+ `原因 <中文>`（empty_reason 非空时）；warming 原样透传不改写成 measured。
  2. **技能树**：总分 + `growth-ring` 进度环（仅 `percentage` 为数字时填充，否则 `is-empty` 并写「满分口径未提供（不伪造完成度）」）+ `data_available` 徽标。
  3. **思维框架**：verdict 徽标 + 节点 / 关系 / 使用三条横向条形图（按三项最大值归一，0 如实显示并注明「尚无调用记录」）。
  4. **上下文增益**：笔记数 / 条目数 / 清晰度（0..1→百分比，缺失显示未知）/ 是否有笔记 统计块。
  5. **演化**：总数 / 待处理 / 已接受 / 接受率 统计块；`status=missing` 或全空显示「演化统计未提供（缺失显示未知，不补 0）」。
  6. 每卡带「查看口径/收起口径」按钮（`aria-expanded` 同步，展开状态在轮询刷新间保持）；底部显示数据更新时间 `generated_at`。
- **交互**：`#growth-refresh` 手动重新拉取 `/api/pet/growth`（按钮禁用/「刷新中…」→ 恢复）；打开期间仍随 15s 具身轮询自动刷新；打开/关闭纳入 `closeOtherPanels`/Esc/点击穿透。
- **诚实/不可达**：缺测值写「未知」不补 0；不可达写「未连上硅炁（reason）。成长摘要未知，不做估算。」；关闭写「具身模式已关闭（PET_EMBODIMENT=off）。」；`growth_channel_missing` 明确写原因。

## 5. 验收门

| 门 | 命令 | 覆盖 |
|---|---|---|
| 桥契约单测 | `node --test test/embodiment_growth.test.js` | 连通归一 / 无 growth 通道→growth_channel_missing / observation 失败 unavailable / warming·missing 原样透传 / 缺测 null / disabled 零请求 / snapshot 汇总 |
| 真机具身门 | `npm run test:growth` | Electron + mock（10 PASS）：5 卡结构（通道/技能树/思维框架/上下文增益/演化）+ 进度环/条形图/统计块/更新时间、口径展开收起（aria-expanded）、刷新触发新请求、warming/缺测诚实、不可达/关闭零请求 |
| 全量门 | `npm run verify` + `npm run test:ui` + W1–W6 真机回归 | 新文件/路由/DOM 入册 + 既有门不回归 |

## 6. 回滚

`PET_EMBODIMENT=off` → disabled 零请求；W7 全为新增块，不影响 W1–W6 与 1.0 三能力。只读无写路径。
`social/`（本仓内） 待 siqqis 侧提供 HTTP/契约接口后再开「共振」子波次（不提前造 UI 壳）。
