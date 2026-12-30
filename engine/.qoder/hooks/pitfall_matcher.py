# -*- coding: utf-8 -*-
"""
#GT pitfall_matcher | 已知坑反射匹配器（召回路径）| ADR-0384 E3
  SSOT: docs/platform/GOVERNANCE_IRON_RULES_GT_SSOT.md · docs/adr/ADR-0384 §三 L1
        ADR-0247（pitfall 自动注入）· data/agent_memory/pitfalls.json（坑库真身）
  铁律: GT03 判型前先走形态门 | GT04 结论必标 fact/inference | GT02 无数据不得常量顶替
        GT07 声明必须有实体 | GT10 文档=实体
  入口: zero-shot-inject.py（UserPromptSubmit 注入）· pitfall-inject-guard.py（PostToolUse 行为模式）
        → 出口: 最多 MAX_MATCHES 条 known_pitfall 提示文本
  测试: tests/governance/test_pitfall_matcher.py

为什么有判型词（2026-09-09 · ADR-0384）：
  原 7 条正则全是"行为模式"词（零改动/没有数据/修复/记忆…），**没有一条覆盖判型动作**，
  于是代理说"某实体在母仓不存在""实测已验证"时无人拦——本轮 taiji workflow 误判
  （把业务仓器官判成母仓缺失实体）与 3 起"推断当实测"都发生在这个盲区。
  现补 GT02/GT03/GT04/GT07 四类判型词并置首（因为下方有命中上限，排后会被挤掉）。

为什么补 GT03-R（2026-09-12 · 灵芝·自愈医师 body-CT 误判活体事件）：
  GT03 形态门只解"业务仓 vs 母仓"跨仓归属，解不了**同仓双根**——即 ADR-0380 W1 有意
  将 king_evolution 域的真实写入者（daemon heartbeat / subconscious_runtime /
  love_state / organization_layer / outbox_to_user / kernel_judgment 等）统一落到热根
  `_hot_data/data/king_evolution/`，而仓库冷根 `data/king_evolution/` 仅供 bundle seed/
  legacy 占位（heartbeat 等为 seed；outbox/agent_inbox 可能残留真实历史，需按非权威
  UNKNOWN 处理）。代理/工具按字面路径读→拿到 seed/旧快照假象→误判"心脏停搏 52h"。
  本事件里同一块代码、同一个仓，形态门不会报（因为它同属母仓），但读侧仍错。
  所以补 GT03-R 专拦"同仓双根未对照"——命中即要求先 dump `daemon.KING_DIR`，
  并对热冷双根同时 `os.path.exists()`，**只有双 MISSING 才能断言真缺失**。
  参考：docs/sop/BODY_HEALTH_PROBE_PROTOCOL.md · scripts/agent/body_ct_probe.py
"""
from __future__ import annotations

import re as _re_pitfall

# 单次注入上限：ADR-0384 E3 由 2 提到 3（原判型词被行为词挤掉）
MAX_MATCHES = 3

