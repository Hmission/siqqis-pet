"""Guardian daemon cross-revival step — EXP-034 (2026-06-18)

守护进程 (king_agent_daemon) 僵死时，Guardian 负责检测并拉起。
与 api/king_heartbeat.py 中的主服务互保形成双层防护。
"""
from __future__ import annotations

from utils.storage_roots import get_king_evolution_root as _KER  # P3 拆桥
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from scripts.guardian._guardian_common import _ROOT, _silent_run, _now_iso

_DAEMON_HEARTBEAT = _KER() / "heartbeat.json"
_DAEMON_SCRIPT = _ROOT / "king_agent_daemon.py"
_COMPANION_SCRIPT = _ROOT / "scripts" / "ops" / "daemon_heartbeat_companion.py"
_DAEMON_TIMEOUT_S = 120
_PORT = 8099


def _pid_exists(pid: int) -> bool:
    try:
        import psutil
        return psutil.pid_exists(pid)
    except Exception:
        return False


def _pid_on_port(port: int) -> int | None:
    try:
        r = subprocess.run(
            ["netstat", "-ano"],
            capture_output=True, text=True, timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0, encoding="utf-8", errors="replace",
        )
        for line in r.stdout.splitlines():
            if f":{port}" in line and "LISTENING" in line:
                parts = line.strip().split()
                if parts:
                    try:
                        return int(parts[-1])
                    except ValueError:
                        pass
    except Exception:
        pass
    return None


def _try_start_daemon() -> dict[str, Any]:
    """尝试启动守护进程。优先 king_agent_daemon.py，失败则用伴生脚本。"""
    scripts = [
        (_DAEMON_SCRIPT, "daemon_full"),
        (_COMPANION_SCRIPT, "companion_l0"),
    ]
    for script_path, mode in scripts:
        if not script_path.exists():
            continue
        if mode == "daemon_full":
            try:
                from scripts.ops import siqqis_core_boot

                res = siqqis_core_boot.start_one("daemon", wait=False)
                pid = res.get("pid")
                if res.get("result") == "already_up":
                    return {"started": True, "pid": pid, "mode": "daemon_full_already_up"}
                if pid and _pid_exists(int(pid)):
                    return {"started": True, "pid": pid, "mode": mode}
                return {"started": False, "mode": mode, "error": f"boot_result={res.get('result')}"}
            except Exception as e:
                return {"started": False, "mode": mode, "error": str(e)[:200]}
        try:
            kwargs = {}
            if sys.platform == "win32":
                kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
            proc = subprocess.Popen(
                [sys.executable, str(script_path)],
                cwd=str(_ROOT),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                **kwargs,
            )
            time.sleep(1)
            if _pid_exists(proc.pid):
                return {"started": True, "pid": proc.pid, "mode": mode}
        except Exception as e:
            return {"started": False, "mode": mode, "error": str(e)[:200]}
    return {"started": False, "error": "no_script_available"}


