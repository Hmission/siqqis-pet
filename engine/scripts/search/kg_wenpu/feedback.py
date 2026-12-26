"""
feedback.py — 使用反馈 + Query Miss 追踪

每次查询自动记录一行 JSONL，用于:
  - 驱动进化飞轮（高频 miss → 图谱补全）
  - 工具进化（高频成功 → promoted, 低频失败 → deprecated）
  - 可观测性（miss rate, 平均耗时, 热门查询）

零阻塞：所有操作 try/except 包裹，不影响查询性能。
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
from utils.storage_roots import get_log_root
_LOG_DIR = get_log_root()
_FEEDBACK_FILE = _LOG_DIR / "wenpu_feedback.jsonl"
_STATS_FILE = _PROJECT_ROOT / "data" / "knowledge_graph" / "wenpu_stats.json"

_lock = threading.Lock()
_DWS_SESSION_ENV = "DWS_SESSION"


def _sha8(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()[:8]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def record_query(
    method: str,
    query: str,
    status: str,
    *,
    intent: str = "",
    elapsed_s: float = 0.0,
    fallback: str = "",
) -> None:
    """Record a single query event (non-blocking).

    Args:
        method: Query method name (ask/find/impact/blast/...)
        query: Query text
        status: "hit" or "miss"
        intent: Classified intent (for ask method)
        elapsed_s: Query execution time
        fallback: What fallback was used if miss
    """
    try:
        record = {
            "ts": _now(),
            "method": method,
            "query": query,
            "query_hash": _sha8(query),
            "status": status,
            "intent": intent,
            "elapsed_s": round(elapsed_s, 3),
            "fallback": fallback,
            "session_id": os.environ.get(_DWS_SESSION_ENV, ""),
        }

        _LOG_DIR.mkdir(parents=True, exist_ok=True)
        with _lock:
            with open(_FEEDBACK_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

        # Update aggregate stats
        _update_stats(method, status, elapsed_s)

    except Exception:
        pass  # Zero-blocking: never crash the query path


def _update_stats(method: str, status: str, elapsed_s: float) -> None:
    """Update aggregate stats file."""
    try:
        stats: dict = {}
        if _STATS_FILE.exists():
            with open(_STATS_FILE, "r", encoding="utf-8") as f:
                stats = json.load(f)

        stats.setdefault("total_queries", 0)
        stats.setdefault("total_hits", 0)
        stats.setdefault("total_misses", 0)
        stats.setdefault("methods", {})
        stats.setdefault("updated", "")

        stats["total_queries"] += 1
        if status == "hit":
            stats["total_hits"] += 1
        else:
            stats["total_misses"] += 1

        m = stats["methods"].setdefault(method, {"calls": 0, "hits": 0, "misses": 0, "total_elapsed_s": 0.0})
        m["calls"] += 1
        if status == "hit":
            m["hits"] += 1
        else:
            m["misses"] += 1
        m["total_elapsed_s"] += elapsed_s

        stats["miss_rate"] = round(
            stats["total_misses"] / max(stats["total_queries"], 1), 4
        )
        stats["updated"] = _now()

        _STATS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(_STATS_FILE, "w", encoding="utf-8") as f:
            json.dump(stats, f, ensure_ascii=False, indent=2)

    except Exception:
        pass


def get_stats() -> Dict[str, Any]:
    """Get aggregate usage statistics."""
    try:
        if _STATS_FILE.exists():
            with open(_STATS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return {"total_queries": 0, "total_hits": 0, "total_misses": 0, "miss_rate": 0.0}


def get_recent_misses(limit: int = 20) -> list:
    """Get recent miss events for analysis."""
    try:
        if not _FEEDBACK_FILE.exists():
            return []
        lines = _FEEDBACK_FILE.read_text(encoding="utf-8").strip().splitlines()
        misses = []
        for line in reversed(lines):
            if len(misses) >= limit:
                break
            try:
                record = json.loads(line)
                if record.get("status") == "miss":
                    misses.append(record)
            except json.JSONDecodeError:
                continue
        return misses
    except Exception:
        return []
