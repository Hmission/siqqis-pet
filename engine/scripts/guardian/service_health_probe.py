"""guardian 服务健康探针 — ADR-0195 纯观测版 (2026-06-08)。

职责:
  1. SSOT 动态加载全部 HTTP 服务 → 覆盖率 100%
  2. TCP 端口探针（纯观测，不执行 restart）
  3. lifecycle_monitor 进程存活检查（纯观测）
  4. 异常时写 data/alerts/ 告警文件

设计: ADR-0195-single-restart-controller-downgrade-l2-l3.md
      NSSM 是唯一 restart 控制器，guardian 降权为纯观测层。
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

# ── 常量 ─────────────────────────────────────────────────────────────────────
_ROOT = Path(__file__).resolve().parents[2]
_SSOT_PATH = _ROOT / "data" / "port_service_map.json"
_SUBPROC_NO_WINDOW: int = 0x08000000 if os.name == "nt" else 0

# [ADR-0195] L3 revive 常量已移除 — NSSM 是唯一 restart 控制器

# ── 工具函数 ─────────────────────────────────────────────────────────────────

def _silent_run(args: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
    """subprocess.run 静默包装：自动注入 CREATE_NO_WINDOW + 编码防御。"""
    if os.name == "nt":
        cf = kwargs.pop("creationflags", 0) | _SUBPROC_NO_WINDOW
        kwargs["creationflags"] = cf
    if kwargs.get("text") or kwargs.get("encoding"):
        kwargs.setdefault("encoding", "utf-8")
        kwargs.setdefault("errors", "replace")
    return subprocess.run(args, **kwargs)


def _now_iso() -> str:
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


def _probe_port(port: int, host: str = "127.0.0.1", timeout: float = 2.0) -> bool:
    """轻量端口探针：socket connect，成功返回 True。"""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except (OSError, socket.timeout):
        return False


# ── SSOT 动态加载（ADR-0193 D1）───────────────────────────────────────────────

def _load_services_from_ssot() -> list[dict[str, Any]]:
    """从 port_service_map.json 加载所有活跃 HTTP 服务。

    排除：
      - retired=true / deprecated=true 的服务
      - nssm=null 的服务（king-daemon、worker 等无 NSSM 管理）
    返回：[{"name": "prod-api", "port": 8001, "nssm": "onetake-prod-api"}, ...]
    """
    services: list[dict[str, Any]] = []
    try:
        _data = json.loads(_SSOT_PATH.read_text(encoding="utf-8"))
        for port_str, svc in _data.get("services", {}).items():
            if svc.get("retired") or svc.get("deprecated"):
                continue
            if not svc.get("nssm"):
                continue
            services.append({
                "name": svc["name"],
                "port": int(port_str),
                "nssm": svc["nssm"],
                "product_group": svc.get("product_group", ""),
            })
    except Exception:
        pass  # SSOT 不可用时不阻塞 guardian（降级返回空列表）
    return services


# [ADR-0195] _try_revive_service / _revive_lifecycle_monitor 已移除
# NSSM 是唯一 restart 控制器，guardian 降权为纯观测层。
# 紧急重启请使用: python scripts/ops/emergency_restart.py <nssm_name>


# ── 主入口 ───────────────────────────────────────────────────────────────────

def step_service_health(ctx: dict[str, Any]) -> dict[str, Any]:
    """L3 服务存活探针 — 纯观测版（ADR-0195）。

    1. SSOT 动态加载活跃 HTTP 服务列表
    2. TCP 端口探针全部服务（只记录，不 restart）
    3. 检查 lifecycle_monitor 进程存活（只记录，不 restart）
    4. 异常时写 data/alerts/ 告警文件
    """
    result: dict[str, Any] = {
        "ts": _now_iso(),
        "tick": ctx["tick_no"],
        "services": {},
        "monitor_alive": None,
        "alerts_written": [],
    }

    _alert_dir = _ROOT / "data" / "alerts"

    # ── 1. SSOT 动态加载活跃服务 ─────────────────────────────────────
    _all_services = _load_services_from_ssot()

    # ── 2. 全服务端口探针（纯观测） ──────────────────────────────────
    for svc in _all_services:
        svc_name = svc["name"]
        svc_port = svc["port"]
        nssm_name = svc["nssm"]

        alive = _probe_port(svc_port)
        result["services"][svc_name] = {
            "port": svc_port, "nssm": nssm_name, "alive": alive,
        }

        if not alive:
            try:
                _alert_dir.mkdir(parents=True, exist_ok=True)
                _alert_file = _alert_dir / f"guardian_alert_{svc_name}.json"
                _alert_file.write_text(json.dumps({
                    "ts": _now_iso(),
                    "source": "guardian_service_health",
                    "service": svc_name,
                    "port": svc_port,
                    "nssm": nssm_name,
                    "alive": False,
                    "message": f"guardian L3 探测 {svc_name}:{svc_port} 不可达（ADR-0195: 纯观测，等待 NSSM 自恢复）",
                }, ensure_ascii=False, indent=2), encoding="utf-8")
                result["alerts_written"].append(str(_alert_file))
            except Exception:
                pass

    # ── 3. SSOT 覆盖信息写入结果 ──────────────────────────────────────
    result["ssot_services_loaded"] = len(_all_services)
    result["ssot_services_alive"] = sum(
        1 for s in result["services"].values() if s["alive"]
    )
    result["ssot_services_down"] = sum(
        1 for s in result["services"].values() if not s["alive"]
    )

    # ── 4. lifecycle_monitor 存活检查（纯观测） ──────────────────────
    try:
        _r = _silent_run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-Process -Name python -EA SilentlyContinue | "
             "Where-Object { $_.CommandLine -like '*service_lifecycle_monitor*' }).Id"],
            capture_output=True, text=True, timeout=5,
            encoding="utf-8", errors="replace",
        )
        _pids = [p.strip() for p in (_r.stdout or "").split() if p.strip()]
        result["monitor_alive"] = len(_pids) > 0
        if not _pids:
            try:
                _alert_dir.mkdir(parents=True, exist_ok=True)
                _alert_file = _alert_dir / "guardian_alert_lifecycle_monitor.json"
                _alert_file.write_text(json.dumps({
                    "ts": _now_iso(),
                    "source": "guardian_service_health",
                    "service": "lifecycle_monitor",
                    "alive": False,
                    "message": "lifecycle_monitor 进程不存在（ADR-0195: 纯观测，NSSM 负责自动重启）",
                }, ensure_ascii=False, indent=2), encoding="utf-8")
                result["alerts_written"].append(str(_alert_file))
            except Exception:
                pass
    except Exception as _exc:
        result["monitor_alive"] = None
        result["monitor_check_error"] = str(_exc)

    return result
