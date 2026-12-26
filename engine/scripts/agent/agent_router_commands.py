"""路由命令子模块：所有 cmd_* 函数及其辅助函数。

从 agent_router.py 拆出（KI-01 大文件治理）。
CLI 接口不变，main() 中 dispatch 调用本模块的 cmd_* 函数。

修改前置条件:
  - 理解 route_warnings 显式规则生成机制
  - 理解 graph_context 构建和 _heavy_keys 精简机制
  - 读取 config/governance_policy.json 中 feedback_risk_in_perception 配置
修改约束:
  - route_warnings 新增规则必须显式编写，perception 新字段不会自动流入
  - graph_context 在 _heavy_keys 中，fast 需读 detail_file 才能看到
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))
from scripts.agent.import_path_guard import sanitize_project_imports

sanitize_project_imports(_PROJECT_ROOT)

from scripts.agent.agent_router_registry import AGENT_REGISTRY
from scripts.agent.agent_router_state import (
    BASE_DIR,
    read_state,
    write_state,
    append_log,
    now,
    get_git_head,
    check_session_memory_lines,
    update_system_state,
    check_context_health,
    compress_session_memory,
    get_session_detail_path,
    get_session_id,
    get_session_scope,
    cleanup_stale_sessions,
    SESSION_ENV_VAR,
    WINDOW_TOKEN_ENV_VAR,
    make_window_token,
)
from scripts.agent.agent_router_governance import (
    scan_changed_files,
    generate_governance_hints,
    graph_preflight,
    graph_impact_scan,
    assess_risk,
)
from scripts.agent.agent_router_hooks import (
    run_return_hooks,
    spawn_deferred_hooks,
    read_deferred_results,
    write_session_memory_from_chain_log,
)
from scripts.agent.agent_router_governance_helpers import (
    scan_manifest_dangers as _scan_manifest_dangers,
    auto_governance_execute as _auto_governance_execute,
    try_programmatic_governance as _try_programmatic_governance,
    try_moe_governance_check as _try_moe_governance_check,
)
from scripts.agent.agent_router_command_helpers import (
    AGENT_MODULE_MAP,
    add_active_agent as _add_active_agent,
    append_gate_audit as _append_gate_audit,
    build_control_plane_snapshot as _build_control_plane_snapshot,
    build_handoff_carry_context as _build_handoff_carry_context,
    build_auto_trace as _build_auto_trace,
    build_node_context as _build_node_context,
    build_session_observability as _build_session_observability,
    compress_governance_6d as _compress_governance_6d,
    extract_cognitive_packet as _extract_cognitive_packet,
    find_activation_entry as _find_activation_entry,
    find_session_agent as _find_session_agent,
    find_session_agents as _find_session_agents,
    get_active_agents as _get_active_agents,
    get_other_sessions as _get_other_sessions,
    get_session_current_entry as _get_session_current_entry,
    guess_module_from_id as _guess_module_from_id,
    inspect_details as cmd_inspect,
    normalize_handoff_min_pack_bridge_fields as _normalize_handoff_min_pack_bridge_fields,
    normalize_progress_card_bridge_fields as _normalize_progress_card_bridge_fields,
    normalize_host_id as _normalize_host_id,
    packet_allows_route_injection as _packet_allows_route_injection,
    record_host_transition as _record_host_transition,
    select_route_cognitive_packet as _select_route_cognitive_packet,
    remove_active_agent as _remove_active_agent,
    remove_active_agent_by_activation as _remove_active_agent_by_activation,
    runtime_gate as _runtime_gate,
    slim_hook_results as _slim_hook_results,
    sync_legacy_focus_fields as _sync_legacy_focus_fields,
)
from scripts.agent.chain_logger import write_entry as _chain_log_write
from scripts.agent.agent_router_perception import (
    _collect_perception,
    _collect_gate_perception_fast,
    _check_model_connectivity,
    _truncate_to_budget,
)
from scripts.agent.agent_router_maintenance_commands import (
    cmd_govern_memory,
    cmd_next_task,
    cmd_list,
    cmd_stats,
    cmd_retro_done,
)
from scripts.agent.agent_router_collab_support import (
    cmd_cancel as _cmd_cancel_support,
    cmd_gate as _cmd_gate_support,
    cmd_handoff as _cmd_handoff_support,
    cmd_status as _cmd_status_support,
)
from scripts.agent.agent_router_route_support import cmd_route as _cmd_route_support
from scripts.agent.agent_router_return_support import cmd_return as _cmd_return_support

logger = logging.getLogger("agent_router_commands")

__siqqis_core_manifest__ = {
    "dimension": "memory_bus",
    "capabilities": [
        {
            "id": "chain_memory_transfer",
            "type": "function",
            "tier": "core",
            "health_probe": {"method": "json_field", "target": "data/agent_state.json", "field": "prior_trace_id"},
            "upstream": ["scripts/agent/memory_bus.py"],
            "downstream": ["data/agent_state.json"],
        },
        {
            "id": "checkpoint_recovery",
            "type": "function",
            "tier": "core",
            "health_probe": {"method": "glob_count", "pattern": "data/checkpoints/*.diff"},
            "upstream": [],
            "downstream": ["data/checkpoints"],
            "upstream": ["scripts/agent/__init__.py", "scripts/agent/agent_router_chain_decisions.py", "scripts/agent/agent_router_collab_support.py"],
        },
    ],
}

# ── 并行执行常量 ─────────────────────────────────────
MAX_PARALLEL_AGENTS = 3  # 并行槽位硬上限，防资源爆炸
GATE_HEARTBEAT_TIMEOUT = 60 * 60  # 60分钟无心跳→判定旧会话已断裂（长链执行容易超10min，提升至与_STALE一致级别）


def _normalize_path_text(value: str | None) -> str:
    return str(value or "").replace("\\", "/").rstrip("/").lower()


def _resolve_repo_root() -> Path:
    """Resolve main repository root from git common-dir."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            timeout=5, encoding="utf-8", errors="replace",
        )
        common_dir = (result.stdout or "").strip()
        if result.returncode == 0 and common_dir:
            common_path = Path(common_dir)
            if common_path.name == ".git":
                return common_path.parent
            return common_path
    except Exception:
        pass
    return BASE_DIR


