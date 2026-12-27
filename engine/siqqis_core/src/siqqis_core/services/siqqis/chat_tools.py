"""单发行包对话系统工具链（P0 快照 / P1 只读工具 / P2 受控动作）。

边界：
- 只读工具：psutil 实时采样 + core 已有只读数据源/服务构建器；缺数据标 unknown，不补零。
- 写动作：只走白名单 handler，必须先 stage_pending → 用户确认 → execute_confirmed_action；
  执行结果写 data/chat/actions.jsonl 审计；不接受任意 shell / 文件路径 / 网络参数。
- 不新增 HTTP 路由；由 llm_router 直接消费。
"""
from __future__ import annotations

import datetime as dt
import json
import os
import platform
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ENGINE = Path(__file__).resolve().parents[5]
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))

PENDING_TTL_S = 300
AUDIT_LOG = ENGINE / "data" / "chat" / "actions.jsonl"
AUDIT_MAX_BYTES = 2 * 1024 * 1024
CONTEXT_MAX_CHARS = 2400
TOOL_RESULT_MAX_CHARS = 4000

_PENDING: Dict[str, Dict[str, Any]] = {}
_PENDING_LOCK = threading.Lock()


def _now_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _iso_local() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _age_sec(ts: Any) -> Optional[int]:
    if not isinstance(ts, str) or not ts.strip():
        return None
    try:
        parsed = dt.datetime.fromisoformat(ts.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return max(0, int((dt.datetime.now(dt.timezone.utc) - parsed).total_seconds()))


def _read_json(path: Path) -> Any:
    try:
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _clip(text: Any, limit: int) -> str:
    s = str(text or "")
    return s if len(s) <= limit else s[: max(0, limit - 1)] + "…"


def _round(value: Any, digits: int = 1) -> Optional[float]:
    try:
        return round(float(value), digits)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# P0 系统快照
# ---------------------------------------------------------------------------


def _collect_host(include_processes: bool = False) -> Dict[str, Any]:
    try:
        import psutil
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "reason": f"psutil_unavailable:{type(exc).__name__}"}
    out: Dict[str, Any] = {"available": True}
    try:
        out["os"] = f"{platform.system()} {platform.release()}"
        out["cpu"] = {
            "percent": _round(psutil.cpu_percent(interval=0.1), 1),
            "logical_cores": psutil.cpu_count(),
        }
        mem = psutil.virtual_memory()
        out["memory"] = {
            "percent": _round(mem.percent, 1),
            "used_gb": _round(mem.used / (1024 ** 3), 1),
            "total_gb": _round(mem.total / (1024 ** 3), 1),
        }
        try:
            boot = psutil.boot_time()
            out["uptime_sec"] = max(0, int(time.time() - boot))
            out["boot_time"] = dt.datetime.fromtimestamp(boot, dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        except Exception:  # noqa: BLE001
            out["uptime_sec"] = None
        disks: List[Dict[str, Any]] = []
        seen = set()
        anchors = [Path(ENGINE.anchor or (os.environ.get("SystemDrive", "C:") + os.sep))]
        if os.name == "nt":
            anchors.append(Path((os.environ.get("SystemDrive") or "C:") + os.sep))
        for root in anchors:
            key = str(root).lower()
            if key in seen:
                continue
            seen.add(key)
            try:
                usage = psutil.disk_usage(str(root))
                disks.append({
                    "mount": str(root),
                    "percent": _round(usage.percent, 1),
                    "used_gb": _round(usage.used / (1024 ** 3), 1),
                    "total_gb": _round(usage.total / (1024 ** 3), 1),
                    "free_gb": _round(usage.free / (1024 ** 3), 1),
                })
            except Exception:  # noqa: BLE001
                continue
        out["disks"] = disks
        if include_processes:
            procs: List[Dict[str, Any]] = []
            for proc in psutil.process_iter(["pid", "name", "memory_info"]):
                try:
                    info = proc.info
                    rss = (info.get("memory_info").rss if info.get("memory_info") else 0)
                    procs.append({
                        "pid": info.get("pid"),
                        "name": _clip(info.get("name") or "", 60),
                        "rss_mb": _round(rss / (1024 ** 2), 1),
                    })
                except Exception:  # noqa: BLE001
                    continue
            out["top_processes"] = sorted(procs, key=lambda x: x.get("rss_mb") or 0, reverse=True)[:5]
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "reason": f"{type(exc).__name__}: {exc}"}
    return out


def _summarize_governance_doc(name: str, doc: Dict[str, Any]) -> Dict[str, Any]:
    checks = doc.get("checks") if isinstance(doc.get("checks"), list) else []
    counts: Dict[str, int] = {}
    failed: List[Dict[str, str]] = []
    warns: List[str] = []
    for item in checks:
        if not isinstance(item, dict):
            continue
        status = str(item.get("status") or "unknown")
        counts[status] = counts.get(status, 0) + 1
        label = str(item.get("check") or item.get("name") or "unknown")
        if status in ("fail", "error"):
            failed.append({"check": label, "status": status})
        elif status == "warn":
            warns.append(label)
    ts = doc.get("timestamp")
    age = _age_sec(ts)
    return {
        "source": name,
        "mode": doc.get("mode"),
        "timestamp": ts,
        "age_sec": age,
        "stale": True if age is None else age > 6 * 3600,
        "governance_score": doc.get("governance_score"),
        "passed": doc.get("passed"),
        "failed": doc.get("failed"),
        "total_checks": doc.get("total_checks"),
        "duration_seconds": doc.get("duration_seconds"),
        "check_status_counts": counts,
        "failed_checks": failed[:8],
        "warn_checks": warns[:8],
    }


def _governance_summary() -> Dict[str, Any]:
    for name in ("latest_quick_check.json", "latest_check.json"):
        doc = _read_json(ENGINE / "data" / "governance" / name)
        if isinstance(doc, dict):
            return {"available": True, **_summarize_governance_doc(name, doc)}
    return {"available": False, "reason": "governance_check_file_missing"}


def _scheduler_summary() -> Dict[str, Any]:
    doc = _read_json(ENGINE / "data" / "runtime" / "siqqis_core_scheduler_state.json")
    if not isinstance(doc, dict):
        return {"available": False, "reason": "scheduler_state_missing"}
    last = doc.get("last_run") if isinstance(doc.get("last_run"), dict) else {}
    invariants = last.get("invariants") if isinstance(last.get("invariants"), dict) else {}
    pulse = last.get("repo_pulse") if isinstance(last.get("repo_pulse"), dict) else {}
    kg = last.get("knowledge_graph") if isinstance(last.get("knowledge_graph"), dict) else {}
    detector = last.get("firewall_detector") if isinstance(last.get("firewall_detector"), dict) else {}
    return {
        "available": True,
        "schema": doc.get("schema"),
        "cycles": doc.get("cycles"),
        "profile": doc.get("profile"),
        "updated_at": doc.get("updated_at"),
        "last_run_ts": last.get("ts"),
        "health_rc": last.get("health_rc"),
        "probe_rc": last.get("probe_rc"),
        "invariants": {
            "status": invariants.get("status"),
            "passed": invariants.get("passed"),
            "failed": invariants.get("failed"),
        },
        "repo_pulse": pulse.get("summary") if isinstance(pulse.get("summary"), dict) else None,
        "knowledge_graph": kg.get("counts") if isinstance(kg.get("counts"), dict) else None,
        "firewall_detector": {
            "rc": detector.get("rc"),
            "verdict": detector.get("verdict"),
            "suspicious_signal_count": detector.get("suspicious_signal_count"),
        },
        "rsi": last.get("rsi") if isinstance(last.get("rsi"), dict) else None,
        "feedback_health": last.get("feedback_health") if isinstance(last.get("feedback_health"), dict) else None,
        "memory_mirror": last.get("memory_mirror") if isinstance(last.get("memory_mirror"), dict) else None,
        "weekly_review": last.get("weekly_review") if isinstance(last.get("weekly_review"), dict) else None,
    }


