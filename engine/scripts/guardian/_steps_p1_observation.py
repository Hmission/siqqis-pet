"""P1 候选引擎观察 step 函数集 — ADR-0192 拆分产物。

3 个 step 函数：
  - _step_p1_engine_observation  (ADR-0029 · GWS 日频)
  - _step_p1_engine_observation_weekly  (ADR-0030 · SKL 168h)
  - _step_p1_review_reminder  (W13 · ADR 审阅到期提醒)
"""

from __future__ import annotations

import datetime as _dt
import json
import sys
from typing import Any

from scripts.guardian._guardian_common import (
    _ROOT,
    _now_iso,
)


def _step_p1_engine_observation(ctx: dict[str, Any], tick_record: dict[str, Any] | None = None) -> dict[str, Any]:
    """ADR-0029 · Global Workspace 晋升观察 · 日频 · 复用当前 tick 数据。

    SSOT: docs/adr/ADR-0029-global-workspace-engine-promotion-thresholds.md
    写 data/global_workspace/observation.jsonl · 每次 tick 追加一行。
    """
    try:
        if ctx.get("low_power"):
            return {"skip": True, "reason": "low_power"}

        sys.path.insert(0, str(_ROOT))
        from scripts.governance.observe_global_workspace_need import (  # type: ignore
            observe,
            append_observation,
        )

        obs = observe(tick=tick_record or {})
        append_observation(obs)
        return {
            "ran": True,
            "T1_hit": obs["T1"]["hit"],
            "T2_hit": obs["T2"]["hit"],
            "T3_hit": obs["T3"]["hit"],
            "promote_recommended": obs["promote_recommended"],
            "concurrent_signals": obs["T1"]["concurrent_signal_count"],
            "attention_miss_7d": obs["T2"]["attention_miss_recent_7d"],
            "advisory_bytes": obs["T3"].get("bytes", 0),
        }
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def _step_p1_engine_observation_weekly(ctx: dict[str, Any]) -> dict[str, Any]:
    """ADR-0030 · Skill Library 晋升观察 · 168h · 扫 transcripts 比较重 · 一周一次。

    SSOT: docs/adr/ADR-0030-skill-library-engine-promotion-thresholds.md
    写 data/skill_library/usage_stats.json · 每周覆盖。
    """
    try:
        if ctx.get("low_power"):
            return {"skip": True, "reason": "low_power"}

        sk_dir = _ROOT / "data" / "skill_library"
        last_run_file = sk_dir / "last_run.json"
        sk_dir.mkdir(parents=True, exist_ok=True)

        interval_h = 168
        now_dt = _dt.datetime.now(_dt.timezone.utc)
        due = True
        if last_run_file.exists():
            try:
                last_ts = json.loads(last_run_file.read_text(encoding="utf-8") or "{}").get("ts")
                if last_ts:
                    last_dt = _dt.datetime.fromisoformat(str(last_ts).replace("Z", "+00:00"))
                    if (now_dt - last_dt) < _dt.timedelta(hours=interval_h):
                        due = False
            except Exception:
                due = True

        # 读缓存暴露（即使未 due）
        usage_file = sk_dir / "usage_stats.json"
        snapshot = {}
        if usage_file.exists():
            try:
                snapshot = json.loads(usage_file.read_text(encoding="utf-8-sig") or "{}")
            except Exception:
                pass

        if not due:
            return {
                "skip": True,
                "reason": f"not_due_yet_interval_{interval_h}h",
                "T1_hit": (snapshot.get("T1") or {}).get("hit"),
                "T2_hit": (snapshot.get("T2") or {}).get("hit"),
                "variance_ratio": (snapshot.get("T1") or {}).get("variance_ratio"),
            }

        # 到点：调子进程（避免阻塞 tick 线程）
        import subprocess as _sp

        res = _sp.run(
            [sys.executable, str(_ROOT / "scripts" / "governance" / "observe_skill_library_need.py")],
            cwd=str(_ROOT),
            capture_output=True,
            text=True,
            timeout=300,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        last_run_file.write_text(
            json.dumps({"ts": _now_iso(), "interval_hours": interval_h}, ensure_ascii=False),
            encoding="utf-8",
        )

        snapshot2 = {}
        if usage_file.exists():
            try:
                snapshot2 = json.loads(usage_file.read_text(encoding="utf-8-sig") or "{}")
            except Exception:
                pass
        return {
            "ran": True,
            "rc": res.returncode,
            "T1_hit": (snapshot2.get("T1") or {}).get("hit"),
            "T2_hit": (snapshot2.get("T2") or {}).get("hit"),
            "variance_ratio": (snapshot2.get("T1") or {}).get("variance_ratio"),
            "promote_recommended": snapshot2.get("promote_recommended"),
        }
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def _step_observation_surface_live(ctx: dict[str, Any], tick_record: dict[str, Any] | None = None) -> dict[str, Any]:
    """观测面自证契约 B 段 · 活体巡逻 · 6h 一次（O1/O2/O3）。

    SSOT: docs/platform/SIQQIS_OBSERVABILITY_SELF_EVIDENCE_UPGRADE_PLAN.md §4
    只观测不阻断：违反数落 data/governance/observability_surface_last_run.json，
    由上层告警消费；服务未起时 rc=2 记 unreachable，不当错误。
    """
    try:
        if ctx.get("low_power"):
            return {"skip": True, "reason": "low_power"}

        gov_dir = _ROOT / "data" / "governance"
        gov_dir.mkdir(parents=True, exist_ok=True)
        state_file = gov_dir / "observability_surface_last_run.json"
        interval_h = 6
        prev: dict[str, Any] = {}
        if state_file.exists():
            try:
                prev = json.loads(state_file.read_text(encoding="utf-8") or "{}")
            except Exception:
                prev = {}

        now_dt = _dt.datetime.now(_dt.timezone.utc)
        due = True
        last_ts = prev.get("ts")
        if last_ts:
            try:
                last_dt = _dt.datetime.fromisoformat(str(last_ts).replace("Z", "+00:00"))
                due = (now_dt - last_dt) >= _dt.timedelta(hours=interval_h)
            except Exception:
                due = True
        if not due:
            return {
                "skip": True,
                "reason": f"not_due_yet_interval_{interval_h}h",
                "violations": prev.get("violations"),
                "unreachable": prev.get("unreachable"),
            }

        import re
        import subprocess as _sp

        res = _sp.run(
            [sys.executable, str(_ROOT / "scripts" / "governance" / "observability_surface_check.py"), "--live"],
            cwd=str(_ROOT), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=180,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = (res.stdout or "") + "\n" + (res.stderr or "")
        m = re.search(r"\[B 活体\][^\n]*探测 (\d+) 端点 · 违反 (\d+) · 不可达 (\d+)", out)
        state = {
            "ts": _now_iso(),
            "interval_hours": interval_h,
            "rc": res.returncode,
            "probes": int(m.group(1)) if m else None,
            "violations": int(m.group(2)) if m else None,
            "unreachable": int(m.group(3)) if m else None,
        }
        if m is None:
            state["parse_error"] = True
            state["tail"] = out.strip().splitlines()[-3:]
        state_file.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        return {"ran": True, **state}
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def _step_p1_review_reminder(ctx: dict[str, Any]) -> dict[str, Any]:
    """W13 · P1 候选引擎 ADR 审阅到期提醒（每 24h gate）。

    数据锚：data/governance/p1_review_reminders.json（单份最新）
    gate：  data/governance/p1_review_reminder_last_run.json
    SSOT：  docs/sop/ENGINE_PROMOTION_OBSERVATION_SOP.md

    输出被 _step_render_advisory 读取 · due 时顶部高亮。
    任何异常 → {"error": ...} 不抛。
    """
    try:
        if ctx.get("low_power"):
            return {"skip": True, "reason": "low_power"}

        gov_dir = _ROOT / "data" / "governance"
        last_run_file = gov_dir / "p1_review_reminder_last_run.json"
        last_run_file.parent.mkdir(parents=True, exist_ok=True)

        interval_h = 24.0
        now_dt = _dt.datetime.now(_dt.timezone.utc)
        if last_run_file.exists():
            try:
                last_ts = json.loads(last_run_file.read_text(encoding="utf-8") or "{}").get("ts")
                if last_ts:
                    last_dt = _dt.datetime.fromisoformat(str(last_ts).replace("Z", "+00:00"))
                    if (now_dt - last_dt) < _dt.timedelta(hours=interval_h):
                        # gate 未到 · 但仍暴露既有快照，让 render 能高亮
                        snap_path = gov_dir / "p1_review_reminders.json"
                        if snap_path.exists():
                            try:
                                snap = json.loads(snap_path.read_text(encoding="utf-8"))
                                return {
                                    "skip": True,
                                    "reason": f"not_due_yet_interval_{interval_h}h",
                                    "due": snap.get("due", []),
                                    "due_count": snap.get("due_count", 0),
                                    "overdue_count": snap.get("overdue_count", 0),
                                }
                            except Exception:
                                pass
                        return {"skip": True, "reason": f"not_due_yet_interval_{interval_h}h"}
            except Exception:
                pass

        from scripts.governance.p1_engine_review_reminder import scan as _scan, write_snapshot as _ws

        res = _scan()
        _ws(res)

        ev_path = None
        ev_summary: dict[str, Any] = {}
        try:
            from scripts.governance.p1_evidence_bundle import compute_and_write  # type: ignore

            ev_path, ev_bundle = compute_and_write()
            g = ev_bundle.get("global_workspace") or {}
            s = ev_bundle.get("skill_library") or {}
            ev_summary = {
                "GWS_T1d": g.get("T1_trigger_days", 0),
                "GWS_T2d": g.get("T2_trigger_days", 0),
                "GWS_T3d": g.get("T3_trigger_days", 0),
                "SKL_T1d": s.get("T1_trigger_days", 0),
                "SKL_T2d": s.get("T2_trigger_days", 0),
            }
        except Exception as _e_ev:  # noqa: BLE001
            ev_summary = {"error": f"{type(_e_ev).__name__}: {_e_ev}"}

        last_run_file.write_text(
            json.dumps(
                {"ts": _now_iso(), "interval_hours": interval_h, "due_count": res.get("due_count", 0)},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return {
            "ran": True,
            "total_adrs": res.get("total_adrs", 0),
            "due_count": res.get("due_count", 0),
            "overdue_count": res.get("overdue_count", 0),
            "due": res.get("due", []),
            "evidence_bundle_path": str(ev_path) if ev_path else None,
            "evidence_trigger_days": ev_summary,
        }
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}
