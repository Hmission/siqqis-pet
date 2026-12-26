"""星图证据面 · 只读探针执行 / probe artifact 装载 / evidence health。

W6a（2026-11-26）从 `starmap_query.py` 拆出：query 保留 CLI 与汇总（结构分 +
证据分并列），本模块持有证据语义的唯一实现：

- `SAFE_PROBE_METHODS` / `EXISTENCE_PROBE_METHODS`：可自动执行的只读集合与
  「只证明存在」的集合；`file_exists` 只算 existence，绝不进 liveness。
- `_execute_probes`：只跑安全集合，unsafe/未实现/网络/DB/写探针一律
  NOT_RUN + reason，绝不代跑。
- `_load_probe_execution`：读派生 artifact `data/starmap/probe_execution.json`；
  缺失返回 `(None, None)`，损坏返回 `(None, reason)`，不假装有证据。
- `_compute_evidence_health`：三态证据分（MEASURED/UNKNOWN + NOT_RUN/PARTIAL/
  MEASURED 记账），与结构分独立；`file_exists` 成功只进 existence_only_live。

`starmap_query.py` 通过同名 facade 重导出本模块对象，历史调用方（tests /
governance_packet / session_mind_snapshot）不需要改 import 路径。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

SAFE_PROBE_METHODS = frozenset(
    {
        "file_exists",
        "file_fresh",
        "file_nonempty",
        "file_lines",
        "json_field",
        "glob_count",
        "function_exists",
    }
)
"""evidence-run 允许自动执行的只读探针；不在集合内一律 NOT_RUN(unsafe_method)。"""

EXISTENCE_PROBE_METHODS = frozenset({"file_exists"})
"""只证明「文件存在」的方法：算 existence 证据，绝不进 probe_live。"""

PROBE_EXECUTION_REL = "data/starmap/probe_execution.json"
EVIDENCE_RUN_HINT = "python scripts/governance/starmap_query.py evidence-run"

_EVIDENCE_GAP_PRIORITY = {
    "unsafe_method": 0,
    "probe_not_executed": 1,
    "probe_not_implemented": 2,
    "probe_unknown": 3,
    "probe_not_run": 3,
    "no_probe_declared": 4,
    "missing_711_checks": 5,
}


def _utc_stamp() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _probe_strength(method: str) -> str:
    """file_exists = existence 证据；其余（含未知方法）按 liveness 类证据对待。"""
    return "existence" if method in EXISTENCE_PROBE_METHODS else "liveness"


def _probe_execution_path(root: Path) -> Path:
    return root / "data" / "starmap" / "probe_execution.json"


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    """先写同目录临时文件再 os.replace，避免半截 artifact 被 health 读到。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def _load_probe_execution(root: Path) -> tuple[dict[str, Any] | None, str | None]:
    """读派生 artifact；缺失返回 (None, None)，损坏返回 (None, reason)，绝不假装有证据。"""
    path = _probe_execution_path(root)
    if not path.exists():
        return None, None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"artifact_unreadable: {type(exc).__name__}"
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), dict):
        return None, "artifact_shape_invalid: results 必须是对象"
    return payload, None


