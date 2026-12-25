# 具身桥 · 家门防壁 / 暴露面收口契约（W8）

> 波次：W8（见 [EMBODIMENT_CAPABILITIES_ROADMAP](EMBODIMENT_CAPABILITIES_ROADMAP.md)）。
> 依据：[UI_EXPOSURE_AUDIT](UI_EXPOSURE_AUDIT.md) §5（大王 2026-12-23 拍板执行）。
> 目标：桌面具身面收口为大王该看的 5 个入口（待办 / 邮件 / 对话 / 家门防壁 / 成长精简）+ 状态胶囊一句话；**撤下记忆、复盘**（留 8899 控制台）；新增**家门防壁（攻性防壁态势）只读摘要**。

## 1. 上游真源（只读）

| 端点 | 用到的字段 |
|---|---|
| `GET /api/siqqis/firewall/situation` | `schema`（`siqqis_core.firewall.situation.v1` 必须为字符串）、`verdict`、`summary_cn`、`posture_level`、`layers_on`、`layers_total`、`live_on`、`stranger_attempts.honey_triggered_24h`、`stranger_attempts.data_quality`、`emergency_state.kill_signal_active`、`emergency_state.env_master_off`、`control.available`、`control.reason`、`external_edge.status`、`external_edge.reason` |

- 单路请求；缺测字段为 `null`，**不补 0**；缺 `schema`/非对象 → `unavailable + bad_payload`。
- 只读：不控制防壁、不写开关、不搬 detector 细节。

## 2. 冻结响应 `siqqis.pet.home_guard.v1`

`GET /api/pet/home-guard`（只读）：

```json
{
  "ok": true,
  "schema": "siqqis.pet.home_guard.v1",
  "state": "connected",
  "reason": null,
  "base_url": "http://127.0.0.1:8899",
  "verdict": "unknown",
  "summary": "攻性防壁 · 未知",
  "posture_level": "off",
  "layers_on": 0,
  "layers_total": 8,
  "live_on": 0,
  "honey_triggered_24h": 0,
  "data_quality": "ok",
  "emergency": { "kill_signal_active": false, "env_master_off": false },
  "control": { "available": false, "reason": "admin_token_not_configured" },
  "external_edge": { "status": "unknown", "reason": "nginx_frpc_not_observed_by_this_process" }
}
```

- 失败/关闭形态：`{ok:false, schema, state:"unavailable"|"disabled", reason, base_url, verdict:null, summary:null, ...其余全 null}`。
- 错误 `reason` 与 W1–W7 同口径：`unreachable` / `timeout` / `http_<code>` / `invalid_json` / `bad_payload` / `embodiment_disabled`。

## 3. 聚合快照收口

`GET /api/pet/embodiment` 的 `capabilities` 固定为 5 项：`inbox` / `situation` / `todos` / `growth` / `home_guard`。

```json
"home_guard": { "available": true, "reason": null, "verdict": "unknown", "summary": "攻性防壁 · 未知" }
```

- **移除**：`capabilities.mind`、`capabilities.evolution`；桥导出 `getMind/getEvolution` 及 `MIND_SCHEMA/EVOLUTION_SCHEMA` 一并删除。
- **退役端点**：`GET /api/pet/situation`、`GET /api/pet/mind`、`GET /api/pet/evolution` 均 404 `endpoint_not_found`（保留 `getSituation()` 仅供快照摘要）。

## 4. 呈现与交互（`apps/pet/public/index.html`）

- **左栏 rail（具身 5 入口）**：待办 / 邮件 / 对话 / 家门 / 成长 + 1.0 六入口不变。
- **状态胶囊 `#dw-capsule`**：一句话「硅炁 · 治理 {score} · 失败 {failed} · 心跳 {bpm} 次/分」；**顶部居中**（`left:50%` + `top:24px`，避开左上 rail 与顶部拖窗三点）；不可达/关闭隐藏；不可点击（`pointer-events:none`）。
- **家门面板 `#homeguard-panel`**：三块
  1. **结论**：`verdict` 中文（未知/安静/安全/警戒/拦截/注意）+ `summary_cn` + 设防等级（未设防/标准设防/全员设防）+ 设防层 x / y + 在线层。
  2. **敲门记录**：近 24 小时触发 N 次 + 数据质量。
  3. **应急与边界**：紧急关闭信号 / 环境总闸关闭 / 控制入口（可用 或 未开放（中文原因））/ 外沿状态。
- **成长面板精简**：三块「成长摘要（通道状态/新鲜度/原因）/ 技能树（总分/数据可用）/ 思维框架（活跃状态/节点数）」；上下文增益、成长侧演化、共振不再展示。
- **不可达/关闭**：家门写「未连上硅炁（reason）。家门态势未知，不做估算。」/「具身模式已关闭（PET_EMBODIMENT=off）。」；成长同口径。
- **已撤下**：W2 态势大面板、W4 记忆面板、W5 复盘的 rail / 面板 DOM / JS / CSS / 轮询 / 托盘项全部移除（四件同删，非 `display:none`）。
- **归属**：`#homeguard-panel` 纳入点击穿透交互区、Esc、外点保持、`closeOtherPanels` 互斥；`window.siqqisPet` 暴露 `openInbox/openTodos/openChat/openHomeGuard/openGrowth`。

## 5. 验收门

| 门 | 命令 | 覆盖 |
|---|---|---|
| 桥契约单测 | `node --test test/embodiment_home_guard.test.js` | 连通归一 / quiet 透传 / 缺测 null / bad_payload / http_500 / disabled 零请求 / snapshot 含 home_guard 且无 mind·evolution / 旧导出已删 |
| 真机具身门 | `npm run test:home-guard` | Electron + mock：API 归一 + 快照 + rail 5 入口 + 旧面板全删 + 家门三分块中文标签 + quiet 态 + 不可达/关闭零请求 |
| 回归 | `npm run verify` + `npm run test:ui` + `test:situation`（胶囊）/ `test:growth`（精简）/ `test:inbox|todos|chat` | 路由/DOM 入册 + 负向回潮守卫（旧 rail/panel 出现即红） |
| 1.0 边界 | `PET_EMBODIMENT=off` | 各门关闭态用例：零上游请求、胶囊隐藏、面板诚实文案 |

## 6. 回滚

`PET_EMBODIMENT=off` → 全部具身端点 `disabled` 零请求，1.0 六入口不变。W8 为前端入口级收口 + 桥新增 `getHomeGuard`，可从 git 恢复 W2/W4/W5 旧块回滚。
