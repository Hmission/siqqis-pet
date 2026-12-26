"""
硅炁街道委员会 —— FastAPI 应用。
从 http.server 迁移到 FastAPI/uvicorn，提供 JSON API + 静态文件服务。
"""
from __future__ import annotations

import sys
from pathlib import Path

# 保证 `import scripts.firewall.*` 可解析（uvicorn 工作目录未必是仓库根）
# 2026-12-12 链路修复 B 节：仓库根必须**排在脚本目录之前**，不能“只要在 sys.path 里就算数”。
#   `python king_console/app.py` 会把脚本目录（king_console/）放进 sys.path[0]；
#   run-king-console.sh 又先设了 PYTHONPATH=仓库根 → 旧写法会被 “not in sys.path” 判据跳过，
#   结果 king_console/ 抢先，`services.*` 解析到 king_console/services（缺模块）→
#   siqqis_core.services.siqqis.{blocks_body,nodes_body} 加载失败 → 10 条路由静默缺失 → 502。
# 语义：仓库根永远置顶（先摘掉已有同名条目再插到 0），与脚本目录/PYTHONPATH 的先后无关。
_KC_ROOT = Path(__file__).resolve().parent
_REPO_ROOT = _KC_ROOT.parent
_REPO_ROOT_S = str(_REPO_ROOT)
while _REPO_ROOT_S in sys.path:
    sys.path.remove(_REPO_ROOT_S)
sys.path.insert(0, _REPO_ROOT_S)

import asyncio
import json
import os
import subprocess
import threading
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
import httpx
try:
    import importlib

    BrotliMiddleware = getattr(importlib.import_module("brotli_asgi"), "BrotliMiddleware")
except ImportError:
    BrotliMiddleware = None
from fastapi.middleware.gzip import GZipMiddleware

from king_console.server_governance import GovernanceMixin
from king_console.server_execution import ExecutionMixin
from king_console.server_chat import ChatMixin
from king_console.server_llm import LlmMixin, probe_llm_config
from king_console.server_shared import STATIC_DIR, MIME_MAP, logger
from king_console.server_shared import HEARTBEAT_FILE

@asynccontextmanager
async def _lifespan(_app: FastAPI):
    background_tasks = await _start_background_timer()
    try:
        yield
    finally:
        for task in background_tasks:
            task.cancel()
        await asyncio.gather(*background_tasks, return_exceptions=True)


app = FastAPI(
    title="King Console",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    lifespan=_lifespan,
)

_DEPLOYED_TABLE_CACHE: dict | None = None


def _deployed_table() -> dict:
    """读部署形态声明表（SSOT）。读不到就大声并返回空表——绝不假装“已部署”。"""
    global _DEPLOYED_TABLE_CACHE
    if _DEPLOYED_TABLE_CACHE is None:
        try:
            import json as _json

            _p = Path(__file__).resolve().parents[1] / "config" / "deployed_services.json"
            _DEPLOYED_TABLE_CACHE = (_json.loads(_p.read_text(encoding="utf-8")) or {}).get("services") or {}
        except Exception as _e:  # noqa: BLE001
            logger.error("[8099] 部署声明表不可读，业务域能力一律按未部署处理: %s", _e)
            _DEPLOYED_TABLE_CACHE = {}
    return _DEPLOYED_TABLE_CACHE


def _mount_business_domain(_app, module: str, attr: str, *, name: str,
                           prefix: str = "", kind: str = "router") -> bool:
    """按声明表挂载“业务仓域”路由/中间件（2026-09-15 批量清债）。

    裁定依据（治理规范已有，非人工拍板）：ADR-0377 母子分域 + C9（分身仓能力不挂母仓账）
    + 本表 _manifest 原文「一律读本表驱动，禁止逐服务在代码里写 if 补丁」。故：
      - 声明表 legacy_api_domain.deployed=false → 明确跳过并**出声**（未部署≠故障，但不得静默）；
      - 声称已部署却加载失败 → 真断链，logger.error 大声报，不许“degraded gracefully”；
      - 一律**动态导入** → 静态 `from api.*` 死 import 从源头消失。
    """
    entry = _deployed_table().get("legacy_api_domain") or {}
    if entry.get("deployed") is not True:
        logger.info("[8099] %s 跳过：声明表 legacy_api_domain.deployed=false（业务仓域，母仓未部署）", name)
        return False
    try:
        import importlib

        obj = getattr(importlib.import_module(module), attr)
        if kind == "middleware":
            _app.add_middleware(obj)
        elif prefix:
            _app.include_router(obj, prefix=prefix)
        else:
            _app.include_router(obj)
        logger.info("[8099] %s 已挂载", name)
        return True
    except Exception as e:  # noqa: BLE001 - 声明说该部署却不成功＝真断链，必须大声
        logger.error("[8099] %s 断链：声明表称已部署但加载失败 %s: %s", name, type(e).__name__, e)
        return False

# ── __admin API 管理路由（Restart Intent Protocol）───────────
# 2026-09-15 批量清债：api/* 属业务仓(OneTakeMVP)分层遗留，母仓按 ADR-0377 母子分域不承载。
# 旧写法 try/except ImportError + “degraded gracefully” 属静默吞功能截肢（MOTHER_REPO_LINK_AUDIT D5-2 定为存量病）。
_mount_business_domain(app, "api.admin_service_router", "router", name="__admin router", prefix="/__admin")

# ── 后台定时巡检协程 ─────────────────────────────────────────
_BACKGROUND_TIMER_INTERVAL_SEC = int(os.environ.get("GOV_BACKGROUND_INTERVAL", "900"))  # 默认15分钟
_BACKGROUND_OUTBOX_DRAIN_INTERVAL_SEC = int(os.environ.get("OUTBOX_DRAIN_INTERVAL", "30"))  # EXP-034 L2-2: 30秒排空
# ADR-0377 W8-J：排空失败计数与签名（只在状态变化或每 20 次出声，不刷屏也不静默）
_OUTBOX_DRAIN_FAIL_STREAK = 0
_OUTBOX_DRAIN_LAST_SIG = ""


async def _background_outbox_drain():
    """每 _BACKGROUND_OUTBOX_DRAIN_INTERVAL_SEC 秒排空 outbox_pending 目录。

    当 Guardian 写入 immediate pending 文件后，此任务定期 drain 并通过
    add_item() 触发 SSE 推送，实现 Guardian 告警 → 硅炁前端实时弹窗。
    """
    # ADR-0016 优雅降级：发行包（SIQQIS_CORE-only）无 api/，outbox drain 静默退出（2026-08-25 修复后台任务异常）
    # 2026-09-05 观测面收编：母仓形态优先用 siqqis_core.services.siqqis.outbox_body（热根 SSOT），
    # 业务仓 api.* 路径保留为次选（两仓共用文件，各自成立）
    #
    # ADR-0377 W8-J 归因修正：旧写法只把**第二个** ImportError 报出来，且不论场合都写成
    # 「SIQQIS_CORE-only bundle」——母仓里首选模块自己坏了（语法错/依赖缺）也会被推给「无 api/」。
    # 现在首选失败先存下来，回落成功也要说清“用了次选”，两者都失败则把两条原因一起报。
    global _OUTBOX_DRAIN_FAIL_STREAK, _OUTBOX_DRAIN_LAST_SIG
    _primary_err: Exception | None = None
    _drain_src = ""
    try:
        from siqqis_core.services.siqqis.outbox_body import drain_pending_dir as _drain
        _drain_src = "siqqis_core.services.siqqis.outbox_body"
    except (ImportError, ModuleNotFoundError) as _primary_err_raw:
        _primary_err = _primary_err_raw
        try:
            # 2026-09-15：撤死 import，改按声明表动态加载（同族规则：母仓不承载业务仓 api/*）
            import importlib

            _drain = getattr(importlib.import_module("api.king_outbox_impl._king_outbox_body"), "drain_pending_dir")
            _drain_src = "api.king_outbox_impl._king_outbox_body"
        except (ImportError, ModuleNotFoundError) as _fallback_err:
            logger.warning(
                "outbox drain 已禁用 · 首选(%s)=%s: %s · 次选(api.*)=%s: %s "
                "· 只在发行包（SIQQIS_CORE-only、确无 api/）才预期这样，否则属断链",
                "siqqis_core.services.siqqis.outbox_body",
                type(_primary_err).__name__, _primary_err,
                type(_fallback_err).__name__, _fallback_err,
            )
            return
    if _primary_err is not None:
        # 回落成功不等于首选面健康：不说这一句，下一次找错方向又是几小时
        logger.warning(
            "outbox drain 用了次选 %s·首选 siqqis_core.services.siqqis.outbox_body 本次导入失败："
            "%s: %s", _drain_src, type(_primary_err).__name__, _primary_err,
        )
    else:
        logger.info("outbox drain 已接上 %s", _drain_src)
    while True:
        await asyncio.sleep(_BACKGROUND_OUTBOX_DRAIN_INTERVAL_SEC)
        try:
            _drain()
        except Exception as _drain_err:  # noqa: BLE001
            # ADR-0377 W8-J：旧写法 `except Exception: pass` 把每一次排空失败都吞掉——
            # Guardian 告警弹不出来的真正死法在这里。现在只在状态变化时吭一声（避免 30s 一条刷屏）。
            # （两个计数器已在函数头 global 声明·这里再声明一次会不成文）
            _sig = f"{type(_drain_err).__name__}: {_drain_err}"
            if _sig != _OUTBOX_DRAIN_LAST_SIG or _OUTBOX_DRAIN_FAIL_STREAK % 20 == 0:
                logger.warning(
                    "outbox drain 失败（第 %d 次·来源 %s）：%s",
                    _OUTBOX_DRAIN_FAIL_STREAK + 1, _drain_src, _sig,
                )
            _OUTBOX_DRAIN_FAIL_STREAK += 1
            _OUTBOX_DRAIN_LAST_SIG = _sig
        else:
            if _OUTBOX_DRAIN_FAIL_STREAK:
                logger.info("outbox drain 已恢复（先前连续失败 %d 次）", _OUTBOX_DRAIN_FAIL_STREAK)
            _OUTBOX_DRAIN_FAIL_STREAK = 0
            _OUTBOX_DRAIN_LAST_SIG = ""


