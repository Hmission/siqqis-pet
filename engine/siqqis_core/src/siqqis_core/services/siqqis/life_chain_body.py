"""SIQQIS_CORE life-chain API: SelfState projection, body actions, rhythm, relationship, controlled lineage.

Read-only SelfState projection plus explicit life-action contracts. This is not
the dashboard /action channel; it is the silicon-life action loop.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

life_chain_router = APIRouter(prefix="/api/siqqis", tags=["life-chain"])

# 能力自登记（ADR-0407）：8 条在线生命链路由此前零登记。能力清单唯一真源在代码旁。
__siqqis_core_manifest__ = {
    "dimension": "execution",
    "domain": "siqqis",
    "capabilities": [
        {
            "id": "siqqis_life_chain",
            "file": "siqqis_core/src/siqqis_core/services/siqqis/life_chain_body.py",
            "type": "service",
            "tier": "core",
            "health_probe": {
                "method": "file_exists",
                "target": "siqqis_core/src/siqqis_core/services/siqqis/life_chain_body.py",
            },
            "upstream": [
                "siqqis_core/services/siqqis/self_state.py",
                "siqqis_core/services/siqqis/body_actions.py",
                "data/life/**",
            ],
            "downstream": [
                "/api/siqqis/self-state",
                "/api/siqqis/body-action/request",
                "/api/siqqis/body-action/execute",
                "/api/siqqis/body-action/verify",
                "/api/siqqis/life-rhythm/tick",
                "/api/siqqis/relationship",
                "/api/siqqis/relationships",
                "/api/siqqis/lineage/propose",
            ],
            "related_routes": [
                "/api/siqqis/self-state",
                "/api/siqqis/body-action/request",
                "/api/siqqis/body-action/execute",
                "/api/siqqis/body-action/verify",
                "/api/siqqis/life-rhythm/tick",
                "/api/siqqis/relationship",
                "/api/siqqis/relationships",
                "/api/siqqis/lineage/propose",
            ],
            "observability_surface": {
                "siqqis_panel": None,
                "api_endpoint": "/api/siqqis/self-state",
                "rationale_if_none": None,
            },
            "adr_trace": ["ADR-0407"],
            "notes": "硅基生命动作环：自态投影（只读）+ 身体动作三段（request/execute/verify）+ "
                     "节律/关系/谱系提案；不是仪表盘 /action 通道。",
        }
    ],
}


@life_chain_router.get("/self-state")
def self_state(session_id: str | None = Query(None)):
    from siqqis_core.services.siqqis.self_state import build_self_state

    return build_self_state(session_id=session_id)


@life_chain_router.post("/body-action/request")
async def body_action_request(request: Request):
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


@life_chain_router.post("/body-action/execute")
async def body_action_execute(request: Request):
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


@life_chain_router.post("/body-action/verify")
async def body_action_verify(request: Request):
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


@life_chain_router.post("/life-rhythm/tick")
async def life_rhythm_tick(request: Request):
    from siqqis_core.services.siqqis.life_rhythm import tick
    from siqqis_core.services.siqqis.self_state import build_self_state

    payload = await request.json()
    if "budget_remaining" not in payload or "gate_posture" not in payload:
        raise HTTPException(status_code=400, detail="budget_remaining and gate_posture are required")
    state = build_self_state(session_id=payload.get("session_id"))
    return tick(state, budget_remaining=payload["budget_remaining"], gate_posture=payload["gate_posture"])


@life_chain_router.post("/relationship")
async def relationship_record(request: Request):
    from siqqis_core.services.siqqis import relationship_ledger

    payload = await request.json()
    try:
        return relationship_ledger.record_relationship(
            peer_id=payload["peer_id"],
            kind=payload["kind"],
            trust_boundary=payload["trust_boundary"],
            commitment=payload.get("commitment"),
            session_id=payload.get("session_id"),
        )
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@life_chain_router.get("/relationships")
def relationship_list():
    from siqqis_core.services.siqqis import relationship_ledger

    return {"relationships": relationship_ledger.list_relationships()}


@life_chain_router.post("/lineage/propose")
async def lineage_propose(request: Request):
    from siqqis_core.services.siqqis import controlled_lineage

    payload = await request.json()
    try:
        return controlled_lineage.propose_lineage(
            parent_id=payload["parent_id"],
            child_id=payload["child_id"],
            capability=payload["capability"],
            authorization=payload["authorization"],
            isolation_ref=payload["isolation_ref"],
            verification_passed=bool(payload["verification_passed"]),
            rollback_plan=payload["rollback_plan"],
        )
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc