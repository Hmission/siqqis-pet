"""PATROL 巡逻 + 周期检查模块。

修改前置条件:
- 核对 `data/model_usage_unified.jsonl` 的写入字段和巡检统计字段是否一致；PATROL-14 汇总 token 用 `usage_log_entry_token_total`。
修改约束:
- 巡检读取兼容只能用于历史数据迁移窗口，源头契约仍以统一写入为准。

ADR-0230 Phase 1: 37 个巡逻函数已提取至 `patrol_impl/_checks.py`。
本文件仅保留模块级导入和环境初始化，通过 `from .patrol_impl import *` 保持向后兼容。
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

from . import BASE_DIR, _state, logger

# 防止同一进程内并发调用 _patrol_git_governance（daemon 多 cycle 堆叠时的第二道保险）
_GIT_GOV_LOCK = threading.Lock()

if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from utils.env_bootstrap import bootstrap; bootstrap(verbose=False)  # C11-fix

from services.model_usage_context import usage_log_entry_token_total  # noqa: F401 — 向后兼容 re-export

# --- ADR-0230 Phase 1: 巡逻函数 → patrol_impl/_checks.py ---
from .patrol_impl import *  # noqa: F403 — 有意识 re-export 所有巡逻函数
