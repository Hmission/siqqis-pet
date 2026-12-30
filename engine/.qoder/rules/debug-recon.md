---
description: "Debug侦察与定位(自治理)：进入debug的唯一入口。侦察→三链路分析→定位根因→自动导航到下一阶段。debug/排错/报错/修bug/定位问题/排查错误时触发。"
alwaysApply: false
version: "1.1"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->
§TRIGGER: debug∨排错∨报错∨修bug∨定位错误∨排查问题 → 必先读本规则
§PREMISE: 用户×懂程序 ∧ 智能体必须完全兜底

§UI_BROWSER_GATE(条件强制){
  触发≡ `browser-debug.md` §TRIGGER 同族(看浏览器|DOM|页面截图|控制台|网络|前端调试|browser debug 等)
  必须先满足 `browser-debug.md` §UI_DOM_CSS_EVIDENCE 最小证据包，再进入 §STEP1_THREE_CHAINS
  证据未齐: 禁止改样式相关模板/CSS；仅允许 MCP/快照/控制台/网络取证
  UI/浏览器场景下 §0A_6D_PACK 的「面」须显式含 DOM|CSS；「态」须列出 static/hover/pressed/dragging 中与问题相关的子集(无交互则注明 static-only)
  可复制填槽: `docs/platform/SIQQIS_6D_GOVERNANCE_COST_AND_EXECUTION_PROTOCOL.md` · UI/浏览器 6D 模板
}

§MUST{
 root_cause_first ∧ best_practice_fix ∧ multi_chain_analysis ∧ fix_once_at_root ∧ cross_module→read_design_doc
}
§PROHIBIT{
 patch(if-else∨try-catch∨特殊处理) | ¬root_cause→改码 | 多处重复添相同逻辑 | 消费者兜底→源头统一格式
 ¬read_design_doc∧cross_module_fix | 擅改设计逻辑(除非设计疏漏∧用户确认) | 下游兜底链→上游根因修
}

§CROSS_MODULE{
 1. read(design/spec) via `project_search.py --docs`
 2. ¬change_design_logic→must(改设计∧报用户确认)
 3. post_fix: 修复≡各模块设计文档一致?
}

§DATA_CONTRACT{
 统一数据流: 各环节兜底≡无统一数据流→源头修一次
 契约: 下游输入契约≡dict→由源头产出
 一个错不修源头→后面几十处补丁
}

§STEP0_RECON(强制){
 §0A_6D_PACK(强制){
  产出: 6D包={链,簇,面,锚,态,策}
  链: 执行链? 触发顺序?
  簇: 布局簇|存储簇|初始化簇|数据簇
  面: DOM|CSS|状态|存储|API|时间
  锚: 北极星候选 1~3个
  态: 首帧态|二阶段态|回读态|刷新态|运行中态翻转 | UI/浏览器须叠加 static|hover|pressed|dragging 子态(无关则写 static-only)
  策: 查链路|查状态翻转|查契约|查爆炸半径
  UI/浏览器填槽: 见 `SIQQIS_6D_GOVERNANCE_COST_AND_EXECUTION_PROTOCOL.md` 文档内「UI/浏览器 6D 模板」表(Wave 71)
  §PROHIBIT: 只报症状不报链/锚/态 | ¬产出北极星→改码 | 连续两轮¬更新6D包
  §DEFAULT_ANCHOR: 先正常后异常∨刷新后翻转∨首帧正确二阶段失效 → 时序态翻转bug → 首查: DOMContentLoaded, 初始化, 持久化恢复, 异步回填, 二次渲染
 }
 侦察命令:
  project_search.py --chain <链路ID> | --block <文件> [关键词] | --code <关键词> | --pitfall <领域> | --hotspot <领域>
  project_search.py --caller <函数> | --callee <函数> | --impact-code <函数>
  Grep: 仅动态调用/字符串常量/索引未覆盖时补盲
  症状速查: 流水线失败→DC-01+EC-01, data/workflows/executions/{id}/ | LLM失败→DC-03+EC-02, logs/audit_agents.jsonl
  审阅积压→BC-01, /dispatch+/review/collaboration | 画布异常→DC-04, data/workflows/pipelines/{id}.json
  智能体无回复→MC-01/MC-02, data/dazhi/sessions/ | 浏览器测试失败→MCP状态, 禁止降级纯API
  连线错位/引脚不对→DC-04+画布数据, 先§0.5 | 画布模块索引: data/canvas_manifest_index.json(24个TSX)
  execution_trace_inspector.py --latest | canvas_health_check.py | node_step_debugger.py <exec_id> --data-flow
  knowledge_graph_query.py --impact <文件> | audit_manifests.py | exception_handler.py --error "<文本>"
  debug_session_tracker.py --start --issue "<问题>" | build_code_dependency_graph.py --impact <路径>
 }
 §0.5_CANVAS_VALID(流水线/子工作流必做){
  python -m services.workflow_wiring_validator --sub-wf <id>
  引脚类型≡STANDARD_6CH | 执行流: event_start→所有功能节点可达
  顺序铁律: ①画布数据(连线/引脚) → ②引擎逻辑 → ③外部依赖
 }
 §0.75_DIFFICULTY{
  A(快速): 已定位函数/行 ∨ 错误日志清楚 ∨ 长记忆有解法 ∨ 数据断点明确 → 进§1
  B(困难): 3+轮难确定 → 增强(日志/smoke/debug脚本)→报用户→先增强→回§1
 }
}