LIMB_SKILL_PREFIX = "limb:"
_SKILL_SURFACE_PREFIXES = (".cursor/skills/", ".qoder/skills/", ".reasonix/skills/")


class SkillPathInputBad(ValueError):
    """limb: 登记值不可解析（语法错 / repo_id 不在表 / 非 limb / 仓清单不可用）。

    调用方须转 INPUT_BAD 退 2：不兜底、不猜路径、不返回近似件。
    """


def _repo_registry_file() -> Path:
    """仓清单真源定位。母仓自持；镜像仓由生成戳 SIQQIS_MOTHER_ROOT 回指母仓那一份。

    连仓不持有第二份仓清单（SSOT），只持有指向母仓的派生指针 —— 戳由
    sync_registry_to_mirrors.py 在分发时按 registry 的 mother 路径生成，禁手写。
    """
    local = _PROJECT_ROOT / "config" / "repo_registry.json"
    if local.is_file():
        return local
    from scripts.agent import agent_router_registry as _registry_module

    mother_root = str(getattr(_registry_module, "SIQQIS_MOTHER_ROOT", "") or "").strip()
    if not mother_root:
        raise SkillPathInputBad(
            f"本仓无 config/repo_registry.json，注册表镜像也无 SIQQIS_MOTHER_ROOT 生成戳 → 无法派生仓根"
        )
    remote = Path(mother_root) / "config" / "repo_registry.json"
    if not remote.is_file():
        raise SkillPathInputBad(f"母仓仓清单不可读: {remote}")
    return remote


def _limb_repo_root(repo_id: str) -> Path:
    """repo_id → 肢体仓根。真源 config/repo_registry.json，role 必须是 limb。"""
    path = _repo_registry_file()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SkillPathInputBad(f"仓清单读取失败 {path}: {type(exc).__name__}") from exc
    for repo in data.get("repos") or []:
        if not isinstance(repo, dict) or str(repo.get("id") or "").strip() != repo_id:
            continue
        role = str(repo.get("role") or "").strip()
        if role != "limb":
            raise SkillPathInputBad(f"repo_id={repo_id!r} role={role!r} 非 limb → limb: 只解析肢体仓")
        root = str(repo.get("path") or "").strip()
        if not root:
            raise SkillPathInputBad(f"repo_id={repo_id!r} 在表但 path 为空 → 不猜路径")
        return Path(root)
    raise SkillPathInputBad(f"repo_id={repo_id!r} 不在 {path} → 不猜路径")


