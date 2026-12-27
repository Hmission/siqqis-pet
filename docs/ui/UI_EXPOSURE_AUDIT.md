# 桌宠前端 UI 暴露面审计（卡片 × 标签 × 能力映射）

> 日期：2026-12-23 · 触发：大王问「哪些需要我看/哪些治理面不需要我看/攻性防壁星图是否映射/能力映射全面了吗」。
> 范围：`apps/pet/public/index.html` 全部入口与面板 + W0–W7 具身桥接入面；对照母仓（SIQQIS_CORE 8899）能力清单与 8899 控制台「观测六面」。
> 本轮已完成：全量中文标签（见 §2，实跑真实 8899 抓文本复核）；暴露面/映射矩阵梳理（§1/§3/§4）与建议（§5）。

## 1. 当前前端暴露清单（13 个左栏入口 + 托盘）

| 入口 | 面板 | 数据源 | 类型 | 判断 |
|---|---|---|---|---|
| 待办（计数徽章） | 待你确认（演化待决策；两段式确认 接受/拒绝） | `GET /api/siqqis/evolution/pending` + accept/reject | 大王动作 | **该看**（需大王拍板） |
| 邮件（未读徽章） | 收件箱（待查看/自动归档；读信/已读/恢复） | `GET /api/siqqis/outbox*` + stream | 大王消息 | **该看**（信息+待留意） |
| 对话 | 受控流式对话（写闸门+显式发送+可中止+成本告知） | `POST /api/siqqis/chat/stream` | 大王交互 | **该看** |
| 态势（治理分小标） | 治理分 / 九链 9 格 / 体征 / 运行(守护·专工待办·桥·最弱链) / 热点 5 条 | `skyeye` + `vitals` | 治理内视 | **过度**：只留结论级「状态好/异常数」+ 体征一句，其余留控制台 |
| 记忆 | 今日会话记忆 / 待兑现承诺 / 身份漂移 / 并行会话 / 上下文利用 / 规则违规 | `session-memory` + `mind-full` | 内部自省 | **不该看**（2026-12-12 已有判词「记忆是内部能力，不给用户看」） |
| 复盘 | 闭环九段 / 演化统计（68/待审/接受率/应用率）/ 时间线（告警+日志路径） | `evolution/loop-status`+`stats`+`timeline` | 治理内视 | **不该看**（治理记账，留 8899 控制台） |
| 成长 | 成长通道 / 技能树(41.5) / 思维框架(18 节点) / 上下文增益 / 成长侧演化 / 共振未就绪 | `siqqis/observation` growth 通道 | 混合 | **部分该看**：只留成就式摘要（技能树总分/成长活跃），内部度量（清晰度/使用量/待审数）收起；共振仍「未就绪」 |
| 形象/主题/声音/AI 工坊/锁定/隐宠 | 1.0 六入口 | 本地 | 1.0 大王面 | **该看**（1.0 边界不变） |
| 小宠事件卡 `#pet-card` | 平台小宠状态/证据/事件流水 | 本地 hook（T0/T2） | 1.0 | **该看** |

## 2. 全量中文标签（本轮已落）

- 新增统一映射 `ZH_TEXT`（`index.html`）：九链中文名（智能/信任/认知/治理/演化/业务/可观测/开发/基础设施）、状态类（`healthy→健康 / measured→已实测 / warming→预热中 / available→可用 / active→活跃 / running→运行中` 等）、新鲜度（`fresh→新鲜 / stale→陈旧 / very_dead→已失效`）、心律/脑电（`normal→正常 / brady→心动过缓 / alpha→α 波`）、事件类型（`alert→告警 / retrospective→系统复盘 / stale→陈旧告警`）、来源（`patrol_git→巡检·代码提交 / digest_scheduler→每日播报 / governance_check→治理检查` 等 22 项）、专工 ID（`nv-yao→女妖 / hu-mei-ren→狐美人` 等）、原因码（`unreachable→无法连接 / http_500→服务返回 500` 等）。
- 文案替换：`已连/未连上 siqqis → 已连/未连上硅炁`；`成长（siqqis）→ 成长（硅炁）`；`共振（social）→ 共振（社交）`；`HTTP 接口→网络接口`；`MR 违规近况→规则违规近况`；`bpm→次/分`、`Ns→N 秒`、`tokens a / b→已用 a / 上限 b`、`quality=missing→原因：上游缺失`；缺失值 `?→未知`。
- **保留原文（不译）**：母仓消息标题/正文/时间线 detail/文件路径（如 `gov 95/100, failed: cross_validator`、`total_drifts=2`、`data/governance/*.jsonl`、`probe=n/a`）——是内容不是标签。
- 验证：真实 8899 运行态文本抓取，图标/标题/枚举/来源/专工/单位均已中文；`npm run verify` PASS；W1–W7 真机门全部回归 PASS（测试断言同步更新）。