async def _background_governance_timer():
    """每 15 分钟自动跑 quick governance health check（不阻塞主服务）。
    如果 governance_score < 50 则自动写 inbox 告警。
    """
    import sys as _sys
    import json as _json
    from king_console.server_shared import DATA_DIR as _DATA_DIR, PENDING_INBOX_DIR as _PENDING_DIR
    while True:
        await asyncio.sleep(_BACKGROUND_TIMER_INTERVAL_SEC)
        try:
            proc = await asyncio.create_subprocess_exec(
                _sys.executable, "scripts/governance/governance_health_check.py", "--quick",
                cwd=str(_REPO_ROOT),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            await proc.wait()
            # 检查结果
            _latest = _DATA_DIR / "governance" / "latest_check.json"
            if _latest.exists():
                try:
                    _data = _json.loads(_latest.read_text(encoding="utf-8"))
                    _score = _data.get("governance_score", 100) or 0
                    if _score < 50:
                        _PENDING_DIR.mkdir(parents=True, exist_ok=True)
                        _msg = {
                            "id": str(uuid.uuid4())[:8],
                            "source": "8099_gov_timer",
                            "priority": "high",
                            "title": f"治理评分偏低 ({_score}/100)",
                            "body": f"后台巡检发现治理评分仅为 {_score}/100，请在硅炁执行 session_closure 或治理检查。",
                            "action_required": "请在 Cursor 中执行治理健康检查",
                            "created_at": _data.get("timestamp", ""),
                            "expires_at": (datetime.now(timezone.utc) + timedelta(hours=24)).isoformat().replace("+00:00", "Z"),
                        }
                        _fname = f"8099_auto_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{_msg['id']}.json"
                        (_PENDING_DIR / _fname).write_text(_json.dumps(_msg, ensure_ascii=False), encoding="utf-8")
                        logger.info("[GOV-TIMER] 自动写 inbox 告警 (score=%s)", _score)
                except Exception:
                    pass
        except Exception:
            pass


async def _start_background_timer() -> list[asyncio.Task]:
    tasks = [
        asyncio.create_task(_background_governance_timer()),
        asyncio.create_task(_background_outbox_drain()),  # EXP-034 L2-2
    ]
    logger.info("[GOV-TIMER] 后台治理定时巡检已启动，间隔=%ds", _BACKGROUND_TIMER_INTERVAL_SEC)
    logger.info("[OUTBOX-DRAIN] 后台outbox排空已启动，间隔=%ds", _BACKGROUND_OUTBOX_DRAIN_INTERVAL_SEC)
    # Restart Intent Protocol: 注册自身 PID 到中央注册表
    try:
        from scripts.service.pid_registry import register_pid
        register_pid(8070, os.getpid())
        logger.info("king-console registered PID %s to pid_registry (port=8070)", os.getpid())
    except Exception as e:
        logger.warning("king-console: pid_registry registration failed: %s", e)
    return tasks


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """统一捕获未处理异常，避免 8099 后端持续刷 500 与堆栈。"""
    logger.exception("[8099] 未处理异常 %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        content={"ok": False, "error": str(exc)[:200], "path": request.url.path},
        status_code=500,
    )


def _llm_siqqis_core_only_probe(capability: str, endpoint: str):
    """v0.9.5 W3.1 · ADR-0016 · LLM 调用路径业务层依赖前置探针。

    think-stream / ask / thinking 都 → agent_router → database.storage_bridge (业务层)。
    SIQQIS_CORE-only 发行包删了 database/** · 走进去会抛裸 traceback 或 SSE 里塞 route_failed。
    本 probe 在 endpoint 顶部早期检查 · 返 ADR-0016 501 schema · 消费端可识别"能力缺位"。

    返回: 若业务层缺 → JSONResponse 501；否则 → None（继续原路径）。
    """
    try:
        import database.storage_bridge  # noqa: F401
        import scripts.agent.agent_router_governance  # noqa: F401
        return None
    except (ImportError, ModuleNotFoundError) as _e:
        return JSONResponse(
            status_code=501,
            content={
                "status": "not_implemented_in_siqqis_core_only",
                "capability": capability,
                "endpoint": endpoint,
                "reason": "LLM 调用链依赖业务 database / agent_router · SIQQIS_CORE-only 发行包不含",
                "hint": "该能力不在公开生命包内；如在本地运行，请先配置模型服务",
                "upstream_ssot": "公开生命包不含业务数据库/内网治理链",
                "adr": "ADR-0016",
                "import_error": str(_e),
            },
        )


# 压缩中间件：优先 brotli，缺失时回退 gzip。
if BrotliMiddleware is not None:
    app.add_middleware(BrotliMiddleware, quality=4, minimum_size=500)
else:
    app.add_middleware(GZipMiddleware, minimum_size=500)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 攻性防壁 prod 灰度（SIQQIS_FIREWALL_PROD=1 · 见 scripts/firewall/king_console_firewall_mount.py）
try:
    from scripts.firewall.king_console_firewall_mount import apply_king_console_firewall

    apply_king_console_firewall(app)
except Exception as _fw_e:
    logger.warning("[king-console] offensive firewall mount skipped: %s", _fw_e)

#  蛋壳防壁（Eggshell · 传统攻击防护 · 最外层 · v0.2 shadow mode）
_mount_business_domain(app, "api.middleware.eggshell_middleware", "EggshellMiddleware",
                       name="EggshellMiddleware", kind="middleware")

# 🔖 ETag 协商缓存（ADR-0158 Phase 3 · API 响应 MD5 哈希 + If-None-Match → 304）
_mount_business_domain(app, "api.etag_middleware", "ETagMiddleware",
                       name="ETagMiddleware", kind="middleware")

# 静态文件
_static_dir = Path(__file__).parent / "static"
if _static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(_static_dir)), name="console_static")

# v0.9.2 · King Console 前端分层挂载
# 优先 web_ui/dist/（Vite 构建产物 · React 完整版）· 未 build 则 root handler 降级到 static/index.html
# SOP: bundle/docs/sop/RELEASE_PACKAGE_STARTUP_SOP.md §三 fallback 语义
_web_ui_dist = Path(__file__).parent / "web_ui" / "dist"
_web_ui_dist_index = _web_ui_dist / "index.html"
_web_ui_dist_assets = _web_ui_dist / "assets"
if _web_ui_dist_assets.exists():
    # Vite 默认以 /assets 为 base 输出 bundle · 挂到 /assets 让 dist/index.html 能正确加载 JS/CSS
    app.mount(
        "/assets",
        StaticFiles(directory=str(_web_ui_dist_assets)),
        name="console_web_ui_assets",
    )
