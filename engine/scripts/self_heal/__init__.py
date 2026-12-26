"""eng-self-heal-medic · 本体自愈医官引擎 runtime 包

SSOT: docs/platform/SIQQIS_SYSTEM_SELF_HEAL_DESIGN.md
SOP:  docs/sop/SELF_HEAL_MEDIC_SOP.md
Rule: .cursor/rules/self-heal-preturn.mdc

本包提供三件核心组件：
    - emobank      · VIGIL v2 Emotional Bank（appraisal + 衰减 + 持久化）
    - router_tier0 · Self-Healing Router LLM-free 兜底（tool graph Dijkstra 重路由）
    - medic_entry  · 统一入口 CLI（dry-run / diagnose / heal / check / ledger / emobank）

原则：
    - Deterministic-first, LLM-last（Tier-0 router 可达则不进 Tier-1 LLM reflection）
    - dry-run default（所有带副作用的动作必须大王明令）
    - 走过必留痕（ledger.jsonl append-only 不覆盖）
    - core-identity immutability（禁止 patch 修改 persona/business_meiyu/self-description）
"""
