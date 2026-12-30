---
name: visual-regression-agent
description: "视觉回归测试专项 — visual_test_analyzer.py + Sto"
disable-model-invocation: true
version: "1.0.1"
---
<!-- D-FORMAT:v3 -->
<!-- provenance: 2026-05-12 · 14专工工具链升级 · 开源替代版 -->
agent: visual-regression-agent|视觉回归代理|本鸟→头儿|开源视觉回归

# 视觉回归测试专项 Skill

> 封装 visual_test_analyzer.py + Storybook + BackstopJS 三件套开源工作流，零Token全离线。

## 何时触发

- UI/前端变更后的视觉回归测试
- 里程碑发布前的全页面截图对比
- 响应式布局回归验证（多viewport）
- 暗色/亮色主题切换验证
- 组件级视觉变更验证

## 三件套工作流

### Phase 1: 组件级 — Storybook截图对比
```
# Storybook + @storybook/addon-storyshots
npx storybook build && npx storyshots
```
- **适用**: 组件库、设计系统
- **输出**: 组件截图 + Git管理基线
- **优势**: 零Token、离线可用

### Phase 2: 页面级 — BackstopJS
```
# 开源视觉回归（puppeteer截图+像素对比）
npx backstopjs test
```
- **适用**: 完整页面、多viewport
- **输出**: 像素diff报告 + 差异热力图
- **优势**: 零Token、配置驱动、CI友好

### Phase 3: AI增强 — 自有 visual_test_analyzer.py
```
# 项目自有的视觉对比分析器
python scripts/testing/visual_test_analyzer.py --report <结果目录>
```
- **适用**: 深度差异分析
- **输出**: 差异热力图 + 统计报告
- **优势**: 零外部依赖、代码完全可控

## 执行流程

```
┌─ 决策树 ────────────────────────────┐
│ 改了什么？                          │
│ ├─ 组件级 → Storybook截图对比       │
│ ├─ 页面级 → BackstopJS              │
│ ├─ 用户旅程 → Prowl QA              │
│ └─ 全部 → 三件套依次执行            │
├─ 结果分析 ──────────────────────────┤
│ ✅ Pass → 归档截图 + 更新基线       │
│ ❌ Fail → 生成diff报告 → AI审核     │
└────────────────────────────────────┘
```

## 与啄木鸟/猎隼的协作

- 前端变更自动触发视觉回归
- 视觉回归失败 → 啄木鸟/猎隼分析根因
- 视觉回归通过 → 继续执行右眼测试

## 检查清单

- [ ] 组件变更 → Storybook截图对比了？
- [ ] 页面变更 → BackstopJS跑了吗？
- [ ] 多viewport覆盖（desktop/tablet/mobile）？
- [ ] 暗色/亮色双主题？
- [ ] 失败用例已分析根因？
- [ ] 新基线已归档到Git？