def _merge_probe_results(
    nodes: list[dict[str, Any]], artifact: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """把 artifact 的 per-cap 执行结果并进图节点（只读派生，不改 artifacts 本身）。"""
    results = artifact.get("results") if isinstance(artifact, dict) else None
    if not isinstance(results, dict):
        return nodes
    merged: list[dict[str, Any]] = []
    for node in nodes:
        if node.get("kind") == "capability":
            execution = results.get(str(node.get("ref") or ""))
            if isinstance(execution, dict):
                node = {**node, "probe_execution": execution}
        merged.append(node)
    return merged


def _execution_strength(cap: dict[str, Any], execution: dict[str, Any]) -> str:
    strength = execution.get("strength")
    if strength in ("existence", "liveness"):
        return str(strength)
    probe = cap.get("health_probe") if isinstance(cap.get("health_probe"), dict) else {}
    return _probe_strength(str(probe.get("method") or ""))


def _probe_artifact_meta(artifact: dict[str, Any] | None, error: str | None) -> dict[str, Any]:
    return {
        "path": PROBE_EXECUTION_REL,
        "present": isinstance(artifact, dict),
        "generated_at": artifact.get("generated_at") if isinstance(artifact, dict) else None,
        "error": error,
    }


def _collect_unknown_reasons(
    caps: list[dict[str, Any]], probe_artifact: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """每条能力「为什么还是 UNKNOWN」：缺 711 / 缺探针声明 / 未执行 / NOT_RUN / 返回未知。"""
    artifact_present = isinstance(probe_artifact, dict)
    reasons: list[dict[str, Any]] = []
    for cap in caps:
        cap_id = str(cap.get("ref") or "")
        dimension = cap.get("dimension") or cap.get("711_dim")
        base = {"cap_id": cap_id, "dimension": dimension}
        if not isinstance(cap.get("711_checks"), dict):
            reasons.append(
                {
                    **base,
                    "kind": "missing_711_checks",
                    "reason": "711 证据未声明（缺自述/验证记录），不得视为绿灯",
                }
            )
        probe = cap.get("health_probe") if isinstance(cap.get("health_probe"), dict) else {}
        method = probe.get("method")
        if not method:
            reasons.append(
                {**base, "kind": "no_probe_declared", "reason": "能力未声明 health_probe，无可执行证据"}
            )
            continue
        execution = cap.get("probe_execution")
        if not isinstance(execution, dict):
            reasons.append(
                {
                    **base,
                    "kind": "probe_not_executed",
                    "method": method,
                    "reason": (
                        "probe_execution.json 缺该能力记录（尚未运行 evidence-run）"
                        if not artifact_present
                        else "probe_execution.json 缺该能力记录（图与 artifact 不同代）"
                    ),
                }
            )
            continue
        if execution.get("executed") is not True:
            reasons.append(
                {
                    **base,
                    "kind": "probe_not_run",
                    "method": method,
                    "reason": str(execution.get("reason") or "probe_not_run"),
                }
            )
            continue
        if execution.get("healthy") is None:
            reasons.append(
                {
                    **base,
                    "kind": "probe_unknown",
                    "method": method,
                    "reason": str(execution.get("reason") or "探针返回 UNKNOWN"),
                }
            )
    return reasons


_MEMORY_SEMANTIC_CONTRACT: dict[str, dict[str, str]] = {
    "nine_d_memory_store": {
        "owner": "nine_d_memory_bus",
        "lifecycle": "active",
        "activation_state": "active",
        "truth_source": "data/agent_memory/nine_d_memories.json",
    },
    "qoder_memory_bridge": {
        "owner": "nine_d_memory_bus",
        "lifecycle": "dormant",
        "activation_state": "dormant",
        "truth_source": "data/memory_bus_state/qoder_sync.json",
    },
    "qoder_memory_index": {
        "owner": "native",
        "lifecycle": "active",
        "activation_state": "active",
    },
}
_MEMORY_FORBIDDEN_EDGE = frozenset({"qoder_memory_bridge", "qoder_memory_index"})


def _check_memory_semantic_alignment(
    nodes: list[dict[str, Any]], edges: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Known ownership/edge contracts; structural zero-drift must not hide wrong产权。"""
    caps = {
        str(node.get("ref")): node
        for node in nodes
        if node.get("kind") == "capability" and node.get("ref")
    }
    if not any(cap_id in caps for cap_id in _MEMORY_SEMANTIC_CONTRACT):
        return []

    violations: list[dict[str, Any]] = []
    for cap_id, expected in _MEMORY_SEMANTIC_CONTRACT.items():
        node = caps.get(cap_id)
        if node is None:
            violations.append({"kind": "missing_capability", "cap_id": cap_id})
            continue
        for field, wanted in expected.items():
            if node.get(field) != wanted:
                violations.append(
                    {
                        "kind": "field_mismatch",
                        "cap_id": cap_id,
                        "field": field,
                        "expected": wanted,
                        "actual": node.get(field),
                    }
                )
    for edge in edges:
        endpoints = frozenset({str(edge.get("from") or ""), str(edge.get("to") or "")})
        if endpoints == _MEMORY_FORBIDDEN_EDGE:
            violations.append(
                {
                    "kind": "forbidden_edge",
                    "from": edge.get("from"),
                    "to": edge.get("to"),
                    "edge_kind": edge.get("kind"),
                    "reason": "dormant bridge does not own or feed the native memory index",
                }
            )
    return violations


def _compute_evidence_health(
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    probe_artifact: dict[str, Any] | None = None,
    probe_artifact_error: str | None = None,
) -> dict[str, Any]:
    """Evidence health is tri-state and independent from the structural score.

    分母口径（W2a）：`probe_declared` / `probe_executed` / `probe_execution_status`
    都按**可探针能力**（声明了 health_probe.method 的能力）计算，不拿 105 个能力当分母；
    只有当一个探针都没声明时才退回全部能力，并把口径写进 probe_denominator_basis。

    - probe_executed: 真实执行过的能力数（executed=True）
    - probe_execution_status: 记账完整性（每个可探针能力都有处置记录 → MEASURED；
      其中 unsafe/未实现只记 NOT_RUN，不代表证据健康）
    - probe_live: **只**统计 strength=liveness 且 healthy=True；file_exists 的成功
      只进 existence_only_live，绝不抬高 liveness
    - status: 只有「可探针能力全执行 + 全能力 711 已知 + 无语义违规」才 MEASURED
    """
    caps = [node for node in nodes if node.get("kind") == "capability"]
    total = len(caps)
    bound = sum(
        1
        for node in caps
        if node.get("truth_source") and node.get("owner") not in (None, "", "unknown_owner")
    )
    checks_known = sum(isinstance(node.get("711_checks"), dict) for node in caps)
    probeable = [
        node
        for node in caps
        if isinstance(node.get("health_probe"), dict) and node["health_probe"].get("method")
    ]
    records = {
        str(node.get("ref") or ""): node["probe_execution"]
        for node in caps
        if isinstance(node.get("probe_execution"), dict)
    }
    executed = {
        ref: execution for ref, execution in records.items() if execution.get("executed") is True
    }

    probe_live = 0
    liveness_executed = 0
    existence_only_live = 0
    for node in caps:
        execution = records.get(str(node.get("ref") or ""))
        if not isinstance(execution, dict) or execution.get("executed") is not True:
            continue
        if _execution_strength(node, execution) == "existence":
            if execution.get("healthy") is True:
                existence_only_live += 1
            continue
        liveness_executed += 1
        if execution.get("healthy") is True:
            probe_live += 1

    if probeable:
        denominator = len(probeable)
        denominator_basis = "declared_probes"
        probeable_refs = {str(node.get("ref") or "") for node in probeable}
        accounted = sum(1 for ref in probeable_refs if ref in records)
        executed_in_scope = sum(1 for ref in probeable_refs if ref in executed)
    else:
        denominator = total
        denominator_basis = "all_capabilities"
        accounted = len(records)
        executed_in_scope = len(executed)

    if accounted == 0:
        probe_execution_status = "NOT_RUN"
    elif denominator > 0 and accounted >= denominator:
        probe_execution_status = "MEASURED"
    else:
        probe_execution_status = "PARTIAL"

    semantic_violations = _check_memory_semantic_alignment(nodes, edges)
    coverage_complete = denominator > 0 and executed_in_scope >= denominator
    fully_measured = (
        bool(total)
        and coverage_complete
        and checks_known == total
        and not semantic_violations
    )
    liveness_rate = (
        round(probe_live / liveness_executed, 3)
        if coverage_complete and liveness_executed
        else None
    )
    return {
        "status": "MEASURED" if fully_measured else "UNKNOWN",
        "truth_bound": bound,
        "binding_rate": round(bound / total, 3) if total else None,
        "checks_711_known": checks_known,
        "checks_711_unknown": total - checks_known,
        "probeable": len(probeable),
        "probe_declared": len(probeable),
        "probe_denominator": denominator,
        "probe_denominator_basis": denominator_basis,
        "probe_execution_status": probe_execution_status,
        "probe_executed": len(executed),
        "probe_live": probe_live,
        "existence_only_live": existence_only_live,
        "liveness_rate": liveness_rate,
        "unknown_reasons": _collect_unknown_reasons(caps, probe_artifact),
        "probe_execution_artifact": _probe_artifact_meta(probe_artifact, probe_artifact_error),
        "semantic_alignment": {
            "status": "ALIGNED" if not semantic_violations else "VIOLATIONS",
            "violations": semantic_violations,
        },
    }


def _empty_probe_counts() -> dict[str, int]:
    return {"declared": 0, "executed": 0, "healthy": 0, "unhealthy": 0, "unknown": 0, "not_run": 0}


def _summarize_probe_results(results: dict[str, dict[str, Any]], total_caps: int) -> dict[str, Any]:
    by_strength = {"existence": _empty_probe_counts(), "liveness": _empty_probe_counts()}
    by_method: dict[str, dict[str, int]] = {}
    for record in results.values():
        buckets = (
            by_strength[record["strength"]],
            by_method.setdefault(record["method"], _empty_probe_counts()),
        )
        for bucket in buckets:
            bucket["declared"] += 1
            if record["executed"] is True:
                bucket["executed"] += 1
                if record["healthy"] is True:
                    bucket["healthy"] += 1
                elif record["healthy"] is False:
                    bucket["unhealthy"] += 1
                else:
                    bucket["unknown"] += 1
            else:
                bucket["not_run"] += 1
    executed = [record for record in results.values() if record["executed"] is True]
    return {
        "capabilities": total_caps,
        "probeable": len(results),
        "without_probe": total_caps - len(results),
        "executed": len(executed),
        "healthy": sum(1 for record in executed if record["healthy"] is True),
        "unhealthy": sum(1 for record in executed if record["healthy"] is False),
        "unknown": sum(1 for record in executed if record["healthy"] is None),
        "not_run": sum(1 for record in results.values() if record["executed"] is not True),
        "by_strength": by_strength,
        "by_method": dict(sorted(by_method.items())),
    }


def _execute_probes(nodes: list[dict[str, Any]]) -> dict[str, Any]:
    """只读探针执行器：安全集合才真跑，其余记 NOT_RUN + reason，绝不代跑有副作用探针。"""
    from scripts.agent import health_probes

    caps = [node for node in nodes if node.get("kind") == "capability"]
    results: dict[str, dict[str, Any]] = {}
    for cap in caps:
        cap_id = str(cap.get("ref") or "")
        probe = cap.get("health_probe") if isinstance(cap.get("health_probe"), dict) else {}
        method = probe.get("method")
        if not cap_id or not method:
            continue
        method = str(method)
        record: dict[str, Any] = {
            "method": method,
            "strength": _probe_strength(method),
            "declared": dict(probe),
            "executed": False,
            "healthy": None,
            "status": "NOT_RUN",
            "reason": None,
            "error": None,
            "checked_at": None,
        }
        if method not in SAFE_PROBE_METHODS:
            record["reason"] = "unsafe_method"
        elif method not in getattr(health_probes, "PROBE_REGISTRY", {}):
            record["reason"] = "probe_not_implemented"
        else:
            record["executed"] = True
            record["checked_at"] = _utc_stamp()
            try:
                observed = health_probes.run_probe(dict(probe))
            except Exception as exc:  # noqa: BLE001 - 记录错误证据，不吞成健康
                record["status"] = "UNKNOWN"
                record["reason"] = "probe_error"
                record["error"] = f"{type(exc).__name__}: {exc}"[:200]
            else:
                healthy = observed if isinstance(observed, bool) else None
                record["healthy"] = healthy
                if healthy is None:
                    record["status"] = "UNKNOWN"
                    record["reason"] = "probe_returned_unknown"
                else:
                    record["status"] = "MEASURED"
        results[cap_id] = record
    return {
        "generated_at": _utc_stamp(),
        "probe_base_dir": str(getattr(health_probes, "BASE_DIR", "")),
        "results": results,
        "summary": _summarize_probe_results(results, len(caps)),
    }


def _implemented_probe_methods() -> frozenset[str] | None:
    """PROBE_REGISTRY 已实现的方法；导入/形状异常返回 None（保守：不给执行提示）。"""
    try:
        from scripts.agent import health_probes
    except Exception:  # noqa: BLE001 - 拿不到注册表就不许承诺「可执行」
        return None
    registry = getattr(health_probes, "PROBE_REGISTRY", None)
    if not isinstance(registry, dict):
        return None
    return frozenset(registry)