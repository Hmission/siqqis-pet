---
description: reader+writer schema 契约冒烟必带守则 · 每条 /api 端点字段必追溯到 writer 且 round-trip 有测试
globs: ["api/**/*.py", "scripts/agent/**/*.py", "tests/dashboard/**/*.py"]
alwaysApply: false
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->


<!-- D-FORMAT:v3 -->/n<!-- RULE_VERSION:1.0.0 -->

# reader+writer schema 契约冒烟守则

> 来自 TASK-EP R2.writer.v2 · W6（act-bc364de6 立）
> 触发工单：T-01 ECG `heartbeat_interval_seconds` 空 · T-04 `recent_bond_touch` 一端 str 一端 dict
> 参考复盘：`data/_governance/act-a5f62f10_postmortem.md §二.根因模式 · reader/writer schema 错位`

## 核心原则

**每条 `/api/*` 返回字段必须能追溯到具体 writer 脚本，**
**且字段名/类型/嵌套结构两边一致，round-trip 冒烟测试不可缺失。**

## 必带契约（三件套）

### 1. 字段可追溯

reader 代码注释必须写清字段来源：

```python
# 字段来源:
# - bond_touch_recency_sec ← scripts/agent/love_engine.py::tick()
#   写入 bond_state.recent_bond_touch = {"at": iso, "shift": ...}
# - accumulated_ticks ← 同上，bond_state.accumulated_tick_count
```

### 2. schema 版本声明

writer 落地 jsonl/json 时带 `schema` 字段：

```python
event = {
    "ts": ...,
    "kind": "agent_return",
    "schema": "v1.kernel_events.return_hook",  # writer 自报 schema 版本
    ...
}
```

reader 代码可以据此宽容解析旧版本或拒绝新版本。

### 3. round-trip 测试

凡新增 writer 或改动 reader 字段 → 必须在 `tests/dashboard/test_reader_writer_roundtrip.py` 加一条：

```python
def test_XXX_round_trip():
    # 1. 用 writer 落一条数据
    result = writer_fn(ctx)
    assert result["written"] is True

    # 2. 本地路径真存在
    local_path = REPO_ROOT / "data" / "path" / "to" / "file"
    assert local_path.exists(), "关键错位警报"

    # 3. reader 侧字段齐、类型对
    data = json.loads(local_path.read_text(encoding="utf-8-sig"))
    for field in (...期望字段...):
        assert field in data

    # 4. 断言 schema 版本
    assert data["schema"].startswith("v1.")
```

## 触发场景

- 加新 `/api/*` 端点
- 加新 writer（hook / script / daemon step）
- 改动现有 reader 的字段处理
- siqqis 面板新面板块
- governance 新探针指标

## 违规后果

- writer 写了 `recent_bond_touch: {...}` dict · reader 假设 str → 永远读到 None → data_source 永恒 empty
- writer 不带 schema 字段 → 后续升级无感 → 兼容代码越堆越厚

## 相关链接

- 范例: `tests/dashboard/test_reader_writer_roundtrip.py` 6 条 round-trip（W5 交付 act-91f6d06a）
- 姊妹规则: `data-root-consistency.md`（W1 交付 act-91f6d06a · W6 立）