elif not _web_ui_dist.exists():
    import logging as _log_boot
    _log_boot.getLogger(__name__).info(
        "king_console: web_ui/dist not found; serving fallback static/index.html. "
        "Install Node.js 18+ and run `npm install; npm run build` under "
        "king_console/web_ui/ for the full React experience."
    )

# 异步 HTTP 客户端（**单一上游：业务后端**）
# 2026-12-12 链路修复 D-1/D-2：整段删除 `_SIQQIS_BACKEND_BASE`（旧默认 http://127.0.0.1:8888）
# 与 `_get_siqqis_core_http_client()`。三条理由，缺一条都不算删干净：
#   ① 发行包（SIQQIS_CORE-only）里没有 8888 那个生命服务，那条分支唯一的作用就是把每个
#      SIQQIS_CORE 域请求变成 502（干净设备实测：blocks/cip/evolution/node 全 502）；
#   ② 反模式第 3 条：留一个 `_SIQQIS_BACKEND_BASE` 常量“以后可能用”，本身就是兜底；
#   ③ SIQQIS_CORE 域现在由本进程原生承载（见上方挂载块），不该再存在“转发给自己”的路径。
# 业务后端未配置（SIQQIS_BACKEND_HOST 为空）是**合法状态**：干净设备本来就不部署 OneTake。
# 未配置时 catch-all 明确 503 说“没配”，绝不回落到任何默认地址（报错不是兜底）。
_BACKEND_BASE = os.environ.get("SIQQIS_BACKEND_HOST", "").rstrip("/")
_http_client: httpx.AsyncClient | None = None

# bootstrap 并行打后端时单路超时（秒）：避免后端不可达时每路卡满 60s，导致前端 60s Abort →「控制台未连接」
_BOOTSTRAP_BACKEND_TIMEOUT_SEC = float(
    os.environ.get("KING_BOOTSTRAP_BACKEND_TIMEOUT_SEC", "12")
)
_BOOTSTRAP_LOCAL_TIMEOUT_SEC = float(
    os.environ.get("KING_BOOTSTRAP_LOCAL_TIMEOUT_SEC", "3")
)
_STATUS_LOCAL_TIMEOUT_SEC = float(
    os.environ.get("KING_STATUS_LOCAL_TIMEOUT_SEC", "3")
)


def _get_http_client() -> httpx.AsyncClient:
    global _http_client
    if _http_client is None:
        _http_client = httpx.AsyncClient(
            base_url=_BACKEND_BASE,
            timeout=httpx.Timeout(60.0, pool=10.0),
            limits=httpx.Limits(
                max_connections=20,
                max_keepalive_connections=10,
                keepalive_expiry=30.0,
            ),
            # 本地后端代理不吃宿主环境代理：NO_PROXY 里的裸 IPv6 条目（如 [::1]）
            # 会让 httpx 构造 URLPattern 时抛 InvalidURL("Invalid port: ':1]'")，
            # 整个 /api 代理层随之 502（2026-11-23 实测）。
            trust_env=False,
        )
    return _http_client


# ── 高频轮询 TTL 缓存 -------------------------------------------------
# 前端 3s 轮询 execution/status + status-bar，TTL 缓存防止同一窗口内的重入击穿
_TTL_CACHE: dict[str, tuple[float, object]] = {}
_TTL_CACHE_LOCK = threading.Lock()


def _ttl_cache_get(key: str, ttl: float) -> object | None:
    """获取 TTL 缓存项，过期或缺失返回 None。"""
    with _TTL_CACHE_LOCK:
        entry = _TTL_CACHE.get(key)
        if entry is not None and (time.monotonic() - entry[0]) < ttl:
            return entry[1]
        return None


def _ttl_cache_set(key: str, value: object) -> None:
    """写入 TTL 缓存项。"""
    with _TTL_CACHE_LOCK:
        _TTL_CACHE[key] = (time.monotonic(), value)


def _ttl_cache_evict(key: str) -> None:
    """主动失效缓存。"""
    with _TTL_CACHE_LOCK:
        _TTL_CACHE.pop(key, None)


class FastAPIHandler(GovernanceMixin, ExecutionMixin, ChatMixin, LlmMixin):
    """无 BaseHTTPRequestHandler 的 Handler，供 FastAPI 路由调用。"""

    def __init__(self):
        self.path = ""


_handler: FastAPIHandler | None = None


def get_handler(request: Request | None = None) -> FastAPIHandler:
    global _handler
    if _handler is None:
        _handler = FastAPIHandler()
    if request:
        qs = request.url.query
        _handler.path = request.url.path + (f"?{qs}" if qs else "")
    return _handler


def _json_result(result):
    """将 Mixin 返回的 (status, data) 转为 JSONResponse。"""
    if isinstance(result, tuple):
        status, data = result
        return JSONResponse(content=data, status_code=status)
    return JSONResponse(content=result)


def _unwrap_result(result):
    """将 Mixin 返回的 (status, data) 转为纯数据。"""
    if isinstance(result, tuple):
        _status, data = result
        return data
    return result


def _html_response(path: Path):
    """HTML 入口禁止缓存，确保刷新后总拿到最新入口文件。"""
    return FileResponse(
        path,
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"},
    )


async def _safe_backend_get(
    path: str, default, *, timeout: float | None = None
):
    """聚合接口内部读取业务后端数据，失败时返回默认值而不打断整包。

    ``timeout``：单次请求超时（秒）；默认使用客户端全局超时（60s）。
    bootstrap 聚合应传入较短超时，避免拖死首屏。
    """
    if not _BACKEND_BASE:
        # 干净设备（SIQQIS_CORE-only）本来就不部署业务后端：直接返回调用方给的默认值，
        # 不为每个聚合项卡满超时。注意这不是“换源兜底”——本函数契约就是 get-or-default，
        # 且这里没有第二个上游可换（8888 分支已删，见 D-1）。
        return default
    try:
        eff_timeout = timeout if timeout is not None else None
        kwargs = {}
        if eff_timeout is not None:
            kwargs["timeout"] = eff_timeout
        resp = await _get_http_client().get(path, **kwargs)
        if resp.status_code == 200:
            return resp.json()
    except Exception as exc:
        logger.warning("[8099] aggregate backend fetch failed %s: %s", path, exc)
    return default


async def _safe_backend_get_timed(
    path: str, default, label: str, *, backend_timeout: float | None = None
) -> tuple[str, object, float]:
    """与 _safe_backend_get 相同，但返回 (标签, 数据, 耗时毫秒) 供 load_trace 使用。"""
    t0 = time.perf_counter()
    data = await _safe_backend_get(path, default, timeout=backend_timeout)
    return label, data, (time.perf_counter() - t0) * 1000.0


def _status_timeout_payload(reason: str = "status_timeout") -> dict:
    return {
        "daemon": {
            "status": "unknown",
            "pid": "-",
            "uptime": "-",
            "last_heartbeat": "-",
            "evolution_count": 0,
        },
        "main_service": {
            "status": "unknown",
            "port": "-",
            "last_heartbeat": "-",
        },
        "governance_score": 0,
        "uncommitted_changes": 0,
        "git_commit_due": False,
        "db_healthy": False,
        "db_backend": "-",
        "test_server_healthy": False,
        "files_scanned": 0,
        "files_over_limit_count": 0,
        "maturity_711_avg": 0,
        "last_governance_check": "-",
        "log_alerts_count": 0,
        "pending_count": 0,
        "production_service": {"enabled": False, "status": "unknown"},
        "partial": True,
        "degraded_reason": reason,
    }


async def _safe_local_call_timed(label: str, fn, default, *, timeout: float) -> tuple[str, object, float, bool, str]:
    """Run one local console reader with a hard response deadline.

    Slow local readers must not block /api/console/bootstrap. The worker thread
    may finish later, but the request returns a partial bundle on time.
    """
    t0 = time.perf_counter()
    try:
        result = await asyncio.wait_for(asyncio.to_thread(fn), timeout=timeout)
        return label, _unwrap_result(result), (time.perf_counter() - t0) * 1000.0, True, ""
    except asyncio.TimeoutError:
        logger.warning("[8099] local bootstrap fetch timed out %s after %.1fs", label, timeout)
        return label, default, (time.perf_counter() - t0) * 1000.0, False, "timeout"
    except Exception as exc:
        logger.warning("[8099] local bootstrap fetch failed %s: %s", label, exc)
        return label, default, (time.perf_counter() - t0) * 1000.0, False, str(exc)[:160]


