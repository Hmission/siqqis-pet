"""硅炁模型层健康：小脑/副脑聚合 + unified 尾部统计。"""

from __future__ import annotations

import json

from fastapi import APIRouter

from utils.storage_roots import PROJECT_ROOT

model_health_router = APIRouter(prefix="/api/siqqis", tags=["model-health"])

BASE = PROJECT_ROOT
CEREBELLUM_HEALTH = BASE / "data" / "governance" / "cerebellum_health.json"


@model_health_router.get("/model-health")
async def siqqis_model_health():
    """返回 MoE 各层最近成功率（由 model_router 节流写入）。"""
    out: dict = {"ok": True, "cerebellum_health": {}, "source_file": str(CEREBELLUM_HEALTH)}
    if CEREBELLUM_HEALTH.exists():
        try:
            out["cerebellum_health"] = json.loads(CEREBELLUM_HEALTH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            out["cerebellum_health"] = {}
    else:
        out["hint"] = "尚无用量聚合；触发若干次经 model_router 的 LLM 调用后生成"
    return out
