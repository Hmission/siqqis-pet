"""Generate an SIQQIS_CORE/Cursor context cost report.

The report is evidence-only: it estimates token-bearing surfaces from local
files and runtime packets without calling an LLM.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent.parent
MANIFEST_PATH = BASE_DIR / "config" / "context_bootstrap_manifest.json"
REPORT_DIR = BASE_DIR / "data" / "governance" / "context_cost_report"
SESSION_RUNTIME_DIR = BASE_DIR / "data" / "session_runtime"
LOGS_DIR = BASE_DIR / "logs"


def estimate_tokens(text: str) -> int:
    """Rough token estimate aligned with scripts.agent.memory_bus."""
    if not text:
        return 0
    cn = sum(1 for char in text if "\u4e00" <= char <= "\u9fff")
    en = len(text) - cn
    return int(cn / 1.5 + en / 4)


def _read_json(path: Path) -> dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _read_jsonl_last(path: Path) -> dict[str, Any]:
    try:
        if not path.exists():
            return {}
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        for line in reversed(lines):
            line = line.strip()
            if line:
                return json.loads(line)
    except Exception:
        return {}
    return {}


def _rel(path: Path) -> str:
    try:
        return str(path.relative_to(BASE_DIR)).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


def _file_tokens(path_text: str) -> dict[str, Any]:
    path = BASE_DIR / path_text
    if not path.exists():
        return {"path": path_text, "exists": False, "tokens": 0}
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        text = ""
    return {
        "path": path_text,
        "exists": True,
        "bytes": path.stat().st_size,
        "tokens": estimate_tokens(text),
    }


def _latest_packet(kind: str, session_id: str | None = None) -> tuple[Path | None, dict[str, Any]]:
    candidates: list[Path] = []
    roots = [SESSION_RUNTIME_DIR / session_id] if session_id else []
    roots.append(SESSION_RUNTIME_DIR)
    for root in roots:
        if not root.exists():
            continue
        if root.is_dir() and root.name == "session_runtime":
            candidates.extend(root.glob(f"*/{kind}_full_packet*.json"))
        else:
            candidates.extend(root.glob(f"{kind}_full_packet*.json"))
    if not candidates:
        return None, {}
    path = max(candidates, key=lambda item: item.stat().st_mtime)
    return path, _read_json(path)


def _packet_summary(kind: str, session_id: str | None = None) -> dict[str, Any]:
    path, packet = _latest_packet(kind, session_id=session_id)
    if not path:
        return {"kind": kind, "found": False, "tokens": 0}
    text = json.dumps(packet, ensure_ascii=False)
    return {
        "kind": kind,
        "found": True,
        "path": _rel(path),
        "tokens": estimate_tokens(text),
        "stdout_mode": packet.get("stdout_mode", "full_packet_file"),
        "brief_available": bool(packet.get("brief") or packet.get("execution_guard")),
        "memory_bus_tokens": (packet.get("memory_bus") or {}).get("total_tokens", 0),
    }


def _manifest_rule_summary(manifest: dict[str, Any]) -> dict[str, Any]:
    layers = manifest.get("cursor_rule_layers") or {}
    core = list(layers.get("core_always_apply") or [])
    pointers = list(layers.get("startup_pointers") or [])
    optional_groups = layers.get("on_demand_rule_groups") or {}
    core_files = [_file_tokens(path) for path in core]
    pointer_files = [_file_tokens(path) for path in pointers]
    optional_count = sum(len(v) for v in optional_groups.values() if isinstance(v, list))
    return {
        "core_count": len(core),
        "max_core_rules": layers.get("max_core_rules", 0),
        "core_tokens": sum(item.get("tokens", 0) for item in core_files),
        "core_files": core_files,
        "startup_pointer_count": len(pointers),
        "startup_pointer_tokens_if_injected": sum(item.get("tokens", 0) for item in pointer_files),
        "optional_group_count": len(optional_groups),
        "optional_rule_count": optional_count,
    }


def _host_contract_summary(manifest: dict[str, Any]) -> dict[str, Any]:
    contract = manifest.get("cursor_host_contract") or {}
    agents_path = str(contract.get("agents_md") or "AGENTS.md")
    file_info = _file_tokens(agents_path)
    path = BASE_DIR / agents_path
    line_count = 0
    if path.exists():
        try:
            line_count = len(path.read_text(encoding="utf-8", errors="replace").splitlines())
        except Exception:
            line_count = 0
    return {
        "mode": contract.get("mode", "unknown"),
        "agents_md": agents_path,
        "tokens": file_info.get("tokens", 0),
        "bytes": file_info.get("bytes", 0),
        "line_count": line_count,
        "max_lines": int(contract.get("max_lines") or 0),
        "verifier": contract.get("verifier", ""),
        "generator": contract.get("generator", ""),
    }


def _memory_index_summary(manifest: dict[str, Any]) -> dict[str, Any]:
    """Read-only audit of the host-injected memory index (see memory_index_budget)."""
    try:
        if str(BASE_DIR) not in sys.path:
            sys.path.insert(0, str(BASE_DIR))
        from scripts.governance import memory_index_budget as mib

        section = manifest.get("qoder_memory_index") or {}
        scope = str(section.get("scope") or "project")
        result = mib.audit(mib.resolve_root(scope=scope))
    except Exception as exc:  # audit must never break the cost report
        return {"status": "UNKNOWN", "reason": "audit_unavailable", "error": str(exc)}
    if result.get("status") == "UNKNOWN":
        return result
    bytes_info = result["bytes"]
    counts = result["counts"]
    return {
        "status": result["status"],
        "root": result.get("root", ""),
        "budget": result.get("budget", {}),
        "raw_bytes": bytes_info["raw"],
        "normalized_bytes": bytes_info["normalized"],
        "over_budget_by": bytes_info["over_budget_by"],
        "over_host_limit_by": bytes_info["over_host_limit_by"],
        "index_links": counts["index_links"],
        "files_on_disk": counts["files_on_disk"],
        "orphan": counts["orphan"],
        "dangling": counts["dangling"],
        "duplicate_links": counts["duplicate_links"],
        "visible_lines_within_host_limit": counts.get("visible_lines_within_host_limit"),
        "truncated_entries": counts.get("truncated_entries"),
        "index_last_write": result.get("index_last_write"),
        "orphan_rate": (result.get("coverage") or {}).get("orphan_rate"),
        "orphan_by_type": result.get("orphan_breakdown", {}).get("by_type", {}),
        "sampled_at": result.get("sampled_at", ""),
    }


def build_context_cost_report(session_id: str | None = None) -> dict[str, Any]:
    manifest = _read_json(MANIFEST_PATH)
    cursor_injection = manifest.get("cursor_injection") or {}
    env_var = str(cursor_injection.get("env_var") or "SIQQIS_CURSOR_CONTEXT_INJECTION")
    injection_mode = os.environ.get(env_var) or cursor_injection.get("default_mode") or "off"
    gate_packet = _packet_summary("gate", session_id=session_id)
    return_packet = _packet_summary("return", session_id=session_id)
    memory_last = _read_jsonl_last(LOGS_DIR / "memory_bus.jsonl")
    memory_budget = memory_last.get("budget_policy") or {}

    sources = {
        "cursor_host_contract": _host_contract_summary(manifest),
        "cursor_hook_injection": {
            "mode": injection_mode,
            "tokens": (
                0 if injection_mode == "off" else estimate_tokens(str(cursor_injection.get("minimal_message", "")))
            ),
            "env_var": env_var,
        },
        "rule_layers": _manifest_rule_summary(manifest),
        "router_stdout": {
            "gate_full_packet": gate_packet,
            "return_full_packet": return_packet,
        },
        "memory_bus": {
            "latest_log_found": bool(memory_last),
            "trace_id": memory_last.get("trace_id", ""),
            "env": memory_last.get("env", ""),
            "visible_tokens": memory_last.get("total_tokens", 0),
            "raw_total_tokens": memory_last.get("raw_total_tokens", memory_last.get("total_tokens", 0)),
            "storage_only_tokens": memory_last.get("storage_only_tokens", 0),
            "budget": memory_last.get("budget", 0),
            "cap_applied": bool(memory_budget.get("cap_applied", False)),
            "trimmed_dimensions": memory_budget.get("trimmed_dimensions", []),
        },
        "qoder_memory_index": _memory_index_summary(manifest),
    }

    cursor_visible_estimate = (
        int(sources["cursor_host_contract"]["tokens"])
        + int(sources["cursor_hook_injection"]["tokens"])
        + int(sources["rule_layers"]["core_tokens"])
        + int(gate_packet.get("tokens", 0))
        + int(return_packet.get("tokens", 0))
        + int(sources["memory_bus"]["visible_tokens"] or 0)
    )
    return {
        "schema_version": "context-cost-report.v1",
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "session_id": session_id or "",
        "manifest": _rel(MANIFEST_PATH),
        "cursor_visible_estimated_tokens": cursor_visible_estimate,
        "sources": sources,
        "risk_flags": [
            flag
            for flag, enabled in {
                "cursor_injection_enabled": injection_mode != "off",
                "core_rule_count_exceeds_policy": sources["rule_layers"]["core_count"]
                > sources["rule_layers"]["max_core_rules"],
                "agents_md_exceeds_policy": (
                    sources["cursor_host_contract"]["max_lines"]
                    and sources["cursor_host_contract"]["line_count"] > sources["cursor_host_contract"]["max_lines"]
                ),
                "memory_bus_over_budget": (
                    sources["memory_bus"]["budget"]
                    and sources["memory_bus"]["visible_tokens"] > sources["memory_bus"]["budget"]
                ),
                "qoder_memory_index_over_budget": sources["qoder_memory_index"].get("status")
                in ("OVER_BUDGET", "PROTECTED_OVER_BUDGET"),
                "qoder_memory_index_unavailable": sources["qoder_memory_index"].get("status") == "UNKNOWN",
                "qoder_memory_index_truncated": (sources["qoder_memory_index"].get("truncated_entries") or 0) > 0,
            }.items()
            if enabled
        ],
    }


def persist_report(report: dict[str, Any]) -> Path:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    latest = REPORT_DIR / "latest.json"
    latest.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    history = REPORT_DIR / "history.jsonl"
    with history.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(report, ensure_ascii=False) + "\n")
    return latest


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate context cost report")
    parser.add_argument("--session-id", default=os.environ.get("DWS_SESSION", ""), help="Session id to inspect")
    parser.add_argument("--write", action="store_true", help="Write latest/history report under data/governance")
    parser.add_argument("--json", action="store_true", help="Print full JSON")
    args = parser.parse_args()

    report = build_context_cost_report(session_id=args.session_id or None)
    if args.write:
        report["report_path"] = _rel(persist_report(report))
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(
            "context_cost_report "
            f"tokens={report['cursor_visible_estimated_tokens']} "
            f"risks={len(report['risk_flags'])} "
            f"session={report.get('session_id') or '-'}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
