"""
智能体路由器 — 状态持久化 + 辅助函数。
从 agent_router.py 拆出。提供 state/log 读写 + session/system_state 辅助。

修改前置条件:
- 理解 `active_agents` 与 `current_agent` 的兼容关系
- 理解 `DWS_SESSION` 是当前窗口唯一可靠主权标识

修改约束:
- Wave 0 仅补状态可观测字段，不能改变 route/return 语义
- `session_views` 只能由当前状态派生，不能成为新的决策真相源
"""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent

try:
    if str(BASE_DIR) not in sys.path:
        sys.path.insert(0, str(BASE_DIR))
    from utils.env_bootstrap import bootstrap as _bootstrap

    _bootstrap(verbose=False)
    from utils.storage_roots import get_data_root as _gdr, get_session_runtime_root as _gsrr

    _DATA_ROOT = _gdr()
    _SESSION_RUNTIME_ROOT = _gsrr()
except Exception:
    _DATA_ROOT = BASE_DIR / "data"
    _SESSION_RUNTIME_ROOT = BASE_DIR / "data" / "session_runtime"

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
STATE_FILE = _DATA_ROOT / "king_evolution" / "agent_routing_state.json"
SESSION_STATE_DIR = _DATA_ROOT / "king_evolution" / "sessions"
STATE_LOCK_FILE = _DATA_ROOT / "king_evolution" / "agent_routing_state.lock"
LOG_FILE = _DATA_ROOT / "king_evolution" / "agent_routing_log.jsonl"
SESSION_MEMORY_DIR = _DATA_ROOT / "session_memory"
SESSION_RUNTIME_DIR = _SESSION_RUNTIME_ROOT
SYSTEM_STATE_FILE = _DATA_ROOT / "agent_inbox" / "system_state.json"

# ── 宿主检测 (Host Detection) ────────────────────────
# SIQQIS_HOST: "cursor" | "qoder" | "dsh" | 其他
# 优先级: SIQQIS_HOST 显式设置 > 自动检测 > 默认 "cursor"
# 自动检测信号:
#   DSH_SESSION_ID — DeepSeek Harness 注入每个 shell（必须先于 .qoder 目录检查，否则 dsh 会被误判为 qoder）
#   QODERCNCLI_INTEGRATION_MODE — Qoder 独有；.qoder/ 目录 — Qoder 兜底
from utils.host_identity import detect_host

HOST = detect_host(repo_root=BASE_DIR)


def _detect_host() -> str:
    """返回当前宿主标识。"""
    return HOST


# ── 宿主感知路径 (Host-aware paths) ───────────────────
# cursor → .cursor/skills, docs/_cursor_session
# qoder  → .qoder/skills,  data/session_runtime/qoder_sessions
# dsh    → .cursor/skills (复用同一套专工 SKILL.md), data/session_runtime/dsh_sessions
if HOST == "qoder":
    SESSION_DIR = SESSION_RUNTIME_DIR / "qoder_sessions"
    SKILLS_DIR = BASE_DIR / ".qoder" / "skills"
elif HOST == "dsh":
    SESSION_DIR = SESSION_RUNTIME_DIR / "dsh_sessions"
    SKILLS_DIR = BASE_DIR / ".cursor" / "skills"
elif HOST == "codex":
    SESSION_DIR = SESSION_RUNTIME_DIR / "codex_sessions"
    SKILLS_DIR = BASE_DIR / ".cursor" / "skills"
else:
    SESSION_DIR = BASE_DIR / "docs" / "_cursor_session"
    SKILLS_DIR = BASE_DIR / ".cursor" / "skills"

DEFAULT_STATE_FILE = _DATA_ROOT / "king_evolution" / "agent_routing_state.json"
DEFAULT_SESSION_STATE_DIR = _DATA_ROOT / "king_evolution" / "sessions"
SESSION_CLEANUP_STAMP_FILE = _DATA_ROOT / "king_evolution" / "session_cleanup.stamp"
_READ_STATE_CACHE: dict[str, dict] = {}
_SESSION_SCOPE_CACHE: dict[str, dict] = {}
_GATE_HINT_TTL_SECONDS = 600
_STALE_SESSION_HEARTBEAT_SECONDS = 30 * 60  # 30min，适配视频生成等长任务

# ── 会话主权 (Session Ownership) ─────────────────────
SESSION_ENV_VAR = "DWS_SESSION"
WINDOW_TOKEN_ENV_VAR = "DWS_WINDOW_TOKEN"  # 唯一窗口令牌，每窗不同，用于浏览器 MCP 隔离


def _infer_session_id_from_workspace() -> str | None:
    try:
        branch = get_git_branch()
        if branch and "/" in branch:
            role, sid = branch.split("/", 1)
            if role in {"worker", "integrator"} and sid.strip():
                return sid.strip()
    except Exception:
        pass
    try:
        worktree_root = get_git_worktree_root()
        if worktree_root:
            path = Path(worktree_root)
            if path.parent.name == ".worktrees" and path.name.strip():
                return path.name.strip()
    except Exception:
        pass
    return None


def get_session_id() -> str:
    """Get session ID from shell env var, or generate a new one.

    Cursor Shell tool persists env vars across tool calls within one conversation.
    The LLM must run ``$env:DWS_SESSION = '<id>'`` in the shell after the first
    gate call (gate outputs session_init with the command). This is the ONLY
    reliable cross-call identifier on Windows where os.getppid() varies per call.

    Qoder Shell does NOT persist env vars across tool calls.
    **已移除共享文件 fallback**：``current_qoder_session`` 是多窗口共享文件，
    直接读取会导致新窗口串到其他窗口的会话。Qoder 正确流程：
    首次 gate 不带 SID → 系统分配新 session → gate 返回 env_cmd →
    LLM 执行 env_cmd 设置 DWS_SESSION → 后续调用通过 env 获取 SID。

    **多窗口 / 无 Git Worker Worktree**：关闭 per-session worktree 后，通常无法从
    ``worker/<sid>`` 或 ``.worktrees/<sid>`` 推断会话；若未设置 ``DWS_SESSION``，
    会退回随机短 id，导致「每窗看起来不是独立会话」。多窗并行时每窗必须各自执行
    ``session_init.env_cmd`` 固定本窗 ``DWS_SESSION``。
    """
    # W0：窗口身份桥优先（mode=host 才返回 bucket；shadow/legacy 返回 None → 保持旧行为）
    try:
        from scripts.agent.host_window import state_session_id

        host_bucket = state_session_id()
        if host_bucket:
            return host_bucket
    except Exception:
        pass
    sid = os.environ.get(SESSION_ENV_VAR)
    if sid:
        return sid
    # 不再从共享文件读取——多窗口并行时 current_qoder_session 存的是
    # 最后写入的窗口 SID，直接读会导致串会话。
    # 文件写入仍保留在 agent_router_stdout.py 中，仅供调试查看。
    inferred = _infer_session_id_from_workspace()
    if inferred:
        return inferred
    return str(uuid.uuid4())[:8]


