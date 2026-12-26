"""W5 · 长期关系账本（siqqis_core.relationship.v1）。

生命链 SSOT: docs/platform/SIQQIS_EMBODIED_CORE_ARCHITECTURE.md §20.5
执行清单: docs/superpowers/plans/2026-11-24-life-chain-w1-w5.md (Task 5)

铁律:
- 关系类型只有 king / peer / mentor / child；信任边界必填（边界不是装饰）。
- 原子追加：读旧内容 + 新行 → 同目录 tmp → tmp.replace（relationships.jsonl）。
- 状态目录隔离：只写 relationship_ledger/；空账本 = []（空是空，不是健康证明）。
- 账本损坏行显式 ValueError，不静默吞证据。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from utils.storage_roots import get_local_data_root

SCHEMA = "siqqis_core.relationship.v1"
RELATIONSHIP_KINDS = ("king", "peer", "mentor", "child")
STATE_DIR_NAME = "relationship_ledger"
LEDGER_FILENAME = "relationships.jsonl"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _resolve_root(data_root: Path | str | None) -> Path:
    return Path(data_root) if data_root is not None else get_local_data_root()


def _ledger_path(data_root: Path | str | None) -> Path:
    return _resolve_root(data_root) / STATE_DIR_NAME / LEDGER_FILENAME


def _non_empty(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (dict, list)):
        return bool(value)
    return False


def _atomic_append_jsonl(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    line = json.dumps(record, ensure_ascii=False) + "\n"
    tmp = path.with_name(f".{path.name}.{uuid4().hex[:8]}.tmp")
    tmp.write_text(existing + line, encoding="utf-8")
    tmp.replace(path)


def record_relationship(
    peer_id: str,
    kind: str,
    trust_boundary: Any,
    commitment: Any = None,
    session_id: str | None = None,
    data_root: Path | str | None = None,
) -> dict:
    """登记一条关系边界。类型非法/身份空/信任边界空 → ValueError。"""
    if not isinstance(peer_id, str) or not peer_id.strip():
        raise ValueError("peer_id is required (non-empty str)")
    if kind not in RELATIONSHIP_KINDS:
        raise ValueError(f"unknown relationship kind: {kind!r}; allowed={RELATIONSHIP_KINDS}")
    if not _non_empty(trust_boundary):
        raise ValueError("trust_boundary is required (non-empty str or dict)")
    if commitment is not None and not _non_empty(commitment):
        raise ValueError("commitment must be None or non-empty str/dict")

    record = {
        "schema": SCHEMA,
        "relationship_id": f"rel-{uuid4().hex}",
        "peer_id": peer_id,
        "kind": kind,
        "trust_boundary": trust_boundary,
        "commitment": commitment,
        "session_id": session_id,
        "recorded_at": _utc_now_iso(),
    }
    _atomic_append_jsonl(_ledger_path(data_root), record)
    return record


def list_relationships(data_root: Path | str | None = None) -> list:
    """读关系账本。文件缺失 → []（空账本，不是健康）。损坏行 → ValueError。"""
    path = _ledger_path(data_root)
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    records: list = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            records.append(json.loads(line))
        except ValueError as exc:
            raise ValueError(f"corrupt relationship ledger line {line_no} in {path}") from exc
    return records
