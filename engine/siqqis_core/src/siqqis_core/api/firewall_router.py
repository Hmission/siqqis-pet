from __future__ import annotations

import datetime as dt
import json
import os
import secrets
import sys
import time
from pathlib import Path
from typing import Any, Mapping

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from siqqis_core.firewall.capabilities import CAPABILITIES, RETIRED_SLOTS, implementation_exists, resolve_slot
from siqqis_core.firewall.events import is_synthetic, read_jsonl_tail
from siqqis_core.firewall.paths import effective_arsenal_path, runtime_arsenal_path, seed_arsenal_path
from siqqis_core.firewall.runtime import assess_capabilities, freshness

router = APIRouter(prefix="/api/siqqis/firewall", tags=["SIQQIS_CORE Firewall"])
ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

DETECTOR_MAX_AGE_S = int(os.environ.get("SIQQIS_FIREWALL_DETECTOR_MAX_AGE_S") or 7500)


def _read_eggshell_config(root: Path) -> dict[str, Any]:
    path = root / "config" / "firewall" / "eggshell.yaml"
    if not path.is_file():
        return {"loaded": False, "status": "missing", "reason": "file_missing", "forms": {}, "posture": "unknown"}
    try:
        import yaml

        raw = yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}
        forms_raw = raw.get("forms") if isinstance(raw, dict) else None
        if not isinstance(forms_raw, dict):
            return {"loaded": False, "status": "error", "reason": "forms_missing", "forms": {}, "posture": "unknown"}
        forms: dict[str, Any] = {}
        modes: list[str] = []
        for name in ("input_sanitizer", "security_headers", "csrf_guard", "brute_force_guard", "request_body_guard", "ssrf_guard"):
            form = forms_raw.get(name)
            if not isinstance(form, dict):
                continue
            enabled = form.get("enabled") is True
            mode = str(form.get("mode") or "unknown")
            forms[name] = {"enabled": enabled, "mode": mode}
            if enabled and name != "security_headers" and mode in {"shadow", "enforce"}:
                modes.append(mode)
        if not modes:
            posture = "disabled" if not any(f["enabled"] for f in forms.values()) else "headers_only"
        elif all(m == "shadow" for m in modes):
            posture = "shadow"
        elif all(m == "enforce" for m in modes):
            posture = "enforce"
        else:
            posture = "mixed"
        return {"loaded": True, "status": "ok", "reason": None, "forms": forms, "posture": posture}
    except Exception as exc:  # noqa: BLE001
        return {"loaded": False, "status": "error", "reason": f"{type(exc).__name__}:{exc}", "forms": {}, "posture": "unknown"}


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"status": "unknown", "reason": "file_missing", "value": None}
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        return {"status": "error", "reason": f"{type(exc).__name__}:{exc}", "value": None}
    if not isinstance(value, dict):
        return {"status": "error", "reason": "not_an_object", "value": None}
    return {"status": "ok", "value": value}


def _read_arsenal(root: Path) -> dict[str, Any]:
    path = effective_arsenal_path(root)
    if not path.exists():
        return {"status": "unknown", "reason": "file_missing", "slots": {}}
    try:
        import yaml

        data = yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}
    except ImportError:
        return {"status": "error", "reason": "pyyaml_missing", "slots": {}}
    except Exception as exc:
        return {"status": "error", "reason": f"yaml_error:{type(exc).__name__}", "slots": {}}
    slots: dict[str, Any] = {}
    for category in ("weapons", "deception", "skill_counterattack"):
        for name, raw in (data.get(category) or {}).items():
            capability = resolve_slot(name)
            slots[name] = {
                "category": category,
                "configured": bool((raw or {}).get("enabled")),
                "capability": capability,
                "retired": name in RETIRED_SLOTS or capability is None,
                "note": str((raw or {}).get("note") or ""),
            }
    return {"status": "ok", "slots": slots}


