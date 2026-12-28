"""硅炁单软件 Core 显式路由（最小面）。

只 import core 真正消费的子路由体（skyeye / vitals / chat / evolution / outbox /
firewall / observation / chat_projection），不经过 siqqis_router 整包隐式
引入 21 个服务模块，避免 dev 路由/服务进入产品 core。
"""
from __future__ import annotations

from fastapi import APIRouter

CORE_EXACT_PATHS = frozenset({
    "/api/siqqis/skyeye",
    "/api/siqqis/vitals",
    "/api/siqqis/firewall/situation",
    "/api/siqqis/evolution/pending",
    "/api/siqqis/evolution/accept/{suggestion_id}",
    "/api/siqqis/evolution/reject/{suggestion_id}",
    "/api/siqqis/chat/stream",
    "/api/siqqis/observation",
    "/api/siqqis/chat/history",
    "/api/siqqis/chat/sessions",
    "/api/siqqis/chat/sessions/{session_id}",
    "/api/siqqis/chat/sessions/{session_id}/messages",
    "/api/siqqis/chat/sessions/{session_id}/runs",
    "/api/siqqis/chat/sessions/{session_id}/todos",
    "/api/siqqis/chat/sessions/{session_id}/compact",
    "/api/siqqis/chat/sessions/{session_id}/close",
    "/api/siqqis/chat/sessions/{session_id}/stop",
    "/api/siqqis/chat/approvals/{approval_id}/decide",
    "/api/siqqis/subrepos",
    "/api/siqqis/subrepos/pulse",
    "/api/siqqis/memory",
    "/api/siqqis/memory/add",
    "/api/siqqis/memory/ingest",
    "/api/siqqis/kg/summary",
    "/api/siqqis/kg/search",
    "/api/siqqis/kg/node",
    "/api/siqqis/kg/rebuild",
    "/api/siqqis/firewall/control/status",
    "/api/siqqis/firewall/control/confirm",
    "/api/siqqis/firewall/control/apply",
    "/api/siqqis/subrepos/register",
    "/api/siqqis/subrepos/remove",
    "/api/siqqis/memory/update",
    "/api/siqqis/memory/delete",
    "/api/siqqis/knowledge/overview",
})
CORE_PREFIXES = ("/api/siqqis/outbox",)


def route_allowed(path: str) -> bool:
    if not path:
        return False
    if path in CORE_EXACT_PATHS:
        return True
    return any(path.startswith(prefix) for prefix in CORE_PREFIXES)


def build_core_router() -> APIRouter:
    from siqqis_core.api.firewall_router import router as firewall_router
    from siqqis_core.services.siqqis.chat_body import chat_router
    from siqqis_core.services.siqqis.chat_session_router import router as chat_session_router
    from siqqis_core.services.siqqis.evolution_body import evolution_router
    from siqqis_core.services.siqqis.outbox_body import outbox_router
    from siqqis_core.services.siqqis.skyeye_body import skyeye_router
    from siqqis_core.services.siqqis.vitals_body import vitals_router
    from siqqis_core.services.siqqis.chat_projection import siqqis_chat_router
    from siqqis_core.services.siqqis.observation_projection import observation_router
    from siqqis_core.services.siqqis.kg_body import router as kg_router
    from siqqis_core.services.siqqis.memory_body import router as memory_router
    from siqqis_core.services.siqqis.projects_body import router as projects_router
    from siqqis_core.services.siqqis.knowledge_overview_body import router as knowledge_overview_router

    router = APIRouter(tags=["siqqis-core"])
    for sub in (skyeye_router, vitals_router, chat_router, chat_session_router, evolution_router, outbox_router, firewall_router, projects_router, memory_router, kg_router, knowledge_overview_router):
        router.include_router(sub)
    router.include_router(observation_router, prefix="/api/siqqis")
    # chat_projection 只取 /api/siqqis/chat/history；/api/siqqis/chat/stream 由 chat_body 提供，避免重复路由
    for rt in siqqis_chat_router.routes:
        if getattr(rt, "path", "") == "/api/siqqis/chat/history":
            router.routes.append(rt)
    router.routes[:] = [rt for rt in router.routes if route_allowed(getattr(rt, "path", ""))]
    return router
