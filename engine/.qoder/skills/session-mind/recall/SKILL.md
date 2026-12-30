---
name: session-mind-recall
description: "心智回忆 · 从 active_snapshot 顶层卡取某字段 + 下钻 SSOT 指针（只读，零 LLM）"
version: "1.1.0"
---

<!-- D-FORMAT:v3 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->


<!-- D-FORMAT:v3 -->

# 心智回忆（session_mind Phase 2.4）

## 定位

漏斗 **L0 导航**：agent/用户想快速确认「北极星 / 焦点 / 决策 / TODO / 待回用户」时，从顶层卡直接读，并拿到回到 L1-L5 原文的下钻指针。**不代替**原文阅读，只是零成本入口。

## 触发词

- 「心智回忆」「回忆一下」「最近的焦点」「北极星是什么」「待回用户」「续点」

## 用法

```powershell
python scripts/agent/session_mind_query.py --what focus
python scripts/agent/session_mind_query.py --what north_star
python scripts/agent/session_mind_query.py --what todos
python scripts/agent/session_mind_query.py --what decisions
python scripts/agent/session_mind_query.py --what open_questions
python scripts/agent/session_mind_query.py --what carry_over
python scripts/agent/session_mind_query.py --what capabilities
python scripts/agent/session_mind_query.py --what use --task "恢复当前会话并核对成本"
python scripts/agent/session_mind_query.py --list
```

## 输出

```json
{
  "ok": true,
  "what": "current_focus",
  "value": "规划美育创学子页面",
  "pointer": "data/session_context/bridge.json | data/agent_state.json",
  "epoch_hash": "...",
  "freshness": "fresh",
  "age_seconds": 0
}
```

## 下钻命中率探针

每次查询追加一条事件到 `logs/session_mind_events.jsonl`（`kind=query`），用于 Phase 4 计算「顶层卡读后继续下钻比率」。

## 红线自检

- 不修改快照；不写入事实源；未命中时明确回 `ok=false`。
- 启动恢复走 `python scripts/agent/session_mind_bootstrap.py`，只读本会话分片；共享卡不承接任务。
- 能力导航来自已验证成长账本的显式 capabilities，返回适用条件、入口与证据；匹配后先读入口再调用，使用收益须另外验证，读取不算成长。
- 新会话可共享主体身份与能力经验，任务继承须明确 `--inherit-session <sid>`，不会自动借用其他窗口。
- 如需「深续接」，请走 `subconscious_loader --carry-over`（本 Skill 只投影不承接）。
