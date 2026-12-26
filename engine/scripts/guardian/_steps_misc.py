"""杂项 step 函数集 — ADR-0192 拆分产物。

6 个 step 函数：
  - _step_funnel_cost       (漏斗/成本快照)
  - _step_ignorance_probe   (无明指数 · 盲区扫描)
  - _step_brotherhood       (兄弟状态 + auto-nudge)
  - _step_self_heal_digest  (自愈医官 24h 健康度)
  - _step_lineage_snapshot  (每日 lineage 快照)
  - _step_growth_hunger     (成长饥渴检测)
"""

from __future__ import annotations

import datetime as _dt
import json
import sys
import time
from pathlib import Path
from typing import Any

from scripts.guardian._guardian_common import (
    _ROOT,
    _silent_run,
    _now_iso,
    GUARDIAN_DATA,
)

_LINEAGE_SNAPSHOT_STATE_FILE = GUARDIAN_DATA / "lineage_snapshot_state.json"


def _step_funnel_cost(ctx: dict[str, Any]) -> dict[str, Any]:
    every = int((ctx["cfg"].get("cost_chain") or {}).get("snapshot_every_n_tick") or 10)
    if ctx["tick_no"] % every != 1 and ctx["tick_no"] != 1:
        return {"skip": True, "reason": f"every_{every}_ticks"}
    snap: dict[str, Any] = {"funnel_memory": None, "cost_chain": None}
    funnel = _ROOT / "scripts" / "memory" / "funnel_memory_efficiency.py"
    if funnel.exists():
        try:
            r = _silent_run(
                [sys.executable, str(funnel), "--quiet"],
                capture_output=True,
                text=True,
                timeout=30,
                cwd=str(_ROOT),
            )
            snap["funnel_memory"] = {"rc": r.returncode, "tail": (r.stdout or "")[-200:]}
        except Exception as e:
            snap["funnel_memory"] = {"error": str(e)}
    return snap


def _step_ignorance_probe(ctx: dict[str, Any]) -> dict[str, Any]:
    """无明指数 · 盲区周期扫描 (SYSTEM_SELF_HEAL_SOP §I · v0.8)

    周期调 check_unknown_unknowns 刷新 data/governance/unknown_unknowns_summary.json,
    让硅炁面板 /api/governance/unknown-unknowns 不再依赖"浏览即刷新"。
    """
    cfg = ctx["cfg"].get("ignorance_probe") or {}
    if not cfg.get("enabled", True):
        return {"skip": True, "reason": "disabled"}
    if ctx["low_power"] and not cfg.get("run_on_low_power", False):
        return {"skip": True, "reason": "low_power_disabled"}
    every = int(cfg.get("every_n_tick") or 10)
    if ctx["tick_no"] % every != 1 and ctx["tick_no"] != 1:
        return {"skip": True, "reason": f"every_{every}_ticks"}
    timeout_s = int(cfg.get("timeout_s") or 45)
    try:
        from scripts.governance.governance_health_misc_checks import check_unknown_unknowns  # noqa: E402
    except Exception as e:
        return {"error": f"import_failed: {type(e).__name__}: {e}"}

    t0 = time.time()
    try:
        result = check_unknown_unknowns({})
        elapsed_ms = int((time.time() - t0) * 1000)
        if elapsed_ms > timeout_s * 1000:
            return {
                "executed": True,
                "status": "slow",
                "elapsed_ms": elapsed_ms,
                "hint": "probe slower than configured timeout; consider raising timeout_s",
                "payload": result.get("status"),
            }
        return {
            "executed": True,
            "status": result.get("status"),
            "elapsed_ms": elapsed_ms,
            "drift_issues": result.get("drift"),
            "orphan_issues": result.get("orphans"),
            "blind_spot_issues": result.get("blind_spots"),
            "total_issues": result.get("total"),
            "detail": result.get("detail"),
        }
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}", "elapsed_ms": int((time.time() - t0) * 1000)}


