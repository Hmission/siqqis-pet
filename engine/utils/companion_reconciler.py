"""Companion 服务启动时自愈收敛。

设计动机（见 .cursor/rules/port-keepalive-sop.mdc §P2 自愈收敛）：
- `.env.production` 把 `SIQQIS_COMPANION_SERVICES=off` 写盘后，只能阻止
  "新启动的进程" 再拉起 companion；对**历史遗留的 companion 子进程**
  （例如昨日 SOP 诞生之前已常驻的 worker/scheduler/health/recovery）无追溯力。
- 本模块实现启动时的 "策略 ↔ 实例" 对账：
  * 若当前 profile 下的 companion 策略判定为 off，且有历史进程仍在跑
    （按 profile 严格隔离的 PID 文件 + 活进程检测），主动调用 manager 的
    `stop_xxx()` 把它干净停掉，并清理对应 PID/heartbeat。
  * 若策略为 on，本模块不做任何破坏性动作（启动/陈旧清理分别由
    manager 的 ensure_xxx_running + auto_startup_cleanup 覆盖）。

接入点：
- scripts/migration/auto_startup_cleanup.py::run_cleanup()（主路径，始终在服务启动前跑一次）
- start_review_server.py / start_production_server.py 的 load_dotenv 之后（双保险，
  避免 launcher 绕过 cleanup 时仍能自愈）

严格约束：
- 只处理**当前 profile** 下的 PID 文件（main_api_8000 互不影响 main_api_8001）。
- 不做 taskkill /T 广杀；全部走 manager 的 stop_xxx()（manager 内部即便用
  taskkill /T，也仅限本 service 的 subprocess group）。
"""

from __future__ import annotations

import importlib
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

# 根目录加入 sys.path，允许以独立脚本形式被 scripts/migration/auto_startup_cleanup 调用。
_THIS_DIR = Path(__file__).resolve().parent
_ROOT = _THIS_DIR.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


@dataclass(frozen=True)
class CompanionSpec:
    """单个 companion 服务的元数据（manager 模块 + 停服函数 + 状态函数）。"""

    name: str
    manager_module: str
    pid_filename: str
    heartbeat_filename: str
    policy_fn: str
    stop_fn: str
    status_fn: str


_COMPANIONS: List[CompanionSpec] = [
    CompanionSpec(
        name="video_task_worker",
        manager_module="services.video_task_worker_manager",
        pid_filename="video_task_worker.pid",
        heartbeat_filename="video_task_worker_heartbeat.json",
        policy_fn="companion_mode_enabled",
        stop_fn="stop_video_task_worker",
        status_fn="get_video_task_worker_status",
    ),
    CompanionSpec(
        name="background_scheduler",
        manager_module="services.background_scheduler_manager",
        pid_filename="background_scheduler.pid",
        heartbeat_filename="background_scheduler_heartbeat.json",
        policy_fn="companion_mode_enabled",
        stop_fn="stop_background_scheduler",
        status_fn="get_background_scheduler_status",
    ),
    CompanionSpec(
        name="health_monitor",
        manager_module="services.health_monitor_manager",
        pid_filename="health_monitor.pid",
        heartbeat_filename="health_monitor_heartbeat.json",
        policy_fn="companion_mode_enabled",
        stop_fn="stop_health_monitor",
        status_fn="get_health_monitor_status",
    ),
    CompanionSpec(
        name="startup_recovery",
        manager_module="services.startup_recovery_manager",
        pid_filename="startup_recovery.pid",
        heartbeat_filename="startup_recovery_heartbeat.json",
        policy_fn="companion_mode_enabled",
        stop_fn="stop_startup_recovery",
        status_fn="get_startup_recovery_status",
    ),
]