def _firewall_summary(runtime_state: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    try:
        from siqqis_core.api.firewall_router import build_situation

        sit = build_situation(ENGINE, runtime_state or {})
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "reason": f"{type(exc).__name__}: {exc}"}
    boundary = sit.get("boundary") if isinstance(sit.get("boundary"), dict) else {}
    attempts = sit.get("stranger_attempts") if isinstance(sit.get("stranger_attempts"), dict) else {}
    detector = sit.get("detector") if isinstance(sit.get("detector"), dict) else {}
    control = sit.get("control") if isinstance(sit.get("control"), dict) else {}
    return {
        "available": True,
        "verdict": sit.get("verdict"),
        "summary_cn": sit.get("summary_cn"),
        "detector": {
            "verdict": detector.get("verdict"),
            "reason": detector.get("reason"),
            "suspicious_count": detector.get("suspicious_count"),
            "data_quality": detector.get("data_quality"),
            "freshness": detector.get("freshness"),
        },
        "stranger_attempts": {
            "honey_triggered": attempts.get("honey_triggered"),
            "honey_triggered_24h": attempts.get("honey_triggered_24h"),
            "by_type": attempts.get("by_type"),
            "latest_event_ts": attempts.get("latest_event_ts"),
            "recent_events": (attempts.get("recent_events") or [])[-3:],
        },
        "boundary": {
            "enabled": boundary.get("enabled"),
            "state": boundary.get("state"),
            "mode": boundary.get("mode"),
            "configured": boundary.get("configured"),
            "effective_enabled": boundary.get("effective_enabled"),
            "running": boundary.get("running"),
            "forms": boundary.get("forms"),
        },
        "configured_on": sit.get("configured_on"),
        "configured_total": sit.get("configured_total"),
        "configured_posture": sit.get("configured_posture"),
        "offensive_configured_on": sit.get("offensive_configured_on"),
        "offensive_configured_total": sit.get("offensive_configured_total"),
        "offensive_layers_on": sit.get("offensive_layers_on"),
        "layers_on": sit.get("layers_on"),
        "layers_total": sit.get("layers_total"),
        "emergency": sit.get("emergency_state"),
        "control": {
            "available": control.get("available"),
            "token_source": control.get("token_source"),
            "checks": [
                {"id": c.get("id"), "ok": c.get("ok"), "detail": c.get("detail")}
                for c in (control.get("checks") or []) if isinstance(c, dict)
            ],
            "recent_actions": (control.get("recent_actions") or [])[-3:],
        },
    }


def _knowledge_summary() -> Dict[str, Any]:
    try:
        from siqqis_core.services.siqqis.knowledge_overview_body import overview_view

        ov = overview_view()
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "reason": f"{type(exc).__name__}: {exc}"}
    memory = ov.get("memory") if isinstance(ov.get("memory"), dict) else {}
    kg = ov.get("knowledge_graph") if isinstance(ov.get("knowledge_graph"), dict) else {}
    nine = ov.get("nine_d") if isinstance(ov.get("nine_d"), dict) else {}
    gov = ov.get("governance") if isinstance(ov.get("governance"), dict) else {}
    kg_summary = kg.get("summary") if isinstance(kg.get("summary"), dict) else {}
    return {
        "available": True,
        "memory": {
            "available": memory.get("available"),
            "reason": memory.get("reason"),
            "stats": memory.get("stats"),
            "deleted_ratio": memory.get("deleted_ratio"),
            "last_ingest_at": (memory.get("last_ingest") or {}).get("at"),
            "rotation": memory.get("rotation"),
        },
        "knowledge_graph": {
            "available": kg.get("available"),
            "reason": kg.get("reason"),
            "counts": kg_summary.get("counts"),
            "built_at": (kg.get("last_build") or {}).get("at"),
            "confidence": kg.get("confidence"),
        },
        "nine_d": {
            "available": nine.get("available"),
            "reason": nine.get("reason"),
            "total": nine.get("total"),
            "note": nine.get("note"),
        },
        "warnings": gov.get("warnings") or [],
        "kg_policy": gov.get("kg_policy"),
        "kg_coverage": gov.get("kg_coverage"),
    }


def _projects_summary() -> Dict[str, Any]:
    try:
        from siqqis_core.services.siqqis.projects_body import build_subrepos_view

        view = build_subrepos_view()
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "reason": f"{type(exc).__name__}: {exc}"}
    repos = []
    for item in (view.get("repos") or [])[:20]:
        if not isinstance(item, dict):
            continue
        repos.append({
            "id": item.get("id"),
            "name": item.get("name"),
            "path": item.get("path"),
            "role": item.get("role"),
            "pulse_state": item.get("pulse_state"),
            "reachable": item.get("reachable"),
            "branch": item.get("branch"),
            "head": (str(item.get("head") or "")[:12] or None),
            "dirty_count": item.get("dirty_count"),
            "pulse_error": item.get("pulse_error"),
        })
    return {
        "available": True,
        "registry_ok": view.get("registry_ok"),
        "registry_error": view.get("registry_error"),
        "counts": view.get("counts"),
        "pulse": view.get("pulse"),
        "repos": repos,
    }


def _outbox_summary() -> Dict[str, Any]:
    try:
        from siqqis_core.services.siqqis.outbox_body import outbox_view

        view = outbox_view("inbox")
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "reason": f"{type(exc).__name__}: {exc}"}
    items = []
    for item in (view.get("items") or [])[:8]:
        if not isinstance(item, dict):
            continue
        items.append({
            "id": item.get("id"),
            "title": _clip(item.get("title") or "", 80),
            "severity": item.get("severity"),
            "source": item.get("source"),
            "created_at": item.get("created_at"),
            "body": _clip(item.get("body") or "", 160),
        })
    return {
        "available": bool(view.get("ok")),
        "error": view.get("error"),
        "counts": view.get("counts"),
        "items": items,
    }


