"""单发行包 core 的防壁真实挂载。

挂载到当前 core 进程内的能力（是否生效由 arsenal 槽位 + 全局总闸每请求热判定）：
  - eggshell：ASGI 边界盾（六式，默认影子；`SIQQIS_EGGSHELL=off` 总闸）
  - detector：由 core_scheduler 巡检步骤运行
  - honeytrap：`/api/honey/*` 路由始终挂载；关闭时返回 404，开启时诱捕并记审计
  - semantic_guard：诱饵响应提示词弹头中间件（仅作用于 `/api/honey/*` 且需 honeytrap 开）
  - deception：伪装响应头 + 假漏洞诱饵页中间件（命中写 `banner_served` 审计）
  - control_plane / observability：firewall_router 本体
其余攻性武器（immune_learner）本波不挂载 → 运行确认保持 0，不假报。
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


def _ok_state(**extra: Any) -> dict[str, Any]:
    return {"mounted": True, "running": True, "data_quality": "ok", **extra}


def _fail_state(exc: Exception) -> dict[str, Any]:
    return {"mounted": False, "running": False, "data_quality": "error", "reason": f"{type(exc).__name__}: {exc}"}


def mount_core_firewall(app: Any, root: Path | None = None) -> dict[str, Any]:
    """挂载单发行包 core 可真实运行的防壁组件；返回 runtime_state 供 situation 五态取证。"""
    base = Path(root) if root is not None else ROOT
    if str(base) not in sys.path:
        sys.path.insert(0, str(base))
    app.state.firewall_root = str(base)

    # 1) 瓮城路由：始终挂载（路由契约稳定）；关闭时由端点返回 404。
    honey_state: dict[str, Any]
    try:
        from scripts.firewall.honey_trap_endpoint import build_router

        app.include_router(build_router())
        honey_state = _ok_state()
    except Exception as exc:  # noqa: BLE001
        logger.warning("[firewall-mount] honeytrap mount skipped: %s", exc)
        honey_state = _fail_state(exc)

    # 2) 语义守卫（提示词弹头）：仅对 /api/honey/ 响应加标头，需 semantic_guard ∧ honeytrap 均开。
    semantic_state: dict[str, Any]
    try:
        from scripts.firewall.prompt_bomb_middleware import PromptBombFooterMiddleware

        app.add_middleware(PromptBombFooterMiddleware)
        semantic_state = _ok_state()
    except Exception as exc:  # noqa: BLE001
        logger.warning("[firewall-mount] semantic_guard mount skipped: %s", exc)
        semantic_state = _fail_state(exc)

    # 3) 伪装层：假漏洞诱饵页 + 动态伪装头；不依赖外部宿主包。
    deception_state: dict[str, Any]
    try:
        from siqqis_core.firewall.deception import CoreDeceptionMiddleware

        app.add_middleware(CoreDeceptionMiddleware, root=str(base))
        deception_state = _ok_state()
    except Exception as exc:  # noqa: BLE001
        logger.warning("[firewall-mount] deception mount skipped: %s", exc)
        deception_state = _fail_state(exc)

    # 4) 边界盾 Eggshell：最后 add_middleware = 最外层，覆盖所有出口（含诱饵与 404）。
    eggshell_state: dict[str, Any]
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
        eggshell_state = _ok_state()
    except Exception as exc:  # noqa: BLE001
        logger.warning("[firewall-mount] eggshell mount skipped: %s", exc)
        eggshell_state = _fail_state(exc)

    return {
        "detector": {"mounted": True, "running": True},
        "control_plane": _ok_state(),
        "observability": _ok_state(),
        "eggshell": eggshell_state,
        "honeytrap": honey_state,
        "semantic_guard": semantic_state,
        "deception": deception_state,
    }


__all__ = ["mount_core_firewall", "ROOT"]
