---
description: "双眼诊断：先问正确值存不存在、是什么，再看实际值是什么——delta就是根因。debug/偶发bug/视觉不一致/状态异常/渲染错误时触发。"
alwaysApply: false
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->

# 双眼诊断律 · Value-Eye Debug Protocol

## 核心认知

程序运行的结果本质是**函数值**，不是像素。

- **左眼（视觉眼）**：截图/VLM/肉眼——能告诉你"看起来不对"，是**假说生成器**
- **右眼（值眼）**：状态探针/assert/日志——能告诉你"具体哪个字段是多少"，是**根因定位器**

只有左眼：你只知道"坏了"，不知道哪里坏。
只有右眼：你直接看到坏值，delta即根因。

§THREE_QUESTIONS(任何 bug 入口必先问){
  Q1: 正确值**存在**吗？（有没有一个"它应该是什么"的精确定义）
  Q2: 正确值是**什么**？（写出可断言的具体数值/状态/枚举）
  Q3: 实际值**现在**是什么？（加探针读出来）
  δ = Q3 − Q2  →  δ 就是 bug，不是 bug 的症状
  Q1=否 → 先定义正确值契约，再继续
}

§VALUE_CONTRACT(先于 fix 必须写下){
  format: { field: expected_value, tolerance?: ±n }
  覆盖层次: ui_state ∧ js_state ∧ (css_vars if 渲染) ∧ (api_response if 后端)
  mutation_sentinel: 共享引用对象需单独暴露原始值（防止 in-place 污染检测）
  反例：「颜色看起来不对」← 非契约；「--color-primary = #5F55D6」← 契约
}

§PROBE_TEMPLATE{
  # 前端 JS 标准探针（闭包变量必须通过 window.X_DEBUG 暴露）
  window.X_DEBUG = function() {
    return {
      /* 所有相关闭包状态变量 */
      /* 共享引用对象的快照值（mutation sentinel） */
      /* DOM/CSS 当前渲染值 */
      /* WebGL/Canvas 内部状态 */
    };
  };
  window.X_DEBUG.assert = function() {
    var s = window.X_DEBUG();
    var errors = [];
    /* 逐字段对比 CONTRACT 值 */
    return { pass: errors.length === 0, errors, state: s };
  };
  window.X_DEBUG.runTest = function(n) { /* n轮自动循环 + assert */ };
  window.X_DEBUG.contract = { /* 契约常量，便于 devtools 查看 */ };

  # 后端 Python 标准探针
  # GET /debug/state（仅 dev 环境）返回关键状态字段
  # 或在关键路径加 logger.debug('[MODULE] field=%s expected=%s', actual, expected)
}

§TRACE_LOG(关键路径必须有结构化日志){
  前缀格式: [MODULE-NAME] function_name field=value → field=value
  状态变更点: entry(入参) ∧ decision(决策分支) ∧ exit(出参)
  mutation 风险点: 共享对象被赋值时必须 log 赋值前后的引用是否同一对象
  console.log('[KG-CUBE] renderPanorama face=' + activeFace + ' rot=(' + x + ',' + y + ')')
}

§MUTATION_TRAP(共享引用 in-place 污染 · 高频偶发根因){
  症状: bug 是偶发的 ∧ 与"某次操作之后"相关
  检测: contract 中加 sharedRef.field 的原始值快照
  修复: 赋值时用 {x: ref.x, y: ref.y} 浅拷贝，不直接把共享 const 当 mutable 引用
  例: kgCubeRotation.main = kgCubeFaceRotations.panorama  // BUG：共享引用
      kgCubeRotation.main = { x: rot.x, y: rot.y }       // 正确：拷贝
}

§SEQUENCE{
  1. 收到 bug 报告 → 立刻写 VALUE_CONTRACT（不先改代码）
  2. 加 PROBE（window.X_DEBUG 或 logger）
  3. 读探针 → 得到 actual 值
  4. δ = actual − contract → δ 非空则找写入 δ 的代码路径
  5. 修 δ 写入点（根因），不修症状
  6. 加 TRACE_LOG 确认 delta 消失
  7. runTest(n) 全绿 → 才算闭环
}

§VISUAL_EYE_ROLE{
  截图/VLM 用途: 方向感知 ∧ UX 确认（用户感知）
  禁止用途: 根因定位 ∧ 修复验证
  顺序: 视觉眼先给方向 → 值眼给根因 → 视觉眼最后确认 UX
}

§REF{
  evidence-ceiling.md   · 证据档位决定行动野心
  debug-recon.md        · debug 唯一入口 + 三链路
  meta-rule-core.md §LAW · conclusion→must(evidence)
  自证案例: 未落地（页面已模块化，见 docs/sop/SETTINGS_KG_PAGE_MODULAR_SPLIT_SOP.md）· kgCubeFaceRotations.panorama 共享引用 mutation bug
           · 偶发 · 用 faceRotPanorama mutation sentinel 定位 · 2026-05-07
}
