"""治理指标历史工具：读写 latest_check/system_state 快照与 runtime/governance 指标 JSONL 历史。
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List

PROJECT_ROOT = Path(__file__).resolve().parent.parent
GOVERNANCE_DIR = PROJECT_ROOT / "data" / "governance"
LATEST_GOVERNANCE_CHECK_FILE = GOVERNANCE_DIR / "latest_check.json"
SYSTEM_STATE_FILE = PROJECT_ROOT / "data" / "agent_inbox" / "system_state.json"
LEGACY_METRICS_HISTORY_FILE = GOVERNANCE_DIR / "metrics_history.jsonl"
RUNTIME_METRICS_HISTORY_FILE = GOVERNANCE_DIR / "runtime_metrics_history.jsonl"
GOVERNANCE_METRICS_HISTORY_FILE = GOVERNANCE_DIR / "governance_metrics_history.jsonl"

RUNTIME_METRICS_KIND = "runtime"
GOVERNANCE_METRICS_KIND = "governance"
METRICS_SCHEMA_VERSION = 2


def _ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def _read_json_file(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def _read_jsonl_tail(path: Path, max_lines: int = 500) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    try:
        with open(path, "rb") as fh:
            try:
                fh.seek(0, 2)
                file_size = fh.tell()
                buf_size = min(file_size, max_lines * 800)
                fh.seek(max(0, file_size - buf_size))
                raw = fh.read().decode("utf-8", errors="replace")
            except OSError:
                fh.seek(0)
                raw = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return []
    items: List[Dict[str, Any]] = []
    for line in raw.strip().splitlines()[-max_lines:]:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            items.append(obj)
    return items


def _record_ts(record: Dict[str, Any]) -> str:
    ts = record.get("ts")
    if isinstance(ts, str) and ts.strip():
        return ts
    return ""


def is_runtime_metrics_record(record: Dict[str, Any]) -> bool:
    kind = str(record.get("kind") or "").strip().lower()
    if kind == RUNTIME_METRICS_KIND:
        return True
    return any(
        key in record
        for key in (
            "api_requests_total",
            "api_errors_total",
            "api_latency_p95",
            "llm_tokens_used",
            "queue_depth",
        )
    )


def is_governance_metrics_record(record: Dict[str, Any]) -> bool:
    kind = str(record.get("kind") or "").strip().lower()
    if kind == GOVERNANCE_METRICS_KIND:
        return True
    return (
        "score" in record
        and ("passed" in record or "failed" in record)
        and "api_requests_total" not in record
    )


def normalize_metrics_record(record: Dict[str, Any], *, kind: str, source: str) -> Dict[str, Any]:
    out = dict(record)
    out.setdefault("ts", datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"))
    out["kind"] = kind
    out.setdefault("schema_version", METRICS_SCHEMA_VERSION)
    out.setdefault("source", source)
    return out


def append_runtime_metrics_record(record: Dict[str, Any], *, legacy_compat: bool = False) -> Dict[str, Any]:
    normalized = normalize_metrics_record(record, kind=RUNTIME_METRICS_KIND, source="runtime_metrics_collector")
    _ensure_parent(RUNTIME_METRICS_HISTORY_FILE)
    with open(RUNTIME_METRICS_HISTORY_FILE, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(normalized, ensure_ascii=False, default=str) + "\n")
    if legacy_compat:
        _ensure_parent(LEGACY_METRICS_HISTORY_FILE)
        with open(LEGACY_METRICS_HISTORY_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(normalized, ensure_ascii=False, default=str) + "\n")
    return normalized


def append_governance_metrics_record(record: Dict[str, Any], *, legacy_compat: bool = False) -> Dict[str, Any]:
    normalized = normalize_metrics_record(record, kind=GOVERNANCE_METRICS_KIND, source="governance_health_check")
    _ensure_parent(GOVERNANCE_METRICS_HISTORY_FILE)
    with open(GOVERNANCE_METRICS_HISTORY_FILE, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(normalized, ensure_ascii=False, default=str) + "\n")
    if legacy_compat:
        _ensure_parent(LEGACY_METRICS_HISTORY_FILE)
        with open(LEGACY_METRICS_HISTORY_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(normalized, ensure_ascii=False, default=str) + "\n")
    return normalized


def _sorted_recent(items: Iterable[Dict[str, Any]], *, limit: int) -> List[Dict[str, Any]]:
    ordered = sorted(items, key=_record_ts, reverse=True)
    return ordered[:limit]


def read_runtime_metrics_tail(max_lines: int = 500, *, include_legacy: bool = True) -> List[Dict[str, Any]]:
    items = [item for item in _read_jsonl_tail(RUNTIME_METRICS_HISTORY_FILE, max_lines=max_lines) if is_runtime_metrics_record(item)]
    if include_legacy and LEGACY_METRICS_HISTORY_FILE.exists():
        items.extend(
            item
            for item in _read_jsonl_tail(LEGACY_METRICS_HISTORY_FILE, max_lines=max_lines)
            if is_runtime_metrics_record(item)
        )
    return _sorted_recent(items, limit=max_lines)


def read_governance_metrics_tail(max_lines: int = 500, *, include_legacy: bool = True) -> List[Dict[str, Any]]:
    items = [
        item for item in _read_jsonl_tail(GOVERNANCE_METRICS_HISTORY_FILE, max_lines=max_lines)
        if is_governance_metrics_record(item)
    ]
    if include_legacy and LEGACY_METRICS_HISTORY_FILE.exists():
        items.extend(
            item
            for item in _read_jsonl_tail(LEGACY_METRICS_HISTORY_FILE, max_lines=max_lines)
            if is_governance_metrics_record(item)
        )
    return _sorted_recent(items, limit=max_lines)


def read_main_bridge_index_projection() -> Dict[str, Any]:
    """统一读取主桥指数只读快照，优先 system_state，回退 latest_check。

    EXP-GOV-010：system_state 存在本地/NAS 双写分叉，这里走 agent_inbox_utils 的
    resolve_newest_system_state_path() helper 选较新那份，避免 dashboard 看陈旧数据。
    """
    try:
        from scripts.agent.agent_inbox_utils import (
            read_system_state_newest,
            resolve_newest_system_state_path,
        )
        state = read_system_state_newest()
        state_src = resolve_newest_system_state_path()
    except Exception:
        state = _read_json_file(SYSTEM_STATE_FILE)
        state_src = SYSTEM_STATE_FILE
    snapshot = state.get("main_bridge_index_snapshot")
    if isinstance(snapshot, dict) and snapshot:
        try:
            rel = str(state_src.relative_to(PROJECT_ROOT)).replace("\\", "/")
        except ValueError:
            rel = str(state_src).replace("\\", "/")
        return {
            "status": str(state.get("main_bridge_index_status") or "unknown"),
            "live_missing_indices": list(state.get("main_bridge_index_live_missing") or []),
            "snapshot": snapshot,
            "source_path": rel,
            "source_kind": "system_state",
        }

    latest = _read_json_file(LATEST_GOVERNANCE_CHECK_FILE)
    for check in latest.get("checks", []) if isinstance(latest.get("checks"), list) else []:
        if not isinstance(check, dict) or check.get("check") != "main_bridge_index_sampling":
            continue
        snapshot = check.get("snapshot")
        if isinstance(snapshot, dict) and snapshot:
            return {
                "status": str(check.get("status") or "unknown"),
                "live_missing_indices": list(check.get("live_missing_indices") or []),
                "snapshot": snapshot,
                "source_path": str(LATEST_GOVERNANCE_CHECK_FILE.relative_to(PROJECT_ROOT)).replace("\\", "/"),
                "source_kind": "latest_check",
            }

    return {
        "status": "unknown",
        "live_missing_indices": [],
        "snapshot": {},
        "source_path": str(LATEST_GOVERNANCE_CHECK_FILE.relative_to(PROJECT_ROOT)).replace("\\", "/"),
        "source_kind": "missing",
    }