def _services_summary() -> Dict[str, Any]:
    lock = _read_json(ENGINE / "data" / "runtime" / "siqqis_core_supervisor.lock")
    supervisor: Dict[str, Any] = {"available": isinstance(lock, dict), "lock": lock if isinstance(lock, dict) else None}
    try:
        import psutil

        pid = int(lock.get("pid")) if isinstance(lock, dict) and lock.get("pid") else None
        if pid:
            supervisor["alive"] = psutil.pid_exists(pid)
        proc = psutil.Process(os.getpid())
        mem = proc.memory_info()
        self_info = {
            "pid": os.getpid(),
            "create_time": dt.datetime.fromtimestamp(proc.create_time(), dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            "num_threads": proc.num_threads(),
            "rss_mb": _round(mem.rss / (1024 ** 2), 1),
        }
    except Exception as exc:  # noqa: BLE001
        self_info = {"available": False, "reason": f"{type(exc).__name__}: {exc}"}
    try:
        from siqqis_core.services.siqqis.core_scheduler import scheduler_config

        cfg = scheduler_config()
        cfg = {k: (str(v) if isinstance(v, Path) else v) for k, v in cfg.items()}
    except Exception as exc:  # noqa: BLE001
        cfg = {"available": False, "reason": f"{type(exc).__name__}: {exc}"}
    return {
        "ok": True,
        "core": self_info,
        "supervisor": supervisor,
        "scheduler_config": cfg,
        "scheduler_state": _scheduler_summary(),
    }


def build_system_snapshot(runtime_state: Optional[Dict[str, Any]] = None, *, include_processes: bool = False) -> Dict[str, Any]:
    """Build a read-only snapshot. Every section degrades to available=false with reason."""
    sections: Dict[str, Any] = {}
    for key, fn in (
        ("host", lambda: _collect_host(include_processes=include_processes)),
        ("governance", _governance_summary),
        ("scheduler", _scheduler_summary),
        ("firewall", lambda: _firewall_summary(runtime_state)),
        ("knowledge", _knowledge_summary),
        ("projects", _projects_summary),
        ("outbox", _outbox_summary),
        ("services", _services_summary),
    ):
        try:
            sections[key] = fn()
        except Exception as exc:  # noqa: BLE001
            sections[key] = {"available": False, "reason": f"{type(exc).__name__}: {exc}"}
    return {
        "schema": "siqqis.chat.system_snapshot.v1",
        "generated_at": _now_utc(),
        "local_time": _iso_local(),
        **sections,
    }


def _fmt_num(value: Any, suffix: str = "") -> str:
    if value is None or value == "":
        return "未知"
    return f"{value}{suffix}"


def render_system_context(snapshot: Optional[Dict[str, Any]] = None) -> str:
    snap = snapshot if isinstance(snapshot, dict) else build_system_snapshot()
    lines = [
        f"【实时系统上下文 · {snap.get('local_time') or snap.get('generated_at') or 'unknown'}】",
        "以下为本机只读快照；回答系统状态/治理/防壁/记忆/连仓问题时以此为准，缺失项直说未知，不编造。",
    ]
    host = snap.get("host") if isinstance(snap.get("host"), dict) else {}
    if host.get("available"):
        cpu = host.get("cpu") if isinstance(host.get("cpu"), dict) else {}
        mem = host.get("memory") if isinstance(host.get("memory"), dict) else {}
        disks = host.get("disks") if isinstance(host.get("disks"), list) else []
        disk_txt = " / ".join(
            f"{d.get('mount')} {_fmt_num(d.get('percent'), '%')}（已用 {_fmt_num(d.get('used_gb'))}G/总 {_fmt_num(d.get('total_gb'))}G）"
            for d in disks if isinstance(d, dict)
        ) or "未知"
        lines.append(
            f"- 主机：{host.get('os') or '未知'} · 运行 {_fmt_num(host.get('uptime_sec'), 's')} · "
            f"CPU {_fmt_num(cpu.get('percent'), '%')}（{_fmt_num(cpu.get('logical_cores'))} 核）· "
            f"内存 {_fmt_num(mem.get('percent'), '%')}（{_fmt_num(mem.get('used_gb'))}G/{_fmt_num(mem.get('total_gb'))}G）"
        )
        lines.append(f"- 磁盘：{disk_txt}")
    else:
        lines.append(f"- 主机实时指标：未知（{host.get('reason') or 'unavailable'}）")

    gov = snap.get("governance") if isinstance(snap.get("governance"), dict) else {}
    if gov.get("available"):
        fail_names = "、".join(c.get("check", "") for c in (gov.get("failed_checks") or [])[:4]) or "无"
        lines.append(
            f"- 治理：{_fmt_num(gov.get('governance_score'))} 分（{gov.get('mode') or 'unknown'}，"
            f"通过 {_fmt_num(gov.get('passed'))} / 失败 {_fmt_num(gov.get('failed'))} / 总 {_fmt_num(gov.get('total_checks'))}）"
            f" · 时刻 {gov.get('timestamp') or '未知'}{'（已过期）' if gov.get('stale') else ''} · 异常/失败项：{fail_names}"
        )
    else:
        lines.append(f"- 治理：未知（{gov.get('reason') or 'unavailable'}）")

    sched = snap.get("scheduler") if isinstance(snap.get("scheduler"), dict) else {}
    if sched.get("available"):
        inv = sched.get("invariants") if isinstance(sched.get("invariants"), dict) else {}
        lines.append(
            f"- 核心调度：周期 {_fmt_num(sched.get('cycles'))} 次 · 最近 {sched.get('last_run_ts') or '未知'} · "
            f"不变量 {_fmt_num(inv.get('status'))}（{_fmt_num(inv.get('passed'))}/{_fmt_num((inv.get('passed') or 0) + (inv.get('failed') or 0))}）"
        )
    else:
        lines.append(f"- 核心调度：未知（{sched.get('reason') or 'unavailable'}）")

    fw = snap.get("firewall") if isinstance(snap.get("firewall"), dict) else {}
    if fw.get("available"):
        b = fw.get("boundary") if isinstance(fw.get("boundary"), dict) else {}
        lines.append(
            f"- 防壁：判词 {fw.get('verdict') or 'unknown'} · 边界盾 {b.get('mode') or b.get('state') or 'unknown'} · "
            f"攻性 {_fmt_num(fw.get('offensive_configured_on'))}/{_fmt_num(fw.get('offensive_configured_total'))} · "
            f"24h 触发 {_fmt_num((fw.get('stranger_attempts') or {}).get('honey_triggered_24h'))}"
        )
    else:
        lines.append(f"- 防壁：未知（{fw.get('reason') or 'unavailable'}）")

    know = snap.get("knowledge") if isinstance(snap.get("knowledge"), dict) else {}
    if know.get("available"):
        mem = know.get("memory") if isinstance(know.get("memory"), dict) else {}
        stats = mem.get("stats") if isinstance(mem.get("stats"), dict) else {}
        kg = know.get("knowledge_graph") if isinstance(know.get("knowledge_graph"), dict) else {}
        counts = kg.get("counts") if isinstance(kg.get("counts"), dict) else {}
        nine = know.get("nine_d") if isinstance(know.get("nine_d"), dict) else {}
        lines.append(
            f"- 记忆/知识：记忆 {_fmt_num(stats.get('total'))} 条（软删 {_fmt_num(stats.get('deleted'))}）· "
            f"知识图谱 {_fmt_num(counts.get('nodes'))} 节点/{_fmt_num(counts.get('edges'))} 边 · "
            f"9D {'已接入' if nine.get('available') else '未接入(' + str(nine.get('reason') or 'unknown') + ')'}"
        )
    else:
        lines.append(f"- 记忆/知识：未知（{know.get('reason') or 'unavailable'}）")

    proj = snap.get("projects") if isinstance(snap.get("projects"), dict) else {}
    outb = snap.get("outbox") if isinstance(snap.get("outbox"), dict) else {}
    counts = proj.get("counts") if isinstance(proj.get("counts"), dict) else {}
    ocounts = outb.get("counts") if isinstance(outb.get("counts"), dict) else {}
    unread = ocounts.get("raw_unread", ocounts.get("visible_unread"))
    lines.append(
        f"- 连仓/收件箱：项目 {_fmt_num(counts.get('total'))} 个（正常 {_fmt_num(counts.get('ok'))} · 有改动 {_fmt_num(counts.get('dirty'))} · "
        f"不可达 {_fmt_num(counts.get('unreachable'))}）· 收件箱未读 {_fmt_num(unread)} 条"
    )
    text = "\n".join(lines)
    return _clip(text, CONTEXT_MAX_CHARS)


def build_system_context(runtime_state: Optional[Dict[str, Any]] = None) -> str:
    return render_system_context(build_system_snapshot(runtime_state=runtime_state))


# ---------------------------------------------------------------------------
# 只读工具
# ---------------------------------------------------------------------------


def _tool_system_status(args: Dict[str, Any]) -> Dict[str, Any]:
    return {"ok": True, **build_system_snapshot(runtime_state=args.get("_runtime_state"), include_processes=True)}


def _tool_governance_status(args: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "ok": True,
        "generated_at": _now_utc(),
        "governance": _governance_summary(),
        "invariants": (_scheduler_summary() or {}).get("invariants"),
        "scheduler": _scheduler_summary(),
    }


def _tool_firewall_status(args: Dict[str, Any]) -> Dict[str, Any]:
    return {"ok": True, "generated_at": _now_utc(), **_firewall_summary(args.get("_runtime_state"))}


def _tool_projects_status(args: Dict[str, Any]) -> Dict[str, Any]:
    return {"ok": True, "generated_at": _now_utc(), **_projects_summary()}


def _tool_knowledge_status(args: Dict[str, Any]) -> Dict[str, Any]:
    return {"ok": True, "generated_at": _now_utc(), **_knowledge_summary()}


def _tool_memory_search(args: Dict[str, Any]) -> Dict[str, Any]:
    from database.bridges import memory_bridge

    q = str(args.get("q") or "").strip()
    scope = str(args.get("scope") or "").strip().lower() or None
    project_id = str(args.get("project_id") or "").strip() or None
    kind = str(args.get("kind") or "").strip() or None
    try:
        limit = max(1, min(int(args.get("limit") or 10), 30))
    except (TypeError, ValueError):
        limit = 10
    items = memory_bridge.search_memories(q, scope=scope, project_id=project_id, kind=kind, limit=limit)
    out = []
    for item in items:
        out.append({
            "id": item.get("id"),
            "scope": item.get("scope"),
            "project_id": item.get("project_id"),
            "kind": item.get("kind"),
            "title": item.get("title"),
            "content": _clip(item.get("content") or "", 600),
            "tags": item.get("tags"),
            "updated_at": item.get("updated_at"),
        })
    return {"ok": True, "generated_at": _now_utc(), "q": q, "count": len(out), "items": out, "stats": memory_bridge.stats()}


def _tool_kg_search(args: Dict[str, Any]) -> Dict[str, Any]:
    from siqqis_core.services.siqqis import kg_body

    q = str(args.get("q") or "").strip()
    node_type = str(args.get("type") or "").strip() or None
    try:
        limit = max(1, min(int(args.get("limit") or 12), 40))
    except (TypeError, ValueError):
        limit = 12
    view = kg_body.search_view(q, node_type=node_type, limit=limit)
    return {
        "ok": True,
        "generated_at": _now_utc(),
        "q": q,
        "graph": view.get("graph"),
        "count": view.get("count"),
        "total_matched": view.get("total_matched"),
        "reason": view.get("reason"),
        "items": view.get("items") or [],
    }


def _tool_outbox_status(args: Dict[str, Any]) -> Dict[str, Any]:
    return {"ok": True, "generated_at": _now_utc(), **_outbox_summary()}


def _tool_evolution_status(args: Dict[str, Any]) -> Dict[str, Any]:
    from siqqis_core.services.siqqis import evolution_body

    pending = evolution_body._run_lineage_cmd("--list-pending")
    stats = evolution_body._run_lineage_cmd("--stats")
    return {"ok": True, "generated_at": _now_utc(), "pending": pending, "stats": stats}


def _tool_todos_status(args: Dict[str, Any]) -> Dict[str, Any]:
    from siqqis_core.services.siqqis import evolution_body

    out = evolution_body._run_lineage_cmd("--list-pending")
    items = []
    for p in (out.get("pending") or [])[:12]:
        if not isinstance(p, dict):
            continue
        items.append({
            "id": p.get("suggestion_id"),
            "summary": p.get("human_summary") or p.get("summary") or "",
            "source": p.get("source"),
            "created_at": p.get("created_at"),
            "decision_level": p.get("decision_level"),
            "decision_label": p.get("decision_label"),
        })
    return {
        "ok": bool(out.get("ok", True)),
        "generated_at": _now_utc(),
        "pending_count": out.get("pending_count", len(items)),
        "items": items,
        "empty_reason": out.get("empty_reason"),
    }


def _tool_growth_status(args: Dict[str, Any]) -> Dict[str, Any]:
    import asyncio

    from siqqis_core.services.siqqis import observation_projection

    data = asyncio.run(observation_projection.build_observation("king"))
    if not isinstance(data, dict):
        return {"ok": False, "error": "observation_unavailable"}
    channels = [c for c in (data.get("channels") or []) if isinstance(c, dict)]
    growth = next((c for c in channels if c.get("id") == "growth"), None)
    return {
        "ok": True,
        "generated_at": data.get("generated_at") or _now_utc(),
        "headline": data.get("headline"),
        "growth": growth,
        "channels": channels,
    }


def _tool_skyeye_status(args: Dict[str, Any]) -> Dict[str, Any]:
    from siqqis_core.services.siqqis import skyeye_body

    data = skyeye_body._build_skyeye_overview()
    if not isinstance(data, dict):
        return {"ok": False, "error": "skyeye_unavailable"}
    keep = ("timestamp", "governance", "nine_chains", "bridges", "hotspots", "maturity_711",
            "decoupling", "self_description", "daemon", "inbox_pending", "weakest_chain", "data_continuity_note")
    return {"ok": True, **{k: data.get(k) for k in keep}}


def _tool_services_status(args: Dict[str, Any]) -> Dict[str, Any]:
    return {"ok": True, "generated_at": _now_utc(), **_services_summary()}


def _tool_capabilities_status(args: Dict[str, Any]) -> Dict[str, Any]:
    reads = [
        {"id": name, "label": TOOL_LABELS.get(name, name), "description": desc}
        for name, (_fn, desc) in _READ_HANDLERS.items()
    ]
    writes = [
        {"id": name, "label": TOOL_LABELS.get(name, name), "description": desc, "requires_confirmation": True}
        for name, (_fn, desc) in _WRITE_HANDLERS.items()
    ]
    return {
        "ok": True,
        "generated_at": _now_utc(),
        "read_tools": reads,
        "write_actions": writes,
        "boundary": "写动作必须先确认；不提供任意 shell/文件读写/网络请求工具",
    }


# ---------------------------------------------------------------------------
# 受控动作（写操作，必须确认）
# ---------------------------------------------------------------------------


def _session_store():
    from siqqis_core.services.siqqis import chat_session_store

    return chat_session_store


def _tool_session_status(args: Dict[str, Any]) -> Dict[str, Any]:
    store = _session_store()
    sid = str(args.get("session_id") or "").strip()
    if not sid:
        return {"ok": False, "error": "session_id_required"}
    sess = store.get_session(sid)
    if sess is None:
        return {"ok": False, "error": "session_not_found", "session_id": sid}
    todos = store.list_todos(sid)
    latest = store.get_latest_run(sid)
    return {
        "ok": True,
        "generated_at": _now_utc(),
        "session": {
            "id": sess["id"], "title": sess.get("title"), "mode": sess.get("mode"),
            "permission": sess.get("permission"), "status": sess.get("status"),
            "message_count": sess.get("message_count"), "summary": sess.get("summary"),
            "goal": sess.get("goal"), "plan": sess.get("plan"), "updated_at": sess.get("updated_at"),
            "closed_at": sess.get("closed_at"),
        },
        "todos": todos,
        "usage": store.session_usage(sid),
        "pending_approval": store.get_pending_approval(sid),
        "latest_run": ({k: latest.get(k) for k in ("id", "status", "phase", "iterations", "tool_calls", "created_at")}
                       if isinstance(latest, dict) else None),
    }


def _tool_usage_status(args: Dict[str, Any]) -> Dict[str, Any]:
    store = _session_store()
    sid = str(args.get("session_id") or "").strip()
    if not sid:
        return {"ok": False, "error": "session_id_required"}
    sess = store.get_session(sid)
    if sess is None:
        return {"ok": False, "error": "session_not_found", "session_id": sid}
    try:
        from siqqis_core.services.siqqis import chat_context

        ctx = chat_context.context_meta(sid, session=sess)
    except Exception:  # noqa: BLE001
        ctx = {}
    return {"ok": True, "generated_at": _now_utc(), "session_id": sid,
            "usage": store.session_usage(sid), "context": ctx}


def _write_session_plan(args: Dict[str, Any]) -> Dict[str, Any]:
    store = _session_store()
    sid = str(args.get("session_id") or "").strip()
    if not sid:
        return {"ok": False, "error": "session_id_required"}
    if store.get_session(sid) is None:
        return {"ok": False, "error": "session_not_found"}
    items = args.get("items")
    if not isinstance(items, list):
        return {"ok": False, "error": "items_required"}
    todos = store.replace_todos(sid, items, source="assistant")
    return {"ok": True, "session_id": sid, "todos": todos}


def _write_session_compact(args: Dict[str, Any]) -> Dict[str, Any]:
    from siqqis_core.services.siqqis import chat_context

    sid = str(args.get("session_id") or "").strip()
    if not sid:
        return {"ok": False, "error": "session_id_required"}
    keep = args.get("keep_recent")
    try:
        keep_val = int(keep) if keep is not None else None
    except (TypeError, ValueError):
        keep_val = None
    return chat_context.compact_session(sid, kind="manual_compact", keep_recent=keep_val)


def _write_session_close(args: Dict[str, Any]) -> Dict[str, Any]:
    from siqqis_core.services.siqqis import chat_context

    sid = str(args.get("session_id") or "").strip()
    if not sid:
        return {"ok": False, "error": "session_id_required"}
    return chat_context.closeout_session(
        sid,
        handoff=bool(args.get("handoff")),
        archive=bool(args.get("archive")),
    )


def _write_session_rename(args: Dict[str, Any]) -> Dict[str, Any]:
    store = _session_store()
    sid = str(args.get("session_id") or "").strip()
    title = str(args.get("title") or "").strip()
    if not sid:
        return {"ok": False, "error": "session_id_required"}
    if not title:
        return {"ok": False, "error": "title_required"}
    sess = store.update_session(sid, title=title)
    if sess is None:
        return {"ok": False, "error": "session_not_found"}
    return {"ok": True, "session": sess}


def _write_session_archive(args: Dict[str, Any]) -> Dict[str, Any]:
    store = _session_store()
    sid = str(args.get("session_id") or "").strip()
    if not sid:
        return {"ok": False, "error": "session_id_required"}
    target = "archived" if bool(args.get("archived", True)) else "active"
    sess = store.update_session(sid, status=target)
    if sess is None:
        return {"ok": False, "error": "session_not_found"}
    return {"ok": True, "session": sess}


def _require_engine_path() -> None:
    if str(ENGINE) not in sys.path:
        sys.path.insert(0, str(ENGINE))


def _write_firewall_action(args: Dict[str, Any]) -> Dict[str, Any]:
    _require_engine_path()
    from scripts.firewall import arsenal_toggle

    action = str(args.get("action") or "").strip()
    allowed = {"deploy", "deploy_full", "teardown", "master_off", "clear_master_signal", "reset_defaults", "set_weapon"}
    if action not in allowed:
        return {"ok": False, "error": "unsupported_action"}
    if action == "set_weapon":
        weapon = str(args.get("weapon") or "").strip()
        if not weapon:
            return {"ok": False, "error": "weapon_required"}
        enabled = bool(args.get("enabled"))
        rc, message = arsenal_toggle.apply_set_weapon(weapon, enabled, i_am_king=True, source="chat")
        return {"ok": rc == 0, "rc": rc, "message": message, "action": action, "weapon": weapon, "enabled": enabled}
    if action == "deploy":
        rc, message, changed = arsenal_toggle.apply_deploy(i_am_king=True, include_live_required=False, source="chat")
        return {"ok": rc == 0, "rc": rc, "message": message, "changed": changed, "action": action}
    if action == "deploy_full":
        rc, message, changed = arsenal_toggle.apply_deploy_full(i_am_king=True, i_am_king_full=True, source="chat")
        return {"ok": rc == 0, "rc": rc, "message": message, "changed": changed, "action": action}
    if action == "teardown":
        rc, message, changed = arsenal_toggle.apply_teardown(source="chat")
        return {"ok": rc == 0, "rc": rc, "message": message, "changed": changed, "action": action}
    if action == "master_off":
        rc, message = arsenal_toggle.apply_master_off(source="chat")
        return {"ok": rc == 0, "rc": rc, "message": message, "action": action}
    if action == "reset_defaults":
        rc, message = arsenal_toggle.apply_reset_defaults(source="chat")
        return {"ok": rc == 0, "rc": rc, "message": message, "action": action}
    arsenal_toggle.set_master_signal(False)
    return {"ok": True, "rc": 0, "message": "紧急关闭信号已清除", "action": action}


def _write_register_project(args: Dict[str, Any]) -> Dict[str, Any]:
    _require_engine_path()
    from scripts.governance import repo_link
    from siqqis_core.services.siqqis import projects_body

    path = str(args.get("path") or "").strip()
    if not path:
        return {"ok": False, "error": "path_required"}
    try:
        out = repo_link.add_repo(
            projects_body.REGISTRY,
            path,
            repo_id=str(args.get("id") or "").strip() or None,
            name=str(args.get("name") or "").strip() or None,
            kind=str(args.get("kind") or "agent_light").strip() or "agent_light",
            tier=str(args.get("tier") or "light").strip() or "light",
            root=ENGINE.parent,
        )
    except repo_link.RepoLinkError as exc:
        return {"ok": False, "error": exc.code, "message": exc.message}
    return {"ok": True, "added": out.get("entry"), "created_mother": bool(out.get("created_mother"))}


def _write_remove_project(args: Dict[str, Any]) -> Dict[str, Any]:
    _require_engine_path()
    from scripts.governance import repo_link
    from siqqis_core.services.siqqis import projects_body

    rid = str(args.get("id") or "").strip()
    if not rid:
        return {"ok": False, "error": "id_required"}
    try:
        repo_link.remove_repo(projects_body.REGISTRY, rid)
    except repo_link.RepoLinkError as exc:
        return {"ok": False, "error": exc.code, "message": exc.message}
    return {"ok": True, "removed": rid}


def _write_repo_pulse(args: Dict[str, Any]) -> Dict[str, Any]:
    from siqqis_core.services.siqqis import projects_body

    ran = projects_body.run_pulse_now()
    view = projects_body.build_subrepos_view()
    return {"ok": bool(ran.get("pulse_ran")), **ran, "counts": view.get("counts"), "pulse": view.get("pulse")}


def _write_remember(args: Dict[str, Any]) -> Dict[str, Any]:
    from database.bridges import memory_bridge

    content = str(args.get("content") or "").strip()
    if not content:
        return {"ok": False, "error": "content_required"}
    scope = str(args.get("scope") or "user").strip().lower()
    if scope not in memory_bridge.SCOPES:
        return {"ok": False, "error": f"invalid_scope:{scope}"}
    project_id = str(args.get("project_id") or "").strip()
    if scope == "project" and not project_id:
        return {"ok": False, "error": "project_id_required"}
    try:
        entry = memory_bridge.add_memory(
            scope=scope,
            content=content,
            title=str(args.get("title") or "").strip() or _clip(content, 28),
            project_id=project_id,
            kind=str(args.get("kind") or "note").strip() or "note",
            tags=args.get("tags"),
            source="chat",
        )
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "entry": entry}


