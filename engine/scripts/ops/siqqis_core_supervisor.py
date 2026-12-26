"""ADR-0424 W2 原型：siqqis-core 单实例 + 崩溃自动拉起监督器。

职责（与 siqqis_core_boot/reload_after_exit 分工明确）：
- siqqis_core_boot 管现役 4 服务族；reload_after_exit 是一次性自停拉起；
- 本器专管「硅炁单软件 Core 剖面」的生命周期原型：单实例锁 → 起 `--profile siqqis-core` →
  等 /healthz → 监控子进程 → 崩溃自动重启（有上限）→ 干净停机/删锁。

边界：
- 不改现役 8888/8099/5432/guardian；端口默认自选空闲；锁/日志落 data/runtime/；
- `--duration > 0` 用于真机崩溃演练（到点自动收尾并清锁，避免孤儿进程）；
- 启动失败/锁被活进程占用 → 非零退出，不藏错。
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_LOCK = PROJECT_ROOT / "data" / "runtime" / "siqqis_core_supervisor.lock"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        import psutil

        return psutil.pid_exists(pid)
    except Exception:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False


def acquire_lock(lock_path: Path, *, port: int, supervisor_pid: int | None = None) -> tuple[bool, dict[str, Any]]:
    """原子抢占单实例锁。返回 (acquired, info)；被活进程占用→(False, 现有锁信息)。"""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    me = int(supervisor_pid or os.getpid())
    payload = {"pid": me, "port": int(port), "started_at": _now_iso()}
    try:
        fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)
        return True, payload
    except FileExistsError:
        try:
            existing = json.loads(lock_path.read_text(encoding="utf-8"))
        except Exception:
            existing = {}
        owner = int(existing.get("pid") or 0)
        if owner and owner != me and _pid_alive(owner):
            return False, existing
        # 陈旧锁（owner 已死）→ 接管
        try:
            lock_path.unlink(missing_ok=True)
        except OSError:
            pass
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, ensure_ascii=False)
            return True, payload
        except FileExistsError:
            return False, existing


def release_lock(lock_path: Path, *, supervisor_pid: int | None = None) -> None:
    me = int(supervisor_pid or os.getpid())
    try:
        if lock_path.exists():
            data = json.loads(lock_path.read_text(encoding="utf-8"))
            if int(data.get("pid") or 0) == me:
                lock_path.unlink(missing_ok=True)
    except Exception:
        pass


def _healthz_ok(port: int, timeout: float = 2.0) -> bool:
    try:
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with op.open(f"http://127.0.0.1:{port}/healthz", timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
            return r.status == 200 and data.get("profile") == "siqqis-core"
    except Exception:
        return False


def _core_launch_env(base_env: dict | None = None, port: int = 8899) -> dict:
    """core 子进程环境：数据桥默认本地 SQLite 单库；chat 的 LLM 后端默认指向 core 自身。"""
    env = dict(os.environ if base_env is None else base_env)
    env["PYTHONPATH"] = f"{PROJECT_ROOT};{PROJECT_ROOT / 'siqqis_core' / 'src'}"
    env.setdefault("SIQQIS_CORE_STORE_BACKEND", "sqlite")
    env.setdefault("SIQQIS_CORE_STORE_DB", str(PROJECT_ROOT / "data" / "siqqis_core.db"))
    env.setdefault("KING_CONSOLE_URL", f"http://127.0.0.1:{int(port)}")
    return env


def _spawn_core(port: int, host: str) -> subprocess.Popen:
    env = _core_launch_env(port=port)
    return subprocess.Popen(
        [sys.executable, "-m", "siqqis_core.api.serve", "serve", "--profile", "siqqis-core", "--host", host, "--port", str(port)],
        cwd=str(PROJECT_ROOT),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _wait_healthz(port: int, timeout_s: float = 30.0) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if _healthz_ok(port):
            return True
        time.sleep(0.5)
    return False


def _terminate_child(child: subprocess.Popen | None, timeout: float = 10.0) -> None:
    if child is None or child.poll() is not None:
        return
    try:
        child.terminate()
        child.wait(timeout=timeout)
    except Exception:
        try:
            child.kill()
        except Exception:
            pass


def run_supervisor(
    *,
    port: int | None = None,
    host: str = "127.0.0.1",
    lock_path: Path = DEFAULT_LOCK,
    max_restarts: int = 3,
    health_interval: float = 2.0,
    duration: float = 0.0,
    log_path: Path | None = None,
    supervisor_pid: int | None = None,
) -> dict[str, Any]:
    started = time.time()
    _port = int(port) if port else _free_port()
    report: dict[str, Any] = {
        "schema": "siqqis.core_supervisor.v1",
        "generated_at": _now_iso(),
        "ok": False,
        "port": _port,
        "lock_path": str(lock_path),
        "restarts": [],
        "events": [],
    }

    def _log(event: dict[str, Any]) -> None:
        event = {"ts": _now_iso(), **event}
        report["events"].append(event)
        if log_path is not None:
            try:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                with log_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(event, ensure_ascii=False) + "\n")
            except OSError:
                pass

    acquired, existing = acquire_lock(lock_path, port=_port, supervisor_pid=supervisor_pid)
    if not acquired:
        report["error"] = f"another siqqis-core supervisor is alive: pid={existing.get('pid')} port={existing.get('port')}"
        return report

    child: subprocess.Popen | None = None
    try:
        child = _spawn_core(_port, host)
        report["child_pid"] = child.pid
        _log({"event": "spawned", "child_pid": child.pid, "port": _port})
        if not _wait_healthz(_port, timeout_s=30.0):
            report["error"] = "healthz_timeout"
            return report
        _log({"event": "healthy", "child_pid": child.pid})
        report["ok"] = True

        while True:
            if duration > 0 and (time.time() - started) >= duration:
                _log({"event": "duration_reached"})
                break
            if child.poll() is not None:
                rc = child.returncode
                _log({"event": "child_exit", "rc": rc, "child_pid": child.pid})
                if len(report["restarts"]) >= max_restarts:
                    _log({"event": "restart_limit_reached", "max_restarts": max_restarts})
                    report["ok"] = False
                    report["error"] = "restart_limit_reached"
                    break
                delay = 0.5
                _log({"event": "restart_pending", "attempt": len(report["restarts"]) + 1, "delay_s": delay})
                time.sleep(delay)
                child = _spawn_core(_port, host)
                report["restarts"].append({"child_pid": child.pid, "after_rc": rc, "at": _now_iso()})
                _log({"event": "restarted", "child_pid": child.pid})
                if not _wait_healthz(_port, timeout_s=30.0):
                    report["ok"] = False
                    report["error"] = "healthz_timeout_after_restart"
                    break
                _log({"event": "healthy_after_restart", "child_pid": child.pid})
            time.sleep(max(0.1, float(health_interval)))
    finally:
        _terminate_child(child)
        release_lock(lock_path, supervisor_pid=supervisor_pid)
        report["child_final_rc"] = child.poll() if child is not None else None
        report["duration_s"] = round(time.time() - started, 2)
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="siqqis-core 单实例/崩溃拉起监督器（W2 原型）")
    ap.add_argument("--port", type=int, default=0, help="0=自动选空闲端口")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--lock-file", default=str(DEFAULT_LOCK))
    ap.add_argument("--max-restarts", type=int, default=3)
    ap.add_argument("--health-interval", type=float, default=2.0)
    ap.add_argument("--duration", type=float, default=0.0, help=">0 时到点自动收尾（演练用）")
    ap.add_argument("--log-file", default="")
    ap.add_argument("--report", default="")
    args = ap.parse_args(argv)
    rep = run_supervisor(
        port=args.port or None,
        host=args.host,
        lock_path=Path(args.lock_file),
        max_restarts=args.max_restarts,
        health_interval=args.health_interval,
        duration=args.duration,
        log_path=Path(args.log_file) if args.log_file else None,
    )
    if args.report:
        rp = Path(args.report)
        rp.parent.mkdir(parents=True, exist_ok=True)
        tmp = rp.with_suffix(rp.suffix + ".tmp")
        tmp.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, rp)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0 if rep.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
