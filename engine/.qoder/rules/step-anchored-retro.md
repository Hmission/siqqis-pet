---
description: "步骤锚定复盘：反思/纠偏先定位偏离起始步 · 区分有效前置步骤与失误步骤 · 不因整轮失败否定全部轨迹（SAO 步骤级信用分配思想）"
alwaysApply: false
version: "0.1"
created: "2026-08-14"
related:
  - docs/platform/SHARINGAN_ENGINE_SSOT.md
  - docs/proposals/rule_drafts/draft_20260814T123100Z_external_absorb_sao.md
  - .qoder/rules/sharingan-engine.md
  - .qoder/rules/global-retro-governance.md
  - .qoder/rules/learning-loop.md
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:0.1.0 -->
<!-- D-FORMAT:v3 -->

# step-anchored-retro · 步骤锚定复盘

> 来源：外部吸收（GLM-5.3 SAO 自适应优化，见 draft_20260814T123100Z_external_absorb_sao）。SIQQIS 反思是整轮粒度——一次长任务"前期侦察全对、最后一步失误"会被整轮否定。本规则引入步骤锚定：定位偏离起始步，前置有效步骤经验照常沉淀，纠偏只落在失误步骤。

§TRIGGER{
  反思 | 复盘 | 纠偏 | 跑偏 | 整轮失败 | 长任务失败 | 步骤归因 | 从哪一步开始 |
  sharingan_reflect | RBT | retro | 拍打 | 又错了
}

§PURPOSE{
  把反思粒度从"整轮"下沉到"步骤"：先问"从哪一步开始偏离"，再问"哪些前置步骤是有效的"，避免唯结果论——一次失败不否定前面所有妙手。
}

§SCAN{
  触发反思/纠偏时（≤10s）：
  ① 找步骤痕迹：`data/thinking/breadcrumbs/`（thinking_breadcrumb）或 chain_logs / gate-route 各阶段记录；
  ② 定位**偏离起始步 N**（从第几步开始，行为/结论偏离正确轨道）；
  ③ 区分两段：前置步骤 1..N-1（确定性侦察/有效积累）vs 步骤 N..end（含失误的核心决策）；
  输出: 步骤锚点（N）+ 两段划分（心算/草稿即可）
}

§DUTY{
  1. **写 reflection / rule_draft 前**：先定位偏离起始步，把"整轮失败了"改写成"第 N 步开始偏离，1..N-1 步有效"；
  2. **前置步骤经验照常沉淀**：1..N-1 步里做对的事（侦察充分、边界清晰、证据扎实）进入 roses / pattern，不被整轮失败连坐；
  3. **纠偏只落在失误步骤**：thorns / 候选规则补丁聚焦步骤 N 及之后的决策失误，不为整轮失败泛化归因；
  4. **反事实追问**（SAO 思想）：若在第 N 步做不同选择，后续是否会成功？用这个追问校准"到底哪一步是真正失误点"；
  5. self_heal ledger 已有基础设施（symptom/tier/action/outcome）→ 可选补 `deviation_step` 字段，让自愈记录支持步骤级检索（候选 B 渐进）。
}

§SPEAK_LAW{
  用户拍打/要求复盘时：
  🟢 有 breadcrumb 可锚定 → 报告"第 N 步开始偏离 · 前 N-1 步有效 · 失误点在第 N 步的 X 决策"
  🟡 无 breadcrumb → 按时间线/对话历史手工定位大致偏离点，报告"依据时间线估计在约第 N 步"，标注置信度
  🔴 完全无法定位 → 明说"本轮无步骤痕迹，仅能整轮归因"，并把"缺步骤痕迹"本身记为一条 thorns（下次要留 breadcrumb）
}

§GOV{
  与 sharingan-engine.md §PHASES(治理沉淀) 协同：反思产出 rule_draft 时，若含"步骤归因"，须在 draft 里写清偏离起始步；
  与 global-retro-governance.md 协同：全局复盘同样先做步骤锚定，再进入 711 复核；
  违反"整轮否定前置有效步骤" → reflection 里记 {"tier":"whole_turn_blame"} 作为归因质量痕迹。
}

§PITFALL{
  Pitfall-20260814: 本轮分析任务中"第二个 subagent 运行超 15 分钟被中断且无返回"被整轮归因为 thorns——但前置的并行资料收集（一手资料优先、批评视角对照）是有效的。按本规则应拆分为：前置策略有效(rose) + 收敛指令缺失(thorn)。
}

§FALLBACK{
  breadcrumb/chain_logs 不存在 → 按时间线手工估计偏离点并标注置信度，不阻塞复盘；
  单步任务（<3 步）→ 整轮归因可接受，无需强行拆步骤。
}
