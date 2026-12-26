"""SIQQIS_CORE API 配置中心路由（母仓版）

- 页面: GET /siqqis/api-config (独立 SSR 页, 无全局导航栏, 带返回按钮)
- CRUD: 复用 api_gateway.web.app.router (prefix=/api/gateway/config, 23 路由)
关联: ADR-0374 | docs/api/API_CONFIG_CENTER_SIQQIS_MIGRATION.md
"""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse


def _templates_dir() -> Path:
    return Path(__file__).resolve().parent.parent.parent.parent / "admin_ui" / "templates"


router = APIRouter(prefix="/siqqis", tags=["SIQQIS_CORE API 配置中心"])


# ADR-0022 · A 类能力声明
# 能力自登记（ADR-0377 W8-Q）：同上，且本文件还挂载 api_gateway CRUD 全套路由。
__siqqis_core_manifest__ = {'dimension': 'governance',
 'chain': 'siqqis_core-mother-projection',
 'capabilities': [{'id': 'gateway_router',
                   'file': 'siqqis_core/src/siqqis_core/api/gateway_router.py',
                   'type': 'router',
                   'tier': 'core',
                   'health_probe': {'method': 'file_exists', 'target': 'siqqis_core/src/siqqis_core/api/gateway_router.py'},
                   'upstream': ['api_gateway/web/app.py', 'api_gateway/gateway.py'],
                   'downstream': ['/siqqis/api-config', '/api/gateway/config', 'siqqis_core/admin_ui/templates/api_config.html'],
                   'observability_surface': {'siqqis_panel': None,
                                             'api_endpoint': '/siqqis/api-config',
                                             'rationale_if_none': 'API 配置中心页（ADR-0374）· 页面即观测面 · CRUD 数据源为 '
                                                                  'api_gateway/web/app.py 的 23 条路由'},
                   'adr_trace': ['ADR-0377', 'ADR-0374'],
                   'sop_ref': 'docs/sop/UNDECLARED_CAPABILITIES_SOP.md'}]}



@router.get("/api-config", include_in_schema=False)
async def api_config_page(request: Request):
    """API 配置中心独立页面（无全局导航栏，顶部返回天体仪）"""
    html_path = _templates_dir() / "api_config.html"
    if html_path.exists():
        return FileResponse(str(html_path), media_type="text/html; charset=utf-8")
    return JSONResponse({"ok": False, "error": "api_config.html not found"}, status_code=404)


# 复用 api_gateway web 全套 CRUD（23 路由，prefix=/api/gateway/config）
def include_gateway_crud(app_or_router):
    # 注册适配器注册表：providers 接口数据源（APIGateway() 单例 __init__ 不触发，
    # 仅 get_api_gateway()/_ensure_adapters_registered() 会填充；母仓启动链无 OneTake
    # di_container 等隐式触发点，故在此显式注册，否则供应商下拉为空）
    from api_gateway.gateway import _ensure_adapters_registered
    _ensure_adapters_registered()
    from api_gateway.web.app import router as gateway_crud_router
    app_or_router.include_router(gateway_crud_router)
