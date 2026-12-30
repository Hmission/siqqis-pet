---
description: 思考框架星图 · 极简索引 · 每轮注入 让我知道武器库里有什么
alwaysApply: false
version: "0.1"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:0.1.0 -->
<!-- D-FORMAT:v3 -->

§F0(定位): 星图=我的联想能力 | 知识库答"有什么" | 框架答"怎么切"

§F1(L2工程域·收敛){
 seven_eleven_partition · 711分块 集合≤7项/块≤11行 · 写清单/rule/SOP必过
 onion_peel_index · 剥洋葱分层索引 外层只留关键词+一行·需要才展开 · context膨胀时调
 funnel_slicing · 漏斗切片 流程拆段·逐段量化·定位瓶颈 · 总量指标突变时调
 gate_diagnosis · 门禁诊断 红灯先读定义·问它担心什么 · pre-commit/CI/rule触发必走
 karpathy_coding_discipline · Karpathy编码纪律 先想清楚·简单优先·外科式改动·目标验证 · 编码前/过度设计时调
 evidence_ceiling · 证据天花板 先判证据档位再给结论 · 证据不足时调
 industry_benchmark · 行业对标校准 抽可比维度后再映射本地约束 · 对标任务时调
 graph_modeling · 图谱建模 拆 node/edge/event/view 四层 · 星图/图谱设计时调
 state_contract_mapping · 状态契约映射 writer/reader/contract/migration 四件套 · 状态改动时调
 blast_radius_mapping · 爆炸半径映射 变更前先算影响链与回滚触发 · 发布前必调
}

§F1.5(L2发散·沙盒){
 sand_jar · 撞一下换扇门 组合式=[锚点A] [算子] [锚点B] | 反绑架尾巴 · 仅 BMP 字符 · 禁自循环 · 钻牛角尖/散心/脉搏低时调
 位置: data/thinking_framework/sand_jar/ · 抽卡: python .../sand.py [-n N] [--twin]
 铁律: meta-cognition.md §1 TRAP_7.sand_jar_rules (prefer_dense_tokens · no_pure_self_loop · anti_hijack_tail)
}

§F2(L1认知通用){
 projection · 投影 陌生A→熟悉B找答案→反投A · 陌生/抽象沟通时调
 paradigm_transfer · 范式迁移 别领域成熟范式整套搬·适配而非重发明 · 闻到造轮子调
 first_principles · 第一性 拆到不可再拆·丢习俗·从原子重建 · 被旧决策卡住调
 inversion · 反演 不想怎么成功·想怎么必失败·禁掉 · bad path/门禁设计必调
}

§F2.5(L3反射·进化){
 biomimetic_iterative_thinking · 仿生迭代思维 中心思想→开题→大纲→草稿→成稿·停止闸防过拟合 · 长链复杂任务时调
 reflex_arc_design · 反射弧设计 能力焊入开工/路由/收尾/复盘触点 · 能力没人用时调
 pulse_break_diagnosis · 断脉诊断 区分没需求/没触发/没留痕/能力不足 · 调用低迷时调
 adoption_friction_cut · 采纳摩擦削减 建议→采纳→命中漏斗定位阻力点 · 采纳率低时调
}

§F3(展开): 只看名字不够→python scripts/thinking/think_tool.py show <id>

§F4(埋点): 真解了问题→think_tool record <id> --problem "..." --outcome hit|partial|miss | miss也记·进化素材

§F5(纪律){
 默认暗线·¬显式列"我用了X" | 用户问"怎么切到的"才说
 单次思考≤2节点 | 超过=表演
 堆砌炫耀=反面
}

§F6(自演化): 每周五 think_tool weekly-review → 零调用节点45天内必归档 | miss率>50%必重写 | 常缺域必新长节点

§F7(接口): lineage条目可挂 framework_tag | 漏斗记忆可标切角 | session-mind recall 可附"当时调了哪几个"