# ── GET 路由 ─────────────────────────────────────────────────
@app.get("/api/status")
async def api_status():
    h = get_handler()
    # _api_status() 内部包含多项同步 I/O，放在线程池执行避免阻塞事件循环。
    try:
        result = await asyncio.wait_for(
            asyncio.to_thread(h._api_status),
            timeout=max(0.5, _STATUS_LOCAL_TIMEOUT_SEC),
        )
    except asyncio.TimeoutError:
        logger.warning("[8099] /api/status timed out after %.1fs", _STATUS_LOCAL_TIMEOUT_SEC)
        result = (200, _status_timeout_payload())
    return _json_result(result)


@app.get("/api/healthz")
async def api_healthz():
    """轻量健康检查：自身进程存活 + uvicorn 已绑定端口 = healthy。

    设计原则（ADR-0306 扩展）：
    - 冷启动时 heartbeat.json 尚不存在（由 king_agent_daemon.py 独立进程写入），
      依赖外部文件会导致启动探针永远失败 → 自愈死循环。
    - /api/healthz 的职责是回答"8099 是否活着"，而非"daemon 是否在写心跳"。
    - 能执行到此路由即证明进程存活 + 端口绑定成功 → 始终返回 200。
    - 心跳信息作为可选富化字段附加，不参与健康判定。
    """
    heartbeat_ts = None
    heartbeat_age_seconds = None
    daemon_status = "unknown"
    daemon_pid = None
    try:
        if HEARTBEAT_FILE.exists():
            data = json.loads(HEARTBEAT_FILE.read_text(encoding="utf-8"))
            daemon_status = str(data.get("status", "unknown"))
            heartbeat_ts = str(data.get("timestamp", "")) or None
            daemon_pid = data.get("pid")
            if heartbeat_ts:
                dt = datetime.fromisoformat(heartbeat_ts.replace("Z", "+00:00"))
                heartbeat_age_seconds = max(0.0, (datetime.now(timezone.utc) - dt).total_seconds())
    except Exception:
        pass

    return JSONResponse(
        status_code=200,
        content={
            "ok": True,
            "service": "king_console",
            "pid": os.getpid(),
            "daemon_heartbeat": {
                "status": daemon_status,
                "timestamp": heartbeat_ts,
                "age_seconds": heartbeat_age_seconds,
                "pid": daemon_pid,
            },
        },
    )


@app.get("/api/governance")
async def api_governance():
    return _json_result(get_handler()._api_governance())


# ── P1: 8099 低风险治理端点 — KG 治理 / 日志维护 / 体征告警 ──

@app.get("/api/governance/kg/freshness")
async def api_kg_freshness():
    return _json_result(get_handler()._api_kg_freshness())


@app.get("/api/governance/kg/staleness")
async def api_kg_staleness():
    return _json_result(get_handler()._api_kg_staleness())


@app.get("/api/governance/kg/duplicates")
async def api_kg_duplicates():
    return _json_result(get_handler()._api_kg_duplicates())


@app.get("/api/governance/kg/contract")
async def api_kg_contract():
    return _json_result(get_handler()._api_kg_contract())