@dataclass
class ReconcileResult:
    """一次 reconcile 的聚合结果（供日志 + SOP 验证回看）。"""

    profile: str
    source: str
    actions: List[Dict[str, Any]] = field(default_factory=list)
    global_policy_on: bool = True
    errors: List[Dict[str, Any]] = field(default_factory=list)

    def add_action(self, **payload: Any) -> None:
        self.actions.append(payload)

    def add_error(self, spec_name: str, error: Exception) -> None:
        self.errors.append({"service": spec_name, "error": f"{type(error).__name__}: {error}"})

    def as_dict(self) -> Dict[str, Any]:
        return {
            "profile": self.profile,
            "source": self.source,
            "global_policy_on": self.global_policy_on,
            "actions": list(self.actions),
            "errors": list(self.errors),
            "stopped_count": sum(1 for a in self.actions if a.get("decision") == "stopped_off_policy"),
            "kept_count": sum(1 for a in self.actions if a.get("decision") == "kept_on_policy"),
            "idle_count": sum(1 for a in self.actions if a.get("decision") == "idle_no_instance"),
        }


def _current_profile() -> str:
    try:
        from services.runtime_supervisor import get_runtime_profile  # noqa: WPS433

        return get_runtime_profile()
    except Exception:
        port = str(os.getenv("PORT", "8001")).strip() or "8001"
        return f"main_api_{port}"


def _import_callable(module_path: str, name: str) -> Optional[Callable[..., Any]]:
    try:
        module = importlib.import_module(module_path)
    except Exception:
        return None
    fn = getattr(module, name, None)
    if callable(fn):
        return fn
    return None


def _resolve_pid_path(spec: CompanionSpec, profile: str) -> Path:
    """拿到 profile 作用域下的 PID 文件路径（命中 manager 约定）。"""
    try:
        from services.runtime_supervisor import runtime_health_path  # noqa: WPS433

        return runtime_health_path(spec.pid_filename, profile=profile, scoped=True)
    except Exception:
        from utils.storage_roots import get_runtime_health_root  # noqa: WPS433

        return get_runtime_health_root() / f"{Path(spec.pid_filename).stem}_{profile}.pid"


def _is_pid_alive(pid: Optional[int]) -> bool:
    if pid is None:
        return False
    try:
        pid_int = int(pid)
    except (TypeError, ValueError):
        return False
    if pid_int <= 0:
        return False
    try:
        from services.runtime_supervisor import pid_is_alive  # noqa: WPS433

        return bool(pid_is_alive(pid_int))
    except Exception:
        pass
    if os.name != "nt":
        try:
            os.kill(pid_int, 0)
            return True
        except (OSError, ProcessLookupError):
            return False
    try:
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid_int)
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong(0)
            ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
            return bool(ok) and exit_code.value == 259  # STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    except Exception:
        return False


def _hard_kill_pid(pid: int) -> bool:
    """兜底：当 manager.stop_xxx() 因 policy 分支走 inprocess 收尾、未能 taskkill
    历史子进程时，reconciler 用 PID 文件里读到的真实 PID 直接终止。
    只杀单 PID（不带 /T），配合 profile 严格隔离防误伤。"""
    if os.name == "nt":
        import subprocess

        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/F"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=6,
            )
        except Exception:
            return False
    else:
        try:
            import signal

            os.kill(int(pid), signal.SIGTERM)
        except (OSError, ProcessLookupError):
            return False
    # 轮询确认
    import time as _time

    for _ in range(8):
        if not _is_pid_alive(pid):
            return True
        _time.sleep(0.15)
    return not _is_pid_alive(pid)


def _remove_runtime_files(spec: "CompanionSpec", profile: str) -> None:
    """兜底清理 PID + heartbeat（当 manager.stop_xxx 未清时）。"""
    try:
        from services.runtime_supervisor import runtime_health_candidates  # noqa: WPS433

        paths = [
            *runtime_health_candidates(spec.pid_filename, profile=profile),
            *runtime_health_candidates(spec.heartbeat_filename, profile=profile),
        ]
    except Exception:
        return
    for p in paths:
        try:
            p.unlink()
        except FileNotFoundError:
            continue
        except OSError:
            continue


def _read_pid_from_file(path: Path) -> Optional[int]:
    if not path.exists():
        return None
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not raw:
        return None
    try:
        return int(raw.splitlines()[0].strip())
    except (ValueError, IndexError):
        return None


