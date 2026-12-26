"""guardian 共享工具层 — ADR-0192 拆分产物。

常量 + 工具函数，供 guardian_loop.py 与各 _steps_*.py 子模块共用。
打破循环依赖：step 模块 → common（单向），loop → step 模块（单向）。
"""

from __future__ import annotations

from utils.storage_roots import get_king_evolution_root as _KER  # P3 拆桥
import datetime as _dt
import io
import json
import os
import subprocess
import sys
import pathlib
import urllib.error
import urllib.request

try:
    import yaml  # type: ignore
except ImportError:
    yaml = None  # type: ignore

from pathlib import Path
from typing import Any

# ── subprocess 静默包装 ─────────────────────────────────────────────────────
_SUBPROC_NO_WINDOW: int = 0x08000000 if os.name == "nt" else 0


def _silent_run(args, **kwargs):
    """subprocess.run 静默包装：自动注入 CREATE_NO_WINDOW。"""
    if os.name == "nt":
        cf = kwargs.pop("creationflags", 0) | _SUBPROC_NO_WINDOW
        kwargs["creationflags"] = cf
    return subprocess.run(args, **kwargs)


# ── 路径常量 ────────────────────────────────────────────────────────────────
_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

CONFIG_PATH = _ROOT / "config" / "guardian" / "guardian.yaml"
GUARDIAN_DATA = _ROOT / "data" / "guardian"
HEARTBEAT_FILE = GUARDIAN_DATA / "heartbeat.jsonl"
BREATHING_FILE = GUARDIAN_DATA / "breathing.jsonl"
_LLM_RUNTIME_HEALTH_FILE = _KER() / "llm_runtime_health.json"
ADVISORY_FILE = GUARDIAN_DATA / "advisory.md"
TICK_DIR = GUARDIAN_DATA / "ticks"
EMOTION_DIR = _ROOT / "data" / "kal_inner_life"

OFF_FLAG_PATH_DEFAULT = _ROOT / "data" / "control" / "guardian_off.flag"
MASTER_OFF_ENV = "SIQQIS_GUARDIAN"
MASTER_OFF_VALUES = {"off", "0", "false", "no", "disabled"}

_LINEAGE_SNAPSHOT_STATE_FILE = GUARDIAN_DATA / "lineage_snapshot_state.json"

# ── 时间工具 ────────────────────────────────────────────────────────────────


def _now_utc() -> _dt.datetime:
    return _dt.datetime.now(_dt.timezone.utc)


def _now_iso() -> str:
    return _now_utc().isoformat().replace("+00:00", "Z")


# ── IO 工具 ─────────────────────────────────────────────────────────────────


