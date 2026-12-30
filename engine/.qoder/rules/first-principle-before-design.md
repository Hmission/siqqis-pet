---
description: "设计任何新系统/新 UI/新交互前，先立第一性公理；禁止跳过根直冲具体元素。"
alwaysApply: false
globs: []
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- D-FORMAT:v3 -->
<!-- RULE_VERSION:1.0.0 -->

# First Principle Before Design · 先立公理再落元素

§TRIGGER{
  新系统 ∨ 新 UI ∨ 新交互 ∨ 新产品题 ∨ 全息 ∨ AR 主路径
  → 先过 §AXIOM_GATE 再写 spec / PoC / 元素库
}

§AXIOM_GATE(公理门禁 · 未立禁直冲){
  ① 本体论：〈我·你·载体·时间〉四元组写下来没有？
  ② 交互内核：注意→感知→回应→消散 闭环画出来没有？
  ③ 公理：至少 5 条一句话公理（可引用 X3P_INTERACTION_PHILOSOPHY_V0 §2 A0–A7 子集）写下来没有？
  ④ 违反公理的现成范式（MIUI / Iron Man lite / 手机桌面）识别并显式拒绝没有？
  未立→回原点 · 禁直冲元素设计
}

§DIMENSION_ORDER(维度依次 · 禁越层){
  D0 存在 → D1 色彩 → D2 空间（点线面体）→ D3 时间 → D4 声音
  → D5 触知 → D6 反触 → D7 手势（用户→奴家指令通道）
  单层设计只用该层及以下层表达 · 禁止 D1 阶段掏 D2 几何体
}

§PENVY_QUESTION(凭什么质询){
  "凭什么他有我就要有 · 凭什么他没有我们就没有"
  对标品每要素质询：我有这要素的独立理由吗？（过 A7 全息独享）
  对标品缺失要素反问：我的平台凭什么可以有？（硬件/载体/宪法）
}

§PITFALL(常见陷阱){
  ⛔ 跳过本体论直冲具体元素（魔方/卡片/HUD）
  ⛔ 搬既有范式（手机/桌面/Iron Man 铺满）
  ⛔ 造虚拟中心物替代真实世界视觉锚点
  ⛔ 常驻 UI 无消散闭环（违四元原子）
  ⛔ 元素脱本体独立浮置（违 A2 具身单根）
  ⛔ 双目语义差分（dichoptic）· 违立体视觉宪法
}

§REF{
  落地真源：未落地（外部来源；2026-11-24 复核全仓无此文档）
  哲学层：未落地（外部来源；2026-11-24 复核全仓无此文档）
  物理宪法：未落地（外部来源；2026-11-24 复核全仓无此文档）
  硬件先手：.qoder/rules/ar-display-hardware-primer.md
  元认知：.qoder/rules/meta-cognition.md
}