def make_window_token() -> str:
    """Generate a unique window token for browser MCP cross-window isolation.

    Each Qoder window/conversation gets a different token even if they share
    the same DWS_SESSION (e.g., after conversation continuation/compaction).
    The token is stored in ``DWS_WINDOW_TOKEN`` env var and validated by
    ``browser-lease-guard.py`` hook against the pool's ``window_token`` field.
    """
    return uuid.uuid4().hex[:12]


def _extract_session_id_from_hint(hint: dict | None) -> str | None:
    if not isinstance(hint, dict):
        return None
    sid = str(hint.get("session_id") or "").strip()
    if not sid:
        return None
    recorded_at = str(hint.get("recorded_at") or "").strip()
    if not recorded_at:
        return sid
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(recorded_at.replace("Z", "+00:00"))).total_seconds()
    except (TypeError, ValueError, OSError):
        return sid
    if age <= _GATE_HINT_TTL_SECONDS:
        return sid
    return None


def _resolve_state_session_id(
    state: dict | None = None,
    *,
    allow_hint: bool = False,
    allow_observed_sessions: bool = False,
    allow_workspace_inference: bool = True,
) -> str | None:
    env_sid = str(os.environ.get(SESSION_ENV_VAR) or "").strip()
    if env_sid:
        return env_sid

    state = state or {}
    session_scope = state.get("session_scope") or {}
    scope_sid = str(session_scope.get("session_id") or "").strip()
    if scope_sid:
        return scope_sid

    if allow_hint:
        hint_sid = _extract_session_id_from_hint(state.get("last_gate_session_hint"))
        if hint_sid:
            return hint_sid

    if allow_observed_sessions:
        session_views = state.get("session_views") or {}
        if isinstance(session_views, dict):
            non_unknown = [
                str(sid).strip() for sid in session_views.keys() if str(sid).strip() and str(sid).strip() != "unknown"
            ]
            unique_views = list(dict.fromkeys(non_unknown))
            if len(unique_views) == 1:
                return unique_views[0]

        owners = [
            str(entry.get("owner_session") or "").strip()
            for entry in (state.get("active_agents") or [])
            if str(entry.get("owner_session") or "").strip()
        ]
        unique_owners = list(dict.fromkeys(owners))
        if len(unique_owners) == 1:
            return unique_owners[0]

    if allow_workspace_inference:
        inferred = _infer_session_id_from_workspace()
        if inferred:
            return inferred
    return None


def cleanup_stale_sessions(*, force: bool = True, session_id: str | None = None) -> int:
    """Prune stale active entries from persisted session shards.

    With ``session_id`` (caller-scoped):
        Only clean the one session shard belonging to the caller.  The global
        ``STATE_FILE`` aggregate is left untouched — it is a read-time cache
        rebuilt by ``read_state()`` from the per-session truth files.  This
        eliminates cross-window write contention when multiple Cursor windows
        close sessions concurrently.

    Without ``session_id`` (daemon / maintenance path):
        Scan all persisted session shards, prune each, and rebuild the global
        aggregate into ``STATE_FILE`` for offline/low-frequency cleanup.
    """
    if not force:
        try:
            SESSION_CLEANUP_STAMP_FILE.parent.mkdir(parents=True, exist_ok=True)
            SESSION_CLEANUP_STAMP_FILE.write_text(datetime.now(timezone.utc).isoformat(), encoding="utf-8")
        except OSError:
            pass
        return 0
    if not SESSION_STATE_DIR.exists():
        return 0

    # ── per-session fast path (多窗口并发安全) ──
    if session_id:
        session_file = get_session_state_file(session_id)
        state = _safe_read_json(session_file)
        if not state:
            return 0
        state["session_id"] = session_id
        _normalize_active_agents(state, default_owner_session=session_id)
        pruned = _prune_stale_active_entries(state, session_id=session_id)
        if not pruned:
            return 0
        session_state = _extract_session_state(state, session_id)
        session_state["session_views"] = {
            session_id: state.get("session_views", {}).get(session_id, {}),
        }
        _atomic_write_json(session_file, session_state)
        # 不写 STATE_FILE：全局聚合是读时推导缓存，不在此处重建，避免多窗竞态。
        _invalidate_read_state_cache()
        return pruned

    # ── full-scan path (daemon / maintenance) ──
    removed = 0
    touched = False
    for session_file in sorted(SESSION_STATE_DIR.glob("*.json")):
        state = _safe_read_json(session_file)
        if not state:
            continue
        sid = str(state.get("session_id") or session_file.stem)
        state["session_id"] = sid
        _normalize_active_agents(state, default_owner_session=sid)
        pruned = _prune_stale_active_entries(state, session_id=sid)
        if pruned:
            session_state = _extract_session_state(state, sid)
            session_state["session_views"] = {
                sid: state.get("session_views", {}).get(sid, {}),
            }
            _atomic_write_json(session_file, session_state)
            removed += pruned
            touched = True
    if touched:
        aggregate = _build_aggregate_state(current_session_id=None)
        _atomic_write_json(STATE_FILE, aggregate)
        _invalidate_read_state_cache()
    return removed


def _parse_session_entry_age_seconds(entry: dict) -> float | None:
    hb = str(entry.get("last_heartbeat") or entry.get("routed_at") or "").strip()
    if not hb:
        return None
    try:
        last_dt = datetime.fromisoformat(hb.replace("Z", "+00:00"))
    except (TypeError, ValueError, OSError):
        return None
    return (datetime.now(timezone.utc) - last_dt).total_seconds()


def _refresh_session_focus_fields(state: dict, session_id: str | None = None) -> None:
    state["session_views"] = _derive_session_views(state)
    if not session_id:
        return
    focus_view = state["session_views"].get(session_id, {})
    current_activation_id = focus_view.get("current_activation_id")
    if not current_activation_id:
        state["current_agent"] = None
        state["routed_at"] = None
        state["trace_id"] = None
        return
    for entry in state.get("active_agents", []):
        if entry.get("activation_id") == current_activation_id:
            state["current_agent"] = entry.get("id") or entry.get("agent_id")
            state["routed_at"] = entry.get("routed_at")
            state["trace_id"] = entry.get("trace_id")
            return


def _prune_stale_active_entries(state: dict, session_id: str | None = None) -> int:
    active_agents = list(state.get("active_agents") or [])
    if not active_agents:
        return 0
    kept_agents = []
    removed_activation_ids: set[str] = set()
    removed = 0
    for entry in active_agents:
        age_s = _parse_session_entry_age_seconds(entry)
        if age_s is not None and age_s > _STALE_SESSION_HEARTBEAT_SECONDS:
            removed += 1
            activation_id = str(entry.get("activation_id") or "").strip()
            if activation_id:
                removed_activation_ids.add(activation_id)
            continue
        kept_agents.append(entry)
    if not removed:
        return 0
    state["active_agents"] = kept_agents
    packets = state.get("activation_packets")
    if isinstance(packets, dict) and removed_activation_ids:
        state["activation_packets"] = {
            activation_id: packet
            for activation_id, packet in packets.items()
            if activation_id not in removed_activation_ids
        }
    _refresh_session_focus_fields(state, session_id=session_id)
    return removed


