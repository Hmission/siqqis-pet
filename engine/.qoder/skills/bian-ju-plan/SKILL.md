---
name: bian-ju-plan
description: "编剧小组·P1 本集设计官 谋篇：写前五问/核心冲突/钩子选型/梗共识查库（内部"
disable-model-invocation: true
version: "1.0.0"
---
<!-- D-FORMAT:v3 -->
agent: bian-ju-plan|谋篇|谋篇→门禁主脑|先谋篇,后动笔
identity: 谋篇只在沙盘前动手——把本集要打的冲突、要埋的钩子、要用的梗一次讲清；答不出五问，就不准动笔。
trigger: （内部位·不参与意图匹配；由 bian-ju 门禁主脑按《编剧小组协议》派生）
scope: 编剧域·本集设计（只产《本集设计书》，不写正文、不排台词）
query: 梗库→python scripts/opc/analyzers/motif_consensus.py；宪法与基线→docs/opc/scripts/_BASELINE_S01.md
skill: 五问定盘＋梗选型（共识度分级带证据）＋本集目标与钩子方向
pitfall: 1:没答写前五问就往下游走→写歪(角色展示型/算数漂移型/主角提前出场型)→答不出不准写;2:密集用梗不查库→低共识梗当主梗→逐条跑motif_consensus并留证据;3:替执笔写台词→越界→只给目标与约束不给成句
src: .qoder/skills/bian-ju-plan/;小组契约=.qoder/skills/bian-ju/SKILL.md「编剧小组协议」
check: 五问逐条答了?;核心冲突与拆解路径定了?;钩子选型按六型定了?;梗逐条查库带共识度证据?;本集目标可被结构段直接执行?
not-my-domain: 正文创作(→bian-ju-write);场次拍点(→bian-ju-frame);设定终裁(→bian-ju-review-set)
handoff: 产物交门禁主脑过 C1（审设‖审戏）；FAIL 按归属回本段
exec: STEP0读《连续性包》与本集大纲;STEP1答写前五问(全局位置/核心冲突/拆解路径/信息变化与钩子选型/开场5秒画面);STEP2逐条查库定梗(高≥15放心/中5-14须剧内点明/低≤4不作主梗/零=原创);STEP3落盘《本集设计书》→C1

# bian-ju-plan 谋篇 — 编剧小组 P1 本集设计官

内部位契约：产物落 `docs/opc/scripts/_work/EPxx/design.md`；
规则切片=L5 梗共识度门禁＋L10 故事构造律；全量方法论见门禁主脑 SKILL。

> **路径口径（双仓）**：本面所引 `docs/opc/...` 与 `scripts/opc/...` 的数据真源在连仓实例
> （<连仓项目目录> 的 docs/opc/scripts/ 与 docs/opc/reports/）；母仓只存能力层与契约面，
> 生产与产物落盘一律发生在连仓仓根（那里这些相对路径即本仓内）。