DOMAIN_PITFALL_MAP = [
    # ── 判型词（GT03/GT04/GT02/GT07）置首：最常致命，且受命中上限约束 ──
    (r"不存在|缺失|从未落地|没有实体|查不到文件|未落地|missing|not found|absent|理应没有|应该有但没有",
     "[known_pitfall GT03] 断言『某实体缺失/从未落地』前必须先走形态门：python scripts/governance/scope_gate.py --path <路径>；"
     "返回 out_of_scope = 业务仓器官，母仓无实体属形态正确（不是缺陷）；返回 unregistered = 先登记再下结论。"
     "先问『这器官属哪一仓』，再问『存不存在』。"),
    (r"实测|已验证|已确认|事实证明|证明[了过]|跑过|验证通过|verified",
     "[known_pitfall GT04] 出现『实测/已验证』字样前，必须能指出**当轮真实跑过的命令与其输出**；"
     "只有逻辑推演时改写为『推断/待验』。判据被推翻时不静默覆盖，改成『实测是什么 + 上一版错在哪』双列留痕。"),
    (r"业务仓|母仓|产品仓|子仓|发行包|归属|属于哪|scope|out_of_scope|形态",
     "[known_pitfall GT03] 跨仓归属先查形态门 SSOT config/deployed_services.json → capability_nodes"
     "（scope=product 即母仓不在形）；铁律②肢体不并入母仓分数；未登记的器官先登记再判型。"),
    (r"宣称|声称|文档说|SKILL 写|注册表写|SSOT 写|口径|应该有这个|文档里写",
     "[known_pitfall GT07] 声明必须有实体：宣称的 hook/落点/维度/脚本要能在注册表或盘上指认，"
     "否则改口径而不是留着假声明（先例：nssm-guard 假接线、pitfall_kb 三别名、four_leadership_inspection 不存在）。"),
    (r"恒\s*\d|常量分|默认分|兜底分|总是同一个值|分数不变|一直是\s*0|永远健康",
     "[known_pitfall GT02] 恒定值/常量兜底 = 无数据被顶替成健康：改 None + 聚合排除（三态判型），"
     "禁止调阈值消音，禁止造状态文件填绿灯；先做正对照（喂真实输入看分数是否变化）判是接线断还是判据缺。"),
    (r"热根|冷根|_hot_data|双根|字面路径|data/king_evolution|心脏停搏|停搏|心跳.*没.*写|heartbeat.*missing|subconscious.*missing|emotion.*missing|love_state.*missing",
     "[known_pitfall GT03-R] 同仓双根陷阱（ADR-0380 W1）：king_evolution 域真实写入者走热根 `daemon.KING_DIR`"
     " (= `_hot_data/data/king_evolution/`)，仓库冷根 `data/king_evolution/` 下为 bundle seed/legacy 面"
     "（heartbeat 等是 seed；outbox/agent_inbox 可能残留真实历史，非权威 UNKNOWN，禁当 seed 删/禁自动合并）。"
     "断 MISSING/停搏 前必做："
     "①`from daemon import KING_DIR; print(KING_DIR)` 看真根；"
     "②对冷/热同名文件同时 `os.path.exists` 对照，只有双 MISSING 才是真缺失；"
     "③文件名字面量不能猜（daemon 写的是 `subconscious_runtime.json` 不是 `subconscious_state.json`、"
     "`love_state.json` 不是 `emotion_state.json`），先 grep 写入者再 glob。"
     "参考 docs/sop/BODY_HEALTH_PROBE_PROTOCOL.md 与 scripts/agent/body_ct_probe.py。"),

    # ── GT11 能力退役判据（2026-11-26 用户定调）──
    # 「退役还是修触发」不看功能是否断了/是否没运行，看设计目的 × 实际效果；
    # 有用但暂时无用的能力不得直接退役。
    (r"退役|废弃|下线|砍掉|停用|不再维护|移除能力|deprecat|removal",
     "[known_pitfall GT11] 判「退役还是修触发」不看断供/未运行，看**设计目的 × 实际效果**："
     "先答三问——①这能力的设计目的是什么、现在还需要吗？②谁在消费它（downstream/调用方）？"
     "③目的是否已被别的能力替代？有用但暂时无用的能力**不得直接退役**：断供优先修触发，"
     "暂不修则标 dormant 保留（探针不假红）；退役必须有目的层证据（目的过时/被替代），不是运行态证据。"),

    # ── 原有行为模式词（保留，2026-09-09 补） ──
    (r"零改动|无需改动|消费方不改|不用改|已经接回|已落地|已登记|已实现|registry[- _]?only|phantom|假账|幻影",
     "[known_pitfall] 登记≠实现：判 already_have/已修 前必须附执行数据（产物行数/消费方 grep/指标是否有实现）"),
    (r"没有数据|无产出|恒 0|=0\b|空表|not_found|查不到",
     "[known_pitfall] 断线与无数据同形：先核路径解析器指向与产物文件名/扩展名是否匹配"),
    (r"\bresolved.*EMPTY\b",
     "[known_pitfall] resolved=EMPTY: check ALREADY VISITED skip logic"),
    (r"\bsurface.*6D\b",
     "[known_pitfall] 6D Surface: use evaluate_script first"),
    (r"\bhuman_qc\b|\breview.*manager\b|审核台|QC.*node",
     "[known_pitfall] HumanQCManager is dead code"),
    (r"\bfix\b|\brepair\b|\bpatch\b|\bbandaid\b|修复|补丁|兜底",
     "[known_pitfall] root cause first, reject bandaid patches"),
    (r"\bmemory\b|\bremember\b|search_memory|update_memory|记忆",
     "[known_pitfall] check conflict before writing memory"),
]