def _write_update_memory(args: Dict[str, Any]) -> Dict[str, Any]:
    from database.bridges import memory_bridge

    memory_id = str(args.get("id") or "").strip()
    if not memory_id:
        return {"ok": False, "error": "id_required"}
    fields: Dict[str, Any] = {}
    for key in ("title", "content", "kind", "description", "tags", "project_id", "scope"):
        if key in args and args[key] is not None:
            fields[key] = args[key]
    if "scope" in fields:
        sc = str(fields["scope"]).strip().lower()
        if sc not in memory_bridge.SCOPES:
            return {"ok": False, "error": f"invalid_scope:{sc}"}
        fields["scope"] = sc
    if "content" in fields and not str(fields["content"]).strip():
        return {"ok": False, "error": "content_required"}
    try:
        entry = memory_bridge.update_memory(memory_id, **fields)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if entry is None:
        return {"ok": False, "error": "memory_not_found"}
    return {"ok": True, "entry": entry}


def _write_forget_memory(args: Dict[str, Any]) -> Dict[str, Any]:
    from database.bridges import memory_bridge

    memory_id = str(args.get("id") or "").strip()
    if not memory_id:
        return {"ok": False, "error": "id_required"}
    ok = memory_bridge.delete_memory(memory_id, hard=False)
    if not ok:
        return {"ok": False, "error": "memory_not_found"}
    return {"ok": True, "id": memory_id, "hard": False, "stats": memory_bridge.stats()}