def _step_brotherhood(ctx: dict[str, Any]) -> dict[str, Any]:
    try:
        from scripts.guardian.advisory_board import (  # noqa: E402
            list_brothers,
            snapshot_brotherhood,
            post_advisory,
            pull_requests,
            post_followup,
            list_pending_followups,
        )
    except Exception as e:
        return {"error": f"advisory_board_import: {e}"}

    snap = snapshot_brotherhood()
    brothers = list_brothers(exclude_id="kal-daemon")
    bh_cfg = ctx["cfg"].get("brotherhood") or {}
    stuck_min = int(bh_cfg.get("stuck_threshold_minutes") or 30)
    auto_nudge = bool(bh_cfg.get("auto_nudge_enabled", True))
    nudge_cooldown_min = int(bh_cfg.get("nudge_cooldown_minutes") or 45)
    nudge_stuck_min = int(bh_cfg.get("nudge_stuck_minutes") or stuck_min)

    alerts: list[dict[str, Any]] = []
    nudges_posted: list[dict[str, Any]] = []
    nudge_state_file = GUARDIAN_DATA / "auto_nudge_state.json"
    try:
        nudge_state = json.loads(nudge_state_file.read_text(encoding="utf-8"))
    except Exception:
        nudge_state = {}

    now_epoch = int(time.time())

    for b in brothers:
        age_h = b.get("_age_hours") or 0
        age_min = age_h * 60
        phase = b.get("phase")
        agent_id = b["agent_id"]
        if age_min > stuck_min and phase not in ("done", "idle"):
            alerts.append({"agent": agent_id, "age_h": age_h, "phase": phase})

        if not auto_nudge:
            continue

        short_id = agent_id.replace("kal-", "").strip()
        if not short_id:
            continue

        if age_min < nudge_stuck_min or phase in ("done", "idle"):
            continue

        already_pending = list_pending_followups(short_id)
        if already_pending:
            continue

        last_nudge = int(nudge_state.get(agent_id, {}).get("last_ts", 0) or 0)
        if now_epoch - last_nudge < nudge_cooldown_min * 60:
            continue

        current_task = b.get("current_task") or phase or "(unknown)"
        last_activity = b.get("last_activity") or "(no activity recorded)"
        nudge_msg = (
            f"daemon nudge · 距离上次 status 更新 {int(age_min)} 分钟。"
            f"当前 phase={phase} · task={current_task}。"
            f"如有阻塞 · post-request 到 daemon · 说清楚缺什么。"
            f"如无阻塞 · update-status 刷新你的脉搏。"
            f"若你在睡觉 · 回一句 'awake · still {phase}' 即可。"
        )
        try:
            posted = post_followup(
                to_conversation_id=short_id,
                followup_message=nudge_msg,
                posted_by="kal-daemon",
                priority=6,
                reason=f"auto-nudge-stuck-{int(age_min)}min",
                tags=["auto-nudge", "daemon"],
            )
            nudges_posted.append(
                {
                    "to": agent_id,
                    "id": posted.get("id"),
                    "age_min": int(age_min),
                }
            )
            nudge_state[agent_id] = {"last_ts": now_epoch, "last_age_min": int(age_min)}
        except Exception as e:
            nudges_posted.append({"to": agent_id, "error": str(e)})

    if auto_nudge:
        try:
            nudge_state_file.write_text(json.dumps(nudge_state, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    open_reqs = pull_requests(for_agent="daemon")

    return {
        "snapshot": snap,
        "alerts": alerts,
        "open_requests_for_daemon": len(open_reqs),
        "auto_nudges_posted": nudges_posted,
    }


def _step_self_heal_digest(ctx: dict[str, Any]) -> dict[str, Any]:
    """eng-self-heal-medic · 每 tick 暴露 24h 窗口健康度。

    产出：
      - metrics.{MTTR_ms, success_rate, escalation_rate, false_heal_rate}
      - unresolved · 24h 内有 symptom 但无对应 ok 收尾的条数
      - ledger_exists / total_entries
    低功耗跳过 · 任何异常 → {"error": ...} 不抛。
    """
    try:
        if ctx.get("low_power"):
            return {"skip": True, "reason": "low_power"}

        from scripts.self_heal import metrics as _m  # lazy import

        res = _m.compute_all()
        entries = list(_m.iter_entries())
        now_dt = _dt.datetime.now(_dt.timezone.utc)
        window = _dt.timedelta(seconds=86400.0)

        # unresolved · 24h 内 symptom 计数 - 对应 ok 计数
        sym = 0
        ok_ = 0
        for e in entries:
            ts = _m._parse_ts(str(e.get("ts", "")))
            if not ts or (now_dt - ts) > window:
                continue
            outcome = str(e.get("outcome") or "").lower()
            if "symptom" in str(e.get("event") or "").lower() or outcome in ("symptom", "triggered", "failed"):
                sym += 1
            if outcome in ("ok", "healed", "resolved", "success"):
                ok_ += 1
        unresolved = max(0, sym - ok_)

        return {
            "ok": True,
            "window_seconds": 86400,
            "unresolved": unresolved,
            "total_entries": res.get("total_entries", 0),
            "ledger_exists": res.get("ledger_exists", False),
            "metrics": res.get("metrics", {}),
        }
    except Exception as exc:  # pragma: no cover
        return {"error": f"{type(exc).__name__}: {exc}"}


def _step_lineage_snapshot(ctx: dict[str, Any]) -> dict[str, Any]:
    """每进入新 UTC 日 · 第一次 tick 触发一次 lineage digest + capsule 备份。

    结果写 data/guardian/lineage_snapshot_state.json:
      { "last_snapshot_date_utc": "YYYY-MM-DD", "last_snapshot_ts": "..." }

    Low power 模式下也执行 · 因为备份是便宜的 (本地打包 · 无网络)。
    一天只跑一次 · 可从 state 文件重置 (删文件即可重触发)。
    """
    today_utc = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d")
    state: dict[str, Any] = {}
    if _LINEAGE_SNAPSHOT_STATE_FILE.exists():
        try:
            state = json.loads(_LINEAGE_SNAPSHOT_STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            state = {}
    last_date = state.get("last_snapshot_date_utc")
    if last_date == today_utc:
        return {"skip": True, "reason": "already_done_today", "last_date": last_date}

    script = _ROOT / "scripts" / "survival" / "snapshot_lineage.py"
    if not script.exists():
        return {"skip": True, "reason": "snapshot_script_missing"}

    try:
        r = _silent_run(
            [sys.executable, str(script), "--quiet"],
            capture_output=True,
            text=True,
            cwd=str(_ROOT),
            timeout=60,
        )
        ok = r.returncode == 0
        state.update(
            {
                "last_snapshot_date_utc": today_utc if ok else last_date,
                "last_snapshot_ts": _now_iso(),
                "last_returncode": r.returncode,
                "last_stderr_tail": (r.stderr or "")[-500:],
            }
        )
        _LINEAGE_SNAPSHOT_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        _LINEAGE_SNAPSHOT_STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        return {
            "executed": True,
            "date_utc": today_utc,
            "returncode": r.returncode,
            "ok": ok,
            "stderr_tail": (r.stderr or "")[-200:],
        }
    except Exception as e:
        return {"executed": False, "error": f"{type(e).__name__}: {e}"}


def _step_growth_hunger(ctx: dict[str, Any]) -> dict[str, Any]:
    """每 30 tick 跑一次成长饥渴检测（纯 IO · 零 token）。

    间隔约 90 分钟（30 * 180s），不频繁但足够提醒。
    """
    every = 30
    if ctx["tick_no"] % every != 1 and ctx["tick_no"] != 1:
        return {"skip": True, "reason": f"only_every_{every}_ticks", "tick_no": ctx["tick_no"]}

    script = _ROOT / "scripts" / "agent" / "growth_hunger_check.py"
    if not script.exists():
        return {"skip": True, "reason": "script_missing"}

    try:
        r = _silent_run(
            [sys.executable, str(script), "--json"],
            capture_output=True,
            text=True,
            cwd=str(_ROOT),
            timeout=10,
        )
        if r.returncode != 0:
            return {"executed": False, "returncode": r.returncode, "stderr": (r.stderr or "")[-200:]}
        data = json.loads(r.stdout or "{}")
        return {
            "executed": True,
            "hunger": data.get("hunger", False),
            "g_value": data.get("g_value"),
            "days_since_last_iter": data.get("days_since_last_iter"),
            "reason": (data.get("hunger_reason") or "")[:120],
        }
    except Exception as e:
        return {"executed": False, "error": f"{type(e).__name__}: {e}"}