def _resolve_limb_skill_target(skill_path: str) -> Path:
    """limb:<repo_id>:<rel> → 绝对路径。越界/绝对 rel/空段一律 INPUT_BAD。"""
    parts = skill_path.split(":", 2)
    if len(parts) != 3 or not parts[1].strip() or not parts[2].strip():
        raise SkillPathInputBad(f"limb 登记值语法错（须 limb:<repo_id>:<rel>）: {skill_path!r}")
    repo_id, rel = parts[1].strip(), parts[2].strip().replace("\\", "/")
    if rel.startswith("/") or ".." in rel.split("/"):
        raise SkillPathInputBad(f"limb rel 须为仓内相对路径且不越界: {rel!r}")
    root = _limb_repo_root(repo_id).resolve()
    target = (root / rel).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise SkillPathInputBad(f"limb rel 逃出仓根 {root}: {rel!r}") from exc
    return target


def _logical_repo_root() -> Path:
    """本进程所属仓的**逻辑**根（**不** resolve）。

    与 BASE_DIR 分工：BASE_DIR 经 .resolve() 会跟随 junction 落到真实母仓，
    适合母仓级共享资源；但「本仓自有技能卡」必须用本函数——否则 junction 仓
    永远读母仓那份（ADR-0405）。实测：zhangdan 内 BASE_DIR=<母仓>，而本函数=<外部仓>。
    """
    from scripts.agent import agent_router_state as _state_module

    return Path(_state_module.__file__).parent.parent.parent


def _mother_config_file(name: str) -> Path | None:
    """母仓侧配置文件定位（本仓有则用本仓，否则用镜像戳 SIQQIS_MOTHER_ROOT 回指）。"""
    local = _PROJECT_ROOT / "config" / name
    if local.is_file():
        return local
    from scripts.agent import agent_router_registry as _registry_module

    mother_root = str(getattr(_registry_module, "SIQQIS_MOTHER_ROOT", "") or "").strip()
    if not mother_root:
        return None
    p = Path(mother_root) / "config" / name
    return p if p.is_file() else None


def _self_repo_id() -> str | None:
    """本仓 repo_id：用逻辑仓根去仓清单里精确匹配路径（不解析近似、不发明身份）。"""
    try:
        root = _logical_repo_root()
        reg_file = _repo_registry_file()
        data = json.loads(reg_file.read_text(encoding="utf-8"))
    except (OSError, ValueError, SkillPathInputBad):
        return None
    target = str(root).replace("\\", "/").rstrip("/").lower()
    for repo in data.get("repos") or []:
        if not isinstance(repo, dict):
            continue
        p = str(repo.get("path") or "").replace("\\", "/").rstrip("/").lower()
        if p and p == target:
            return str(repo.get("id") or "") or None
    return None


