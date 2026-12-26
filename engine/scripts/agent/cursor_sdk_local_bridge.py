"""
Local Cursor SDK bridge for SIQQIS_CORE specialists.

This module does not route work by itself. It builds the context pack that
`agent_router.py` has authorized, invokes the local-only TypeScript runner, and
normalizes JSONL events for SIQQIS_CORE trace consumers.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

ROOT = Path(__file__).resolve().parents[2]
RUNNER_DIR = ROOT / "tools" / "cursor_sdk_runner"
RUNNER_ENTRY = RUNNER_DIR / "src" / "local_agent_runner.ts"
CONTEXT_SCHEMA = "local_cursor_sdk_context_pack.v1"
EVENT_SCHEMA = "siqqis_core.sdk_event.v1"
MAX_CONTEXT_BYTES = 64 * 1024

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@dataclass(frozen=True)
class LocalSdkRunConfig:
    agent_id: str
    task: str
    cwd: Path = ROOT
    model: str | None = None
    force: bool = False
    success_criteria: tuple[str, ...] = ()
    non_goals: tuple[str, ...] = ()
    claim_paths: tuple[str, ...] = ()
    archive_scope: Mapping[str, Any] | None = None
    knowledge_governance: Mapping[str, Any] | None = None


def build_context_pack(config: LocalSdkRunConfig) -> dict[str, Any]:
    from scripts.agent.agent_router_registry import AGENT_REGISTRY

    if config.agent_id not in AGENT_REGISTRY:
        raise ValueError(f"Unknown specialist agent_id: {config.agent_id}")

    agent = AGENT_REGISTRY[config.agent_id]
    claim_paths = list(config.claim_paths) or list(agent.get("default_claim_prefixes") or [])
    context_pack = {
        "schema": CONTEXT_SCHEMA,
        "runtime": "local",
        "cwd": str(config.cwd),
        "agent_id": config.agent_id,
        "agent_name": agent.get("name", config.agent_id),
        "agent_self": agent.get("self", config.agent_id),
        "model": config.model,
        "force": config.force,
        "task": config.task,
        "success_criteria": list(config.success_criteria),
        "non_goals": list(config.non_goals),
        "claim_paths": claim_paths,
        "memory_anchors": [
            {
                "path": "data/session_context/active_snapshot.md",
                "summary": "SIQQIS_CORE startup projection; navigation only, not a second truth source.",
            },
            {
                "path": ".cursor/rules/subconscious.mdc",
                "summary": "Current subconscious startup kernel and specialist projection.",
            },
            {
                "path": agent.get("skill_path", ""),
                "summary": "Specialist skill pointer from AGENT_REGISTRY.",
            },
        ],
        "router_contract": {
            "route_authority": "agent_router.py",
            "return_required": True,
            "claim_paths_required": True,
        },
    }
    if config.archive_scope is not None:
        context_pack["archive_scope"] = dict(config.archive_scope)
    if config.knowledge_governance is not None:
        context_pack["knowledge_governance"] = dict(config.knowledge_governance)
    _assert_local_only(context_pack)
    _assert_context_budget(context_pack)
    return context_pack


def runner_command(context_path: Path, *, node_runner: str = "npx") -> list[str]:
    executable = "npx.cmd" if os.name == "nt" and node_runner == "npx" else node_runner
    return [
        executable,
        "tsx",
        str(RUNNER_ENTRY),
        "--context",
        str(context_path),
    ]


def run_local_sdk(config: LocalSdkRunConfig) -> list[dict[str, Any]]:
    context_pack = build_context_pack(config)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".json", delete=False) as handle:
        json.dump(context_pack, handle, ensure_ascii=False, indent=2)
        context_path = Path(handle.name)

    try:
        process = subprocess.Popen(
            runner_command(context_path),
            cwd=str(RUNNER_DIR),
            env=os.environ.copy(),
            text=True,
            encoding="utf-8",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert process.stdout is not None
        events = list(iter_jsonl_events(process.stdout))
        stderr = process.stderr.read() if process.stderr else ""
        exit_code = process.wait()
        if exit_code != 0:
            events.append(
                {
                    "schema": EVENT_SCHEMA,
                    "type": "error",
                    "payload": {
                        "message": f"local Cursor SDK runner failed with exit code {exit_code}",
                        "stderr": stderr[-2000:],
                    },
                }
            )
        return events
    finally:
        context_path.unlink(missing_ok=True)


def iter_jsonl_events(lines: Iterable[str]) -> Iterable[dict[str, Any]]:
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        try:
            event = json.loads(stripped)
        except json.JSONDecodeError:
            yield {
                "schema": EVENT_SCHEMA,
                "type": "error",
                "payload": {"message": "runner emitted non-json line", "line": stripped[:500]},
            }
            continue

        if event.get("schema") != EVENT_SCHEMA:
            yield {
                "schema": EVENT_SCHEMA,
                "type": "error",
                "payload": {"message": "unexpected event schema", "event": event},
            }
            continue
        yield event


def _assert_local_only(context_pack: dict[str, Any]) -> None:
    if context_pack.get("runtime") != "local":
        raise ValueError("Only local Cursor SDK runtime is allowed.")


def _assert_context_budget(context_pack: dict[str, Any]) -> None:
    encoded = json.dumps(context_pack, ensure_ascii=False).encode("utf-8")
    if len(encoded) > MAX_CONTEXT_BYTES:
        raise ValueError(f"Context pack is too large: {len(encoded)} bytes > {MAX_CONTEXT_BYTES}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a local Cursor SDK specialist.")
    parser.add_argument("--agent", required=True, dest="agent_id")
    parser.add_argument("--task", required=True)
    parser.add_argument("--cwd", default=str(ROOT))
    parser.add_argument("--model", default=None)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--success-criteria", action="append", default=[])
    parser.add_argument("--non-goal", action="append", default=[])
    parser.add_argument("--claim-path", action="append", default=[])
    parser.add_argument(
        "--archive-scope-json", default="", help="Optional Shiliao archive scope JSON for local-only desk tasks."
    )
    parser.add_argument("--knowledge-governance-json", default="", help="Optional Shiliao knowledge governance JSON.")
    parser.add_argument("--dry-run", action="store_true", help="Print context pack only.")
    args = parser.parse_args(argv)
    archive_scope = json.loads(args.archive_scope_json) if args.archive_scope_json else None
    knowledge_governance = json.loads(args.knowledge_governance_json) if args.knowledge_governance_json else None

    config = LocalSdkRunConfig(
        agent_id=args.agent_id,
        task=args.task,
        cwd=Path(args.cwd).resolve(),
        model=args.model,
        force=args.force,
        success_criteria=tuple(args.success_criteria),
        non_goals=tuple(args.non_goal),
        claim_paths=tuple(args.claim_path),
        archive_scope=archive_scope,
        knowledge_governance=knowledge_governance,
    )

    if args.dry_run:
        print(json.dumps(build_context_pack(config), ensure_ascii=False, indent=2))
        return 0

    for event in run_local_sdk(config):
        print(json.dumps(event, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