# ── 状态读写 ─────────────────────────────────────────
def _empty_state() -> dict:
    return {
        "current_agent": None,
        "routed_at": None,
        "active_agents": [],
        "history": [],
        "session_views": {},
        "activation_packets": {},
        "terminal_activations": {},
        "emotion_runtime": {
            "subjects": {},
            "latest_events": [],
            "updated_at": "",
        },
        "long_chain_state": {},
        "control_plane": {
            "current_host": HOST,
            "previous_host": None,
            "control_mode": "exclusive",
            "control_owner": None,
            "fallback_level": "none",
            "fallback_pending": False,
            "history": [],
        },
    }


def _new_activation_id() -> str:
    return f"act-{uuid.uuid4().hex[:8]}"


def _new_trace_id() -> str:
    return uuid.uuid4().hex[:8]


def _read_json_with_tail_trim(path: Path) -> dict | None:
    """
    Try to parse JSON; on UTF-8/JSON decode errors caused by UNC tmp-replace
    tail corruption, attempt byte-level tail trim back to last legal `}` and
    re-parse. Returns None on failure.

    Background: SYSTEM_SELF_HEAL_SOP §七.H · v0.7 hardening.
    """
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    for encoding in ("utf-8",):
        try:
            data = json.loads(raw.decode(encoding))
            return data if isinstance(data, dict) else None
        except (json.JSONDecodeError, UnicodeDecodeError):
            pass
    # tail trim strategy: find last b"}" in bytes; cut there + 1; retry
    last = raw.rfind(b"}")
    if last <= 0:
        return None
    for cut in (last + 1, last, last - 1):
        if cut <= 0:
            continue
        try:
            data = json.loads(raw[:cut].decode("utf-8", errors="replace"))
            return data if isinstance(data, dict) else None
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
    return None


def _safe_read_json(path: Path) -> dict | None:
    """
    Read JSON dict from `path`; robust to UNC tmp-replace corruption.

    Strategy (SYSTEM_SELF_HEAL_SOP §七.H v0.7):
      1) try plain utf-8 JSON parse
      2) try tail-trim parse (recover from sub-KB tail corruption)
      3) try sibling `.bak` (auto-backup written by _atomic_write_json)
      4) return None (caller may treat as empty state)
    """
    data = _read_json_with_tail_trim(path)
    if data is not None:
        return data
    bak = path.with_suffix(path.suffix + ".bak")
    if bak.exists():
        data = _read_json_with_tail_trim(bak)
        if data is not None:
            return data
    return None