def _detector_block(verdict_value: Mapping[str, Any], verdict_read: Mapping[str, Any],
                    detector_freshness: Mapping[str, Any], detector_quality: str) -> dict[str, Any]:
    """detector 明细。**告警但无信号时必须声明为什么空**——否则就是"结论与证据不同源"。

    2026-11-28 复查：handler 迁到本模块时丢了这条声明，`test_observation_handlers_contract`
    抓到 alert+空信号却没有任何解释。这里补回 `empty_reason`（来源侧缺供）。
    """
    signals = verdict_value.get("signals") if isinstance(verdict_value.get("signals"), list) else []
    block: dict[str, Any] = {
        "verdict": str(verdict_value.get("verdict") or "unknown"),
        "reason": str(verdict_value.get("reason") or verdict_read.get("reason") or "detector_verdict"),
        "signals": signals,
        "suspicious_count": verdict_value.get("suspicious_signal_count"),
        "verdict_ts": verdict_value.get("ts"),
        "freshness": detector_freshness,
        "data_quality": detector_quality,
    }
    if str(verdict_value.get("verdict") or "").lower() in {"alert", "warn", "warning", "blocked"} and not signals:
        block["empty_reason"] = "supply_down"
    return block


def build_situation(root: Path = ROOT, runtime_state: Mapping[str, Any] | None = None) -> dict[str, Any]:
    verdict_read = _read_json(root / "data" / "firewall" / "latest_verdict.json")
    verdict_value = verdict_read["value"] or {}
    detector_observation = {
        "ts": verdict_value.get("ts"),
        "verdict": verdict_value.get("verdict"),
    } if verdict_value else {}
    detector_freshness = freshness(detector_observation, max_age_sec=DETECTOR_MAX_AGE_S)
    detector_quality = verdict_read["status"]
    if detector_quality == "ok" and detector_freshness["state"] == "unknown":
        detector_quality = "error"

    attack_read = read_jsonl_tail(root / "data" / "firewall" / "attack_log.jsonl")
    production_hits = 0
    production_hits_24h = 0
    synthetic_hits = 0
    invalid_timestamps = 0
    malformed = attack_read.get("malformed_lines", 0)
    attack_types = ("banner_served", "honey_triggered")
    by_type: dict[str, int] = {name: 0 for name in attack_types}
    recent_events: list[dict[str, Any]] = []
    latest_event_ts: str | None = None
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=24)
    for event in attack_read["events"]:
        etype = event.get("type") or event.get("event_type")
        if etype not in attack_types:
            etype = event.get("event_type")
        if etype not in attack_types:
            continue
        if is_synthetic(event):
            synthetic_hits += 1
            continue
        production_hits += 1
        by_type[etype] = by_type.get(etype, 0) + 1
        raw_ts = event.get("ts") or event.get("timestamp")
        try:
            if isinstance(raw_ts, (int, float)):
                event_ts = dt.datetime.fromtimestamp(raw_ts, dt.timezone.utc)
            else:
                event_ts = dt.datetime.fromisoformat(str(raw_ts).replace("Z", "+00:00"))
                if event_ts.tzinfo is None:
                    event_ts = event_ts.replace(tzinfo=dt.timezone.utc)
        except (TypeError, ValueError, OverflowError):
            invalid_timestamps += 1
            continue
        if event_ts >= cutoff:
            production_hits_24h += 1
        ts_label = event_ts.isoformat().replace("+00:00", "Z")
        latest_event_ts = ts_label
        brief = {
            "ts": ts_label,
            "type": etype,
            "path": str(event.get("path") or ""),
            "method": str(event.get("method") or ""),
        }
        for key in ("trap_kind", "decoy_kind", "severity"):
            if event.get(key):
                brief[key] = str(event.get(key))
        recent_events.append(brief)
    recent_events = recent_events[-5:]

    arsenal_read = _read_arsenal(root)
    configured: dict[str, bool] = {name: False for name in CAPABILITIES}
    for slot in arsenal_read["slots"].values():
        capability = slot["capability"]
        if capability:
            configured[capability] = configured[capability] or slot["configured"]
    runtime_state = runtime_state or {}
    states = {}
    observations = {"detector": detector_observation} if detector_observation else {}
    source_status = {"detector": detector_quality}
    for name in CAPABILITIES:
        override = runtime_state.get(name) or {}
        states[name] = {
            "configured": configured[name],
            "implemented": implementation_exists(name, root),
            "mounted": override.get("mounted"),
            "running": override.get("running", name == "detector" and detector_quality == "ok"),
        }
        if "data_quality" in override:
            source_status[name] = override["data_quality"]
    snapshot = assess_capabilities(states, observations=observations, source_status=source_status, max_age_sec=DETECTOR_MAX_AGE_S)
    categories = {}
    for category in ("weapons", "deception", "skill_counterattack"):
        items = {}
        for name, slot in arsenal_read["slots"].items():
            if slot["category"] != category:
                continue
            capability = slot["capability"]
            cap_snap = snapshot["capabilities"].get(capability) if capability else None
            items[name] = {
                "enabled": slot["configured"],
                "effective_enabled": bool(cap_snap and cap_snap.get("effective_enabled")),
                "state": cap_snap["state"] if cap_snap else "retired",
                "configured": slot["configured"],
                "implemented": bool(cap_snap and cap_snap.get("implemented")),
                "mounted": bool(cap_snap and cap_snap.get("mounted")),
                "running": bool(cap_snap and cap_snap.get("running")),
                "observed": bool(cap_snap and cap_snap.get("observed")),
                "data_quality": cap_snap.get("data_quality") if cap_snap else None,
                "freshness": cap_snap.get("freshness") if cap_snap else None,
                "note": slot["note"],
                "impl": CAPABILITIES[capability].implementation if capability else "",
                "stage_primary": "",
                "stage_assists": [],
            }
        categories[category] = {
            "on": sum(1 for item in items.values() if item["effective_enabled"]),
            "total": len(items),
            "items": items,
        }
    configured_on = sum(
        1
        for cat in categories.values()
        for item in (cat.get("items") or {}).values()
        if item.get("enabled") is True
    )
    configured_total = sum(int(cat.get("total") or 0) for cat in categories.values())
    configured_posture = "all_disabled" if configured_on == 0 else "full" if configured_on == configured_total else "partial"
    configured_posture_level = "off" if configured_on == 0 else "high" if configured_on == configured_total else "std"
    all_items: dict[str, dict[str, Any]] = {}
    for cat in categories.values():
        all_items.update(cat.get("items") or {})
    egg_item = all_items.get("eggshell")
    egg_cfg = _read_eggshell_config(root)
    boundary = {
        "slot": "eggshell",
        "enabled": bool(egg_item and egg_item.get("enabled") is True),
        "effective_enabled": bool(egg_item and egg_item.get("effective_enabled") is True),
        "state": egg_item.get("state") if egg_item else "missing",
        "configured": bool(egg_item and egg_item.get("configured") is True),
        "implemented": bool(egg_item and egg_item.get("implemented") is True),
        "mounted": bool(egg_item and egg_item.get("mounted") is True),
        "running": bool(egg_item and egg_item.get("running") is True),
        "observed": bool(egg_item and egg_item.get("observed") is True),
        "data_quality": egg_item.get("data_quality") if egg_item else None,
        "freshness": egg_item.get("freshness") if egg_item else None,
        "note": egg_item.get("note") if egg_item else "",
        "mode": (egg_cfg.get("posture") if (egg_item and egg_item.get("enabled") is True) else "disabled"),
        "forms": egg_cfg.get("forms") or {},
        "forms_loaded": bool(egg_cfg.get("loaded")),
        "forms_status": egg_cfg.get("status"),
        "forms_reason": egg_cfg.get("reason"),
    }
    offensive_items = {name: item for name, item in all_items.items() if name != "eggshell"}
    offensive_total = len(offensive_items)
    offensive_configured_on = sum(1 for item in offensive_items.values() if item.get("enabled") is True)
    offensive_layers_on = sum(1 for item in offensive_items.values() if item.get("effective_enabled") is True)
    offensive_posture = "all_disabled" if offensive_configured_on == 0 else "full" if offensive_configured_on == offensive_total else "partial"
    offensive_posture_level = "off" if offensive_configured_on == 0 else "high" if offensive_configured_on == offensive_total else "std"
    verdict = snapshot["security_verdict"]
    if detector_quality == "ok" and detector_freshness["state"] == "fresh":
        verdict = str(verdict_value.get("verdict") or "unknown")
    return {
        "schema": "siqqis_core.firewall.situation.v1",
        "verdict": verdict,
        "security_verdict": verdict,
        "summary_cn": "攻性防壁 · " + ("安静" if verdict == "quiet" else "未知" if verdict == "unknown" else verdict),
        "detector": _detector_block(verdict_value, verdict_read, detector_freshness, detector_quality),
        "stranger_attempts": {
            "honey_triggered": production_hits if attack_read["status"] == "ok" else None,
            "honey_triggered_24h": production_hits_24h if attack_read["status"] == "ok" else None,
            "synthetic_excluded": synthetic_hits,
            "data_quality": attack_read["status"] if malformed == 0 and invalid_timestamps == 0 else "partial",
            "malformed_lines": malformed,
            "invalid_timestamps": invalid_timestamps,
            "window": "sampled_tail_24h",
            "by_type": by_type if attack_read["status"] == "ok" else None,
            "recent_events": recent_events if attack_read["status"] == "ok" else None,
            "latest_event_ts": latest_event_ts if attack_read["status"] == "ok" else None,
        },
        "arsenal": {
            "loaded": arsenal_read["status"] == "ok",
            "data_quality": arsenal_read["status"],
            "reason": arsenal_read.get("reason"),
            "slots": arsenal_read["slots"],
            "weapons": categories["weapons"],
            "deception": categories["deception"],
            "skill_counterattack": categories["skill_counterattack"],
            "configured_on": configured_on,
            "configured_total": configured_total,
            "configured_posture": configured_posture,
            "configured_posture_level": configured_posture_level,
            "boundary": boundary,
            "offensive_configured_on": offensive_configured_on,
            "offensive_configured_total": offensive_total,
            "offensive_configured_posture": offensive_posture,
            "offensive_configured_posture_level": offensive_posture_level,
            "offensive_layers_on": offensive_layers_on,
            "offensive_layers_total": offensive_total,
            **snapshot,
        },
        "capabilities": snapshot["capabilities"],
        "posture": snapshot["posture"],
        "posture_level": "off" if snapshot["effective_on"] == 0 else "high" if snapshot["effective_on"] == snapshot["total"] else "std",
        "configured_on": configured_on,
        "configured_total": configured_total,
        "configured_posture": configured_posture,
        "configured_posture_level": configured_posture_level,
        "boundary": boundary,
        "offensive_configured_on": offensive_configured_on,
        "offensive_configured_total": offensive_total,
        "offensive_configured_posture": offensive_posture,
        "offensive_configured_posture_level": offensive_posture_level,
        "offensive_layers_on": offensive_layers_on,
        "offensive_layers_total": offensive_total,
        "layers_on": snapshot["effective_on"],
        "layers_total": snapshot["total"],
        "live_on": sum(1 for item in snapshot["capabilities"].values() if item["effective_enabled"]),
        "emergency_state": _emergency_state(root),
        "control": _control_status(root, runtime_state),
        "external_edge": {"status": "unknown", "reason": "nginx_frpc_not_observed_by_this_process"},
    }


