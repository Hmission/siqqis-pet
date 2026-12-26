"""
SIQQIS_CORE-MANIFEST-1: 模块健康端点标准化。
为所有模块提供统一的健康检查注册器和 GET /api/health/{module_id} 路由。
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional
from datetime import datetime
from fastapi import APIRouter

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/health", tags=["health"])

# Health check registry: module_id -> check_function
_health_checks: Dict[str, Callable] = {}


def register_health_check(module_id: str, check_fn: Callable) -> None:
    """Register a health check function for a module."""
    _health_checks[module_id] = check_fn
    logger.info("Health check registered for module: %s", module_id)


def _default_health_check(module_id: str) -> Dict[str, Any]:
    """Default health check - just returns OK."""
    return {"status": "ok", "module": module_id, "checks": [{"name": "default", "status": "ok"}]}


@router.get("/{module_id}")
async def get_module_health(module_id: str):
    """Get health status for a specific module."""
    check_fn = _health_checks.get(module_id)
    if not check_fn:
        return {"status": "unknown", "module": module_id, "error": "No health check registered"}
    try:
        result = check_fn()
        result["timestamp"] = datetime.now().isoformat()
        return result
    except Exception as e:
        return {"status": "error", "module": module_id, "error": str(e), "timestamp": datetime.now().isoformat()}


@router.get("/")
async def get_all_health():
    """Get health status for all registered modules."""
    results = {}
    for module_id in _health_checks:
        try:
            result = _health_checks[module_id]()
            result["timestamp"] = datetime.now().isoformat()
            results[module_id] = result
        except Exception as e:
            results[module_id] = {"status": "error", "error": str(e)}
    return {"modules": results, "total": len(results), "timestamp": datetime.now().isoformat()}
