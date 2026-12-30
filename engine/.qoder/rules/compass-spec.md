---
trigger: model_decision
description: "指南针系统规范 — 所有错误输出必须遵循指南针格式（定位/导航/深入三字段）"
---

<!-- RULE_VERSION:1.0.0 -->

# 指南针系统规范 (Compass System Specification)

> 本规则由 SIQQIS 治理系统自动注入。alwaysApply=true。
> SSOT: `docs/platform/COMPASS_SYSTEM_SSOT.md`
> Registry: `docs/platform/COMPASS_REGISTRY.md`

## §1 核心原则

当 AI 执行工具失败或遇到错误时，错误信息本身就是修复路引——告诉 AI「我在哪、往哪走、怎么深入」。

**三个字段，三个问题，5 秒内回答**：
1. **定位** — 我在哪（当前状态一句话）
2. **导航** — 往哪走（第一步可执行动作）
3. **深入** — 怎么查（文档/代码/图谱指针）

## §2 指南针格式

```
┌─ 指南针 #CP-NNN ──────────────────────┐
│ 定位：{当前状态一句话}                    │
│ 导航：{可执行动作}                       │
│ 深入：{文档/代码/图谱指针}               │
└──────────────────────────────────────┘
```

### 格式铁律

1. **定位**: 用「当前态」描述，不用「你应该」
   - 好: `CDP 端口 9230 无进程监听`
   - 坏: `你需要先启动 Chrome`

2. **导航**: 祈使句开头，可直接复制执行
   - 好: `执行 python scripts/browser/browser_session_orchestrator.py begin`
   - 坏: `Chrome 需要先启动才能连接`

3. **深入**: 用 `→` 指向，至少一个
   - 文档: `docs/xxx.md`
   - 代码: `file.py:L42`
   - 图谱: `CP-NNN` 节点

## §3 纵深三层落地

| 层级 | 位置 | 时机 | 改造方式 |
|------|------|------|----------|
| L1 工具层 | MCP 工具描述 | 工具被调用时 | 追加「失败时」段落 |
| L2 钩子层 | `.qoder/hooks/*.py` | 钩子拦截时 | stderr 输出标准化指南针 |
| L3 文档层 | `COMPASS_REGISTRY.md` | 全局审计 | 编号索引 + 状态追踪 |

### §3.1 遇错先查指南针，无则登记（用户 2026-12-09 令）

报错（含判断错、口径错，不只运行时异常）时按这个次序走，不许跳过：

1. **先查**：`docs/platform/COMPASS_REGISTRY.md` 有没有覆盖这类错误的 `CP-NNN`／`ST-NNN`／`SG-NNN`。
2. **有** → 按它的「导航」执行，不要自己另发明路径。
3. **没有** → **当场登记**（缺号即缺能力，不许只在脑子里记着）：
   - 在 `COMPASS_REGISTRY.md` 追一行（编号取未用最小号，退役不回收号）；
   - 能立刻落地的（代码/钩子载荷里有出错点）就同轮补上，状态写 `✅ 已落地`；
   - 只能先立规矩的，状态写 `📝 待落地` 并写清触发源。
4. **登记口径**：`定位` 写当前态（不是"你应该"），`导航` 写可直接执行的下一步，`深入` 只给指针。

反面案例（2026-12-09，本仓真实发生）：把「今日累计失败率 32.9%」当成当前状态汇报，
而故障 16:33 就已恢复。这类"历史当现状"的口径错误此前**没有对应指南针** →
已补 `CP-032`（近端窗口 + `unknown≠健康`），并把"窗口内无样本不得报 0%"写进载荷契约。

## §4 共享库使用

所有钩子必须使用 `scripts/hooks/compass.py` 共享库格式化指南针：

```python
from scripts.hooks.compass import format_compass_point

note = format_compass_point(
    note_id="CP-002",
    location="会话锚点过期 (>30min)，gate 失效",
    navigation="python scripts/agent/agent_router.py gate",
    deep_dive=["AGENTS.md §3.1", ".qoder/hooks/gate-guard.py:L148"],
)
sys.stderr.write(note)
```

**禁止**在钩子中内联指南针格式字符串。

## §5 编号规则

- 编号前缀: `CP-` (Compass Point)
- 编号格式: `CP-NNN` (三位数字，从 001 开始)
- 新指南针必须注册到 `COMPASS_REGISTRY.md`
- 退役指南针标记为 `🗑 已退役`，不回收编号

## §6 质量检查

每个指南针必须通过：

1. **五秒测试**: AI 读到后 5 秒内知道问题、动作、文档
2. **可执行测试**: 导航字段可直接复制执行
3. **关联测试**: 深入字段至少有一个有效指针

## §7 与知识图谱串联

每个指南针锚点对应 KG 中的一个节点：

```bash
# 查询指南针节点
python scripts/search/knowledge_graph_query.py --node CP-001
```

## §8 元指南针

当设计/修改指南针机制时遇到困惑：

```
┌─ 指南针 #CP-000 ──────────────────────┐
│ 定位：设计/修改指南针机制时遇到困惑       │
│ 导航：① 读本规则 ② 读 SSOT §1          │
│       ③ 参考 SSOT §1.3 示例            │
│ 深入：→ docs/platform/COMPASS_SYSTEM_   │
│       SSOT.md                          │
└──────────────────────────────────────┘
```
