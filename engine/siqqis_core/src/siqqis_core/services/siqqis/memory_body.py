"""跨项目记忆（产品 core 路由）：用户记忆 / 项目记忆的检索、新增、导入。

- 存储：engine/database/bridges/memory_bridge.py（独立 SQLite：engine/data/agent_memory/memories.db）
- 路由：GET /api/siqqis/memory（检索/列表）、POST /api/siqqis/memory/add（新增）、
        POST /api/siqqis/memory/ingest（从 markdown 目录导入；user 缺省读宿主记忆目录）
- 诚实失败：非法 scope / 缺 content / 缺 project_id / 根目录不存在 → 4xx + 明确 error，不造 0。
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

ENGINE = Path(__file__).resolve().parents[5]
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))
from database.bridges import memory_bridge  # noqa: E402
from database.bridges.memory_bridge import SCHEMA  # noqa: E402

router = APIRouter(tags=["siqqis-core"])


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


@router.get("/api/siqqis/memory")
def siqqis_memory_list(
    scope: Optional[str] = None,
    project_id: Optional[str] = None,
    q: str = "",
    kind: Optional[str] = None,
    limit: int = 50,
):
    try:
        items = memory_bridge.search_memories(q, scope=scope, project_id=project_id, kind=kind, limit=limit)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"ok": False, "schema": SCHEMA, "error": str(exc)})
    st = memory_bridge.stats()
    return {
        "ok": True,
        "schema": SCHEMA,
        "generated_at": _now_iso(),
        "query": {"q": q, "scope": scope, "project_id": project_id, "kind": kind, "limit": limit},
        "items": items,
        "count": len(items),
        "stats": st,
    }


@router.post("/api/siqqis/memory/add")
async def siqqis_memory_add(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    body = body if isinstance(body, dict) else {}
    scope = str(body.get("scope") or "user").strip().lower()
    content = str(body.get("content") or "").strip()
    if scope not in memory_bridge.SCOPES:
        return JSONResponse(status_code=400, content={"ok": False, "schema": SCHEMA, "error": f"invalid_scope:{scope}"})
    if not content:
        return JSONResponse(status_code=400, content={"ok": False, "schema": SCHEMA, "error": "content_required"})
    project_id = str(body.get("project_id") or "").strip()
    if scope == "project" and not project_id:
        return JSONResponse(status_code=400, content={"ok": False, "schema": SCHEMA, "error": "project_id_required"})
    try:
        entry = memory_bridge.add_memory(
            scope=scope,
            content=content,
            title=str(body.get("title") or ""),
            project_id=project_id,
            kind=str(body.get("kind") or "note"),
            description=str(body.get("description") or ""),
            tags=body.get("tags"),
            source="api",
        )
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"ok": False, "schema": SCHEMA, "error": str(exc)})
    return {"ok": True, "schema": SCHEMA, "generated_at": _now_iso(), "entry": entry}


@router.post("/api/siqqis/memory/update")
async def siqqis_memory_update(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    body = body if isinstance(body, dict) else {}
    memory_id = str(body.get("id") or "").strip()
    if not memory_id:
        return JSONResponse(status_code=400, content={"ok": False, "schema": SCHEMA, "error": "id_required"})
    fields = {}
    for key in ("title", "content", "kind", "description", "tags", "project_id", "scope"):
        if key in body and body[key] is not None:
            fields[key] = body[key]
    if "scope" in fields:
        sc = str(fields["scope"]).strip().lower()
        if sc not in memory_bridge.SCOPES:
            return JSONResponse(status_code=400, content={"ok": False, "schema": SCHEMA, "error": f"invalid_scope:{sc}"})
        fields["scope"] = sc
    if "content" in fields and not str(fields["content"]).strip():
        return JSONResponse(status_code=400, content={"ok": False, "schema": SCHEMA, "error": "content_required"})
    try:
        entry = memory_bridge.update_memory(memory_id, **fields)
    except ValueError as exc:
        return JSONResponse(status_code=400, content={"ok": False, "schema": SCHEMA, "error": str(exc)})
    if entry is None:
        return JSONResponse(status_code=404, content={"ok": False, "schema": SCHEMA, "error": "memory_not_found"})
    return {"ok": True, "schema": SCHEMA, "generated_at": _now_iso(), "entry": entry}


@router.post("/api/siqqis/memory/delete")
async def siqqis_memory_delete(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    body = body if isinstance(body, dict) else {}
    memory_id = str(body.get("id") or "").strip()
    if not memory_id:
        return JSONResponse(status_code=400, content={"ok": False, "schema": SCHEMA, "error": "id_required"})
    hard = body.get("hard") is True
    ok = memory_bridge.delete_memory(memory_id, hard=hard)
    if not ok:
        return JSONResponse(status_code=404, content={"ok": False, "schema": SCHEMA, "error": "memory_not_found"})
    return {"ok": True, "schema": SCHEMA, "generated_at": _now_iso(), "id": memory_id, "hard": hard, "stats": memory_bridge.stats()}


@router.post("/api/siqqis/memory/ingest")
async def siqqis_memory_ingest(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    body = body if isinstance(body, dict) else {}
    scope = str(body.get("scope") or "user").strip().lower()
    if scope not in memory_bridge.SCOPES:
        return JSONResponse(status_code=400, content={"ok": False, "schema": SCHEMA, "error": f"invalid_scope:{scope}"})
    root = body.get("root")
    project_id = str(body.get("project_id") or "").strip()
    out = memory_bridge.ingest_markdown(scope=scope, root=str(root) if root else None, project_id=project_id)
    out["schema"] = SCHEMA
    out["generated_at"] = _now_iso()
    return JSONResponse(status_code=200 if out.get("ok") else 400, content=out)
