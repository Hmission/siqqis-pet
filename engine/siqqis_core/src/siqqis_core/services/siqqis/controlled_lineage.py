"""W5 · 受控谱系传承闸门（siqqis_core.controlled_lineage.v1）。

生命链 SSOT: docs/platform/SIQQIS_EMBODIED_CORE_ARCHITECTURE.md §20.5
执行清单: docs/superpowers/plans/2026-11-24-life-chain-w1-w5.md (Task 5)

这是受控能力传承，不是 clone：
- 必须 授权 → 隔离 → 能力验收 → 回滚预案 四门全过才 accepted。
- 无授权不繁衍，无验收不合并，无回滚不投产；缺门 → rejected + reason（同样落账留审计）。
- 复用 evolution_lineage 的 accept/reject 语义，不另造审批链。
- 本模块只写 controlled_lineage/lineage.jsonl；绝不代写宿主持久记忆。
- 原子追加：读旧内容 + 新行 → 同目录 tmp → tmp.replace。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from utils.storage_roots import get_local_data_root

SCHEMA = "siqqis_core.controlled_lineage.v1"
STATE_DIR_NAME = "controlled_lineage"
LEDGER_FILENAME = "lineage.jsonl"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _resolve_root(data_root: Path | str | None) -> Path:
    return Path(data_root) if data_root is not None else get_local_data_root()


def _ledger_path(data_root: Path | str | None) -> Path:
    return _resolve_root(data_root) / STATE_DIR_NAME / LEDGER_FILENAME


def _present(value: Any) -> bool:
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


def propose_lineage(
    parent_id: str,
    child_id: str,
    capability: str,
    authorization: Any,
    isolation_ref: Any,
    verification_passed: Any,
    rollback_plan: Any,
    data_root: Path | str | None = None,
) -> dict:
    """提出一次受控能力传承。四门缺一即 rejected（落账留审计），全过才 accepted。"""
    if not isinstance(parent_id, str) or not parent_id.strip():
        raise ValueError("parent_id is required (non-empty str)")
    if not isinstance(child_id, str) or not child_id.strip():
        raise ValueError("child_id is required (non-empty str)")
    if not isinstance(capability, str) or not capability.strip():
        raise ValueError("capability is required (non-empty str)")

    reasons: list = []
    if not _present(authorization):
        reasons.append("missing_authorization")
    if not _present(isolation_ref):
        reasons.append("missing_isolation_ref")
    if verification_passed is not True:
        reasons.append("verification_not_passed")
    if not _present(rollback_plan):
        reasons.append("missing_rollback_plan")
    if child_id == parent_id:
        reasons.append("child_equals_parent")  # 传承不是自我复制

    status = "rejected" if reasons else "accepted"
    record = {
        "schema": SCHEMA,
        "lineage_id": f"lin-{uuid4().hex}",
        "parent_id": parent_id,
        "child_id": child_id,
        "capability": capability,
        "authorization": authorization if _present(authorization) else None,
        "isolation_ref": isolation_ref if _present(isolation_ref) else None,
        "verification_passed": verification_passed if isinstance(verification_passed, bool) else None,
        "rollback_plan": rollback_plan if _present(rollback_plan) else None,
        "status": status,
        "reason": reasons[0] if reasons else "all_gates_passed",
        "reasons": reasons,
        "proposed_at": _utc_now_iso(),
    }
    _atomic_append_jsonl(_ledger_path(data_root), record)
    return record


def list_lineage(data_root: Path | str | None = None) -> list:
    """读谱系账本。文件缺失 → []（空账本，不是健康）。损坏行 → ValueError。"""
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
            raise ValueError(f"corrupt lineage ledger line {line_no} in {path}") from exc
    return records
