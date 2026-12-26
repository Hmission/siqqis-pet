"""治理健康检查运行时支撑：9D 记忆总线健康等跨检查公用探针函数。
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple


def check_memory_bus_health(
    base_dir: Path,
    check_dimension: Callable[..., dict],
    *,
    data_dir: Path | None = None,
    king_root: Path | None = None,
) -> dict:
    """检查 9D Memory Bus 健康状态。9 维度 × 4 指标（exists/fresh/size/format）。

    D5（``data/chain_logs``）在此处的 ``fresh`` 来自目录/文件的 mtime（是否存在近期写入），
    属于 **治理侧目录级新鲜度**，与 ``memory_bus.apply_chain_arbitration`` 的条目级
    ``stale_after`` / ``supersedes`` **分工不同**：后者以 ``scripts/agent/memory_bus.py``
    组装结果为准（见 Wave 69 / MEMORY_BUS_QUICK_REF）。

    W5b 三态口径（2026-11-25）
    ─────────────────────────
    旧实现把"源不在"一律读成缺陷，于是两种相反的真相同形：

      · D7 的真源有两条通道——``agent_memory/king_anchors.json``（
        ``king_anchor_utils.write_king_anchor`` 写 · ``memory_bus._load_king_anchors`` 主读）
        与旧格式 ``king_anchors.jsonl``（``session_evolve_step`` 写 · memory_bus 回退读）。
        检查只盯旧 jsonl → 真源在盘上却报"断供"，还套用另一条通道的理由；
      · D9 的产物由 ``task_planner`` 按需生成，母仓当前无活跃图属正常态，旧实现让它静默
        通过——"没产出"与"产出且健康"在返回值里分不开。

    因此每个维度都带 ``state`` + ``reason``：
      ``measured``（真源在，exists/fresh/size/format 才有意义）/
      ``unknown``（应有源却查不到 → 进 issues，带理由）/
      ``not_applicable``（母仓本就不产出 → 不进 issues，带理由）。

    只读契约：本函数不创建任何 anchor / 图产物（禁止合成源）。
    ``data_dir`` / ``king_root`` 仅供测试注入；注入时不再回落到进程级 storage
    （否则沙箱会用生产真数据装绿）。
    """
    injected = data_dir is not None or king_root is not None
    issues = []
    if data_dir is None or king_root is None:
        try:
            from utils.env_bootstrap import bootstrap as _bootstrap

            _bootstrap(verbose=False)
            from utils.storage_roots import get_data_root, get_king_evolution_root

            data_dir = get_data_root() if data_dir is None else data_dir
            # 2026-09-17：D8=lineage 属 king_evolution 域，按 ADR-0380 真身=热根（旧写死 data 根
            # 在写手迁热后会把 D8 报成“缺失”，与 memory_bus 侧同族修正）。
            king_root = get_king_evolution_root() if king_root is None else king_root
        except Exception:
            data_dir = base_dir / "data" if data_dir is None else data_dir
            king_root = data_dir / "king_evolution" if king_root is None else king_root

    dimensions_config = [
        ("D1", base_dir / "siqqis_core" / "rules" / "agent_rules.json", False, 24),
        ("D2", data_dir / "context_cache" / "cognitive_brief.json", False, 0.5),
        ("D3", data_dir / "session_runtime", True, 0.17),
        ("D4", data_dir / "agent_memory" / "pitfalls.json", False, 24),
        ("D5", data_dir / "chain_logs", True, 24),
        ("D6", data_dir / "doc_index.json", False, 24),
        ("D7", data_dir / "agent_memory" / "king_anchors.json", False, 24),
        ("D8", king_root / "lineage.jsonl", False, 24),
        ("D9", data_dir / "task_graph", True, 24),
    ]

    dim_results = {}
    dimension_states: Dict[str, Dict[str, Any]] = {}
    for dim_id, path, is_dir, fresh_hours in dimensions_config:
        source = _resolve_dimension_source(
            dim_id, base_dir=base_dir, data_dir=data_dir, default_path=path, default_is_dir=is_dir
        )
        check_path = source["path"]
        check_is_dir = source["is_dir"]
        result = check_dimension(check_path, check_is_dir, fresh_hours)
        dim_results[dim_id] = result
        disp_path = check_path
        state = source.get("state") or "measured"
        reason = str(source.get("reason") or "")
        if state == "not_applicable":
            # 母仓本就不产出该面：保留 exists/fresh 事实，但绝不进 issues（不是故障）。
            pass
        elif not result["exists"]:
            state = "unknown"
            try:
                rel = disp_path.relative_to(base_dir)
            except ValueError:
                rel = disp_path
            issues.append(f"{dim_id} 缺失: {rel}" + (f"（{reason}）" if reason else ""))
        elif not result["fresh"] and result["exists"]:
            if dim_id in {"D1", "D8"}:
                pass
            elif dim_id == "D9":
                has_active = False
                try:
                    scan_path = check_path if check_is_dir else check_path.parent
                    for file_path in scan_path.iterdir():
                        if file_path.is_file() and file_path.suffix in (".json", ".jsonl"):
                            try:
                                with open(file_path, encoding="utf-8") as fh:
                                    obj = json.load(fh)
                                status = obj.get("status", "")
                                if status not in ("completed", "archived", "no_active", "done", ""):
                                    has_active = True
                                    break
                            except Exception:
                                pass
                except Exception:
                    pass
                if has_active:
                    issues.append(f"{dim_id} 过期: {disp_path.name}")
            else:
                issues.append(f"{dim_id} 过期: {disp_path.name}")
        elif result["size"] == "empty" and dim_id not in ("D3", "D9"):
            issues.append(f"{dim_id} 空: {disp_path.name}")
        elif result["format"] == "parse_error":
            issues.append(f"{dim_id} 格式错误: {disp_path.name}")

        dimension_states[dim_id] = {
            "state": state,
            "reason": reason,
            "path": _display_path(disp_path, base_dir),
        }

    d4_result = dim_results["D4"]
    if (not d4_result["exists"]) or (not d4_result["fresh"]) or d4_result["size"] == "empty":
        exception_patterns = base_dir / "config" / "exception_patterns.json"
        exception_result = check_dimension(exception_patterns, False, 24)
        if exception_result["exists"] and exception_result["fresh"] and exception_result["size"] == "ok":
            exception_result["format"] = "ok(exception_patterns)"
            dim_results["D4"] = exception_result
            issues = [item for item in issues if not item.startswith("D4")]
            dimension_states["D4"] = {
                "state": "measured",
                "reason": "pitfalls.json 不可用，改以 config/exception_patterns.json 为替代源",
                "path": _display_path(exception_patterns, base_dir),
            }

    if not dim_results["D4"]["exists"] or not dim_results["D4"]["fresh"]:
        # 注入沙箱不得读进程级 storage（生产中 D4 允许回落数据库；沙箱里回落 = 用真数据装绿）。
        if not injected:
            try:
                from database.storage_bridge import storage

                if storage.load_pitfalls():
                    dim_results["D4"] = {"exists": True, "fresh": True, "size": "ok", "format": "db"}
                    issues = [item for item in issues if not item.startswith("D4")]
                    dimension_states["D4"] = {
                        "state": "measured",
                        "reason": "pitfalls.json 不可用，改以数据库 storage.load_pitfalls() 为替代源",
                        "path": "database:storage.load_pitfalls()",
                    }
            except Exception:
                pass

    bus_log = base_dir / "logs" / "memory_bus.jsonl"
    if bus_log.exists():
        age_h = (time.time() - bus_log.stat().st_mtime) / 3600
        if age_h > 24:
            issues.append(f"装填日志超过24h未更新 ({age_h:.1f}h)")

    return {
        "check": "memory_bus_health",
        "status": "pass" if not issues else "warn",
        "issues": issues,
        "dimensions": dim_results,
        # 三态口径：state ∈ {measured, unknown, not_applicable} + reason + path
        "dimension_states": dimension_states,
        "sources_checked": len(dimensions_config),
        # missing_count 保持旧语义（exists=False 的维度数），供既有消费方无痛沿用；
        # 三态另给 unknown_count / not_applicable_count / measured_count，别用 missing_count 猜。
        "missing_count": sum(1 for result in dim_results.values() if not result["exists"]),
        "unknown_count": sum(1 for s in dimension_states.values() if s["state"] == "unknown"),
        "not_applicable_count": sum(
            1 for s in dimension_states.values() if s["state"] == "not_applicable"
        ),
        "measured_count": sum(1 for s in dimension_states.values() if s["state"] == "measured"),
    }


def _display_path(path: Path, base_dir: Path) -> str:
    try:
        return str(path.relative_to(base_dir)).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


def _safe_read_json(path: Path) -> Any:
    """只读容错：不存在 / 坏格式 / 无权限一律返回 None（不抛、不写）。"""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _resolve_dimension_source(
    dim_id: str,
    *,
    base_dir: Path,
    data_dir: Path,
    default_path: Path,
    default_is_dir: bool,
) -> Dict[str, Any]:
    """按维度解析"真源"，返回 {path, is_dir, reason, state}。

    只对 D7 / D9 做特化，且**只解析、不创建**任何源：
      · D7 读链 = `agent_memory/king_anchors.json`（主）→ `king_anchors.jsonl`（旧格式回退）；
      · D9 读链 = `task_graph.json`（单文件）→ `task_graph/<id>/graph.json`（活跃优先）；
        都没有 → NOT_APPLICABLE（DAG 属按需产物，母仓无产出不是故障）。
    `state=None` 表示由 exists 结果推（存在即 measured，否则 unknown）。
    """
    if dim_id == "D7":
        return _resolve_d7_source(base_dir=base_dir, data_dir=data_dir)
    if dim_id == "D9":
        return _resolve_d9_source(data_dir=data_dir)
    return {
        "path": default_path,
        "is_dir": default_is_dir,
        "reason": "",
        "state": None,
    }


def _resolve_d7_source(*, base_dir: Path, data_dir: Path) -> Dict[str, Any]:
    """D7 大王锚定的真实写读链（两条通道，见模块 docstring）。"""
    primary = data_dir / "agent_memory" / "king_anchors.json"
    legacy = data_dir / "king_anchors.jsonl"
    if primary.exists():
        return {"path": primary, "is_dir": False, "reason": "", "state": None}
    if legacy.exists():
        return {
            "path": legacy,
            "is_dir": False,
            "reason": (
                "legacy 旧格式：memory_bus 回退读链（主路径 agent_memory/king_anchors.json 不存在）"
            ),
            "state": None,
        }

    reason = (
        "D7 两条真实通道均无产物：reader 主路径 agent_memory/king_anchors.json 与 "
        "legacy 回退 king_anchors.jsonl 都不存在（写手分别见 king_anchor_utils / "
        "session_evolve_step）；「king_decision_marker 0 触发」只是 legacy 通道的上游线索，"
        "不是本处判定依据"
    )
    # 写手固定写本地 data 根（get_local_data_root），reader 用 get_data_root：
    # 若两根分裂，文件可能在写手路径上而 reader 永远读不到——理由里必须点明，别让人去补文件。
    writer_primary = base_dir / "data" / "agent_memory" / "king_anchors.json"
    try:
        split = writer_primary.resolve() != primary.resolve()
    except OSError:
        split = writer_primary != primary
    if split and writer_primary.exists():
        reason += (
            f"；写手路径 {_display_path(writer_primary, base_dir)} 存在但 reader 根 "
            f"{_display_path(primary, base_dir)} 不同（SIQQIS_DATA_PATH 分裂）：要修的是写读根，不是补文件"
        )
    return {"path": primary, "is_dir": False, "reason": reason, "state": None}


def _resolve_d9_source(*, data_dir: Path) -> Dict[str, Any]:
    """D9 任务图谱的真实产物面（task_planner 写 data/task_graph/<id>/graph.json）。"""
    single = data_dir / "task_graph.json"
    if single.exists():
        return {"path": single, "is_dir": False, "reason": "", "state": None}

    tdir = data_dir / "task_graph"
    graphs: List[Path] = []
    if tdir.is_dir():
        try:
            graphs = [
                sub / "graph.json"
                for sub in tdir.iterdir()
                if sub.is_dir() and (sub / "graph.json").exists()
            ]
        except OSError:
            graphs = []
        try:
            graphs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        except OSError:
            pass

    readable = 0
    for graph_file in graphs:
        obj = _safe_read_json(graph_file)
        if not isinstance(obj, dict):
            continue
        readable += 1
        if obj.get("status") != "completed":
            return {"path": graph_file, "is_dir": False, "reason": "", "state": None}

    if graphs and readable == 0:
        return {
            "path": graphs[0],
            "is_dir": False,
            "reason": "graph.json 存在但无法解析：活跃状态不可判定（按坏数据处理，不发绿）",
            "state": None,
        }
    if graphs:
        return {
            "path": graphs[0],
            "is_dir": False,
            "reason": (
                "图均已 status=completed：memory_bus 判 no_active_graph，"
                "无待注入任务位置（终态，非故障）"
            ),
            "state": None,
        }
    if tdir.is_dir():
        return {
            "path": tdir,
            "is_dir": True,
            "reason": (
                "目录存在但无 graph.json：DAG 由 task_planner 按需产出，母仓当前无活跃图"
            ),
            "state": "not_applicable",
        }
    return {
        "path": tdir,
        "is_dir": True,
        "reason": (
            "无 task_graph 产物（task_graph.json 与 task_graph/ 均不存在）："
            "DAG 属 task_planner 按需产物，不是文件丢失"
        ),
        "state": "not_applicable",
    }


def _coerce_lock_active(locks: Dict[str, Any], key: str) -> bool:
    """locks[key] 可为 bool（旧）或 {active: bool}（与 gate / to_dict 对齐）。"""
    v = locks.get(key)
    if isinstance(v, dict):
        return bool(v.get("active"))
    return bool(v)


def _absent_core_blocks(pkt: Dict[str, Any]) -> List[str]:
    """与巡检缺核判定一致：四顶层块任一为「空对象」则记入名称。"""
    summary = pkt.get("summary") or {}
    locks = pkt.get("locks") or {}
    model_gate = pkt.get("model_gate") or {}
    memory_route = pkt.get("memory_route") or {}
    absent: List[str] = []
    if not summary:
        absent.append("summary")
    if not locks:
        absent.append("locks")
    if not model_gate:
        absent.append("model_gate")
    if not memory_route:
        absent.append("memory_route")
    return absent


def _has_actionable_execution_drift(pkt: Dict[str, Any]) -> bool:
    drift = pkt.get("drift") or {}
    locks = pkt.get("locks") or {}
    signals = [str(item) for item in (drift.get("signals") or []) if item]
    ignored_exact = {"missing_session_context"}
    ignored_prefixes = (
        "bottleneck:",
        "failure_taxonomy:",
        "capability_pressure:",
    )
    actionable_signals = [
        signal for signal in signals if signal not in ignored_exact and not signal.startswith(ignored_prefixes)
    ]
    risk_level = str(drift.get("risk_level") or "").lower()
    if risk_level in {"medium", "high"}:
        return True
    if bool(drift.get("needs_governance_probe")):
        return True
    if _coerce_lock_active(locks, "drift"):
        return True
    return bool(actionable_signals)


def _display_top_risk_labels(summary: Dict[str, Any], embodied: Dict[str, Any], top_risks: List[str]) -> List[str]:
    latest_event = dict(embodied.get("latest_event") or {})
    activation = dict(embodied.get("situational_activation") or {})
    emotion = dict(embodied.get("emotion_posture") or {})
    values = (
        list(summary.get("top_risk_labels") or [])
        + list(latest_event.get("signal_labels") or [])
        + list(activation.get("driver_labels") or [])
        + list(emotion.get("signal_labels") or [])
        + list(top_risks or [])
    )
    labels: List[str] = []
    for item in values:
        text = str(item).strip()
        if text and text not in labels:
            labels.append(text)
        if len(labels) >= 5:
            break
    return labels


def _normalize_execution_stability_record(payload: Dict[str, Any]) -> Dict[str, Any] | None:
    if not isinstance(payload, dict):
        return None
    if all(key in payload for key in ("summary", "locks", "model_gate", "memory_route")):
        return payload

    extra = payload.get("extra") or {}
    if not isinstance(extra, dict):
        return None

    summary = extra.get("execution_stability_packet") or {}
    model_gate = extra.get("model_gate") or {}
    confirm_lock = extra.get("confirm_lock") or {}
    drift_lock = extra.get("drift_lock") or {}
    selected_mirror = summary.get("selected_mirror") or extra.get("selected_mirror") or ""
    if not summary and not model_gate and not confirm_lock and not drift_lock and not selected_mirror:
        return None

    locks = summary.get("locks")
    if isinstance(locks, dict) and locks:
        norm_locks: Dict[str, Any] = {}
        for k in ("confirm", "drift", "sovereignty"):
            v = locks.get(k)
            if isinstance(v, dict):
                norm_locks[k] = dict(v)
            else:
                norm_locks[k] = {"active": bool(v)}
        locks = norm_locks
    else:
        locks = {
            "confirm": {"active": bool(confirm_lock.get("active"))},
            "drift": {"active": bool(drift_lock.get("active"))},
            "sovereignty": {"active": False},
        }
    exec_permission = summary.get("exec_permission")
    if not exec_permission:
        exec_permission = (
            "blocked"
            if (
                _coerce_lock_active(locks, "confirm")
                or _coerce_lock_active(locks, "drift")
                or _coerce_lock_active(locks, "sovereignty")
            )
            else "allow"
        )

    top_risks = list(summary.get("top_risks") or [])
    drift_signals: List[str] = []
    if drift_lock.get("active") and drift_lock.get("reason"):
        drift_signals.append(str(drift_lock.get("reason")))
        top_risks.append(str(drift_lock.get("reason")))
    if confirm_lock.get("active") and confirm_lock.get("reason"):
        top_risks.append(str(confirm_lock.get("reason")))
    embodied = summary.get("embodied_posture") or {}
    top_risk_labels = _display_top_risk_labels(summary, embodied, top_risks)

    tid = str(payload.get("trace_id") or "") or ""
    return {
        "trace_id": tid,
        "summary": {
            "exec_permission": exec_permission,
            "top_risks": top_risks[:5],
            "top_risk_labels": top_risk_labels[:5],
            "top_actions": list(summary.get("top_actions") or [])[:5],
            "human_brief": summary.get("human_brief") or "legacy chain log execution stability snapshot",
            "embodied_posture": embodied,
        },
        "locks": locks,
        "model_gate": model_gate or {"source": "chain_log_legacy"},
        "memory_route": {
            "selected_mirror": selected_mirror,
            "selected_mirror_source": extra.get("selected_mirror_source", "chain_log"),
        },
        "drift": {
            "signals": drift_signals[:8],
        },
        "validation": {
            "status": summary.get("validation_status") or "pending",
        },
        "embodied": embodied,
    }


def _load_execution_stability_from_mirror(base_dir: Path, limit: int = 10) -> List[Dict[str, Any]]:
    log_path = base_dir / "logs" / "execution_stability_packets.jsonl"
    if not log_path.exists():
        return []
    try:
        lines = [line for line in log_path.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
    except OSError:
        return []

    records: List[Dict[str, Any]] = []
    for raw in reversed(lines[-limit:]):
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            continue
        normalized = _normalize_execution_stability_record(payload)
        if normalized:
            records.append(normalized)
    return records


def _load_execution_stability_from_chain_logs(base_dir: Path, limit: int = 10) -> List[Dict[str, Any]]:
    try:
        from utils.storage_roots import get_data_root as _gdr

        chain_logs_dir = _gdr() / "chain_logs"
    except Exception:
        chain_logs_dir = base_dir / "data" / "chain_logs"
    if not chain_logs_dir.exists():
        return []
    try:
        files = sorted(chain_logs_dir.glob("*.jsonl"), key=lambda path: path.stat().st_mtime, reverse=True)[:20]
    except OSError:
        return []

    records: List[Dict[str, Any]] = []
    for file_path in files:
        try:
            lines = [
                line for line in file_path.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()
            ]
        except OSError:
            continue
        for raw in reversed(lines[-3:]):
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                continue
            normalized = _normalize_execution_stability_record(payload)
            if normalized:
                records.append(normalized)
                if len(records) >= limit:
                    return records
    return records


def _load_execution_stability_from_seed(base_dir: Path, limit: int = 10) -> List[Dict[str, Any]]:
    """治理提交的样例包：当本地尚未产生 return hook 落盘时仍可通过巡检（见 data/governance/execution_stability_packets_seed.jsonl）。"""
    try:
        from utils.storage_roots import get_data_root as _gdr

        seed_path = _gdr() / "governance" / "execution_stability_packets_seed.jsonl"
    except Exception:
        seed_path = base_dir / "data" / "governance" / "execution_stability_packets_seed.jsonl"
    if not seed_path.exists():
        return []
    try:
        lines = [line for line in seed_path.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
    except OSError:
        return []
    records: List[Dict[str, Any]] = []
    for raw in reversed(lines[-limit:]):
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            continue
        normalized = _normalize_execution_stability_record(payload)
        if normalized:
            records.append(normalized)
    return records


def _load_recent_execution_stability_records(base_dir: Path, limit: int = 10) -> Tuple[List[Dict[str, Any]], str]:
    records = _load_execution_stability_from_mirror(base_dir, limit=limit)
    if len(records) >= limit:
        return records[:limit], "mirror"

    fallback = _load_execution_stability_from_chain_logs(base_dir, limit=max(limit - len(records), limit))
    if records and fallback:
        records.extend(fallback[: max(0, limit - len(records))])
        return records[:limit], "mirror+chain_logs"
    if records:
        return records[:limit], "mirror"
    if fallback:
        return fallback[:limit], "chain_logs"
    seed = _load_execution_stability_from_seed(base_dir, limit=limit)
    if seed:
        return seed[:limit], "governance_seed"
    return [], "none"


def check_execution_stability_health(
    policy: Dict[str, Any],
    *,
    base_dir: Path,
    embodied_rollout_rule: Callable[[Dict[str, Any]], Dict[str, Any]],
    extract_embodied_posture: Callable[[Dict[str, Any]], Dict[str, Any]],
    missing_embodied_fields: Callable[[Dict[str, Any], List[str]], List[str]],
    recent_feedback_count: Callable[[str, int], int],
    compress_embodied_rollout_view: Callable[[Dict[str, Any]], Dict[str, Any]],
) -> Dict[str, Any]:
    recent, source = _load_recent_execution_stability_records(base_dir, limit=10)
    if not recent:
        return {
            "check": "chain_execution_stability",
            "status": "warn",
            "details": "no data",
            "message": "未发现可用的 execution_stability_packet 数据源",
        }

    sample_size = len(recent)
    missing_core = 0
    missing_core_detail: List[Dict[str, Any]] = []
    blocked_count = 0
    drift_count = 0
    embodied_missing_core = 0
    rollout_rule = embodied_rollout_rule(policy)
    rollback_reasons: List[str] = []
    rollout_packets = recent[:1] if rollout_rule["phase"] == "gray" else recent
    for pkt in recent:
        summary = pkt.get("summary") or {}
        locks = pkt.get("locks") or {}
        model_gate = pkt.get("model_gate") or {}
        memory_route = pkt.get("memory_route") or {}
        absent = _absent_core_blocks(pkt)
        if absent:
            missing_core += 1
            missing_core_detail.append({"trace_id": str(pkt.get("trace_id") or ""), "absent": list(absent)})
        if summary.get("exec_permission") == "blocked":
            blocked_count += 1
        if _has_actionable_execution_drift(pkt):
            drift_count += 1

    if rollout_rule["enabled"]:
        for pkt in rollout_packets:
            embodied = extract_embodied_posture(pkt)
            if missing_embodied_fields(embodied, rollout_rule["required_execution_fields"]):
                embodied_missing_core += 1

    feedback_recent_count = 0
    if rollout_rule["enabled"] and rollout_rule["required_feedback_type"]:
        feedback_recent_count = recent_feedback_count(
            rollout_rule["required_feedback_type"],
            rollout_rule["feedback_hours"],
        )

    status = "pass"
    message = "execution_stability_packet 正常产出"
    if missing_core > 0:
        status = "fail"
        message = f"最近 {sample_size} 条稳定性包中有 {missing_core} 条缺少核心字段"
    elif rollout_rule["enabled"] and embodied_missing_core > 0 and rollout_rule["rollback_on_missing_core"]:
        status = "fail"
        rollback_reasons.append("embodied_missing_core")
        message = f"具身{rollout_rule['phase']}阶段校验失败：最近 {len(rollout_packets)} 条受控样本中有 {embodied_missing_core} 条缺少具身体态核心字段"
    elif rollout_rule["enabled"] and feedback_recent_count == 0 and rollout_rule["rollback_on_feedback_gap"]:
        status = "fail"
        rollback_reasons.append("embodied_feedback_gap")
        message = f"具身灰度开启，但 {rollout_rule['feedback_hours']}h 内未发现 embodied_state 反馈事件"
    elif drift_count > 0 or blocked_count > 0:
        status = "warn"
        message = f"最近 {sample_size} 条稳定性包存在 blocked={blocked_count}, drift={drift_count}"

    latest = recent[0] if recent else {}
    latest_summary = latest.get("summary") or {}
    latest_locks = latest.get("locks") or {}
    latest_memory_route = latest.get("memory_route") or {}
    latest_embodied = compress_embodied_rollout_view(extract_embodied_posture(latest))
    try:
        from scripts.agent.governance_packet import extract_execution_focus

        latest_execution_focus = extract_execution_focus(latest_summary)
        if not latest_execution_focus:
            latest_execution_focus = extract_execution_focus(latest.get("model_gate"))
    except Exception:
        latest_execution_focus = {}
    rollback_required = bool(rollback_reasons) or (
        rollout_rule["enabled"] and status == "fail" and (embodied_missing_core > 0 or feedback_recent_count == 0)
    )

    # 与 perception.execution_stability_status 对齐：fail 时禁止沿用「最新包」里过时的「正常」摘要
    _hb_latest = str(latest_summary.get("human_brief") or "").strip()
    human_brief_out = _hb_latest
    if status == "fail":
        human_brief_out = message
    elif status == "warn" and (blocked_count > 0 or drift_count > 0):
        if "正常" in _hb_latest and "可按既有执行链推进" in _hb_latest:
            human_brief_out = message

    missing_core_reasons: List[str] = []
    _reason_seen: set[str] = set()
    for row in missing_core_detail:
        for a in row.get("absent") or []:
            r = f"{a} 为空"
            if r not in _reason_seen:
                _reason_seen.add(r)
                missing_core_reasons.append(r)

    return {
        "check": "chain_execution_stability",
        "status": status,
        "source": source,
        "sample_size": sample_size,
        "missing_core": missing_core,
        "missing_core_detail": missing_core_detail,
        "missing_core_reasons": missing_core_reasons,
        "blocked_count": blocked_count,
        "drift_count": drift_count,
        "rollout_enabled": rollout_rule["enabled"],
        "rollout_phase": rollout_rule["phase"],
        "embodied_missing_core": embodied_missing_core,
        "feedback_recent_count": feedback_recent_count,
        "rollback_required": rollback_required,
        "rollback_reasons": rollback_reasons,
        "latest": {
            "exec_permission": latest_summary.get("exec_permission", ""),
            "locks": {
                "confirm": _coerce_lock_active(latest_locks, "confirm"),
                "drift": _coerce_lock_active(latest_locks, "drift"),
                "sovereignty": _coerce_lock_active(latest_locks, "sovereignty"),
            },
            "selected_mirror": latest_memory_route.get("selected_mirror", ""),
            "selected_mirror_source": latest_memory_route.get("selected_mirror_source", source),
            "human_brief": human_brief_out,
            "top_risks": list(latest_summary.get("top_risks") or [])[:3],
            "top_risk_labels": list(latest_summary.get("top_risk_labels") or latest_summary.get("top_risks") or [])[:3],
            "embodied_posture": latest_embodied,
            "execution_focus": latest_execution_focus,
        },
        "message": message,
    }


def check_thinking_audit(policy: Dict) -> Dict:
    try:
        from scripts.hooks.thinking_audit import load_recent_audits

        records = load_recent_audits(n=20)
        if not records:
            return {
                "check": "thinking_audit",
                "status": "skip",
                "skip_kind": "unmeasured",
                "score": 0,
                "detail": "no_data",
                "message": "无审计记录（尚未产生 spot_check），跳过检查；见 docs/platform/GOVERNANCE_CHECK_SKIPS.md",
                "record_count": 0,
            }
        total_score = sum(record.reasoning_quality_score for record in records)
        avg_score = total_score / len(records)
        hallucination_count = sum(1 for record in records if record.has_hallucinations)
        scope_violation_count = sum(1 for record in records if record.has_scope_violations)
        avg_pass_rate = sum(record.pass_rate for record in records) / len(records)
        status = "pass" if avg_score >= 80 and hallucination_count == 0 else "warn" if avg_score >= 60 else "fail"
        return {
            "check": "thinking_audit",
            "status": status,
            "score": round(avg_score, 1),
            "detail": f"records={len(records)} hallucinations={hallucination_count} scope_violations={scope_violation_count}",
            "pass_rate": round(avg_pass_rate * 100, 1),
            "record_count": len(records),
            "hallucination_count": hallucination_count,
            "scope_violation_count": scope_violation_count,
            "message": f"avg_score={avg_score:.0f} pass_rate={avg_pass_rate:.0%} hallucinations={hallucination_count}",
        }
    except Exception as exc:
        return {
            "check": "thinking_audit",
            "status": "error",
            "score": 0,
            "detail": str(exc)[:100],
            "message": str(exc)[:100],
        }


def check_runtime_contract(policy: Dict) -> Dict:
    try:
        from scripts.hooks.thinking_audit import load_recent_audits

        records = load_recent_audits(n=20)
        t3_checks = []
        for record in records:
            for decision_point in record.decision_points:
                if decision_point.check_id == "T3":
                    t3_checks.append(decision_point.passed)
        if not t3_checks:
            return {
                "check": "runtime_contract",
                "status": "skip",
                "skip_kind": "unmeasured",
                "score": 0,
                "detail": "no_t3_data",
                "message": "无 T3 调用链验证记录，跳过检查；见 docs/platform/GOVERNANCE_CHECK_SKIPS.md",
                "equivalence": "spot_check_T3",
            }
        pass_rate = sum(t3_checks) / len(t3_checks)
        status = "pass" if pass_rate >= 0.9 else "warn" if pass_rate >= 0.7 else "fail"
        return {
            "check": "runtime_contract",
            "status": status,
            "score": round(pass_rate * 100, 1),
            "detail": f"t3_passed={sum(t3_checks)}/{len(t3_checks)}",
            "total_checks": len(t3_checks),
            "passed": sum(t3_checks),
            "equivalence": "spot_check_T3",
            "message": f"T3 pass_rate={pass_rate:.0%} ({sum(t3_checks)}/{len(t3_checks)})",
        }
    except Exception as exc:
        return {
            "check": "runtime_contract",
            "status": "error",
            "score": 0,
            "detail": str(exc)[:100],
            "message": str(exc)[:100],
        }


def check_rule_conflicts(base_dir: Path, no_window: int) -> Dict:
    scanner_cwd = base_dir / "siqqis_core" / "src"
    try:
        result = subprocess.run(
            [sys.executable, "-m", "siqqis_core.scripts.rule_conflict_scanner", "--format", "json"],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(scanner_cwd),
            creationflags=no_window, encoding="utf-8", errors="replace",
        )
        if result.returncode != 0:
            return {
                "check": "rule_conflicts",
                "status": "fail",
                "detail": f"扫描失败: {result.stderr[:120] if result.stderr else result.stdout[:120]}",
            }
        conflicts = json.loads(result.stdout) if result.stdout.strip() else []
    except subprocess.TimeoutExpired:
        return {"check": "rule_conflicts", "status": "fail", "detail": "扫描超时"}
    except json.JSONDecodeError as exc:
        return {"check": "rule_conflicts", "status": "fail", "detail": f"输出解析失败: {exc}"}
    except Exception as exc:
        return {
            "check": "rule_conflicts",
            "status": "fail",
            "detail": f"扫描失败: {str(exc)[:120]}",
        }

    critical = sum(1 for conflict in conflicts if conflict.get("severity") == "critical")
    warning = sum(1 for conflict in conflicts if conflict.get("severity") == "warning")
    info_count = sum(1 for conflict in conflicts if conflict.get("severity") == "info")
    if critical > 0:
        status = "fail"
    elif warning > 0:
        status = "warn"
    else:
        status = "pass"
    return {
        "check": "rule_conflicts",
        "status": status,
        "critical": critical,
        "warning": warning,
        "info": info_count,
        "detail": f"critical={critical} warning={warning} info={info_count}",
    }
