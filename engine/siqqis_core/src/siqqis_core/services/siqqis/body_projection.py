"""siqqis community body projection — O-layer only, no governance internals.

Open body, not control plane. Missing evidence is null + missing, never healthy.
User-facing namespace is siqqis; internal engine codename stays in code only.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

siqqis_router = APIRouter(prefix="/api/siqqis", tags=["siqqis"])

# 能力入册（W4，2026-11-25）：六条 `/api/siqqis/*` 已在 8888 线上服务却未入册，
# 顶着 check_routes_subset_of_capabilities 的 UNDECLARED_BASELINE=0。
# SSOT 在代码旁，config/capability_manifest.json 由 capability_scanner 重建，不手改。
__siqqis_core_manifest__ = {
    "dimension": "execution",
    "domain": "siqqis",
    "capabilities": [
        {
            "id": "siqqis_body_projection",
            "file": "siqqis_core/src/siqqis_core/services/siqqis/body_projection.py",
            "type": "service",
            "tier": "core",
            "health_probe": {
                "method": "function_exists",
                "file": "siqqis_core/src/siqqis_core/services/siqqis/body_projection.py",
                "target": "siqqis_router",
            },
            "upstream": [
                "siqqis_core/src/siqqis_core/services/siqqis/self_state.py",
                "siqqis_core/src/siqqis_core/services/siqqis/body_actions.py",
                "siqqis_core/src/siqqis_core/services/siqqis/growth_projection.py",
                "siqqis_core/src/siqqis_core/brand.py",
            ],
            "downstream": [
                "/api/siqqis/brand",
                "/api/siqqis/growth",
                "/api/siqqis/body",
                "/api/siqqis/action/request",
                "/api/siqqis/action/execute",
                "/api/siqqis/action/verify",
            ],
            "related_routes": [
                "/api/siqqis/brand",
                "/api/siqqis/growth",
                "/api/siqqis/body",
                "/api/siqqis/action/request",
                "/api/siqqis/action/execute",
                "/api/siqqis/action/verify",
            ],
            "observability_surface": {
                "siqqis_panel": None,
                "api_endpoint": "/api/siqqis/body",
                "rationale_if_none": None,
            },
            "adr_trace": ["ADR-0407"],
            "notes": "siqqis 对外 O 层投影：品牌/成长/身体三类只读面 + 身体动作三段（request/execute/verify）。"
                     "缺证据一律 null+missing，不投影健康态；内部引擎代号不出现在对外命名。"
                     "同包 chat_projection（/api/siqqis/chat*）已独立入册为 siqqis_chat_projection。",
        }
    ],
}


def _field(state: dict, key: str) -> dict:
    field = state.get(key) or {}
    return {"status": field.get("status", "missing"), "data": field.get("data")}


@siqqis_router.get("/brand")
def brand() -> dict:
    from siqqis_core.brand import load_brand

    data = load_brand()
    return {
        "schema": "siqqis.brand.v1",
        "product_zh": data["product_zh"],
        "product_en": data["product_en"],
        "tagline_zh": data["tagline_zh"],
        "license": "BUSL-1.1",
        "data_source": "config/siqqis_brand.json",
        "empty_reason": None,
    }


@siqqis_router.get("/growth")
def growth() -> dict:
    from siqqis_core.services.siqqis.growth_projection import build_growth_projection

    return build_growth_projection()


@siqqis_router.get("/body")
def body(session_id: str | None = Query(None)) -> dict:
    from siqqis_core.services.siqqis.self_state import build_self_state

    state = build_self_state(session_id=session_id)
    return {
        "schema": "siqqis.body.v1",
        "self": {
            "evidence_quality": state["evidence_quality"],
            "freshness": state["freshness"],
            "session_scope": state["session_scope"],
        },
        "body": _field(state, "soma"),
        "recovery": _field(state, "recovery_status"),
        "emotion": _field(state, "emotion_posture"),
        "actions": {"available": ["rest", "recover", "ask_king"]},
    }


@siqqis_router.post("/action/request")
async def action_request(request: Request) -> dict:
    from siqqis_core.services.siqqis import body_actions

    payload = await request.json()
    try:
        return body_actions.request_action(
            action_type=payload["action_type"],
            intent=payload["intent"],
            precondition=payload["precondition"],
            session_id=payload.get("session_id"),
            requires_king=bool(payload.get("requires_king", False)),
        )
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@siqqis_router.post("/action/execute")
async def action_execute(request: Request) -> dict:
    from siqqis_core.services.siqqis import body_actions

    payload = await request.json()
    try:
        return body_actions.record_execution(
            action_id=payload["action_id"],
            execution_evidence=payload["execution_evidence"],
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@siqqis_router.post("/action/verify")
async def action_verify(request: Request) -> dict:
    from siqqis_core.services.siqqis import body_actions

    payload = await request.json()
    try:
        return body_actions.verify_action(
            action_id=payload["action_id"],
            passed=bool(payload["passed"]),
            verification_evidence=payload["verification_evidence"],
            memory_writeback=payload.get("memory_writeback"),
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

# 观测雨幕唯一对外口（siqqis.observation.v1）挂进既有 router，避免新增 serve.py 挂载点。
from siqqis_core.services.siqqis.observation_projection import observation_router  # noqa: E402

siqqis_router.include_router(observation_router)
