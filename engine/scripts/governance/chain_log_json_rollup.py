"""
chain_logs JSONL 结构化聚类（Wave 70 · T4c）。

对 data/chain_logs 近 N 天 mtime 文件逐行 json.loads，统计 phase / status / recommended_chain / agent_id。
可选排除 interrupted + force_returned 噪声行。

供 chain_log_activity_scan --parse-json 与 weekly_capability_gap_report 复用。
"""

from __future__ import annotations

import json
import time
from collections import Counter
from pathlib import Path
from typing import Any


def _extra_dict(obj: dict[str, Any]) -> dict[str, Any]:
    extra = obj.get("extra")
    return dict(extra) if isinstance(extra, dict) else {}


def _chain_decision_dict(obj: dict[str, Any]) -> dict[str, Any]:
    extra = _extra_dict(obj)
    chain_decision = extra.get("chain_decision")
    return dict(chain_decision) if isinstance(chain_decision, dict) else {}


def _recommended_chain(obj: dict[str, Any]) -> str:
    extra = _extra_dict(obj)
    cd = extra.get("chain_decision")
    if isinstance(cd, dict):
        rc = cd.get("recommended_chain")
        if rc:
            return str(rc)
    sd = extra.get("specialist_decision")
    if isinstance(sd, dict):
        rc = sd.get("recommended_chain")
        if rc:
            return str(rc)
    rc = obj.get("recommended_chain")
    return str(rc) if rc else ""


def _failure_taxonomy(obj: dict[str, Any]) -> str:
    chain_decision = _chain_decision_dict(obj)
    failure = chain_decision.get("failure_taxonomy")
    if isinstance(failure, dict) and failure.get("primary"):
        return str(failure.get("primary"))
    if isinstance(failure, str) and failure:
        return failure
    summary = obj.get("summary")
    if isinstance(summary, dict):
        failure = summary.get("failure_taxonomy")
        if failure:
            return str(failure)
    return ""


def _capability_pressure(obj: dict[str, Any]) -> str:
    chain_decision = _chain_decision_dict(obj)
    pressure = chain_decision.get("capability_pressure")
    if isinstance(pressure, dict) and pressure.get("pressure_level"):
        return str(pressure.get("pressure_level"))
    summary = obj.get("summary")
    if isinstance(summary, dict):
        pressure = summary.get("capability_pressure")
        if pressure:
            return str(pressure)
    return ""


def _task_contract_ready(obj: dict[str, Any]) -> str:
    chain_decision = _chain_decision_dict(obj)
    task_contract = chain_decision.get("task_contract")
    if isinstance(task_contract, dict):
        ready = task_contract.get("acceptance_ready")
        if ready is True:
            return "ready"
        if ready is False:
            return "incomplete"
    return ""


def _is_noise_row(obj: dict[str, Any]) -> bool:
    if obj.get("phase") == "interrupted":
        return True
    if obj.get("status") == "force_returned":
        return True
    return False


def rollup_chain_logs(
    base: Path,
    days: int,
    *,
    exclude_noise: bool = True,
    top_n: int = 15,
) -> dict[str, Any]:
    chain = base / "data" / "chain_logs"
    if not chain.exists():
        return {
            "present": False,
            "files_scanned": 0,
            "lines_total": 0,
            "lines_json_ok": 0,
            "lines_json_fail": 0,
            "lines_used": 0,
            "phase_top": [],
            "status_top": [],
            "recommended_chain_top": [],
            "agent_id_top": [],
            "failure_taxonomy_top": [],
            "capability_pressure_top": [],
            "task_contract_top": [],
            "days": days,
            "exclude_noise": exclude_noise,
        }

    cutoff = time.time() - max(days, 1) * 86400
    files = [f for f in chain.glob("*.jsonl") if f.stat().st_mtime >= cutoff]

    phase_c: Counter[str] = Counter()
    status_c: Counter[str] = Counter()
    chain_c: Counter[str] = Counter()
    agent_c: Counter[str] = Counter()
    failure_c: Counter[str] = Counter()
    pressure_c: Counter[str] = Counter()
    task_contract_c: Counter[str] = Counter()

    lines_total = json_ok = json_fail = used = 0

    for fp in files:
        try:
            raw = fp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            lines_total += 1
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                json_fail += 1
                continue
            if not isinstance(obj, dict):
                json_fail += 1
                continue
            json_ok += 1
            if exclude_noise and _is_noise_row(obj):
                continue
            used += 1
            ph = obj.get("phase")
            phase_c[str(ph) if ph is not None else ""] += 1
            st = obj.get("status")
            status_c[str(st) if st is not None else ""] += 1
            ag = obj.get("agent_id")
            agent_c[str(ag) if ag is not None else ""] += 1
            rc = _recommended_chain(obj)
            if rc:
                chain_c[rc] += 1
            else:
                chain_c[""] += 1
            failure = _failure_taxonomy(obj)
            if failure:
                failure_c[failure] += 1
            pressure = _capability_pressure(obj)
            if pressure:
                pressure_c[pressure] += 1
            task_contract = _task_contract_ready(obj)
            if task_contract:
                task_contract_c[task_contract] += 1

    def top(counter: Counter[str]) -> list[list[Any]]:
        return [[k, v] for k, v in counter.most_common(top_n)]

    return {
        "present": True,
        "files_scanned": len(files),
        "lines_total": lines_total,
        "lines_json_ok": json_ok,
        "lines_json_fail": json_fail,
        "lines_used": used,
        "phase_top": top(phase_c),
        "status_top": top(status_c),
        "recommended_chain_top": top(chain_c),
        "agent_id_top": top(agent_c),
        "failure_taxonomy_top": top(failure_c),
        "capability_pressure_top": top(pressure_c),
        "task_contract_top": top(task_contract_c),
        "days": days,
        "exclude_noise": exclude_noise,
    }
