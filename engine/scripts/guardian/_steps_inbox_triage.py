"""Guardian step: launch a bounded, non-blocking inbox triage shadow run."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict

BASE_DIR = Path(__file__).resolve().parent.parent.parent
_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _step_inbox_triage(ctx: Dict[str, Any]) -> Dict[str, Any]:
    try:
        from scripts.agent import inbox_triage_policy as policy

        config = policy.load_config()
        if not config.get("enabled"):
            return {"skip": True, "reason": "disabled", "config_error": config.get("config_error", "")}
        every = max(1, int(config.get("every_n_tick", 10)))
        tick_no = int(ctx.get("tick_no") or 0)
        if tick_no % every != 1 and tick_no != 1:
            return {"skip": True, "reason": f"only_every_{every}_ticks", "tick_no": tick_no}
        if ctx.get("low_power"):
            return {"skip": True, "reason": "low_power"}

        guard_cfg = ((ctx.get("cfg") or {}).get("inbox_triage") or {})
        guardian_mode = str(guard_cfg.get("guardian_mode") or "shadow")
        if guardian_mode not in ("shadow", "enforce"):
            return {"skip": True, "reason": f"invalid_guardian_mode:{guardian_mode}"}
        command = f"run-{guardian_mode}"
        script = BASE_DIR / "scripts" / "agent" / "inbox_triage.py"
        proc = subprocess.Popen(
            [sys.executable, str(script), command],
            cwd=str(BASE_DIR),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW,
            close_fds=True,
        )
        return {
            "ok": True,
            "spawned": True,
            "pid": proc.pid,
            "mode": guardian_mode,
            "tick_no": tick_no,
        }
    except Exception as exc:  # step must never crash the Guardian tick
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}