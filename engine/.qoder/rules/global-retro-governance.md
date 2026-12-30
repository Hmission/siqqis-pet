---
description: 全局复盘触发器：当用户要求全局复盘/9D强化/帕累托治理时，强制加载 global-retro-governance Skill 并先做多路侦察写盘。
alwaysApply: false
version: "1.0"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->
§TRIGGER: 全局复盘|复盘家底|9D强化|多维治理|链路治理|帕累托最优|系统收尾|防漂移|分析能力|分析短链|大规模分析
§ORDER{
 1: python scripts/agent/agent_router.py gate
 2: python scripts/cognitive_map.py --brief
     python scripts/project_search.py --pitfall <domain>
     python scripts/project_search.py --docs <keyword>
 3: 按需懒加载 .qoder/skills/global-retro-governance/SKILL.md
 4: python scripts/governance/global_retro_recon.py collect --topic "<topic>" --domain "<domain>" --retro-state increment
     (或收口等价: python scripts/agent/agent_router.py retro-done)
     → 写入 data/king_evolution/retrospective_state.json，治理页「复盘状态」才刷新
 5: python scripts/governance/global_retro_recon.py readback --last 5 --topic "<topic>"
 6: 711复核→docs/platform/ANALYSIS_SHORTCHAIN_SOP_AND_711_REVIEW.md
}
§REDLINE{
 ¬单轮提示词给结论 | ¬无证据直接P0/P1/P2
}
§OUTPUT{
 必须含: 证据来源|帕累托分层|下一轮采样计划|711复核结论(1党/7自/1人)
}
