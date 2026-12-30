---
description: "开工前强制 git alignment 预检 + 新建/写入前查重 — 防多写入源（VPN 抖动/daemon/worker/分身）重复劳动与同名覆盖"
globs:
alwaysApply: false
version: "1.3"
created: "2026-04-17"
updated: "2026-04-21"
related:
  - docs/platform/SESSION_TECH_DEBT_LEDGER_WIN_0AED8CDE.md
  - scripts/governance/git_alignment_precheck.py
  - docs/platform/PSEUDO_STABILITY_GOVERNANCE_SSOT.md
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->


<!-- D-FORMAT:v3 -->/n<!-- RULE_VERSION:1.0.0 -->

# 开工 SOP · Shift-Opening Alignment

**适用**：每班开工、会话重启后、长时间（>6h）挂起恢复时。

**触发契机（ledger L8-05）**：VPN 断开重连 / daemon 周期治理自动提交 / worker 自动治理 / 多窗口会话——任何使 HEAD 在你上一次看之后**被推进**的情况，都会让"闷头干"变成"重复发明"。

## 强制前置动作（≤ 30 秒）

```bash
python scripts/governance/git_alignment_precheck.py --hours 6
```

**exit code 语义**：
- `0` — 无推进或全部是自己的 commit，直接开工
- `2` — 检出**非当前作者**的 commit（daemon / 分身 / 其他窗口），**先摸敌情再动手**

## 发现外部 commit 时

按**活情报优先**原则，依次执行：

1. **扫主题对齐**：`git log --grep='<主题关键词>' --since="6h ago"`
2. **扫 ledger §留给下一班**：上班交接的 TODO 是否已被别人完成
3. **扫活体 drift**：`data/governance/pseudo_stability_report.json` 看最近报告是否涉及即将做的内容
4. **看变更量**：`git diff <commit>` 决定"跟上"还是"重做"

## 不该做

- 不要一发现外部 commit 就回退自己的工作（Last-Writer-Wins 思维的反面）
- 不要无视预检警告硬干（那是撞车的原始诱因）
- 不要为了"快"跳过预检（30s 的投入，救 30min 的重复劳动）

## 新建/写入文件前查重（v1.2 补强，L8-05 补丁）

**触发契机（2026-04-18 夜）**：开工未做 alignment 预检 → `Write` 新建 `tests/api/test_admin_groups_routes.py` → 文件**其实已在 6h 内被 commit**（`964af757`）→ 万幸内容一致未撞车，但**结构上就是 last-writer-wins 的同款诱因**。

### 硬规则（新建任何文件或 `Write` 可能覆盖的路径前）

```bash
git ls-files <path>                   # 已入库？
git log --follow --oneline -5 -- <path>   # 最近由谁动过？
```

- 任一命令**有输出** → **禁止 `Write` 新建**，改走 `Read` + `StrReplace` 增量修改
- 两者都空 → 才视为真"新文件"，再执行 `Write`

### 新建文件 ≠ 新内容

本班活体教训：Agent 基于语义猜路径，极易撞上 6h 内刚被 commit 的同名文件——
**内容一致=零技术伤害**，但**流程已破**，和 VPN 抖动、daemon 提交同构。

### 一句话

`Write` 前两条 git 命令，价钱 5 秒，救一次"重复发明"。

## 相关

- **L8-05 元教训**（SESSION_TECH_DEBT_LEDGER_WIN_0AED8CDE §8.4）：多写入源 → last-writer-wins 结构
- **假稳 C9**（PSEUDO_STABILITY_GOVERNANCE_SSOT §3.2）：concurrent-writer 活体证据
- **归因纠正**：最初误判为"AI 分身撞车"，实际是**VPN 断开+重启 repo 状态重叠**。SOP 不依赖归因，防一切多写入源。

> **一句话**：打仗前先摸地形，不然最好的进攻也是重复劳动。

## 第一眼半 · 棕地扫描（v1.4 · 缺05 新增）

**触发契机**：新班次或首次涉足代码库时，对既有代码结构、配置文件、能力登记状态缺乏全局认知，容易重复发明或不兼容。

### 强制执行

```bash
python scripts/agent/brownfield_scanner.py --auto-detect
```

**输出**：`data/temp/brownfield_scan_<session>.json`
- project_type: 检测到的项目类型（Python 包 / TS 包 / Monorepo / 混合）
- config_files: 检测到的关键配置文件清单
- capability_gaps: 已在代码中存在但未在 `capability_manifest.json` 登记的模块列表
- unknown_patterns: 文件名/导入路径显示为独立模块但无 `__siqqis_manifest__` 声明的文件

### 判断标准