## 3. 该看 / 不该看（建议分级）

**A. 大王该看（具身=与我有关的现在）**
1. 待办/待你确认 —— 要大王拍板的事；两段式确认保留。
2. 邮件/收件箱 —— 大王信件与需留意告警。
3. 对话 —— 直接问/指令。
4. **攻性防壁（防壁）** —— 谁在敲门/当前是否设防（W8 已映射；0.6.1 补齐图形化布防/档位/核级开关交互）。
5. 状态浓缩（态势/体征一句话）—— 只显示「健康 / N 项异常 / 心跳 X 次/分」结论，点开看控制台。

**B. 治理面不该在桌宠展开（建议收起，留 8899 控制台 / 观测六面）**
- 记忆与会话（身份漂移、镜像、并行会话 sid、上下文利用、规则违规、未兑现承诺、会话日志）→ 内部自省/调试。**与 2026-12-12 判词冲突，建议撤下入口**。
- 复盘/演化（闭环九段、审计统计、时间线告警与日志路径）→ 治理记账。
- 态势细节（九链分数矩阵、最弱链、桥健康、热点 detail、专工待办数、守护进程状态）。
- 成长内部度量（上下文增益清晰度/笔记数、思维使用量、演化侧待审）→ 只保留成就式摘要。

## 4. 能力映射矩阵（母仓能力 → 桌宠）

| 母仓能力面 | 端点/真源 | 桌宠状态 | 建议 |
|---|---|---|---|
| 收件箱/邮件 | `/api/siqqis/outbox*` + stream | ✅ W1 | 保留 |
| 治理态势（治理分/九链/最弱链/桥/热点） | `skyeye` + `vitals` | ✅ W2（过度展开） | 压缩为结论级 |
| 演化待决策（待办/审批） | `evolution/pending` + accept/reject | ✅ W3 | 保留 |
| 记忆/心智（会话日志、承诺、漂移、并行会话） | `session-memory` + `mind-full` | ✅ W4（过度） | 建议撤下/默认隐藏 |
| 演化复盘（闭环/统计/时间线） | `evolution/loop-status` + `stats` + `timeline` | ✅ W5（过度） | 建议撤下 |
| 对话 | `siqqis/chat/stream` | ✅ W6（受控） | 保留（成本告知+可中止） |
| 成长（技能树/思维/上下文/演化） | `siqqis/observation` growth 通道（`/api/siqqis/growth` 已退役） | ✅ W7 | 只留技能树总分/成长活跃摘要 |
| **攻性防壁（防壁）** | `firewall/situation` + `firewall/control/{status,confirm,apply}`（arsenal/detector/stranger/emergency/control） | ✅ W8 摘要 → 0.6.1 全交互（图谱/档位/核级开关/二次确认） | 已落地：[防壁契约](EMBODIMENT_HOME_GUARD_CONTRACT.md) · [交互盘点](PET_INTERACTION_AUDIT.md) |
| **星图（思考框架星图·联想脉搏）** | `GET /api/siqqis/thinking_framework/status`（已实测：`summary_cn`「联想脉搏 · 18 节点在位 · 22 条边 · 5369 条使用记录」） | ❌ 未映射 | 若接：只放一行摘要（归入态势或成长），不做大面板 |
| 星图（知识星图/星图对齐） | `data/starmap/*` + `starmap_query.py`（**无 HTTP 端点**）；对齐漂移告警已在收件箱（`patrol_starmap_alignment`）；`/api/siqqis/skyeye/chains|bridges|diagnostics` 为近亲 | ❌ 未映射（有告警消息，无面板端点） | 不做面板；如需面板先由母仓加 HTTP 投影 |
| 北极星 | `/api/siqqis/north-star` | ❌ 未映射 | 治理/方向面，留控制台 |
| 模型健康/在线/调用 | `/model-health`、`/model-live`、`/model-call-monitor` | ❌ 未映射 | 运维面，不进桌宠 |
| 组织健康/专工在线 | `/organization-health`、`/agents-live` | ❌ 未映射 | 治理面，不进桌宠 |
| 成熟度/技能树/解耦/自描述/效率/独白 | `/maturity`、`/skill-tree`、`/skyeye` 其余字段 | ❌ 未映射 | 治理控制台；`/efficiency` 同 |
| 子仓脉搏/unknown-unknowns/知识治理 signals | `/subrepos`、`/api/governance/unknown-unknowns`、`/api/monitor/...` | ❌ 未映射 | 治理面，不进桌宠 |
| 生命聚合（任务/活动/事件/平台/通知） | `/api/siqqis/life` | ⚠️ 部分（平台小宠来自本地 hook；通知已被 W1 取代） | 「当前主任务/最近完成」可考虑做一条摘要（候选，非必须） |
| 旧 siqqis 聊天/体/品牌 | `/api/siqqis/*` | 未用（W6 走 siqqis/chat） | 不重复接 |

