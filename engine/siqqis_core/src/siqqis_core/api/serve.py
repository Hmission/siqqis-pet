"""
SIQQIS_CORE-IND-14: 双模态部署入口

嵌入模式: app.include_router(get_siqqis_core_router())
独立模式: python -m siqqis_core.api.serve --port 8888

修改前置条件:
- 若调整路由导入，需同时确认 `siqqis_core-serve` CLI 与 `siqqis_core/docs/GETTING_STARTED.md` 的启动方式一致

修改约束:
- SIQQIS_CORE 包内导入优先使用相对导入，避免 `siqqis_core.src.siqqis_core.*` 与安装态 `siqqis_core.*` 双路径打架
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path


_REPO_ROOT = Path(__file__).resolve().parents[4]
ADMIN_CONTROL_FILE = Path(
    os.environ.get(
        "SIQQIS_ADMIN_CONTROL_FILE",
        str(_REPO_ROOT / "data" / "runtime" / "admin_control_request.json"),
    )
)


def _consume_admin_control_request(
    control_file: Path = ADMIN_CONTROL_FILE,
    *,
    current_pid: int | None = None,
) -> str | None:
    """Consume a PID-targeted admin self-stop request exactly once."""
    if not control_file.exists():
        return None
    pid = os.getpid() if current_pid is None else int(current_pid)
    try:
        payload = json.loads(control_file.read_text(encoding="utf-8"))
        action = str(payload.get("action", "")).strip().lower()
        target_pid = int(payload.get("target_pid", -1))
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        control_file.unlink(missing_ok=True)
        return None

    control_file.unlink(missing_ok=True)
    if target_pid != pid or action not in {"stop", "restart"}:
        return None
    return action


def _watch_admin_control(server, *, poll_interval: float = 0.5) -> None:
    while not server.should_exit:
        action = _consume_admin_control_request()
        if action:
            print(f"[SIQQIS_CORE] Admin received self-{action} request")
            server.should_exit = True
            return
        time.sleep(poll_interval)


def get_siqqis_core_router():
    """获取 SIQQIS_CORE 路由器，用于嵌入到业务系统"""
    from fastapi import APIRouter
    from .admin_router import router as admin_router
    from .siqqis_router import router as siqqis_router
    from .knowledge_governance_router import router as knowledge_governance_router
    from .mother_projection_router import router as mother_projection_router
    from .gateway_router import router as gateway_router, include_gateway_crud

    router = APIRouter()
    router.include_router(admin_router)
    router.include_router(siqqis_router)
    router.include_router(knowledge_governance_router)
    router.include_router(mother_projection_router)
    router.include_router(gateway_router)
    include_gateway_crud(router)
    # 母仓无 /lab 页面面：网关 crud 里母仓老链接兼容 shim（301→/lab/api-config）在此成死端点，
    # 挂载期摘除（不改 api_gateway 共享代码，两仓口径各自成立）
    router.routes[:] = [
        rt for rt in router.routes
        if getattr(rt, "path", "") != "/api/gateway/config/dashboard"
    ]
    return router


def _build_siqqis_core_app():
    """硅炁单软件 Core 最小剖面：只含桌宠具身桥消费的接口，无 admin/网关/静态面。"""
    from fastapi import FastAPI

    from siqqis_core.brand import external_title
    from siqqis_core.api.siqqis_core_router import build_core_router

    from siqqis_core.api.llm_router import router as llm_router

    app = FastAPI(title=f"{external_title()} Core", version="0.1.0")
    app.include_router(build_core_router())
    app.include_router(llm_router)
    # 单包 core 真实在岗：Eggshell + 瓮城/语义/伪装 + 控制面/观测 + detector 巡检（immune_learner 未挂载 → 运行确认 0）
    from siqqis_core.firewall.mount import mount_core_firewall

    app.state.firewall_runtime_state = mount_core_firewall(app)
    app.router.routes[:] = [
        rt for rt in app.router.routes
        if str(getattr(rt, "path", "")).startswith("/api/")
    ]

    @app.get("/healthz", include_in_schema=False)
    def healthz():
        unique_paths = {str(getattr(rt, "path", "")) for rt in app.router.routes}
        return {"ok": True, "profile": "siqqis-core", "routes": len(unique_paths)}

    return app


def create_standalone_app(profile: str | None = None):
    """创建独立 SIQQIS_CORE 管理应用。

    profile:
      - "full"（默认）：现役 8888 Admin（天体仪 + 全量 API）
      - "siqqis-core"：单软件最小剖面，只含桌宠具身桥消费的接口
    """
    _profile = str(profile or os.environ.get("SIQQIS_SERVE_PROFILE") or "full").strip().lower()
    if _profile == "siqqis-core":
        return _build_siqqis_core_app()
    if _profile != "full":
        raise ValueError(f"unknown serve profile: {_profile}")

    from fastapi import FastAPI
    from fastapi.responses import RedirectResponse
    from fastapi.staticfiles import StaticFiles
    from pathlib import Path

    from siqqis_core.brand import external_title

    app = FastAPI(title=f"{external_title()} Admin", version="0.1.0")
    app.include_router(get_siqqis_core_router())

    from siqqis_core.services.siqqis.body_projection import siqqis_router
    from siqqis_core.services.siqqis.chat_projection import siqqis_chat_router

    app.include_router(siqqis_router)
    app.include_router(siqqis_chat_router)

    # 2026-12-12 断流修复：生命面（/api/siqqis/life，schema=siqqis.life.v1）必须和
    # king_console 挂的是同一份、同一条簇。此前它只在本文件（8888 形态）里挂过，
    # 引擎侧没有这份文件 → D-1 拆转发帘后桌宠立刻判"断流"。
    from siqqis_core.services.siqqis.life_projection import siqqis_life_router

    app.include_router(siqqis_life_router)

    admin_ui = Path(__file__).resolve().parent.parent.parent.parent / "admin_ui"

    @app.get("/", include_in_schema=False)
    def root():  # 天体仪为默认入口（大王定调：其他面板均在此入口之外）
        return RedirectResponse("/siqqis")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():  # 浏览器自动请求，避免 404 噪音
        from fastapi.responses import FileResponse

        favicon_path = admin_ui / "favicon.ico"
        if favicon_path.exists():
            return FileResponse(favicon_path, media_type="image/x-icon")
        return RedirectResponse("/static/favicon.ico")

    if admin_ui.exists():
        # Windows 注册表无 woff2/otf 映射，StaticFiles 会回退 text/plain（浏览器当前宽容，但属不干净）
        import mimetypes

        mimetypes.add_type("font/woff2", ".woff2")
        mimetypes.add_type("font/otf", ".otf")
        mimetypes.add_type("font/ttf", ".ttf")
        app.mount("/static", StaticFiles(directory=str(admin_ui)), name="siqqis_core-admin-static")

        # 二十四窗缓存根治（ADR-0386 §13.6 落地）：静态资源统一 no-cache。
        # import 链相对路径资源（anatomy_data.js/shaders.js/embodied.js 等）无 ?v 版本戳，
        # 浏览器启发式缓存会复用旧产物（实锤：schema4 缓存 vs schema5 前端 → anatomyDecodeMesh is not defined）。
        # no-cache = 每次回源校验（Last-Modified/ETag → 304 轻量），杜绝混合态；带 ?v 的模板引用不受影响。
        @app.middleware("http")
        async def _static_no_cache(request, call_next):
            response = await call_next(request)
            if request.url.path.startswith("/static/"):
                response.headers["Cache-Control"] = "no-cache"
            return response

    return app


def main():
    import argparse

    from siqqis_core.brand import external_title, load_brand

    parser = argparse.ArgumentParser(description=f"{external_title()} Admin Server (engine SIQQIS_CORE)")
    parser.add_argument("command", choices=["serve"], default="serve", nargs="?")
    parser.add_argument("--port", type=int, default=int(os.environ.get("SIQQIS_ADMIN_PORT", "8888")))
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument(
        "--profile",
        choices=["full", "siqqis-core"],
        default=os.environ.get("SIQQIS_SERVE_PROFILE", "full"),
        help="full=现役 Admin 全量；siqqis-core=桌宠单软件最小 Core 剖面",
    )
    args = parser.parse_args()

    import uvicorn

    app = create_standalone_app(profile=args.profile)
    brand = load_brand()
    print(
        f"[{brand['product_en']}] Admin server starting on {args.host}:{args.port} "
        f"(engine {brand['engine_codename']}, profile {args.profile})"
    )
    config = uvicorn.Config(app, host=args.host, port=args.port)
    server = uvicorn.Server(config)
    control_thread = threading.Thread(
        target=_watch_admin_control,
        args=(server,),
        name="siqqis_core-admin-control",
        daemon=True,
    )
    control_thread.start()
    _sched_stop = None
    if args.profile == "siqqis-core":
        try:
            from siqqis_core.services.siqqis.core_scheduler import scheduler_config, start_scheduler

            if scheduler_config().get("enabled"):
                _sched_stop = start_scheduler()
        except Exception as exc:  # 调度失败不阻 core 启动
            print(f"[SIQQIS_CORE] core scheduler start failed: {type(exc).__name__}: {exc}")
    try:
        server.run()
    finally:
        if _sched_stop is not None:
            _sched_stop.set()


if __name__ == "__main__":
    main()
