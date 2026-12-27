"""单发行包 core 的防壁真实挂载：Eggshell 边界盾（六式，默认影子；受 arsenal eggshell 槽位与 kill switch 控制）。

只挂载在当前进程真实可用的能力：
  - eggshell 中间件（ASGI）：由 eggshell.yaml + arsenal eggshell.enabled + SIQQIS_EGGSHELL 共同控制
  - detector 由 core_scheduler 巡检步骤运行（见 core_scheduler.py）
  - control_plane / observability 即 firewall_router 本体
其余攻性武器（honeytrap / deception / semantic_guard / immune_learner）本波不挂载 → 运行确认保持 0，不假报。
"""
from __future__ import annotations

import logging
import os
import secrets
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[4]
CSRF_SECRET_REL = ("data", "runtime", "eggshell_csrf_secret")


def _ensure_eggshell_env(root: Path) -> None:
    """CSRFGuard 要求显式 EGGSHELL_CSRF_SECRET；单用户本机产品按需生成 0600 本机密钥。"""
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    if os.environ.get("EGGSHELL_CSRF_SECRET", "").strip():
        return
    path = Path(root).joinpath(*CSRF_SECRET_REL)
    try:
        if path.is_file():
            token = path.read_text(encoding="utf-8").strip()
            if token:
                os.environ["EGGSHELL_CSRF_SECRET"] = token
                return
        token = secrets.token_urlsafe(32)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(path), os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(token + "\n")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        os.environ["EGGSHELL_CSRF_SECRET"] = token
    except OSError as exc:
        logger.warning("[firewall-mount] cannot provision eggshell csrf secret: %s", exc)


def mount_core_firewall(app: Any, root: Path | None = None) -> dict[str, Any]:
    """挂载单发行包 core 可真实运行的边界盾；返回 runtime_state 供 situation 五态取证。"""
    base = Path(root) if root is not None else ROOT
    if str(base) not in sys.path:
        sys.path.insert(0, str(base))
    app.state.firewall_root = str(base)
    mounted_eggshell = False
    eggshell_error: str | None = None
    try:
        _ensure_eggshell_env(base)
        from scripts.firewall.eggshell.middleware import EggshellMiddleware

        class CoreEggshellMiddleware(EggshellMiddleware):
            def __init__(self, app: Any, **kwargs: Any) -> None:
                # Starlette 在首次请求/启动时才实例化 middleware；此时 env 可能已被测试/宿主清理
                _ensure_eggshell_env(Path(kwargs.get("repo_root") or base))
                super().__init__(app, **kwargs)

            async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
                if scope.get("type") == "http":
                    try:
                        from scripts.firewall import arsenal_toggle

                        if not arsenal_toggle.is_enabled("eggshell"):
                            await self.app(scope, receive, send)
                            return
                    except Exception:  # noqa: BLE001 - 配置不可读时不阻断产品主链
                        await self.app(scope, receive, send)
                        return
                await super().__call__(scope, receive, send)

        app.add_middleware(CoreEggshellMiddleware, repo_root=str(base))
        mounted_eggshell = True
    except Exception as exc:  # noqa: BLE001
        eggshell_error = f"{type(exc).__name__}: {exc}"
        logger.warning("[firewall-mount] eggshell mount skipped: %s", eggshell_error)

    runtime_state: dict[str, Any] = {
        "detector": {"mounted": True, "running": True},
        "control_plane": {"mounted": True, "running": True, "data_quality": "ok"},
        "observability": {"mounted": True, "running": True, "data_quality": "ok"},
        "eggshell": (
            {"mounted": True, "running": True, "data_quality": "ok"}
            if mounted_eggshell
            else {"mounted": False, "running": False, "data_quality": "error", "reason": eggshell_error}
        ),
    }
    return runtime_state


__all__ = ["mount_core_firewall", "ROOT"]
