"""ADR-0424 W3/W4：硅炁 Core 后台常驻调度（产品面最小周期任务）。

口径：
- 只在 `siqqis_core.api.serve --profile siqqis-core` 启动时由 main() 启动线程；不随 app 构造启动（测试无害）。
- 每周期只跑产品硬不变量链（PATROL-6 等价）：`governance_health_check.py --quick --json`
  → `product_invariants_probe.py`；不跑 dev_only 巡逻、不依赖 daemon/admin/PG。
- 追加有界 RSI 五相位（原 daemon 相位 10/30/50/70/90 迁入，每周期必跑）：
  EVO-STEP / EVO-TRIAGE / EVO-VERIFY / RSI-METHOD-CADENCE / INTENT-METRICS；结果只记 rc。
- 状态落 `data/runtime/siqqis_core_scheduler_state.json`（原子替换）；单周期异常只记 error，不杀进程。
- env：`SIQQIS_CORE_SCHEDULER=off` 关闭；`SIQQIS_CORE_SCHEDULE_INTERVAL_S` 默认 7200；
  `SIQQIS_CORE_SCHEDULER_INITIAL_DELAY_S` 默认 30。

用法：python -m siqqis_core.services.siqqis.core_scheduler --once
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[5]
STATE_PATH = PROJECT_ROOT / "data" / "runtime" / "siqqis_core_scheduler_state.json"
OFF_VALUES = ("off", "0", "false", "disabled", "no")
DIGEST_SOURCE = "digest_scheduler"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def scheduler_config(env: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    e = os.environ if env is None else env
    raw = e.get("SIQQIS_CORE_SCHEDULER")
    off = raw is not None and str(raw).strip().lower() in OFF_VALUES
    try:
        interval = int(e.get("SIQQIS_CORE_SCHEDULE_INTERVAL_S") or 7200)
    except (TypeError, ValueError):
        interval = 7200
    try:
        delay = int(e.get("SIQQIS_CORE_SCHEDULER_INITIAL_DELAY_S") or 30)
    except (TypeError, ValueError):
        delay = 30
    return {
        "enabled": not off,
        "profile": "product",
        "interval_s": max(60, interval),
        "initial_delay_s": max(0, delay),
        "state_path": STATE_PATH,
    }


def _default_runner(cmd: List[str], timeout: int) -> Dict[str, Any]:
    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        res = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, env=env,
            encoding="utf-8", errors="replace", creationflags=flags,
        )
        return {"rc": res.returncode, "stdout": res.stdout or "", "stderr": res.stderr or ""}
    except subprocess.TimeoutExpired:
        return {"rc": -9, "stdout": "", "stderr": "timeout"}
    except Exception as exc:  # noqa: BLE001
        return {"rc": -1, "stdout": "", "stderr": f"{type(exc).__name__}: {exc}"}


def _read_state(path: Path) -> Dict[str, Any]:
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except (OSError, ValueError):
        pass
    return {"schema": "siqqis.core_scheduler.v1", "cycles": 0}


def _write_state(path: Path, state: Dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def _is_due(last_iso: Any, due_hours: float, now: datetime) -> bool:
    if not last_iso:
        return True
    try:
        s = str(last_iso).strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (now - dt).total_seconds() >= float(due_hours) * 3600.0
    except (ValueError, TypeError):
        return True


def _rsi_phases(project_root: Path) -> List[Dict[str, Any]]:
    """有界 RSI 五相位：每相位一个 `python -c` 子进程，只取 rc（不解析 stdout）。"""
    boot = f"import json,sys; sys.path.insert(0, {json.dumps(str(project_root))})"
    dump = 'print(json.dumps(f() or {}, ensure_ascii=False, default=str))'
    return [
        {
            "key": "evo_step_rc",
            "label": "RSI:EVO-STEP session_evolve_step",
            "timeout": 120,
            "code": boot + "; from scripts.governance.session_evolve_step import run_session_evolve_step as f; " + dump,
        },
        {
            "key": "triage_rc",
            "label": "RSI:EVO-TRIAGE lineage_triage",
            "timeout": 120,
            "code": boot + "; from daemon.evolution_triage import daemon_triage_pending_evolution as f; " + dump,
        },
        {
            "key": "verify_rc",
            "label": "RSI:EVO-VERIFY check_observations",
            "timeout": 90,
            "code": boot + "; from scripts.governance.system_auto_apply_pilot import check_observations as f; " + dump,
        },
        {
            "key": "method_cadence_rc",
            "label": "RSI:METHOD-CADENCE rsi_method_library_status",
            "timeout": 60,
            "code": boot
            + "; from scripts.governance.rsi_method_library_status import emit_cadence_alert as e, run as r; "
            + 's = r() or {}; a = e(s) or {}; print(json.dumps({"status": s.get("status"), "alert": a.get("action")}, ensure_ascii=False, default=str))',
        },
        {
            "key": "intent_rc",
            "label": "RSI:INTENT-METRICS intent_metrics",
            "timeout": 60,
            "code": boot + "; from daemon.health import daemon_refresh_intent_metrics_if_needed as f; " + dump,
        },
    ]


def _core_digest_payload(entry: Dict[str, Any]) -> Dict[str, Any]:
    inv = entry.get("invariants") if isinstance(entry.get("invariants"), dict) else {}
    pulse = (entry.get("repo_pulse") or {}).get("summary") if isinstance(entry.get("repo_pulse"), dict) else {}
    pulse = pulse if isinstance(pulse, dict) else {}
    kg = (entry.get("knowledge_graph") or {}).get("counts") if isinstance(entry.get("knowledge_graph"), dict) else {}
    kg = kg if isinstance(kg, dict) else {}
    rsi = entry.get("rsi") if isinstance(entry.get("rsi"), dict) else {}
    day = str(entry.get("ts") or _now_iso())[:10]
    lines = [
        f"周期时间：{entry.get('ts')}",
        f"硬不变量：{inv.get('status', 'unknown')}（通过 {inv.get('passed', '?')} / 失败 {inv.get('failed', '?')}）",
        f"健康检查 rc={entry.get('health_rc')} · 不变量探针 rc={entry.get('probe_rc')} · 反馈健康 rc={entry.get('feedback_rc')}",
        f"连仓脉动：{pulse.get('total', '?')} 仓（正常 {pulse.get('ok', '?')} · 有改动 {pulse.get('dirty', '?')} · 不可达 {pulse.get('unreachable', '?')}）",
        f"知识图谱：{kg.get('nodes', '?')} 节点 / {kg.get('edges', '?')} 边",
        "RSI 五相位：" + " · ".join(f"{k}={v}" for k, v in rsi.items()),
        "",
        "本信由 core_scheduler 每个周期自动投递；同一日只保留最新一封（dedup）。",
    ]
    return {
        "source": DIGEST_SOURCE,
        "title": f"核心周期摘要 · {day}",
        "body": "\n".join(lines),
        "priority": "normal",
        "severity": "normal",
        "dedup_key": f"core_digest:{day}",
    }


def _default_outbox_writer(**kwargs: Any) -> Optional[str]:
    from siqqis_core.services.siqqis import outbox_body

    return outbox_body.add_item(**kwargs)


def run_cycle(
    *,
    python_exe: str = sys.executable,
    project_root: Path = PROJECT_ROOT,
    state_path: Path = STATE_PATH,
    runner: Optional[Callable[[List[str], int], Dict[str, Any]]] = None,
    outbox_writer: Optional[Callable[..., Optional[str]]] = None,
) -> Dict[str, Any]:
    """跑一个产品面周期：健康检查 + 硬不变量探针 + PATROL-7 + due 类 PATROL-33/40，写状态；异常不抛。"""
    run = runner or _default_runner
    state = _read_state(state_path)
    entry: Dict[str, Any] = {
        "ts": _now_iso(),
        "profile": "product",
        "executed": ["governance_health_check --quick", "product_invariants_probe", "PATROL-7:feedback_analyzer health"],
    }
    try:
        hc = run([python_exe, str(project_root / "scripts" / "governance" / "governance_health_check.py"), "--quick", "--json"], 90)
        entry["health_rc"] = int(hc.get("rc", -1))
        pr = run([python_exe, str(project_root / "scripts" / "governance" / "product_invariants_probe.py")], 30)
        entry["probe_rc"] = int(pr.get("rc", -1))
        probe: Dict[str, Any] = {}
        try:
            probe = json.loads(pr.get("stdout") or "{}")
        except ValueError:
            probe = {}
        if not isinstance(probe, dict):
            probe = {}
        invs = probe.get("invariants") if isinstance(probe.get("invariants"), list) else []
        entry["invariants"] = {
            "status": str(probe.get("status") or "unknown"),
            "passed": int(probe.get("passed") or 0),
            "failed": int(probe.get("failed") or 0),
            "items": [{"id": i.get("id"), "status": i.get("status")} for i in invs if isinstance(i, dict)],
            "source_age_hours": probe.get("source_age_hours"),
        }
        fb = run(
            [python_exe, str(project_root / "siqqis_core" / "src" / "siqqis_core" / "scripts" / "feedback_analyzer.py"), "health", "--days", "1"],
            45,
        )
        entry["feedback_rc"] = int(fb.get("rc", -1))
        try:
            fb_data = json.loads(fb.get("stdout") or "{}")
        except ValueError:
            fb_data = {}
        if not isinstance(fb_data, dict):
            fb_data = {}
        entry["feedback_health"] = {
            "score": fb_data.get("score"),
            "critical_count": fb_data.get("critical_count"),
            "recommendation": str(fb_data.get("recommendation") or "")[:120],
        }
        # 连仓脉动巡逻（产品侧）：只读探测注册表里的母仓/肢体仓，落 data/runtime/repo_pulse.json
        rp = run([python_exe, str(project_root / "scripts" / "governance" / "repo_pulse.py"), "--json"], 60)
        rp_entry: Dict[str, Any] = {"rc": int(rp.get("rc", -1))}
        try:
            rp_data = json.loads(rp.get("stdout") or "{}")
        except ValueError:
            rp_data = {}
        if isinstance(rp_data, dict):
            rp_entry["probed_at"] = rp_data.get("probed_at")
            rp_entry["summary"] = rp_data.get("summary")
        entry["repo_pulse"] = rp_entry
        entry["executed"].append("PATROL:repo_pulse (连仓脉动)")
        # 知识图谱刷新（产品侧）：docs/repos/code/memory → engine/data/{knowledge_graph.json,kg_lite.json,kg_skeleton.json,...}
        kg = run([python_exe, str(project_root / "scripts" / "search" / "build_product_kg.py"), "--json"], 120)
        kg_entry: Dict[str, Any] = {"rc": int(kg.get("rc", -1))}
        try:
            kg_data = json.loads(kg.get("stdout") or "{}")
        except ValueError:
            kg_data = {}
        if isinstance(kg_data, dict):
            kg_entry["built_at"] = kg_data.get("built_at")
            kg_entry["counts"] = kg_data.get("counts")
        entry["knowledge_graph"] = kg_entry
        entry["executed"].append("PATROL:build_product_kg (知识图谱刷新)")
        # 防壁检测器巡检（纯本地只读扫描 → data/firewall/latest_verdict.json + attack_log.jsonl）
        fd = run([python_exe, str(project_root / "scripts" / "firewall" / "detector.py"), "--scan", "--json"], 60)
        fd_entry: Dict[str, Any] = {"rc": int(fd.get("rc", -1))}
        try:
            fd_data = json.loads((fd.get("stdout") or "").strip().splitlines()[-1]) if (fd.get("stdout") or "").strip() else {}
        except (ValueError, IndexError):
            fd_data = {}
        if isinstance(fd_data, dict):
            fd_entry["verdict"] = fd_data.get("verdict")
            fd_entry["data_quality"] = fd_data.get("data_quality")
            fd_entry["ts"] = fd_data.get("ts")
            fd_entry["suspicious_signal_count"] = fd_data.get("suspicious_signal_count")
        if fd_entry["rc"] != 0:
            fd_entry["error"] = str(fd.get("stderr") or "")[-200:]
        entry["firewall_detector"] = fd_entry
        entry["executed"].append("PATROL:firewall_detector (防壁检测)")
        now = datetime.now(timezone.utc)
        # PATROL-33：跨项目记忆 · 宿主记忆目录只读导入（due 6h）
        if _is_due(state.get("last_memory_mirror_at"), 6, now):
            ing = run([python_exe, str(project_root / "scripts" / "agent" / "memory_cli.py"), "ingest", "--scope", "user", "--json"], 120)
            ing_entry: Dict[str, Any] = {"ran": True, "ingest_rc": int(ing.get("rc", -1))}
            try:
                ing_data = json.loads(ing.get("stdout") or "{}")
            except ValueError:
                ing_data = {}
            if isinstance(ing_data, dict):
                ing_entry.update({
                    "files_scanned": ing_data.get("files_scanned"),
                    "inserted": ing_data.get("inserted"),
                    "updated": ing_data.get("updated"),
                    "unchanged": ing_data.get("unchanged"),
                    "skipped": ing_data.get("skipped"),
                    "note": ing_data.get("note"),
                })
            entry["memory_mirror"] = ing_entry
            entry["executed"].append("PATROL-33:memory_cli ingest --scope user (跨项目记忆导入)")
            state["last_memory_mirror_at"] = entry["ts"]
        else:
            entry["memory_mirror"] = {"ran": False, "reason": "not_due"}
        # PATROL-40：周度复盘编排（due 7d）
        if _is_due(state.get("last_weekly_review_at"), 168, now):
            wr = run([python_exe, str(project_root / "scripts" / "governance" / "weekly_review_orchestrator.py")], 900)
            entry["weekly_review"] = {"ran": True, "rc": int(wr.get("rc", -1))}
            entry["executed"].append("PATROL-40:weekly_review_orchestrator")
            state["last_weekly_review_at"] = entry["ts"]
        else:
            entry["weekly_review"] = {"ran": False, "reason": "not_due"}
        # 0.6.4 U-03：后台周期能力接入产品调度（guardian / self_heal / nightwatch / survival）
        if _is_due(state.get("last_guardian_tick_at"), 6, now):
            gd = run([python_exe, str(project_root / "scripts" / "guardian" / "guardian_loop.py"), "--single-tick"], 120)
            entry["guardian"] = {"ran": True, "rc": int(gd.get("rc", -1))}
            entry["executed"].append("PATROL:guardian_loop --single-tick (守护心跳)")
            state["last_guardian_tick_at"] = entry["ts"]
        else:
            entry["guardian"] = {"ran": False, "reason": "not_due"}
        if _is_due(state.get("last_self_heal_at"), 6, now):
            sh = run([python_exe, str(project_root / "scripts" / "self_heal" / "medic_entry.py"), "check"], 60)
            entry["self_heal"] = {"ran": True, "rc": int(sh.get("rc", -1))}
            entry["executed"].append("PATROL:self_heal medic check (自愈体检)")
            state["last_self_heal_at"] = entry["ts"]
        else:
            entry["self_heal"] = {"ran": False, "reason": "not_due"}
        if _is_due(state.get("last_nightwatch_at"), 24, now):
            nw = run([python_exe, str(project_root / "scripts" / "nightwatch" / "watchman.py"), "--once", "--dry-run"], 60)
            entry["nightwatch"] = {"ran": True, "rc": int(nw.get("rc", -1))}
            entry["executed"].append("PATROL:nightwatch --once --dry-run (守夜观察)")
            state["last_nightwatch_at"] = entry["ts"]
        else:
            entry["nightwatch"] = {"ran": False, "reason": "not_due"}
        if _is_due(state.get("last_survival_snapshot_at"), 24, now):
            lineage = project_root / "data" / "king_evolution" / "lineage.jsonl"
            if lineage.is_file():
                sv = run([python_exe, str(project_root / "scripts" / "survival" / "snapshot_lineage.py"), "--digest-only"], 120)
                entry["survival"] = {"ran": True, "rc": int(sv.get("rc", -1))}
                entry["executed"].append("PATROL:survival snapshot_lineage --digest-only (血缘备份)")
            else:
                entry["survival"] = {"ran": False, "reason": "no_lineage"}
            state["last_survival_snapshot_at"] = entry["ts"]
        else:
            entry["survival"] = {"ran": False, "reason": "not_due"}
        # 有界 RSI 五相位（原 daemon 相位 10/30/50/70/90）：每周期必跑，只记 rc
        entry["rsi"] = {}
        for phase in _rsi_phases(project_root):
            res = run([python_exe, "-c", phase["code"]], int(phase["timeout"]))
            entry["rsi"][phase["key"]] = int(res.get("rc", -1))
            entry["executed"].append(phase["label"])
        entry["error"] = None
    except Exception as exc:  # noqa: BLE001
        entry["error"] = f"{type(exc).__name__}: {exc}"

    # 收件箱周期摘要（单发行包没有旧 daemon，必须有核心侧生产者，否则邮件页永远空箱）
    writer = outbox_writer
    if writer is None and Path(state_path) == STATE_PATH:
        writer = _default_outbox_writer
    if writer is not None:
        digest = _core_digest_payload(entry)
        try:
            item_id = writer(**digest)
        except Exception as exc:  # noqa: BLE001
            entry["core_digest"] = {"emitted": False, "title": digest["title"], "error": f"{type(exc).__name__}: {exc}"}
        else:
            entry["core_digest"] = {"emitted": bool(item_id), "id": item_id, "title": digest["title"]}
            if item_id:
                entry["executed"].append("PATROL:core_digest (收件箱摘要)")

    state["schema"] = "siqqis.core_scheduler.v1"
    state["updated_at"] = entry["ts"]
    state["profile"] = "product"
    state["cycles"] = int(state.get("cycles") or 0) + 1
    state["last_run"] = entry
    _write_state(state_path, state)
    return entry


def start_scheduler(*, stop_event: Optional[threading.Event] = None) -> threading.Event:
    """启动后台守护线程（仅 serve.main 在 siqqis-core 下调用）。"""
    stop = stop_event or threading.Event()
    cfg = scheduler_config()

    def _loop() -> None:
        if cfg["initial_delay_s"] > 0 and stop.wait(cfg["initial_delay_s"]):
            return
        while not stop.is_set():
            try:
                run_cycle()
            except Exception:  # noqa: BLE001
                pass
            if stop.wait(cfg["interval_s"]):
                break

    t = threading.Thread(target=_loop, name="siqqis-core-scheduler", daemon=True)
    t.start()
    return stop


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="硅炁 Core 后台调度（产品硬不变量周期）")
    ap.add_argument("--once", action="store_true", help="立即跑一个周期并打印结果")
    ap.add_argument("--state", default=str(STATE_PATH))
    args = ap.parse_args(argv)
    if args.once:
        entry = run_cycle(state_path=Path(args.state))
        print(json.dumps(entry, ensure_ascii=False, indent=2))
        return 0
    print(json.dumps(scheduler_config(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
