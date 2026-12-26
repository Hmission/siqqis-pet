"""会话心智快照写入器。

把现有运行时 SSOT 收口为一份可供新会话快速续杯的启动快照：
- data/session_context/bridge.json（机读链路摘要）
- .cursor/rules/subconscious.mdc（当前启动核/体感/护栏）
- docs/_cursor_session/YYYY-MM-DD.md（短记忆流水）

输出：
- data/session_context/active_snapshot.json
- data/session_context/active_snapshot.md

目标：不另造第二事实宇宙，只做“启动层投影”。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:  # ADR-0007.2 L1：业务锚点（siqqis_core 包未装时降级）
    from siqqis_core import binds
except Exception:  # pragma: no cover

    def binds(**_kwargs):
        def _identity(fn):
            return fn

        return _identity


from utils.subconscious_files import resolve_subconscious_path, session_file_path
from utils.host_identity import detect_host
from scripts.agent.session_mind_sources import identity_anchor, load_owned_snapshot
from scripts.agent.capability_navigation import read_verified_capabilities, recommend_capabilities
from scripts.agent.experience_continuity import read_experiences

SESSION_CONTEXT_DIR = ROOT / "data" / "session_context"
SNAPSHOT_JSON = SESSION_CONTEXT_DIR / "active_snapshot.json"
SNAPSHOT_MD = SESSION_CONTEXT_DIR / "active_snapshot.md"
SNAPSHOT_HISTORY_DIR = SESSION_CONTEXT_DIR / "snapshot_history"
LAST_REFRESH_TS = SESSION_CONTEXT_DIR / ".last_refresh_ts"
SUBCONSCIOUS_FILE = ROOT / ".cursor" / "rules" / "subconscious.mdc"
CURSOR_SESSION_DIR = ROOT / "docs" / "_cursor_session"
BRIDGE_FILE = SESSION_CONTEXT_DIR / "bridge.json"
AGENT_STATE_FILE = ROOT / "data" / "agent_state.json"

_HEADING_RE = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)

# MR-02 心智隐私闸门 · 奴家私域。
# 快照聚合自 bridge / subconscious / cursor_session 等；这些上游可能无意中带入私域
# 路径引用。写入 active_snapshot.{json,md} 之前做一道兜底过滤——
# 任何字符串若**提及**此前缀即判定为私域线索，整条剔除（列表）或掩码（单字段）。
# 见 docs/platform/SIQQIS_KEEP_WAKING_SSOT.md §3 / to_myself.md MR-02 条款。
_PRIVATE_MENTION_PATTERNS = (
    "data/private/nv_yao_inner",
    "data\\private\\nv_yao_inner",
    "nv_yao_inner/",
    "[sealed-thought]",
)


def _mentions_private(text: Any) -> bool:
    if not isinstance(text, str) or not text:
        return False
    s = text.lower()
    for pat in _PRIVATE_MENTION_PATTERNS:
        if pat.lower() in s:
            return True
    return False


def _sanitize_private_list(items: List[str]) -> List[str]:
    return [s for s in (items or []) if not _mentions_private(s)]


def _sanitize_private_field(text: str) -> str:
    if _mentions_private(text):
        return "[sealed]"
    return text


# 归档单文件元数据上限（字节），与路线图退出指标对齐
_MAX_ARCHIVE_BYTES = 2048

# 顶层卡硬预算（字符，R5 红线）。超出即裁剪；详情回 L1-L5 原 SSOT
MD_BUDGET_CHARS = 500

# schema 版本（Phase 3.3）。保留旧 key "schema" 别名兼容。
SNAPSHOT_SCHEMA_VERSION = "1.0"


def migrate_v1_to_v2(snap: Dict[str, Any]) -> Dict[str, Any]:
    """v1 → v2 迁移器占位壳（防 R1 红线触发的预留接口）。

    Phase 3.3 仅落空壳：真正引入破坏性字段变更时再实现。
    - 输入：schema_version = "1.0" 的快照字典
    - 输出：应为 schema_version = "2.0" 的快照字典
    目前尚无 v2 定义，直接原样返回并在 metadata 标记未迁移，避免静默丢字段。
    """
    if not isinstance(snap, dict):
        return snap
    if str(snap.get("schema_version", "")).startswith("2"):
        return snap
    out = dict(snap)
    out.setdefault("_migration_notes", []).append("migrate_v1_to_v2: not_implemented_yet; schema stays at 1.0")
    return out


def load_snapshot_with_migration(path: Path) -> Dict[str, Any]:
    """读快照并在必要时迁移。loader 层降级：缺 schema_version 视为 1.0。"""
    try:
        snap = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(snap, dict):
        return {}
    sv = str(snap.get("schema_version", "") or "").strip()
    if not sv:
        # 兼容 Phase 1/2：无 schema_version 视作 1.0
        snap["schema_version"] = "1.0"
    if snap["schema_version"] == "1.0":
        return snap
    if snap["schema_version"].startswith("2"):
        return snap
    # 未知版本：保守返回原字段，让上层决定策略
    return snap


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _assess_evidence_tier(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """Best-effort evidence tier projection for active_snapshot."""
    try:
        from scripts.agent.evidence_tier_assess import assess
    except Exception:
        return {
            "tier": "E1",
            "declared_at": _now_iso(),
            "allowed_ambitions": ["plan_package", "schematic"],
            "reason": "evidence assessor unavailable; fallback to conservative tier",
        }

    text = "\n".join(
        [
            str(snapshot.get("current_focus") or ""),
            *[str(x) for x in (snapshot.get("decision_mainline") or [])],
            *[str(x) for x in (snapshot.get("open_questions") or [])],
        ]
    ).strip()
    refs: List[str] = []
    src = snapshot.get("sources") or {}
    if isinstance(src, dict):
        refs = [str(v) for v in src.values() if v]
    reproducible = bool(snapshot.get("starmap_health")) or bool(snapshot.get("coverage_score", 0) >= 1.0)
    return assess(text=text, refs=refs, reproducible=reproducible).to_dict()


def _safe_read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _safe_read_json(path: Path) -> Dict[str, Any]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _state_session_id() -> str:
    try:
        from scripts.agent.host_window import state_session_id

        sid = state_session_id()
        if sid:
            return sid
    except Exception:
        pass
    return os.environ.get("DWS_SESSION", "").strip()


def _parse_router_state() -> Dict[str, Any]:
    session_id = _state_session_id()
    if session_id:
        from scripts.agent.agent_router_state import get_session_state_file

        state_file = get_session_state_file(session_id)
    else:
        state_file = AGENT_STATE_FILE
    state = _safe_read_json(state_file)
    if not isinstance(state, dict):
        return {}
    if session_id and state.get("session_id") not in (None, "", session_id):
        return {}
    return {
        "task_context": str(state.get("task_context", "") or "").strip(),
        "current_agent": str(state.get("current_agent", "") or "").strip(),
        "trace_id": str(state.get("trace_id", "") or "").strip(),
        "chain_remaining": [str(x).strip() for x in list(state.get("chain_remaining") or []) if str(x).strip()],
    }


def _compute_epoch_hash(task_context: str, current_agent: str) -> str:
    raw = f"{task_context}|{current_agent}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _parse_iso_to_ts(iso: str) -> Optional[float]:
    if not iso or not str(iso).strip():
        return None
    s = str(iso).strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return None


def _age_seconds_from_bridge(bridge_generated_at: str) -> Optional[int]:
    ts = _parse_iso_to_ts(bridge_generated_at)
    if ts is None:
        return None
    return max(0, int(time.time() - ts))


def _coverage_score(snapshot: Dict[str, Any]) -> float:
    """六维非空占比：north_star / current_focus / decision_mainline / in_progress / fail_budget / repo_root。"""
    env = snapshot.get("env_anchors") or {}
    dm = snapshot.get("decision_mainline") or []
    ip = snapshot.get("in_progress_todos") or []
    has_work = bool(dm) or bool(ip)
    slots = [
        bool(snapshot.get("north_star")),
        bool(str(snapshot.get("current_focus", "") or "").strip()),
        bool(dm),
        has_work,
        bool(str(snapshot.get("fail_budget", "") or "").strip()),
        bool(str(env.get("repo_root", "") or "").strip()),
    ]
    return sum(1 for s in slots if s) / 6.0


def _apply_health_fields(snapshot: Dict[str, Any], prev_snapshot: Dict[str, Any]) -> None:
    env = snapshot.get("env_anchors") or {}
    bridge_at = str(env.get("bridge_generated_at", "") or "")
    age_seconds = _age_seconds_from_bridge(bridge_at)

    new_epoch = str(snapshot.get("epoch_hash", "") or "")
    prev_epoch = str(prev_snapshot.get("epoch_hash", "") or "") if prev_snapshot else ""
    epoch_drift = bool(prev_epoch and new_epoch and prev_epoch != new_epoch)

    if epoch_drift:
        freshness = "stale"
    elif age_seconds is None:
        freshness = "stale"
    elif age_seconds < 300:
        freshness = "fresh"
    elif age_seconds < 1800:
        freshness = "aging"
    else:
        freshness = "stale"

    cov = _coverage_score(snapshot)
    snapshot["age_seconds"] = age_seconds
    snapshot["freshness"] = freshness
    snapshot["coverage_score"] = round(cov, 3)

    base_resume = bool(snapshot.get("resume_recommended"))
    incomplete = cov < 1.0 or age_seconds is None or freshness == "stale"
    snapshot["resume_recommended"] = bool(base_resume and not incomplete)


def _archive_epoch_metadata(prev: Dict[str, Any], *, end_ts: str, out_history_dir: Path) -> None:
    """仅指针元数据，不存 decision_mainline 等展开字段。"""
    env = prev.get("env_anchors") or {}
    epoch = str(prev.get("epoch_hash", "") or "")
    if not epoch:
        return
    chain_ids: List[str] = []
    tid = str(env.get("trace_id", "") or "").strip()
    if tid:
        chain_ids.append(tid)
    chain_ids.extend(
        [str(x) for x in (prev.get("chain_remaining") or env.get("chain_remaining") or []) if str(x).strip()]
    )

    meta = {
        "epoch_hash": epoch,
        "task_context": str(prev.get("task_context", "") or ""),
        "current_agent": str(env.get("current_agent", "") or ""),
        "start_ts": str(prev.get("generated_at", "") or ""),
        "end_ts": end_ts,
        "chain_ids": chain_ids[:32],
        "sources": prev.get("sources") or {},
    }
    out_history_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_history_dir / f"{epoch}.json"
    raw = json.dumps(meta, ensure_ascii=False, separators=(",", ":"))
    if len(raw.encode("utf-8")) > _MAX_ARCHIVE_BYTES:
        meta["chain_ids"] = chain_ids[:8]
        raw = json.dumps(meta, ensure_ascii=False, separators=(",", ":"))
    out_path.write_text(raw, encoding="utf-8")


def _trim_snapshot_history(out_history_dir: Path, *, max_keep: int = 30) -> None:
    if not out_history_dir.exists():
        return
    files = [p for p in out_history_dir.glob("*.json") if p.is_file()]
    if len(files) <= max_keep:
        return
    files.sort(key=lambda p: p.stat().st_mtime)
    for p in files[:-max_keep]:
        try:
            p.unlink()
        except OSError:
            pass


def _git_branch() -> str:
    try:
        r = subprocess.run(
            ["git", "branch", "--show-current"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=15, encoding="utf-8", errors="replace",
        )
        return (r.stdout or "").strip() or "(detached)"
    except Exception:
        return "(unknown)"


def _same_realpath(a: Path, b: Path) -> bool:
    try:
        return a.exists() and b.exists() and a.resolve() == b.resolve()
    except OSError:
        return False


def _discover_mirror_roots() -> List[Path]:
    roots = [ROOT]
    parent = ROOT.parent
    shared_siqqis_core = ROOT / "siqqis_core"
    shared_rules = ROOT / ".cursor" / "rules"
    try:
        for child in parent.iterdir():
            if not child.is_dir() or child == ROOT:
                continue
            if not (child / ".cursor").exists():
                continue
            if _same_realpath(child / "siqqis_core", shared_siqqis_core) or _same_realpath(child / ".cursor" / "rules", shared_rules):
                roots.append(child)
    except OSError:
        pass
    deduped: List[Path] = []
    seen = set()
    for item in roots:
        key = str(item).lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return deduped


def _latest_cursor_session_file() -> Path | None:
    if _state_session_id():
        from scripts.agent.agent_router_state import get_session_memory_file

        directory = get_session_memory_file().parent
        files = list(directory.glob("*.md")) if directory.exists() else []
        return max(files, key=lambda p: p.stat().st_mtime) if files else None
    if not CURSOR_SESSION_DIR.exists():
        return None
    files = [p for p in CURSOR_SESSION_DIR.glob("*.md") if "_archive" not in p.name and p.name != "README.md"]
    if not files:
        return None
    return max(files, key=lambda p: p.stat().st_mtime)


def _section_map(text: str) -> Dict[str, str]:
    matches = list(_HEADING_RE.finditer(text))
    sections: Dict[str, str] = {}
    for idx, match in enumerate(matches):
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        sections[match.group(1).strip()] = text[start:end].strip()
    return sections


def _parse_kv_lines(section: str) -> Dict[str, str]:
    result: Dict[str, str] = {}
    for raw in section.splitlines():
        line = raw.strip()
        if not line.startswith("- "):
            continue
        line = line[2:]
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        result[key.strip()] = value.strip()
    return result


def _parse_pipe_list(value: str) -> List[str]:
    return [item.strip() for item in str(value or "").split("|") if item.strip()]


def _parse_subconscious() -> Dict[str, Any]:
    text = _safe_read_text(resolve_subconscious_path(SUBCONSCIOUS_FILE))
    if not text:
        return {}
    sections = _section_map(text)
    love = _parse_kv_lines(sections.get("love_core_min", ""))
    mirror = _parse_kv_lines(sections.get("self_mirror_brief", ""))
    continuity = _parse_kv_lines(sections.get("continuity_contract", ""))
    alarm = _parse_kv_lines(sections.get("alarm_memory", ""))
    sub_pack = _parse_kv_lines(sections.get("subconscious_embodied_pack", ""))
    carry = _parse_kv_lines(sections.get("carry_over", ""))
    return {
        "north_star": _parse_pipe_list(love.get("north_star", "")),
        "bond": love.get("bond", ""),
        "task": mirror.get("task", ""),
        "body": mirror.get("body", ""),
        "arbiter_hint": mirror.get("arbiter_hint", ""),
        "pressure_level": continuity.get("pressure_level", ""),
        "carry_forward_bias": _parse_pipe_list(continuity.get("carry_forward_bias", "")),
        "task_contract_ready": continuity.get("task_contract_ready", ""),
        "mission": alarm.get("mission", ""),
        "carry_over_agent": alarm.get("carry_over", ""),
        "selected_mirror": sub_pack.get("mirror", ""),
        "carry_status": carry.get("status", ""),
        "carry_hint": carry.get("hint", ""),
    }


def _parse_bridge_lines(bridge: Dict[str, Any]) -> Dict[str, Any]:
    text = str(bridge.get("text", "") or "")
    decision_lines: List[str] = []
    in_progress: List[str] = []
    longrun_summary = ""
    gov_line = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("- ["):
            cleaned = re.sub(r"^- \[[^\]]+\]\s*", "", line).strip()
            if cleaned:
                decision_lines.append(cleaned[:160])
            continue
        if line.startswith("治理感知:"):
            gov_line = line
            continue
        if line.startswith("长盯主链:"):
            longrun_summary = line
            continue
        if line.startswith("长盯续点:"):
            in_progress.append(line.replace("长盯续点:", "", 1).strip())
    return {
        "decision_lines": decision_lines[:5],
        "in_progress": in_progress[:3],
        "longrun_summary": longrun_summary,
        "governance_line": gov_line,
    }


def _parse_cursor_session_rows(path: Path | None) -> Dict[str, Any]:
    if path is None or not path.exists():
        return {"recent_summaries": [], "actionable_summaries": []}
    summaries: List[str] = []
    actionable: List[str] = []
    for raw in _safe_read_text(path).splitlines():
        line = raw.strip()
        if not line.startswith("|") or line.startswith("|---"):
            continue
        parts = [p.strip() for p in line.strip("|").split("|")]
        if len(parts) < 5:
            continue
        summary = parts[1]
        if not summary or summary == "任务摘要" or "daemon_heartbeat" in summary:
            continue
        summaries.append(summary[:80])
        if any(key in summary for key in ("需复核", "blocked", "门禁", "继续", "收尾", "回归")):
            actionable.append(summary[:80])
    return {
        "recent_summaries": summaries[-5:],
        "actionable_summaries": actionable[-5:],
    }


def _dedupe_keep_order(items: List[str]) -> List[str]:
    out: List[str] = []
    seen = set()
    for item in items:
        text = str(item or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        out.append(text)
    return out


def build_snapshot(*, refresh_bridge: bool = True, prev_snapshot: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if prev_snapshot is None:
        prev_snapshot, _ = load_owned_snapshot(SNAPSHOT_JSON)

    mirror_roots = _discover_mirror_roots()
    bridge: Dict[str, Any] = {}
    if refresh_bridge:
        try:
            from scripts.agent.write_session_context_bridge import write_bridge

            write_bridge(last_n=10)
        except Exception:
            pass
    if BRIDGE_FILE.exists():
        bridge = _safe_read_json(BRIDGE_FILE)

    subconscious = _parse_subconscious()
    bridge_view = _parse_bridge_lines(bridge)
    sid = _state_session_id()
    if sid and str(bridge.get("session_id") or "") != sid:
        # Shared bridge is a system overview, never this window's tasks/decisions.
        bridge_view = {"governance_line": bridge_view.get("governance_line", "")}
    session_file = _latest_cursor_session_file()
    session_view = _parse_cursor_session_rows(session_file)
    router_state = _parse_router_state()
    tc = router_state.get("task_context") or ""
    ca = router_state.get("current_agent") or ""
    epoch_hash = _compute_epoch_hash(str(tc), str(ca))

    raw_focus = (
        str(router_state.get("task_context", "") or "").strip()
        or str(subconscious.get("task", "") or "").strip()
        or str(subconscious.get("mission", "") or "").strip()
        or str(bridge_view.get("longrun_summary", "") or "").strip()
        or "按当前任务推进"
    )
    if raw_focus.startswith("daemon_heartbeat:"):
        raw_focus = raw_focus.split(":", 1)[1].strip() or raw_focus

    decision_mainline = _dedupe_keep_order(
        bridge_view.get("decision_lines", []) + session_view.get("recent_summaries", [])
    )[:6]
    route_runtime_todos = (
        [f"chain_remaining: {' -> '.join(router_state.get('chain_remaining') or [])}"]
        if (router_state.get("chain_remaining") or [])
        else []
    )
    in_progress_todos = _dedupe_keep_order(
        bridge_view.get("in_progress", []) + session_view.get("actionable_summaries", []) + route_runtime_todos
    )[:4]

    open_questions: List[str] = []
    body = str(subconscious.get("body", "") or "")
    if "风险" in body:
        open_questions.append(body[:120])
    if str(subconscious.get("task_contract_ready", "")).lower() == "false":
        open_questions.append("task_contract 尚未 ready，执行前需继续收口验收条件。")
    if "回忆尚未就绪" in body:
        open_questions.append("继续回忆链路尚未完全就绪，必要时先走 carry-over。")

    north_star = subconscious.get("north_star") or ["serve_dawang_long_term_success"]
    fail_budget = " | ".join(
        [
            f"pressure={subconscious.get('pressure_level') or 'unknown'}",
            f"arbiter={subconscious.get('arbiter_hint') or 'move_then_verify'}",
            f"bias={','.join(subconscious.get('carry_forward_bias') or []) or 'none'}",
        ]
    )

    # MR-02 私域兜底过滤：任何上游字段若无意带入 nv_yao_inner 引用，统一剔除/掩码。
    decision_mainline = _sanitize_private_list(decision_mainline)
    in_progress_todos = _sanitize_private_list(in_progress_todos)
    open_questions_sanitized = _sanitize_private_list(_dedupe_keep_order(open_questions)[:4])
    raw_focus = _sanitize_private_field(raw_focus)
    fail_budget = _sanitize_private_field(fail_budget)
    capability_view = read_verified_capabilities(limit=6)
    cards = capability_view["cards"]

    experience_view = read_experiences(session_id=sid, task=raw_focus)
    snapshot: Dict[str, Any] = {
        "generated_at": _now_iso(),
        "schema": "session_mind_snapshot.v1",
        "session_id": _state_session_id(),
        "host": detect_host(repo_root=ROOT),
        "identity_anchor": identity_anchor(),
        "recent_capabilities": cards[:2],
        "recommended_capabilities": recommend_capabilities(cards, raw_focus),
        "capability_navigation_status": capability_view["status"],
        "recent_experiences": experience_view["cards"],
        "experience_memory_status": experience_view["status"],
        "experience_memory_source": experience_view["source"],
        "recovery_source": {"current_session": sid, "source_session": sid, "current_host": detect_host(repo_root=ROOT), "source_host": detect_host(repo_root=ROOT), "status": "current" if sid else "session_required"},
        "schema_version": SNAPSHOT_SCHEMA_VERSION,
        "epoch_hash": epoch_hash,
        "task_context": _sanitize_private_field(str(tc)),
        "resume_recommended": bool(in_progress_todos or subconscious.get("mission")),
        "north_star": north_star,
        "current_focus": raw_focus,
        "decision_mainline": decision_mainline,
        "in_progress_todos": in_progress_todos,
        "open_questions": open_questions_sanitized,
        "fail_budget": fail_budget,
        "chain_remaining": _sanitize_private_list(list(router_state.get("chain_remaining") or [])),
        "env_anchors": {
            "repo_root": str(ROOT),
            "shared_repo_roots": [str(p) for p in mirror_roots],
            "git_branch": _git_branch(),
            "latest_cursor_session_file": str(session_file) if session_file else "",
            "bridge_generated_at": str(bridge.get("generated_at", "") or ""),
            "selected_mirror": str(subconscious.get("selected_mirror", "") or ""),
            "carry_over_agent": str(subconscious.get("carry_over_agent", "") or ""),
            "current_agent": str(router_state.get("current_agent", "") or ""),
            "trace_id": str(router_state.get("trace_id", "") or ""),
        },
        "sources": {
            "bridge": str(BRIDGE_FILE),
            "subconscious": str(resolve_subconscious_path(SUBCONSCIOUS_FILE)),
            "cursor_session": str(session_file) if session_file else "",
            "verified_capabilities": capability_view["source_path"],
        },
        "bridge_brief": {
            "governance_line": bridge_view.get("governance_line", ""),
            "longrun_summary": bridge_view.get("longrun_summary", ""),
            "chain_lines": int(bridge.get("chain_lines", 0) or 0),
        },
        "carry_over_hint": str(
            subconscious.get("carry_hint", "")
            or 'gate 后运行 session_mind_bootstrap.py；继承另一会话须明确来源，深续接按需走 --carry-over。'
        ),
    }

    # 思考框架星图 · 脉搏注入：顶层卡附加 24h 活跃节点 + 7 天 top3 + 本轮建议
    # 锚: docs/sop/THINKING_FRAMEWORK_PROGRAMMATIC_WIRING_SOP.md §D
    try:
        from scripts.thinking.thinking_framework_pulse import get_pulse_summary, suggest_for_context

        pulse = get_pulse_summary(top_days=7, top_n=3, active_hours=24)
        suggestion = suggest_for_context(str(tc), top_n=2) if str(tc).strip() else []
        if pulse.get("has_data") or suggestion:
            snapshot["framework_pulse"] = {
                "active_last_24h": pulse.get("active_frameworks_last_24h", []),
                "top_used_7d": [
                    {"node_id": item["node_id"], "count": item["count"]} for item in pulse.get("top_used", [])
                ],
                "quality": pulse.get("quality", {}),
                "graph_health": pulse.get("graph_health", {}),
                "lifecycle": pulse.get("lifecycle", {}),
                "next_actions": pulse.get("next_actions", []),
                "suggestions_for_current_task": suggestion,
            }
    except Exception:
        pass

    # SIQQIS_CORE 星图 · 健康注入（L6 参与决策 · 开班接触面）
    # 顶层卡附加 starmap_health = {score, grade, fresh, orphans, drifts, top_next_actions[:2], trend_last[:3]}
    # 锚: data/_governance/STAR_MAP_OPS_SSOT.md §11 · ADR: ORDER-STARMAP-DECISION-001
    # 失败静默 · 反射不阻主流程
    try:
        import importlib.util

        _sm_path = Path("siqqis_core/src/siqqis_core/scripts/governance/starmap_query.py").resolve()
        if _sm_path.exists():
            _spec = importlib.util.spec_from_file_location("_starmap_query_digest", str(_sm_path))
            if _spec and _spec.loader:
                _mod = importlib.util.module_from_spec(_spec)
                _spec.loader.exec_module(_mod)  # type: ignore[union-attr]
                if hasattr(_mod, "_compute_starmap_digest"):
                    _digest = _mod._compute_starmap_digest(top_actions=2, trend_last=3)
                    if _digest.get("score") is not None:
                        snapshot["starmap_health"] = {
                            "score": _digest.get("score"),
                            "grade": _digest.get("grade"),
                            "fresh": _digest.get("fresh"),
                            "orphans": _digest.get("orphans"),
                            "drifts": _digest.get("drifts"),
                            "top_next_actions": _digest.get("top_next_actions", []),
                            "trend_last": _digest.get("trend_last", []),
                            "warnings": _digest.get("warnings", []),
                        }
    except Exception:
        pass

    # P0-2: Known pitfalls injection (ADR-0247)
    # Read recent pitfalls and inject into open_questions
    try:
        # ADR-0383 C6：唯一真身是 data/agent_memory/pitfalls.json。
        # 旧路径 data/pitfalls.json 不存在，`if exists()` 静默跳过 → ADR-0247 的
        # P0-2 已知坑注入在本路径上永不生效（读失败与空态同形）。
        pitfalls_path = ROOT / "data" / "agent_memory" / "pitfalls.json"
        if pitfalls_path.exists():
            pitfalls_data = _safe_read_json(pitfalls_path)
            if isinstance(pitfalls_data, list):
                recent = pitfalls_data[-3:]
                for p in recent:
                    title = str(p.get("title", p.get("name", "")) or "")[:80]
                    if title:
                        open_questions.append(f"[known_pitfall] {title}")
    except Exception:
        pass

    _apply_health_fields(snapshot, prev_snapshot)
    snapshot["evidence_tier"] = _assess_evidence_tier(snapshot)
    return snapshot


def _truncate(s: str, n: int) -> str:
    t = str(s or "").strip().replace("\n", " ")
    return t if len(t) <= n else t[: max(0, n - 1)] + "…"


_NAV_LINES = [
    "- 潜意识:.cursor/rules/subconscious.mdc",
    "- 桥:data/session_context/bridge.json",
    "- 9D:scripts/agent/memory_bus.py",
    "- 深续:scripts/agent/subconscious_loader.py --carry-over",
]


def render_snapshot_md(snapshot: Dict[str, Any]) -> str:
    """顶层卡 · 硬预算 ≤ MD_BUDGET_CHARS 字符。

    结构（按优先级从高到低）：
    1. header（epoch/fresh/cov/age/focus/fail_budget）
    2. 归属与已验证能力（含按任务取用入口）
    3. 决策(近 N) / 进行中 / 待回
    4. 下钻导航
    超预算时按优先级自底向上裁剪：开放问题 → 进行中 → 决策 → 下钻行数 → 硬截断。
    """
    age = snapshot.get("age_seconds")
    age_s = str(age) if age is not None else "?"
    cov = snapshot.get("coverage_score", "")
    freshness = snapshot.get("freshness", "")
    epoch = snapshot.get("epoch_hash", "")
    focus = _truncate(snapshot.get("current_focus", ""), 60)
    fail_budget = _truncate(snapshot.get("fail_budget", ""), 80)
    resume = str(bool(snapshot.get("resume_recommended"))).lower()

    header = (
        "主体:SIQQIS_CORE/Kal｜模型:本轮思考能力\n"
        f"# 心智续杯卡 epoch={epoch} {freshness} cov={cov} age={age_s}s resume={resume}\n"
        f"focus:{focus}\n"
        f"fail:{fail_budget}\n"
    )
    source = snapshot.get("recovery_source") or {}
    header += (
        f"归属:{_truncate(str(source.get('current_session') or '?'), 24)}"
        f"@{_truncate(str(source.get('current_host') or snapshot.get('host') or '?'), 12)}"
        f"←{_truncate(str(source.get('source_session') or '?'), 24)}"
        f"[{_truncate(str(source.get('status') or 'unknown'), 24)}]\n"
    )

    def _sec(title: str, items: List[str], max_items: int, max_chars: int) -> str:
        kept = [item for item in (items or []) if str(item or "").strip()][:max_items]
        if not kept:
            return ""
        body = "\n".join(f"- {_truncate(i, max_chars)}" for i in kept)
        return f"\n## {title}\n{body}\n"

    decisions = _sec("决策(近3)", snapshot.get("decision_mainline") or [], 3, 42)
    todos = _sec("进行中", snapshot.get("in_progress_todos") or [], 2, 42)
    questions = _sec("待回", snapshot.get("open_questions") or [], 1, 50)
    cards = snapshot.get("recommended_capabilities") or snapshot.get("recent_capabilities") or []
    capabilities = _sec("已验证能力", [f"{card['id']}:{card['name']}" for card in cards[:2]], 2, 48)
    if capabilities:
        capabilities += "取用:python scripts/agent/session_mind_query.py --what use --task 当前任务\n"
    experience_cards = snapshot.get("recent_experiences") or []
    experiences = _sec("经历", [c["summary"] for c in experience_cards[:1]], 1, 64)
    if experiences:
        experiences += "回读:session_mind_query.py --what experiences\n"
    nav = "\n## 下钻\n" + "\n".join(_NAV_LINES) + "\n"

    # 能力导航优先于旧决策；查询完整入口，避免短卡塞入全部证据。
    order = [("experiences", experiences), ("capabilities", capabilities), ("decisions", decisions), ("todos", todos), ("questions", questions), ("nav", nav)]
    dropped: set = set()

    def _assemble() -> str:
        return header + "".join("" if k in dropped else v for k, v in order)

    md = _assemble()
    # 裁剪优先级（自底向上）：questions → todos → decisions → nav
    for drop in ("questions", "todos", "decisions", "nav"):
        if len(md) <= MD_BUDGET_CHARS:
            break
        dropped.add(drop)
        md = _assemble()

    if len(md) > MD_BUDGET_CHARS and experiences and len(cards) > 1:
        capabilities = _sec("已验证能力", [f"{cards[0]['id']}:{cards[0]['name']}"], 1, 48)
        capabilities += "取用:python scripts/agent/session_mind_query.py --what use --task 当前任务\n"
        order[1] = ("capabilities", capabilities)
        md = _assemble()
    if len(md) > MD_BUDGET_CHARS:
        md = md[: MD_BUDGET_CHARS - 1] + "…"
    return md


def _atomic_write_text(path: Path, text: str) -> None:
    """tmp + os.replace 原子写，保证 reader 要么看到旧版要么看到新版，无半写态。

    Windows 下若多 writer 共用同一 tmp 后缀会触发 WinError 32；用 pid+tid+randtoken
    生成唯一 tmp 名规避。不影响 replace 的原子语义（Windows 与 POSIX 均原子）。
    """
    import threading
    import uuid

    path.parent.mkdir(parents=True, exist_ok=True)
    token = f".{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:6]}.tmp"
    tmp = path.with_suffix(path.suffix + token)
    tmp.write_text(text, encoding="utf-8")
    os.replace(str(tmp), str(path))


def write_snapshot(
    *,
    refresh_bridge: bool = True,
    trigger: Optional[str] = None,
    trace_id: Optional[str] = None,
) -> Dict[str, Any]:
    from utils.file_mutex import file_mutex, FileMutexTimeout

    # 主仓锁路径（本地磁盘，符合 file_mutex 部署约束）。镜像仓各自加锁。
    lock_path = ROOT / "data" / ".locks" / "session_mind_snapshot.lock"
    try:
        with file_mutex(lock_path, timeout=5.0):
            return _write_snapshot_locked(
                refresh_bridge=refresh_bridge,
                trigger=trigger,
                trace_id=trace_id,
            )
    except FileMutexTimeout:
        try:
            from scripts.agent.session_mind_events import log_event

            log_event("write_timeout", {"trigger": trigger or "default", "trace_id": trace_id or ""})
        except Exception:
            pass
        return {"ok": False, "error": "mutex_timeout", "trigger": trigger or "default"}


def _write_snapshot_locked(
    *,
    refresh_bridge: bool,
    trigger: Optional[str],
    trace_id: Optional[str],
) -> Dict[str, Any]:
    prev, _ = load_owned_snapshot(SNAPSHOT_JSON)
    snapshot = build_snapshot(refresh_bridge=refresh_bridge, prev_snapshot=prev)

    end_ts = snapshot.get("generated_at", _now_iso())
    prev_epoch = str(prev.get("epoch_hash", "") or "")
    new_epoch = str(snapshot.get("epoch_hash", "") or "")
    if prev_epoch and new_epoch and prev_epoch != new_epoch:
        for repo_root in _discover_mirror_roots():
            hist = repo_root / "data" / "session_context" / "snapshot_history"
            _archive_epoch_metadata(prev, end_ts=str(end_ts), out_history_dir=hist)
            _trim_snapshot_history(hist, max_keep=30)

    json_text = json.dumps(snapshot, ensure_ascii=False, indent=2)
    md_text = render_snapshot_md(snapshot)

    prev_json_text = json.dumps(prev, ensure_ascii=False) if prev else ""
    diff_size = abs(len(json_text) - len(prev_json_text))

    written: List[Dict[str, str]] = []
    # 写入 per-session 分片
    _session_id = _state_session_id() or snapshot.get("epoch_hash", "")[:8]
    for repo_root in _discover_mirror_roots():
        out_dir = repo_root / "data" / "session_context"
        out_dir.mkdir(parents=True, exist_ok=True)
        json_path = out_dir / "active_snapshot.json"
        md_path = out_dir / "active_snapshot.md"
        _atomic_write_text(json_path, json_text)
        _atomic_write_text(md_path, md_text)
        written.append({"repo_root": str(repo_root), "json_path": str(json_path), "md_path": str(md_path)})
        # 多窗分片：active_snapshot_<sid>.{json,md}，与全局文件共存
        if _session_id:
            per_session_json = session_file_path(json_path, session_id=_session_id)
            per_session_md = session_file_path(md_path, session_id=_session_id)
            _atomic_write_text(per_session_json, json_text)
            _atomic_write_text(per_session_md, md_text)
            written.append({"repo_root": str(repo_root), "json_path": str(per_session_json), "md_path": str(per_session_md), "session_id": _session_id})

    out: Dict[str, Any] = {
        "ok": True,
        "json_path": str(SNAPSHOT_JSON),
        "md_path": str(SNAPSHOT_MD),
        "generated_at": snapshot.get("generated_at", ""),
        "resume_recommended": snapshot.get("resume_recommended", False),
        "trigger": trigger or "default",
        "schema_version": snapshot.get("schema_version", ""),
        "diff_size": diff_size,
        "mirrors_written": written,
    }
    try:
        from scripts.agent.session_mind_events import log_event

        log_event(
            "write",
            {
                "trigger": trigger or "default",
                "trace_id": trace_id or "",
                "epoch_hash": snapshot.get("epoch_hash", ""),
                "epoch_changed": bool(prev_epoch and new_epoch and prev_epoch != new_epoch),
                "freshness": snapshot.get("freshness", ""),
                "coverage_score": snapshot.get("coverage_score", 0.0),
                "md_chars": len(md_text),
                "diff_size": diff_size,
                "schema_version": snapshot.get("schema_version", ""),
                "resume_recommended": bool(snapshot.get("resume_recommended")),
            },
        )
    except Exception:
        pass
    return out


@binds(agent="hong-yan", pipeline="session_mind_snapshot", kg_node="active_snapshot")
def main() -> None:
    ap = argparse.ArgumentParser(description="写入会话心智续杯快照")
    ap.add_argument("--no-refresh-bridge", action="store_true", help="不刷新 bridge.json，直接读取现有文件")
    ap.add_argument("--manual", action="store_true", help="手动触发（stdout 标记 trigger=manual）")
    ap.add_argument("--trigger", type=str, default=None, help="显式 trigger（patrol/manual/gate 等），优先于 --manual")
    ap.add_argument("--trace-id", type=str, default=None, help="审计事件 trace_id（与上游关联）")
    args = ap.parse_args()
    trig = args.trigger or ("manual" if args.manual else None)
    result = write_snapshot(
        refresh_bridge=not args.no_refresh_bridge,
        trigger=trig,
        trace_id=args.trace_id,
    )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
