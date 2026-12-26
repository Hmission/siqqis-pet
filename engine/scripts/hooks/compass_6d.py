"""六维指南针发射器 (6D Compass Emitters).

2026-06-09: 实现 CL/LY/ST/SG 四种指南针的领域级发射能力。

SSOT: docs/platform/SIQQIS_6D_COMPASS_UNIVERSAL_UPGRADE_SSOT.md
Registry: docs/platform/COMPASS_REGISTRY.md
共享库: scripts/hooks/compass.py

每种发射器是一个轻量函数，接收领域数据，格式化后线程安全写入 stderr。
触发条件由各调用方自行决定（本模块不做阈值判断，只做格式化+输出）。

Usage:
    from scripts.hooks.compass_6d import emit_cluster, emit_layer, emit_state, emit_strategy

    # CL-NNN: 簇群指南针 (D2 簇)
    emit_cluster(cluster_id="Auth", member_count=5, cohesion=0.68, changed_files=["auth_service.py"])

    # LY-NNN: 层面指南针 (D3 面)
    emit_layer(scope="execution_engine", changed_layers=["engine", "pipeline"])

    # ST-NNN: 状态指南针 (D5 态)
    emit_state(governance_score=78, maturity=90.5, phase="development")

    # SG-NNN: 策略指南针 (D6 策)
    emit_strategy(recommendation="运行 precompress 后再提交", priority="high")
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Sequence

# 导入共享库
_hooks_path = str(Path(__file__).resolve().parent)
if _hooks_path not in sys.path:
    sys.path.insert(0, _hooks_path)

from compass import (  # noqa: E402
    COMPASS_PREFIX_MAP,
    format_compass_point,
    write_compass_safe,
)


# ── 编号计数器（进程级，用于自动分配编号） ──

_counters: dict[str, int] = {
    "cluster": 0,
    "layer": 0,
    "state": 0,
    "strategy": 0,
}


def _next_id(compass_type: str) -> str:
    """获取下一个指南针编号。"""
    prefix = COMPASS_PREFIX_MAP.get(compass_type, "CP")
    _counters[compass_type] = _counters.get(compass_type, 0) + 1
    return f"{prefix}-{_counters[compass_type]:03d}"


# ── CL-NNN: 簇群指南针 (D2 簇) ──


def emit_cluster(
    cluster_id: str,
    member_count: int = 0,
    cohesion: float = 0.0,
    changed_files: Sequence[str] = (),
    *,
    note_id: str | None = None,
    navigation: str | None = None,
) -> str:
    """发射簇群指南针 CL-NNN — 描述代码簇的内聚度与变更状态。

    Args:
        cluster_id: 簇群标识 (如 "Auth", "KG", "Pipeline")
        member_count: 簇内成员数
        cohesion: 内聚度 (0.0-1.0)
        changed_files: 本次变更涉及的文件列表
        note_id: 手动指定编号 (默认自动分配)
        navigation: 手动指定导航动作 (默认根据 cohesion 生成)

    Returns:
        格式化后的 CL-NNN 指南针字符串
    """
    if note_id is None:
        note_id = _next_id("cluster")

    location = f"簇={cluster_id} 成员={member_count} 内聚={cohesion:.2f}"
    if changed_files:
        location += f" 变更={len(changed_files)}文件"

    if navigation is None:
        if cohesion < 0.5:
            navigation = f"检查 {cluster_id} 簇内耦合，考虑拆分或重构"
        elif cohesion < 0.7:
            navigation = f"监控 {cluster_id} 内聚度趋势"
        else:
            navigation = f"{cluster_id} 簇健康，无需干预"

    deep_dive = [
        f"cluster_id={cluster_id} cohesion={cohesion:.2f}",
    ]
    if changed_files:
        deep_dive.append(f"changed={','.join(list(changed_files)[:3])}")
    deep_dive.append("docs/platform/COMPASS_REGISTRY.md")

    note = format_compass_point(
        note_id=note_id,
        compass_type="cluster",
        location=location,
        navigation=navigation,
        deep_dive=deep_dive,
    )
    write_compass_safe(note)
    return note


# ── LY-NNN: 层面指南针 (D3 面) ──


def emit_layer(
    scope: str,
    changed_layers: Sequence[str] = (),
    *,
    note_id: str | None = None,
    navigation: str | None = None,
) -> str:
    """发射层面指南针 LY-NNN — 描述系统层面的变更范围与影响面。

    Args:
        scope: 系统作用域 (如 "execution_engine", "kg", "frontend")
        changed_layers: 受影响的层面列表 (如 ["engine", "pipeline", "api"])
        note_id: 手动指定编号 (默认自动分配)
        navigation: 手动指定导航动作

    Returns:
        格式化后的 LY-NNN 指南针字符串
    """
    if note_id is None:
        note_id = _next_id("layer")

    location = f"scope={scope} 影响面={len(changed_layers)}层"
    if changed_layers:
        location += f" [{','.join(list(changed_layers)[:3])}]"

    if navigation is None:
        if len(changed_layers) >= 3:
            navigation = "跨多层变更，建议逐层验证回归"
        elif len(changed_layers) >= 2:
            navigation = "双层变更，检查接口兼容性"
        else:
            navigation = "单层变更，局部验证即可"

    deep_dive = [
        f"scope={scope} layers={len(changed_layers)}",
    ]
    if changed_layers:
        deep_dive.append(f"changed_layers={','.join(changed_layers)}")
    deep_dive.append("docs/platform/SIQQIS_6D_COMPASS_UNIVERSAL_UPGRADE_SSOT.md")

    note = format_compass_point(
        note_id=note_id,
        compass_type="layer",
        location=location,
        navigation=navigation,
        deep_dive=deep_dive,
    )
    write_compass_safe(note)
    return note


# ── ST-NNN: 状态指南针 (D5 态) ──


def emit_state(
    governance_score: float = 0.0,
    maturity: float = 0.0,
    phase: str = "unknown",
    *,
    extras: dict | None = None,
    note_id: str | None = None,
    navigation: str | None = None,
) -> str:
    """发射状态指南针 ST-NNN — 描述系统当前运行状态快照。

    Args:
        governance_score: 治理分 (0-100)
        maturity: 711 成熟度百分比 (0-100)
        phase: 系统阶段 (development/testing/production/maintenance)
        extras: 额外状态指标 (如 {"inbox_pending": 12, "kg_nodes": 57000})
        note_id: 手动指定编号
        navigation: 手动指定导航动作

    Returns:
        格式化后的 ST-NNN 指南针字符串
    """
    if note_id is None:
        note_id = _next_id("state")

    location = f"治理={governance_score:.0f} 成熟度={maturity:.1f}% 阶段={phase}"

    if navigation is None:
        if governance_score < 60:
            navigation = "治理分偏低，运行 governance_health_check"
        elif governance_score < 75:
            navigation = "治理分中等，关注告警项"
        else:
            navigation = "治理分健康，继续推进"

    deep_dive = [
        f"score={governance_score:.0f} maturity={maturity:.1f}% phase={phase}",
    ]
    if extras:
        for k, v in list(extras.items())[:3]:
            deep_dive.append(f"{k}={v}")
    deep_dive.append("docs/platform/SIQQIS_711_SELF_DESCRIPTION_PROTOCOL_SSOT.md")

    note = format_compass_point(
        note_id=note_id,
        compass_type="state",
        location=location,
        navigation=navigation,
        deep_dive=deep_dive,
    )
    write_compass_safe(note)
    return note


# ── SG-NNN: 策略指南针 (D6 策) ──


def emit_strategy(
    recommendation: str,
    priority: str = "medium",
    *,
    context: str | None = None,
    note_id: str | None = None,
    navigation: str | None = None,
) -> str:
    """发射策略指南针 SG-NNN — 推荐下一步可执行动作。

    Args:
        recommendation: 策略推荐描述
        priority: 优先级 (high/medium/low)
        context: 触发上下文描述
        note_id: 手动指定编号
        navigation: 手动指定导航动作 (默认使用 recommendation)

    Returns:
        格式化后的 SG-NNN 指南针字符串
    """
    if note_id is None:
        note_id = _next_id("strategy")

    location = f"策略推荐 · 优先级={priority}"
    if context:
        location += f" · {context[:20]}"

    if navigation is None:
        navigation = recommendation[:36]  # 导航字段截断到可读长度

    deep_dive = [
        f"priority={priority} recommendation={recommendation[:30]}",
    ]
    if context:
        deep_dive.append(f"context={context[:40]}")
    deep_dive.append("docs/platform/SIQQIS_6D_GOVERNANCE_COST_AND_EXECUTION_PROTOCOL.md")

    note = format_compass_point(
        note_id=note_id,
        compass_type="strategy",
        location=location,
        navigation=navigation,
        deep_dive=deep_dive,
    )
    write_compass_safe(note)
    return note


# ── 模块自测 ──

if __name__ == "__main__":
    print("=== 六维指南针发射器自测 ===\n")

    print("--- CL-001 簇群指南针 ---")
    emit_cluster("Auth", member_count=5, cohesion=0.68, changed_files=["auth_service.py", "auth_middleware.py"])

    print("\n--- CL-002 低内聚告警 ---")
    emit_cluster("KG", member_count=12, cohesion=0.35)

    print("\n--- LY-001 层面指南针 ---")
    emit_layer("execution_engine", changed_layers=["engine", "pipeline", "api"])

    print("\n--- LY-002 单层变更 ---")
    emit_layer("frontend", changed_layers=["ui"])

    print("\n--- ST-001 状态指南针 ---")
    emit_state(governance_score=78, maturity=90.5, phase="development", extras={"inbox": 12, "kg_nodes": 57000})

    print("\n--- ST-002 低治理分告警 ---")
    emit_state(governance_score=52, maturity=72.0, phase="testing")

    print("\n--- SG-001 策略指南针 ---")
    emit_strategy("运行 precompress 后再提交", priority="high", context="JS/CSS 修改后未压缩")

    print("\n--- SG-002 低优先级策略 ---")
    emit_strategy("建议更新 KG 索引", priority="low", context="KG 查询延迟上升")

    print("\n自测完成!")
