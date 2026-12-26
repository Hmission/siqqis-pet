"""
SIQQIS_CORE siqqis route registry.

This file centralizes `/api/siqqis/*` registration inside `siqqis_core/api`.
SIQQIS_CORE-only 发行包：`api/**` 不存在时回退到 `snapshot_core` / `dashboard_snapshot`。
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote as _url_quote

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

# 硅炁天体仪全页投影（恢复自 fda657a · ADR: SIQQIS_FULLPAGE_PROJECTION_SOP）
_BUNDLE_ROOT = Path(__file__).resolve().parents[4]
_SIQQIS_ROOT = Path(__file__).resolve().parents[3]
_TEMPLATE_DIR = _BUNDLE_ROOT / "human_review" / "web_ui" / "templates"
_STATIC_DIR = _SIQQIS_ROOT / "admin_ui"
_templates = Jinja2Templates(directory=str(_TEMPLATE_DIR))


# 模板里 {{ static_url('js/...') }} 生成带 mtime 版本戳的 /static/ 链接
# （mtime 兜底 OSError → 0，避免静态资源缺失时整页 500）
def _static_url(asset_path: str) -> str:
    norm = str(asset_path or "").replace("\\", "/").strip("/")
    if not norm:
        return "/static/"
    parts = [p for p in norm.split("/") if p]
    full = _STATIC_DIR.joinpath(*parts)
    try:
        mtime = int(full.stat().st_mtime)
    except OSError:
        mtime = 0
    encoded = "/".join(_url_quote(p, safe="") for p in parts)
    return f"/static/{encoded}?v={mtime}"


_templates.env.globals["static_url"] = _static_url

_sub_routers_loaded: list = []

# 包根：源仓=`siqqis_core`，发行产物=`kernel`（build_engine 的 D3 重写只改 `from/import` 行与
# 路径型字符串，**不会**改字符串里的点号模块 ID——那是逻辑 ID，乱替会静默断链）。
# 所以字符串形式的模块名必须自己推导包根，否则发行包里整族路由静默未挂载：
# 2026-12-12 实测，12 个 *_body 子路由全部 `No module named 'siqqis_core.services'`，
# siqqis 面从 88 条掉到 39 条，其余落 catch-all → 8888 关闭时 502。
_PACKAGE_ROOT = (__package__ or __name__).split(".")[0]


def _package_module(name: str) -> str:
    """把点号 ID 的包前缀换成当前包根（源仓 siqqis_core / 发行 kernel 同一份代码）。

    刻意不写任何包名字面量：build_engine 的 D3 重写会把裸 `"siqqis_core"` 字面量也换成
    `"kernel"`（它按“目录已改名必须同步”处理），若这里用 `head in {"siqqis_core","kernel"}`
    判断，发行产物里就变成 `{"kernel","kernel"}`，而调用点传进来的首段仍是旧名 → 整族静默失效。
    改为“首段不是当前包根就收接”：与包名解耦，源仓/发行仓同一行为。
    """
    head, _, rest = name.partition(".")
    if not rest or head == _PACKAGE_ROOT:
        return name
    return f"{_PACKAGE_ROOT}.{rest}"


def _append_subrouter(label: str, api_mod: str, api_attr: str, siqqis_core_mod: str, siqqis_core_attr: str) -> None:
    """Load from api.* when the mother repo is present; else SIQQIS_CORE-only *_body stubs."""
    try:
        mod = __import__(api_mod, fromlist=[api_attr])
        r = getattr(mod, api_attr)
        _sub_routers_loaded.append((label, r))
    except ImportError as e_api:
        resolved = _package_module(siqqis_core_mod)
        try:
            mod = __import__(resolved, fromlist=[siqqis_core_attr])
            r = getattr(mod, siqqis_core_attr)
            _sub_routers_loaded.append((label, r))
        except ImportError as e_siqqis_core:
            print(f"[siqqis_router] {label} 未加载: api={e_api}; {resolved}={e_siqqis_core}")


_append_subrouter(
    "blocks",
    "api.settings_siqqis_blocks",
    "blocks_router",
    "siqqis_core.services.siqqis.blocks_body",
    "blocks_router",
)
_append_subrouter(
    "chat",
    "api.settings_siqqis_chat",
    "chat_router",
    "siqqis_core.services.siqqis.chat_body",
    "chat_router",
)
_append_subrouter(
    "nodes",
    "api.settings_siqqis_nodes",
    "nodes_router",
    "siqqis_core.services.siqqis.nodes_body",
    "nodes_router",
)
_append_subrouter(
    "vitals",
    "api.settings_siqqis_vitals",
    "vitals_router",
    "siqqis_core.services.siqqis.vitals_body",
    "vitals_router",
)
_append_subrouter(
    "mind",
    "api.settings_siqqis_mind",
    "mind_router",
    "siqqis_core.services.siqqis.mind_body",
    "mind_router",
)
_append_subrouter(
    "skyeye",
    "api.settings_siqqis_skyeye",
    "skyeye_router",
    "siqqis_core.services.siqqis.skyeye_body",
    "skyeye_router",
)
_append_subrouter(
    "north_star",
    "api.settings_siqqis_north_star",
    "north_star_router",
    "siqqis_core.services.siqqis.north_star_body",
    "north_star_router",
)
_append_subrouter(
    "life_chain",
    "api.settings_siqqis_life_chain",
    "life_chain_router",
    "siqqis_core.services.siqqis.life_chain_body",
    "life_chain_router",
)
_append_subrouter(
    "evolution",
    "api.settings_siqqis_evolution",
    "evolution_router",
    "siqqis_core.services.siqqis.evolution_body",
    "evolution_router",
)
_append_subrouter(
    "model_health",
    "api.settings_siqqis_model_health",
    "model_health_router",
    "siqqis_core.services.siqqis.model_health_body",
    "model_health_router",
)
_append_subrouter(
    "organization_health",
    "api.settings_siqqis_organization_health",
    "organization_health_router",
    "siqqis_core.services.siqqis.organization_health_body",
    "organization_health_router",
)
_append_subrouter(
    "outbox",
    "api.king_outbox_router",
    "router",
    "siqqis_core.services.siqqis.outbox_body",
    "outbox_router",
)


def _siqqis_core_only_fallback(capability: str, endpoint: str, reason: str):
    from fastapi.responses import JSONResponse

    return JSONResponse(
        status_code=501,
        content={
            "status": "not_implemented_in_siqqis_core_only",
            "capability": capability,
            "endpoint": endpoint,
            "reason": reason,
            "hint": "SIQQIS_CORE-only 极端兜底：检查 siqqis_core.services.siqqis.snapshot_core / dashboard_snapshot",
            "upstream_ssot": "siqqis_core/src/siqqis_core/services/siqqis/",
            "adr": "ADR-0016",
        },
    )


# PERF-ASYNC-03: sync 化 — 内核函数 (api.settings_siqqis_core / dashboard_snapshot) 已全量转 def，
# _run_core / _run_dash 不再需要 async/await 包装。直接调用 def 函数返回结果。
def _run_core(fn_name: str, capability: str, endpoint: str, fallback_sync):
    """优先 api.settings_siqqis_core，否则同步 fallback（snapshot_core）。"""
    try:
        mod = __import__("api.settings_siqqis_core", fromlist=[fn_name])
        return getattr(mod, fn_name)()
    except ImportError as _e:
        try:
            return fallback_sync()
        except Exception as _e2:
            return _siqqis_core_only_fallback(capability, endpoint, f"{_e};{_e2}")


def _run_dash(fn_name: str, capability: str, endpoint: str, *args, **kwargs):
    """优先 api.settings_siqqis_dashboard，否则 dashboard_snapshot。"""
    try:
        mod = __import__("api.settings_siqqis_dashboard", fromlist=[fn_name])
        return getattr(mod, fn_name)(*args, **kwargs)
    except ImportError as _e:
        try:
            from siqqis_core.services.siqqis import dashboard_snapshot as ds

            return getattr(ds, fn_name)(*args, **kwargs)
        except Exception as _e2:
            return _siqqis_core_only_fallback(capability, endpoint, f"{_e};{_e2}")


__siqqis_core_manifest__ = {
    "dimension": "governance",
    "capabilities": [
        {
            "id": "siqqis_api_router_registry",
            "type": "module",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "siqqis_core/src/siqqis_core/api/siqqis_router.py"},
            "upstream": ["api/settings_siqqis_core.py", "api/settings_router.py"],
            "downstream": ["api_gateway"],                "related_routes": [
                "/api/siqqis/action",
                "/api/siqqis/agents-live",
                "/api/siqqis/big-dipper",
                "/api/siqqis/biz-projection-bus",
                "/api/siqqis/code-facts",
                "/api/siqqis/efficiency",
                "/api/siqqis/engine-health/793",
                "/api/siqqis/evolution-timeline",
                "/api/siqqis/execution-stability",
                "/api/siqqis/genome",
                "/api/siqqis/graph-summary",
                "/api/siqqis/group-life-observability",
                "/api/siqqis/intelligence-core-patrol",
                "/api/siqqis/kernel-events",
                "/api/siqqis/kernel-events/push",
                "/api/siqqis/kg-lens-projection",
                "/api/siqqis/maturity",
                "/api/siqqis/model-call-monitor",
                "/api/siqqis/model-live",
                "/api/siqqis/north-star",
                "/api/siqqis/plan-digest-summary",
                "/api/siqqis/session-memory",
                "/api/siqqis/situation",
                "/api/siqqis/skill-tree",
                "/api/siqqis/sovereignty",
                "/api/siqqis/sphere-params",
                "/api/siqqis/task-graph",
                "/api/siqqis/telemetry",
                "/api/siqqis/thinking_framework/status",
                "/api/siqqis/vitals-trend",
                "/api/siqqis/blocks",
                "/api/siqqis/blocks/stats",
                "/api/siqqis/blocks/{trace_id}",
                "/api/siqqis/chat",
                "/api/siqqis/chat/stream",
                "/api/siqqis/cip/status",
                "/api/siqqis/cip/trace/{trace_id}",
                "/api/siqqis/cip/verify",
                "/api/siqqis/evolution/accept/{suggestion_id}",
                "/api/siqqis/evolution/history",
                "/api/siqqis/evolution/loop-status",
                "/api/siqqis/evolution/pending",
                "/api/siqqis/evolution/reject/{suggestion_id}",
                "/api/siqqis/evolution/speed",
                "/api/siqqis/evolution/stats",
                "/api/siqqis/mind-full",
                "/api/siqqis/mind-health",
                "/api/siqqis/mind-vitals",
                "/api/siqqis/model-health",
                "/api/siqqis/node/{node_id}",
                "/api/siqqis/node/{node_id}/action",
                "/api/siqqis/organization-health",
                "/api/siqqis/skyeye",
                "/api/siqqis/skyeye/blast",
                "/api/siqqis/skyeye/bridges",
                "/api/siqqis/skyeye/chains",
                "/api/siqqis/skyeye/declaration-drift",
                "/api/siqqis/skyeye/diagnostics",
                "/api/siqqis/vitals",
            ],

        },
    ],
}

router = APIRouter(tags=["SIQQIS_CORE Siqqis"])

from siqqis_core.api.firewall_router import router as _firewall_router

router.include_router(_firewall_router)

for _name, _sub_router in _sub_routers_loaded:
    router.include_router(_sub_router)


# 十七期 W4：三子域名直达 —— Host → 默认视图（命名单一真源：改名只动这张表 + hosts 三条）
_HOST_VIEW = {
    "siqqis.onetake.world": "",           # 主天体仪（默认态，无需切换）
    "celestial.onetake.world": "celestial",  # 天观
    "embodied.onetake.world": "embodied",    # 具身
}
_VIEW_WHITELIST = ("celestial", "embodied", "galaxy")


def _resolve_default_view(request: Request) -> str:
    """Host 白名单 → 默认视图；`?view=` 白名单覆盖（galaxy=显式回主面）。未知一律空串=不切。"""
    host = (request.headers.get("host") or "").split(":")[0].strip().lower()
    view = _HOST_VIEW.get(host, "")
    qv = (request.query_params.get("view") or "").strip().lower()
    if qv in _VIEW_WHITELIST:
        view = "" if qv == "galaxy" else qv
    return view


@router.get("/siqqis", include_in_schema=False)
def siqqis_settings_page(request: Request):  # PERF-ASYNC-03
    """硅炁天体仪全页（2026-09-05 路径统一：/settings/siqqis → /siqqis_core）：优先渲染完整模板，降级到极简烟测面板。

    恢复自 fda657a（bundle-local projection of the full Siqqis page）。
    模板缺失时回退 admin_ui/siqqis_panel.html，再回退 index.html。
    十七期 W4：三子域名直达 —— Host → 默认视图（_HOST_VIEW），?view= 白名单覆盖。
    """
    template_path = _TEMPLATE_DIR / "settings_siqqis.html"
    if template_path.exists():
        default_view = _resolve_default_view(request)
        return _templates.TemplateResponse(
            "settings_siqqis.html",
            {"request": request, "active_page": "siqqis", "default_view": default_view},
        )

    html_path = _STATIC_DIR / "siqqis_panel.html"
    if html_path.exists():
        return HTMLResponse(html_path.read_text(encoding="utf-8"))
    index_path = _STATIC_DIR / "index.html"
    if index_path.exists():
        return HTMLResponse(index_path.read_text(encoding="utf-8"))
    return HTMLResponse("<h1>Siqqis SIQQIS_CORE panel not found</h1>", status_code=404)


# ── ADR-0377 W4 · 肢体矩阵（与上方具身面物理分开：两份载荷、不共用聚合）──
@router.get("/api/siqqis/subrepos")
def siqqis_subrepos():  # PERF-ASYNC-03
    """肢体矩阵载荷：只读连仓注册表 + daemon 已落的 repo_pulse 产物，不在此现采。

    铁律2（ADR-0377 §4）：肢体健康永不进入 nine_chain_scores / governance_score / 技能树分；
    本端点也不反过来读具身构建器 —— 两边没有共享路径，就没有“被别人的仓拖累”的假信号。
    """
    from siqqis_core.services.siqqis.subrepo_view import build_subrepos_view

    return _run_core("siqqis_subrepos", "subrepos_matrix", "/api/siqqis/subrepos", build_subrepos_view)


@router.post("/api/siqqis/subrepos/{repo_id}/pulse")
def siqqis_subrepo_pulse(repo_id: str):
    """按需即时现采（ADR-0377 §11 决议1）：只登记过的仓身份可采，面只三张 —— git 三态 / 声明端口 / 声明的 export 文件。

    不落任何产物：人工点一下不算一轮巡逻，否则一个动作就能凭空造出 abnormal_streak 与心跳升级。
    返码区分语义：404 未登记 / 403 拒采（具身与 ignore 名单）/ 409 已有探针在跑 / 503 注册表不可用；
    而 unreachable / silent_delete 是**观测结果**不是请求失败，仍返 200 带体。
    """
    from fastapi.responses import JSONResponse

    from siqqis_core.services.siqqis.subrepo_view import probe_repo_now

    data = probe_repo_now(repo_id)
    code = {
        "repo_not_registered": 404,
        "probe_refused": 403,
        "busy": 409,
        "registry_unavailable": 503,
        "probe_failed": 502,
    }.get(str(data.get("status") or ""), 200)
    return JSONResponse(status_code=code, content=data)


@router.get("/siqqis/subrepos", include_in_schema=False)
def siqqis_subrepos_page():
    """肢体矩阵整页。**不**像 /siqqis 那样回退到 index.html：在肢体的地址上显示具身的页面，
    正是“看不出不同”的同形病 —— 找不到就明写找不到。
    """
    html_path = _STATIC_DIR / "subrepos_matrix.html"
    if html_path.exists():
        return HTMLResponse(html_path.read_text(encoding="utf-8"))
    return HTMLResponse(
        "<h1>肢体矩阵页面缺失</h1><p>未找到 siqqis_core/admin_ui/subrepos_matrix.html。"
        "不回退到具身面板：两个面各自成立，拿不到就指名拿不到。</p>",
        status_code=404,
    )


# ── 母仓本地防壁真态（2026-09-16 收编 · 告别写死 stub）──────────────────────
# 与业务仓 api.siqqis_firewall_situation_endpoints 的 _arsenal_state 同构：
@router.get("/api/siqqis/thinking_framework/status")
def siqqis_thinking_framework_status():  # PERF-ASYNC-03
    """联想脉搏 · 节点/边/使用记录全部直读 data/thinking_framework 真源（O1 自证）。

    2026-11-24 自证改造：原 tiers/list/edges/usage 明细为字面量（18 节点只给数、4857 条使用只给数）；
    现逐文件解析 yaml/jsonl 产出明细与分档。缺失时显式 empty_reason，不再下发写死零值。
    """
    import json
    from collections import deque
    from datetime import datetime, timezone

    import yaml

    tf_dir = _BUNDLE_ROOT / "data" / "thinking_framework"
    nodes_dir = tf_dir / "nodes"
    edges_file = tf_dir / "edges.yaml"
    usage_file = tf_dir / "usage.jsonl"

    nodes, tiers, node_errors = [], {}, []
    if nodes_dir.exists():
        for fp in sorted(nodes_dir.glob("*.yaml")):
            try:
                doc = yaml.safe_load(fp.read_text(encoding="utf-8-sig")) or {}
            except Exception as e:  # noqa: BLE001 — 单文件坏不得吞掉整块
                node_errors.append(f"{fp.name}: {type(e).__name__}")
                continue
            if not isinstance(doc, dict):
                node_errors.append(f"{fp.name}: not_mapping")
                continue
            tier = str(doc.get("tier") or "unclassified")
            nodes.append({"id": str(doc.get("id") or fp.stem), "name": str(doc.get("name") or ""), "tier": tier})
            tiers[tier] = tiers.get(tier, 0) + 1

    edges, relations, edge_error = [], {}, ""
    if edges_file.exists():
        try:
            for row in yaml.safe_load(edges_file.read_text(encoding="utf-8-sig")) or []:
                if not isinstance(row, dict):
                    continue
                src, tgt = str(row.get("source") or ""), str(row.get("target") or "")
                if not (src and tgt):
                    continue
                rel = str(row.get("relation") or "related")
                edges.append({"source": src, "target": tgt, "relation": rel})
                relations[rel] = relations.get(rel, 0) + 1
        except Exception as e:  # noqa: BLE001
            edge_error = f"{type(e).__name__}: {e}"[:200]

    outcomes, usage_error, usage_total = {}, "", 0
    recent = deque(maxlen=10)
    if usage_file.exists():
        try:
            for line in usage_file.read_text(encoding="utf-8-sig").splitlines():
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                oc = str(rec.get("outcome") or "unknown")
                outcomes[oc] = outcomes.get(oc, 0) + 1
                usage_total += 1
                recent.append({
                    "ts": str(rec.get("ts") or ""),
                    "node_id": str(rec.get("node_id") or ""),
                    "outcome": oc,
                })
        except Exception as e:  # noqa: BLE001
            usage_error = f"{type(e).__name__}: {e}"[:200]

    node_block = {"total": len(nodes), "tiers": tiers, "list": nodes}
    if node_errors:
        node_block["read_errors"] = node_errors[:5]
    if not nodes:
        node_block["empty_reason"] = "no_data_yet" if not nodes_dir.exists() else "not_applicable"

    edge_block = {"total": len(edges), "list": edges, "relations": relations}
    if edge_error:
        edge_block["read_error"] = edge_error
    elif not edges:
        edge_block["empty_reason"] = "no_data_yet" if not edges_file.exists() else "not_applicable"

    evaluated = outcomes.get("hit", 0) + outcomes.get("partial", 0) + outcomes.get("miss", 0)
    usage_block = {
        "total": usage_total,
        "evaluated": evaluated,
        "hit": outcomes.get("hit", 0),
        "partial": outcomes.get("partial", 0),
        "miss": outcomes.get("miss", 0),
        "outcomes": outcomes,
        "recent": list(recent),
    }
    if usage_error:
        usage_block["read_error"] = usage_error
    elif not usage_file.exists():
        usage_block["empty_reason"] = "no_data_yet"

    return {
        "schema_version": 2,
        "verdict": "active" if nodes else "quiet",
        "summary_cn": f"联想脉搏 · {len(nodes)} 节点在位 · {len(edges)} 条边 · {usage_total} 条使用记录",
        "nodes": node_block,
        "edges": edge_block,
        "usage_win": usage_block,
        "server_ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }


@router.get("/api/siqqis/genome")
def siqqis_genome():  # PERF-ASYNC-03
    from siqqis_core.services.siqqis.snapshot_core import _build_capability_genome

    return _run_core("siqqis_genome", "genome", "/api/siqqis/genome", _build_capability_genome)


@router.get("/api/siqqis/execution-stability")
def siqqis_execution_stability():  # PERF-ASYNC-03
    from siqqis_core.services.siqqis.snapshot_core import _build_execution_stability_view

    return _run_core(
        "siqqis_execution_stability",
        "execution-stability",
        "/api/siqqis/execution-stability",
        _build_execution_stability_view,
    )


@router.get("/api/siqqis/group-life-observability")
def siqqis_group_life_observability():  # PERF-ASYNC-03
    from siqqis_core.services.siqqis.snapshot_core import _build_group_life_observability

    return _run_core(
        "siqqis_group_life_observability",
        "group-life-observability",
        "/api/siqqis/group-life-observability",
        _build_group_life_observability,
    )


@router.get("/api/siqqis/plan-digest-summary")
def siqqis_plan_digest_summary():  # PERF-ASYNC-03
    from siqqis_core.services.siqqis.snapshot_core import _build_plan_digest_summary

    return _run_core(
        "siqqis_plan_digest_summary",
        "plan-digest-summary",
        "/api/siqqis/plan-digest-summary",
        _build_plan_digest_summary,
    )


@router.get("/api/siqqis/biz-projection-bus")
def siqqis_biz_projection_bus():  # PERF-ASYNC-03
    from siqqis_core.services.siqqis.snapshot_core import _build_biz_projection_bus

    return _run_core(
        "siqqis_biz_projection_bus",
        "biz-projection-bus",
        "/api/siqqis/biz-projection-bus",
        _build_biz_projection_bus,
    )


@router.get("/api/siqqis/engine-health/793")
def siqqis_793_engine_health():  # PERF-ASYNC-03
    return _run_core(
        "siqqis_793_engine_health",
        "engine-health-793",
        "/api/siqqis/engine-health/793",
        lambda: {
            "status": "degraded",
            "engine": "kg_engine",
            "capability": "engine-health-793",
            "reason": "793 引擎健康卡依赖母仓 scripts/search/kg_engine.py，SIQQIS_CORE-only 发行包不可用",
            "health": {"score": None, "phase": None, "notes": ["bundle 降级：母仓依赖缺失"]},
        },
    )


@router.get("/api/siqqis/graph-summary")
def siqqis_graph_summary():  # PERF-ASYNC-03
    from siqqis_core.services.siqqis.snapshot_core import _build_graph_summary, _push_vitals_trend_sample

    try:
        mod = __import__("api.settings_siqqis_core", fromlist=["siqqis_graph_summary"])
        payload = mod.siqqis_graph_summary()
    except ImportError:
        payload = _build_graph_summary()
        try:
            _push_vitals_trend_sample(payload.get("vitals") or {}, payload.get("nodes") or [])
        except Exception:
            pass
    return payload


@router.get("/api/siqqis/sphere-params")
async def get_sphere_params():  # async → calls async def
    from siqqis_core.services.siqqis.snapshot_core import snapshot_get_sphere_params

    try:
        mod = __import__("api.settings_siqqis_core", fromlist=["get_sphere_params"])
        return await mod.get_sphere_params()
    except ImportError:
        return await snapshot_get_sphere_params()


@router.put("/api/siqqis/sphere-params")
async def save_sphere_params(request: Request):  # async → calls async def
    from siqqis_core.services.siqqis.snapshot_core import snapshot_save_sphere_params

    try:
        mod = __import__("api.settings_siqqis_core", fromlist=["save_sphere_params"])
        return await mod.save_sphere_params(request)
    except ImportError:
        return await snapshot_save_sphere_params(request)


@router.get("/api/siqqis/situation")
def siqqis_situation():  # PERF-ASYNC-03
    return _run_dash("siqqis_situation", "situation", "/api/siqqis/situation")


@router.get("/api/siqqis/efficiency")
def siqqis_efficiency():  # PERF-ASYNC-03
    return _run_dash("siqqis_efficiency", "efficiency", "/api/siqqis/efficiency")


@router.get("/api/siqqis/agents-live")
def siqqis_agents_live():  # PERF-ASYNC-03
    return _run_dash("siqqis_agents_live", "agents-live", "/api/siqqis/agents-live")


@router.get("/api/siqqis/maturity")
def siqqis_maturity():  # PERF-ASYNC-03
    return _run_dash("siqqis_maturity", "maturity", "/api/siqqis/maturity")


@router.get("/api/siqqis/code-facts")
def siqqis_code_facts():  # PERF-ASYNC-03
    from siqqis_core.services.kernel_orrery_service import compute_code_facts_snapshot

    return compute_code_facts_snapshot()


@router.get("/api/siqqis/north-star")
def siqqis_north_star():  # PERF-ASYNC-03
    return _run_dash("siqqis_north_star", "north-star", "/api/siqqis/north-star")


@router.get("/api/siqqis/sovereignty")
def siqqis_sovereignty(session_id: str | None = Query(None, description="按 session 查看主权快照")):  # PERF-ASYNC-03
    return _run_dash(
        "siqqis_sovereignty",
        "sovereignty",
        "/api/siqqis/sovereignty",
        session_id=session_id,
    )


@router.get("/api/siqqis/big-dipper")
def siqqis_big_dipper():  # PERF-ASYNC-03
    return _run_dash("siqqis_big_dipper", "big-dipper", "/api/siqqis/big-dipper")


@router.get("/api/siqqis/skill-tree")
def siqqis_skill_tree():  # PERF-ASYNC-03
    return _run_dash("siqqis_skill_tree", "skill-tree", "/api/siqqis/skill-tree")


@router.get("/api/siqqis/task-graph")
def siqqis_task_graph():  # PERF-ASYNC-03
    return _run_dash("siqqis_task_graph", "task-graph", "/api/siqqis/task-graph")


@router.get("/api/siqqis/session-memory")
def siqqis_session_memory():  # PERF-ASYNC-03
    return _run_dash("siqqis_session_memory", "session-memory", "/api/siqqis/session-memory")


@router.get("/api/siqqis/evolution-timeline")
def siqqis_evolution_timeline():  # PERF-ASYNC-03
    return _run_dash(
        "siqqis_evolution_timeline",
        "evolution-timeline",
        "/api/siqqis/evolution-timeline",
    )


@router.get("/api/siqqis/model-live")
def siqqis_model_live(refresh: bool = Query(False, description="强制刷新快照（诊断；常态读缓存）")):  # PERF-ASYNC-03
    return _run_dash("siqqis_model_live", "model-live", "/api/siqqis/model-live", refresh=refresh)


@router.get("/api/siqqis/model-call-monitor")
def siqqis_model_call_monitor(  # PERF-ASYNC-03
    tail: int = 2500,
    recent: int = 20,
    errors_only: bool = False,
    source: str = "",
):
    return _run_dash(
        "siqqis_model_call_monitor",
        "model-call-monitor",
        "/api/siqqis/model-call-monitor",
        tail=tail,
        recent=recent,
        errors_only=errors_only,
        source=source,
    )


@router.get("/api/siqqis/intelligence-core-patrol")
def siqqis_intelligence_core_patrol():  # PERF-ASYNC-03
    return _run_dash(
        "siqqis_intelligence_core_patrol",
        "intelligence-core-patrol",
        "/api/siqqis/intelligence-core-patrol",
    )


@router.get("/api/siqqis/telemetry")
def siqqis_telemetry(refresh: bool = Query(False, description="强制刷新快照（诊断）")):  # PERF-ASYNC-03
    return _run_dash("siqqis_telemetry", "telemetry", "/api/siqqis/telemetry", refresh=refresh)


@router.post("/api/siqqis/action")
async def siqqis_action(request: Request):  # async → calls async def
    try:
        mod = __import__("api.settings_siqqis_dashboard", fromlist=["siqqis_action"])
        return await getattr(mod, "siqqis_action")(request)
    except ImportError:
        from siqqis_core.services.siqqis import dashboard_snapshot as ds

        return await ds.siqqis_action(request)


@router.get("/api/siqqis/kernel-events")
def siqqis_kernel_events():  # PERF-ASYNC-03
    return _run_dash("siqqis_kernel_events", "kernel-events", "/api/siqqis/kernel-events")


@router.post("/api/siqqis/kernel-events/push")
async def siqqis_kernel_push(request: Request):  # async → calls async def
    try:
        mod = __import__("api.settings_siqqis_dashboard", fromlist=["siqqis_kernel_push"])
        return await getattr(mod, "siqqis_kernel_push")(request)
    except ImportError:
        from siqqis_core.services.siqqis import dashboard_snapshot as ds

        return await ds.siqqis_kernel_push(request)


@router.get("/api/siqqis/vitals-trend")
def siqqis_vitals_trend(window: int = 300):  # PERF-ASYNC-03
    from siqqis_core.services.siqqis.snapshot_core import _build_vitals_trend

    return _run_core(
        "siqqis_vitals_trend",
        "vitals-trend",
        "/api/siqqis/vitals-trend",
        lambda: _build_vitals_trend(window),
    )


@router.get("/api/siqqis/kg-lens-projection")
def siqqis_kg_lens_projection():  # PERF-ASYNC-03
    """KG 七镜头投影摘要 · 天体仪天象投影源"""
    return _run_core(
        "siqqis_kg_lens_projection",
        "kg-lens-projection",
        "/api/siqqis/kg-lens-projection",
        lambda: {
            "status": "degraded",
            "capability": "kg-lens-projection",
            "reason": "KG 七镜头投影依赖母仓 api.settings_siqqis_core._build_kg_lens_projection，SIQQIS_CORE-only 发行包不可用",
            "lenses": {},
        },
    )
