# -*- D-SELF-DESC -*-
# module: scripts.nightwatch.triggers.governance_score
# purpose: T2 触发源 · governance_score 骤降预警
# modify_preconditions:
#   - 读 docs/platform/SIQQIS_NIGHTWATCH_WAVE_B_DESIGN.md §5 T2 契约
#   - 读 scripts/agent/agent_inbox_utils.py 的 read_system_state_newest（读侧 SSOT 复用）
# constraints:
#   - **只读** · 不改写 system_state
#   - 阈值可调 · 默认 70（官方策略 70 为 warn · 60 为 alarm · 以 warn 作为唤醒触发点较保守）
#   - 本原子 2 只返回触发结构 · 不负责注入（注入在原子 3）
"""T2 · governance_score 骤降触发源。

逻辑:
    读 system_state.json（走读侧 SSOT · 本地/NAS 择新）
    若 governance_score < threshold → 触发
    否则 → None

契约（`check()` 返回 dict 必含）:
    trigger_id       : "T2_governance_score"
    prompt_template  : "NW-GOV-SCORE" (设计文档 §6.5 白名单)
    current_value    : int  · 当前分值
    threshold        : int  · 触发阈值
    updated_at       : str  · state 上次更新时间
    severity         : "warn" | "alarm"  · 简单两级
    source_path      : str  · 实际读取的 state 文件路径（本地 vs NAS 择新）
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

DEFAULT_THRESHOLD = 70
ALARM_THRESHOLD = 60


def check(threshold: int = DEFAULT_THRESHOLD, alarm_threshold: int = ALARM_THRESHOLD) -> Optional[Dict[str, Any]]:
    """检查 governance_score · 触发返回 dict · 否则 None。

    错误处理原则（修补姿态）:
        读不到 state / 字段缺失 / 非整数 → 返回 None（**不误触发**）
        不 raise · 让 watchman.tick 保持 idle 而非 error
        真实异常交给 watchman 的外层 try 捕获
    """
    # 避免守夜人对 agent_inbox_utils 的隐式启动依赖（那模块有 BASE_DIR 等常量）
    from scripts.agent.agent_inbox_utils import (
        read_system_state_newest,
        resolve_newest_system_state_path,
    )

    state = read_system_state_newest()
    if not state:
        return None

    raw_score = state.get("governance_score")
    if raw_score is None:
        return None
    try:
        score = int(raw_score)
    except (TypeError, ValueError):
        return None

    if score >= threshold:
        return None

    severity = "alarm" if score < alarm_threshold else "warn"

    try:
        source_path = str(resolve_newest_system_state_path())
    except Exception:
        source_path = "<unresolved>"

    return {
        "trigger_id": "T2_governance_score",
        "prompt_template": "NW-GOV-SCORE",
        "current_value": score,
        "threshold": threshold,
        "alarm_threshold": alarm_threshold,
        "severity": severity,
        "updated_at": state.get("updated_at"),
        "source_path": source_path,
        "params": {
            "score": score,
            "severity": severity,
            "updated_at": state.get("updated_at"),
        },
    }