§STEP1_THREE_CHAINS(核心){
 功能链路: 触发→完成? 每步输入/处理/输出? 第一个出错=根因
 数据链路: 源→序列化→传输→反序列化→转换→存储→读取→渲染; 每节点type/结构/值; 首次变形/丢失=根因
 关联链路: project_search.py --impact-code <函数> 看1~2hop扩散
 流水线监控: rg "\"chain\":\"M[12]\""|M3|M4|M5|M6|M7|M8 data/pipeline_monitor/ → data/pipeline_monitor/{id}.jsonl + log_alerts.jsonl
 全局侦察: Grep全覆盖 | 列所有调用点 | 一次全改 | 大文件→块索引 | 查链路地图
}

§META_RULE(最高优先级){
  三链路→定位根因 → 汇报「根因XXX,建议修YYY,改动范围ZZZ」 → 等用户「做/修/执行」→改码
  例外: 用户「直接修/不用问我」
  纪律红线: 宣称「根因已定位」→ §0A 锚(北极星)非空；空锚≡未完成定位，不得输出正式修复结论。结构化回写见 `GOVERNANCE_RETURN_TELEMETRY_SSOT.md` · six_d_pack
}

§DIAGNOSIS_SIX_PHASE(Pocock·2026-05-12吸收·调试六阶段纪律){
 §P1_FEEDBACK_LOOP(回路优先·最核心){
  铁律: 没有快速、确定性、agent可运行的 pass/fail 信号 → 禁止进入假设阶段。
  回路就是技能本身。有回路 = bug 90% 已定位。
  10种回路构造方案(按优先级):
   ① 失败测试(最薄缝的单元/集成/E2E)
   ② curl/HTTP脚本(对运行的dev server)
   ③ CLI调用 + 固定输入 + diff已知正确快照
   ④ 无头浏览器脚本(Playwright/Puppeteer)驱动UI断言DOM/控制台/网络
   ⑤ 捕获trace重放(保存真实网络请求/payload到磁盘→隔离重放)
   ⑥ 一次性Harness(启动最小子系统+mock依赖→单函数调用)
   ⑦ 属性/模糊循环(1000随机输入找失败模式)
   ⑧ 二分Harness(旧版vs新版二分→git bisect run)
   ⑨ 差分循环(同输入新旧版本/双配置→diff输出)
   ⑩ HITL bash脚本(最后手段·人点击但回路结构化)
  回路自迭代: 已有回路→问: 能更快吗? 信号能更锋利吗? 能更确定性吗?
  30秒抖动回路≈没回路。2秒确定性回路=调试超能力。
  非确定性bug: 目标不是干净复现→是提高复现率。1%不可调试→50%可调试。
  确实造不出回路→停止+列出所有尝试+向用户申报。禁止无回路进入假设。
 }
 §P2_REPRODUCE(复现){
  运行回路·看bug出现·确认:
  □ 回路产生的失败模式是用户描述的失败(不是附近的另一个失败)
  □ 多轮可复现(非确定性bug: 复现率够高能调试)
  □ 已捕获确切症状(错误消息/错误输出/慢计时)
  禁止未复现就进入假设。
 }
 §P3_HYPOTHESISE(多假设排序){
  铁律: 产生3-5个排序假设再测试任何一个。单假设锚定在第一个看似合理的想法。
  每个假设必须可证伪: 格式="如果X是原因,那么Y会让bug消失/让bug恶化"。
  说不出预测→假设是感觉→丢弃或锐化。
  向用户展示排名后再测试(利用人类领域知识做廉价checkpoint)。用户AFK则按自己的排名继续。
 }
 §P4_INSTRUMENT(单变量探测){
  每个探测必须映射到§P3的特定预测。一次只改一个变量。
  工具优先级: ①调试器/REPL断点(一个断点胜过十个log) ②边界log区分假设 ③禁止"log一切再grep"。
  每个debug log必须带唯一前缀标记(如[DEBUG-a4f2])→收尾时一个grep全清。
  性能回归: log通常错误→先建立基线测量→再二分。测量先行,修复后行。
 }
 §P5_FIX_REGRESSION_FIRST(回归测试先于修复){
  回归测试在修复之前写——但仅在存在正确缝时。
  正确缝: 测试在调用点处演练真实的bug模式。缝太浅(单调用者测试但bug需多调用者→假信心)。
  无正确缝→这本身就是发现: 代码架构阻止了bug被锁定→标记→交给/improve-codebase-architecture。
  有正确缝: ①最小复现转为失败测试 ②看它失败 ③应用修复 ④看它通过 ⑤用原回路重跑完整场景。
 }
 §P6_CLEANUP_POSTMORTEM(清理+验尸){
  声明完成前必检:
  □ 原复现不再出现(重跑P1回路)
  □ 回归测试通过(或缝缺失已文档化)
  □ 所有[DEBUG-xxx]标记已清除(grep前缀)
  □ 一次性原型已删除(或移到明确标记的debug目录)
  □ 正确的假设写在commit/PR消息里(让下个调试者学习)
  最后问: 什么能防止这个bug? 若答案涉及架构变更(无好测试缝/纠缠的调用者/隐藏耦合)→移交给/improve-codebase-architecture技能并附细节。
  建议在修复之后做,不在之前——现在比刚开始时有更多信息。
 }
}
§DIAGNOSIS_PROVENANCE: 本节吸收自 mattpocock/skills · diagnose/SKILL.md · 2026-05-12 · evidence_tier=E1 · ref `docs/platform/KAL_MATTPOCOCK_SKILLS_SOURCE_RECON_2026_05_12.md`

§NAV{
 根因已定位→ 常规bug→debug-fix.md | 性能/超时→debug-performance.md | 定位失败→暂停,报用户
 修复完成: debug_session_tracker.py --end --result "描述" | --stats
 偶发bug∨视觉不一致∨状态异常→ 先读 value-eye-debug.md §THREE_QUESTIONS（正确值契约前置）
}

§CANVAS_FRONTEND(2026-02){
 bug在新模块→改src/ TSX/TS, 读manifest | bug在遗留JS→src/修→bridge.ts暴露, 禁止往遗留JS加代码
 构建: npx vite build | manifest: audit_manifests.py | 分层: types→utils→services→stores→hooks→components
 健康: healthReporter.ts → POST /api/governance/canvas-health
}

§REF: code-hygiene.md | doc-read-and-module.md
