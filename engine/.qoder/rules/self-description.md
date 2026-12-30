---
description: "程序块级自描述：关键代码文件在文件头声明修改前置条件和约束，LLM读取时自动注入规范。写代码/修配置/改模块时必读。"
alwaysApply: false
version: "1.1"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->
§PRINCIPLE{ LLM修改前Read→文件头自描述≡零成本规范注入 }
§FORMAT_PY{ docstring末尾追加: 修改前置条件:|修改约束: }
§FORMAT_JS{ block comment末尾追加: * 修改前置条件:|* 修改约束: }
§RULE{
 前置条件≡修改前必做(读文档/查API/注册表) | ¬泛泛注意安全
 约束≡绝对不允许∨必须遵循模式 | 具体到操作级
 每项≤1行∧前置≤5∧约束≤5 | 引用→相对路径
 前后端联动→标注对端路径 | API→标注endpoint+管理界面
 已有docstring→追加末尾
}
§CODE711_MIN{
 试点/关键文件→文件头含「代码级711锚点:」且指向 docs/platform/CODE_LEVEL_711_MINIMUM_SSOT.md
  推荐按需一行标注 711·自验证/自诊断 等证据路径 | 块级定位→project_search.py --block + data/block_index.json
 SSOT: docs/platform/CODE_LEVEL_711_MINIMUM_SSOT.md
}
§CODE711_ENGINE{
 动引擎/流水线 Python 文件头须含三指针：「太极锚点」「业界范式:ADR-0041」「代码级711锚点」
  门禁：scripts/governance/check_engine_touch_has_711_anchor.py（pre-commit **硬门禁**）+ `design_first_gates`（三件套+设计溯源 · 见 governance_policy#design_first_sop）
}
§RUNTIME_SELF{
  拦截点/硬拒/停链/人审未放行 必须能在响应或 stderr 打出 SSOT 指针（intercept_payload 或 str(SelfDescribingError)）
  SSOT: docs/engine/INTERCEPT_POINT_REGISTRY.yaml + docs/engine/RUNTIME_SELF_DESCRIPTION_SOP.md · 对账 scripts/governance/check_self_describing_intercepts.py
}
§PRIORITY{ 关键文件≡多人/多智能体改∧曾出错∧领域规范 | 工具/测试/data¬需 }
§GOVERNANCE{ 711自描述维度 | 新增/改关键文件→检查补自描述 | 老龟归档→缺→inbox提醒 }