def _emergency_state(root: Path) -> dict[str, Any]:
    path = root / "data" / "firewall" / "master_off.signal"
    try:
        active = path.exists()
        mtime = path.stat().st_mtime if active else None
        env_off = os.environ.get("SIQQIS_HONEY_TRAPS", "").strip().lower() in {"off", "0", "false", "no", "disabled"}
        return {"kill_signal_active": active, "env_master_off": env_off, "signal_mtime": mtime, "data_quality": "ok"}
    except OSError as exc:
        return {"kill_signal_active": None, "data_quality": "error", "reason": f"{type(exc).__name__}:{exc}"}


ADMIN_TOKEN_ENV = "SIQQIS_FIREWALL_ADMIN_TOKEN"
LOCAL_TOKEN_REL = ("data", "runtime", "firewall_admin_token")


def _request_root(request: Request) -> Path:
    root = getattr(request.app.state, "firewall_root", None)
    return Path(root) if root else ROOT


def _local_admin_token_path(root: Path | None = None) -> Path:
    base = Path(root) if root is not None else ROOT
    return base.joinpath(*LOCAL_TOKEN_REL)


def ensure_admin_token(root: Path | None = None) -> tuple[str, str]:
    """管理员令牌来源：env 显式覆盖 → 本机 0600 令牌文件（首次按需生成）。

    单用户本机产品的默认控制面：管理员令牌由本机 0600 文件承载（无非交互部署死锁），
    仍需 Bearer 令牌 + 短时 confirm token 双闸；env `SIQQIS_FIREWALL_ADMIN_TOKEN` 优先。
    """
    env_token = os.environ.get(ADMIN_TOKEN_ENV, "").strip()
    if env_token:
        return env_token, "env"
    path = _local_admin_token_path(root)
    try:
        if path.is_file():
            token = path.read_text(encoding="utf-8").strip()
            if token:
                return token, "local_file"
        token = secrets.token_urlsafe(32)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(path), os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(token + "\n")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return token, "local_file"
    except OSError as exc:
        return "", f"unavailable:{type(exc).__name__}"


