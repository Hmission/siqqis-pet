---
description: "D-FORMAT v3 (CCN) 编码规范：所有 .md 规则文件的格式标准。查阅规则格式/写新规则/格式审查时加载。"
globs: []
alwaysApply: false
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- D-FORMAT:v3 -->
<!-- RULE_VERSION:1.0.0 -->
# D-FORMAT v3 — Cognitive Compressed Notation (CCN)

## §SPEC

基于三模型实测（Claude/122B/32B）确立的编码标准。

### 版本头（必须）
```
<!-- D-FORMAT:v3 -->
```

### 前言块（Cursor 必须）
```yaml
---
description: "简短中文描述"
alwaysApply: true|false
globs: []  # optional
---
```

### CCN 符号表

| 符号 | 含义 | 示例 |
|------|------|------|
| § | 块/段声明 | §TRIGGER, §LAW, §GATE |
| ∧ | AND | a ∧ b |
| ∨ | OR | a ∨ b |
| → | 推导/则 | condition→action |
| ¬ | 否定/禁止 | ¬patch(symptom) |
| ∈ | 属于 | x ∈ {a,b,c} |
| ⊆ | 子集/范围内 | change⊆scope |
| ≡ | 等价/伪装 | symptom_fix≡root_fix |
| ∀ | 对所有 | ∀ file ∈ changed |
| ≥ ≤ | 大于等于/小于等于 | budget:≤3 |
| ⛔ | 阻断/红线 | ⛔hallucination |
| ⚠ | 警告/需修复 | ⚠fix_needed |
| ✅ | 通过 | ✅return |
| ⚡ | 关键信号/闪存 | ⚡CLI:✗ |

### 块结构

```
§BLOCK_NAME{
  rule1 ∧ rule2
  condition→action | fallback
}
```

单行块: `§BLOCK: content`
多行块: `§BLOCK{ ... }`

### 混合 CCN 原则

关键中文术语保留（提升 122B/32B 召回率）：
- 角色/身份词保留：用户、专工、副脑
- 动作关键词保留：禁止、必须、先请示
- 领域名词保留：画布、节点、引脚、流水线

### 实测依据

| 消费模型 | 最优编码 | recall | compliance | efficiency |
|---------|---------|--------|-----------|-----------|
| Claude/Opus | 纯CCN | 100% | 100% | 20.4 |
| 122B | 混合CCN | 0.143 | 1.0 | 28.6 |
| 32B | 混合CCN | 0.357 | 1.0 | 28.6 |
| 全部 | ⛔极致压缩 | 0% | 失败 | - |

### 转换规则

1. v1/v2→v3: 替换 `` 为 `<!-- D-FORMAT:v3 -->`
2. 中文散文→CCN 块: 提取规则结构，用符号表压缩
3. 表格→CCN 内联: `key:value ∧ key2:value2`
4. 代码示例: 仅保留核心命令行，删除冗余注释
5. 长段落→§块: 每个独立关注点一个 §BLOCK

### 质量门禁

新建或修改 .md 文件必须：
- [ ] 含 `<!-- D-FORMAT:v3 -->` 头
- [ ] 使用 CCN 符号表
- [ ] 关键中文术语保留
- [ ] 无冗余散文
- [ ] description 字段简明（≤40字）
