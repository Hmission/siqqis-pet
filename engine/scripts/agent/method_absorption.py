"""append-only 母仓方法吸收账本（ADR-0297 / ADR-0377 / ADR-0397）。

只接收注册表身份下的外部方法摘要；状态与债务均由 JSONL 事件重放得到。
本模块不读子仓源码、不执行子仓脚本，也不保存原文、对话或凭据。
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from scripts.agent import verified_growth
from scripts.agent._ledger_io import append_jsonl_atomic
from scripts.governance.export_siqqis_core_substatus import (
    METHOD_KEYS,
    _contains_secret,
    validate_learning_methods,
)
from utils.file_mutex import FileMutexTimeout, file_mutex
from utils.repo_identity import load_registry


STATES = (
    "candidate",
    "evaluated",
    "adopted",
    "integrated",
    "reuse_verified",
    "rejected",
    "retired",
)
RANK = {state: index for index, state in enumerate(STATES[:5])}
TERMINAL_STATES = {"rejected", "retired"}
EVENT_KEYS = METHOD_KEYS | {
    "ts",
    "event_id",
    "state",
    "rule_draft_ref",
    "origin",
    "return_trace_id",
    "return_activation_id",
}
_METHOD_ID_RE = re.compile(r"[a-z0-9._-]{1,80}")
_SHA256_RE = re.compile(r"[0-9a-f]{64}")
_DRAFT_NAME_RE = re.compile(r"draft_[A-Za-z0-9._-]+\.md")
_DRAFT_PREFIX = "docs/proposals/rule_drafts/"


def default_method_absorption_path() -> Path:
    """与 verified growth 同域、同根，不另建数据真源。"""
    return verified_growth.default_verified_growth_path().parent / "method_absorption_events.jsonl"


def _target_path(path: Path | None) -> Path:
    return Path(path) if path is not None else default_method_absorption_path()


def _registered_repo_ids() -> set[str]:
    try:
        registry = load_registry()
    except Exception:
        return set()
    repos = registry.get("repos") if isinstance(registry, dict) else None
    if not isinstance(repos, list):
        return set()
    result: set[str] = set()
    for repo in repos:
        if not isinstance(repo, dict):
            continue
        repo_id = str(repo.get("id") or "").strip()
        if repo_id:
            result.add(repo_id)
    return result


def _normalise_rule_draft_ref(value: object) -> str:
    """只接受声明目录内的 draft_*.md；归一后不回写目录前缀。"""
    if not isinstance(value, str):
        return ""
    raw = value.strip().replace("\\", "/")
    if not raw or raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
        return ""
    parts = raw.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        return ""
    if parts[:3] == ["docs", "proposals", "rule_drafts"]:
        parts = parts[3:]
    if len(parts) != 1 or _DRAFT_NAME_RE.fullmatch(parts[0]) is None:
        return ""
    return parts[0]


def _normalise_observation_evidence(evidence_refs: object) -> tuple[list[str], bool]:
    if evidence_refs is None:
        return [], True
    if not isinstance(evidence_refs, list) or len(evidence_refs) > 20:
        return [], False
    result: list[str] = []
    for ref in evidence_refs:
        if (
            not isinstance(ref, str)
            or not ref.strip()
            or len(ref) > 120
            or _contains_secret(ref)
        ):
            return [], False
        ref = ref.strip()
        if ref not in result:
            result.append(ref)
    return result, True


def _new_event(
    method: dict[str, Any],
    state: str,
    *,
    evidence_refs: list[str],
    rule_draft_ref: str = "",
    origin: str = "mother",
    return_trace_id: str = "",
    return_activation_id: str = "",
) -> dict[str, Any]:
    return {
        "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "event_id": str(uuid4()),
        "source_repo_id": method["source_repo_id"],
        "method_id": method["method_id"],
        "source_commit": method["source_commit"],
        "content_sha256": method["content_sha256"],
        "summary": method["summary"],
        "evidence_refs": evidence_refs,
        "state": state,
        "rule_draft_ref": rule_draft_ref,
        "origin": origin,
        "return_trace_id": return_trace_id,
        "return_activation_id": return_activation_id,
    }


def _append_events(events: list[dict[str, Any]], target: Path) -> bool:
    if not events:
        return True
    try:
        append_jsonl_atomic(target, events)
    except OSError:
        return False
    return True


def _empty_observation(target: Path, status: str, reason: str) -> dict[str, Any]:
    return {
        "status": status,
        "reason": reason,
        "source_path": str(target),
        "counts": {state: 0 for state in STATES},
        "methods": {},
        "reuse_evidence": {},
        "total": 0,
        "invalid_rows": 0,
    }


def _parse_timestamp(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        return None
    return stamp


def _validate_event(row: object) -> tuple[dict[str, Any], datetime] | None:
    if not isinstance(row, dict) or set(row) != EVENT_KEYS:
        return None
    repo_id = row.get("source_repo_id")
    state = row.get("state")
    if (
        not isinstance(repo_id, str)
        or not repo_id
        or state not in STATES
        or not isinstance(row.get("event_id"), str)
        or not row["event_id"]
    ):
        return None
    method = {key: row[key] for key in METHOD_KEYS}
    origin = row.get("origin")
    return_trace_id = row.get("return_trace_id")
    return_activation_id = row.get("return_activation_id")
    event_refs = row.get("evidence_refs")
    if (
        origin not in {"export", "mother", "return"}
        or not isinstance(return_trace_id, str)
        or not isinstance(return_activation_id, str)
        or (state == "candidate" and origin != "export")
        or not isinstance(event_refs, list)
        or not 1 <= len(event_refs) <= 20
        or any(not isinstance(ref, str) or not ref.strip() or len(ref) > 120 or _contains_secret(ref) for ref in event_refs)
        or (state == "reuse_verified" and (
            origin != "return" or not return_trace_id or not return_activation_id
            or len(event_refs) != 1
        ))
        or (state not in {"candidate", "reuse_verified"} and (
            origin != "mother" or return_trace_id or return_activation_id
        ))
    ):
        return None
    accepted, _ = validate_learning_methods(
        {"methods": [method]},
        repo_id=repo_id,
        registered_repo_ids=None,
    )
    if len(accepted) != 1 or accepted[0] != method:
        return None
    draft_ref = row.get("rule_draft_ref")
    if not isinstance(draft_ref, str) or (
        draft_ref and _normalise_rule_draft_ref(draft_ref) != draft_ref
    ):
        return None
    stamp = _parse_timestamp(row.get("ts"))
    if stamp is None:
        return None
    return row, stamp


def read_method_absorption_observation(path: Path | None = None) -> dict[str, Any]:
    """重放账本；坏行计入 invalid_rows，绝不把损坏折成可用零值。"""
    target = _target_path(path)
    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return _empty_observation(target, "missing", "ledger_missing")
    except OSError:
        return _empty_observation(target, "partial", "ledger_unreadable")

    events: list[tuple[datetime, int, dict[str, Any]]] = []
    invalid_rows = 0
    for line_number, line in enumerate(text.splitlines()):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            invalid_rows += 1
            continue
        validated = _validate_event(row)
        if validated is None:
            invalid_rows += 1
            continue
        event, stamp = validated
        events.append((stamp, line_number, event))
    methods: dict[tuple[str, str], dict[str, Any]] = {}
    hash_index: dict[tuple[str, str], str] = {}
    reuse_evidence: dict[tuple[str, str], dict[str, Any]] = {}
    for _, _, event in events:
        key = (event["source_repo_id"], event["method_id"])
        hash_key = (event["source_repo_id"], event["content_sha256"])
        if hash_key in hash_index and hash_index[hash_key] != event["method_id"]:
            invalid_rows += 1
            continue
        current = methods.get(key)
        if current is None:
            if event["state"] != "candidate":
                invalid_rows += 1
                continue
            methods[key] = event
            hash_index[hash_key] = event["method_id"]
            continue
        if current["content_sha256"] != event["content_sha256"]:
            invalid_rows += 1
            continue
        if event["state"] == current["state"]:
            continue
        if current["state"] in TERMINAL_STATES:
            invalid_rows += 1
            continue
        target_state = event["state"]
        if target_state not in {"rejected", "retired"} and RANK[target_state] != RANK[current["state"]] + 1:
            invalid_rows += 1
            continue
        projected = dict(event)
        if event["state"] == "reuse_verified":
            reuse_evidence[key] = event
        if not projected["rule_draft_ref"]:
            projected["rule_draft_ref"] = current["rule_draft_ref"]
        methods[key] = projected

    observation = _empty_observation(
        target,
        "partial" if invalid_rows else "available",
        "invalid_ledger_rows" if invalid_rows else (
            "valid_method_history" if methods else "empty_method_ledger"
        ),
    )
    observation["reuse_evidence"] = {
        f"{repo_id}:{method_id}": event
        for (repo_id, method_id), event in reuse_evidence.items()
    }
    observation["invalid_rows"] = invalid_rows
    observation["methods"] = {
        f"{repo_id}:{method_id}": row
        for (repo_id, method_id), row in methods.items()
    }
    observation["total"] = len(methods)
    for row in methods.values():
        observation["counts"][row["state"]] += 1
    return observation


def observe_export_methods(
    repo_id: str,
    methods: list[dict],
    *,
    path: Path | None = None,
    evidence_refs: list[str] | None = None,
) -> dict:
    """在跨进程锁内完成候选重放与追加，避免并发马甲。"""
    target = _target_path(path)
    try:
        with file_mutex(Path(f"{target}.lock")):
            return _observe_export_methods_locked(
                repo_id, methods, path=target, evidence_refs=evidence_refs,
            )
    except FileMutexTimeout:
        return {
            "recorded": 0, "changed": False, "error": "ledger_lock_timeout",
            "invalid_methods": [], "errors": ["ledger_lock_timeout"],
        }


def _observe_export_methods_locked(
    repo_id: str,
    methods: list[dict],
    *,
    path: Path,
    evidence_refs: list[str] | None,
) -> dict:
    """校验不可信 export 方法，并仅追加新的 candidate 事件。"""
    if not isinstance(repo_id, str) or not repo_id.strip():
        return {"recorded": 0, "changed": False, "error": "invalid_repo_id", "invalid_methods": []}
    if not isinstance(methods, list):
        return {"recorded": 0, "changed": False, "error": "invalid_methods_input", "invalid_methods": []}
    if not methods:
        return {"recorded": 0, "changed": False, "invalid_methods": [], "errors": []}

    registered = _registered_repo_ids()
    accepted, invalid_methods = validate_learning_methods(
        {"methods": methods},
        repo_id=repo_id,
        registered_repo_ids=registered,
    )
    if repo_id not in registered:
        return {
            "recorded": 0,
            "changed": False,
            "error": "repo_not_registered",
            "invalid_methods": invalid_methods or ["learning.methods: 来源仓未注册"],
            "errors": ["repo_not_registered"],
        }
    extra_refs, valid_refs = _normalise_observation_evidence(evidence_refs)
    if not valid_refs:
        return {
            "recorded": 0,
            "changed": False,
            "error": "invalid_evidence_refs",
            "invalid_methods": invalid_methods,
            "errors": ["invalid_evidence_refs"],
        }

    target = _target_path(path)
    projection = read_method_absorption_observation(target)
    if projection["reason"] == "ledger_unreadable":
        return {
            "recorded": 0,
            "changed": False,
            "error": "ledger_unreadable",
            "invalid_methods": invalid_methods,
            "errors": ["ledger_unreadable"],
        }

    known_methods = {
        (row["source_repo_id"], row["method_id"]): row
        for row in projection["methods"].values()
    }
    known_hashes = {
        (row["source_repo_id"], row["content_sha256"]): row["method_id"]
        for row in projection["methods"].values()
    }
    pending_methods: dict[tuple[str, str], dict[str, Any]] = {}
    pending_hashes: dict[tuple[str, str], str] = {}
    pending_events: list[dict[str, Any]] = []
    errors: list[str] = []

    for method in accepted:
        key = (repo_id, method["method_id"])
        hash_key = (repo_id, method["content_sha256"])
        current = known_methods.get(key) or pending_methods.get(key)
        if current is not None and current["content_sha256"] != method["content_sha256"]:
            errors.append("content_conflict")
            continue
        alias = known_hashes.get(hash_key) or pending_hashes.get(hash_key)
        if alias is not None and alias != method["method_id"]:
            errors.append("hash_alias")
            continue
        if current is not None:
            continue
        combined_refs = list(dict.fromkeys([*method["evidence_refs"], *extra_refs]))
        if len(combined_refs) > 20:
            return {
                "recorded": 0,
                "changed": False,
                "error": "invalid_evidence_refs",
                "invalid_methods": invalid_methods,
                "errors": ["invalid_evidence_refs"],
            }
        event = _new_event(
            method, "candidate", evidence_refs=combined_refs, origin="export"
        )
        pending_methods[key] = event
        pending_hashes[hash_key] = method["method_id"]
        pending_events.append(event)

    if errors:
        return {
            "recorded": 0,
            "changed": False,
            "error": errors[0],
            "errors": errors,
            "invalid_methods": invalid_methods,
        }
    if not _append_events(pending_events, target):
        return {
            "recorded": 0,
            "changed": False,
            "error": "ledger_write_failed",
            "invalid_methods": invalid_methods,
            "errors": ["ledger_write_failed"],
        }
    return {
        "recorded": len(pending_events),
        "changed": bool(pending_events),
        "invalid_methods": invalid_methods,
        "errors": [],
    }


def transition_method(
    repo_id: str,
    method_id: str,
    target: str,
    *,
    evidence_ref: str,
    content_sha256: str = "",
    rule_draft_ref: str = "",
    path: Path | None = None,
) -> dict:
    """在跨进程锁内逐级迁移；拒绝时不追加事件。"""
    ledger = _target_path(path)
    try:
        with file_mutex(Path(f"{ledger}.lock")):
            return _transition_method_locked(
                repo_id, method_id, target,
                evidence_ref=evidence_ref,
                content_sha256=content_sha256,
                rule_draft_ref=rule_draft_ref,
                path=ledger,
                origin="mother",
                return_trace_id="",
                return_activation_id="",
            )
    except FileMutexTimeout:
        return {"changed": False, "error": "ledger_lock_timeout"}


def transition_method_after_return(
    repo_id: str,
    method_id: str,
    *,
    evidence_ref: str,
    return_trace_id: str,
    return_activation_id: str,
    content_sha256: str = "",
    path: Path | None = None,
) -> dict:
    """仅由带 trace 与 activation 身份的 return 流程授予复用验证。"""
    if any(
        not isinstance(value, str) or not value.strip() or len(value) > 120
        or _contains_secret(value)
        for value in (return_trace_id, return_activation_id)
    ):
        return {"changed": False, "error": "return_evidence_required"}
    ledger = _target_path(path)
    try:
        with file_mutex(Path(f"{ledger}.lock")):
            return _transition_method_locked(
                repo_id,
                method_id,
                "reuse_verified",
                evidence_ref=evidence_ref,
                content_sha256=content_sha256,
                rule_draft_ref="",
                path=ledger,
                origin="return",
                return_trace_id=return_trace_id.strip(),
                return_activation_id=return_activation_id.strip(),
            )
    except FileMutexTimeout:
        return {"changed": False, "error": "ledger_lock_timeout"}


def _transition_method_locked(
    repo_id: str,
    method_id: str,
    target: str,
    *,
    evidence_ref: str,
    content_sha256: str,
    rule_draft_ref: str,
    path: Path,
    origin: str = "mother",
    return_trace_id: str = "",
    return_activation_id: str = "",
) -> dict:
    if (
        not isinstance(repo_id, str)
        or not repo_id
        or not isinstance(method_id, str)
        or _METHOD_ID_RE.fullmatch(method_id) is None
        or not isinstance(target, str)
        or target not in STATES
        or not isinstance(evidence_ref, str)
        or not evidence_ref.strip()
        or len(evidence_ref) > 120
        or _contains_secret(evidence_ref)
        or (content_sha256 and (
            not isinstance(content_sha256, str)
            or _SHA256_RE.fullmatch(content_sha256) is None
        ))
    ):
        return {"changed": False, "error": "invalid_transition_input"}
    if target == "reuse_verified" and (
        origin != "return" or not return_trace_id or not return_activation_id
    ):
        return {"changed": False, "error": "return_evidence_required"}
    draft_ref = _normalise_rule_draft_ref(rule_draft_ref)
    if rule_draft_ref and not draft_ref:
        return {"changed": False, "error": "invalid_rule_draft_ref"}

    ledger = _target_path(path)
    projection = read_method_absorption_observation(ledger)
    if projection["reason"] == "ledger_unreadable":
        return {"changed": False, "error": "ledger_unreadable"}
    row = projection["methods"].get(f"{repo_id}:{method_id}")
    if row is None:
        return {"changed": False, "error": "method_not_observed"}
    if content_sha256 and content_sha256 != row["content_sha256"]:
        return {"changed": False, "error": "content_conflict"}

    current = row["state"]
    if target == current:
        return {"changed": False, "state": current}
    if current in TERMINAL_STATES:
        return {"changed": False, "state": current, "error": "terminal_state"}
    if target not in {"rejected", "retired"}:
        if RANK[target] < RANK[current]:
            return {"changed": False, "state": current, "error": "backward_transition"}
        if RANK[target] != RANK[current] + 1:
            return {"changed": False, "state": current, "error": "skipped_transition"}

    event = _new_event(
        row,
        target,
        evidence_refs=[evidence_ref.strip()],
        rule_draft_ref=draft_ref or row["rule_draft_ref"],
        origin=origin,
        return_trace_id=return_trace_id,
        return_activation_id=return_activation_id,
    )
    if not _append_events([event], ledger):
        return {"changed": False, "error": "ledger_write_failed"}
    return {"changed": True, "state": target, "event": event}


def _draft_exists(rule_draft_dir: Path, root: Path, name: str) -> bool:
    try:
        candidate = (rule_draft_dir / name).resolve()
        return candidate.parent == root and candidate.is_file()
    except OSError:
        return False


def method_debt_observation(
    *,
    rule_draft_dir: Path,
    path: Path | None = None,
) -> dict:
    """分别暴露草稿债、未覆盖方法债与被草稿覆盖的方法数。"""
    ledger = _target_path(path)
    projection = read_method_absorption_observation(ledger)
    draft_dir = Path(rule_draft_dir)
    draft_files: list[str] = []
    draft_scan_partial = False
    try:
        root = draft_dir.resolve()
        entries = list(draft_dir.iterdir())
    except FileNotFoundError:
        root = draft_dir.resolve()
        entries = []
    except OSError:
        root = draft_dir.resolve()
        entries = []
        draft_scan_partial = True
    for entry in entries:
        if _DRAFT_NAME_RE.fullmatch(entry.name) is None:
            continue
        try:
            if entry.is_file() and entry.resolve().parent == root:
                draft_files.append(entry.name)
        except OSError:
            draft_scan_partial = True

    covered: list[str] = []
    uncovered: list[str] = []
    for key, row in sorted(projection["methods"].items()):
        if row["state"] != "adopted":
            continue
        draft_ref = row["rule_draft_ref"]
        debt_key = f"method:{row['source_repo_id']}:{row['method_id']}"
        if draft_ref and _draft_exists(draft_dir, root, draft_ref):
            covered.append(debt_key)
        else:
            uncovered.append(debt_key)

    status = projection["status"]
    reason = projection["reason"]
    if draft_scan_partial and status != "partial":
        status = "partial"
        reason = "rule_draft_dir_unreadable"
    debt_known = status == "available"
    return {
        "status": status,
        "reason": reason,
        "source_path": str(ledger),
        "invalid_rows": projection["invalid_rows"],
        "rule_draft_debt": len(draft_files) if not draft_scan_partial else None,
        "method_debt": len(uncovered) if debt_known else None,
        "covered_method_debt": len(covered) if debt_known else None,
        "uncovered_adopted_methods": uncovered if debt_known else [],
        "covered_adopted_methods": covered if debt_known else [],
    }