def _recent_actions(root: Path) -> list[str]:
    path = Path(root) / "logs" / "firewall" / "toggle.log"
    if not path.is_file():
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-10:]
    except OSError:
        return []
    return [line.strip()[:200] for line in lines if line.strip()]


def _self_checks(root: Path, runtime_state: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    eff = effective_arsenal_path(root)
    checks.append({"id": "arsenal_config", "label": "防壁配置可读", "ok": eff.is_file(), "detail": eff.name})
    egg = _read_eggshell_config(root)
    checks.append({"id": "eggshell_config", "label": "蛋壳六式配置", "ok": bool(egg.get("loaded")), "detail": str(egg.get("posture") or egg.get("reason") or "unknown")})
    secret_env = bool(os.environ.get("EGGSHELL_CSRF_SECRET", "").strip())
    secret_file = (Path(root) / "data" / "runtime" / "eggshell_csrf_secret").is_file()
    checks.append({"id": "eggshell_secret", "label": "CSRF 本机密钥", "ok": secret_env or secret_file, "detail": "env" if secret_env else "file" if secret_file else "missing"})
    verdict_path = Path(root) / "data" / "firewall" / "latest_verdict.json"
    checks.append({"id": "detector_verdict", "label": "探测器判词文件", "ok": verdict_path.is_file(), "detail": "present" if verdict_path.is_file() else "missing"})
    mounted = sorted(
        name for name, val in (runtime_state or {}).items() if isinstance(val, dict) and val.get("mounted") is True
    )
    required_mounts = ("eggshell", "detector", "control_plane", "observability", "honeytrap", "semantic_guard", "deception")
    missing_mounts = [name for name in required_mounts if name not in mounted]
    detail = ", ".join(mounted) or "none"
    if missing_mounts:
        detail += " · missing: " + ", ".join(missing_mounts)
    checks.append({"id": "runtime_mount", "label": "运行态挂载证据", "ok": not missing_mounts, "detail": detail})
    return checks


def _control_status(root: Path | None = None, runtime_state: Mapping[str, Any] | None = None) -> dict[str, Any]:
    base = Path(root) if root is not None else ROOT
    token, source = ensure_admin_token(base)
    available = bool(token)
    checks = _self_checks(base, runtime_state)
    checks.append({"id": "control_token", "label": "控制令牌", "ok": available, "detail": source})
    return {
        "available": available,
        "reason": None if available else f"admin_token_{source}",
        "auth": "bearer_admin_token+short_lived_confirm_token" if source == "env" else "bearer_local_token+short_lived_confirm_token",
        "confirm_ttl_sec": 120,
        "token_source": source if available else "unavailable",
        "recent_actions": _recent_actions(base),
        "checks": checks,
    }


def _authorize(request: Request) -> JSONResponse | None:
    root = _request_root(request)
    runtime_state = getattr(request.app.state, "firewall_runtime_state", {})
    status = _control_status(root, runtime_state)
    if not status["available"]:
        return JSONResponse(status_code=503, content={"detail": status["reason"], "control": status})
    token, _ = ensure_admin_token(root)
    supplied = request.headers.get("authorization", "")
    expected = f"Bearer {token}"
    if not secrets.compare_digest(supplied, expected):
        return JSONResponse(status_code=401, content={"detail": "invalid_admin_token"})
    return None


def _confirm_store(request: Request) -> dict[str, dict[str, Any]]:
    store = getattr(request.app.state, "firewall_confirm_tokens", None)
    if store is None:
        store = {}
        request.app.state.firewall_confirm_tokens = store
    return store


def _normalize_action(payload: Mapping[str, Any]) -> dict[str, Any]:
    action = str(payload.get("action") or "")
    if action not in {"set_weapon", "deploy", "deploy_full", "teardown", "master_off", "clear_master_signal", "reset_defaults"}:
        raise ValueError("unsupported_action")
    normalized: dict[str, Any] = {"action": action}
    if action == "set_weapon":
        weapon = str(payload.get("weapon") or "")
        if resolve_slot(weapon) is None:
            raise ValueError("unknown_or_retired_weapon")
        normalized.update(weapon=weapon, enabled=payload.get("enabled") is True)
    return normalized


@router.get("/situation")
def situation(request: Request):
    root = Path(request.app.state.firewall_root) if getattr(request.app.state, "firewall_root", None) else ROOT
    runtime_state = getattr(request.app.state, "firewall_runtime_state", {})
    return build_situation(root, runtime_state)


@router.get("/control/status")
def control_status(request: Request):
    runtime_state = getattr(request.app.state, "firewall_runtime_state", {})
    return _control_status(_request_root(request), runtime_state)


@router.post("/control/confirm")
def control_confirm(request: Request, payload: dict[str, Any]):
    denied = _authorize(request)
    if denied:
        return denied
    try:
        normalized = _normalize_action(payload)
    except ValueError as exc:
        return JSONResponse(status_code=422, content={"detail": str(exc)})
    token = secrets.token_urlsafe(32)
    _confirm_store(request)[token] = {"payload": normalized, "expires_at": time.time() + 120}
    return {"confirm_token": token, "expires_in": 120, "action": normalized}


@router.post("/control/apply")
def control_apply(request: Request, payload: dict[str, Any]):
    denied = _authorize(request)
    if denied:
        return denied
    try:
        normalized = _normalize_action(payload)
    except ValueError as exc:
        return JSONResponse(status_code=422, content={"detail": str(exc)})
    token = str(payload.get("confirm_token") or "")
    entry = _confirm_store(request).get(token)
    if not entry:
        return JSONResponse(status_code=409, content={"detail": "confirm_token_missing_or_consumed"})
    if entry["expires_at"] < time.time():
        _confirm_store(request).pop(token, None)
        return JSONResponse(status_code=409, content={"detail": "confirm_token_expired"})
    if entry["payload"] != normalized:
        return JSONResponse(status_code=409, content={"detail": "confirm_token_action_mismatch"})
    _confirm_store(request).pop(token, None)

    from scripts.firewall import arsenal_toggle

    action = normalized["action"]
    if action == "set_weapon":
        rc, message = arsenal_toggle.apply_set_weapon(
            normalized["weapon"], normalized["enabled"], i_am_king=True, source="api"
        )
        return JSONResponse(status_code=200 if rc == 0 else 409, content={"ok": rc == 0, "message": message})
    if action == "deploy":
        rc, message, _ = arsenal_toggle.apply_deploy(i_am_king=True, include_live_required=False, source="api")
    elif action == "deploy_full":
        rc, message, _ = arsenal_toggle.apply_deploy_full(i_am_king=True, i_am_king_full=True, source="api")
    elif action == "teardown":
        rc, message, _ = arsenal_toggle.apply_teardown(source="api")
    elif action == "master_off":
        rc, message = arsenal_toggle.apply_master_off(source="api")
    elif action == "reset_defaults":
        rc, message = arsenal_toggle.apply_reset_defaults(source="api")
    else:
        arsenal_toggle.set_master_signal(False)
        rc, message = 0, "master_off signal cleared"
    return JSONResponse(status_code=200 if rc == 0 else 409, content={"ok": rc == 0, "message": message})


__siqqis_core_manifest__ = {
    "dimension": "governance",
    "capabilities": [
        {
            "id": "offensive_firewall",
            "type": "module",
            "tier": "core",
            "file": "siqqis_core/src/siqqis_core/api/firewall_router.py",
            "health_probe": {"method": "file_exists", "target": "siqqis_core/src/siqqis_core/api/firewall_router.py"},
            "upstream": [
                "scripts/firewall/king_console_firewall_mount.py",
                "siqqis_core/src/siqqis_core/api/siqqis_router.py",
            ],
            "downstream": ["siqqis_core/admin_ui/js/panels/chain_firewall.js"],
            "related_routes": [
                "/api/siqqis/firewall/situation",
                "/api/siqqis/firewall/control/status",
                "/api/siqqis/firewall/control/confirm",
                "/api/siqqis/firewall/control/apply",
            ],
            "observability_surface": {
                "siqqis_panel": "firewall",
                "api_endpoint": "/api/siqqis/firewall/situation",
            },
            "notes": "八域五态公共态势与管理员确认式控制面；8099/8888 共用。",
        }
    ],
}
