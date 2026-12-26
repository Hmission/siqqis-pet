"""
SIQQIS_CORE-IND-13: SIQQIS_CORE 管理 API

端点：
  GET  /siqqis/agents        — 智能体列表（含 override 状态）
  PUT  /siqqis/agents/{id}/config — 更新智能体配置
  GET  /siqqis/gateway/routes — 网关路由列表
  GET  /siqqis/health        — 系统健康
  GET  /siqqis/config        — 当前配置（带来源标注）

修改前置条件:
- 若补充管理面字段，需同步检查 `docs/platform/SIQQIS_SALES_QUOTE_AND_PACKAGES.md` 与运行时授权契约是否一致

修改约束:
- 包内导入优先使用相对导入；授权契约读取失败时只能降级为空摘要，不得让健康接口 500
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, HTMLResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/siqqis", tags=["SIQQIS_CORE Admin"])


# ADR-0022 · A 类能力声明
# ADR-0022 Phase B W7 · full undeclared sweep · siqqis_core/* 兜底
__siqqis_core_manifest__ = {
    "dimension": "execution",
    "capabilities": [
        {
            "id": "siqqis_core_src_siqqis_core_api_admin_router",
            "file": "siqqis_core/src/siqqis_core/api/admin_router.py",
            "type": "router",
            "tier": "auxiliary",
            "health_probe": {"method": "file_exists", "target": "siqqis_core/src/siqqis_core/api/admin_router.py"},
            "upstream": [],
            "downstream": ["/admin", "/agents", "/config", "/gateway/routes", "/license/contract"],
            "observability_surface": {"siqqis_panel": None, "api_endpoint": "/admin", "rationale_if_none": None},
            "adr_trace": ["ADR-0022"],
            "sop_ref": "docs/sop/UNDECLARED_CAPABILITIES_SOP.md",
            "notes": "ADR-0022 W7 full sweep · auto-generated source manifest for "
            "siqqis_core/src/siqqis_core/api/admin_router.py; 5 routes declared from undeclared ledger.",
            "upstream": ["auth/license_contract.py"],
        }
    ],
}


_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
_ADMIN_UI = _ROOT / "siqqis_core" / "admin_ui"


def _load_license_contract_summary() -> dict:
    try:
        from auth.license_contract import load_license_contract
    except Exception:
        return {"status": "unconfigured"}

    try:
        contract = load_license_contract()
        return contract.to_summary()
    except FileNotFoundError:
        return {"status": "unconfigured"}
    except Exception as exc:
        return {"status": "error", "detail": str(exc)}


@router.get("/health")
def siqqis_core_health():  # PERF-ASYNC-03
    """系统健康状态"""
    try:
        from ..config.loader import get_config_loader

        loader = get_config_loader()
        gw = loader.load("gateway_config")
    except Exception:
        gw = {}

    gov_score = "--"
    try:
        gov_path = _ROOT / "data" / "governance" / "cursor_health.json"
        if gov_path.exists():
            d = json.loads(gov_path.read_text(encoding="utf-8"))
            gov_score = d.get("score", "--")
    except Exception:
        pass

    agent_count = 0
    try:
        agents_cfg = _ROOT / "siqqis_core" / "src" / "siqqis_core" / "config" / "defaults" / "agents_config.yaml"
        if agents_cfg.exists():
            import yaml

            d = yaml.safe_load(agents_cfg.read_text(encoding="utf-8"))
            agent_count = len(d.get("agents", {}))
    except Exception:
        pass

    config_count = 0
    try:
        from ..gateway import get_config_manager

        cm = get_config_manager()
        config_count = len(cm.list_configs())
    except Exception:
        pass

    return {
        "status": "ok",
        "governance_score": gov_score,
        "agent_count": agent_count,
        "config_count": config_count,
        "gateway": gw,
        "license_contract": _load_license_contract_summary(),
    }


@router.get("/agents")
def list_agents():  # PERF-ASYNC-03
    """智能体列表"""
    try:
        import yaml

        defaults_path = _ROOT / "siqqis_core" / "src" / "siqqis_core" / "config" / "defaults" / "agents_config.yaml"
        override_path = _ROOT / "apps" / "onetake" / "config" / "overrides" / "agents_override.yaml"

        defaults = {}
        if defaults_path.exists():
            raw = yaml.safe_load(defaults_path.read_text(encoding="utf-8"))
            defaults = (raw or {}).get("agents", {})

        overrides = {}
        if override_path.exists():
            raw = yaml.safe_load(override_path.read_text(encoding="utf-8"))
            overrides = (raw or {}).get("agents", {}) or {}

        result = []
        all_ids = set(list(defaults.keys()) + list(overrides.keys()))
        for aid in sorted(all_ids):
            d = defaults.get(aid, {})
            o = overrides.get(aid, {})
            merged = {**d, **o}
            result.append(
                {
                    "id": aid,
                    "display_name": merged.get("display_name", aid),
                    "role": merged.get("role", ""),
                    "enabled": merged.get("enabled", True),
                    "source": "override" if aid in overrides else "default",
                }
            )
        return result
    except Exception as e:
        return [{"id": "error", "display_name": str(e), "enabled": False}]


@router.get("/config")
def get_config():  # PERF-ASYNC-03
    """当前配置（带来源标注）"""
    try:
        from ..config.loader import get_config_loader

        loader = get_config_loader()
        return loader.load_with_source("gateway_config")
    except Exception as e:
        return {"error": str(e)}


@router.get("/gateway/routes")
def get_gateway_routes():  # PERF-ASYNC-03
    """网关路由列表"""
    try:
        import yaml

        routes_path = _ROOT / "apps" / "onetake" / "config" / "gateway_routes.yaml"
        if routes_path.exists():
            data = yaml.safe_load(routes_path.read_text(encoding="utf-8"))
            return data.get("routes", [])
        return []
    except Exception as e:
        return [{"path": "error", "description": str(e)}]


@router.get("/license/contract")
def get_license_contract():  # PERF-ASYNC-03
    """当前许可证契约摘要（环境、席位、agent/workflow 上限）。"""
    return _load_license_contract_summary()


@router.get("/admin")
def admin_ui():  # PERF-ASYNC-03
    """管理界面入口"""
    html_path = _ADMIN_UI / "index.html"
    if html_path.exists():
        return HTMLResponse(html_path.read_text(encoding="utf-8"))
    return HTMLResponse("<h1>SIQQIS_CORE Admin UI not found</h1>", status_code=404)
