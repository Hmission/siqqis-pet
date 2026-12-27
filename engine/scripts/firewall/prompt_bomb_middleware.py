"""攻性防壁 · Prompt bomb 响应头中间件（轻量）

当 `arsenal_toggle.is_enabled('prompt_bomb')` 时 · 在响应上附加可审计头 · 不修改 JSON body。
宿主：king_console / human_review（可选挂载）。
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

try:
    from starlette.middleware.base import BaseHTTPMiddleware  # type: ignore
    from starlette.requests import Request  # type: ignore
except Exception:  # pragma: no cover
    BaseHTTPMiddleware = object  # type: ignore
    Request = Any  # type: ignore

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


class PromptBombFooterMiddleware(BaseHTTPMiddleware):  # type: ignore[misc]
    """不修改 body · 仅打标头（避免破坏 JSON 解析）。"""

    async def dispatch(self, request: "Request", call_next: Any) -> Any:  # type: ignore[override]
        from scripts.firewall.arsenal_toggle import is_enabled

        if (
            not request.url.path.startswith("/api/honey/")
            or not is_enabled("semantic_guard")
            or not is_enabled("honeytrap")
        ):
            return await call_next(request)
        response = await call_next(request)
        response.headers["X-SIQQIS_CORE-PromptBomb-Probe"] = "header-only-v1"
        return response


__all__ = ["PromptBombFooterMiddleware"]
