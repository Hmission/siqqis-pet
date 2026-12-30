---
name: biomimetic-iterative-thinking
description: "仿生迭代思维 — 中心思想、开题、大纲、草稿、成稿与过拟合停止闸"
version: "1.0.0"
---
<!-- D-FORMAT:v3 -->

# 仿生迭代思维技能

## 定位

把复杂任务从“一次性生成”改成“有限轮、可验证、可停止”的仿生迭代。星图节点负责唤醒，本 Skill 负责实际执行。

## 触发条件

- 用户说「迭代思维」「仿生思维」「过拟合」「停止条件」「最佳迭代次数」
- 用户要求“先写文档，然后落代码，然后验证提交”
- 任务需要跨文档、代码、测试、SOP 或提交长链收口
- 编码任务中需要 Karpathy 风格的先想清楚、简单优先、外科式改动

## 执行步骤

1. **中心思想**

   ```text
   中心思想：本轮唯一目标是什么
   不做：本轮明确不碰什么
   成功信号：怎样算完成
   ```

2. **开题边界**

   ```text
   输入证据：已读到哪些事实
   输出物：本轮交付哪些文件/命令/结论
   验收方式：用什么测试、页面、日志或数据验收
   风险与回滚：什么情况要停或退回
   ```

3. **大纲**

   先列结构和依赖顺序，不急着写正文或代码。

4. **草稿**

   产出第一版可验证内容。文档看结构，代码看测试，UI 看页面证据。

5. **Early Stop Gate**

   每轮按五项各 0-2 分判断：

   - 命中问题
   - 结构清晰
   - 验证增强
   - 复杂度控制
   - 迁移能力

   判定规则：

   ```text
   8-10 分：停止，进入成稿
   6-7 分：只允许一轮小修
   0-5 分：回退上一层级，不继续润色
   ```

6. **成稿**

   只吸收验证结果，不再扩张范围。输出最终版本、验证证据和回退点。

## Karpathy 编码子闸

如果本轮要改代码，在草稿前必须回答：

```text
Think Before Coding：要改什么，为什么
Simplicity First：是否复用现有模式，是否拒绝无收益抽象
Surgical Changes：改动是否只覆盖根因范围
Goal-Driven Execution：验证命令是否直接对应成功标准
```

任一项答不出，先回到开题边界。

## 真相源

- 设计：`docs/platform/SIQQIS_BIOMIMETIC_ITERATIVE_THINKING_TOOL_DESIGN.md`
- SOP：`docs/sop/BIOMIMETIC_ITERATIVE_THINKING_SOP.md`
- 星图节点：`data/thinking_framework/nodes/biomimetic_iterative_thinking.yaml`
- 编码子闸：`data/thinking_framework/nodes/karpathy_coding_discipline.yaml`

## 约束

- 默认 2-3 轮。超过 3 轮必须有新的外部证据。
- 没有新证据时，继续润色默认是过拟合风险。
- 过拟合信号出现时，回退上一版，保留验证增强，丢弃解释膨胀。
- 简单任务不强行套流程，避免把工具变成仪式。

## 输出格式

```text
【中心思想】...
【开题边界】...
【大纲】...
【草稿】...
【Early Stop Gate】分数：... / 10；判断：停止/小修/回退；原因：...
【成稿】...
【证据】...
```