**结论**：能力映射**不全**（攻性防壁、思考框架星图/联想脉搏、北极星、模型/组织健康等未接），但**已接的偏多**：W2/W4/W5/W7 有一半是治理内视面，属于「给系统自己/治理者看的」，不是给大王的具身界面。

## 5. 建议动作（待大王点头）

1. **桌面具身面收口为 4 个大王入口**：待办 / 邮件 / 对话 / 攻性防壁（W8 摘要，0.6.1 升交互）；态势压成「状态胶囊」一句话（治理分/失败数/心跳），无大面板。
2. **撤下（默认不露，留 8899 控制台）**：记忆、复盘；成长只留「技能树总分 / 思维活跃」摘要（可选留）。
3. **补映射**：攻性防壁摘要（`firewall/situation`）；思考框架星图只做 `summary_cn` 一行（并入态势/成长）。
4. 保留 1.0 六入口与 `PET_EMBODIMENT=off` 回 1.0 行为不变。

> **执行状态（2026-12-23，大王点头）**：§5 第 1/2/3（攻性防壁摘要）/4 项已落地为 W8，详见 [EMBODIMENT_HOME_GUARD_CONTRACT](EMBODIMENT_HOME_GUARD_CONTRACT.md)。
> - 已收口：rail = 待办 / 邮件 / 对话 / 防壁（0.6.1 更名）/ 成长（精简三分块）+ 状态胶囊一句话（治理分/失败数/心跳）；态势/记忆/复盘 rail·面板·路由·桥函数·托盘四件同删。
> - 已补映射：攻性防壁摘要（`/api/pet/home-guard` ← `/api/siqqis/firewall/situation`）；星图（思考框架 `thinking_framework/status`）一行摘要未做（可选，留后续）。
> - 1.0 六入口与 `PET_EMBODIMENT=off` 行为不变（各真机门关闭态用例覆盖）。
> - **W9 补记**：可见品牌统一「硅炁」（无 siqqis/硅炁）；待办摘要/来源英文词前端中文化（代码抽检/跳过/置信度高 等）；聊天窗恢复桌宠原 `chat_client.js/chat.css` 并改接 `/api/pet/chat/stream` + `/api/pet/chat/history`（修女仆皮肤旧 `#chat-panel` 规则双层 UI）；治理分状态胶囊移到顶部居中（`top:24px`）。
> - **0.6.1 补记**：按大王指示「家门→防壁 / 详情卡→攻性防壁」，攻性防壁从只读摘要升级为图形化可部署可交互（图谱节点开关/档位步进/核级 master_off/二次确认条）；同时盘点并补齐项目登记+移除、记忆编辑+删除、知识节点详情+邻居跳转，全量矩阵与保留边界见 [PET_INTERACTION_AUDIT](PET_INTERACTION_AUDIT.md)。
> - **0.6.1 P0 补记**：防壁拆分为边界盾 Eggshell（默认影子 ON、六形态、真实挂载）与攻性 7 武器（默认 OFF、五态明细）；配置种子只读 + 运行期覆盖；detector 每周期巡检；面板增运行自检 6 项、最近审计与「恢复出厂默认」。
