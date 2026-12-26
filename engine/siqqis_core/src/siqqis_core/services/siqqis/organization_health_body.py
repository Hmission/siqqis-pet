"""组织层健康 — organization_layer.json 只读 API。"""

from __future__ import annotations

import json

from fastapi import APIRouter

from utils.storage_roots import PROJECT_ROOT, get_king_evolution_root

organization_health_router = APIRouter(prefix="/api/siqqis", tags=["organization-health"])

BASE = PROJECT_ROOT
ORG_LAYER = get_king_evolution_root() / "organization_layer.json"  # P3 拆桥补漏: 热根统一寻址


@organization_health_router.get("/organization-health")
async def siqqis_organization_health():
    """返回 daemon 写入的组织层快照。"""
    if not ORG_LAYER.exists():
        return {
            "ok": True,
            "wired": False,
            "hint": "等待 daemon 周期写入 organization_layer.json",
        }
    try:
        data = json.loads(ORG_LAYER.read_text(encoding="utf-8"))
        return {"ok": True, "wired": True, "organization_layer": data}
    except (json.JSONDecodeError, OSError) as e:
        return {"ok": False, "error": str(e)}