def _write_import_memories(args: Dict[str, Any]) -> Dict[str, Any]:
    from database.bridges import memory_bridge

    scope = str(args.get("scope") or "user").strip().lower()
    if scope not in memory_bridge.SCOPES:
        return {"ok": False, "error": f"invalid_scope:{scope}"}
    root = args.get("root")
    project_id = str(args.get("project_id") or "").strip()
    out = memory_bridge.ingest_markdown(scope=scope, root=str(root) if root else None, project_id=project_id)
    return out


def _write_kg_rebuild(args: Dict[str, Any]) -> Dict[str, Any]:
    from siqqis_core.services.siqqis import kg_body

    res = kg_body.run_build_now()
    kg_body.clear_cache()
    info = kg_body.graph_info()
    return {"ok": bool(res.get("rebuilt")), **res, "graph": info}


def _write_outbox_ack(args: Dict[str, Any]) -> Dict[str, Any]:
    from siqqis_core.services.siqqis import outbox_body

    if args.get("all") is True:
        count = outbox_body.ack_all()
        return {"ok": True, "acked_all": count}
    item_id = str(args.get("id") or "").strip()
    if not item_id:
        return {"ok": False, "error": "id_required_or_all"}
    ok = outbox_body.ack(item_id)
    return {"ok": bool(ok), "id": item_id, "error": None if ok else "outbox_item_not_found"}


def _write_evolution_decide(args: Dict[str, Any]) -> Dict[str, Any]:
    from siqqis_core.services.siqqis import evolution_body

    suggestion_id = str(args.get("suggestion_id") or "").strip()
    decision = str(args.get("decision") or "").strip().lower()
    if not suggestion_id:
        return {"ok": False, "error": "suggestion_id_required"}
    if not re.match(r"^[A-Za-z0-9_.:-]{1,120}$", suggestion_id):
        return {"ok": False, "error": "invalid_suggestion_id"}
    if decision not in ("accept", "reject"):
        return {"ok": False, "error": "decision_must_be_accept_or_reject"}
    flag = "--accept" if decision == "accept" else "--reject"
    out = evolution_body._run_lineage_cmd(flag, suggestion_id)
    return {"ok": bool(out.get("ok", out.get("success", True))), "decision": decision, "result": out}


def _write_governance_check(args: Dict[str, Any]) -> Dict[str, Any]:
    script = ENGINE / "scripts" / "governance" / "governance_health_check.py"
    if not script.is_file():
        return {"ok": False, "error": "governance_check_script_missing"}
    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        res = subprocess.run(
            [sys.executable, str(script), "--quick", "--json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=45, env=env, cwd=str(ENGINE), creationflags=flags,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "governance_check_timeout"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    doc = None
    for line in reversed((res.stdout or "").strip().splitlines()):
        try:
            parsed = json.loads(line)
        except ValueError:
            continue
        if isinstance(parsed, dict) and ("governance_score" in parsed or "checks" in parsed):
            doc = parsed
            break
    if doc is None:
        doc = _read_json(ENGINE / "data" / "governance" / "latest_quick_check.json")
    summary = _summarize_governance_doc("latest_quick_check.json", doc) if isinstance(doc, dict) else None
    return {"ok": res.returncode == 0, "rc": res.returncode, "summary": summary, "stderr": _clip(res.stderr or "", 200)}


# ---------------------------------------------------------------------------
# 工具注册表
# ---------------------------------------------------------------------------

_READ_HANDLERS = {
    "system_status": (_tool_system_status, "读取本机实时状态（CPU/内存/磁盘/进程）与治理/防壁/记忆/连仓/收件箱快照。"),
    "governance_status": (_tool_governance_status, "读取治理评分、检查明细、核心不变量与调度/RSI 状态。"),
    "firewall_status": (_tool_firewall_status, "读取防壁态势：判词、边界盾、攻性层、触发记录、控制自检。"),
    "projects_status": (_tool_projects_status, "读取连仓项目注册表、脉动状态与仓库清单。"),
    "knowledge_status": (_tool_knowledge_status, "读取记忆库与知识图谱总览（数量、置信度、9D 状态、告警）。"),
    "memory_search": (_tool_memory_search, "检索用户/项目记忆（关键词、范围、项目过滤）。"),
    "kg_search": (_tool_kg_search, "检索知识图谱节点（关键词、类型过滤）。"),
    "outbox_status": (_tool_outbox_status, "读取邮件收件箱未读与最近条目。"),
    "todos_status": (_tool_todos_status, "读取待确认待办列表（演化建议审批项）。"),
    "evolution_status": (_tool_evolution_status, "读取演化建议待审列表与谱系统计。"),
    "growth_status": (_tool_growth_status, "读取成长与体征观测（成长通道、治理/巡检查看、技能树/思维节点）。"),
    "skyeye_status": (_tool_skyeye_status, "读取天眼全局态势（九链/桥/热点/成熟度）。"),
    "services_status": (_tool_services_status, "读取核心服务进程、守护锁与调度配置状态。"),
    "capabilities_status": (_tool_capabilities_status, "列出对话当前可用的只读能力与需确认的受控动作。"),
    "session_status": (_tool_session_status, "读取当前会话摘要、待办、用量、待确认审批与最近运行。"),
    "usage_status": (_tool_usage_status, "读取当前会话的 token/耗时用量与上下文压力。"),
}

_WRITE_HANDLERS = {
    "firewall_action": (_write_firewall_action, "执行防壁控制（部署/全面部署/撤防/紧急关闭/恢复默认/开关防护项）。"),
    "register_project": (_write_register_project, "登记一个连仓项目（路径）。"),
    "remove_project": (_write_remove_project, "移除一个连仓项目（id）。"),
    "repo_pulse": (_write_repo_pulse, "立即执行一次连仓项目脉动。"),
    "remember": (_write_remember, "写入一条用户或项目记忆。"),
    "update_memory": (_write_update_memory, "修改一条记忆（id + 要改的字段）。"),
    "forget_memory": (_write_forget_memory, "软删除一条记忆（id）。"),
    "import_memories": (_write_import_memories, "从 markdown 目录导入记忆（用户默认宿主记忆目录）。"),
    "kg_rebuild": (_write_kg_rebuild, "重建知识图谱。"),
    "outbox_ack": (_write_outbox_ack, "将收件箱条目标记已读（id 或 all=true）。"),
    "evolution_decide": (_write_evolution_decide, "接受或拒绝演化建议（suggestion_id, decision）。"),
    "run_governance_check": (_write_governance_check, "运行一次快速治理体检并返回最新摘要。"),
    "session_plan": (_write_session_plan, "更新当前会话的计划待办列表（items）。"),
    "session_compact": (_write_session_compact, "整理当前会话上下文（摘要 + 检查点）。"),
    "session_close": (_write_session_close, "收口当前会话（摘要/记忆候选/交接摘要）。"),
    "session_rename": (_write_session_rename, "重命名当前会话。"),
    "session_archive": (_write_session_archive, "归档或恢复当前会话。"),
}

_WRITE_PARAMS: Dict[str, Dict[str, Any]] = {
    "firewall_action": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": ["deploy", "deploy_full", "teardown", "master_off", "clear_master_signal", "reset_defaults", "set_weapon"]},
            "weapon": {"type": "string"},
            "enabled": {"type": "boolean"},
        },
        "required": ["action"],
    },
    "register_project": {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "id": {"type": "string"},
            "name": {"type": "string"},
            "kind": {"type": "string"},
            "tier": {"type": "string"},
        },
        "required": ["path"],
    },
    "remove_project": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
    "repo_pulse": {"type": "object", "properties": {}},
    "remember": {
        "type": "object",
        "properties": {
            "content": {"type": "string"},
            "scope": {"type": "string", "enum": ["user", "project"]},
            "project_id": {"type": "string"},
            "title": {"type": "string"},
            "kind": {"type": "string"},
            "tags": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["content"],
    },
    "update_memory": {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "title": {"type": "string"},
            "content": {"type": "string"},
            "kind": {"type": "string"},
            "description": {"type": "string"},
            "tags": {"type": "array", "items": {"type": "string"}},
            "project_id": {"type": "string"},
            "scope": {"type": "string", "enum": ["user", "project"]},
        },
        "required": ["id"],
    },
    "forget_memory": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
    "import_memories": {
        "type": "object",
        "properties": {"scope": {"type": "string", "enum": ["user", "project"]}, "root": {"type": "string"}, "project_id": {"type": "string"}},
    },
    "kg_rebuild": {"type": "object", "properties": {}},
    "outbox_ack": {"type": "object", "properties": {"id": {"type": "string"}, "all": {"type": "boolean"}}},
    "evolution_decide": {
        "type": "object",
        "properties": {"suggestion_id": {"type": "string"}, "decision": {"type": "string", "enum": ["accept", "reject"]}},
        "required": ["suggestion_id", "decision"],
    },
    "run_governance_check": {"type": "object", "properties": {}},
    "session_plan": {
        "type": "object",
        "properties": {
            "session_id": {"type": "string"},
            "items": {"type": "array", "items": {"type": "object"}},
        },
        "required": ["items"],
    },
    "session_compact": {
        "type": "object",
        "properties": {"session_id": {"type": "string"}, "keep_recent": {"type": "integer", "minimum": 0, "maximum": 60}},
    },
    "session_close": {
        "type": "object",
        "properties": {
            "session_id": {"type": "string"},
            "handoff": {"type": "boolean"},
            "archive": {"type": "boolean"},
        },
    },
    "session_rename": {
        "type": "object",
        "properties": {"session_id": {"type": "string"}, "title": {"type": "string"}},
        "required": ["title"],
    },
    "session_archive": {
        "type": "object",
        "properties": {"session_id": {"type": "string"}, "archived": {"type": "boolean"}},
    },
}

_READ_PARAMS: Dict[str, Dict[str, Any]] = {
    "memory_search": {
        "type": "object",
        "properties": {
            "q": {"type": "string"},
            "scope": {"type": "string", "enum": ["user", "project"]},
            "project_id": {"type": "string"},
            "kind": {"type": "string"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 30},
        },
    },
    "kg_search": {
        "type": "object",
        "properties": {
            "q": {"type": "string"},
            "type": {"type": "string"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 40},
        },
    },
    "session_status": {"type": "object", "properties": {"session_id": {"type": "string"}}},
    "usage_status": {"type": "object", "properties": {"session_id": {"type": "string"}}},
}

TOOL_LABELS = {
    "system_status": "系统状态",
    "governance_status": "治理状态",
    "firewall_status": "防壁状态",
    "projects_status": "连仓项目",
    "knowledge_status": "知识记忆",
    "memory_search": "记忆检索",
    "kg_search": "知识检索",
    "outbox_status": "邮件收件箱",
    "todos_status": "待确认待办",
    "evolution_status": "演化建议",
    "growth_status": "成长体征",
    "skyeye_status": "天眼态势",
    "services_status": "服务状态",
    "capabilities_status": "能力清单",
    "session_status": "会话状态",
    "usage_status": "会话用量",
    "firewall_action": "防壁控制",
    "register_project": "登记项目",
    "remove_project": "移除项目",
    "repo_pulse": "连仓脉动",
    "remember": "写入记忆",
    "update_memory": "修改记忆",
    "forget_memory": "删除记忆",
    "import_memories": "导入记忆",
    "kg_rebuild": "重建知识图谱",
    "outbox_ack": "标记已读",
    "evolution_decide": "演化审批",
    "run_governance_check": "运行治理体检",
    "session_plan": "更新会话待办",
    "session_compact": "整理上下文",
    "session_close": "收口会话",
    "session_rename": "重命名会话",
    "session_archive": "归档会话",
}


def tool_specs() -> List[Dict[str, Any]]:
    specs: List[Dict[str, Any]] = []
    for name, (_fn, desc) in _READ_HANDLERS.items():
        specs.append({
            "type": "function",
            "function": {
                "name": name,
                "description": desc,
                "parameters": _READ_PARAMS.get(name, {"type": "object", "properties": {}}),
            },
        })
    for name, (_fn, desc) in _WRITE_HANDLERS.items():
        specs.append({
            "type": "function",
            "function": {
                "name": name,
                "description": desc + "（写操作：调用只会进入待确认状态，不会立即执行）",
                "parameters": _WRITE_PARAMS.get(name, {"type": "object", "properties": {}}),
            },
        })
    return specs


def is_write_tool(name: str) -> bool:
    return name in _WRITE_HANDLERS