def _reconcile_one(spec: CompanionSpec, profile: str, result: ReconcileResult, *, global_on: bool) -> None:
    policy_fn = _import_callable(spec.manager_module, spec.policy_fn)
    stop_fn = _import_callable(spec.manager_module, spec.stop_fn)
    status_fn = _import_callable(spec.manager_module, spec.status_fn)

    if policy_fn is None or stop_fn is None:
        result.add_action(service=spec.name, decision="skip_manager_unavailable")
        return

    try:
        enabled = bool(policy_fn())
    except Exception as exc:
        result.add_error(spec.name, exc)
        return

    pid_path = _resolve_pid_path(spec, profile)
    pid = _read_pid_from_file(pid_path)
    alive = _is_pid_alive(pid)

    if enabled:
        result.add_action(
            service=spec.name,
            decision="kept_on_policy",
            pid=pid,
            alive=alive,
            pid_path=str(pid_path),
            policy_enabled=True,
        )
        return

    if not pid or not alive:
        result.add_action(
            service=spec.name,
            decision="idle_no_instance",
            pid=pid,
            alive=alive,
            pid_path=str(pid_path),
            policy_enabled=False,
            global_policy_on=global_on,
        )
        return

    try:
        stopped = bool(stop_fn())
    except Exception as exc:
        result.add_error(spec.name, exc)
        return

    # 兜底：部分 manager 的 stop_xxx() 在 policy=off 时会走 "inprocess 收尾" 分支，
    # 不会 taskkill 历史外部子进程（bg_scheduler 即为此例）。用 PID 文件里的真实
    # PID 再判一次是否还活，活就 hard kill（只杀单 PID，不带 /T）。
    hard_kill_used = False
    if _is_pid_alive(pid):
        hard_kill_used = _hard_kill_pid(int(pid))
        _remove_runtime_files(spec, profile)

    status_after: Dict[str, Any] = {}
    if status_fn is not None:
        try:
            status_after = dict(status_fn() or {})
        except Exception:
            status_after = {}

    result.add_action(
        service=spec.name,
        decision="stopped_off_policy",
        pid=pid,
        alive_before=alive,
        pid_path=str(pid_path),
        stop_ok=stopped,
        hard_kill_used=hard_kill_used,
        alive_after=_is_pid_alive(pid),
        status_after=status_after,
        policy_enabled=False,
        global_policy_on=global_on,
    )


def reconcile_companions(*, profile: str | None = None, source: str = "auto") -> Dict[str, Any]:
    """对当前 profile 的全部 companion 做 "策略 ↔ 实例" 对账。

    语义：
    * enabled=True → 不动（manager 自己会 ensure_xxx_running）
    * enabled=False & 无实例 → idle，仅记录（P5 auto_startup_cleanup 会按陈旧阈值清）
    * enabled=False & 有活进程 → 调 manager.stop_xxx()，彻底收敛。

    返回：reconcile 行为汇总 dict（见 ReconcileResult.as_dict）。
    永不抛异常；任何子步骤异常收入 errors，不中断其余 companion 的处理。
    """

    try:
        from utils.companion_services import companion_services_globally_enabled  # noqa: WPS433

        global_on = bool(companion_services_globally_enabled())
    except Exception:
        global_on = True

    resolved_profile = (profile or _current_profile() or "main_api_8001").strip() or "main_api_8001"
    result = ReconcileResult(profile=resolved_profile, source=source, global_policy_on=global_on)

    for spec in _COMPANIONS:
        try:
            _reconcile_one(spec, resolved_profile, result, global_on=global_on)
        except Exception as exc:
            result.add_error(spec.name, exc)

    return result.as_dict()


def format_summary(result: Dict[str, Any]) -> str:
    """把 reconcile 结果压成一行日志友好的描述。"""
    stopped = result.get("stopped_count", 0)
    kept = result.get("kept_count", 0)
    idle = result.get("idle_count", 0)
    err = len(result.get("errors", []))
    policy = "on" if result.get("global_policy_on") else "off"
    return (
        f"[companion-reconciler] profile={result.get('profile')} source={result.get('source')} "
        f"policy={policy} stopped={stopped} kept={kept} idle={idle} errors={err}"
    )


if __name__ == "__main__":
    import json

    out = reconcile_companions(source="cli")
    print(format_summary(out))
    print(json.dumps(out, ensure_ascii=False, indent=2))
