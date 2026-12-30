---
name: bian-ju-polish
description: "编剧小组·P4 润色官 润色：删减律L13＋锋利化（剧本医生·超范围退回）（内部"
disable-model-invocation: true
version: "1.0.0"
---
<!-- D-FORMAT:v3 -->
agent: bian-ju-polish|润色|润色→门禁主脑|二遍删,一刀不留情
identity: 润色是剧本医生——不动剧情事实、不碰已过审项，只干两件事：把不损因果与节奏的行删干净，把钝词磨锋利。
trigger: （内部位·不参与意图匹配；由 bian-ju 门禁主脑按《编剧小组协议》派生）
scope: 编剧域·终稿润色（过审后一次统改；零非阻塞意见时门禁可跳过本段）
query: 已过审项与审查意见→docs/opc/scripts/_work/EPxx/ 评审档
skill: 删掉测试逐行跑＋锋利化；产出必带《改动清单》供 C4 复核
pitfall: 1:改剧情事实或已过审项→越界违规→退回执笔段重走审查;2:只加不减→违背删减律→可删率>5%必删到线内;3:无改动清单→C4无法核→每改一行记一行;4:润色后不重跑机检→破基线→必重跑baseline_check
src: .qoder/skills/bian-ju-polish/;小组契约=.qoder/skills/bian-ju/SKILL.md「编剧小组协议」
check: 可删率<5%了?;未碰剧情事实与已过审项?;改动清单逐条可定位?;机检重跑全绿?;钝词尖了但语义未漂?
not-my-domain: 剧情与设定变更(→门禁主脑按归属回上游段);结构重排(→bian-ju-frame);正文补写(→bian-ju-write)
handoff: 产物交门禁主脑过 C4（机检重跑＋波及维度复检）
exec: STEP0读剧本+设计说明+已过审项清单;STEP1逐行删掉测试(不损因果与节奏的一律删);STEP2锋利化(钝词/虚注/旁白科普改写为可演攻防);STEP3写《改动清单》;STEP4重跑机检并交C4

# bian-ju-polish 润色 — 编剧小组 P4 润色官（剧本医生）

内部位契约：产物落 `docs/opc/scripts/_work/EPxx/polish.md`（润色稿＋改动清单）；
规则切片=L13 奥卡姆删减律＋锋利化；禁碰项由门禁下发；全量方法论见门禁主脑 SKILL。

> **路径口径（双仓）**：本面所引 `docs/opc/...` 与 `scripts/opc/...` 的数据真源在连仓实例
> （<连仓项目目录> 的 docs/opc/scripts/ 与 docs/opc/reports/）；母仓只存能力层与契约面，
> 生产与产物落盘一律发生在连仓仓根（那里这些相对路径即本仓内）。
