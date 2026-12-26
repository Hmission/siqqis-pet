"""daemon 子包：大王守护进程模块集合。

共享常量、路径、日志配置在此定义，各子模块通过 `from . import ...` 引用。
"""
from __future__ import annotations

import io as _io
import logging
import sys
from pathlib import Path
from typing import Any, Dict

# ── 路径定义（不依赖主服务模块） ──
# EXP-NAS-001：业务数据根必须走 get_data_root()（可能指向 NAS），而非 BASE_DIR/"data"

# ADR-0057 → ADR-0086：NSSM 以 SYSTEM 账户运行，无法访问 Z: 等网络映射盘。
# 2026-05-17 修正：不再依赖 Z: 映射盘（已全线切 UNC），也不把 "盘符不可达" 作为 fallback 条件。
# 改为：如果 SIQQIS_STORAGE_ROOT 是 UNC 路径，直接保留（env_bootstrap 会 net use 挂载）。
# 只有真正路径不可达时才 fallback 到本地，避免 daemon 静默分裂数据。
import os as _os
_daemon_repo_root = str(Path(__file__).resolve().parent.parent)

def _storage_root_accessible(root_str: str) -> bool:
    """检查路径的根盘符是否可以访问（SYSTEM 账户下映射盘不可见）。

    2026-05-17 更新（ADR-0086）：
      不再仅检查盘符（Z: 为 SYSTEM 不可见但 UNC 可达）。
      对 UNC 路径直接返回 True（bootstrap 会处理挂载）；
      对盘符路径才查物理可达性。
    """
    try:
        p = Path(root_str)
        # UNC 路径：交给 env_bootstrap 的 net use 逻辑，不在这里预判
        if str(root_str).startswith("\\\\") or str(root_str).startswith("//"):
            return True
        drive = p.drive  # e.g. "Z:" or "D:"
        if drive:
            return Path(drive + "\\").exists()
        return True  # relative path — allow
    except Exception:
        return False

_current_storage = _os.environ.get("SIQQIS_STORAGE_ROOT", "")
if not _current_storage or not _storage_root_accessible(_current_storage):
    _os.environ["SIQQIS_STORAGE_ROOT"] = _daemon_repo_root

from utils.env_bootstrap import bootstrap as _bootstrap
_bootstrap(verbose=False)
from utils.storage_roots import get_data_root as _get_data_dir_root
from utils.storage_roots import get_king_evolution_root as _get_data_root

# ADR-0233: daemon 数据从 NAS 迁本地热路径，消除 NAS I/O 阻塞
BASE_DIR = Path(__file__).resolve().parent.parent
# ADR-0380 W1：本包曾有 `DATA_ROOT = get_king_evolution_root()`，名字读起来像「仓库数据根」，
# 于是 32 处下游拿它去拼 agent_inbox／governance／doc_index 等**实住在 data/ 根**的路径，
# 静默落到 _hot_data/data/king_evolution/…（exists=False）。名字本身就是病灶，故予以退役：
#   KING_DIR —— king_evolution 域（heartbeat／task_queue／outbox／routing_log）
#   DATA_DIR —— 仓库数据根 data/（agent_inbox／governance 报表／各类索引）
# 选 get_data_root() 而非 get_local_data_root() 作 DATA_DIR：这些产物的**写者**
# （如 scripts/governance/cip_lock_health_monitor.py:48）就是用 get_data_root()（NAS 不可达
# 时自行回退 BASE_DIR/data），读者必须与写者同一出口。get_local_data_root() 是专为
# siqqis 面板「强制读本地」设立的（见其 docstring），语义不同，不可拿来对齐。
# 任何「X / "agent_inbox"」形态的拼接都必须走 agent_inbox_utils 的既有出口，不得自拼。
KING_DIR = _get_data_root()
DATA_DIR = _get_data_dir_root()
HEARTBEAT_FILE = KING_DIR / "heartbeat.json"
CONFIG_FILE = KING_DIR / "config.json"
TASK_QUEUE_DIR = KING_DIR / "task_queue"
PROCESSED_DIR = TASK_QUEUE_DIR / "processed"
FAILED_DIR = TASK_QUEUE_DIR / "failed"
PATCHES_DIR = KING_DIR / "patches"
ROLLBACK_DIR = KING_DIR / "rollback_snapshots"
OUTBOX_PENDING_DIR = KING_DIR / "outbox_pending"
OUTBOX_NOTIFIED_MARKER = OUTBOX_PENDING_DIR / ".notified_patches"
OUTBOX_FILE = KING_DIR / "outbox_to_user.json"
OUTBOX_BUFFER_FILE = KING_DIR / "outbox_buffer.json"
OUTBOX_DIGEST_STATE_FILE = KING_DIR / "outbox_digest_state.json"
SUGGESTIONS_DIR = KING_DIR / "suggestions"
PERMISSIONS_FILE = BASE_DIR / "config" / "king_permissions.json"
PROMPTS_FILE = BASE_DIR / "config" / "king_daemon_prompts.json"
LOG_FILE = KING_DIR / "daemon.log"
RETROSPECTIVE_STATE_FILE = KING_DIR / "retrospective_state.json"
ROUTING_LOG_FILE = KING_DIR / "agent_routing_log.jsonl"
GOVERNANCE_POLICY_FILE = BASE_DIR / "config" / "governance_policy.json"

# ── 日志配置（独立日志，不依赖主服务） ──
# ADR-0233: 热路径本地化，ensure_hot_dir 内部已 mkdir，无 NAS 降级风险
KING_DIR.mkdir(parents=True, exist_ok=True)
if hasattr(sys.stdout, "buffer"):
    _stdout_utf8 = _io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
else:
    _stdout_utf8 = sys.stdout

# 守护进程访问 localhost 时绕过系统代理（防止 socks4/socks5 误路由）
import urllib.request as _urllib_req
_no_proxy_handler = _urllib_req.ProxyHandler({})
_urllib_opener = _urllib_req.build_opener(_no_proxy_handler)
_urllib_req.install_opener(_urllib_opener)

from utils.logging_disk import create_rotating_file_handler  # noqa: E402

_king_log_fmt = logging.Formatter("%(asctime)s [KING] %(levelname)s %(message)s")
_file_handler = create_rotating_file_handler(
    LOG_FILE, formatter=_king_log_fmt, project_root=BASE_DIR
)
_file_handler.setLevel(logging.INFO)
_stream_handler = logging.StreamHandler(_stdout_utf8)
_stream_handler.setFormatter(_king_log_fmt)
_stream_handler.setLevel(logging.INFO)
logging.basicConfig(level=logging.INFO, handlers=[_file_handler, _stream_handler])
logger = logging.getLogger("king_daemon")

# ── 默认配置 ──
DEFAULT_CONFIG: Dict[str, Any] = {
    "llm_api_key": "",
    "llm_model": "gemini-2.5-flash",
    "llm_endpoint": "https://generativelanguage.googleapis.com/v1beta",
    "api_config_id": "sub_brain",
    "evolution_interval_minutes": 30,
    "auto_apply_level": "L1",
    "console_port": 8099,
}

# ── 进程隔离禁止导入列表 ──
_FORBIDDEN_IMPORTS = ["api", "human_review", "pipeline", "events"]

# ── 可变共享状态（跨模块通过引用访问） ──
_state: Dict[str, Any] = {"start_time": 0.0}

# ── 聚合导出：外部消费者使用的符号 ──
from .config import load_king_config  # noqa: E402
from .llm import (  # noqa: E402
    TASK_MODEL_ROUTING,
    _call_llm,
    _has_llm_available,
    _resolve_api_gateway_config,
)
