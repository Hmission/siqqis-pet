---
description: "TDD垂直切片纪律：red-green-refactor一次一个行为，禁止水平切片。写测试/修bug/新功能/重构时触发。吸收自mattpocock/skills TDD技能。"
alwaysApply: false
version: "1.0"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->
<!-- provenance: mattpocock/skills · tdd/SKILL.md · 2026-05-12 吸收 · evidence_tier=E1 · ref KAL_MATTPOCOCK_SKILLS_SOURCE_RECON_2026_05_12 -->

§TRIGGER: 写测试∨修bug∨新增功能∨重构∨用户说"写测试"/"加单测"/"TDD"/"红绿重构"

§PHILOSOPHY{
 核心: 测试应通过公共接口验证行为, 不验证实现细节。代码可以完全改变; 测试不能。
 好测试=集成式: 通过公共API演练真实代码路径。描述系统做什么, 不是怎么做。好测试读起来像规格说明。
 坏测试=耦合实现: mock内部协作者、测试private方法、通过数据库直接查询而非接口。警告信号: 重构时测试挂了但行为没变。
}

§VERTICAL_SLICE_IRON_LAW(垂直切片铁律){
 禁止水平切片: 批量写所有测试 → 批量写所有实现。
 水平切片产出垃圾测试: 测试想象的行为而非真实行为; 测试数据结构而非用户行为; 在未理解实现前承诺测试结构。

正确做法=垂直切片(tracer bullet):

RED:  写第一个测试 → 失败
GREEN: 写最小代码通过 → 通过
RED:  写第二个测试 → 失败
GREEN: 写最小代码通过 → 通过
...重复...

每次只测一个行为。每个测试回应上一个周期学到的东西。
}

§WORKFLOW{
 ① 规划:
   - 确认公共接口变更
   - 确认要测试的行为(优先级排序)
   - 识别深模块机会(小接口、深实现)
   - 列出要测试的行为(非实现步骤)
   - 获用户批准
   - 问: "公共接口该长什么样? 哪些行为最重要?"

 ② Tracer Bullet(示踪弹):
   RED: 写第一个测试验证一个行为 → 失败
   GREEN: 最小代码通过 → 通过
   证明路径端到端可工作。

 ③ 增量循环:
   每个剩余行为:
     RED: 写下一个测试 → 失败
     GREEN: 最小代码通过 → 通过
   规则: 一次一个测试; 刚好够通过当前测试的代码; 不预测未来测试; 测试聚焦可观察行为。

 ④ 重构:
   所有测试通过后:
   □ 提取重复
   □ 深化模块(将复杂度移到简单接口后面)
   □ 自然应用SOLID
   □ 考虑新代码揭示的现有代码
   □ 每步重构后跑测试
   禁止在RED时重构。先到GREEN。
}

§CHECKLIST_PER_CYCLE{
 □ 测试描述行为, 非实现
 □ 测试仅用公共接口
 □ 测试能在内部重构后存活
 □ 代码最小化——刚好够这个测试
 □ 未添加推测性功能
}

§REF: code-hygiene.md | debug-recon.md | debug-fix.md
