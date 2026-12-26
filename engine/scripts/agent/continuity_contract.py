"""Continuity contract helpers.

Bridge session context, short memory, capability pressure and recurring failure
taxonomy into a single machine-readable contract that route/planner/governance
and subconscious can all consume.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable

from scripts.agent.failure_taxonomy import (
    classify_failure_taxonomy,
    derive_carry_forward_bias,
    derive_specialist_default_updates,
)

BASE_DIR = Path(__file__).resolve().parent.parent.parent

__siqqis_core_manifest__ = {
    "dimension": "memory_bus",
    "capabilities": [
        {
            "id": "continuity_contract_bridge",
            "type": "module",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "scripts/agent/continuity_contract.py"},
            "upstream": [
                ".cursor/rules/session-context.mdc",
                "docs/_cursor_session",
                "config/capability_manifest.json",
            ],
            "downstream": [
                "scripts/agent/memory_bus.py",
                "scripts/agent/governance_packet.py",
                ".cursor/rules/subconscious.mdc",
            ],
        }
    ],
}

_SESSION_CONTEXT_FILE = BASE_DIR / ".cursor" / "rules" / "session-context.mdc"
_SESSION_DIR = BASE_DIR / "docs" / "_cursor_session"
_MANIFEST_FILE = BASE_DIR / "config" / "capability_manifest.json"


def _safe_read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _safe_read_json(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


_TASK_CONTEXT_MARKERS: dict[str, tuple[str, ...]] = {
    "goal": ("goal", "目标"),
    "success_criteria": ("success_criteria", "success criteria", "怎样算成功"),
    "evidence": ("evidence", "证据"),
    "non_goals": ("non_goals", "non-goals", "边界", "不做"),
    "risk": ("risk", "风险"),
}


def _resolve_task_context_field_name(key: str) -> str:
    lowered = str(key or "").strip().lower()
    for field_name, aliases in _TASK_CONTEXT_MARKERS.items():
        if lowered == field_name.lower():
            return field_name
        if any(lowered == alias.lower() for alias in aliases):
            return field_name
    return ""


def _normalize_task_field_text(value: str, *, max_len: int = 240) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip(" ;；，,{}")
    return text[:max_len]


def _split_task_items(value: str, *, max_items: int = 4) -> list[str]:
    text = _normalize_task_field_text(value, max_len=320)
    if not text:
        return []
    separators = r"[；;\n]+"
    if text.startswith("[") and text.endswith("]"):
        text = text[1:-1].strip()
        separators = r"[；;,\n]+"
    pieces = re.split(separators, text)
    items: list[str] = []
    for piece in pieces:
        cleaned = _normalize_task_field_text(piece, max_len=120).strip("\"'")
        if cleaned and cleaned not in items:
            items.append(cleaned)
        if len(items) >= max_items:
            break
    if not items:
        return [text[:120].strip("\"'")]
    return items


def _extract_task_context_fields_from_mapping(payload: dict[str, Any]) -> dict[str, str]:
    extracted: dict[str, str] = {}
    for field_name, aliases in _TASK_CONTEXT_MARKERS.items():
        value = None
        for alias in (field_name, *aliases):
            if alias in payload and payload.get(alias) not in (None, "", [], {}):
                value = payload.get(alias)
                break
        if isinstance(value, list):
            joined = "; ".join(
                _normalize_task_field_text(item, max_len=120) for item in value if item not in (None, "")
            )
            if joined:
                extracted[field_name] = joined[:320]
        elif value not in (None, "", [], {}):
            normalized = _normalize_task_field_text(str(value), max_len=320).strip("\"'")
            if normalized:
                extracted[field_name] = normalized
    return extracted


def _extract_task_context_fields(text: str | None) -> dict[str, str]:
    raw = str(text or "").strip()
    if not raw:
        return {}

    if raw.startswith("{") and raw.endswith("}"):
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict):
            extracted = _extract_task_context_fields_from_mapping(payload)
            if extracted:
                return extracted

    pair_pattern = re.compile(
        r'(^|[;；\n{,])\s*"?(?P<key>[A-Za-z_][\w-]*|目标|怎样算成功|证据|边界|不做|风险)"?\s*[:：=]\s*',
        re.IGNORECASE,
    )
    matches: list[tuple[int, int, str]] = []
    for match in pair_pattern.finditer(raw):
        field_name = _resolve_task_context_field_name(match.group("key"))
        matches.append((match.start(), match.end(), field_name))
    if not matches:
        return {}

    matches.sort(key=lambda item: item[0])
    extracted: dict[str, str] = {}
    for idx, (_, value_start, field_name) in enumerate(matches):
        if not field_name or field_name in extracted:
            continue
        next_start = matches[idx + 1][0] if idx + 1 < len(matches) else len(raw)
        value = _normalize_task_field_text(raw[value_start:next_start])
        if value:
            extracted[field_name] = value
    return extracted


def build_task_context_contract(text: str | None) -> dict[str, Any]:
    raw = str(text or "").strip()
    lower = raw.lower()
    extracted = _extract_task_context_fields(raw)
    present = {
        name: bool(extracted.get(name)) or any(token in lower or token in raw for token in tokens)
        for name, tokens in _TASK_CONTEXT_MARKERS.items()
    }
    missing = [name for name, ok in present.items() if not ok]
    return {
        "has_context": bool(raw),
        "present": present,
        "missing": missing,
        "acceptance_ready": bool(raw) and present["goal"] and present["success_criteria"] and present["evidence"],
        "parsed": {
            "goal": extracted.get("goal", ""),
            "success_criteria": extracted.get("success_criteria", ""),
            "evidence": extracted.get("evidence", ""),
            "non_goals": _split_task_items(extracted.get("non_goals", ""), max_items=4),
            "risk": _split_task_items(extracted.get("risk", ""), max_items=4),
        },
    }


def _load_session_context_blocks() -> dict[str, list[str]]:
    text = _safe_read_text(_SESSION_CONTEXT_FILE)
    result = {"decisions": [], "unfinished": [], "architecture": []}
    if not text:
        return result

    section = ""
    for line in text.splitlines():
        stripped = line.strip()
        if "近期关键决策" in stripped:
            section = "decisions"
            continue
        if "未解决问题" in stripped or "待办事项" in stripped:
            section = "unfinished"
            continue
        if "架构变更" in stripped or "重要结论" in stripped:
            section = "architecture"
            continue
        m = re.match(r"^\d+\.\s*(.+)$", stripped)
        if m and section:
            result[section].append(m.group(1).strip())
    return result


def _load_latest_short_memory(limit: int = 3) -> list[str]:
    if not _SESSION_DIR.exists():
        return []
    cands = sorted(
        [p for p in _SESSION_DIR.glob("20*.md") if "_archive" not in p.name],
        key=lambda p: p.name,
        reverse=True,
    )[: max(1, limit)]
    entries: list[str] = []
    for p in cands:
        try:
            for line in p.read_text(encoding="utf-8").splitlines():
                if not line.startswith("|"):
                    continue
                cols = [col.strip() for col in line.split("|")]
                if len(cols) < 4 or cols[1] in {"时间", "---"}:
                    continue
                summary = cols[2] if len(cols) > 2 else ""
                if summary and summary not in entries:
                    entries.append(summary)
                if len(entries) >= 8:
                    return entries
        except OSError:
            continue
    return entries


def load_capability_pressure() -> dict[str, Any]:
    manifest = _safe_read_json(_MANIFEST_FILE) or {}
    dims = manifest.get("dimensions") or {}
    low_dimensions: list[dict[str, Any]] = []
    weak_capabilities: list[str] = []
    for dim_id, dim in dims.items():
        if not isinstance(dim, dict):
            continue
        score = dim.get("score") or {}
        total = score.get("total")
        if total is not None and float(total) < 3.5:
            low_dimensions.append({"dimension_id": dim_id, "total": float(total)})
        for line in list(dim.get("score_detail_lines") or []):
            if "T3=0" in str(line):
                weak_capabilities.append(str(line).split(":")[0])
    broken_edges = 0
    for edge in list((manifest.get("connectivity_graph") or {}).get("edges") or []):
        if isinstance(edge, dict) and (edge.get("verified") is False or edge.get("status") == "broken"):
            broken_edges += 1
    pressure_level = "low"
    if broken_edges > 0 or len(low_dimensions) >= 2:
        pressure_level = "high"
    elif low_dimensions or weak_capabilities:
        pressure_level = "medium"
    return {
        "pressure_level": pressure_level,
        "low_dimensions": low_dimensions[:6],
        "weak_capabilities": weak_capabilities[:6],
        "broken_edges_count": broken_edges,
    }


def _collect_failure_source_texts(
    *,
    session_blocks: dict[str, list[str]],
    short_memory: Iterable[str],
    task_context: str,
) -> list[str]:
    texts = []
    texts.extend(session_blocks.get("unfinished") or [])
    texts.extend(session_blocks.get("architecture") or [])
    texts.extend(list(short_memory))
    if task_context:
        texts.append(task_context)
    return texts


def build_continuity_contract(
    *,
    state_snapshot: dict[str, Any] | None = None,
    task_context: str | None = None,
) -> dict[str, Any]:
    state_snapshot = dict(state_snapshot or {})
    task_context = str(task_context or state_snapshot.get("task_context") or "").strip()
    session_blocks = _load_session_context_blocks()
    short_memory = _load_latest_short_memory()
    capability_pressure = load_capability_pressure()
    failure_taxonomy = classify_failure_taxonomy(
        _collect_failure_source_texts(
            session_blocks=session_blocks,
            short_memory=short_memory,
            task_context=task_context,
        )
    )
    biases = derive_carry_forward_bias(
        failure_taxonomy.get("labels") or [],
        pressure_level=str(capability_pressure.get("pressure_level") or ""),
    )
    specialist_updates = derive_specialist_default_updates(failure_taxonomy.get("labels") or [])
    task_contract = build_task_context_contract(task_context)
    return {
        "_type": "continuity_contract",
        "schema_version": "continuity-contract.v1",
        "what_happened": short_memory[:5],
        "why_decided": (session_blocks.get("decisions") or [])[:4],
        "open_loops": (session_blocks.get("unfinished") or [])[:4],
        "architecture_shifts": (session_blocks.get("architecture") or [])[:3],
        "failure_taxonomy": failure_taxonomy,
        "capability_pressure": capability_pressure,
        "carry_forward_bias": biases,
        "specialist_default_updates": specialist_updates,
        "task_contract": task_contract,
        "recall_ready": bool(short_memory or session_blocks.get("decisions") or state_snapshot.get("prior_trace_id")),
        "source_refs": [
            ".cursor/rules/session-context.mdc",
            "docs/_cursor_session",
            "config/capability_manifest.json",
        ],
    }
