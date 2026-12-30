---
name: create-node
description: "创建新节点类型全栈流程（创建节点·新增节点）"
disable-model-invocation: true
version: "1.0.0"
---

<!-- D-FORMAT:v3 | 鏈枃妗ｅ凡涓篋鏍煎紡銆傛湭鏍囪鏂囨。搴旀寜governance_policy.json#doc_format鍘嬬缉鍚庢爣璁?-->

# Skill: 创建新节点类型（全栈流程）

**触发词**：「创建节点」「新增节点」「添加节点类型」「create node」

## 用途

封装"创建新节点类型"的完整全栈流程，确保后端注册→前端菜单→引脚定义→组件→过滤器→测试一次到位，不遗漏。

## 前置

- 必须先与用户确认节点的设计：名称、用途、引脚（输入/输出）、nodeCategory、允许的画布层级
- 必须先读 `docs/workflow_studio/NODE_REGISTRATION_AND_PINS_SPEC.md`

## 步骤（按顺序执行，不可跳步）

### 1. 确认节点设计

与用户确认以下信息：

| 属性 | 值 |
|------|-----|
| 节点类型 ID | `xxx_node` |
| 中文名 | |
| nodeCategory | `logic` / `io` / `cluster` / `atomic` 等 |
| 画布层级 | `MAIN_CANVAS` / `CLUSTER_CANVAS` / `AGENT_CANVAS` |
| 执行引脚 | 有/无 executionIn、executionOut |
| 数据输入引脚 | 列表（名称、类型） |
| 数据输出引脚 | 列表（名称、类型） |
| 是否需要自定义 React 组件 | 是/否 |

### 2. 创建执行器

- 文件：`services/node_executors/xxx_executor.py`
- 必须实现 `async def execute(self, node_id, node_data, inputs, context)` 方法
- 导出到 `services/node_executors/__init__.py`

### 3. 注册节点

- 文件：`agents/register_control_nodes.py`（控制类节点）或 `agents/register_domain_nodes.py`（智能体类节点）
- 调用 `register_agent()` 注册，设置 input_ports/output_ports、allowed_levels

### 4. 前端菜单添加

- 前端在**连仓 旧项目-mvp**，不在本仓（旧 `human_review/web_ui/static/js` 一批 2026-06 已退役，见 `config/frontend_source_map.json` 的 `legacy_retired`）
- 文件：`editing_center/src/features/context-menus/menuBindings.ts`
- 在 `getMenuConfigForLevel()` 的对应层级菜单中添加该节点
- 同时在 `NODE_PORT_SEMANTIC_NAMES` 中添加语义名映射（`editing_center/src/core/types/node.ts`）

### 5. 菜单元数据

- 位置：节点中文名/图标/颜色随节点类型定义携带（旧 `nodeNames`/`nodeIcons`/`nodeColors` 集中查找表已随 JS 退役）
- 文件：`editing_center/src/core/types/node.ts`（类型声明）＋ `editing_center/src/features/context-menus/menuBindings.ts`（菜单渲染）

### 6. 引脚定义

- 文件：`editing_center/src/features/canvas-bootstrap/nodeCreation.ts`
- 在 `createNewNode` 函数中添加该节点的 `pinsFromMapping` 分支
- 设置正确的 `nodeCategory`（通过 `categoryOverride` 参数，定义在 `editing_center/src/features/context-menus/menuCreationNodes.ts`）

### 7. nodeCategory 归属检查

- 文件：`editing_center/src/core/utils/nodeFilters.ts`（实现）＋ `editing_center/src/core/types/node.ts`（常量声明）
- 检查 `SUB_CANVAS_ONLY_CATEGORIES` 和 `isMainCanvasNode()`
- 如果是主画布节点（如 `io`、`logic`），确保其类别**不在** `SUB_CANVAS_ONLY_CATEGORIES` 中
- 如果是新类别，更新 `SUB_CANVAS_ONLY_CATEGORIES` 或 `isMainCanvasNode()`

### 8. React 组件（若需要自定义 UI）

- 文件：`editing_center/src/features/canvas-bootstrap/rfNodeComponents.ts`
- 注册自定义组件，使用 `data.executionIn`/`data.executionOut`（不是 `data.executionInputs`）

### 9. 验证

运行全栈一致性检查：
```bash
python scripts/governance/check_node_fullstack.py --node xxx_node
```

### 10. 更新文档

- 更新 `docs/workflow_studio/CANVAS_NODE_PIN_INDEX.md` 的 nodeCategory 归属表（如有新类别）
- 运行 `python scripts/search/refresh_block_index.py` 刷新块索引
- 运行 `python scripts/governance/doc_governance_sync.py` 同步文档治理

## 常见坑

1. **nodeCategory 设错导致过滤**：主画布节点的 category 不能是 `atomic`/`agent` 等子画布类别
2. **引脚 type 属性错**：executionIn 的 type 必须是 `'input'`，executionOut 的 type 必须是 `'output'`
3. **忘记 menu_ui.js 元数据**：节点会出现在菜单中但没有中文名和图标
4. **忘记 app_a.js 引脚定义**：节点创建后没有引脚