def step_daemon_guard(ctx: dict[str, Any]) -> dict[str, Any]:
    """Guardian 每 N tick 检测 daemon 存活，僵死则自动拉起。

    检测逻辑:
    1. 读取 daemon heartbeat.json → 获取 pid + timestamp
    2. 校验 PID 是否存活
    3. 校验心跳是否在超时范围内
    4. 异常时尝试拉起
    """
    cfg = ctx.get("cfg") or {}
    daemon_cfg = cfg.get("daemon_guard") or {}
    if not daemon_cfg.get("enabled", True):
        return {"skip": True, "reason": "disabled"}

    every = max(1, int(daemon_cfg.get("every_n_tick") or 5))
    if int(ctx.get("tick_no") or 0) % every != 0:
        return {"skip": True, "reason": f"every_{every}_ticks"}

    result: dict[str, Any] = {"ts": _now_iso(), "tick": ctx.get("tick_no")}

    # 1. 读心跳
    if not _DAEMON_HEARTBEAT.exists():
        result["heartbeat_file"] = "missing"
        # 文件缺失 ≠ 进程死：端口有人时禁止双起（2026-09-19 W1 修正）
        port_pid = _pid_on_port(_PORT)
        result["port_8099_pid"] = port_pid
        if port_pid:
            result["verdict"] = "alive_no_heartbeat"
            result["action"] = "observe"
            return result
        result["action"] = "revive"
        revive = _try_start_daemon()
        result["revive"] = revive
        return result

    try:
        hb = json.loads(_DAEMON_HEARTBEAT.read_text(encoding="utf-8"))
    except Exception as e:
        result["heartbeat_read_error"] = str(e)[:120]
        return result

    hb_pid = hb.get("pid")
    hb_status = hb.get("status", "")
    ts_str = hb.get("timestamp", "")
    hb_age = None

    if ts_str:
        try:
            hb_dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
            hb_age = (datetime.now(timezone.utc) - hb_dt).total_seconds()
        except Exception:
            pass

    result["hb_pid"] = hb_pid
    result["hb_status"] = hb_status
    result["hb_age_s"] = round(hb_age, 1) if hb_age else None

    # 2. 状态判断
    if hb_status == "stopped":
        result["verdict"] = "ok_stopped_clean"
        return result

    pid_alive = hb_pid and _pid_exists(int(hb_pid))
    result["pid_alive"] = pid_alive
    if "loop_age_s" in hb:
        result["loop_age_s"] = hb["loop_age_s"]

    if pid_alive and hb_age is not None and hb_age <= _DAEMON_TIMEOUT_S:
        result["verdict"] = "healthy"
        return result

    if pid_alive:
        # 活着但心跳旧：禁止双起（2026-09-19 W1 修正）。
        # 旧版在此盲走 revive → 新实例 1s 内亡（8099 被占）→ 落到伴生脚本缺失 →
        # 误报 "no_script_available"，并在收件箱留下「自动拉起失败」的假因果。
        # 心跳已与主循环解耦（daemon/tasks.py:start_heartbeat_writer）：
        # 此处 stale 只可能是心跳线程死/进程卡死——留给告警面，不动进程。
        result["verdict"] = "alive_stale"
        result["reason"] = f"hb_stale_{hb_age:.0f}s" if hb_age is not None else "hb_stale"
        result["action"] = "observe"
        return result

    # 3. 进程不活 → 拉起（先清端口僵尸）
    reason_parts = []
    if not pid_alive:
        reason_parts.append("pid_dead")
    if hb_age is not None and hb_age > _DAEMON_TIMEOUT_S:
        reason_parts.append(f"stale_{hb_age:.0f}s")
    result["reason"] = ",".join(reason_parts) or "unknown"

    # 检查端口是否被僵尸占用
    port_pid = _pid_on_port(_PORT)
    result["port_8099_pid"] = port_pid
    if port_pid and (not hb_pid or port_pid != int(hb_pid)):
        result["port_zombie"] = True
        result["port_zombie_detail"] = f"port_8099_occupied_by_{port_pid}_expected_{hb_pid}"
        # EXP-034 L1-1: 先杀僵尸再拉起，防止 revive 因端口占用失败
        try:
            if sys.platform == "win32":
                _silent_run(["taskkill", "/PID", str(port_pid), "/F"], timeout=10)
            else:
                os.kill(int(port_pid), 9)
            time.sleep(0.5)
            if _pid_on_port(_PORT) is None:
                result["port_zombie_killed"] = True
            else:
                result["port_zombie_killed"] = False
                result["port_zombie_kill_error"] = "port_still_occupied_after_kill"
        except Exception as e:
            result["port_zombie_killed"] = False
            result["port_zombie_kill_error"] = str(e)[:200]

    result["action"] = "revive"
    revive = _try_start_daemon()
    result["revive"] = revive
    return result
