---
name: auto-doc-from-diff
description: "基于git diff自动生成变更文档 — 提取核心改动生成人类可读摘要"
disable-model-invocation: true
version: "1.0.0"
---
<!-- D-FORMAT:v3 -->
<!-- provenance: 2026-05-12 · 14专工工具链升级 · P2老龟 -->
agent: auto-doc-from-diff|自动文档生成|老朽→领导同志|git diff→变更文档

# 基于Git Diff的自动文档生成 Skill

> 基于git diff自动提取核心改动点，生成结构化的人类可读变更文档。

## 何时触发

- git push 后自动触发
- 用户要求"写个变更文档"/"总结改了什么"
- PR Review 时自动生成变更摘要
- 里程碑发布时自动汇总

## 工作流

```
┌─ Phase 1: Diff提取 ────────────────────────────┐
│ git diff HEAD~1 → 提取文件列表+改动统计        │
│ git log --oneline → 提取commit message          │
├─ Phase 2: 分类分析 ────────────────────────────┤
│ 按模块分类: api/ | services/ | web_ui/ | docs/ │
│ 按类型分类: bug fix | feature | refactor | docs │
│ 识别破坏性变更(breaking changes)                │
├─ Phase 3: 文档生成 ────────────────────────────┤
│ 生成结构化变更文档(frontmatter+分类+摘要)       │
│ 索引到 docs/<module>/CHANGELOG.md               │
│ 更新 INDEX                                      │
└─────────────────────────────────────────────────┘
```

## 文档模板

```markdown
---
doc_id: CHG-{date}-{short_hash}
module: {module}
type: changelog
status: draft
version: 1.0
created: {timestamp}
updated: {timestamp}
relates: []
---

# 变更摘要 - {date}

## 概览
- **提交数**: {N}
- **改动文件**: {M}
- **影响模块**: {modules}

## 变更分类

### Bug修复
- [ ] fix-1: 描述
- [ ] fix-2: 描述

### 新功能
- [x] feat-1: 描述

### 重构
- [x] refactor-1: 描述

## 破坏性变更
<!-- 如有 -->
- ⚠️ breaking-1: 描述 + 迁移指南

## 关联PR
<!-- 如有 -->
```

## 与老龟的协作

- 老龟改文档 → 自动触发 diff 分析
- diff 发现代码变更无对应文档 → 提示老龟补充
- 定期汇总 → 更新 CHANGELOG

## 检查清单

- [ ] git diff已提取？
- [ ] 变更已分类（bug/feature/refactor/docs）？
- [ ] 破坏性变更已标记？
- [ ] 文档已索引到 CHANGELOG？
- [ ] INDEX 已更新？