def is_known_tool(name: str) -> bool:
    return name in _READ_HANDLERS or name in _WRITE_HANDLERS


def _clean_args(name: str, args: Any) -> Dict[str, Any]:
    if not isinstance(args, dict):
        return {}
    allowed = ((_READ_PARAMS.get(name) or {}).get("properties") or (_WRITE_PARAMS.get(name) or {}).get("properties") or {})
    return {k: v for k, v in args.items() if k in allowed}


def execute_tool(
    name: str,
    args: Any = None,
    *,
    runtime_state: Optional[Dict[str, Any]] = None,
    confirmed: bool = False,
) -> Dict[str, Any]:
    clean = _clean_args(name, args)
    if name in _READ_HANDLERS:
        handler = _READ_HANDLERS[name][0]
        try:
            result = handler({**clean, "_runtime_state": runtime_state})
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        return result if isinstance(result, dict) else {"ok": True, "result": result}
    if name in _WRITE_HANDLERS:
        if not confirmed:
            return {"ok": False, "error": "confirmation_required", "tool": name}
        handler = _WRITE_HANDLERS[name][0]
        try:
            result = handler(clean)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        return result if isinstance(result, dict) else {"ok": True, "result": result}
    return {"ok": False, "error": "unknown_tool", "tool": name}


def tool_result_text(result: Any, limit: int = TOOL_RESULT_MAX_CHARS) -> str:
    try:
        text = json.dumps(result, ensure_ascii=False, default=str)
    except Exception:  # noqa: BLE001
        text = str(result)
    return _clip(text, limit)


# ---------------------------------------------------------------------------
# 二次确认台账 + 审计
# ---------------------------------------------------------------------------


def action_summary(tool: str, args: Dict[str, Any]) -> str:
    a = _clean_args(tool, args)
    if tool == "firewall_action":
        action = a.get("action")
        if action == "set_weapon":
            return f"{'开启' if a.get('enabled') else '关闭'}防护项 {a.get('weapon')}"
        return {
            "deploy": "开启并部署常规防护",
            "deploy_full": "开启并部署全面防护",
            "teardown": "拆除防壁",
            "master_off": "紧急关闭防壁",
            "clear_master_signal": "清除紧急关闭信号",
            "reset_defaults": "恢复默认防壁配置",
        }.get(str(action), f"防壁控制 {action}")
    if tool == "remember":
        scope = "项目" if a.get("scope") == "project" else "用户"
        return f"写入{scope}记忆：{_clip(a.get('content') or '', 60)}"
    if tool == "forget_memory":
        return f"软删除记忆 {a.get('id')}"
    if tool == "import_memories":
        return f"导入记忆（范围 {a.get('scope') or 'user'}）"
    if tool == "kg_rebuild":
        return "重建知识图谱"
    if tool == "register_project":
        return f"登记连仓项目：{a.get('path')}"
    if tool == "remove_project":
        return f"移除连仓项目 {a.get('id')}"
    if tool == "repo_pulse":
        return "立即执行一次连仓项目脉动"
    if tool == "outbox_ack":
        return "全部标记已读" if a.get("all") is True else f"标记收件箱条目已读 {a.get('id')}"
    if tool == "evolution_decide":
        return f"{'接受' if a.get('decision') == 'accept' else '拒绝'}演化建议 {a.get('suggestion_id')}"
    if tool == "run_governance_check":
        return "运行一次快速治理体检"
    if tool == "session_plan":
        items = a.get("items") if isinstance(a.get("items"), list) else []
        return f"更新会话待办（{len(items)} 项）"
    if tool == "session_compact":
        return "整理当前会话上下文"
    if tool == "session_close":
        return "收口当前会话" + ("并生成交接摘要" if a.get("handoff") else "")
    if tool == "session_rename":
        return f"重命名当前会话为：{_clip(a.get('title') or '', 30)}"
    if tool == "session_archive":
        return "归档当前会话" if a.get("archived", True) else "恢复当前会话"
    return TOOL_LABELS.get(tool, tool)


def stage_pending(session_id: str, tool: str, args: Any = None, *, summary: Optional[str] = None) -> Dict[str, Any]:
    sid = str(session_id or "").strip() or "siqqis"
    clean = _clean_args(tool, args)
    entry = {
        "session_id": sid,
        "tool": tool,
        "args": clean,
        "summary": summary or action_summary(tool, clean),
        "created_at": _now_utc(),
        "expires_at": time.time() + PENDING_TTL_S,
    }
    with _PENDING_LOCK:
        _PENDING[sid] = entry
    return dict(entry)


def _purge_expired_locked(now: Optional[float] = None) -> None:
    now = time.time() if now is None else now
    for sid in [k for k, v in _PENDING.items() if float(v.get("expires_at") or 0) < now]:
        _PENDING.pop(sid, None)


def get_pending(session_id: str) -> Optional[Dict[str, Any]]:
    sid = str(session_id or "").strip() or "siqqis"
    with _PENDING_LOCK:
        _purge_expired_locked()
        entry = _PENDING.get(sid)
        return dict(entry) if entry else None


def pop_pending(session_id: str) -> Optional[Dict[str, Any]]:
    sid = str(session_id or "").strip() or "siqqis"
    with _PENDING_LOCK:
        _purge_expired_locked()
        entry = _PENDING.pop(sid, None)
        return dict(entry) if entry else None


def clear_pending(session_id: str) -> None:
    sid = str(session_id or "").strip() or "siqqis"
    with _PENDING_LOCK:
        _PENDING.pop(sid, None)


def _audit(tool: str, args: Dict[str, Any], result: Dict[str, Any], *, session_id: str) -> None:
    try:
        AUDIT_LOG.parent.mkdir(parents=True, exist_ok=True)
        if AUDIT_LOG.is_file() and AUDIT_LOG.stat().st_size > AUDIT_MAX_BYTES:
            rotated = AUDIT_LOG.with_suffix(AUDIT_LOG.suffix + ".1")
            try:
                os.replace(AUDIT_LOG, rotated)
            except OSError:
                pass
        row = {
            "ts": _now_utc(),
            "session_id": str(session_id or "")[:80],
            "tool": tool,
            "args": args,
            "ok": bool(result.get("ok")),
            "result": _clip(tool_result_text(result, 800), 800),
            "confirmed": True,
        }
        with AUDIT_LOG.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


def execute_confirmed_action(pending: Dict[str, Any]) -> Dict[str, Any]:
    tool = str(pending.get("tool") or "")
    args = pending.get("args") if isinstance(pending.get("args"), dict) else {}
    sid = str(pending.get("session_id") or "siqqis")
    result = execute_tool(tool, args, confirmed=True)
    _audit(tool, _clean_args(tool, args), result, session_id=sid)
    return result


def pending_confirmation_text(pending: Dict[str, Any]) -> str:
    summary = str(pending.get("summary") or action_summary(str(pending.get("tool") or ""), pending.get("args") or {}))
    return f"即将执行：{summary}。这会修改本机状态；请点击「确认执行」或发送「确认」，取消请发送「取消」。"


# ---------------------------------------------------------------------------
# 自然语言确定性意图（模型不支持函数调用时的可靠兜底）
# ---------------------------------------------------------------------------

_CONFIRM_WORDS = {"确认", "确认执行", "同意", "执行", "确定", "好", "好的", "可以", "yes", "y", "ok"}
_CANCEL_WORDS = {"取消", "取消执行", "算了", "不要", "不执行", "别执行", "no", "n"}

_FIREWALL_WEAPON_ALIASES = {
    "边界盾": "eggshell",
    "蛋壳": "eggshell",
    "eggshell": "eggshell",
    "探测器": "detector",
    "detector": "detector",
    "蜜罐": "honeytrap",
    "honeytrap": "honeytrap",
    "语义防护": "semantic_guard",
    "semantic_guard": "semantic_guard",
    "免疫学习": "immune_learner",
    "immune_learner": "immune_learner",
    "控制面": "control_plane",
    "control_plane": "control_plane",
    "观测": "observability",
    "observability": "observability",
    "伪装": "deception",
    "deception": "deception",
}


def _norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip())


def _bare(text: str) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", str(text or "").strip()).lower()


def is_confirmation(text: str) -> bool:
    raw = _bare(text)
    return raw in {_bare(w) for w in _CONFIRM_WORDS} or raw in {"确认执行吧", "确认一下"}


def is_cancel(text: str) -> bool:
    raw = _bare(text)
    return raw in {_bare(w) for w in _CANCEL_WORDS} or raw.startswith("取消")


