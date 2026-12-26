"""king_console 8099 · 攻性防壁 prod 灰度挂载

环境门闸: SIQQIS_FIREWALL_PROD=1
自检: detector.py --self-test 非零则拒绝挂载（仅告警 · 不阻塞进程启动由宿主决定）

用法: 在 king_console/app.py 创建 app 后调用 apply_king_console_firewall(app)
"""

from __future__ import annotations

import ipaddress
import logging
import subprocess
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_REPO = Path(__file__).resolve().parents[2]
_PROD_WHITELIST = _REPO / "config" / "firewall" / "prod_whitelist.txt"


def _load_allowlist() -> list[str]:
    if not _PROD_WHITELIST.exists():
        logger.warning("[firewall-prod] allowlist missing · no production bypass granted")
        return []
    out: list[str] = []
    for ln in _PROD_WHITELIST.read_text(encoding="utf-8").splitlines():
        s = ln.strip()
        if not s or s.startswith("#"):
            continue
        out.append(s)
    return out


def _client_ip(request: Any) -> str:
    from siqqis_core.firewall.identity import client_ip

    return client_ip(
        request.client.host if request.client else None,
        request.headers,
    )


def _ip_allowed(ip: str, allow: list[str]) -> bool:
    try:
        address = ipaddress.ip_address((ip or "").strip())
    except ValueError:
        return False
    for entry in allow:
        try:
            if address in ipaddress.ip_network(entry, strict=False):
                return True
        except ValueError:
            continue
    return False


def _detector_self_test_ok() -> bool:
    det = _REPO / "scripts" / "firewall" / "detector.py"
    if not det.exists():
        return False
    try:
        r = subprocess.run(
            [sys.executable, str(det), "--self-test"],
            cwd=str(_REPO),
            capture_output=True,
            text=True,
            timeout=45, encoding="utf-8", errors="replace",
        )
        return r.returncode == 0
    except Exception as e:
        logger.warning("detector self-test failed: %s", e)
        return False


def apply_king_console_firewall(app: Any) -> None:
    import os

    if str(_REPO) not in sys.path:
        sys.path.insert(0, str(_REPO))
    app.state.firewall_root = _REPO

    from siqqis_core.api.firewall_router import router as firewall_router

    required_paths = {route.path for route in firewall_router.routes}
    existing_paths = {getattr(route, "path", "") for route in app.routes}
    if required_paths <= existing_paths:
        logger.info("[firewall-prod] public situation/control router already mounted")
    elif existing_paths & required_paths:
        logger.error("[firewall-prod] partial firewall router mount · refusing duplicate or partial contract")
    else:
        app.include_router(firewall_router)
        logger.info("[firewall-prod] public situation/control router mounted")

    if os.environ.get("SIQQIS_FIREWALL_PROD", "").lower() != "1":
        return

    if not _detector_self_test_ok():
        logger.warning("[firewall-prod] detector --self-test failed · skipping offensive firewall mount")
        return

    allow = _load_allowlist()

    try:
        from starlette.middleware.base import BaseHTTPMiddleware  # type: ignore
    except Exception as e:
        logger.warning("[firewall-prod] starlette missing: %s", e)
        return

    class FirewallProdBypassMiddleware(BaseHTTPMiddleware):  # type: ignore[misc]
        async def dispatch(self, request: Any, call_next: Any) -> Any:  # type: ignore[override]
            ip = _client_ip(request)
            if _ip_allowed(ip, allow):
                try:
                    request.state.siqqis_core_firewall_bypass = True
                except Exception:
                    pass
            return await call_next(request)

    try:
        from human_review.web_ui.middleware.deception_banner import (  # type: ignore
            DeceptionBannerMiddleware,
        )
        from scripts.firewall.eggshell.middleware import EggshellMiddleware  # type: ignore
        from scripts.firewall.honey_trap_endpoint import build_router  # type: ignore
        from scripts.firewall.arsenal_toggle import is_enabled  # type: ignore
        from scripts.firewall.prompt_bomb_middleware import (  # type: ignore
            PromptBombFooterMiddleware,
        )
    except Exception as e:
        logger.warning("[firewall-prod] import firewall modules failed: %s", e)
        app.state.firewall_runtime_state = {"eggshell": {"mounted": False, "running": False, "data_quality": "error"}}
        return

    # Starlette/FastAPI: last add_middleware = outermost. Eggshell remains the
    # actual HTTP boundary; production bypass only marks trusted internal calls.
    app.add_middleware(EggshellMiddleware, repo_root=_REPO)
    app.add_middleware(PromptBombFooterMiddleware)
    app.add_middleware(DeceptionBannerMiddleware)
    app.add_middleware(FirewallProdBypassMiddleware)

    honey_enabled = is_enabled("honeytrap")
    if honey_enabled:
        try:
            app.include_router(build_router())
            logger.info("[firewall-prod] honey router mounted at /api/honey")
        except Exception as e:
            logger.warning("[firewall-prod] honey router mount failed: %s", e)
            honey_enabled = False

    app.state.firewall_runtime_state = {
        "eggshell": {"mounted": True, "running": True},
        "detector": {"mounted": True},
        "honeytrap": {"mounted": honey_enabled, "running": honey_enabled},
        "deception": {"mounted": True, "running": True},
        "semantic_guard": {"mounted": honey_enabled, "running": honey_enabled},
    }

    logger.info("[firewall-prod] offensive firewall middleware mounted (SIQQIS_FIREWALL_PROD=1)")


__all__ = ["apply_king_console_firewall"]
