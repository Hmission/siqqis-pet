---
name: dispatch-visual-regression
description: "Dispatch 页面视觉回归 + E2E 布局守护 — BackstopJS"
disable-model-invocation: true
version: "1.0.0"
---
<!-- D-FORMAT:v3 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- owned-by: eng-test-falcon · 猎隼 · Dispatch UI 守护 -->
<!-- created: 2026-05-29 · ADR-0166 Dispatch UI 紧凑重构 -->
agent: dispatch-visual-regression|Dispatch 视觉守护|本鸟→用户|布局零漂移,吸底不消失
trigger: dispatch视觉回归/dispatch布局测试/dispatch E2E/dispatch吸底验证/dispatch视觉回归测试
rules: value-eye-debug(左右眼根律);screenshot-text-model-guard(Qoder禁截图);code-hygiene
skill_of: test-falcon

# Dispatch 视觉回归 + E2E 布局守护 Skill

> BackstopJS 像素对比（左眼）+ Playwright DOM 断言（右眼），双通道零截图守护 dispatch 页面布局。

## 何时触发

- dispatch 页面 HTML/CSS/JS 变更后
- ADR-0166 相关重构后回归验证
- 里程碑发布前 dispatch 布局守护
- 响应式断点调整后验证

## 铁律

- **Qoder 环境严禁截图**：Qoder 是单模态 LLM，截图会卡死会话窗口。所有视觉断言必须走 DOM 属性/计算样式，禁止调用 `take_screenshot` / `takeSnapshot` 读取图像
- **BackstopJS 独立运行**：BackstopJS 截图对比在 CI/Bash 中执行，不在 Qoder 对话中读取截图结果
- **结果只读数值**：报告只读 PASS/FAIL 计数和 diff 百分比，不读图像文件

## 双通道执行流程

```
┌─────────────────────────────────────────────┐
│ Phase 1: BackstopJS 视觉回归（左眼·像素）    │
│  cmd: node_modules/.bin/backstop test       │
│       --config=backstop.json                │
│       --filter=Dispatch                     │
│  读取: report.json 的 Passed/Failed 计数    │
│  禁止: 读取 diff PNG 文件                   │
├─────────────────────────────────────────────┤
│ Phase 2: Playwright E2E 布局断言（右眼·DOM） │
│  cmd: npx playwright test                   │
│       dispatch_layout.spec.ts               │
│  断言: CSS 计算属性 + DOM 结构 + 交互行为   │
│  禁止: page.screenshot() / toHaveScreenshot │
├─────────────────────────────────────────────┤
│ 合并判定                                     │
│  双通道 PASS → 通过                         │
│  任一 FAIL → 定位根因 → 报告 + 修复建议     │
└─────────────────────────────────────────────┘
```

## Phase 1: BackstopJS 场景

| 场景 | 选择器 | 视口 | 说明 |
|------|--------|------|------|
| Dispatch_Default | `.dispatch-canvas-layout`, `.side-panel`, `.canvas-actions` | desktop/fullhd/largescreen | 默认态全页 |
| Dispatch_SearchExpanded | `.side-panel` | 同上 | 搜索下拉展开 |
| Dispatch_HeaderExpanded | `.project-header` | 同上 | 头部详情展开 |

执行：
```bash
# 建立基线（首次或批准后）
node_modules/.bin/backstop reference --config=backstop.json --filter=Dispatch

# 对比测试
node_modules/.bin/backstop test --config=backstop.json --filter=Dispatch

# 读取结果（只读 JSON，不读图像）
node -e "const r=require('./data/backstop/bitmaps_test/latest/report.json'); console.log('Passed:', r.tests.filter(t=>t.status==='pass').length, 'Failed:', r.tests.filter(t=>t.status!=='pass').length)"
```

## Phase 2: Playwright E2E 断言

测试文件：`tests/e2e/dispatch_layout.spec.ts`

断言覆盖矩阵：

| 断言项 | 方法 | 判定标准 |
|--------|------|---------|
| 吸底工具栏可见 | `evaluate` 读 `getBoundingClientRect().bottom` | `<= window.innerHeight` |
| 侧栏单行筛选 | `locator` 计数 `.filter-row-inline` 子元素 | `=== 3` |
| 搜索默认折叠 | `getAttribute('hidden')` | `!== null` |
| 搜索点击展开 | click + `getAttribute('hidden')` | `=== null` |
| 头部默认收起 | `getAttribute('hidden')` on `#project-header-meta` | `!== null` |
| 头部点击展开 | click + 联动检查 4 区域 | 全部 `hidden === null` |
| 卡片默认折叠 | `locator('details[open]').count()` | `=== 0` |
| 侧栏宽度 260px | `evaluate` 读 `getComputedStyle` | `260px` |
| 吸底工具栏 z-index | `evaluate` 读 `getComputedStyle` | `>= 210` |
| 响应式 1920x1080 | `setViewportSize` + 断言画布高度 | 画布 `>= 400px` |
| 响应式 2560x1440 | `setViewportSize` + 断言侧栏宽度 | `300px` |

## 与猎隼的集成

- 注册为猎隼 `ui_components` 链路子场景
- 猎隼左眼调用 Phase 1（BackstopJS），右眼调用 Phase 2（Playwright）
- 失败 → 猎隼分析根因 → 自愈或生成 bug report

## 回滚

| 场景 | 操作 |
|------|------|
| BackstopJS baseline 漂移 | 确认后 `backstop approve` 更新基线 |
| Playwright 断言过时 | 更新 `dispatch_layout.spec.ts` 中的选择器/阈值 |
| dispatch 页面结构大改 | 重建 baseline + 更新断言 + 更新 backstop.json selectors |

## 检查清单

- [ ] BackstopJS `backstop test --filter=Dispatch` PASS？
- [ ] Playwright `dispatch_layout.spec.ts` 全部 PASS？
- [ ] 未使用任何截图断言（DOM only）？
- [ ] Qoder 环境中未读取截图文件？
- [ ] 多视口覆盖（1440/fullhd/largescreen）？
- [ ] 吸底/折叠/响应式三大核心全部验证？
