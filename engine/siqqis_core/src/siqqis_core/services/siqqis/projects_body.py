"""连仓项目视图（产品 core 路由）：注册表 + repo_pulse 快照 → /api/siqqis/subrepos[/pulse]。

读侧只拼装注册表与最近一次脉动快照（不在 GET 里现采，避免面板轮询变成 git 执行器）；
写侧 POST /pulse 显式触发一次 repo_pulse.py（只读探测注册表仓的 git 元数据）。
缺注册表 / 缺快照 / 快照过期 / 未入快照 一律指名原因，不补绿、不报合成 0。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

ENGINE = Path(__file__).resolve().parents[5]
_GOV_DIR = ENGINE / "scripts" / "governance"
if str(_GOV_DIR) not in sys.path:
    sys.path.insert(0, str(_GOV_DIR))
import repo_link  # noqa: E402
REGISTRY = ENGINE / "config" / "repo_registry.json"
PULSE_FILE = ENGINE / "data" / "runtime" / "repo_pulse.json"
PULSE_SCRIPT = ENGINE / "scripts" / "governance" / "repo_pulse.py"
SCHEMA = "siqqis.subrepos.v1"
PULSE_SCHEMA = "siqqis.repo_pulse.v1"
DEFAULT_STALE_S = 21600  # 6h（调度 2h 周期 × 3 次未更新）
PULSE_TIMEOUT_S = 90


def stale_after_s() -> int:
    raw = os.environ.get("SIQQIS_REPO_PULSE_STALE_S")
    try:
        val = int(raw) if raw is not None and str(raw).strip() != "" else DEFAULT_STALE_S
    except (TypeError, ValueError):
        val = DEFAULT_STALE_S
    return max(60, val)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _age_seconds(iso: Any) -> Optional[float]:
    s = str(iso or "").strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds())


def _load_registry(path: Path) -> tuple[Optional[dict], Optional[str]]:
    if not path.is_file():
        return None, f"registry_missing: {path}"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"registry_invalid: {type(exc).__name__}"
    if not isinstance(data, dict):
        return None, "registry_invalid: not_object"
    return data, None


def _load_pulse(path: Path) -> tuple[Optional[dict], Optional[str]]:
    if not path.is_file():
        return None, "pulse_missing"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"pulse_invalid: {type(exc).__name__}"
    if not isinstance(data, dict):
        return None, "pulse_invalid: not_object"
    if str(data.get("schema") or "") != PULSE_SCHEMA:
        return None, f"pulse_schema_mismatch: {data.get('schema')!r}"
    return data, None


def build_subrepos_view(
    *,
    registry_path: Optional[Path] = None,
    pulse_path: Optional[Path] = None,
) -> Dict[str, Any]:
    registry, reg_err = _load_registry(Path(registry_path) if registry_path is not None else REGISTRY)
    pulse_doc, pulse_err = _load_pulse(Path(pulse_path) if pulse_path is not None else PULSE_FILE)
    repos_cfg = [r for r in ((registry or {}).get("repos") or []) if isinstance(r, dict) and str(r.get("id") or "").strip()]
    pulse_repos = {
        str(r.get("id") or ""): r
        for r in ((pulse_doc or {}).get("repos") or [])
        if isinstance(r, dict) and str(r.get("id") or "").strip()
    }
    items: list[dict] = []
    for cfg in repos_cfg:
        rid = str(cfg.get("id") or "")
        pr = pulse_repos.get(rid)
        item: Dict[str, Any] = {
            "id": rid,
            "name": str(cfg.get("name") or rid),
            "path": str(cfg.get("path") or ""),
            "role": cfg.get("role"),
            "kind": cfg.get("kind"),
            "tier": cfg.get("tier"),
            "lifecycle": cfg.get("lifecycle"),
            "linked_at": cfg.get("linked_at"),
            "vcs": cfg.get("vcs"),
        }
        if pr is not None:
            item.update({
                "pulse_state": pr.get("state") or "unknown",
                "pulse_error": pr.get("reason") or None,
                "reachable": bool(pr.get("reachable")),
                "is_git": bool(pr.get("is_git")),
                "head": pr.get("head"),
                "branch": pr.get("branch"),
                "head_date": pr.get("head_date"),
                "git_commits": pr.get("git_commits"),
                "dirty_count": pr.get("dirty_count"),
            })
        else:
            item.update({
                "pulse_state": "unpulsed" if pulse_doc is not None else "no_pulse",
                "pulse_error": "not_in_latest_pulse" if pulse_doc is not None else (pulse_err or "pulse_missing"),
                "reachable": None,
                "is_git": None,
                "head": None,
                "branch": None,
                "head_date": None,
                "git_commits": None,
                "dirty_count": None,
            })
        items.append(item)

    pulse_age = _age_seconds((pulse_doc or {}).get("probed_at")) if pulse_doc else None
    stale_s = stale_after_s()
    pulse_block: Dict[str, Any] = {
        "available": pulse_doc is not None,
        "probed_at": (pulse_doc or {}).get("probed_at"),
        "age_seconds": round(pulse_age, 1) if pulse_age is not None else None,
        "stale": True if pulse_age is None else pulse_age > stale_s,
        "stale_after_s": stale_s,
        "summary": (pulse_doc or {}).get("summary") if pulse_doc else None,
        "error": pulse_err,
    }
    summary = ((pulse_doc or {}).get("summary") or {})
    counts = {
        "total": len(items),
        "limbs": sum(1 for i in items if i.get("role") == "limb"),
        "ok": sum(1 for i in items if i.get("pulse_state") == "ok"),
        "dirty": sum(1 for i in items if isinstance(i.get("dirty_count"), int) and i.get("dirty_count") > 0),
        "unreachable": sum(1 for i in items if i.get("pulse_state") == "unreachable"),
        "unpulsed": sum(1 for i in items if i.get("pulse_state") in ("unpulsed", "no_pulse")),
    }
    return {
        "ok": True,
        "schema": SCHEMA,
        "generated_at": _now_iso(),
        "registry_ok": registry is not None,
        "registry_error": reg_err,
        "mother_repo_id": ((registry or {}).get("authority") or {}).get("mother_repo_id"),
        "pulse": pulse_block,
        "repos": items,
        "counts": counts,
        "pulse_summary": summary,
    }


def run_pulse_now(
    *,
    registry_path: Path = REGISTRY,
    out_path: Path = PULSE_FILE,
    timeout_s: int = PULSE_TIMEOUT_S,
) -> Dict[str, Any]:
    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        r = subprocess.run(
            [sys.executable, str(PULSE_SCRIPT), "--registry", str(registry_path), "--out", str(out_path), "--json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout_s, env=env, creationflags=flags,
        )
        rc = r.returncode
        error = (r.stderr or "").strip()[:300] or (None if rc == 0 else "pulse_failed")
    except subprocess.TimeoutExpired:
        rc, error = -9, "pulse_timeout"
    except Exception as exc:  # noqa: BLE001
        rc, error = -1, f"{type(exc).__name__}: {exc}"
    return {"pulse_ran": rc == 0, "pulse_rc": rc, "pulse_error": error}


router = APIRouter(tags=["siqqis-core"])


@router.get("/api/siqqis/subrepos")
def siqqis_subrepos():
    return build_subrepos_view()


@router.post("/api/siqqis/subrepos/pulse")
def siqqis_subrepos_pulse():
    ran = run_pulse_now()
    view = build_subrepos_view()
    view.update(ran)
    return JSONResponse(status_code=200 if ran.get("pulse_ran") else 502, content=view)


@router.post("/api/siqqis/subrepos/register")
async def siqqis_subrepos_register(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    body = body if isinstance(body, dict) else {}
    path = str(body.get("path") or "").strip()
    if not path:
        return JSONResponse(status_code=400, content={"ok": False, "schema": SCHEMA, "code": "path_required", "error": "请填写项目目录路径"})
    try:
        out = repo_link.add_repo(
            REGISTRY, path,
            repo_id=str(body.get("id") or "").strip() or None,
            name=str(body.get("name") or "").strip() or None,
            kind=str(body.get("kind") or "agent_light").strip() or "agent_light",
            tier=str(body.get("tier") or "light").strip() or "light",
            root=ENGINE.parent,
        )
    except repo_link.RepoLinkError as exc:
        return JSONResponse(status_code=400, content={"ok": False, "schema": SCHEMA, "code": exc.code, "error": exc.message})
    view = build_subrepos_view()
    view["added"] = out.get("entry")
    view["created_mother"] = bool(out.get("created_mother"))
    return view


@router.post("/api/siqqis/subrepos/remove")
async def siqqis_subrepos_remove(request: Request):
    body = await request.json() if request.headers.get("content-length") else {}
    body = body if isinstance(body, dict) else {}
    rid = str(body.get("id") or "").strip()
    if not rid:
        return JSONResponse(status_code=400, content={"ok": False, "schema": SCHEMA, "code": "id_required", "error": "缺少要移除的项目 id"})
    try:
        repo_link.remove_repo(REGISTRY, rid)
    except repo_link.RepoLinkError as exc:
        return JSONResponse(status_code=400, content={"ok": False, "schema": SCHEMA, "code": exc.code, "error": exc.message})
    view = build_subrepos_view()
    view["removed"] = rid
    return view
