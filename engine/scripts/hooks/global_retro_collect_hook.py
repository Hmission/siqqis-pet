"""Return deferred hook: run global retro recon collect/readback for major tasks."""

from __future__ import annotations

import json
import logging
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parent.parent.parent
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


def _should_collect(ctx: dict) -> tuple[bool, str]:
    """Decide whether this return should trigger heavy retro recon collection."""
    status = str(ctx.get("status") or "success")
    if status == "failed":
        return True, "status_failed"

    changed_files = ctx.get("changed_files") or []
    duration = float(ctx.get("duration") or 0)
    has_governance = bool(ctx.get("has_governance"))
    trace = ctx.get("trace") or {}
    risk = str(trace.get("risk") or "").lower()

    if len(changed_files) >= 3:
        return True, "files>=3"
    if duration >= 120:
        return True, "duration>=120s"
    if has_governance:
        return True, "has_governance"
    if risk in {"high", "critical"}:
        return True, f"risk={risk}"
    return False, "not_major"


def _run_collect(topic: str, domain: str, timeout_s: int) -> dict:
    cmd = [
        sys.executable,
        str(_ROOT / "scripts" / "governance" / "global_retro_recon.py"),
        "collect",
        "--topic",
        topic,
        "--domain",
        domain,
        "--docs",
        "9D",
        "--docs",
        "治理",
        "--docs",
        "链路",
        "--timeout",
        "20",
    ]
    proc = subprocess.run(
        cmd,
        cwd=str(_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
        creationflags=_NO_WINDOW,
    )
    payload = {
        "exit_code": proc.returncode,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }
    if proc.returncode == 0 and proc.stdout.strip():
        try:
            payload["parsed"] = json.loads(proc.stdout.strip().splitlines()[-1])
        except Exception:
            pass
    return payload


def _run_readback(topic: str, timeout_s: int) -> dict:
    cmd = [
        sys.executable,
        str(_ROOT / "scripts" / "governance" / "global_retro_recon.py"),
        "readback",
        "--last",
        "5",
        "--topic",
        topic,
    ]
    proc = subprocess.run(
        cmd,
        cwd=str(_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
        creationflags=_NO_WINDOW,
    )
    payload = {
        "exit_code": proc.returncode,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }
    if proc.returncode == 0 and proc.stdout.strip():
        try:
            payload["parsed"] = json.loads(proc.stdout.strip())
        except Exception:
            pass
    return payload


def global_retro_collect_hook(ctx: dict) -> dict:
    """Hook entrypoint registered in return deferred phase."""
    should_run, reason = _should_collect(ctx)
    if not should_run:
        return {"hook": "global_retro_collect", "status": "skipped", "reason": reason}

    trace_id = str(ctx.get("trace_id") or "unknown")
    agent_id = str(ctx.get("agent_id") or "unknown")
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    topic = f"auto-return-{day}"
    domain = "治理"
    result = {
        "hook": "global_retro_collect",
        "status": "triggered",
        "reason": reason,
        "trace_id": trace_id,
        "agent_id": agent_id,
        "topic": topic,
    }
    try:
        collect_res = _run_collect(topic=topic, domain=domain, timeout_s=90)
        result["collect"] = collect_res
        if collect_res.get("exit_code") != 0:
            result["status"] = "collect_failed"
            return result

        readback_res = _run_readback(topic=topic, timeout_s=30)
        result["readback"] = readback_res
        if readback_res.get("exit_code") != 0:
            result["status"] = "readback_failed"
            return result
        return result
    except subprocess.TimeoutExpired as e:
        logger.warning("global_retro_collect_hook timeout: %s", e)
        result["status"] = "timeout"
        result["error"] = str(e)
        return result
    except Exception as e:
        logger.warning("global_retro_collect_hook failed: %s", e)
        result["status"] = "error"
        result["error"] = str(e)
        return result
