"""memory_graph / transcripts_index 路径与 DATA_DIR 解析（供 distiller / archive / query 共用）。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from utils.env_bootstrap import bootstrap; bootstrap(verbose=False)  # C11-fix

try:
    from utils.storage_roots import get_data_root

    DATA_DIR = Path(get_data_root())
except Exception:
    DATA_DIR = ROOT / "data"

TRANSCRIPTS_INDEX_DIR = DATA_DIR / "transcripts_index"
ARCHIVE_INDEX_PATH = TRANSCRIPTS_INDEX_DIR / "archive.jsonl"
HEALTH_PATH = TRANSCRIPTS_INDEX_DIR / "health.json"

MEMORY_GRAPH_DIR = DATA_DIR / "memory_graph"
NODES_PATH = MEMORY_GRAPH_DIR / "nodes.jsonl"
EDGES_PATH = MEMORY_GRAPH_DIR / "edges.jsonl"
INDEX_DIR = MEMORY_GRAPH_DIR / "index"


def default_transcripts_root() -> Path:
    """经验台账根目录（单一权威 · 2026-09-09 G-07 接回脐带）。

    解析优先级：
      1) 显式环境变量 AGENT_TRANSCRIPTS_ROOT / CURSOR_AGENT_TRANSCRIPTS_ROOT / SIQQIS_AGENT_TRANSCRIPTS
      2) 仓根 `agent-transcripts/`（qoder_ledger_bridge.py 物化面 · 有内容才认，防空目录遮蔽）
    两者皆无 → 返回仓根路径（消费方按“不存在”自行降级）。

    2026-09-09 拆兜底：删掉旧第三档“旧 Cursor 宿主回退”。那条路径本机永不存在
    （宿主已退役 = 死回退），留着只多一次 stat 和一层路径歧义，且正是本坑族
    “断线症状与无数据同形”的制造者——失效路径应当报错，不该默默探回去。
    """
    import os

    env = (
        os.environ.get("AGENT_TRANSCRIPTS_ROOT")
        or os.environ.get("CURSOR_AGENT_TRANSCRIPTS_ROOT")
        or os.environ.get("SIQQIS_AGENT_TRANSCRIPTS")
    )
    if env:
        return Path(env)
    repo = ROOT / "agent-transcripts"
    if repo.is_dir() and any(repo.iterdir()):
        return repo
    return repo


def default_cold_archive_root() -> Path:
    import os

    return Path(os.environ.get("SIQQIS_TRANSCRIPTS_ARCHIVE_ROOT", "<归档>/transcripts"))


def ensure_dirs() -> None:
    TRANSCRIPTS_INDEX_DIR.mkdir(parents=True, exist_ok=True)
    MEMORY_GRAPH_DIR.mkdir(parents=True, exist_ok=True)
    (INDEX_DIR / "by-file").mkdir(parents=True, exist_ok=True)
    (INDEX_DIR / "by-module").mkdir(parents=True, exist_ok=True)
    (INDEX_DIR / "by-date").mkdir(parents=True, exist_ok=True)
    (INDEX_DIR / "by-concept").mkdir(parents=True, exist_ok=True)
    (INDEX_DIR / "by-bug").mkdir(parents=True, exist_ok=True)
