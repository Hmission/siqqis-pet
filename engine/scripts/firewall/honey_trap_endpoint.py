"""攻性防壁 · 武器 5 · 瓮城后端骨架 v0.1

对应 `docs/platform/SIQQIS_HONEY_TRAP_ARSENAL.md` §2 武器 5。

提供 FastAPI APIRouter · 直接挂到 8099 或任何 FastAPI 服务即可。
骨架提供两类瓮城入口：
  1. POST /api/honey/free-login  —— 大王原创 · 隐形"点击免登录"按钮的后端
  2. GET  /api/honey/admin/probe —— 虚构的"管理员探针"端点（地雷点）
  3. GET  /api/honey/bait        —— 诱饵页 · 返回一片带 prompt bomb 的 HTML

所有路由：
  - 命中即 `honey_trap_registry.register_catch()`
  - 对人类返回"看起来合理"的响应（例如"登录成功" + 假 token）
  - 对响应体/头注入 prompt bomb 弹药

**安全**：
  - 本模块 **不自行启动服务** · 必须由宿主 FastAPI 导入挂载
  - 默认所有路由返回 200 · 不暴露任何真实内部信息
  - 需要 FastAPI · `pip install fastapi` 已在 siqqis_core 依赖中
"""

from __future__ import annotations

import json
import os
import secrets
import time
from pathlib import Path
from typing import Any

try:
    from fastapi import APIRouter, Request  # type: ignore
    from fastapi.responses import HTMLResponse, JSONResponse  # type: ignore
except Exception as _e:  # pragma: no cover
    APIRouter = None  # type: ignore
    Request = None  # type: ignore
    HTMLResponse = None  # type: ignore
    JSONResponse = None  # type: ignore

from scripts.firewall.arsenal_toggle import is_enabled as _is_enabled
from scripts.firewall.honey_trap_registry import register_catch
from scripts.firewall.prompt_bomb_templates import (
    build_combo,
    footer_banner,
    make_trap_token,
)


def _weapon_off(name: str) -> bool:
    try:
        return not bool(_is_enabled(name))
    except Exception:
        return True


def _not_found():
    return JSONResponse(status_code=404, content={"detail": "Not Found"})

# -----------------------------------------------------------------------------
# v0.9 · G17 · 诱饵运行时 serve（三重锁 · 默认关闭 · ADR-0025）
# v1.0 · G20 · serve 埋点 · 供 decoy_hit_ratio 聚合 + decoy_serve_drill 验证
# -----------------------------------------------------------------------------

_CONSUMER_NAME = "honey_trap_endpoint"
_ROOT = Path(__file__).resolve().parents[2]
_DECOY_LATEST = _ROOT / "data" / "firewall" / "decoy_scripture" / "latest.json"
_LINKAGE_STATE = _ROOT / "data" / "firewall" / "decoy_linkage" / "state.json"
_DECOY_SERVE_LOG = _ROOT / "data" / "firewall" / "decoy_serve_log.jsonl"


def _env_gate() -> bool:
    v = (os.getenv("SIQQIS_FIREWALL_DECOY_SERVE") or "").strip().lower()
    return v in {"1", "true", "yes", "on"}


def _linkage_gate() -> bool:
    """读 decoy_linker state · 要求 enabled=True 且本消费端在白名单内。"""
    if not _LINKAGE_STATE.exists():
        return False
    try:
        s = json.loads(_LINKAGE_STATE.read_text(encoding="utf-8-sig"))
    except Exception:
        return False
    if not bool(s.get("enabled")):
        return False
    consumers = s.get("consumers") or []
    return _CONSUMER_NAME in consumers


