#!/usr/bin/env python3
"""横向扫描 SIQQIS_CORE/治理相关落盘数据的「逻辑时间」与文件 mtime，用于判断是否为共因停滞。

不依赖 API 进程 cwd；适合 6D/硅炁「多路数据同时停更」时的只读取证。

Usage:
  python scripts/governance/siqqis_core_kernel_freshness_scan.py
  python scripts/governance/siqqis_core_kernel_freshness_scan.py --json
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from utils.governance_metrics import (
    GOVERNANCE_METRICS_HISTORY_FILE,
    LEGACY_METRICS_HISTORY_FILE,
    RUNTIME_METRICS_HISTORY_FILE,
    read_governance_metrics_tail,
    read_runtime_metrics_tail,
)

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from services.runtime_supervisor import runtime_health_path


def _iso_mtime(path: Path) -> str:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except OSError:
        return ""


def _json_ts(obj: Any, keys: tuple[str, ...]) -> str:
    if not isinstance(obj, dict):
        return ""
    for k in keys:
        v = obj.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()[:32]
    return ""


def _tail_jsonl_ts(path: Path, *, max_lines: int = 4000) -> str:
    """取 jsonl 最后一行可解析 JSON 中的 ts 字段（若存在）。"""
    if not path.is_file():
        return ""
    try:
        raw = path.read_bytes()
    except OSError:
        return ""
    if not raw.strip():
        return ""
    lines = raw.splitlines()
    for line in reversed(lines[-max_lines:]):
        if not line.strip():
            continue
        try:
            obj = json.loads(line.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            continue
        ts = obj.get("ts") if isinstance(obj, dict) else None
        if isinstance(ts, str) and ts.strip():
            return ts.strip()[:32]
    return ""


def _max_chain_log_ts(chain_dir: Path) -> tuple[str, str]:
    best_ts = ""
    best_file = ""
    if not chain_dir.is_dir():
        return best_file, best_ts
    for f in chain_dir.glob("*.jsonl"):
        try:
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                ts = obj.get("ts") if isinstance(obj, dict) else None
                if isinstance(ts, str) and ts and ts > best_ts:
                    best_ts = ts
                    best_file = f.name
        except OSError:
            continue
    return best_file, best_ts


def collect_rows() -> list[dict[str, Any]]:
    base = _ROOT
    rows: list[dict[str, Any]] = []

    def add(
        label: str,
        path: Path,
        *,
        logical: str = "",
        note: str = "",
        source_kind: str = "",
        schema_kind: str = "",
    ) -> None:
        p = base / path if not path.is_absolute() else path
        row: dict[str, Any] = {
            "label": label,
            "path": str(p.relative_to(base)) if p.is_file() or p.is_dir() else str(path),
            "mtime_utc": _iso_mtime(p) if p.exists() else "",
            "logical_time": logical,
            "note": note,
            "source_kind": source_kind,
            "schema_kind": schema_kind,
        }
        rows.append(row)

    # chain_logs：全库最大 ts（与硅炁 audit 语义一致）
    cf, cts = _max_chain_log_ts(base / "data" / "chain_logs")
    add(
        "chain_logs(max_ts)",
        Path("data/chain_logs"),
        logical=cts,
        note=f"file_hint={cf}" if cf else "",
        source_kind="jsonl_tail_max_ts",
        schema_kind="route_return_chain",
    )

    # 会话漏斗投影（硅炁 session-memory）
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    sess = base / "docs" / "_cursor_session" / f"{today}.md"
    logical_sess = ""
    if sess.is_file():
        for line in sess.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line.startswith("|") and not line.startswith("|时间") and not line.startswith("|---"):
                parts = [p.strip() for p in line.split("|") if p.strip()]
                if parts:
                    logical_sess = f"last_row_time={parts[0]}"
    add(
        "session_memory_table",
        Path(f"docs/_cursor_session/{today}.md"),
        logical=logical_sess,
        source_kind="markdown_table_last_row",
        schema_kind="session_memory_projection",
    )

    # 潜意识 / 心跳
    for rel, keys in (
        ("data/king_evolution/subconscious_runtime.json", ("updated_at",)),
        ("data/king_evolution/heartbeat.json", ("timestamp",)),
        # ADR-0380 W2：退役 main_service_heartbeat.json 探针 —— 全仓 0 写者，探它=探空气
        ("data/cognitive_distill/_subconscious_cache.json", ("updated_at", "ts")),
        ("data/context_cache/cognitive_brief.json", ("updated_at", "generated_at", "ts")),
        ("data/governance/latest_check.json", ("timestamp",)),
    ):
        p = base / rel
        logical = ""
        if p.is_file():
            try:
                obj = json.loads(p.read_text(encoding="utf-8"))
                logical = _json_ts(obj, keys)
            except (OSError, json.JSONDecodeError):
                pass
        add(rel.split("/")[-1], Path(rel), logical=logical, source_kind="json_field", schema_kind="single_json")

    # 大 jsonl：尾部 ts
    for rel in ("data/model_usage_unified.jsonl", "data/thinking_breadcrumbs.jsonl"):
        p = base / rel
        lt = _tail_jsonl_ts(p) if p.is_file() else ""
        add(rel.replace("/", "_"), Path(rel), logical=lt or "", source_kind="jsonl_tail_ts", schema_kind="event_stream")

    runtime_tail = read_runtime_metrics_tail(max_lines=1)
    runtime_ts = runtime_tail[0].get("ts", "") if runtime_tail else ""
    add(
        "runtime_metrics_history",
        RUNTIME_METRICS_HISTORY_FILE.relative_to(base),
        logical=runtime_ts,
        source_kind="jsonl_tail_ts",
        schema_kind="runtime_metrics_v2",
    )

    governance_tail = read_governance_metrics_tail(max_lines=1)
    governance_ts = governance_tail[0].get("ts", "") if governance_tail else ""
    add(
        "governance_metrics_history",
        GOVERNANCE_METRICS_HISTORY_FILE.relative_to(base),
        logical=governance_ts,
        source_kind="jsonl_tail_ts",
        schema_kind="governance_metrics_v2",
    )
    add(
        "legacy_metrics_history",
        LEGACY_METRICS_HISTORY_FILE.relative_to(base),
        logical=_tail_jsonl_ts(LEGACY_METRICS_HISTORY_FILE) if LEGACY_METRICS_HISTORY_FILE.is_file() else "",
        source_kind="jsonl_tail_ts",
        schema_kind="mixed_or_legacy",
    )

    # runtime 心跳样例
    rh = base / "data" / "runtime_health"
    if rh.is_dir():
        for name, p in (
            (
                "health_monitor_heartbeat_main_api_8000.json",
                runtime_health_path("health_monitor_heartbeat.json", profile="main_api_8000", scoped=True),
            ),
            (
                "background_scheduler_heartbeat_main_api_8000.json",
                runtime_health_path("background_scheduler_heartbeat.json", profile="main_api_8000", scoped=True),
            ),
            ("startup_phase_main_api_8000.json", rh / "startup_phase_main_api_8000.json"),
        ):
            logical = ""
            if p.is_file():
                try:
                    obj = json.loads(p.read_text(encoding="utf-8"))
                    logical = _json_ts(obj, ("timestamp", "ts", "last_report_timestamp"))
                except (OSError, json.JSONDecodeError):
                    pass
            add(
                f"runtime_health/{name}",
                Path(f"data/runtime_health/{name}"),
                logical=logical,
                source_kind="json_field",
                schema_kind="runtime_heartbeat",
            )

    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description="SIQQIS_CORE kernel freshness scan")
    ap.add_argument("--json", action="store_true", help="print JSON only")
    args = ap.parse_args()
    rows = collect_rows()
    if args.json:
        print(json.dumps({"ok": True, "rows": rows}, ensure_ascii=False, indent=2))
        return 0
    print("label | mtime_utc | logical_time | source_kind | schema_kind | path")
    print("---|---|---|---|---|---")
    for r in rows:
        print(
            f"{r['label']} | {r.get('mtime_utc','')} | {r.get('logical_time','')} | {r.get('source_kind','')} | {r.get('schema_kind','')} | {r.get('path','')}"
            + (f" | {r['note']}" if r.get("note") else "")
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