def _append_jsonl(path: Path, entry: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


# ── 配置工具 ────────────────────────────────────────────────────────────────


def _load_config() -> dict[str, Any]:
    if yaml is None:
        return {}
    if not CONFIG_PATH.exists():
        return {}
    try:
        return yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def _should_stop(cfg: dict[str, Any]) -> tuple[bool, str]:
    kill = cfg.get("kill_switch") or {}
    flag_path = _ROOT / (kill.get("flag_path") or OFF_FLAG_PATH_DEFAULT.relative_to(_ROOT))
    if Path(flag_path).exists():
        return True, f"kill_flag({flag_path})"
    env_key = kill.get("master_off_env") or MASTER_OFF_ENV
    env_vals = set((kill.get("master_off_values") or list(MASTER_OFF_VALUES)))
    env_val = os.environ.get(env_key, "").strip().lower()
    if env_val in env_vals:
        return True, f"env({env_key}={env_val})"
    return False, ""


def _is_low_power(cfg: dict[str, Any], forced: bool) -> bool:
    if forced:
        return True
    hours = (cfg.get("heartbeat") or {}).get("low_power_hours_local") or []
    try:
        h = _dt.datetime.now().hour
    except Exception:
        return False
    for item in hours:
        if isinstance(item, (list, tuple)) and len(item) == 2:
            a, b = item
            if a <= b:
                if a <= h <= b:
                    return True
            else:
                if h >= a or h <= b:
                    return True
        else:
            if h == item:
                return True
    return False


# ── 网络工具 ────────────────────────────────────────────────────────────────


def _read_llm_runtime_health_compact() -> dict[str, Any]:
    """读取小脑/LLM 运行时健康快照（零 import · 纯 JSON）。"""
    path = _LLM_RUNTIME_HEALTH_FILE
    if not path.exists():
        return {"present": False}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        return {"present": False, "read_error": str(e)[:120]}
    if not isinstance(raw, dict):
        return {"present": False, "read_error": "not_object"}
    return {
        "present": True,
        "status": raw.get("status"),
        "reason": raw.get("reason"),
        "model": (raw.get("model") or "")[:80],
        "timestamp": (raw.get("timestamp") or "")[:40],
        "detail_tail": (raw.get("detail") or "")[:120],
    }


def _chat_completions_endpoint(base: str) -> str:
    raw = (base or "").strip().rstrip("/")
    if not raw:
        return ""
    if "/chat/completions" in raw or "/responses" in raw or "/images/" in raw or "/contents/" in raw:
        return raw
    if raw.endswith("/msv1"):
        return f"{raw[:-5]}/v1/chat/completions"
    if raw.endswith("/v1") or "/v1/" in raw:
        return f"{raw}/chat/completions"
    return f"{raw}/v1/chat/completions"


_DIRECT_URL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _urlopen_direct(req: urllib.request.Request, *, timeout: float):
    """Open guardian-owned model calls without inheriting Windows/Cursor proxy settings."""
    return _DIRECT_URL_OPENER.open(req, timeout=timeout)


def _resolve_remote_heartbeat_target(config_id: str) -> dict[str, Any]:
    """从 API 配置中心解析远端保活目标；严禁从代码或环境变量兜底密钥。"""
    cid = (config_id or "").strip()
    if not cid:
        return {"ok": False, "reason": "config_id_missing"}
    try:
        from api_gateway.config import get_config_manager

        cm = get_config_manager()
        cfg = cm.get_config(cid)
        if not cfg:
            return {"ok": False, "reason": "config_not_found", "config_id": cid}
        creds = cm.resolve_credentials(cid)
        endpoint = (str(creds.get("endpoint") or "") or str(getattr(cfg, "endpoint", "") or "")).strip()
        api_key = (
            str(creds.get("api_key") or "") or str(creds.get("bearer") or "") or str(creds.get("token") or "")
        ).strip()
        model = (str(creds.get("model_id") or "") or str(getattr(cfg, "default_model", "") or "") or cid).strip()
        if not endpoint:
            return {"ok": False, "reason": "endpoint_missing", "config_id": cid}
        if not api_key:
            return {"ok": False, "reason": "credentials_missing", "config_id": cid}
        return {
            "ok": True,
            "config_id": cid,
            "endpoint": _chat_completions_endpoint(endpoint),
            "api_key": api_key,
            "model": model,
            "provider_id": str(getattr(cfg, "provider_id", "") or ""),
        }
    except Exception as e:
        return {"ok": False, "reason": "config_resolve_error", "config_id": cid, "error": str(e)[:160]}


# ── git / lineage 辅助 ──────────────────────────────────────────────────────


def _git_head_summary() -> str | None:
    try:
        r = _silent_run(
            ["git", "log", "-1", "--pretty=format:%h %s (%an, %cr)"],
            capture_output=True,
            text=True,
            cwd=str(_ROOT),
            timeout=5,
        )
        if r.returncode == 0:
            return (r.stdout or "").strip() or None
    except Exception:
        pass
    return None


def _extract_king_pending(max_entries: int = 5) -> list[str]:
    """从最近 lineage snapshot 抽取 pending_king_decisions。"""
    import glob as _glob

    snaps = sorted(
        _glob.glob(str(_ROOT / "data" / "guardian" / "lineage_snap_*.json")),
        reverse=True,
    )
    if not snaps:
        return []
    try:
        data = json.loads(Path(snaps[0]).read_text(encoding="utf-8"))
    except Exception:
        return []
    items = data.get("pending_king_decisions") or []
    out: list[str] = []
    for item in items[:max_entries]:
        if isinstance(item, dict):
            out.append(f"{item.get('id', '?')}: {(item.get('question') or '')[:100]}")
        else:
            out.append(str(item)[:120])
    return out


def _write_tick_record(ctx: dict[str, Any], record: dict[str, Any]) -> Path:
    TICK_DIR.mkdir(parents=True, exist_ok=True)
    p = TICK_DIR / f"tick_{ctx['tick_no']:06d}.json"
    p.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return p
