---
name: global-retro-governance
description: 全局复盘能力链，面向大规模代码库执行AI-first复盘与帕累托治理。用于全局复盘、跨模块治理、9D强化、链路漂移抑制、复杂系统收尾决策。
disable-model-invocation: true
version: "1.0.0"
---
<!-- D-FORMAT:v3 -->

# 全局复盘能力链（AI-first + Pareto）

trigger: 全局复盘, 复盘家底, 多维治理, 链路治理, 9D强化, 漂移, 管窥, 帕累托最优, 大规模代码库, 复杂系统收尾
purpose: 通过多路侦察写盘与多轮回读，降低单轮提示词依赖，抑制认知漂移与局部最优。

## 北极星

- 决策目标不是"覆盖全部问题"，而是"用最少动作消除最大风险面"。
- 默认采用 80/20：优先处理前 20% 高杠杆链路问题（主权链、流水线链、状态口径链、记忆链）。
- 输出必须包含三类结果：`已证据化结论`、`未证实假设`、`下一轮采样计划`。

## 执行协议（四段式）

### A. 多路侦察（必须）

1. 态势侦察：`cognitive_map.py --brief`
2. 伤疤侦察：`project_search.py --pitfall <domain>`
3. 文档侦察：`project_search.py --docs <keywords>`
4. 代码侦察：`project_search.py --code <keywords>`
5. 链路侦察：`project_search.py --chain <id|domain>` 或 `--impact-code <symbol>`

侦察原则：
- 至少覆盖 3 个不同视角（态势/伤疤/代码或文档）。
- 禁止只读单源结论直接下判断。
- 每条结论必须绑定来源。

### B. 写盘归档（必须）

每轮侦察结束后，必须将结果写入至少一个可回读载体：

- 会话短记忆：`docs/_cursor_session/YYYY-MM-DD.md`
- 复盘文档：`docs/platform/RETRO_YYYY_MM_DD_<TOPIC>.md`
- 风险池：`docs/troubleshooting/BUG_POOL.md`（新增教训条目）
- 9D待补项：`docs/platform/待规划_9D与短记忆.md`

写盘最小字段：
- `结论`
- `证据来源`
- `风险等级`
- `下一步建议`
- `是否进入帕累托前20%`

### C. 多轮回读（必须）

每次做关键决策前，至少回读两类历史材料：

1. 最近 3-7 天会话短记忆（连续时间窗口）
2. 近两次同主题 RETRO 文档（跨轮对比）

回读检查：
- 本轮结论是否与历史冲突？
- 历史失败是否已被当前方案覆盖？
- 是否出现"重复修复同类问题"信号？

### D. 帕累托决策（必须）

对候选问题按四轴评分并排序：

- `影响面`（跨模块/跨链路）
- `复发率`（历史重复次数）
- `阻断性`（是否阻塞构建、发布、主链运行）
- `修复杠杆`（一次修复消除多少下游问题）

输出三层清单：
- `P0`：必须先做（高阻断+高杠杆）
- `P1`：本轮应做（中高收益）
- `P2`：观察或延后（低收益/高不确定）

## AI-first 约束（防人类习惯漂移）

- 不以"工作量大"作为优先级依据，只以风险面与杠杆排序。
- 不以"最新消息"替代"可回读证据"。
- 不以"临场记忆"替代"写盘记忆"。
- 不以"修完一处"视为闭环，必须给出链路级验证证据。

## 9D 强化落点（默认执行）

- D5（链路记忆）：return 必带 `conclusion/risk/next_hint`。
- D6（知识注入）：route 前优先读取 docs+code+pitfall 索引摘要。
- D7（用户锚定）：出现明确战略指令时写锚点并在后续 gate 装填。
- D8（演化谱系）：关键决策写入谱系，避免决策断代。

## 验收标准

- 同主题复盘可在新窗口 5 分钟内复现上下文。
- 同类问题重复修复次数下降。
- 决策说明中"无证据判断"占比下降。
- P0 项目有明确 owner、截止时间、验收口径。

## Utility Scripts

- 侦察写盘：
  - `python scripts/governance/global_retro_recon.py collect --topic "<topic>" --domain "<domain>" --retro-state increment`
  - 治理 UI「复盘状态」读 `data/king_evolution/retrospective_state.json`；仅跑 collect 而不带 `--retro-state` 时**不会**刷新该文件。等价收口：`python scripts/agent/agent_router.py retro-done`
  - 同一会话内第二次 collect 若只需刷新「上次复盘」时间、不增加累计次数：`--retro-state timestamp_only`
- 多轮回读：
  - `python scripts/governance/global_retro_recon.py readback --last 5 --topic "<topic>"`

## 711 复核（必做）

- 每轮分析输出后，按 `docs/platform/PARTY_BUILDING_711_SPEC.md` 做 1党/7自/1人复核。
- 复核模板与执行细则见：
  - `docs/platform/ANALYSIS_SHORTCHAIN_SOP_AND_711_REVIEW.md`

## 输出模板

```markdown
## 全局复盘结论
- 结论:
- 证据:
- 风险:
- 帕累托分层: P0/P1/P2

## 9D落点
- D5:
- D6:
- D7:
- D8:

## 下一轮采样计划
- 需要新增的侦察视角:
- 需要补写的记忆盘:
- 预计关闭的高风险链路:
```
