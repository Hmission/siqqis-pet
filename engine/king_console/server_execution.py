"""执行面板与思考循环 API 处理方法 (ExecutionMixin)。"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, List

# POST /api/execution/dispatch 允许字段（防任意键注入 dispatch）
_EXECUTION_DISPATCH_KEYS = frozenset({
    "action", "prompt", "scope", "model", "agent_id", "agent_name", "task_id",
    "filepath", "line", "total_steps", "risk_level", "confirm_task_id",
    "execution_host", "headless_options", "headless_fallback_ide", "conversation_id",
})
_EXECUTION_HOSTS = frozenset({"ide", "headless", "cursor-sdk-local"})

from king_console.server_shared import (
    _json_response, _json_response_data, _read_json,
    BASE_DIR, DATA_DIR, EXECUTION_STATE_FILE,
    logger,
)
from king_console.execution_projection import (
    build_context_packet,
    build_entry_contract,
    build_execution_timeline,
)
from king_console.tools.agent_skill import AGENT_REGISTRY
from scripts.agent.agent_router_command_helpers import (
    normalize_handoff_min_pack_bridge_fields,
    normalize_progress_card_bridge_fields,
)



# --- ADR-0230 Phase 1: 实现体 → server_execution_impl/_body.py ---
import sys, os
_PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJ not in sys.path:
    sys.path.insert(0, _PROJ)

from .server_execution_impl import *  # noqa: F403 — re-export 保持向后兼容
