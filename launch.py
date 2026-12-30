"""siqqis single-software launcher (host-agnostic wrapper).

一个用户 = 一个核心（siqqis-core，默认 127.0.0.1:8899）+ 一个数据根 + 可选 legacy 身体窗口（默认 8888）。
桌宠是唯一主界面；8888 身体窗口与 8099 控制台 Web UI 均非桌宠必需（本文件为 legacy 可选诊断入口）。

launch.py 只做两件事：
  1. ensure core：本仓 supervisor 托管 siqqis-core（单实例锁 + 崩溃拉起）；端口被非本仓进程占用时报错，不抢杀；
  2. serve body window：UI + 公开投影；窗口退出不终止 core。

0.4.1 起不再启动 8099 生命守护进程（后台周期任务由 core 进程内 core_scheduler 承担）。
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ENGINE = ROOT / "engine"
SUPERVISOR = ENGINE / "scripts" / "ops" / "siqqis_core_supervisor.py"
SUPERVISOR_LOG = ENGINE / "data" / "runtime" / "siqqis_core_supervisor.log"
sys.path.insert(0, str(ENGINE / "siqqis_core" / "src"))
sys.path.insert(0, str(ENGINE))

_PUBLIC_DATA_PATHS = {
    "/api/siqqis/genome",
    "/api/siqqis/situation",
    "/api/siqqis/agents-live",
    "/api/siqqis/big-dipper",
    "/api/siqqis/biz-projection-bus",
    "/api/siqqis/context-gain/snapshot",
    "/api/siqqis/context-gain/policy",
    "/api/siqqis/engine-health/793",
    "/api/siqqis/evolution/history",
    "/api/siqqis/evolution/pending",
    "/api/siqqis/execution-stability",
    "/api/siqqis/firewall/situation",
    "/api/siqqis/kernel-events",
    "/api/siqqis/maturity",
    "/api/siqqis/mind-vitals",
    "/api/siqqis/model-call-monitor",
    "/api/siqqis/north-star",
    "/api/siqqis/skill-tree",
    "/api/siqqis/subrepos",
    "/api/siqqis/telemetry",
    "/api/siqqis/thinking_framework/status",
    "/api/siqqis/vitals",
    "/api/siqqis/ws",
    "/api/governance/unknown-unknowns",
    "/api/system/server-pulse",
    "/api/system/server-pulse/history",
    "/api/system/server-pulse/graph",
    "/api/system/server-pulse/stream",
    "/api/agent-router/stats",
    "/api/system/info",
}


def _bool_env(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _port_open(port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def _opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _core_healthz(port: int, timeout: float = 1.5) -> dict | None:
    try:
        with _opener().open(f"http://127.0.0.1:{int(port)}/healthz", timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
            if r.status == 200 and isinstance(data, dict) and data.get("profile") == "siqqis-core":
                return data
    except Exception:  # noqa: BLE001
        return None
    return None


def _wait_core(port: int, timeout: float = 30.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _core_healthz(port) is not None:
            return True
        time.sleep(0.5)
    return False


def _ensure_core(
    core_port: int,
    *,
    healthz=None,
    port_open=None,
    spawn=None,
    wait=None,
    env: dict | None = None,
) -> dict:
    healthz = healthz or _core_healthz
    port_open = port_open or _port_open
    spawn = spawn or subprocess.Popen
    wait = wait or _wait_core
    if healthz(core_port) is not None:
        return {"ok": True, "started": False, "foreign": False, "reason": "already_online"}
    if _bool_env("SIQQIS_NO_CORE_SERVICE"):
        return {"ok": False, "reason": "disabled"}
    if port_open(core_port):
        if _bool_env("SIQQIS_ALLOW_FOREIGN_CORE"):
            return {"ok": True, "started": False, "foreign": True, "reason": "foreign_allowed"}
        return {
            "ok": False,
            "reason": "foreign",
            "message": f"端口 {core_port} 已被其他进程占用（非本仓 siqqis-core），拒绝混用数据根。请设置 SIQQIS_CORE_PORT。",
        }
    if not SUPERVISOR.is_file():
        return {"ok": False, "reason": "supervisor_missing", "message": f"找不到监督器 {SUPERVISOR}"}
    SUPERVISOR_LOG.parent.mkdir(parents=True, exist_ok=True)
    run_env = os.environ.copy() if env is None else dict(env)
    run_env["PYTHONPATH"] = str(ENGINE) + os.pathsep + run_env.get("PYTHONPATH", "")
    flags = 0
    if sys.platform == "win32":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        proc = spawn(
            [sys.executable, str(SUPERVISOR), "--port", str(core_port), "--log-file", str(SUPERVISOR_LOG)],
            cwd=str(ENGINE),
            env=run_env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
            start_new_session=sys.platform != "win32",
        )
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "reason": "spawn_failed", "message": f"{type(exc).__name__}: {exc}"}
    if not wait(core_port, 30.0):
        return {
            "ok": False,
            "reason": "start_failed",
            "pid": getattr(proc, "pid", None),
            "message": f"core 在 30 秒内未就绪（/healthz profile=siqqis-core）；见 {SUPERVISOR_LOG}",
        }
    return {"ok": True, "started": True, "foreign": False, "reason": "started", "pid": getattr(proc, "pid", None)}


def _public_data_router():
    from fastapi import APIRouter

    from siqqis_core.api.siqqis_router import router as siqqis_router
    from siqqis_core.api.mother_projection_router import router as mother_router

    router = APIRouter()
    router.include_router(siqqis_router)
    router.include_router(mother_router)
    router.routes[:] = [
        route
        for route in router.routes
        if getattr(route, "path", "") in _PUBLIC_DATA_PATHS
    ]
    return router


def create_app(core_state: dict, core_port: int, home: Path):
    from fastapi import FastAPI
    from fastapi.staticfiles import StaticFiles
    from starlette.middleware.gzip import GZipMiddleware

    from siqqis_core.services.siqqis.body_projection import siqqis_router
    from siqqis_core.services.siqqis.chat_projection import siqqis_chat_router

    app = FastAPI(title="硅炁 siqqis", version="0.1.0")
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.include_router(siqqis_router)
    app.include_router(siqqis_chat_router)
    app.include_router(_public_data_router())

    @app.middleware("http")
    async def _public_cache_headers(request, call_next):
        response = await call_next(request)
        path = request.url.path
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        elif path in ("/", "/index.html"):
            response.headers["Cache-Control"] = "no-cache"
        else:
            response.headers.setdefault("Cache-Control", "public, max-age=3600")
        return response

    @app.get("/api/siqqis/health")
    def health():
        online = _core_healthz(core_port) is not None
        try:
            from siqqis_core.model_config import public_model_status

            ms = public_model_status()
        except Exception:  # noqa: BLE001
            ms = {"configured": False, "source": "unknown"}
        return {
            "ok": online,
            "core_service": "online" if online else "offline",
            "core_port": core_port,
            "core_started_this_launch": bool(core_state.get("started")),
            "foreign_core": bool(core_state.get("foreign")),
            "model_configured": bool(ms.get("configured")),
            "model_source": str(ms.get("source") or "none"),
            "data_root": str(home),
        }

    ui = ROOT / "ui"
    if ui.exists():
        app.mount("/", StaticFiles(directory=str(ui), html=True), name="siqqis-ui")
    return app


def main() -> None:
    home = Path(os.environ.get("SIQQIS_HOME", str(ENGINE))).expanduser().resolve()
    home.mkdir(parents=True, exist_ok=True)
    os.environ["SIQQIS_STORAGE_ROOT"] = str(home)
    os.environ.setdefault("SIQQIS_HOME", str(home))
    os.environ["SIQQIS_STANDALONE"] = "1"
    if os.environ.get("SIQQIS_MODEL_ENDPOINT", "").strip() and os.environ.get("SIQQIS_MODEL_NAME", "").strip():
        os.environ["SIQQIS_MODEL_CONFIGURED"] = "1"

    try:
        core_port = int(os.environ.get("SIQQIS_CORE_PORT", "8899"))
        ui_port = int(os.environ.get("SIQQIS_PORT", "8888"))
    except ValueError:
        print("[siqqis] SIQQIS_PORT / SIQQIS_CORE_PORT 必须是整数", file=sys.stderr)
        raise SystemExit(2)

    if _port_open(ui_port):
        print(f"[siqqis] 身体窗口端口 {ui_port} 已被占用；请设置 SIQQIS_PORT", file=sys.stderr)
        raise SystemExit(2)

    os.environ.setdefault("KING_CONSOLE_URL", f"http://127.0.0.1:{core_port}")

    from utils.single_instance import acquire_named_lock

    ui_lock = acquire_named_lock("siqqis-ui")
    if not ui_lock.acquired:
        owner = f"（PID {ui_lock.owner_pid}）" if ui_lock.owner_pid else ""
        print(f"[siqqis] 已有身体窗口在运行{owner}", file=sys.stderr)
        raise SystemExit(0)
    globals()["_UI_LOCK"] = ui_lock

    core_state = _ensure_core(core_port)
    if not core_state.get("ok"):
        print(f"[siqqis] core 未就绪：{core_state.get('message') or core_state.get('reason')}", file=sys.stderr)

    import uvicorn

    print(f"[siqqis] 身体窗口 http://127.0.0.1:{ui_port}/")
    print(f"[siqqis] 核心服务 127.0.0.1:{core_port} · {core_state.get('reason') or 'online'}")
    print(f"[siqqis] 数据根 {home}")
    uvicorn.run(create_app(core_state, core_port, home), host="127.0.0.1", port=ui_port, log_level="info")


if __name__ == "__main__":
    main()