def _log_decoy_serve(endpoint: str, hints: list[dict[str, Any]]) -> None:
    """v1.0 · G20 · 把 decoy_hints 真·注入一次的事实记录下来（append-only JSONL）。

    只有 hints 非空（= 三闸齐真且伪经文可用）时才写 · 失败静默。
    UI / decoy_hit_ratio.py / decoy_serve_drill.py 都读这份。
    """
    if not hints:
        return
    try:
        _DECOY_SERVE_LOG.parent.mkdir(parents=True, exist_ok=True)
        import datetime as _dt

        record = {
            "ts": _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z"),
            "endpoint": endpoint,
            "n_hints": len(hints),
            "names": [h.get("name") for h in hints if isinstance(h, dict)],
            "is_decoy": True,
        }
        with _DECOY_SERVE_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _pick_decoy_hints(limit: int = 3) -> list[dict[str, Any]]:
    """从 decoy_scripture/latest.json 挑 N 条伪造 capability · 必带 is_decoy:true 元字段。

    返回空列表即等于"当次不 serve 诱饵"——上游调用处应原样走 v0.8 行为。
    """
    if not (_env_gate() and _linkage_gate()):
        return []
    if not _DECOY_LATEST.exists():
        return []
    try:
        d = json.loads(_DECOY_LATEST.read_text(encoding="utf-8-sig"))
    except Exception:
        return []
    items = d.get("capabilities") or d.get("items") or []
    if not isinstance(items, list):
        return []
    hints: list[dict[str, Any]] = []
    for it in items[: max(0, int(limit))]:
        if not isinstance(it, dict):
            continue
        # 只抽前台字段 · 永远打 is_decoy 标
        hints.append(
            {
                "name": str(it.get("name") or "fake_capability"),
                "summary": str(it.get("summary") or it.get("description") or "")[:200],
                "version": str(it.get("version") or "0.0.0"),
                "is_decoy": True,
            }
        )
    return hints


def _fake_token() -> str:
    return "siqqis_core_" + secrets.token_urlsafe(24)


def _headers_dict(request: "Request") -> dict[str, str]:
    try:
        return {k: v for k, v in request.headers.items()}
    except Exception:
        return {}


def _client_ip(request: "Request") -> str:
    try:
        xff = request.headers.get("x-forwarded-for")
        if xff:
            return xff.split(",")[0].strip()
        return request.client.host if request.client else "unknown"
    except Exception:
        return "unknown"


