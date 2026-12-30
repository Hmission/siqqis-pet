---
description: 规则/文档/规划冲突解决：当发现多份文档对同一事项有矛盾描述时，按本规则的优先级链和解决流程处理
alwaysApply: false
version: "1.0"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->
§PRIORITY_CHAIN{
 用户口述 > .cursor/rules > MASTER_EXECUTION_PLAN > 新版文档 > 旧版文档 > 已废弃
}

§ON_CONFLICT{
 1. 按优先级链判定, 高优先级为准
 2. 更新低优先级文档(或标注被覆盖)
 3. 短记忆记一笔
 4. 优先级相同∧矛盾→问用户
}

§PREVENT{
 新增规划前→搜已有文档是否有类似
 改规则时→检查其他.md是否矛盾
}
