"""W3 · 身体行动闭环（siqqis_core.body_action.v1）。

生命链 SSOT: docs/platform/SIQQIS_EMBODIED_CORE_ARCHITECTURE.md §20.3
执行清单: docs/superpowers/plans/2026-11-24-life-chain-w1-w5.md (Task 3)

闭环: action_id → intent → precondition → execution_evidence → verification → memory_writeback
状态机: requested → executing → verified | failed（只允许这一条链，无旁路）。

铁律:
- 首批动作只有 rest / recover / ask_king；未知类型 ValueError。
- 只认精确 action_id，绝不按话题/意图猜动作。
- 验证失败不得 memory_writeback，不得写任何成长/记忆文件（本模块只写 body_actions/ 目录）。
- 原子落盘：同目录 tmp 文件 + tmp.replace；状态目录隔离，清洁器只删本目录。
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from utils.storage_roots import get_local_data_root

SCHEMA = "siqqis_core.body_action.v1"
ACTION_TYPES = ("rest", "recover", "ask_king")
STATE_DIR_NAME = "body_actions"

_ACTION_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _resolve_root(data_root: Path | str | None) -> Path:
    return Path(data_root) if data_root is not None else get_local_data_root()


def _state_dir(data_root: Path | str | None) -> Path:
    return _resolve_root(data_root) / STATE_DIR_NAME


def _action_path(action_id: str, data_root: Path | str | None) -> Path:
    if not isinstance(action_id, str) or not _ACTION_ID_RE.match(action_id):
        raise KeyError(action_id)
    return _state_dir(data_root) / f"{action_id}.json"


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _has_evidence(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (dict, list)):
        return bool(value)
    return False


def _load_record(action_id: str, data_root: Path | str | None) -> dict:
    path = _action_path(action_id, data_root)
    if not path.exists():
        raise KeyError(action_id)
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"corrupt action record: {action_id}") from exc
    if not isinstance(record, dict) or record.get("action_id") != action_id:
        raise ValueError(f"corrupt action record: {action_id}")
    return record


def request_action(
    action_type: str,
    intent: str,
    precondition: str,
    session_id: str | None = None,
    requires_king: bool = False,
    data_root: Path | str | None = None,
) -> dict:
    """登记一个身体动作请求。未知类型/空意图/空前置条件一律 ValueError。"""
    if action_type not in ACTION_TYPES:
        raise ValueError(f"unknown action_type: {action_type!r}; allowed={ACTION_TYPES}")
    if not isinstance(intent, str) or not intent.strip():
        raise ValueError("intent is required (non-empty str)")
    if not isinstance(precondition, str) or not precondition.strip():
        raise ValueError("precondition is required (non-empty str)")
    if not isinstance(requires_king, bool):
        raise ValueError("requires_king must be bool")

    record = {
        "schema": SCHEMA,
        "action_id": f"body-{uuid4().hex}",
        "action_type": action_type,
        "intent": intent,
        "precondition": precondition,
        "session_id": session_id,
        "requires_king": bool(requires_king or action_type == "ask_king"),
        "status": "requested",
        "created_at": _utc_now_iso(),
        "execution_evidence": None,
        "executed_at": None,
        "verification_passed": None,
        "verification_evidence": None,
        "verified_at": None,
        "memory_writeback": None,
    }
    _atomic_write_json(_action_path(record["action_id"], data_root), record)
    return record


def get_action(action_id: str, data_root: Path | str | None = None) -> dict:
    """精确 action_id 查询；未知 id → KeyError。绝不按话题猜。"""
    return _load_record(action_id, data_root)


def list_actions(data_root: Path | str | None = None) -> list:
    directory = _state_dir(data_root)
    if not directory.exists():
        return []
    records = []
    for path in sorted(directory.glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and record.get("action_id"):
            records.append(record)
    return records


def record_execution(
    action_id: str,
    execution_evidence: Any,
    data_root: Path | str | None = None,
) -> dict:
    """requested → executing。缺执行证据 ValueError；其他状态跃迁 ValueError。"""
    record = _load_record(action_id, data_root)
    if record["status"] != "requested":
        raise ValueError(f"invalid transition: {record['status']} -> executing (only requested allowed)")
    if not _has_evidence(execution_evidence):
        raise ValueError("execution_evidence is required (non-empty)")
    record["status"] = "executing"
    record["execution_evidence"] = execution_evidence
    record["executed_at"] = _utc_now_iso()
    _atomic_write_json(_action_path(action_id, data_root), record)
    return record


def verify_action(
    action_id: str,
    passed: bool,
    verification_evidence: Any,
    memory_writeback: Any = None,
    data_root: Path | str | None = None,
) -> dict:
    """executing → verified | failed。

    - 失败验证拒绝 memory_writeback（ValueError），且不写任何成长/记忆。
    - 通过验证仅在显式提供时存 memory_writeback 引用（不代写记忆本体）。
    """
    record = _load_record(action_id, data_root)
    if record["status"] != "executing":
        raise ValueError(f"invalid transition: {record['status']} -> verified/failed (only executing allowed)")
    if not isinstance(passed, bool):
        raise ValueError("passed must be bool")
    if not _has_evidence(verification_evidence):
        raise ValueError("verification_evidence is required (non-empty)")
    if not passed and memory_writeback is not None:
        raise ValueError("failed verification rejects memory_writeback")
    if memory_writeback is not None and not isinstance(memory_writeback, (str, dict)):
        raise ValueError("memory_writeback must be a reference (str or dict)")

    record["status"] = "verified" if passed else "failed"
    record["verification_passed"] = passed
    record["verification_evidence"] = verification_evidence
    record["verified_at"] = _utc_now_iso()
    record["memory_writeback"] = memory_writeback if passed else None
    _atomic_write_json(_action_path(action_id, data_root), record)
    return record