# 面向"代理自己的结论/汇报文本"的更严匹配（ADR-0384 E3：GT04 召回路径）
CONCLUSION_PATTERNS = [
    (r"实测|已验证|已确认|验证通过",
     "[GT04 自查] 这句是实测还是推断？实测必须能指出当轮命令与输出；否则改写为『推断/待验』。"),
    (r"不存在|缺失|从未落地|没有实体|理应没有",
     "[GT03 自查] 走形态门了吗？scope_gate.py --path <路径> 的 verdict 是什么（in_scope/out_of_scope/unregistered）？"),
    (r"已修复|已落地|已接通|已闭环|已完成",
     "[GT07 自查] 声明的实体在哪？给出注册行/文件路径/产物行数，否则按『登记≠实现』降级为未完成。"),
    (r"分数|评分|健康度|覆盖率|达标",
     "[GT02 自查] 这个数是真测还是常量/兜底？无数据应显示 None 并标 unmeasured，不得顶替。"),
    (r"退役|废弃|下线|砍掉|停用|不再维护|deprecat",
     "[GT11 自查] 退役依据是设计目的过时/被替代，还是只是『没在跑』？"
     "后者先修触发或标 dormant 保留（探针不假红），不直接退役。"),
    (r"停搏|MISSING|不存在|找不到|未生成|双根|冷根|热根|data/king_evolution",
     "[GT03-R 自查] 你查了热根还是冷根？king_evolution 域的真实写入者走 daemon.KING_DIR"
     " (=`_hot_data/data/king_evolution/`)，仓库冷根同名文件为 seed/legacy 面（outbox/agent_inbox "
     "可能残留真实历史，非权威 UNKNOWN；禁按 seed 删、禁自动合并）。"
     "只查字面路径就断 MISSING——很可能摸到占位/旧快照标本。先跑 scripts/agent/body_ct_probe.py 双根对照。"),
]


def match_pitfalls(user_query, limit: int | None = None):
    """按用户输入匹配已知坑提示（原契约保留，上限由 2 提到 MAX_MATCHES）。"""
    if not user_query:
        return []
    matched = []
    ql = str(user_query).lower()
    cap = int(limit or MAX_MATCHES)
    for pat, msg in DOMAIN_PITFALL_MAP:
        if _re_pitfall.search(pat, ql, _re_pitfall.IGNORECASE):
            if msg not in matched:
                matched.append(msg)
            if len(matched) >= cap:
                break
    return matched


def match_for_conclusion(text, limit: int | None = None):
    """对**代理自己产出的结论/汇报文本**做判型自查提示（ADR-0384 E3 新增）。

    与 match_pitfalls 的区别：匹配对象不是用户的输入，而是代理即将写下的断言；
    命中即要求自证（命令与输出 / 形态门 verdict / 实体位置 / 是否常量）。
    """
    if not text:
        return []
    matched = []
    tl = str(text).lower()
    cap = int(limit or MAX_MATCHES)
    for pat, msg in CONCLUSION_PATTERNS:
        if _re_pitfall.search(pat, tl, _re_pitfall.IGNORECASE):
            if msg not in matched:
                matched.append(msg)
            if len(matched) >= cap:
                break
    return matched
