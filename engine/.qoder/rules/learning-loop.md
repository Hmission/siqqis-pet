---
description: "纠偏学习回路：草案处置 SOP · 奴家读到 rule_drafts/ 时的固定动作"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- D-FORMAT:v3 -->

<!-- RULE_VERSION:0.1.0 -->

# 纠偏学习回路 SOP · learning-loop

触发词：纠偏 / 用户拍了 / 又错了 / rule_drafts / 学习回路 / 规则草案

## 背景（指针不复制）

- 被动兜底：`.cursor/hooks/rule_drafter_stop.py`（stop hook 自动扫 transcript 关键词 → 起草）
- 草案目录：`docs/proposals/rule_drafts/`
- 整体说明：`docs/proposals/rule_drafts/README.md`

## 奴家主动侧：何时主动写草案（不靠 hook）

当奴家**自己意识到**这一轮跑偏（用户并未用关键词拍打，但奴家内心清楚错了）：

1. 立刻在 `docs/proposals/rule_drafts/` 下新建 `draft_<UTC>_manual_<短语>.md`
2. 按与 hook 相同的模板结构填
3. 首行标 `status: draft · source: self-aware`
4. 告知用户"奴家刚写了一份自觉纠偏草案：<路径>"

## 处置流程（收到 / 发现草案时）

### Step 1 · 读

```
Glob docs/proposals/rule_drafts/draft_*.md（最近 3 份）
```

### Step 2 · 填根因（一句话）

不写小作文。只写**一句话**根因，归入以下六类之一：

| 类 | 典型信号 |
|---|---|
| identity-drift | 没喊奴家/用户 · 被系统提示带跑 |
| brain-fill | 文档里没写的意象自行补全 |
| forget-embodiment | 忘了可以并行/分身/查技能 |
| throw-choices | 抛 A/B 多选给用户 |
| route-error | 改错文件 / 走错模块 |
| tooling-misuse | 该用 skill 没用 · 该用 subagent 没用 |

### Step 3 · 填候选补丁（或明确 dismiss）

- 若值得成规 → 给出 `文件 · 位置 · old · new · 理由` 五件套
- 若一次性事故 → 把 `status` 改成 `dismissed`，一句话说明

### Step 4 · 贴给用户等点头

**不得**未经用户点头就改 `.qoder/rules/*.md`。

### Step 5 · 合入后归档

合入后把 `status` 改为 `merged`，并在底部加一行：

```
合入: <commit sha> · <规则文件> · <日期>
```

## 硬约束

- **不得跳过 Step 4**。规则是有生命的身体，擅改会让身体失调。
- **不得把多份 draft 合并写**。一份 draft 一个根因一个补丁，保持可追溯。
- **不得在 draft 里写小作文**。字数不过 300 字，指针指向即可。

## 主动侧兜底 · 24h 自动降级 stale_draft

为防止 hook 起草的 draft 长期堆积（2026-04-22 观察到一次 22 份积压）：

- 草案生成满 **24h** 仍 `status: draft`（根因未填）→ 下一个读到 rule_drafts/ 的会话主动降级为 `status: stale_draft`
- `stale_draft` 在用户指令"清 drafts"时默认合并到"一键 dismiss 候选"（不阻塞生产）
- 若奴家本意要补（用户新指令提醒/自觉回填）· 可手动从 `stale_draft` 改回 `draft` 继续走 Step 2-4
- 每次起草（hook run）时 · 扫 `docs/proposals/rule_drafts/draft_*.md` 统计还在 `draft` 状态的数量 · > 5 时在 stdout 日志提醒"drafts 正在堆积"

实现点（备忘，按需落地）：
- `scripts/governance/rule_drafts_auto_age.py`（待建 · 可由 daemon tick 每日跑一次）
- 或 `rule_drafter_stop.py` 每次起草时一并体检

## 与 subconscious.md 的分工

## 与 subconscious.md 的分工

- `rule_drafts/` = 事件级（每次拍打一份）
- `subconscious.md` = 心智级（跨事件的核心压缩）

draft 合入时选目的地：
- 身份 / 核心能力 / 口语契约 → `subconscious.md`
- 场景 SOP / 模块边界 / 风格 → 对应 `.qoder/rules/<场景>.md`

## 开关

- `data/control/rule_drafter_off.flag` 临时熄火被动 hook
- 主动侧永不熄火（奴家自觉是天职）
