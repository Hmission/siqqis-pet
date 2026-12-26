"""
守护进程本地 quiet hours（CCA-6，可选）。

读取 `config/daemon_quiet_hours.json`（若不存在则等价于未启用）。
用于在指定本地小时段内跳过批量 patrol / LLM 定时报告 / CI / 部分效率与 SIQQIS_CORE 周期任务，
保留心跳、任务队列消费与轻量治理轮询；详见 docs/platform/DAEMON_PATROL_QUIET_HOURS_AND_RESULT_ROUTING.md。

修改约束:
  仅做时间与配置判断，不引入新收件箱 schema；默认配置文件不存在=全量行为与历史一致。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from . import BASE_DIR

logger = logging.getLogger(__name__)
_CONFIG_PATH = BASE_DIR / "config" / "daemon_quiet_hours.json"


def load_quiet_hours_config() -> dict[str, Any] | None:
    if not _CONFIG_PATH.is_file():
        return None
    try:
        raw = json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            logger.warning("quiet_hours: config must be object, got %s", type(raw))
            return None
        return raw
    except Exception as e:
        logger.warning("quiet_hours: failed to load %s: %s", _CONFIG_PATH, e)
        return None


def is_quiet_hours_active(cfg: dict[str, Any] | None) -> bool:
    if not cfg or not cfg.get("enabled"):
        return False
    hours = cfg.get("local_hours")
    if not isinstance(hours, list) or not hours:
        return False
    try:
        hour_set = {int(h) for h in hours}
    except (TypeError, ValueError):
        logger.warning("quiet_hours: local_hours must be list of int")
        return False
    return datetime.now().hour in hour_set