def detect_action(text: str) -> Optional[Dict[str, Any]]:
    raw = _norm_text(text)
    t = raw.lower()
    if not raw:
        return None
    if re.search(r"全面部署|全面防护|全量部署|全部防护|deploy_full", t):
        return {"tool": "firewall_action", "args": {"action": "deploy_full"}}
    if re.search(r"部署防壁|开启防壁|启动防壁|部署防护|开启防护|启动防护|开防壁|开盾", t):
        return {"tool": "firewall_action", "args": {"action": "deploy"}}
    if re.search(r"拆除防壁|撤除防壁|撤掉防壁|关闭防壁|撤防|teardown", t):
        return {"tool": "firewall_action", "args": {"action": "teardown"}}
    if re.search(r"紧急关闭|立即关闭防护|灭灯|master_off", t):
        return {"tool": "firewall_action", "args": {"action": "master_off"}}
    if re.search(r"恢复默认|恢复出厂|重置防壁|重置防护|reset_defaults", t):
        return {"tool": "firewall_action", "args": {"action": "reset_defaults"}}
    if re.search(r"清除.*(关闭|紧急).*信号|恢复信号|clear_master", t):
        return {"tool": "firewall_action", "args": {"action": "clear_master_signal"}}
    m = re.search(r"(开启|关闭|启用|禁用|打开)\s*(?:防壁)?\s*(?:防护项|武器|能力)?\s*(eggshell|detector|honeytrap|semantic_guard|immune_learner|control_plane|observability|deception|边界盾|蛋壳|探测器|蜜罐|语义防护|免疫学习|控制面|观测|伪装)", t)
    if m:
        weapon = _FIREWALL_WEAPON_ALIASES.get(m.group(2), m.group(2))
        enabled = m.group(1) in ("开启", "启用", "打开")
        return {"tool": "firewall_action", "args": {"action": "set_weapon", "weapon": weapon, "enabled": enabled}}
    if re.search(r"(运行|执行|跑|做).{0,6}治理(检查|体检)|治理体检|全量治理检查", t):
        return {"tool": "run_governance_check", "args": {}}
    if re.search(r"(重建|刷新|更新|重新生成).{0,6}知识图谱|kg.*(重建|刷新)", t):
        return {"tool": "kg_rebuild", "args": {}}
    if re.search(r"(连仓|项目|仓库).{0,4}(脉动|刷新|检查)|刷新.{0,4}项目|项目脉动|连仓脉动", t):
        return {"tool": "repo_pulse", "args": {}}
    if re.search(r"(整理|压缩).{0,4}(上下文|对话)|上下文太长|compact", t):
        return {"tool": "session_compact", "args": {}}
    if re.search(r"导入.{0,6}记忆|同步.{0,6}记忆", t):
        return {"tool": "import_memories", "args": {"scope": "project" if "项目" in raw else "user"}}
    m = re.match(r"^(?:请|帮我|麻烦)?\s*记住项目\s*([^\s:：]+)\s*[:：\s]\s*(.+)$", raw)
    if m:
        return {"tool": "remember", "args": {"scope": "project", "project_id": m.group(1), "content": m.group(2).strip()}}
    m = re.match(r"^(?:请|帮我|麻烦)?\s*记住(?:一下)?\s*[：:，,]?\s*(.+)$", raw)
    if m and m.group(1).strip():
        return {"tool": "remember", "args": {"scope": "user", "content": m.group(1).strip()}}
    m = re.search(r"(?:修改|更新|编辑)\s*记忆\s*[：:#]?\s*([A-Za-z0-9_-]+)\s*[：:\s]\s*(.+)$", raw)
    if m:
        return {"tool": "update_memory", "args": {"id": m.group(1), "content": m.group(2).strip()}}
    m = re.search(r"(?:删除|删掉|忘掉|移除)\s*记忆\s*[：:#]?\s*([A-Za-z0-9_-]+)", raw)
    if m:
        return {"tool": "forget_memory", "args": {"id": m.group(1)}}
    if re.search(r"(?:收件箱)?全部(?:标记)?已读|全部已读", raw):
        return {"tool": "outbox_ack", "args": {"all": True}}
    m = re.search(r"(?:标记)?已读\s*[：:#]?\s*([A-Za-z0-9_-]+)", raw)
    if m:
        return {"tool": "outbox_ack", "args": {"id": m.group(1)}}
    m = re.search(r"(接受|同意|通过|拒绝|驳回)\s*(?:演化|进化)?建议\s*[：:#]?\s*([A-Za-z0-9_-]+)", raw)
    if m:
        decision = "reject" if m.group(1) in ("拒绝", "驳回") else "accept"
        return {"tool": "evolution_decide", "args": {"suggestion_id": m.group(2), "decision": decision}}
    m = re.search(r"(?:移除|删除|取消连仓)\s*项目\s*[：:]?\s*(\S+)", raw)
    if m:
        return {"tool": "remove_project", "args": {"id": m.group(1)}}
    m = re.search(r"(?:添加|登记|连仓|接入)\s*项目\s*[：:]?\s*(.+)$", raw)
    if m and m.group(1).strip():
        return {"tool": "register_project", "args": {"path": m.group(1).strip().strip("'\"")}}
    m = re.search(r"^连仓\s*[：:]?\s*(.+)$", raw)
    if m and "脉动" not in raw and not re.search(r"状态|列表|查看", raw):
        return {"tool": "register_project", "args": {"path": m.group(1).strip().strip("'\"")}}
    return None


_READ_KEYWORDS: Dict[str, List[str]] = {
    "system_status": ["系统状态", "电脑状态", "机器状态", "设备状态", "运行状态", "系统体检", "cpu", "内存", "磁盘", "硬盘", "开机", "负载", "进程", "硬件", "主机状态", "电脑怎么样", "机器怎么样"],
    "governance_status": ["治理状态", "治理评分", "治理分数", "治理情况", "治理怎么样", "治理", "governance", "评分", "分数", "不变量", "巡检", "门禁", "反馈健康", "rsi"],
    "firewall_status": ["防壁", "防火墙", "边界盾", "攻击", "入侵", "蜜罐", "防护状态", "安全状态", "安全吗", "安全情况"],
    "projects_status": ["连仓", "项目", "仓库", "repo", "脉动"],
    "knowledge_status": ["知识图谱", "知识状态", "图谱", "记忆库", "记忆状态", "记忆总览", "9d", "知识"],
    "outbox_status": ["邮件", "收件箱", "未读", "消息", "通知", "outbox"],
    "todos_status": ["待办", "待确认", "待审批", "审批", "todo", "todos"],
    "evolution_status": ["演化", "进化", "建议"],
    "growth_status": ["成长", "体征", "技能树", "思维节点", "clarity", "成熟度"],
    "skyeye_status": ["天眼", "全局态势", "态势", "九链"],
    "services_status": ["服务状态", "端口", "核心进程", "core进程", "服务进程", "后台服务"],
    "capabilities_status": ["你能做什么", "有什么能力", "能力清单", "能帮我做什么", "支持什么", "有什么功能", "怎么用"],
}


def detect_read_tools(text: str) -> List[Dict[str, Any]]:
    raw = _norm_text(text)
    t = raw.lower()
    if not raw:
        return []
    matches: List[Tuple[float, str, Dict[str, Any]]] = []
    for name, words in _READ_KEYWORDS.items():
        score = 0.0
        for w in words:
            if w in t:
                score += max(1, len(w) / 2)
        if score > 0:
            matches.append((score, name, {}))
    if re.search(r"(搜索|查|找|检索|有没有|有什么).{0,8}记忆|记忆.{0,8}(关于|有没有|有什么|有哪些|里有什么)", raw):
        matches.append((4.0, "memory_search", {"q": raw}))
    if re.search(r"(搜索|查|找|检索|有没有|有什么).{0,8}(知识|图谱)|知识图谱.{0,8}(里|关于|有没有|有什么|有哪些)", raw):
        matches.append((4.0, "kg_search", {"q": raw}))
    if not matches:
        return []
    matches.sort(key=lambda x: (-x[0], x[1]))
    seen = set()
    out: List[Dict[str, Any]] = []
    for _score, name, args in matches:
        if name in seen:
            continue
        seen.add(name)
        out.append({"tool": name, "args": args})
        if len(out) >= 3:
            break
    return out


def fallback_answer(tool_events: List[Tuple[str, Dict[str, Any]]]) -> str:
    lines = ["模型服务暂时不可用，以下为实时工具读取结果："]
    for name, result in tool_events:
        label = TOOL_LABELS.get(name, name)
        if name == "system_status" and isinstance(result, dict):
            lines.append(render_system_context({k: v for k, v in result.items() if k != "ok"}))
        else:
            lines.append(f"【{label}】")
            lines.append(tool_result_text(result, 1200))
    return _clip("\n".join(lines), 3600)
