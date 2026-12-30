---
name: session-mind-refresh
description: "心智续杯 · 刷心智 / snapshot — 从 L2-L4 SSOT 重投影 active_snapshot（非压缩，仅导航层）"
version: "1.0.0"
---

<!-- D-FORMAT:v3 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->


<!-- D-FORMAT:v3 -->

# 心智续杯刷新（session_mind Phase 1）

## 定位

漏斗 **L0**：把 `bridge.json` / `subconscious.mdc` / `docs/_cursor_session` 的已有事实**投影**为 `active_snapshot.md`（≤500 字硬预算在 Phase 2 收紧）。**不造第二事实源**；深读仍回各层 SSOT。

## 触发词

- 「刷心智」「snapshot」「续杯刷新」「刷新 active_snapshot」

## 执行

```powershell
python scripts/agent/session_mind_snapshot.py
```

默认会刷新 `bridge.json` 再写快照。仅读现有 bridge 时：

```powershell
python scripts/agent/session_mind_snapshot.py --no-refresh-bridge
```

手动触发（stdout JSON 含 `"trigger": "manual"`）：

```powershell
python scripts/agent/session_mind_snapshot.py --manual
```

## 期望输出

- `data/session_context/active_snapshot.json`：含 `epoch_hash`、`age_seconds`、`freshness`、`coverage_score` 等元数据
- `data/session_context/active_snapshot.md`：人读心智续杯卡 + 下钻导航表

## 红线自检

- 不自动 compact 聊天历史；不写入 embedding；不把快照当唯一事实源。
