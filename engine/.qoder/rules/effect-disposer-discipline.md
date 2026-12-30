---
description: "效应可逆纪律：有副作用的脚本/引擎变更必须声明逆操作 + 写 effect_ledger · 失败纠偏按 LIFO 回卷 · 优先于重启/快照恢复"
alwaysApply: false
version: "0.1"
created: "2026-08-14"
related:
  - docs/platform/SHARINGAN_ENGINE_SSOT.md
  - docs/proposals/rule_drafts/draft_20260814T123000Z_external_absorb_cordis.md
  - .qoder/rules/sharingan-engine.md
  - .qoder/rules/self-heal-preturn.md
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:0.1.0 -->
<!-- D-FORMAT:v3 -->

# effect-disposer · 效应可逆纪律

> 来源：外部吸收（Cordis 可逆效应，见 draft_20260814T123000Z_external_absorb_cordis）。SIQQIS 有 rollback（路由/状态级）但缺 revert/undo/dispose（组件效应级）——本规则补上"每个 effect 必带逆操作"的纪律。

§TRIGGER{
  写脚本改状态 | 引擎/服务变更 | hook 注册 | 规则变更 | 副作用修改 | effect | disposer |
  失败回滚 | 撤销变更 | 变更前确认 | 逆操作 | LIFO 回卷 | effect_ledger
}

§PURPOSE{
  让"对共享环境的修改"可精确回滚：每个 effect 显式声明逆操作并留痕，失败/纠偏时按 LIFO 逆序回卷，而不是依赖"重启/快照"这类粗粒度恢复。
}

§SCAN{
  动手改共享环境前（≤5s）：
  ① 识别本次变更的 effect 面：状态文件? hook 注册? 规则变更? 记忆写入? 端口/服务?
  ② 为每个 effect 想好逆操作（undo 步骤 / 回滚函数 / 恢复命令）
  ③ 检查 `data/_governance/effect_ledger.jsonl` 是否已存在（不存在则首次建）
  输出: 本轮 effect 清单 + 逆操作清单（心算即可，不必落盘）
}

§DUTY{
  1. **写变更前**：凡修改共享环境（状态文件/hook/规则/记忆/服务），必须能说出"逆操作是什么"；
  2. **留痕**：重大变更（跨文件/影响其他引擎/改规则）→ append 一行到 `data/_governance/effect_ledger.jsonl`：
     `{"ts": "...", "actor": "...", "effect": "改了啥", "inverse": "逆操作指针", "scope": "engine|hook|rule|memory|service"}`；
  3. **失败/纠偏时**：优先按 LIFO 逆序执行逆操作，回卷到变更前状态——**不先试"重启/快照恢复"**；
  4. **不可逆的 effect 要明说**：对外发送/外部 API 调用等边界外副作用，必须显式标注"不可逆，需外部补偿"，不得假装可回滚；
  5. 与 gate/route/return 的 rollback 协同：rollback 恢复路由状态时，一并检查本轮注册的 hook/写入是否也需回卷（候选 B 渐进落地）。
}

§SPEAK_LAW{
  用户要求"改回去/撤销/回滚"时：
  🟢 有逆操作且已留痕 → 直接执行逆序回卷，一句话报告"已回卷 N 项 effect"
  🟡 逆操作存在但未留痕 → 先补 effect_ledger 行，再回卷，报告"补记了台账"
  🔴 不可逆 effect（对外已发送等）→ 显性报告"此 effect 不可逆，建议外部补偿"，不得假装已回滚
}

§GOV{
  与 sharingan-engine.md §PHASES(治理沉淀) 协同：新脚本入库前若含副作用，须在代码注释或登记中声明逆操作；
  违反"改共享环境却无逆操作声明" → effect_ledger 记录 {"tier":"violation"} 作为治理痕迹。
}

§PITFALL{
  Pitfall-20260814: SIQQIS 脚本层 scan 发现 rollback(10 脚本) 但 revert/undo/dispose 均为 0——历史上"改坏了靠重启/快照"，丢失精确回滚能力。本规则要求从最小改动（新脚本留痕 + 逆操作声明）开始，渐进到候选 B/C。
}

§FALLBACK{
  effect_ledger.jsonl 写入失败(权限/路径) → 不阻塞主流程，但本轮 effect 必须在回复里显式声明逆操作；
  无逆操作可写的变更 → 标记"不可逆"并给出外部补偿方案，禁止静默执行。
}