@app.post("/api/governance/kg/build")
async def api_kg_build(request: Request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    return _json_result(get_handler()._api_kg_build(body))


@app.post("/api/governance/log-rotate")
async def api_log_rotate(request: Request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    return _json_result(get_handler()._api_log_rotate(body))


@app.post("/api/governance/cleanup-longrun")
async def api_cleanup_longrun(request: Request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    return _json_result(get_handler()._api_cleanup_longrun(body))


@app.get("/api/governance/vitals-alerts")
async def api_vitals_alerts():
    return _json_result(get_handler()._api_vitals_alerts())


@app.get("/api/governance/restart-violations")
async def api_restart_violations():
    return _json_result(get_handler()._api_restart_violations())


# ── P2-P7: 新治理端点 ─────────────────────────────────────────

@app.get("/api/governance/drift/pseudo-stability")
async def api_drift_pseudo():
    return _json_result(get_handler()._api_drift_pseudo())


@app.get("/api/governance/drift/shadow")
async def api_drift_shadow():
    return _json_result(get_handler()._api_drift_shadow())


@app.get("/api/governance/drift/pattern")
async def api_drift_pattern():
    return _json_result(get_handler()._api_drift_pattern())


@app.post("/api/governance/drift/reset")
async def api_drift_reset(request: Request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    return _json_result(get_handler()._api_drift_reset(body))


@app.post("/api/governance/brief")
async def api_gov_brief(request: Request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    h = get_handler()
    result = await asyncio.to_thread(h._api_gov_brief, body)
    return _json_result(result)


@app.get("/api/governance/brief/{brief_id}")
async def api_gov_brief_history(brief_id: str):
    return _json_result(get_handler()._api_gov_brief_history(brief_id))


@app.post("/api/governance/trend")
async def api_gov_trend(request: Request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    h = get_handler()
    result = await asyncio.to_thread(h._api_gov_trend, body)
    return _json_result(result)


@app.get("/api/governance/firewall/latest-verdict")
async def api_firewall_verdict():
    return _json_result(get_handler()._api_firewall_verdict())


@app.get("/api/governance/firewall/ml-status")
async def api_firewall_ml():
    return _json_result(get_handler()._api_firewall_ml())


@app.get("/api/governance/firewall/stage-coverage")
async def api_firewall_coverage():
    return _json_result(get_handler()._api_firewall_coverage())


@app.get("/api/governance/firewall/correlation")
async def api_firewall_correlation():
    return _json_result(get_handler()._api_firewall_correlation())


@app.get("/api/governance/history")
async def api_gov_history():
    return _json_result(get_handler()._api_gov_history())


@app.get("/api/governance/history/{entry_id}")
async def api_gov_history_detail(entry_id: str):
    return _json_result(get_handler()._api_gov_history_detail(entry_id))


@app.post("/api/governance/batch-check")
async def api_batch_check(request: Request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    return _json_result(get_handler()._api_batch_check(body))


@app.post("/api/governance/notify-inbox")
async def api_notify_inbox(request: Request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    return _json_result(get_handler()._api_notify_inbox(body))


@app.get("/api/inbox")
async def api_inbox():
    return _json_result(get_handler()._api_inbox())


@app.get("/api/inbox/pending")
async def api_inbox_pending():
    return _json_result(get_handler()._api_inbox_pending())


@app.get("/api/cognitive_distill/review")
async def api_cognitive_distill_review_get():
    """列出认知蒸馏草案审批队列（pending/approved/rejected）。"""

    def _run():
        from siqqis_core.src.siqqis_core.scripts import cognitive_distill

        return cognitive_distill.review_drafts()

    data = await asyncio.to_thread(_run)
    return JSONResponse(content=data)


@app.post("/api/cognitive_distill/review")
async def api_cognitive_distill_review_post(request: Request):
    """批准/驳回草案；写审计 JSONL + 更新 _review_state（approve 仍落盘 .cursor/rules/）。"""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "invalid_json"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"ok": False, "error": "invalid_body"}, status_code=400)
    action = str(body.get("action") or "").strip().lower()
    reason = str(body.get("reason") or "").strip()
    drafts_list = body.get("drafts")

    if action in ("approve_batch", "reject_batch"):
        if not isinstance(drafts_list, list) or len(drafts_list) == 0:
            return JSONResponse(
                {"ok": False, "error": "need_non_empty_drafts_array"},
                status_code=400,
            )
        names = [str(x).strip() for x in drafts_list if str(x).strip()]
        if len(names) > 80:
            return JSONResponse({"ok": False, "error": "batch_max_80"}, status_code=400)

        def _run_batch():
            from siqqis_core.src.siqqis_core.scripts import cognitive_distill

            if action == "approve_batch":
                return cognitive_distill.approve_drafts_batch(names)
            return cognitive_distill.reject_drafts_batch(names, reason=reason)

        data = await asyncio.to_thread(_run_batch)
        ok = bool(data.get("ok"))
        return JSONResponse(content=data, status_code=200 if ok else 400)

    draft = str(body.get("draft") or body.get("file") or "").strip()
    if action not in ("approve", "reject") or not draft:
        return JSONResponse(
            {"ok": False, "error": "need_action_approve_or_reject_and_draft"},
            status_code=400,
        )

    def _run():
        from siqqis_core.src.siqqis_core.scripts import cognitive_distill

        if action == "approve":
            return cognitive_distill.approve_draft(draft)
        return cognitive_distill.reject_draft(draft, reason=reason)

    data = await asyncio.to_thread(_run)
    ok = bool(data.get("ok"))
    return JSONResponse(content=data, status_code=200 if ok else 400)


@app.get("/api/config")
async def api_config_get():
    return _json_result(get_handler()._api_config_get())


@app.get("/api/tasks")
async def api_tasks_get():
    return _json_result(get_handler()._api_tasks_get())


@app.get("/api/outbox")
async def api_outbox():
    return _json_result(get_handler()._api_outbox())


@app.get("/api/chat/sessions")
async def api_chat_sessions(request: Request):
    h = get_handler(request)
    return _json_result(h._api_chat_sessions())


@app.get("/api/chat/session/{session_id}")
async def api_chat_session_messages(request: Request, session_id: str):
    h = get_handler(request)
    return _json_result(h._api_chat_session_messages(session_id))


@app.get("/api/chat/stats")
async def api_chat_stats():
    return _json_result(get_handler()._api_chat_stats())


@app.get("/api/chat/system-prompt")
async def api_chat_system_prompt_get():
    return _json_result(get_handler()._api_chat_system_prompt_get())


@app.get("/api/chat/intent-metrics")
async def api_chat_intent_metrics(request: Request):
    h = get_handler(request)
    return _json_result(h._api_chat_intent_metrics())


@app.get("/api/chat/quality-metrics")
async def api_chat_quality_metrics(request: Request):
    h = get_handler(request)
    return _json_result(h._api_chat_quality_metrics())


@app.get("/api/chat/history")
async def api_chat_history(
    request: Request,
    session_id: str = None,
    source: str = None,
    limit: int = 50,
):
    """统一对话历史（与业务后端契约一致，8099 独立可用）。"""
    return _json_result(
        get_handler(request)._api_chat_history(
            session_id=session_id, source=source, limit=limit
        )
    )


@app.get("/api/chat/poll")
async def api_chat_poll(session_id: str, after_id: int = 0):
    """双端实时同步轮询。"""
    return _json_result(get_handler()._api_chat_poll(session_id, after_id))


@app.get("/api/chat/sync-state")
async def api_chat_sync_state(source: str = None, session_id: str = None):
    """轻量同步状态，用于减少 history 轮询。"""
    return _json_result(get_handler()._api_chat_sync_state(source=source, session_id=session_id))


@app.get("/api/execution/status")
async def api_execution_status():
    # 0.5s TTL 缓存防前端 3s 双路轮询击穿
    cached = _ttl_cache_get("execution_status", 0.5)
    if cached is not None:
        return JSONResponse(content=cached)
    result = _unwrap_result(get_handler()._api_execution_status())
    _ttl_cache_set("execution_status", result)
    return JSONResponse(content=result)


@app.get("/api/execution/stream")
async def api_execution_stream():
    h = get_handler()
    return StreamingResponse(
        h._api_execution_stream_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "Access-Control-Allow-Origin": "*",
        },
    )


@app.get("/api/execution/live")
async def api_execution_live():
    h = get_handler()
    return StreamingResponse(
        h._api_execution_live_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "Access-Control-Allow-Origin": "*",
        },
    )


@app.get("/api/execution/compass-stream")
async def api_execution_compass_stream():
    h = get_handler()
    return StreamingResponse(
        h._api_execution_compass_stream_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "Access-Control-Allow-Origin": "*",
        },
    )


@app.get("/api/execution/result")
async def api_execution_result(request: Request):
    trace_id = str(request.query_params.get("trace_id") or "").strip()
    activation_id = str(request.query_params.get("activation_id") or "").strip()
    return _json_result(get_handler()._api_execution_result(trace_id=trace_id, activation_id=activation_id))


@app.get("/api/cost/dashboard")
async def api_cost_dashboard():
    return _json_result(get_handler()._api_cost_dashboard())


@app.get("/api/git/status-bar")
async def api_git_status_bar():
    return _json_result(get_handler()._api_git_status_bar())


@app.get("/api/git/branches")
async def api_git_branches():
    return _json_result(get_handler()._api_git_branches())


@app.get("/api/git/log")
async def api_git_log():
    return _json_result(get_handler()._api_git_log())


@app.get("/api/todo/list")
async def api_todo_list():
    return _json_result(get_handler()._api_todo_list())


async def build_console_bootstrap_payload() -> tuple[dict, str]:
    """8099 / 业务后端 parity 共用的控制台首屏聚合载荷（纯数据 + Server-Timing 字符串）。"""
    wall0 = time.perf_counter()
    hh = get_handler()

    local_timeout = max(0.5, min(_BOOTSTRAP_LOCAL_TIMEOUT_SEC, 15.0))
    local_jobs = asyncio.gather(
        _safe_local_call_timed(
            "status",
            hh._api_status,
            _status_timeout_payload("bootstrap_status_timeout"),
            timeout=local_timeout,
        ),
        _safe_local_call_timed(
            "governance",
            hh._api_governance,
            {"score": 0, "max_score": 100, "checks": {}, "partial": True},
            timeout=local_timeout,
        ),
        _safe_local_call_timed("inbox", hh._api_inbox, {"messages": []}, timeout=local_timeout),
        _safe_local_call_timed("tasks", hh._api_tasks_get, {"tasks": []}, timeout=local_timeout),
        _safe_local_call_timed("config", hh._api_config_get, {}, timeout=local_timeout),
        _safe_local_call_timed(
            "pending_inbox",
            hh._api_inbox_pending,
            {"count": 0, "messages": []},
            timeout=local_timeout,
        ),
    )
    local_rows = await local_jobs
    local_by_label = {row[0]: row for row in local_rows}
    local_status = local_by_label["status"][1]
    local_governance = local_by_label["governance"][1]
    local_inbox = local_by_label["inbox"][1]
    local_tasks = local_by_label["tasks"][1]
    local_config = local_by_label["config"][1]
    local_pending = local_by_label["pending_inbox"][1]
    local_ms = {row[0]: round(row[2], 2) for row in local_rows}
    local_errors = {row[0]: row[4] for row in local_rows if not row[3]}
    local_bundle_ms = round(max(row[2] for row in local_rows), 2)

    bt = max(3.0, min(_BOOTSTRAP_BACKEND_TIMEOUT_SEC, 60.0))
    backend_jobs = asyncio.gather(
        _safe_backend_get_timed(
            "/api/siqqis_core/memory/stats", None, "memory_stats", backend_timeout=bt
        ),
        _safe_backend_get_timed(
            "/api/agent-router/status", None, "agent_router_status", backend_timeout=bt
        ),
        _safe_backend_get_timed(
            "/api/agent-router/runtime", None, "agent_router_runtime", backend_timeout=bt
        ),
        _safe_backend_get_timed(
            "/api/agent-router/list", {"agents": []}, "agent_router_list", backend_timeout=bt
        ),
        _safe_backend_get_timed(
            "/api/agent-router/stats", {"agents": []}, "agent_router_stats", backend_timeout=bt
        ),
    )
    backend_rows = await backend_jobs
    by_label = {row[0]: row for row in backend_rows}
    memory_bus = by_label["memory_stats"][1]
    agent_router_status = by_label["agent_router_status"][1]
    agent_router_runtime = by_label["agent_router_runtime"][1]
    agent_router_list = by_label["agent_router_list"][1]
    agent_router_stats = by_label["agent_router_stats"][1]
    backend_ms = {row[0]: round(row[2], 2) for row in backend_rows}
    backend_slowest_ms = round(max(row[2] for row in backend_rows), 2)
    total_ms = round((time.perf_counter() - wall0) * 1000.0, 2)

    load_trace = {
        "endpoint": "/api/console/bootstrap",
        "local_bundle_ms": local_bundle_ms,
        "local_ms": local_ms,
        "local_errors": local_errors,
        "local_per_request_timeout_sec": local_timeout,
        "backend_ms": backend_ms,
        "backend_parallel_slowest_ms": backend_slowest_ms,
        "backend_per_request_timeout_sec": bt,
        "server_total_ms": total_ms,
    }
    server_timing = (
        f"king_local;dur={local_bundle_ms:.1f}, "
        f"king_backend_parallel;dur={backend_slowest_ms:.1f}, "
        f"king_total;dur={total_ms:.1f}"
    )
    content = {
        "ok": True,
        "partial": bool(local_errors),
        "status": local_status,
        "governance": local_governance,
        "inbox": local_inbox.get("messages", []) if isinstance(local_inbox, dict) else [],
        "tasks": local_tasks.get("tasks", []) if isinstance(local_tasks, dict) else [],
        "config": local_config,
        "pending_inbox": local_pending,
        "memory_bus": memory_bus,
        "agent_router": {
            "status": agent_router_status,
            "runtime": agent_router_runtime,
            "list": agent_router_list,
            "stats": agent_router_stats,
        },
        "load_trace": load_trace,
    }
    return content, server_timing


@app.get("/api/console/bootstrap")
async def api_console_bootstrap():
    """8099 控制台主聚合接口，收束首屏和控制面板主数据。"""
    content, server_timing = await build_console_bootstrap_payload()
    return JSONResponse(content=content, headers={"Server-Timing": server_timing})


@app.get("/api/console/status-bar")
async def api_console_status_bar():
    """状态栏聚合接口，减少 git/cost/todo 三连请求。"""
    # 0.5s TTL 缓存防前端 3s 双路轮询击穿
    cached = _ttl_cache_get("status_bar", 0.5)
    if cached is not None:
        return JSONResponse(content=cached)
    h = get_handler()
    result = {
        "ok": True,
        "git_bar": _unwrap_result(h._api_git_status_bar()),
        "cost_info": _unwrap_result(h._api_cost_dashboard()),
        "todo_list": _unwrap_result(h._api_todo_list()),
    }
    _ttl_cache_set("status_bar", result)
    return JSONResponse(content=result)


@app.get("/api/goals/list")
async def api_goals_list():
    return _json_result(get_handler()._api_goals_list())


@app.get("/api/parallel/status")
async def api_parallel_status():
    return _json_result(get_handler()._api_parallel_status())


@app.get("/api/dynamic-router/profiles")
async def api_router_profiles():
    return _json_result(get_handler()._api_router_profiles())


@app.get("/api/evolution/dashboard")
async def api_evolution_dashboard():
    return _json_result(get_handler()._api_evolution_dashboard())


@app.get("/api/context-optimizer/status")
async def api_context_optimizer_status():
    return _json_result(get_handler()._api_context_optimizer_status())


@app.get("/api/distill/review")
async def api_distill_review():
    """列出蒸馏草案审批状态（pending/approved/rejected）。"""
    try:
        from siqqis_core.src.siqqis_core.scripts.cognitive_distill import review_drafts

        result = await asyncio.to_thread(review_drafts)
        return JSONResponse(content=result, status_code=200)
    except Exception as e:
        logger.warning("[8099] distill review failed: %s", e)
        return JSONResponse(content={"ok": False, "error": str(e)}, status_code=500)


@app.get("/api/chain/overview")
async def api_chain_overview():
    return _json_result(get_handler()._api_chain_overview())


@app.get("/api/chain/alerts-stream")
async def api_chain_alerts_stream(since: str | None = None):
    """SSE 增量推送链路告警。支持 ?since=ISO_TIMESTAMP 只返回该时间之后的事件。"""
    h = get_handler()
    return StreamingResponse(
        h._api_chain_alerts_stream_gen(since=since),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "Access-Control-Allow-Origin": "*",
        },
    )


# ── POST 路由 ────────────────────────────────────────────────
@app.post("/api/config")
async def api_config_save(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    return _json_result(get_handler()._api_config_save(body or {}))


@app.post("/api/tasks")
async def api_tasks_submit(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    return _json_result(get_handler()._api_tasks_submit(body or {}))


@app.post("/api/action")
async def api_action(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    return _json_result(get_handler()._api_action(body or {}))


@app.post("/api/llm/ask")
async def api_llm_ask(request: Request):
    _fallback = _llm_siqqis_core_only_probe("llm_ask", "/api/llm/ask")
    if _fallback is not None:
        return _fallback
    body = await request.json() if request.headers.get("content-length") else {}
    return _json_result(get_handler()._api_llm_ask(body or {}))


@app.post("/api/llm/probe")
async def api_llm_probe(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    return JSONResponse(content=await probe_llm_config((body or {}).get("config_id", "")))


@app.post("/api/thinking/run")
async def api_thinking_run(request: Request):
    _fallback = _llm_siqqis_core_only_probe("thinking_run", "/api/thinking/run")
    if _fallback is not None:
        return _fallback
    body = await request.json() if request.headers.get("content-length") else {}
    return _json_result(get_handler()._api_thinking_run(body or {}))


@app.post("/api/llm/think-stream")
async def api_llm_think_stream(request: Request):
    _fallback = _llm_siqqis_core_only_probe("llm_think_stream", "/api/llm/think-stream")
    if _fallback is not None:
        return _fallback
    body = await request.json() if request.headers.get("content-length") else {}
    question = (body or {}).get("question", "")
    h = get_handler()
    return StreamingResponse(
        h._handle_thinking_stream_gen(question, body or {}),
        media_type="text/event-stream; charset=utf-8",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "Access-Control-Allow-Origin": "*",
        },
    )


@app.post("/api/git/action")
async def api_git_action(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    return _json_result(get_handler()._api_git_action(body or {}))


@app.post("/api/todo/update")
async def api_todo_update(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    return _json_result(get_handler()._api_todo_update(body or {}))


@app.post("/api/inbox/test")
async def api_inbox_test(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    return _json_result(get_handler()._api_inbox_test(body or {}))


@app.post("/api/inbox/ack")
async def api_inbox_ack(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    return _json_result(get_handler()._api_inbox_ack(body or {}))


@app.post("/api/inbox/ack-batch")
async def api_inbox_ack_batch(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    return _json_result(get_handler()._api_inbox_ack_batch(body or {}))


@app.post("/api/chat/system-prompt")
async def api_chat_system_prompt_put(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    return _json_result(get_handler()._api_chat_system_prompt_put(body or {}))


@app.post("/api/execution/dispatch")
async def api_execution_dispatch(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    return _json_result(get_handler()._api_execution_dispatch(body or {}))


@app.post("/api/execution/confirm")
async def api_execution_confirm(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    return _json_result(get_handler()._api_execution_confirm(body or {}))


@app.post("/api/execution/reject")
async def api_execution_reject(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    return _json_result(get_handler()._api_execution_reject(body or {}))


@app.post("/api/execution/takeover")
async def api_execution_takeover(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    return _json_result(get_handler()._api_execution_takeover(body or {}))


@app.post("/api/execution/screenshot")
async def api_execution_screenshot(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    return _json_result(get_handler()._api_execution_screenshot(body or {}))


@app.post("/api/goals/create")
async def api_goals_create(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    return _json_result(get_handler()._api_goals_create(body or {}))


@app.post("/api/parallel/submit")
async def api_parallel_submit(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    return _json_result(get_handler()._api_parallel_submit(body or {}))


@app.post("/api/evolution/create")
async def api_evolution_create(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    return _json_result(get_handler()._api_evolution_create(body or {}))


@app.post("/api/context-optimizer/experiment")
async def api_context_experiment(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    return _json_result(get_handler()._api_context_experiment(body or {}))


@app.post("/api/distill/approve")
async def api_distill_approve(request: Request):
    """批准蒸馏草案并写入 .cursor/rules/。body: {draft: str}"""
    body = await request.json() if request.headers.get("content-length") else {}
    draft = (body or {}).get("draft", "")
    if not draft:
        return JSONResponse(content={"ok": False, "error": "missing field: draft"}, status_code=400)
    try:
        from siqqis_core.src.siqqis_core.scripts.cognitive_distill import approve_draft

        result = await asyncio.to_thread(approve_draft, draft)
        status_code = 200 if result.get("ok") else 400
        return JSONResponse(content=result, status_code=status_code)
    except Exception as e:
        logger.warning("[8099] distill approve failed: %s", e)
        return JSONResponse(content={"ok": False, "error": str(e)}, status_code=500)


@app.post("/api/distill/reject")
async def api_distill_reject(request: Request):
    """驳回蒸馏草案。body: {draft: str, reason?: str}"""
    body = await request.json() if request.headers.get("content-length") else {}
    draft = (body or {}).get("draft", "")
    reason = (body or {}).get("reason", "")
    if not draft:
        return JSONResponse(content={"ok": False, "error": "missing field: draft"}, status_code=400)
    try:
        from siqqis_core.src.siqqis_core.scripts.cognitive_distill import reject_draft

        result = await asyncio.to_thread(reject_draft, draft, reason)
        status_code = 200 if result.get("ok") else 400
        return JSONResponse(content=result, status_code=status_code)
    except Exception as e:
        logger.warning("[8099] distill reject failed: %s", e)
        return JSONResponse(content={"ok": False, "error": str(e)}, status_code=500)


@app.post("/api/distill/trigger")
async def api_distill_trigger(request: Request):
    """手动触发一轮蒸馏。body: {force?: bool}"""
    body = await request.json() if request.headers.get("content-length") else {}
    force = bool((body or {}).get("force", False))
    try:
        from scripts.hooks.distill_trigger import maybe_trigger_distill

        result = await asyncio.to_thread(maybe_trigger_distill, force)
        return JSONResponse(content={"ok": True, **result}, status_code=200)
    except Exception as e:
        logger.warning("[8099] distill trigger failed: %s", e)
        return JSONResponse(content={"ok": False, "error": str(e)}, status_code=500)


# ── Voice / SIQQIS_CORE 本地路由（8099 自治，不依赖外部业务后端）────────────
# 2026-09-15 批量清债：六个业务域路由族全部改表驱动动态挂载，撤掉静态 from api.* 死 import。
_mount_business_domain(app, "api.voice_endpoints", "router", name="voice router")
_mount_business_domain(app, "api.siqqis_core_endpoints", "router", name="siqqis_core router")
_mount_business_domain(app, "api.agent_router_endpoints", "router", name="agent-router")
_mount_business_domain(app, "api.taiji_engine_routes", "router", name="taiji engine router")
_mount_business_domain(app, "api.road_endpoints", "router", name="road disease router")
_mount_business_domain(app, "api.road_ws", "router", name="road disease WebSocket router")

# ─────────── K-3 · 用户管理本地可观测 · gateway audit tail (只读) ───────────
# 注意: 必须在 /api/{path:path} 代理路由 *之前* 注册 · 否则请求被代理吞
# 零跨服同步: 与业务后端共享文件系统 · 直接 tail logs/gateway_audit.jsonl
# 不 push · 不订阅 · 读端独立崩溃不影响写端 · 写端限流也不影响读端。

_GATEWAY_AUDIT_FILE = (
    Path(__file__).resolve().parent.parent / "logs" / "gateway_audit.jsonl"
)


def _tail_jsonl(path: Path, n: int) -> list[dict]:
    """返回末尾 n 行 · 每行试 json.loads · 解析失败条目跳过。"""
    if not path.exists():
        return []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError:
        return []
    tail = lines[-n:] if n > 0 else lines
    out: list[dict] = []
    for line in tail:
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except (json.JSONDecodeError, ValueError):
            continue
    return out


@app.get("/api/audit/gateway")
async def audit_gateway_tail(
    tail: int = 50,
    endpoint_prefix: str = "",
    role: str = "",
):
    """读 logs/gateway_audit.jsonl 末尾 N 行 · 支持前缀/角色过滤 · 只读。

    Query:
        tail: 末尾行数(默认 50, 上限 500)
        endpoint_prefix: 只保留 endpoint 以此开头的记录
        role: 只保留指定 role
    """
    n = max(1, min(500, int(tail or 50)))
    rows = _tail_jsonl(_GATEWAY_AUDIT_FILE, n)
    if endpoint_prefix:
        rows = [r for r in rows if str(r.get("endpoint", "")).startswith(endpoint_prefix)]
    if role:
        rows = [r for r in rows if r.get("role") == role]
    return {
        "ok": True,
        "file": str(_GATEWAY_AUDIT_FILE),
        "file_exists": _GATEWAY_AUDIT_FILE.exists(),
        "count": len(rows),
        "tail": n,
        "records": rows,
    }


# ── SIQQIS_CORE 域原生挂载（2026-12-12 链路修复 B 节）────────────────
# 病灶：8099 发行引擎从不原生实现 /api/siqqis/* 与 /api/siqqis/*，而是整体硬转发给
#      SIQQIS_ADMIN_HOST（默认 127.0.0.1:8888）的生命服务；8888 不在发行包内 →
#      干净设备上桌宠的观测面（obs_rain）、具身状态、记忆接口一律 404/502。
# 裁定（已定案，不重新论证）：
#      D-1 catch-all 收窄到业务后端，SIQQIS_CORE 域未挂载就让它 404（不再转发）；
#      D-2 路由全挂 —— 这一簇是一个面，部分挂=半截链路，故整簇 include，不逐接口打补丁；
#      D-3 引擎不可用保留显式报错，不保留任何兜底（换源/降级一律不做）。
# 三条硬约束：
#      1) 必须注册在 @app.api_route("/api/{path:path}") 之前，否则被 catch-all 代理吞；
#      2) 不走 _mount_business_domain()：那是“业务仓域”声明表门禁
#         （legacy_api_domain.deployed），SIQQIS_CORE 域会被整类跳过；
#      3) 不写 try/except：导入失败＝发行包缺件，必须启动即炸。
#         包一层 except 就是 G 节要删的兜底，报错不是兜底。
from siqqis_core.api.siqqis_router import router as _SIQQIS_SIQQIS_ROUTER
from siqqis_core.api.mother_projection_router import router as _SIQQIS_MOTHER_ROUTER
from siqqis_core.services.siqqis.body_projection import siqqis_router as _SIQQIS_SIQQIS_ROUTER
from siqqis_core.services.siqqis.chat_projection import siqqis_chat_router as _SIQQIS_SIQQIS_CHAT_ROUTER
# 2026-12-12 补挂（断流修复）：/api/siqqis/life 是桌宠生命面的唯一入口
# （activity/vitality/freshness/platforms/events，schema=siqqis.life.v1）。
# 这条路由一直只活在母仓 `siqqis_core/api/serve.py`（8888 生命服务）里，引擎源仓没有这份文件，
# 所以 D-1 拆掉转发帘之后它就 404 了 —— 桌宠立刻判"生命服务断流"。
# 结论：这一簇必须按**面**补齐，挂 4 个是半截链路，挂 5 个才是完整的 SIQQIS_CORE 域。
from siqqis_core.services.siqqis.life_projection import siqqis_life_router as _SIQQIS_SIQQIS_LIFE_ROUTER

_SIQQIS_DOMAIN_ROUTERS = (
    _SIQQIS_MOTHER_ROUTER,
    _SIQQIS_SIQQIS_ROUTER,
    _SIQQIS_SIQQIS_ROUTER,
    _SIQQIS_SIQQIS_CHAT_ROUTER,
    _SIQQIS_SIQQIS_LIFE_ROUTER,
)
for _siqqis_core_router in _SIQQIS_DOMAIN_ROUTERS:
    app.include_router(_siqqis_core_router)
logger.info(
    "[8099] SIQQIS_CORE 域原生挂载：%d 条（mother=%d siqqis=%d siqqis=%d siqqis_chat=%d siqqis_life=%d）",
    sum(len(_r.routes) for _r in _SIQQIS_DOMAIN_ROUTERS),
    len(_SIQQIS_MOTHER_ROUTER.routes),
    len(_SIQQIS_SIQQIS_ROUTER.routes),
    len(_SIQQIS_SIQQIS_ROUTER.routes),
    len(_SIQQIS_SIQQIS_CHAT_ROUTER.routes),
    len(_SIQQIS_SIQQIS_LIFE_ROUTER.routes),
)

# ── 代理与静态 ───────────────────────────────────────────────
# 8099 代理帘 · 显性通道化（2026-04-22 血案后加固）
# 此前成功代理完全不打日志，导致 /api/siqqis/* 看似 8099 响应、实际承载在业务后端，
# SSOT 修改后只重启 8099 会出现"节点新、canonical_bridge_focus 旧"的错位诊断假象。
# 对齐 .cursor/rules/auto-restart-server.mdc §LAW_NO_PROXY_BLINDSPOT
#
# 2026-12-12 链路修复 D-1/D-2：代理帘只对**业务后端**开口。
#   ① 原来 /api/siqqis/* 与 /api/siqqis/* 被整体转到 SIQQIS_ADMIN_HOST(8888)，
#      而发行包里没有 8888 → 干净设备上这一整面 502；这面现在由本进程原生承载。
#   ② SIQQIS_CORE 域（siqqis / siqqis）**不参与代理**：没挂上就是 404，
#      不"转发给自己"、也不"转发给一个可能不存在的服务"（D-1）。
#   ③ 业务后端未配置（SIQQIS_BACKEND_HOST 空）→ 503 明说没配，不回落任何默认地址。
# 判据（G-2）：包内除注释/声明表外的 8888 引用必须为 0；此文件已无。
_SIQQIS_DOMAIN_PREFIXES = ("siqqis", "siqqis")


@app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "DELETE"])
async def api_proxy(request: Request, path: str):
    """业务后端代理帘（SIQQIS_CORE 域不在此列，见 D-1）。"""
    global _http_client
    normalized = str(path or "").lstrip("/")
    _top = normalized.split("/", 1)[0]

    if _top in _SIQQIS_DOMAIN_PREFIXES:
        # D-1：SIQQIS_CORE 域未挂载就让它 404。走到这里＝这条路径**没有**被送进代理
        # （原生路由在该 catch-all 之前注册），而不是送进去碰运气。
        logger.warning(
            "[8099] SIQQIS_CORE 域路由未挂载（不转发）: %s %s", request.method, request.url.path
        )
        return JSONResponse(
            content={
                "ok": False,
                "error": "siqqis_core_domain_route_not_mounted",
                "path": request.url.path,
                "hint": "该路径属 SIQQIS_CORE 域，由本进程原生承载；未挂载即 404，不做转发（D-1）",
            },
            status_code=404,
        )

    if not _BACKEND_BASE:
        logger.warning(
            "[8099] 业务后端未配置（SIQQIS_BACKEND_HOST 为空），不转发: %s %s",
            request.method, request.url.path,
        )
        return JSONResponse(
            content={
                "ok": False,
                "error": "business_backend_not_configured",
                "path": request.url.path,
                "hint": "发行包（SIQQIS_CORE-only）不部署业务后端；需要请显式设置 SIQQIS_BACKEND_HOST",
            },
            status_code=503,
        )

    target_url = request.url.path
    if request.url.query:
        target_url = f"{target_url}?{request.url.query}"
    # 给 proxy 单次请求加上 deadline：防止业务后端慢响应吞掉 8099 前端连接池
    _proxy_default_timeout = 30.0  # 大部分 API 应在 15s 内，留缓冲
    _body = None
    _headers = None
    if request.method != "GET":
        _body = await request.body()
        _headers = {k: v for k, v in request.headers.items() if k.lower() != "host"}

    async def _send(_client: httpx.AsyncClient):
        if request.method == "GET":
            return await _client.get(target_url, timeout=_proxy_default_timeout)
        return await _client.request(
            request.method,
            target_url,
            content=_body,
            headers=_headers,
            timeout=_proxy_default_timeout,
        )

    try:
        resp = await _send(_get_http_client())
    except Exception as e:  # noqa: BLE001 - 后端不可达必须显式报，不许静默降级
        logger.warning(
            "[Proxy 8099→%s] %s %s → backend error: %s",
            _BACKEND_BASE, request.method, request.url.path, e,
        )
        # 单次重试：只刷新业务后端连接池（daemon 重启后 httpx 连接可能陈旧）。
        # 注意：重试的仍是同一个业务后端，没有任何第二个上游（D-3 不保留兜底）。
        try:
            _http_client = None
            resp = await _send(_get_http_client())
            logger.info(
                "[Proxy 8099→%s] retry %s %s → %d (after refresh)",
                _BACKEND_BASE, request.method, request.url.path, resp.status_code,
            )
        except Exception as e2:  # noqa: BLE001
            logger.warning(
                "[Proxy 8099→%s] retry also failed %s %s: %s",
                _BACKEND_BASE, request.method, request.url.path, e2,
            )
            return JSONResponse(
                content={"ok": False, "error": f"Backend unreachable: {e2}"},
                status_code=502,
            )
    logger.info(
        "[Proxy 8099→%s] %s %s → %d",
        _BACKEND_BASE, request.method, request.url.path, resp.status_code,
    )
    ct = resp.headers.get("content-type", "")
    if "application/json" in ct:
        return JSONResponse(content=resp.json(), status_code=resp.status_code)
    from fastapi.responses import Response
    return Response(
        content=resp.content,
        status_code=resp.status_code,
        media_type=ct or "application/octet-stream",
    )



@app.get("/")
async def root():
    """根路径返回前端入口。

    v0.9.2 分层：优先 `web_ui/dist/index.html`（Vite React 构建产物），未 build
    则降级到 `static/index.html`（极简零依赖版）。两者都缺才走 JSON 兜底。
    契约见 bundle/docs/sop/RELEASE_PACKAGE_STARTUP_SOP.md §三 fallback 语义。
    """
    if _web_ui_dist_index.exists():
        return _html_response(_web_ui_dist_index)
    static_index = _static_dir / "index.html"
    if static_index.exists():
        return _html_response(static_index)
    return JSONResponse(content={"message": "King Console"}, status_code=200)


@app.get("/governance")
@app.get("/governance/{path:path}")
async def governance_spa():
    """SPA 客户端路由 fallback：返回 index.html 让 React Router 处理。"""
    if _web_ui_dist_index.exists():
        return _html_response(_web_ui_dist_index)
    static_index = _static_dir / "index.html"
    if static_index.exists():
        return _html_response(static_index)
    return JSONResponse(content={"message": "King Console"}, status_code=200)


@app.get("/archive/road")
@app.get("/archive/road/{path:path}")
async def road_disease_spa(path: str = ""):
    """道路病害治理 SPA 客户端路由 fallback"""
    if _web_ui_dist_index.exists():
        return _html_response(_web_ui_dist_index)
    static_index = _static_dir / "index.html"
    if static_index.exists():
        return _html_response(static_index)
    return JSONResponse(content={"message": "King Console"}, status_code=200)


@app.get("/index.html")
async def index_html():
    return await root()


@app.get("/{path:path}")
async def serve_static(path: str):
    """静态文件回退。"""
    safe = Path(path).as_posix()
    if ".." in safe:
        return JSONResponse(content={"error": "Forbidden"}, status_code=403)
    file_path = _static_dir / safe
    if file_path.exists() and file_path.is_file():
        ext = file_path.suffix.lower()
        mime = MIME_MAP.get(ext, "application/octet-stream")
        if ext == ".html":
            return _html_response(file_path)
        return FileResponse(file_path, media_type=mime)
    return JSONResponse(content={"error": "Not found"}, status_code=404)


if __name__ == "__main__":
    # v0.9.5 W3 · ADR-0016 · `python king_console/app.py` 直跑入口（ADR-0016 W3 修复）
    # 历史：v0.9.2 `run-king-console.bat` 末尾直跑本文件 · 但文件无 `__main__` 块 · 致秒退无提示（exit 0）
    # 现修：标准 uvicorn.run · 端口从 $PORT 读取（默认 8099 · SIQQIS_CORE-only 发行包 SSOT 端口）
    # SOP: docs/sop/RELEASE_PACKAGE_STARTUP_SOP.md §二 B-档 · ADR-0016 §三 W3
    import uvicorn

    _host = os.environ.get("KING_CONSOLE_HOST", "127.0.0.1")
    _port = int(os.environ.get("KING_CONSOLE_PORT", os.environ.get("PORT", "8099")))
    _log_level = os.environ.get("KING_CONSOLE_LOG_LEVEL", "info")
    logger.info("[king-console] starting uvicorn on %s:%d (log=%s)", _host, _port, _log_level)
    uvicorn.run(app, host=_host, port=_port, log_level=_log_level)
