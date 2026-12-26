"""king_console 共享常量与基础工具函数（供 server.py 及各 mixin 导入，避免循环依赖）。"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional

from utils.env_bootstrap import bootstrap as _bootstrap
from utils.storage_roots import get_data_root as _get_data_root, get_king_evolution_root as _get_king_evolution_root

_bootstrap(verbose=False)

logger = logging.getLogger("king_console")

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = Path(__file__).resolve().parent / "static"
DATA_DIR = _get_data_root()
# BUGFIX 2026-06-24: KING_DIR 改用 get_king_evolution_root() 与 daemon/__init__.py 对齐
# daemon writes heartbeat → _hot_data/data/king_evolution/heartbeat.json (via ensure_hot_dir)
# Previously king_console read → get_data_root()/king_evolution/heartbeat.json (STALE!)
# This caused king-daemon 8099 health check to always return ok=false.
KING_DIR = _get_king_evolution_root()
HEARTBEAT_FILE = KING_DIR / "heartbeat.json"
# ADR-0380 W2：曾在此定义 MAIN_HEARTBEAT_FILE = KING_DIR / "main_service_heartbeat.json"，
# 实测全仓没有任何写者（唯一实体是 2026-08-03 的 legacy 归档），常量予以退役。
# 主服务在母仓的真实形态由 config/deployed_services.json#main_service_8001 声明，
# 活性由 daemon/health.py:_check_test_server_health 的 HTTP ping 承担，不读一个没人写的文件。
CONFIG_FILE = KING_DIR / "config.json"
TASK_QUEUE_DIR = KING_DIR / "task_queue"
SYSTEM_STATE_FILE = DATA_DIR / "agent_inbox" / "system_state.json"
INBOX_DIR = BASE_DIR / "data" / "agent_inbox"
PENDING_INBOX_DIR = INBOX_DIR / "pending"
POLICY_FILE = BASE_DIR / "config" / "governance_policy.json"
OUTBOX_DIR = KING_DIR / "king_outbox"
PROMPTS_FILE = BASE_DIR / "config" / "king_daemon_prompts.json"
EXECUTION_STATE_FILE = DATA_DIR / "execution" / "current.json"

MIME_MAP = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
}


def _read_json(path: Path) -> Optional[Dict]:
    if not path.exists():
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _write_json(path: Path, data: Dict) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


def _json_response_data(data: Any, status: int = 200) -> tuple[int, Any]:
    """FastAPI 兼容：返回 (status_code, data)，由路由层构造 JSONResponse。"""
    return (status, data)


# 兼容旧导入：部分 mixin 仍 from server_shared import _json_response
_json_response = _json_response_data
