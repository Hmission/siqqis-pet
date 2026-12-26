"""siqqis.platforms — which desktop platform (Qoder/WorkBuddy/DeepSeek/Doubao) is working.

Evidence tiers, strongest first (design: superpowers spec 2026-12-08 §6.1):
- T0 hook file : ``data/runtime/pet_activity.json`` written by the host hook chain
                 (adopted only while ``ts`` is <= 90s old).
- T1 SIQQIS_CORE logs : our own activity logs follow the Qoder host —
                 ``king_evolution/agent_routing_log.jsonl`` / ``chain_logs/*.jsonl``
                 (mtime <= 300s => working).
- T2 process   : psutil process-name presence. Process presence is at best ``idle``;
                 it is never reported as ``working`` (honesty rule).

No evidence at all => ``unknown``; psutil unavailable => everything ``unknown``.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from utils.storage_roots import get_local_data_root

SCHEMA = "siqqis.platform_activity.v1"
SOURCE = "platform_activity"

T0_MAX_AGE_SEC = 90
# working/thinking 的「一个回合」可能持续十几分钟，宿主只在回合首尾写 hook
# （UserPromptSubmit / Stop），90 秒窗口会让桌宠在回合中途把小宠判成「未活动」。
# working 的结束由 Stop / SessionEnd 显式写，所以放宽到 30 分钟；其他状态仍按 90 秒。
T0_WORKING_MAX_AGE_SEC = 30 * 60
_WORKING_STATES = ("working", "thinking")
T1_MAX_AGE_SEC = 300

# Reader paths (local data root; SIQQIS_DATA_PATH-independent, same as life_projection).
PET_ACTIVITY_PATH: Path = get_local_data_root() / "runtime" / "pet_activity.json"
# V21: hook 事件流水（每条一行）。桌宠小宠的"事件卡"靠它显示最近做了什么。
PET_ACTIVITY_EVENTS_PATH: Path = get_local_data_root() / "runtime" / "pet_activity_events.jsonl"
ROUTING_LOG_PATH: Path = get_local_data_root() / "king_evolution" / "agent_routing_log.jsonl"
CHAIN_LOGS_DIR: Path = get_local_data_root() / "chain_logs"
EVENTS_PER_PLATFORM = 6

# Fixed order and process keywords: (platform_id, label, process keywords).
_PLATFORM_SPECS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("qoder", "Qoder", ("qoder",)),
    ("workbuddy", "WorkBuddy", ("workbuddy",)),
    ("deepseek", "DeepSeek", ("dsh", "deepseek")),
    ("doubao", "豆包", ("doubao",)),
)

# hook state -> (contract state, detail). waiting is not a contract state => idle.
_T0_STATE_MAP: dict[str, tuple[str, str]] = {
    "working": ("working", "hook 直连"),
    "thinking": ("working", "hook 直连（thinking→working）"),
    "waiting": ("idle", "hook 直连（waiting→idle）"),
    "idle": ("idle", "hook 直连"),
    "done": ("done", "hook 直连"),
    "error": ("error", "hook 直连"),
}


def _age_sec(value: Any) -> int | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return max(0, int((datetime.now(timezone.utc) - parsed).total_seconds()))


def _load_psutil():
    """psutil module or None; monkeypatchable so tests never touch real processes."""
    try:
        import psutil

        return psutil
    except ImportError:
        return None


def _process_present(keyword: str) -> bool:
    """True when any running process name contains ``keyword`` (case-insensitive).

    Independent and monkeypatchable on purpose: tests must not depend on the
    real machine's process table.
    """
    psutil = _load_psutil()
    if psutil is None:
        return False
    needle = keyword.lower()
    if not needle:
        return False
    for proc in psutil.process_iter(["name"]):
        try:
            name = (proc.info.get("name") or "").lower()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        if needle in name:
            return True
    return False


def _read_t0() -> dict | None:
    """Fresh hook state file, or None when missing/stale/malformed."""
    path = PET_ACTIVITY_PATH
    try:
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    platform_id = data.get("platform")
    raw_state = str(data.get("state") or "").strip().lower()
    age = _age_sec(data.get("ts"))
    max_age = T0_WORKING_MAX_AGE_SEC if raw_state in _WORKING_STATES else T0_MAX_AGE_SEC
    if (
        not isinstance(platform_id, str)
        or not platform_id.strip()
        or raw_state not in _T0_STATE_MAP
        or age is None
        or age > max_age
    ):
        return None
    return {
        "platform": platform_id.strip().lower(),
        "state": raw_state,
        "age_sec": age,
        # V20：把宿主事件名带出去（UserPromptSubmit / Stop / PermissionRequest …），
        # 桌宠小宠头顶的气泡靠它说话，不然前端只能说"执行中"这种干话。
        "event": str(data.get("label") or "").strip(),
    }


def _read_recent_events(limit_per_platform: int = EVENTS_PER_PLATFORM) -> dict[str, list[dict]]:
    """Recent hook events per platform (newest last), read from the events jsonl.

    V21: the hook chain appends one line per host event. This is the only history we have —
    the T0 file only keeps the latest state. Missing/garbled file => empty map (never raises).
    """
    tail: dict[str, list[dict]] = {}
    try:
        lines = PET_ACTIVITY_EVENTS_PATH.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return tail
    for line in lines[-600:]:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        platform_id = str(record.get("platform") or "").strip().lower()
        event = str(record.get("label") or "").strip()
        age = _age_sec(record.get("ts"))
        if not platform_id or not event or age is None:
            continue
        raw_state = str(record.get("state") or "").strip().lower()
        state = _T0_STATE_MAP.get(raw_state, (raw_state, ""))[0]
        tail.setdefault(platform_id, []).append({"event": event, "state": state, "age_sec": age})
    return {pid: items[-limit_per_platform:] for pid, items in tail.items()}


def _fresh_t1_log() -> tuple[int, str] | None:
    """(age_sec, detail) of the newest fresh SIQQIS_CORE activity log, else None."""
    candidates: list[tuple[Path, str]] = [(ROUTING_LOG_PATH, "agent_routing_log 活跃")]
    try:
        chain_paths = sorted(CHAIN_LOGS_DIR.glob("*.jsonl"))
    except OSError:
        chain_paths = []
    candidates.extend((path, "chain_logs 活跃") for path in chain_paths)

    newest: tuple[float, str] | None = None
    for path, detail in candidates:
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if newest is None or mtime > newest[0]:
            newest = (mtime, detail)
    if newest is None:
        return None
    age = max(0, int(time.time() - newest[0]))
    if age > T1_MAX_AGE_SEC:
        return None
    return age, newest[1]


def _entry(
    platform_id: str,
    label: str,
    tier: str,
    state: str,
    detail: str,
    age_sec: int | None,
    event: str = "",
) -> dict:
    entry = {
        "id": platform_id,
        "label": label,
        "state": state,
        "evidence": {"tier": tier, "detail": detail},
        "freshness": {"tier": tier, "age_sec": age_sec},
    }
    if event:
        entry["last_event"] = event
    return entry


def _platform_entry(
    platform_id: str,
    label: str,
    keywords: tuple[str, ...],
    *,
    t0: dict | None,
    psutil_available: bool,
    events: list[dict] | None = None,
) -> dict:
    entry = _entry_for(platform_id, label, keywords, t0=t0, psutil_available=psutil_available)
    if events:
        entry["events"] = events
    return entry


def _entry_for(
    platform_id: str,
    label: str,
    keywords: tuple[str, ...],
    *,
    t0: dict | None,
    psutil_available: bool,
) -> dict:
    # T0 hook file (any of the four platforms may be targeted by the file).
    if t0 is not None and t0["platform"] == platform_id:
        state, detail = _T0_STATE_MAP[t0["state"]]
        return _entry(platform_id, label, "T0_hook", state, detail, t0["age_sec"], t0.get("event") or "")

    # T1 SIQQIS_CORE logs — only Qoder has this first-hand signal.
    if platform_id == "qoder":
        t1 = _fresh_t1_log()
        if t1 is not None:
            return _entry(platform_id, label, "T1_log", "working", t1[1], t1[0])

    # T2 process fallback.
    if not psutil_available:
        return _entry(platform_id, label, "T2_process", "unknown", "psutil 不可用", None)
    if any(_process_present(keyword) for keyword in keywords):
        return _entry(platform_id, label, "T2_process", "idle", "进程在，无活动证据", None)
    return _entry(platform_id, label, "T2_process", "offline", "进程未运行", None)


def _aggregate_status(entries: list[dict]) -> str:
    states = {entry["state"] for entry in entries}
    if states <= {"offline", "unknown"}:
        return "missing"
    if any(entry["evidence"]["tier"] in ("T0_hook", "T1_log") for entry in entries):
        return "measured"
    return "partial"


def build_platforms() -> dict:
    """Build the ``platforms`` block for /api/siqqis/life."""
    t0 = _read_t0()
    psutil_available = _load_psutil() is not None
    events_by_platform = _read_recent_events()
    entries = [
        _platform_entry(
            platform_id,
            label,
            keywords,
            t0=t0,
            psutil_available=psutil_available,
            events=events_by_platform.get(platform_id),
        )
        for platform_id, label, keywords in _PLATFORM_SPECS
    ]
    return {
        "status": _aggregate_status(entries),
        "platforms": entries,
        "source": SOURCE,
    }