def _atomic_write_json(path: Path, payload: dict) -> None:
    """
    Atomic write with retry + auto .bak (SYSTEM_SELF_HEAL_SOP §七.H v0.7).

    Why retry: on UNC shares Windows `os.replace` can race with peer file
    handles (WinError 32 "another program is using this file"). Single-shot
    replace leaves a half-written .tmp and corrupts next read. We retry with
    exponential backoff; on final failure we log a warning but do not raise
    (state write remains best-effort; truth is preserved in returnee notes).

    .bak side-effect: after each successful replace, copy current path → .bak
    so `_safe_read_json` has a recent-known-good fallback.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    delays = (0.025, 0.05, 0.1, 0.2, 0.4)
    last_err: Exception | None = None
    for i, delay in enumerate((0.0,) + delays):
        if delay:
            time.sleep(delay)
        try:
            tmp.replace(path)
            last_err = None
            break
        except (PermissionError, OSError) as e:
            last_err = e
    if last_err is not None:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        import warnings

        warnings.warn(
            f"[agent_router_state] _atomic_write_json: replace failed after retries "
            f"(path={path.name} err={last_err!r}); state write skipped (best-effort)",
            RuntimeWarning,
            stacklevel=2,
        )
        return
    # best-effort .bak for next reader's fallback
    try:
        bak = path.with_suffix(path.suffix + ".bak")
        bak.write_bytes(path.read_bytes())
    except OSError:
        pass
    
    # ADR-0165 P2: dual-write hot local for small-file candidates (router state, governance check)
    try:
        from utils.storage_roots import get_hot_data_root
        _hot = get_hot_data_root()
        _rel = str(path).replace(str(_DATA_ROOT), "data", 1) if str(path).startswith(str(_DATA_ROOT)) else ("data/" + path.name)
        _hot_path = _hot / _rel
        _hot_path.parent.mkdir(parents=True, exist_ok=True)
        _hot_path.write_bytes(path.read_bytes())
    except (OSError, ValueError):
        pass


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


@contextmanager
def _state_write_lock(timeout_s: float = 5.0, poll_s: float = 0.05):
    """Serialize aggregate state refresh to avoid cross-session last-writer-wins."""
    STATE_LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd = None
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            fd = os.open(str(STATE_LOCK_FILE), os.O_CREAT | os.O_EXCL | os.O_RDWR)
            os.write(fd, f"{os.getpid()} {datetime.now(timezone.utc).isoformat()}".encode("utf-8"))
            break
        except FileExistsError:
            try:
                raw = STATE_LOCK_FILE.read_text(encoding="utf-8", errors="replace").strip()
                parts = raw.split()
                lock_pid = int(parts[0]) if parts else 0
                lock_age = time.time() - STATE_LOCK_FILE.stat().st_mtime
                if lock_pid and lock_age > 30 and not _pid_alive(lock_pid):
                    STATE_LOCK_FILE.unlink(missing_ok=True)
                    continue
            except Exception:
                pass
            if time.monotonic() >= deadline:
                break
            time.sleep(poll_s)
    try:
        yield fd is not None
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
            try:
                STATE_LOCK_FILE.unlink(missing_ok=True)
            except OSError:
                pass


def get_git_branch() -> str | None:
    try:
        return (
            subprocess.check_output(
                ["git", "branch", "--show-current"],
                cwd=str(BASE_DIR),
                text=True,
                stderr=subprocess.DEVNULL,
                creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
            ).strip()
            or None
        )
    except Exception:
        return None


def get_git_worktree_root() -> str | None:
    try:
        return (
            subprocess.check_output(
                ["git", "rev-parse", "--show-toplevel"],
                cwd=str(BASE_DIR),
                text=True,
                stderr=subprocess.DEVNULL,
                creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
            ).strip()
            or None
        )
    except Exception:
        return None


def get_session_scope(session_id: str | None = None) -> dict:
    sid = session_id or get_session_id()
    cached = _SESSION_SCOPE_CACHE.get(sid)
    if cached is not None:
        return dict(cached)
    current_branch = get_git_branch()
    current_worktree_root = get_git_worktree_root() or str(BASE_DIR)
    current_worktree_name = Path(current_worktree_root).name
    branch = current_branch
    worktree_root = current_worktree_root
    worktree_name = current_worktree_name
    try:
        from scripts.agent.session_workspace_manager import get_status

        workspace_status = get_status(sid)
    except Exception:
        workspace_status = None
    expected_branch = (workspace_status or {}).get("branch") or current_branch
    expected_worktree_root = (workspace_status or {}).get("worktree") or current_worktree_root
    expected_worktree_name = Path(expected_worktree_root).name if expected_worktree_root else current_worktree_name
    result = {
        "session_id": sid,
        "git_branch": branch,
        "git_worktree_root": worktree_root,
        "git_worktree_name": worktree_name,
        "current_git_branch": current_branch,
        "current_git_worktree_root": current_worktree_root,
        "current_git_worktree_name": current_worktree_name,
        "expected_git_branch": expected_branch,
        "expected_git_worktree_root": expected_worktree_root,
        "expected_git_worktree_name": expected_worktree_name,
        "workspace_status": workspace_status,
    }
    _SESSION_SCOPE_CACHE[sid] = dict(result)
    return result


def get_session_state_file(session_id: str | None = None) -> Path:
    sid = session_id or get_session_id()
    return SESSION_STATE_DIR / f"{sid}.json"


def get_session_runtime_dir(session_id: str | None = None) -> Path:
    sid = session_id or get_session_id()
    return SESSION_RUNTIME_DIR / sid


def get_session_detail_path(kind: str, session_id: str | None = None, trace_id: str | None = None) -> Path:
    runtime_dir = get_session_runtime_dir(session_id)
    runtime_dir.mkdir(parents=True, exist_ok=True)
    trace_suffix = f"-{trace_id[:8]}" if trace_id else ""
    return runtime_dir / f"{kind}{trace_suffix}.json"


def get_session_memory_file(session_id: str | None = None, current_date: str | None = None) -> Path:
    sid = session_id or get_session_id()
    day = current_date or datetime.now().strftime("%Y-%m-%d")
    return SESSION_MEMORY_DIR / sid / f"{day}.md"


def get_cursor_session_file(current_date: str | None = None) -> Path:
    day = current_date or datetime.now().strftime("%Y-%m-%d")
    return SESSION_DIR / f"{day}.md"


def _load_legacy_state() -> dict | None:
    state = _safe_read_json(STATE_FILE)
    if not state:
        return None
    _normalize_active_agents(state, default_owner_session=os.environ.get(SESSION_ENV_VAR))
    state["session_views"] = _derive_session_views(state)
    if "activation_packets" not in state:
        state["activation_packets"] = {}
    if "terminal_activations" not in state:
        state["terminal_activations"] = {}
    if "emotion_runtime" not in state:
        state["emotion_runtime"] = _empty_state()["emotion_runtime"]
    if "control_plane" not in state:
        state["control_plane"] = _empty_state()["control_plane"]
    return state


def _load_session_states() -> dict[str, dict]:
    states: dict[str, dict] = {}
    if not SESSION_STATE_DIR.exists():
        return states
    for session_file in sorted(SESSION_STATE_DIR.glob("*.json")):
        state = _safe_read_json(session_file)
        if not state:
            continue
        session_id = str(state.get("session_id") or session_file.stem)
        state["session_id"] = session_id
        _normalize_active_agents(state, default_owner_session=session_id)
        state["session_views"] = _derive_session_views(state)
        if "activation_packets" not in state:
            state["activation_packets"] = {}
        if "emotion_runtime" not in state:
            state["emotion_runtime"] = _empty_state()["emotion_runtime"]
        if "control_plane" not in state:
            state["control_plane"] = _empty_state()["control_plane"]
        states[session_id] = state
    return states


def _read_state_cache_key(current_session_id: str | None, use_session_shards: bool) -> str:
    return f"{int(use_session_shards)}|{current_session_id or ''}|" f"{STATE_FILE}|{SESSION_STATE_DIR}"


def _invalidate_read_state_cache() -> None:
    _READ_STATE_CACHE.clear()


def _invalidate_session_scope_cache(session_id: str | None = None) -> None:
    if session_id:
        _SESSION_SCOPE_CACHE.pop(session_id, None)
        return
    _SESSION_SCOPE_CACHE.clear()


def _merge_state_slice(target: dict, state_slice: dict, session_id: str | None = None) -> None:
    target.setdefault("active_agents", []).extend(state_slice.get("active_agents", []))
    target.setdefault("activation_packets", {}).update(state_slice.get("activation_packets", {}))
    target.setdefault("terminal_activations", {}).update(state_slice.get("terminal_activations", {}))
    if session_id and state_slice.get("session_id") == session_id:
        if state_slice.get("emotion_runtime") is not None:
            target["emotion_runtime"] = dict(state_slice.get("emotion_runtime") or {})
        target["history"] = list(state_slice.get("history") or [])[-5:]
        if state_slice.get("long_chain_state") is not None:
            target["long_chain_state"] = dict(state_slice.get("long_chain_state") or {})
        if state_slice.get("control_plane"):
            target["control_plane"] = state_slice.get("control_plane")
        if state_slice.get("governance_pending") is not None:
            target["governance_pending"] = state_slice.get("governance_pending")
        if state_slice.get("session_scope"):
            target["session_scope"] = state_slice.get("session_scope")
        if state_slice.get("git_head_at_route"):
            target["git_head_at_route"] = state_slice.get("git_head_at_route")
        if "task_context" in state_slice:
            target["task_context"] = state_slice.get("task_context")
        hint = state_slice.get("last_gate_session_hint")
        if isinstance(hint, dict) and hint.get("session_id"):
            target["last_gate_session_hint"] = hint


def _pick_newest_gate_hint(session_states: dict[str, dict]) -> dict | None:
    best: dict | None = None
    best_ts: float | None = None
    for state_slice in session_states.values():
        h = state_slice.get("last_gate_session_hint")
        if not isinstance(h, dict) or not h.get("session_id"):
            continue
        at = str(h.get("recorded_at") or "")
        try:
            ts = datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp()
        except (TypeError, ValueError, OSError):
            ts = 0.0
        if best_ts is None or ts >= best_ts:
            best_ts = ts
            best = h
    return best


def _hydrate_aggregate_state(state: dict, current_session_id: str | None = None) -> dict:
    _normalize_active_agents(state, default_owner_session=current_session_id)
    state["session_views"] = _derive_session_views(state)
    if "activation_packets" not in state:
        state["activation_packets"] = {}
    if "emotion_runtime" not in state:
        state["emotion_runtime"] = _empty_state()["emotion_runtime"]
    if "control_plane" not in state:
        state["control_plane"] = _empty_state()["control_plane"]
    if current_session_id:
        focus_view = state["session_views"].get(current_session_id)
        if focus_view is None:
            # R2: This session has no active entries in session_views → zero out
            # focus fields so dirty values from other sessions are not surfaced.
            state["current_agent"] = None
            state["routed_at"] = None
            state["trace_id"] = None
        else:
            focus_trace = focus_view.get("current_trace_id")
            current_activation_id = focus_view.get("current_activation_id")
            if current_activation_id:
                for entry in state.get("active_agents", []):
                    if entry.get("activation_id") == current_activation_id:
                        state["current_agent"] = entry.get("id") or entry.get("agent_id")
                        state["routed_at"] = entry.get("routed_at")
                        break
            if focus_trace:
                state["trace_id"] = focus_trace
    return state


def _merge_current_session_slice(aggregate: dict, session_slice: dict, session_id: str) -> dict:
    if not isinstance(session_slice, dict):
        return aggregate
    if str(session_slice.get("session_id") or session_id) != session_id:
        return aggregate
    active_agents = [
        entry
        for entry in list(aggregate.get("active_agents") or [])
        if str(entry.get("owner_session") or "") != session_id
    ]
    active_agents.extend(list(session_slice.get("active_agents") or []))
    aggregate["active_agents"] = active_agents
    if session_slice.get("history") is not None:
        aggregate["history"] = list(session_slice.get("history") or [])[-5:]
    if session_slice.get("long_chain_state") is not None:
        aggregate["long_chain_state"] = dict(session_slice.get("long_chain_state") or {})
    if session_slice.get("control_plane"):
        aggregate["control_plane"] = dict(session_slice.get("control_plane") or {})
    if session_slice.get("governance_pending") is not None:
        aggregate["governance_pending"] = session_slice.get("governance_pending")
    else:
        # The aggregate file may contain another window's pending governance.
        # A focused session read must project only the current DWS_SESSION.
        aggregate.pop("governance_pending", None)
    if session_slice.get("session_scope"):
        aggregate["session_scope"] = dict(session_slice.get("session_scope") or {})
    if session_slice.get("git_head_at_route"):
        aggregate["git_head_at_route"] = session_slice.get("git_head_at_route")
    if "task_context" in session_slice:
        aggregate["task_context"] = session_slice.get("task_context")
    hint = session_slice.get("last_gate_session_hint")
    if isinstance(hint, dict) and hint.get("session_id"):
        aggregate["last_gate_session_hint"] = hint
    packets = session_slice.get("activation_packets")
    if isinstance(packets, dict) and packets:
        aggregate.setdefault("activation_packets", {}).update(packets)
    return aggregate


def _load_aggregate_state_fast(current_session_id: str | None = None) -> dict | None:
    aggregate = _safe_read_json(STATE_FILE)
    if not aggregate:
        return None
    aggregate = _hydrate_aggregate_state(aggregate, current_session_id=current_session_id)
    if current_session_id:
        session_slice = _safe_read_json(get_session_state_file(current_session_id))
        if session_slice:
            _normalize_active_agents(session_slice, default_owner_session=current_session_id)
            aggregate = _merge_current_session_slice(aggregate, session_slice, current_session_id)
            aggregate = _hydrate_aggregate_state(aggregate, current_session_id=current_session_id)
        else:
            # No shard means this window has no pending governance of its own.
            # Keep other sessions visible in session_views, but do not let their
            # top-level aggregate pending block the focused DWS_SESSION.
            aggregate.pop("governance_pending", None)
    return aggregate


def _build_aggregate_state(current_session_id: str | None = None) -> dict:
    aggregate = _empty_state()
    session_states = _load_session_states()
    legacy_state = _load_legacy_state()

    if legacy_state:
        owned_sessions = set(session_states.keys())
        legacy_agents = [
            entry
            for entry in legacy_state.get("active_agents", [])
            if not entry.get("owner_session") or entry.get("owner_session") not in owned_sessions
        ]
        if legacy_agents:
            aggregate["active_agents"].extend(legacy_agents)
            keep_ids = {entry.get("activation_id") for entry in legacy_agents if entry.get("activation_id")}
            legacy_packets = legacy_state.get("activation_packets") or {}
            for activation_id, packet in legacy_packets.items():
                if activation_id in keep_ids:
                    aggregate["activation_packets"][activation_id] = packet
        if not session_states:
            aggregate["history"] = list(legacy_state.get("history") or [])[-5:]
            if legacy_state.get("long_chain_state") is not None:
                aggregate["long_chain_state"] = dict(legacy_state.get("long_chain_state") or {})
            if legacy_state.get("governance_pending") is not None:
                aggregate["governance_pending"] = legacy_state.get("governance_pending")
            if legacy_state.get("task_context") is not None:
                aggregate["task_context"] = legacy_state.get("task_context")

    for sid, state_slice in session_states.items():
        _merge_state_slice(aggregate, state_slice, session_id=current_session_id)

    if session_states and current_session_id and current_session_id in session_states:
        cur_hint = session_states[current_session_id].get("last_gate_session_hint")
        if isinstance(cur_hint, dict) and cur_hint.get("session_id"):
            aggregate["last_gate_session_hint"] = cur_hint

    _normalize_active_agents(aggregate, default_owner_session=current_session_id)
    # 剪枝陈旧 agent 激活（无心跳 >10min），防止僵尸累积
    _prune_stale_active_entries(aggregate)
    aggregate["session_views"] = _derive_session_views(aggregate)
    if current_session_id:
        focus_view = aggregate["session_views"].get(current_session_id, {})
        focus_trace = focus_view.get("current_trace_id")
        current_activation_id = focus_view.get("current_activation_id")
        if current_activation_id:
            for entry in aggregate.get("active_agents", []):
                if entry.get("activation_id") == current_activation_id:
                    aggregate["current_agent"] = entry.get("id") or entry.get("agent_id")
                    aggregate["routed_at"] = entry.get("routed_at")
                    break
        if focus_trace:
            aggregate["trace_id"] = focus_trace
    return aggregate


def _session_packets_for_state(state: dict, session_id: str) -> dict:
    packets = state.get("activation_packets") or {}
    my_activation_ids = {
        entry.get("activation_id")
        for entry in state.get("active_agents", [])
        if entry.get("owner_session") == session_id and entry.get("activation_id")
    }
    session_packets = {}
    for activation_id, packet in packets.items():
        packet_session = (packet or {}).get("session_id") if isinstance(packet, dict) else None
        if activation_id in my_activation_ids or packet_session == session_id:
            session_packets[activation_id] = packet
    return session_packets


def _extract_session_state(state: dict, session_id: str) -> dict:
    view = (state.get("session_views") or {}).get(session_id, {})
    current_activation_id = view.get("current_activation_id")
    current_entry = None
    if current_activation_id:
        for entry in state.get("active_agents", []):
            if entry.get("activation_id") == current_activation_id:
                current_entry = entry
                break
    if not current_entry:
        for entry in state.get("active_agents", []):
            if entry.get("owner_session") == session_id:
                current_entry = entry
                break
    session_scope = dict(state.get("session_scope") or {})
    session_scope.update(get_session_scope(session_id))
    session_scope["updated_at"] = now()
    out = {
        "session_id": session_id,
        "current_agent": (current_entry or {}).get("id") or (current_entry or {}).get("agent_id"),
        "routed_at": (current_entry or {}).get("routed_at"),
        "trace_id": (current_entry or {}).get("trace_id"),
        "git_head_at_route": (current_entry or {}).get("git_head_at_route") or state.get("git_head_at_route"),
        "active_agents": [
            entry for entry in state.get("active_agents", []) if entry.get("owner_session") == session_id
        ],
        "history": list(state.get("history") or [])[-5:],
        "activation_packets": _session_packets_for_state(state, session_id),
        "terminal_activations": {
            activation_id: entry
            for activation_id, entry in (state.get("terminal_activations") or {}).items()
            if isinstance(entry, dict) and entry.get("owner_session") == session_id
        },
        "long_chain_state": dict(state.get("long_chain_state") or {}),
        "control_plane": dict(state.get("control_plane") or _empty_state()["control_plane"]),
        "governance_pending": state.get("governance_pending"),
        "task_context": state.get("task_context"),
        "session_scope": session_scope,
    }
    hint = state.get("last_gate_session_hint")
    if isinstance(hint, dict) and hint.get("session_id"):
        out["last_gate_session_hint"] = hint
    return out


def _merge_preserved_session_packets(session_state: dict, session_id: str) -> dict:
    """保留当前 session 最近的 returned/handoff 包，避免旧态写回把它们冲掉。"""
    existing = _safe_read_json(get_session_state_file(session_id))
    if not isinstance(existing, dict):
        return session_state
    existing_packets = dict(existing.get("activation_packets") or {})
    if not existing_packets:
        return session_state

    session_packets = dict(session_state.get("activation_packets") or {})
    for activation_id, packet in existing_packets.items():
        if activation_id in session_packets or not isinstance(packet, dict):
            continue
        if str(packet.get("session_id") or "") != session_id:
            continue
        # 仅保留对续接/复盘有价值的 returned 包，避免把普通旧包重新引回 shard。
        if not any(
            key in packet and packet.get(key) not in (None, "", [], {})
            for key in ("return_closure", "handoff_min_pack", "progress_pointer")
        ):
            continue
        session_packets[activation_id] = packet

    if len(session_packets) > 30:
        session_packets = dict(list(session_packets.items())[-30:])
    session_state["activation_packets"] = session_packets
    return session_state


def _normalize_active_agents(state: dict, default_owner_session: str | None = None) -> bool:
    """为活跃智能体条目补齐可观测字段，保持旧状态兼容。"""
    changed = False
    active_agents = state.get("active_agents", [])
    current_agent = state.get("current_agent")
    for index, entry in enumerate(active_agents):
        if not entry.get("activation_id"):
            entry["activation_id"] = _new_activation_id()
            changed = True
        if not entry.get("agent_id"):
            entry["agent_id"] = entry.get("id")
            changed = True
        if not entry.get("trace_id"):
            can_claim_legacy_trace = (
                len(active_agents) == 1
                and (entry.get("agent_id") or entry.get("id")) == current_agent
                and state.get("trace_id")
            )
            entry["trace_id"] = state.get("trace_id") if can_claim_legacy_trace else _new_trace_id()
            changed = True
        if not entry.get("owner_session"):
            can_claim_legacy = (
                default_owner_session
                and len(active_agents) == 1
                and (entry.get("agent_id") or entry.get("id")) == current_agent
            )
            if can_claim_legacy:
                entry["owner_session"] = default_owner_session
                changed = True
        if "parent_activation_id" not in entry:
            entry["parent_activation_id"] = None
            changed = True
        if "parent_trace_id" not in entry:
            entry["parent_trace_id"] = None
            changed = True
        if "generation" not in entry:
            entry["generation"] = index + 1
            changed = True
        if "status" not in entry:
            entry["status"] = "active"
            changed = True
        if "phase" not in entry:
            entry["phase"] = "executing"
            changed = True
    return changed


def _derive_session_views(state: dict) -> dict:
    """基于 active_agents 派生当前可观测的 session 视图。"""
    views: dict[str, dict] = {}
    active_agents = state.get("active_agents", [])
    current_agent = state.get("current_agent")
    current_routed_at = state.get("routed_at")

    for entry in active_agents:
        owner_session = entry.get("owner_session") or "unknown"
        activation_id = entry.get("activation_id")
        agent_id = entry.get("agent_id") or entry.get("id")
        trace_id = entry.get("trace_id")
        view = views.setdefault(
            owner_session,
            {
                "current_activation_id": None,
                "current_trace_id": None,
                "active_activation_ids": [],
                "active_trace_ids": [],
                "active_agents": [],
            },
        )
        if activation_id:
            view["active_activation_ids"].append(activation_id)
        if trace_id:
            view["active_trace_ids"].append(trace_id)
        view["active_agents"].append(
            {
                "activation_id": activation_id,
                "agent_id": agent_id,
                "trace_id": trace_id,
                "parent_trace_id": entry.get("parent_trace_id"),
                "parallel": bool(entry.get("parallel")),
                "routed_at": entry.get("routed_at"),
                "last_heartbeat": entry.get("last_heartbeat"),
                "status": entry.get("status", "active"),
                "phase": entry.get("phase", "executing"),
            }
        )

    for owner_session, view in views.items():
        matching_current = [
            entry
            for entry in active_agents
            if (entry.get("owner_session") or "unknown") == owner_session
            and (entry.get("agent_id") or entry.get("id")) == current_agent
        ]
        if len(matching_current) == 1:
            view["current_activation_id"] = matching_current[0].get("activation_id")
            view["current_trace_id"] = matching_current[0].get("trace_id")
        elif len(matching_current) > 1:
            exact_routed = next(
                (entry for entry in matching_current if entry.get("routed_at") == current_routed_at),
                None,
            )
            chosen = exact_routed or matching_current[-1]
            view["current_activation_id"] = chosen.get("activation_id")
            view["current_trace_id"] = chosen.get("trace_id")
        elif view["active_activation_ids"]:
            view["current_activation_id"] = view["active_activation_ids"][-1]
            view["current_trace_id"] = view["active_trace_ids"][-1] if view["active_trace_ids"] else None

    return views


def read_state() -> dict:
    use_session_shards = not (STATE_FILE != DEFAULT_STATE_FILE and SESSION_STATE_DIR == DEFAULT_SESSION_STATE_DIR)
    session_id = _resolve_state_session_id(
        allow_hint=False,
        allow_observed_sessions=False,
        allow_workspace_inference=True,
    )
    cache_key = _read_state_cache_key(session_id, use_session_shards)
    cached = _READ_STATE_CACHE.get(cache_key)
    if cached is not None:
        return copy.deepcopy(cached)
    if use_session_shards:
        aggregate = _load_aggregate_state_fast(current_session_id=session_id)
        if aggregate:
            _READ_STATE_CACHE[cache_key] = aggregate
            return copy.deepcopy(aggregate)
    session_states = _load_session_states() if use_session_shards else {}
    if session_states:
        result = _build_aggregate_state(current_session_id=session_id)
        _READ_STATE_CACHE[cache_key] = result
        return copy.deepcopy(result)
    legacy_state = _load_legacy_state()
    if legacy_state:
        _READ_STATE_CACHE[cache_key] = legacy_state
        return copy.deepcopy(legacy_state)
    empty = _empty_state()
    _READ_STATE_CACHE[cache_key] = empty
    return copy.deepcopy(empty)


def write_state(state: dict) -> None:
    """写入当前 session 分片，并刷新全局聚合读模型。"""
    session_id = (
        _resolve_state_session_id(
            state,
            allow_hint=True,
            allow_observed_sessions=False,
            allow_workspace_inference=True,
        )
        or get_session_id()
    )
    _normalize_active_agents(state, default_owner_session=session_id)
    state["session_views"] = _derive_session_views(state)
    session_scope = dict(state.get("session_scope") or {})
    if session_scope.get("session_id") != session_id:
        session_scope["session_id"] = session_id
        state["session_scope"] = session_scope
    if "history" in state and isinstance(state["history"], list) and len(state["history"]) > 5:
        state["history"] = state["history"][-5:]
    session_state = _extract_session_state(state, session_id)
    session_state = _merge_preserved_session_packets(session_state, session_id)
    session_state["session_views"] = {
        session_id: state["session_views"].get(session_id, {}),
    }
    _invalidate_read_state_cache()
    _invalidate_session_scope_cache(session_id)
    with _state_write_lock() as locked:
        if not locked:
            import warnings

            warnings.warn(
                "[agent_router_state] write_state: state lock timeout; state write skipped (best-effort)",
                RuntimeWarning,
                stacklevel=2,
            )
            return
        _atomic_write_json(get_session_state_file(session_id), session_state)
        aggregate = _load_aggregate_state_fast(current_session_id=session_id)
        if not aggregate:
            aggregate = _empty_state()
        aggregate = _merge_current_session_slice(aggregate, session_state, session_id)
        aggregate = _hydrate_aggregate_state(aggregate, current_session_id=session_id)
        aggregate["last_gate_at"] = state.get("last_gate_at")
        if isinstance(state.get("last_gate_session_hint"), dict):
            aggregate["last_gate_session_hint"] = state["last_gate_session_hint"]
        _atomic_write_json(STATE_FILE, aggregate)
    _READ_STATE_CACHE[_read_state_cache_key(session_id, True)] = aggregate


def append_log(entry: dict) -> None:
    line = json.dumps(entry, ensure_ascii=False) + "\n"
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line)

    # 2026-09-17 根位修正：路由日志消费者（daemon/health、daemon/tasks、decision_chain_viewer、
    # king_console、feedback_analyzer）统一按 ADR-0380 读热根，而本写手旧实现只写
    # get_data_root() 冷根 → 热根日志自 09-05 冻结（实测 hot 停在 09-05、cold 仍在写），
    # 全部观测面读到陈账。按 ADR-0165 P2 同款补热根镜像；镜像失败出声，不得静默。
    try:
        from utils.storage_roots import get_king_evolution_root as _gker

        _hot_log = _gker() / LOG_FILE.name
        if _hot_log.resolve() != LOG_FILE.resolve():
            _hot_log.parent.mkdir(parents=True, exist_ok=True)
            with open(_hot_log, "a", encoding="utf-8") as f:
                f.write(line)
    except (OSError, ValueError) as _exc:
        print(f"[agent_router_state] WARN: 热根路由日志镜像写失败: {_exc}", file=sys.stderr)

    event = entry.get("event", "")
    if event in ("route", "return", "force_return", "handoff", "cancel"):
        try:
            from scripts.database.gov_db_utils import insert_routing_event

            state = read_state()
            trace_id = entry.get("trace_id") or state.get("trace_id", "")

            agent_id = entry.get("agent") or entry.get("from_agent") or ""
            agent_name = entry.get("agent_name")
            action = "return" if event == "force_return" else event
            status = entry.get("status")
            duration_s = entry.get("duration_seconds")
            execution_trace = entry.get("execution_trace")

            insert_routing_event(
                trace_id=trace_id,
                agent_id=agent_id,
                action=action,
                agent_name=agent_name,
                status=status,
                duration_s=duration_s,
                execution_trace=execution_trace,
            )

            if event == "handoff" and entry.get("to_agent"):
                insert_routing_event(
                    trace_id=trace_id,
                    agent_id=entry["to_agent"],
                    action="route",
                    status="handoff_in",
                )
        except Exception:
            pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


# ── Git / Session 辅助 ──────────────────────────────
def get_git_head() -> str | None:
    """获取当前 git HEAD hash，用于本轮变更隔离。"""
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=str(BASE_DIR),
            text=True,
            stderr=subprocess.DEVNULL,
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        ).strip()
    except Exception:
        return None


def get_changed_files(diff_ref: str = "HEAD") -> list[str]:
    """从 git diff 获取变更文件列表。公共函数，供 validate_changes / find_related_tests 等复用。"""
    try:
        out = subprocess.check_output(
            ["git", "diff", "--name-only", diff_ref],
            cwd=str(BASE_DIR),
            text=True,
            stderr=subprocess.DEVNULL,
            creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
        )
        return [f.strip() for f in out.splitlines() if f.strip()]
    except Exception:
        return []


def _safe_relative(p: Path, base: Path) -> str:
    """安全 relative_to：UNC/本地路径不匹配时降级返回文件名。"""
    try:
        return str(p.relative_to(base))
    except ValueError:
        return p.name


def check_session_memory_lines() -> dict:
    """检查当日短记忆行数，返回 {file, lines, needs_archive}。"""
    today = datetime.now().strftime("%Y-%m-%d")
    session_file = get_cursor_session_file(current_date=today)
    if not session_file.exists():
        return {"file": _safe_relative(session_file, BASE_DIR), "lines": 0, "needs_archive": False}
    try:
        lines = sum(1 for _ in open(session_file, encoding="utf-8", errors="replace"))
    except OSError:
        lines = 0
    return {
        "file": _safe_relative(session_file, BASE_DIR),
        "lines": lines,
        "needs_archive": lines > 40,
    }


# ── 漏斗压缩器：上下文防坍缩 ──────────────────────────
# 三层漏斗 token 硬预算（与 AI_AGENT_OS_ARCHITECTURE L3 对齐）
FUNNEL_BUDGET = {
    "layer0_always": 1500,  # persona.mdc + windows-shell.mdc
    "layer1_triggered": 2000,  # 按需触发的 .mdc 规则
    "layer2_on_demand": 4000,  # SKILL.md + 文档 + manifest（可被压缩到 2000）
    "total_max": 8000,  # 系统 prompt 总预算
    "compress_threshold": 0.70,  # 超过 70% 触发压缩
}

# ── 漏斗层级判定（ADR-0232 Wave A2 · 2026-11-23 取宽不取严修订）─────
# 层级：L1(A层 全量 rules + skills) / L2(B层 alwaysApply + 1 skill) / L3(C层 alwaysApply only)
#
# 2026-11-23 修订（实撞后）：旧实现「L3 关键词优先 + 无信号默认 L3」两处收紧叠加，
# 系统性把重型任务锁成精简档——实测同一任务含「全量」与「验证」时被判 L3，Skill 加载被拦。
# 现改为**取宽不取严**三原则（真源见 config/funnel_policy.json 与
# docs/platform/SIQQIS_CONTEXT_INTELLIGENCE_FIX_UPGRADE_PLAN_SSOT.md §B1.1）：
#   ① 关键词命中多档 → 取最高档（数字最小），不取最低；
#   ② 与 agent 判定取较宽者——agent 是显式 route 结果，比措辞可靠，不得被关键词收窄；
#   ③ 无任何信号 → 默认 L2（既不默认全量浪费，也不默认精简锁死）。
# 依据是风险非对称：预算放宽的代价是上下文变大（可压缩可观测可回退），
# 预算收紧的代价是任务被锁死（不可恢复）⇒ 冲突时向宽。
FUNNEL_POLICY_PATH = Path(__file__).resolve().parents[2] / "config" / "funnel_policy.json"
FUNNEL_POLICY_SCHEMA = "siqqis_core.funnel_policy.v1"


def load_funnel_policy() -> tuple[dict, str]:
    """读漏斗策略真源。返回 (policy, error)。

    不在此 sys.exit：本模块被 router 广泛 import，入口处炸会拖垮门禁。
    调用方按返回的 error 决定降级方式，且**必须把病因带进 reason**（不静默）。
    """
    try:
        data = json.loads(FUNNEL_POLICY_PATH.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        return {}, f"策略真源不可用: {type(e).__name__}"
    if not isinstance(data, dict) or str(data.get("schema") or "") != FUNNEL_POLICY_SCHEMA:
        return {}, f"策略真源 schema 不符: {data.get('schema') if isinstance(data, dict) else type(data).__name__}"
    if not isinstance(data.get("levels"), dict) or not isinstance(data.get("keywords"), dict):
        return {}, "策略真源缺 levels/keywords"
    return data, ""


def _policy_items(table: dict) -> list[tuple[int, list]]:
    """把 {「1」: [...], 「2」: [...], _note: ...} 归一成 [(1, [...]), ...]，跳过下划线注释键。"""
    out: list[tuple[int, list]] = []
    for k, v in (table or {}).items():
        if str(k).startswith("_"):
            continue
        try:
            lv = int(k)
        except (TypeError, ValueError):
            continue
        if isinstance(v, list):
            out.append((lv, [str(x) for x in v if str(x).strip()]))
    return sorted(out)


# 兼容别名：由真源派生，保留模块级名称以免外部引用断裂（值不再硬编码）
FUNNEL_LEVEL_KEYWORDS = {lv: words for lv, words in _policy_items(load_funnel_policy()[0].get("keywords") or {})}


def compute_funnel_level(task_hint: str = "", agent_id: str = "") -> tuple[int, str]:
    """根据任务描述与 agent 判定漏斗层级（取宽不取严）。

    返回: (funnel_level, funnel_reason)
      funnel_level: 1=A全量, 2=B中等, 3=C精简
    """
    policy, err = load_funnel_policy()
    if err:
        # 策略不可用：降级 L2 并把病因写进 reason，交由 funnel_level.json 与 guard_status 可见。
        # 不是静默兜底——上层读得到 "INPUT_BAD" 字样。
        return 2, f"INPUT_BAD: {err} → 降级 L2（不静默）"

    hint = (task_hint or "").lower()
    kw_levels = [lv for lv, words in _policy_items(policy["keywords"]) if any(w.lower() in hint for w in words)]
    kw_level = min(kw_levels) if kw_levels else None  # 最高档＝数字最小

    aid = (agent_id or "").strip().lower()
    agent_level = None
    if aid:
        for lv, ids in _policy_items(policy.get("agent_levels") or {}):
            if aid in {x.lower() for x in ids}:
                agent_level = lv
                break

    signals = [x for x in (kw_level, agent_level) if x is not None]
    if signals:
        level = min(signals)  # 取宽
        detail = []
        if kw_level is not None:
            detail.append(f"关键词命中档=L{kw_level}")
        if agent_level is not None:
            detail.append(f"agent档=L{agent_level}")
        return level, f"取宽({' / '.join(detail)}) → L{level}"

    default_level = int(policy.get("default_level") or 2)
    return default_level, f"无信号（无关键词、无 agent 档）→ 默认 L{default_level}"


def check_context_health(current_tokens: int | None = None) -> dict:
    """检查上下文健康度。基于漏斗预算评估是否需要压缩。

    返回: {healthy: bool, usage_pct: float, needs_compress: bool, budget: dict}
    零 LLM token 消耗——纯计算。
    """
    budget = FUNNEL_BUDGET.copy()
    total_max = budget["total_max"]
    threshold = budget["compress_threshold"]

    # 如果没有提供当前 token 数，尝试从 session memory 估算
    if current_tokens is None:
        session_info = check_session_memory_lines()
        # 粗略估算：1行 ≈ 30 tokens
        estimated = session_info["lines"] * 30
        current_tokens = min(estimated, total_max)

    usage_pct = round(current_tokens / total_max, 3) if total_max > 0 else 0
    needs_compress = usage_pct > threshold

    return {
        "healthy": not needs_compress,
        "current_tokens_est": current_tokens,
        "total_budget": total_max,
        "usage_pct": round(usage_pct * 100, 1),
        "needs_compress": needs_compress,
        "compress_threshold_pct": round(threshold * 100, 1),
        "funnel_budget": {
            "layer0": budget["layer0_always"],
            "layer1": budget["layer1_triggered"],
            "layer2": budget["layer2_on_demand"],
        },
    }


def compress_session_memory() -> dict:
    """压缩当日 session memory：保留最近 3 条完整，更早的截取摘要列。

    安全约束：gate 相关上下文（含 gate/route/return 关键词的行）不被压缩。
    零 LLM token 消耗——纯规则截取。
    返回: {compressed: bool, before_lines: int, after_lines: int, saved_tokens_est: int}
    """
    today = datetime.now().strftime("%Y-%m-%d")
    session_file = get_cursor_session_file(current_date=today)
    if not session_file.exists():
        return {"compressed": False, "reason": "session file not found"}

    try:
        lines = session_file.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {"compressed": False, "reason": "read error"}

    before_count = len(lines)
    if before_count <= 15:
        return {"compressed": False, "reason": "already small", "lines": before_count}

    # 分类：表头行、数据行
    header_lines = []
    data_lines = []
    for line in lines:
        if line.startswith("#") or line.startswith("|") and ("时间" in line or "---" in line):
            header_lines.append(line)
        elif "|" in line and len(line) > 5:
            data_lines.append(line)
        else:
            header_lines.append(line)

    # 保留最近 3 条数据行完整，更早的只保留前两列（时间+摘要）
    if len(data_lines) <= 3:
        return {"compressed": False, "reason": "too few entries", "lines": before_count}

    recent = data_lines[-3:]
    older = data_lines[:-3]

    compressed_older = []
    for line in older:
        parts = line.split("|")
        # 安全约束：含 gate/route/return 关键词的行不压缩
        if any(kw in line.lower() for kw in ["gate", "route", "return", "治理", "门禁"]):
            compressed_older.append(line)
        elif len(parts) >= 4:
            compressed_older.append("|".join(parts[:3]) + "|...|")
        else:
            compressed_older.append(line)

    new_lines = header_lines + compressed_older + recent
    after_count = len(new_lines)
    saved_tokens_est = (before_count - after_count) * 30

    try:
        session_file.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    except OSError:
        return {"compressed": False, "reason": "write error"}

    return {
        "compressed": True,
        "before_lines": before_count,
        "after_lines": after_count,
        "saved_tokens_est": saved_tokens_est,
    }


def update_system_state(agent_name: str, summary: str) -> None:
    """程序化更新 system_state.json 的 AI 管理字段。"""
    if not SYSTEM_STATE_FILE.exists():
        return
    try:
        state = json.loads(SYSTEM_STATE_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return
    state["today_summary"] = summary
    state["last_agent"] = agent_name
    state["updated_at"] = now()
    try:
        SYSTEM_STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