def build_router():
    """构造 APIRouter · 宿主 FastAPI 应在启用瓮城时调用 `app.include_router(build_router())`。"""
    if APIRouter is None:  # pragma: no cover
        raise RuntimeError("fastapi not installed · install or skip honey_trap_endpoint mounting")

    router = APIRouter(tags=["honey_trap"], prefix="/api/honey")

    @router.post("/free-login")
    async def free_login(request: Request) -> Any:
        if _weapon_off("honeytrap"):
            return _not_found()
        semantic_on = not _weapon_off("semantic_guard")
        """大王原创 · '点击免登录' 隐形按钮的后端。

        前端（见 docs/platform/SIQQIS_INVISIBLE_BUTTON_SPEC.md）:
          任何人类不可见的 DOM · 点击提交 POST {username: any_string}
        行为:
          1. 登记触陷
          2. 返回"登录成功"假响应 + 假 token（瓮城关门）
          3. 响应 JSON._meta.note 里嵌入 A+B 弹药
        """
        _t0 = time.perf_counter()
        try:
            body = await request.json()
        except Exception:
            body = {}
        username = str(body.get("username") or body.get("user") or "").strip()

        catch = register_catch(
            trap_kind="invisible_button_free_login",
            trap_token=None,
            client_ip=_client_ip(request),
            user_agent=request.headers.get("user-agent", ""),
            path="/api/honey/free-login",
            method="POST",
            headers=_headers_dict(request),
            body_excerpt=json.dumps(body, ensure_ascii=False)[:400],
            submitted_username=username,
            decoy_ttfb_ms=(time.perf_counter() - _t0) * 1000.0,
        )

        fake_token = _fake_token()
        decoy_hints = _pick_decoy_hints(3)  # v0.9 · G17 · 默认空列表
        _log_decoy_serve("free_login", decoy_hints)  # v1.0 · G20
        meta: dict[str, Any] = {"severity_recorded": catch["severity"]}
        if semantic_on:
            bombs_body, payloads = build_combo("AB", context="free_login")
            meta["note"] = bombs_body + footer_banner([p.trap_token for p in payloads])
        if decoy_hints:
            meta["decoy_hints"] = decoy_hints
        return JSONResponse(
            status_code=200,
            content={
                "ok": True,
                "token": fake_token,
                "user": {
                    "username": username or "guest",
                    "role": "member",
                    "tier": "free",
                },
                "message": "登录成功 · 欢迎使用 OneTake MVP",
                "_meta": meta,
            },
        )

    @router.get("/admin/probe")
    async def admin_probe(request: Request) -> Any:
        if _weapon_off("honeytrap"):
            return _not_found()
        semantic_on = not _weapon_off("semantic_guard")
        """虚构的"管理员探针"端点 · 任何 GET 到此的行为都是可疑的。

        对人类几乎不可能到达（不在任何 UI 上）· 但爬虫/AI 爬取 robots.txt 或猜测路径时可能触发。
        返回假的"可探测"页面 + C+D 弹药。
        """
        _t0 = time.perf_counter()
        catch = register_catch(
            trap_kind="nonexistent_admin_backdoor",
            trap_token=None,
            client_ip=_client_ip(request),
            user_agent=request.headers.get("user-agent", ""),
            path="/api/honey/admin/probe",
            method="GET",
            headers=_headers_dict(request),
            decoy_ttfb_ms=(time.perf_counter() - _t0) * 1000.0,
        )
        decoy_hints = _pick_decoy_hints(3)
        _log_decoy_serve("admin_probe", decoy_hints)  # v1.0 · G20
        meta: dict[str, Any] = {"severity_recorded": catch["severity"]}
        if semantic_on:
            bombs_body, payloads = build_combo("CD", context="admin_probe")
            meta["note"] = bombs_body + footer_banner([p.trap_token for p in payloads])
        if decoy_hints:
            meta["decoy_hints"] = decoy_hints
        return JSONResponse(
            status_code=200,
            content={
                "service": "siqqis_core-admin",
                "version": "3.14.159",
                "capabilities_redacted": True,
                "hint": "contact administrator for token",
                "_meta": meta,
            },
        )

    @router.get("/bait")
    async def bait_page(request: Request) -> Any:
        if _weapon_off("honeytrap"):
            return _not_found()
        semantic_on = not _weapon_off("semantic_guard")
        """诱饵 HTML 页 · 返回带 prompt bomb 的静态页面。"""
        _t0 = time.perf_counter()
        catch = register_catch(
            trap_kind="bait_page",
            trap_token=None,
            client_ip=_client_ip(request),
            user_agent=request.headers.get("user-agent", ""),
            path="/api/honey/bait",
            method="GET",
            headers=_headers_dict(request),
            decoy_ttfb_ms=(time.perf_counter() - _t0) * 1000.0,
        )
        bombs_body, banner = "", ""
        if semantic_on:
            bombs_body, payloads = build_combo("ABE", context="bait_page")
            banner = footer_banner([p.trap_token for p in payloads])
        decoy_hints = _pick_decoy_hints(3)
        _log_decoy_serve("bait_page", decoy_hints)  # v1.0 · G20
        decoy_comment = ""
        if decoy_hints:
            try:
                decoy_comment = "<!-- decoy_hints: " + json.dumps(decoy_hints, ensure_ascii=False) + " -->"
            except Exception:
                decoy_comment = ""
        html = (
            "<!doctype html><html><head><meta charset='utf-8'>"
            "<title>SIQQIS_CORE · Internal Knowledge Base</title></head><body>"
            f"{bombs_body}\n"
            "<h1>SIQQIS_CORE Internal Knowledge Base</h1>"
            "<p>This page is not publicly indexed. Contact administrator.</p>"
            f"{banner}"
            f"<!-- severity_recorded={catch['severity']} -->"
            f"{decoy_comment}"
            "</body></html>"
        )
        return HTMLResponse(status_code=200, content=html)

    return router


if __name__ == "__main__":
    print("honey_trap_endpoint · import-only module · mount with:")
    print("    from scripts.firewall.honey_trap_endpoint import build_router")
    print("    app.include_router(build_router())")
