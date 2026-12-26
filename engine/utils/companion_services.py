"""
Companion 服务统一总闸。

一条 ENV 管住 4 个 companion 是否启动，避免 dev/staging 双端各起一份造成共享库冲突。

契约（见 .cursor/rules/port-keepalive-sop.mdc §P2_COMPANION_TOGGLE）:
- SIQQIS_COMPANION_SERVICES=off|disabled|0|false → 所有 companion 禁用（staging/8001 推荐）
- 未设 或 =on|enabled|1|true → 交给各管理器自己的 mode env 判定（dev/8000 默认）
- 细粒度单独关闭仍可用:
    SIQQIS_VIDEO_TASK_RUNTIME_MODE=inprocess
    SIQQIS_BACKGROUND_SCHEDULER_MODE=inprocess
    SIQQIS_HEALTH_MONITOR_MODE=inprocess
    SIQQIS_STARTUP_RECOVERY_MODE=inprocess

调用点:
- services/video_task_worker_manager.py::companion_mode_enabled
- services/background_scheduler_manager.py::companion_mode_enabled
- services/health_monitor_manager.py::companion_mode_enabled
- services/startup_recovery_manager.py::companion_mode_enabled
"""

from __future__ import annotations

import os
from typing import Iterable

_DISABLED_VALUES: frozenset[str] = frozenset({"off", "0", "false", "no", "disabled", "disable"})
_ENABLED_VALUES: frozenset[str] = frozenset({"on", "1", "true", "yes", "enabled", "enable"})


def companion_services_globally_enabled() -> bool:
    """
    全局总闸。未显式关 → True（交给单服务自己的 mode 判断）。

    返回 False 的场景:
    - SIQQIS_COMPANION_SERVICES ∈ {off, 0, false, no, disabled}
    - PYTEST_CURRENT_TEST 在跑（pytest 时禁 companion，保持测试可预测）
    """
    if os.getenv("PYTEST_CURRENT_TEST"):
        return False
    raw = str(os.getenv("SIQQIS_COMPANION_SERVICES", "")).strip().lower()
    if raw in _DISABLED_VALUES:
        return False
    return True


def companion_services_explicitly_enabled() -> bool:
    """显式启用（用于回显状态）。"""
    raw = str(os.getenv("SIQQIS_COMPANION_SERVICES", "")).strip().lower()
    return raw in _ENABLED_VALUES


def companion_services_summary() -> dict:
    """给诊断脚本用的状态摘要。"""
    raw = str(os.getenv("SIQQIS_COMPANION_SERVICES", "")).strip()
    return {
        "env_raw": raw,
        "globally_enabled": companion_services_globally_enabled(),
        "explicitly_enabled": companion_services_explicitly_enabled(),
        "per_service_modes": {
            "video_task_worker": os.getenv("SIQQIS_VIDEO_TASK_RUNTIME_MODE", "companion"),
            "background_scheduler": os.getenv("SIQQIS_BACKGROUND_SCHEDULER_MODE", "companion"),
            "health_monitor": os.getenv("SIQQIS_HEALTH_MONITOR_MODE", "companion"),
            "startup_recovery": os.getenv("SIQQIS_STARTUP_RECOVERY_MODE", "companion"),
        },
        "runtime_profile": os.getenv("SIQQIS_RUNTIME_PROFILE", ""),
        "port": os.getenv("PORT", ""),
    }


def disabled_reason() -> str | None:
    """返回禁用原因；若未禁则返回 None。"""
    if os.getenv("PYTEST_CURRENT_TEST"):
        return "pytest_in_progress"
    raw = str(os.getenv("SIQQIS_COMPANION_SERVICES", "")).strip().lower()
    if raw in _DISABLED_VALUES:
        return f"SIQQIS_COMPANION_SERVICES={raw}"
    return None


__all__: Iterable[str] = (
    "companion_services_globally_enabled",
    "companion_services_explicitly_enabled",
    "companion_services_summary",
    "disabled_reason",
)