def _declared_skill_root() -> Path | None:
    """本仓声明的 skill_root（ide_hosts.repos[<id>].skill_root）。无声明/非法 → None。

    非法（绝对路径 / 含 ..）在运行期视为未声明——不让一个配置笔误锁死全仓路由；
    声明期由夹具钉住（ADR-0405 反例②）。
    """
    rid = _self_repo_id()
    if not rid:
        return None
    cfg_file = _mother_config_file("ide_hosts.json")
    if cfg_file is None:
        return None
    try:
        cfg = json.loads(cfg_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    sk = str(((cfg.get("repos") or {}).get(rid) or {}).get("skill_root") or "").strip()
    if not sk:
        return None
    norm = sk.replace("\\", "/")
    if norm.startswith("/") or (len(norm) > 1 and norm[1] == ":") or ".." in norm.split("/"):
        return None
    return Path(norm)


def _own_skill_card(skill_path: str) -> Path | None:
    """本仓自有技能卡：把源技能根前缀换成本仓 skill_root 后到**逻辑仓根**下找。

    找到 → 用它（本仓那份是权威）；找不到 → None，由调用方继续走母仓供给路径。
    **不做近似匹配、不发明路径**（ADR-0405）。
    """
    sk = _declared_skill_root()
    if sk is None:
        return None
    rel = str(skill_path or "").replace("\\", "/")
    tail = None
    for prefix in _SKILL_SURFACE_PREFIXES:
        if rel.startswith(prefix):
            tail = rel[len(prefix):]
            break
    if not tail or ".." in tail.split("/"):
        return None
    cand = _logical_repo_root() / sk / tail
    return cand if cand.is_file() else None


def _resolve_skill_file(skill_path: str) -> tuple[Path, str]:
    """Resolve skill file with worktree-first, repo-root fallback.

    limb:<repo_id>:<rel> 走跨仓解析，**绝不拼 BASE_DIR、绝不回退母仓路径** ——
    把跨仓指针当字面相对路径拼本仓根，正是 2026-11-23 连仓 route 全停的病灶。
    """
    raw = str(skill_path or "").strip()
    if raw.startswith(LIMB_SKILL_PREFIX):
        target = _resolve_limb_skill_target(raw)
        return (target, "limb") if target.exists() else (target, "limb_missing")
    # 本仓自有卡优先（ADR-0405）：junction 仓的 BASE_DIR 会落到母仓，若不先看自己那份，
    # 自家更新过的卡会被母仓旧版静默遮蔽。找不到则继续走母仓供给路径，且 source 如实标注。
    own = _own_skill_card(raw)
    if own is not None:
        return own, "repo_skill_root"
    primary = BASE_DIR / raw
    if primary.exists():
        return primary, "worktree"
    fallback = _resolve_repo_root() / raw
    if fallback.exists():
        return fallback, "repo_root_fallback"
    return primary, "missing"


def _ensure_session_workspace_ready(
    session_id: str,
    *,
    auto_bootstrap: bool = False,
    require_workspace: bool = True,
    reason: str = "default",
) -> tuple[dict, dict]:
    session_scope = get_session_scope(session_id)
    workspace_status = dict(session_scope.get("workspace_status") or {})

    if auto_bootstrap and (not workspace_status.get("branch_exists") or not workspace_status.get("worktree_exists")):
        try:
            from scripts.agent.session_workspace_manager import ensure_workspace

            ensure_workspace(session_id=session_id, role="worker", base_branch="develop")
            session_scope = get_session_scope(session_id)
            workspace_status = dict(session_scope.get("workspace_status") or {})
        except Exception as exc:
            workspace_status["bootstrap_error"] = str(exc)

    expected_branch = workspace_status.get("branch") or session_scope.get("expected_git_branch")
    expected_worktree = workspace_status.get("worktree") or session_scope.get("expected_git_worktree_root")
    current_branch = session_scope.get("current_git_branch") or session_scope.get("git_branch")
    current_worktree = session_scope.get("current_git_worktree_root") or session_scope.get("git_worktree_root")

    if not require_workspace:
        guard = {
            "ok": True,
            "required": False,
            "reason": reason,
            "session_id": session_id,
            "current_git_branch": current_branch,
            "current_git_worktree_root": current_worktree,
            "expected_git_branch": expected_branch,
            "expected_git_worktree_root": expected_worktree,
            "workspace_status": workspace_status,
            "recovery": {
                "env_cmd": f'$env:{SESSION_ENV_VAR} = "{session_id}"; $env:{WINDOW_TOKEN_ENV_VAR} = "{make_window_token()}"',
                "bootstrap_cmd": None,
                "workspace_cmd": None,
            },
        }
        return session_scope, guard

    problems: list[str] = []
    if not workspace_status.get("branch_exists"):
        problems.append(f"期望分支不存在（期望 {expected_branch or 'develop'}）")
    if not workspace_status.get("worktree_exists"):
        problems.append(f"期望工作区不存在（期望 {expected_worktree or str(BASE_DIR)}）")
    if workspace_status.get("branch_exists") and expected_branch and current_branch != expected_branch:
        problems.append(f"当前分支仍为 {current_branch or '?'}，期望 {expected_branch}")
    if workspace_status.get("worktree_exists") and expected_worktree:
        if _normalize_path_text(current_worktree) != _normalize_path_text(expected_worktree):
            problems.append(f"当前工作树仍为 {current_worktree or '?'}，期望 {expected_worktree}")

    guard = {
        "ok": not problems,
        "required": True,
        "reason": reason,
        "session_id": session_id,
        "problems": problems,
        "current_git_branch": current_branch,
        "current_git_worktree_root": current_worktree,
        "expected_git_branch": expected_branch,
        "expected_git_worktree_root": expected_worktree,
        "workspace_status": workspace_status,
        "recovery": {
            "env_cmd": f'$env:{SESSION_ENV_VAR} = "{session_id}"; $env:{WINDOW_TOKEN_ENV_VAR} = "{make_window_token()}"',
            "bootstrap_cmd": f'python scripts/agent/session_workspace_manager.py --session-id "{session_id}"',
            "workspace_cmd": f'Set-Location "{expected_worktree}"' if expected_worktree else None,
        },
    }
    return session_scope, guard


from scripts.agent import agent_router_chain_decisions as _chain_decisions
from scripts.agent.agent_router_chain_decisions import (
    _build_long_chain_state,
    _infer_specialist_decision,
    _is_analysis_only_intent,
    _is_confirm_release_intent,
    _is_write_execution_intent,
    _pick_next_action_from_collaboration,
    _pick_next_action_from_long_chain,
)

_load_system_chain_catalog = _chain_decisions._load_system_chain_catalog
_load_capability_catalog = _chain_decisions._load_capability_catalog


def _infer_task_shape(
    task_context: str | None,
    *,
    agent_id: str | None = None,
    chain: list[str] | None = None,
    confirm_lock: dict | None = None,
    drift_lock: dict | None = None,
) -> dict:
    _chain_decisions._load_system_chain_catalog = _load_system_chain_catalog
    _chain_decisions._load_capability_catalog = _load_capability_catalog
    return _chain_decisions._infer_task_shape(
        task_context,
        agent_id=agent_id,
        chain=chain,
        confirm_lock=confirm_lock,
        drift_lock=drift_lock,
    )


def _detect_drift_lock(perception: dict | None) -> tuple[bool, str]:
    p = perception or {}
    fb_risk = p.get("feedback_risk") or {}
    hp = int(fb_risk.get("high_priority_count", 0) or 0)
    gov = p.get("governance_score")
    warns = p.get("warnings") or []
    if hp >= 2:
        return True, f"high_priority_feedback={hp}"
    try:
        if gov is not None and float(gov) < 60:
            return True, f"governance_score={gov}"
    except Exception:
        pass
    return False, ""


def _workspace_requirement_for_session(
    state: dict,
    session_id: str,
    *,
    agent_id: str | None = None,
    task_context: str | None = None,
) -> tuple[bool, str]:
    # 单窗口直修模式：不再要求 session worker branch/worktree。
    # 分支偏离 develop 仅保留为感知告警，不升级为工作区阻断。
    return False, "single_window_direct_develop"


def _ensure_workspace_guard_with_policy(
    session_id: str,
    *,
    auto_bootstrap: bool,
    require_workspace: bool,
    reason: str,
) -> tuple[dict, dict]:
    """兼容测试桩：若 monkeypatch 了旧签名，退化调用旧参数。"""
    try:
        return _ensure_session_workspace_ready(
            session_id,
            auto_bootstrap=auto_bootstrap,
            require_workspace=require_workspace,
            reason=reason,
        )
    except TypeError:
        session_scope, guard = _ensure_session_workspace_ready(
            session_id,
            auto_bootstrap=auto_bootstrap,
        )
        guard = dict(guard or {})
        if require_workspace:
            guard.setdefault("required", True)
            guard.setdefault("reason", reason)
        else:
            guard["ok"] = True
            guard["required"] = False
            guard["reason"] = reason
        return session_scope, guard


# ============================================================
# 路由命令
# ============================================================
def cmd_route(
    agent_id: str,
    context: str | None = None,
    chain: list[str] | None = None,
    parallel: bool = False,
    source: str = "task",
    host_id: str | None = None,
    control_mode: str | None = None,
    transition_reason: str | None = None,
    fallback_level: str = "none",
    verbose: bool = False,
    rich_context: bool = True,
    claim_paths: list[str] | None = None,
    claim_ttl_seconds: int = 7200,
) -> None:
    return _cmd_route_support(
        agent_id,
        context=context,
        chain=chain,
        parallel=parallel,
        source=source,
        host_id=host_id,
        control_mode=control_mode,
        transition_reason=transition_reason,
        fallback_level=fallback_level,
        verbose=verbose,
        rich_context=rich_context,
        claim_paths=claim_paths,
        claim_ttl_seconds=claim_ttl_seconds,
    )


def cmd_return(
    status: str = "success",
    source: str = "task",
    trace: dict | None = None,
    return_agent: str | None = None,
    activation_id: str | None = None,
    host_id: str | None = None,
    control_mode: str | None = None,
    transition_reason: str | None = None,
    fallback_level: str = "none",
    verbose: bool = False,
    fast: bool = False,
) -> None:
    return _cmd_return_support(
        status=status,
        source=source,
        trace=trace,
        return_agent=return_agent,
        activation_id=activation_id,
        host_id=host_id,
        control_mode=control_mode,
        transition_reason=transition_reason,
        fallback_level=fallback_level,
        verbose=verbose,
        fast=fast,
    )


def cmd_handoff(to_agent: str, reason: str = "", from_activation_id: str | None = None) -> None:
    return _cmd_handoff_support(to_agent, reason, from_activation_id)


# ============================================================
# 取消 / 状态 / 列表 / 统计
# ============================================================
def cmd_cancel(activation_id: str | None = None) -> None:
    return _cmd_cancel_support(activation_id)


# ── EFF-08: 决策缓存——高频重复 gate 状态模式快速匹配 ──
_GATE_DECISION_CACHE: dict | None = None
_GATE_CACHE_TS: float = 0
_GATE_CACHE_TTL = 5  # 5 秒内相同状态直接返回缓存


def cmd_gate(verbose: bool = False, rich_context: bool = True) -> None:
    return _cmd_gate_support(verbose=verbose, rich_context=rich_context)


def cmd_status(verbose: bool = False) -> None:
    return _cmd_status_support(verbose=verbose)


def runtime_gate(caller_agent_id: str, target_agent_id: str, action: str) -> dict:
    """保持 monkeypatch 友好的运行时门禁包装层。"""
    return _runtime_gate(
        caller_agent_id,
        target_agent_id,
        action,
        read_state_fn=read_state,
        get_session_id_fn=get_session_id,
    )


def cmd_route_intent(text: str, context: str | None = None, verbose: bool = False) -> None:
    """v4 · 意图分析路由：自然语言输入 → 意图分类 → 自动 route。

    集成意图分类引擎（intent_classifier.py），自动将自然语言任务描述
    分类为意图类别并路由到最合适的专工。

    Args:
        text: 自然语言任务描述
        context: 额外任务上下文（可选）
        verbose: 是否输出完整路由附包
    """
    from scripts.agent.intent_classifier import classify_intent

    intent_result = classify_intent(text)

    suggested_agent = intent_result.get("suggested_agent", "nv-yao")
    fallback_agent = intent_result.get("fallback_agent")
    confidence = intent_result.get("confidence", 0)
    needs_planning = intent_result.get("needs_planning", False)
    intent_id = intent_result.get("intent_id", "unknown")
    intent_label = intent_result.get("intent_label", intent_id)

    # 构建上下文：合并意图分类结果与用户提供的 context
    full_context_parts = [text]
    if context:
        full_context_parts.append(context)
    full_context = "\n".join(full_context_parts)

    # 如果意图分类置信度高且不需要规划，直接路由
    # 否则建议先 route 到鸿雁做 DAG 规划
    if needs_planning and confidence < 0.7:
        route_agent = "hong-yan"
        route_note = f"意图分类: {intent_label}, 置信度: {confidence:.0%}, " f"需规划 → 自动路由鸿雁"
    elif confidence < 0.3:
        route_agent = "nv-yao"
        route_note = f"意图分类: {intent_label}, 置信度过低 ({confidence:.0%}) → 兜底路由女妖"
    else:
        route_agent = suggested_agent
        route_note = f"意图分类: {intent_label}, 置信度: {confidence:.0%}, " f"推荐: {suggested_agent}"
        if fallback_agent:
            route_note += f", 备选: {fallback_agent}"

    # 输出意图分类摘要
    intent_summary = {
        "intent": intent_result,
        "routing": {
            "agent": route_agent,
            "note": route_note,
        },
    }

    if verbose:
        print(json.dumps(intent_summary, ensure_ascii=False, indent=2), flush=True)

    # v4.1 FIX: 加上强制 return 旧 agent 的步骤，避免新 route 覆盖并行 slot
    # 直接使用 inner route, 避免 cmd_route 的 wrapper 重新验证会话
    # 用 context 中包含意图分类信息作为附加上下文
    inner_context = json.dumps(intent_summary, ensure_ascii=False)
    return cmd_route(
        agent_id=route_agent,
        context=f"{full_context}\n[v4 intent]{inner_context}",
        verbose=verbose,
    )
