---
description: 功能设计必须前后端联动：新增节点/功能/接口时，必须同时考虑后端注册+前端菜单+引擎集成+用户可见性。每次新增功能或节点时必读。
alwaysApply: false
version: "1.0"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->
§TRIGGER: 新增功能、新增节点类型、新增API接口、修改节点行为
§PRINCIPLE: 功能≡后端能力+前端可见性+用户可操作性 ∧ 缺一端≡用户用不上

§NODE_CHECKLIST{
 链路门禁: 注册/修引脚或连线 → 先读 docs/workflow_studio/CANVAS_NODE_CHANGE_LINK_SPEC.md（八环节+必读分级）
 后端: 执行器(services/node_executors/xxx_executor.py) ∧ 导出(__init__.py) ∧ 注册(register_agent) ∧ 端口(input_ports/output_ports) ∧ 层级(allowed_levels) ∧ 引擎集成
 SSOT: 后端注册→/api/lab/agent-nodes+asset-library自动暴露 ∧ 标准节点(95%)→无需前端手动改
 前端(特殊节点): 右键菜单(menuBindings/contextMenuItems 等) ∧ 菜单位置(合理分组) ∧ 菜单元数据(nodeNames/nodeIcons/nodeColors) ∧ createControlNode(categoryOverride) ∧ nodeCategory(MAIN_CANVAS_CATEGORIES/SUB_CANVAS_ONLY_CATEGORIES) ∧ 自定义UI(react_flow注册) ∧ pinsFromMapping(createNewNode) ∧ NODE_PORT_SEMANTIC_NAMES
 静态闭环: 改菜单或画布相关 TS→human_review/web_ui 必须 npm run build（lab/studio 走 static/js/canvas-bundle.js，非 vite dev 内存）∧ 见 pitfalls EXP-032 ∧ NODE_REGISTRATION_AND_PINS_SPEC §九
 用户可操作: 菜单可见 ∧ 能拖出 ∧ 能连线 ∧ 能执行 ∧ 结果可见
}

§API_CHECKLIST{
 后端路由(FastAPI) ∧ 前端调用 ∧ 错误处理(友好提示) ∧ 异步→loading状态
}

§MODIFY_CHECKLIST{
 改后端数据格式→前端渲染/解析同步?
 改前端交互→后端API同步?
 改allowed_levels→菜单配置同步?
 改端口/类型→现有模板更新?
}

§FILES{
 注册新节点: agents/register_*.py | lab_workflow_studio_core.js getMenuConfigForLevel
 执行器: services/node_executors/
 自定义UI: lab_workflow_studio_react_flow.js
 菜单分组: lab_workflow_studio_core.js xxxNodes
 API: api/*.py human_review/api/ | lab_workflow_studio_app_*.js
 菜单过滤: lab_workflow_studio_menu_ui.js
}

§VERIFY{
 python scripts/governance/check_node_fullstack.py --node <node_type>
 python scripts/governance/check_doc_code_consistency.py
 python scripts/search/build_all_indexes.py --only block --check
 实验室静态页: cd human_review/web_ui && npm run build（改菜单/画布 TS 后必选）
}

§PITFALL{
 后端注册但右键看不到→菜单未添加
 菜单有但创建不了→action/data.type错误
 创建了无引脚→input_ports/output_ports缺失
 主画布不该出现→allowed_levels错误
 IO类不显示→需手动加菜单 ∧ ¬依赖自动加载
 源码已改菜单/文案但页面仍旧→未 npm run build 更新 static/js（EXP-032）
}