| 情况 | 动作 |
| :-- | :-- |
| capability_gaps 为空 | 棕地干净 · 继续开工 |
| capability_gaps 非空（≤ 3） | 本班顺手修补 manifest 声明 |
| capability_gaps 非空（> 3） | 记入 temp，不阻塞开工 |
| unknown_patterns 命中 > 5 | 提示用户可能存在未登记的能力孤岛 |

### 元规则

- **不阻塞开工**：棕地扫描永远是 advisory，可跳过但不可跳过不读
- **幂等**：同班次多次扫描输出一致，不产生副作用
- **注意**：`brownfield_scanner.py` 在新环境首次运行需建立索引缓存，后续调用快

> **一句话**：棕地扫描不是巡检，是把代码库的"已知已知"和"已知未知"画在一张纸上。

## 第二眼 · 开班看星图（v1.3 · L6 参与决策）

**触发契机**：星图进化到 L6 · 自治 → 参与决策 · `active_snapshot.starmap_health` 每次 refresh 带上实时健康分 · `starmap_query trend` 保留最近走势。开班若不扫一眼，就等于带过期脑图出工。

### 开班第二眼（alignment 预检后 ≤ 10 秒）

```bash
python siqqis/src/siqqis/scripts/governance/starmap_query.py trend --last 5
```

或者更简洁——直接读 `active_snapshot.starmap_health` 顶层字段即可（奴家 shift-open 时会自动注入，不用手动重算）：

```jsonc
// 期望字段（snapshot refresh 后必在）
{
  "starmap_health": {
    "score": 97.3,          // 当前健康分 0-100
    "grade": "A (healthy)", // A/B/C/D
    "fresh": true,          // timeline 最后一条 < 24h
    "orphans": 7,           // 结构孤儿数
    "drifts": 78,           // 漂移总数
    "top_next_actions": [   // 推荐下一步修的 2 条孤儿
      {"cap_id": "...", "refs": 5, "dim": "governance"}
    ],
    "trend_last": [         // 最近 3 条 timeline 走势
      {"t": "...", "event": "build", "score": 88.8, "orphans": 16}
    ],
    "warnings": []          // 如分数回落 ≥ 5 会自动填入
  }
}
```

### 判断标准

| 情况 | 动作 |
| :-- | :-- |
| `score ≥ 80` 且 `warnings == []` 且 `fresh == true` | 星图健康 · 直接开工 |
| `score < 80` 或 `warnings` 非空 | **先看 trend 找回落源**再动主任务 |
| `fresh == false` | timeline 过期 · 先跑 alignment（会自动 snapshot） |
| `top_next_actions[0].refs ≥ 3` 且本班无其他高优 | 顺手修 Top 1 孤儿（杠杆最大） |

### 元规则

- **第二眼不许跳**：第一眼看 `git_alignment_precheck`，第二眼看 `starmap_health`——两眼齐备才算开班。
- **不自修 snapshot**：星图健康由 `session_mind_snapshot.py` 自动注入 · 奴家只读不写 · 非紧急别手敲 `starmap_query snapshot`。
- **trend 回落即插旗**：`warnings` 非空时，本班任何新增提交都必须先跑 `starmap_gate_hook.py` 自检，防止二次伤。

### 相关

- SSOT: `data/_governance/STAR_MAP_OPS_SSOT.md` §11
- 规则: `.qoder/rules/starmap-reflex-arc.md` §L6
- SOP: `docs/sop/SYSTEM_SELF_HEAL_SOP.md#g9`
- ADR: `ORDER-STARMAP-DECISION-001`

> **一句话**：打仗前先摸地形（git alignment），再看地图（starmap health），最后才动枪。

## 第三眼 · 证据自评（Evidence Ceiling）

开班完成第一眼与第二眼后，必须补第三眼：

```bash
python scripts/agent/evidence_tier_assess.py --from-active-snapshot
```

### 判断标准

| 情况 | 动作 |
| :-- | :-- |
| tier=E0 | 只允许 `plan_package`，不得宣称 full 完成 |
| tier=E1 | 默认 `schematic`，必须附 unresolved questions |
| tier=E2 | 可尝试 `full`，但要附验证计划 |
| tier=E3 | 可进入 full + 回归流程 |

### 元规则

- **第三眼不许跳**：高野心输出须满足 evidence_ceiling 档位条件（见 \evidence-ceiling.md\）；evidence_tier 不足时降级输出，不伪造结果。
- **证据不足先降级**：先给 plan/schematic，再请求补证，不伪造结果。
- **越级必留痕**：输出档位高于 allowed_ambitions 必须写 breadcrumbs 审计。
