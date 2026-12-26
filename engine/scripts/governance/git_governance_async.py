"""
git_governance_async.py — session-aware Git 治理

核心原则：
1. worker 模式只处理当前 session / 当前 worktree 的显式文件集
2. integrator 模式才负责全局索引、文档同步与 push
3. 结果文件与触发文件按 session 分片，避免多窗口相互覆盖
"""

from __future__ import annotations

from utils.storage_roots import get_king_evolution_root as _KER  # P3 拆桥
import argparse
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from fnmatch import fnmatch
from pathlib import Path

# P0: sys.path 引导 — 确保独立运行时也能导入 scripts.governance 包
# （与 safe_stage.py / pre_commit_check.py 保持一致的 _resolve_root 模式）
_ROOT_FOR_IMPORT = Path(__file__).resolve().parents[2]
if str(_ROOT_FOR_IMPORT) not in sys.path:
    sys.path.insert(0, str(_ROOT_FOR_IMPORT))

# P0: Git index 排他锁 — 检查 safe_stage.py 是否持锁
from scripts.governance.index_lock import is_index_locked, get_lock_info

sys.stdout.reconfigure(line_buffering=True)

BASE_DIR = Path(__file__).resolve().parent.parent.parent
RESULTS_DIR = BASE_DIR / "data" / "governance" / "sessions"
TRIGGERS_DIR = BASE_DIR / "data" / "governance" / "triggers"
DAEMON_HEARTBEAT = _KER() / "heartbeat.json"
SESSION_ENV_VAR = "DWS_SESSION"
DEFAULT_MODE = "worker"
# 与 pre_commit_check.PLATFORM_9D_DOC_ALLOWLIST 对账
PLATFORM_9D_DOC_ALLOWLIST = frozenset(
    {
        "docs/platform/SIQQIS_9D_MEMORY_BUS_PLANNING.md",
        "docs/platform/SIQQIS_9D_MEMORY_BUS_CONFLICT_AND_FRESHNESS_EXECUTION_PLAN.md",
        "docs/platform/waves/WAVE_69_9D_MEMORY_ARBITRATION.md",
    }
)

RUNTIME_EXCLUDES = (
    ".worktrees/",
    # 与 git-governance.mdc 维五对齐：运行态/生成态 data/** 不进入自动治理提交
    "data/",
    "docs/INDEX.md",
    "docs/_cursor_session/",
    "docs/platform/retro_runs/*",
    "docs/platform/RETRO_*.md",
    "docs/platform/*9D*.md",
    "data/chain_logs/",
    "data/session/",
    "data/session_memory/",
    "data/checkpoints/",
    "data/agent_inbox/",
    "data/king_evolution/",
    "data/governance/",
    "data/_governance/git_advisory/",
    "data/context_cache/",
    "data/debug_snapshots/",
    "data/debug/",
    "data/maintenance/",
    "data/review_ui/",
    "data/runtime_health/",
    "review_data/backup_",
    "data/doc_index.json",
    "data/code_index.json",
    "data/block_index.json",
    "data/call_graph.json",
    "data/hotspot_index.json",
    "data/knowledge_graph.json",
    "data/knowledge_graph.meta.json",
    "data/code_dependency_graph.json",
    "data/log_index.json",
    "data/log_index.meta.json",
    "data/node_registry.json",
    "data/state_topology_index.json",
    "data/business_capabilities/observability.json",
    "data/vectors/",
    "data/browser_sessions/",
    "data/cognitive_distill/",
    "data/dazhi/",
    "data/migration_reports/",
    "data/workflow_studio/browser_*.json",
    "data/refresh_sample_instruction.json",
    "tmp_node_timeline.txt",
    "data/assets/review_editing/projects/",
    "data/model_usage.jsonl",
    "data/model_usage_unified.jsonl",
    "data/pending_plans.json",
    "data/siqqis_core/feedback_aggregation.json",
    "creative_storage/tasks_metadata.json",
    "review_data/history.json",
    "review_data/tasks.json",
    "coverage.json",
    "api_gateway_data/configs.json",
)


def _make_git_cmd(cmd: list[str]) -> list[str]:
    """注入 --no-optional-locks，防多窗口并发抢锁挂死。"""
    if len(cmd) < 2 or cmd[0] != "git":
        return cmd
    safe_subcommands = {
        "status",
        "add",
        "commit",
        "diff",
        "log",
        "show",
        "stash",
        "branch",
        "tag",
        "config",
        "remote",
        "describe",
        "rev-parse",
        "rev-list",
        "ls-files",
        "ls-tree",
        "cat-file",
        "for-each-ref",
        "count-objects",
        "blame",
        "notes",
        "worktree",
        "shortlog",
        "whatchanged",
        "check-ignore",
        "check-attr",
        "check-ref-format",
        "name-rev",
        "reflog",
    }
    subcmd = cmd[1]
    if subcmd in safe_subcommands and "--no-optional-locks" not in cmd:
        return ["git", "--no-optional-locks"] + cmd[1:]
    return cmd


def _run(cmd: list[str], timeout: int = 120, working_directory: Path | None = None,
         env_extra: dict | None = None) -> dict:
    cmd = _make_git_cmd(cmd)
    env = None
    if env_extra:
        env = {**os.environ, **{str(k): str(v) for k, v in env_extra.items()}}
    try:
        r = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            cwd=str(working_directory or BASE_DIR),
            timeout=timeout, encoding="utf-8", errors="replace", env=env,
        )
        return {"ok": r.returncode == 0, "stdout": r.stdout or "", "stderr": r.stderr or ""}
    except subprocess.TimeoutExpired:
        return {"ok": False, "stdout": "", "stderr": f"timeout after {timeout}s"}
    except Exception as e:
        return {"ok": False, "stdout": "", "stderr": str(e)}


# 无人值守治理提交的进程级署名（与 safe_commit / 各窗口提交同一惯例）。
# 本仓红线：不改 git config（连 local 也不改）——只给这一次子进程传环境变量。
_GOV_IDENTITY = {
    "GIT_AUTHOR_NAME": "SIQQIS_CORE",
    "GIT_AUTHOR_EMAIL": "siqqis_core@localhost",
    "GIT_COMMITTER_NAME": "SIQQIS_CORE",
    "GIT_COMMITTER_EMAIL": "siqqis_core@localhost",
}


def _author_resolves() -> bool:
    """git 自己能解析作者身份吗（只读 `git var GIT_AUTHOR_IDENT`，与 safe_commit 同一个预探）。

    为什么不能直接注一份通用身份了事：本机/调用方已有身份时必须尊重它，
    否则无人值守提交会悄悄把人工署名盖掉。
    """
    return _run(["git", "var", "GIT_AUTHOR_IDENT"], timeout=15)["ok"]


def _gov_commit_env(can_resolve_identity: bool) -> dict:
    """能解析 → 不注入（空 dict）；不能解析 → 一次性补上本仓惯例署名。

    血证（2026-09-07 15:02 收件箱）：daemon 的 PATROL-4 走到真提交时报
    `Author identity unknown *** Please tell me who you are`，而 git 自带的建议文本
    写着 `git config --global ...`（本仓红线）→ 无人值守治理提交实际始终提不了，
    而收件箱里只留下一条真失败的 ❌，其余全是「暂存区为空」的 ✅ 0.1s。
    """
    return {} if can_resolve_identity else dict(_GOV_IDENTITY)


def _current_session_id(session_id: str | None = None) -> str:
    return str(session_id or os.environ.get(SESSION_ENV_VAR) or "global").strip() or "global"


def _get_current_branch() -> str | None:
    out = _run(["git", "branch", "--show-current"], timeout=10)
    if not out["ok"]:
        return None
    return out["stdout"].strip() or None


def _get_current_worktree_root() -> str:
    out = _run(["git", "rev-parse", "--show-toplevel"], timeout=10)
    if not out["ok"]:
        return str(BASE_DIR)
    return out["stdout"].strip() or str(BASE_DIR)


def _result_path(session_id: str) -> Path:
    return RESULTS_DIR / f"{session_id}.json"


def _trigger_path(session_id: str) -> Path:
    return TRIGGERS_DIR / f"{session_id}.json"


def _write_result(result: dict, session_id: str) -> None:
    result_path = _result_path(session_id)
    result_path.parent.mkdir(parents=True, exist_ok=True)
    result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


def _notify_inbox(
    title: str,
    body: str,
    priority: str = "normal",
    dedup_key: str = "git_governance_latest",
    payload: dict | None = None,
) -> None:
    try:
        sys.path.insert(0, str(BASE_DIR))
        from scripts.agent.agent_inbox_utils import write_message

        write_message(
            source="git_governance",
            title=title,
            body=body[:2000] if len(body) > 2000 else body,
            priority=priority,
            action_required="review" if "失败" in title else "none",
            dedup_key=dedup_key,
            summary=title[:240],
            payload=payload,
        )
    except Exception:
        pass


def _normalize_files(files: list[str] | None) -> list[str]:
    normalized: list[str] = []
    for path in files or []:
        rel = str(path).strip().replace("\\", "/")
        if not rel:
            continue
        if rel.startswith("./"):
            rel = rel[2:]
        normalized.append(rel)
    return list(dict.fromkeys(normalized))


def _is_runtime_artifact(path: str) -> bool:
    rel = path.replace("\\", "/")
    if rel in PLATFORM_9D_DOC_ALLOWLIST:
        return False
    for pattern in RUNTIME_EXCLUDES:
        normalized = pattern.rstrip("/")
        if "*" in pattern:
            if fnmatch(rel, pattern):
                return True
            continue
        if rel == normalized or rel.startswith(pattern):
            return True
    return False


def _get_staged_files() -> list[str]:
    result = _run(["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"], timeout=20)
    if not result["ok"]:
        return []
    return _normalize_files(result["stdout"].splitlines())


def _get_changed_files() -> list[str]:
    result = _run(["git", "status", "--porcelain"], timeout=20)
    if not result["ok"]:
        return []
    files: list[str] = []
    for line in result["stdout"].splitlines():
        if len(line) < 4:
            continue
        files.append(line[3:].strip())
    return _normalize_files(files)


def _get_changed_tracked_vs_head() -> list[str]:
    """Paths that differ from HEAD (staged + unstaged), excludes untracked (??)."""
    result = _run(["git", "diff", "--name-only", "HEAD"], timeout=120)
    if not result["ok"]:
        return []
    return _normalize_files(result["stdout"].splitlines())


def _load_active_declared_paths() -> set[str]:
    """加载所有活跃 intended_stage.json 声明的路径（TTL 120 min，对齐 stage_ownership_gate）。

    P3.2 防御: integrator 模式不应触碰已被任何窗口 safe_stage 声明的文件。
    """
    import datetime as _dt

    session_runtime = BASE_DIR / "data" / "session_runtime"
    if not session_runtime.exists():
        return set()

    now = _dt.datetime.now(_dt.timezone.utc)
    ttl_seconds = 120 * 60  # 对齐 stage_ownership_gate._TTL_MINUTES
    declared: set[str] = set()

    for session_dir in session_runtime.iterdir():
        if not session_dir.is_dir():
            continue
        decl_file = session_dir / "intended_stage.json"
        if not decl_file.exists():
            continue

        try:
            with open(decl_file, "r", encoding="utf-8") as f:
                payload = json.load(f)
        except (json.JSONDecodeError, OSError):
            continue

        # TTL 检查
        ts_str = payload.get("ts", "")
        try:
            decl_time = _dt.datetime.strptime(ts_str[:19], "%Y-%m-%dT%H:%M:%S").replace(
                tzinfo=_dt.timezone.utc
            )
        except (ValueError, IndexError):
            continue  # 无法解析时间戳 → 跳过（保守策略：不视为活跃）

        if (now - decl_time).total_seconds() > ttl_seconds:
            continue  # 过期声明

        for path in payload.get("paths", []):
            normalized = path.replace("\\", "/").strip()
            if normalized:
                declared.add(normalized)

    return declared


def _filter_by_owner_registry(files: list[str]) -> tuple[list[str], list]:
    """P2 owner_marker 集成: 跳过别 agent 已 claim 的路径。"""
    try:
        from scripts.governance.agent_owner_registry import filter_claimed_by_others

        return filter_claimed_by_others(files)
    except Exception:
        return files, []


def _filter_governable_files(files: list[str]) -> list[str]:
    filtered = []
    for path in _normalize_files(files):
        if _is_runtime_artifact(path):
            continue
        if path.startswith(".tmp_"):
            continue
        filtered.append(path)
    unique = list(dict.fromkeys(filtered))
    safe, blocked = _filter_by_owner_registry(unique)
    if blocked:
        print(
            f"  ℹ️ owner_registry: 跳过 {len(blocked)} 个被其他 agent 认领的路径:"
            + "".join(f"\n     - {p} (owner={o})" for p, o, _ in blocked[:5])
        )

    # P3.2: 声明文件防御 — 排除已被任何窗口 safe_stage 声明的路径
    declared = _load_active_declared_paths()
    if declared:
        before = len(safe)
        safe = [p for p in safe if p not in declared]
        skipped = before - len(safe)
        if skipped:
            print(
                f"  ℹ️ intended_stage: 跳过 {skipped} 个已被会话声明的路径（防 integrator 吞暂存区）"
            )

    return safe


# 2026-04 漏洞修复(P1): integrator 模式吃全 working tree · 加跨层混吃警告
# 不硬拦 · 由 pre_commit_check.check_cross_layer_salad 做硬门禁
_CROSS_LAYER_GROUPS = {
    "code": (
        "scripts/",
        "api/",
        "services/",
        "agents/",
        "siqqis_core/",
        "auth/",
        "human_review/",
        "daemon/",
        "king_console/",
        "tests/",
    ),
    "rules": (".cursor/rules/",),
    "config": ("config/",),
    "docs": ("docs/",),
}


def _detect_cross_layer_mix(files: list[str]) -> dict:
    """侦测 staged 文件是否跨多个 layer · 返回分布报告(不拦截)。"""
    hits: dict[str, list[str]] = {}
    for p in _normalize_files(files):
        for layer, prefixes in _CROSS_LAYER_GROUPS.items():
            if any(p.startswith(pref) for pref in prefixes):
                hits.setdefault(layer, []).append(p)
                break
    return {
        "layer_count": len(hits),
        "layers": {k: len(v) for k, v in hits.items()},
        "warn": len(hits) >= 3,
    }


def _foreign_staged(index_paths: list[str], own_paths: list[str]) -> list[str]:
    """索引里不属于本次清单的路径 —— 提交前必须撤回为未暂存态。

    抽成纯函数是为了能真测（它就是这个缺陷的全部判据）。
    """
    return sorted(set(index_paths or []) - set(own_paths or []))


def _unstage_paths(paths: list[str]) -> dict:
    """把给定路径从索引撤回（HEAD → index），**不碰工作区**。

    分片传参：本仓曾因 1826 个路径直拼命令行撞 Windows 32K 上限（WinError 206，
    见 safe_stage._reset_paths 的同源注释）。
    """
    if not paths:
        return {"ok": True, "failed": []}
    failed = []
    chunk = 200
    for i in range(0, len(paths), chunk):
        part = paths[i:i + chunk]
        r = _run(["git", "reset", "-q", "--"] + part, timeout=60)
        if not r["ok"]:
            failed.extend(part)
    return {"ok": not failed, "failed": failed}


def _git_add_files(files: list[str]) -> dict:
    clean_files = _filter_governable_files(files)
    if not clean_files:
        return {"ok": True, "stdout": "", "stderr": "", "files": []}
    return {
        **_run(["git", "add", "--"] + clean_files, timeout=30),
        "files": clean_files,
    }


def _has_dirty_worktree() -> bool:
    status = _run(["git", "status", "--porcelain"], timeout=15)
    if not status["ok"]:
        return True
    return bool((status.get("stdout") or "").strip())


def _list_merged_branches(base_branch: str = "develop") -> list[str]:
    res = _run(["git", "branch", "--merged", base_branch, "--format", "%(refname:short)"], timeout=20)
    if not res["ok"]:
        return []
    branches = [line.strip() for line in (res.get("stdout") or "").splitlines() if line.strip()]
    return list(dict.fromkeys(branches))


def _cleanup_merged_branches(base_branch: str = "develop", protected: set[str] | None = None) -> dict:
    keep = set(protected or set())
    keep.update({"main", "master", "develop"})
    merged = _list_merged_branches(base_branch=base_branch)
    deletable_prefixes = ("feature/", "bugfix/", "refactor/", "docs/", "chore/", "hotfix/")
    candidates = [b for b in merged if b not in keep and any(b.startswith(prefix) for prefix in deletable_prefixes)]

    deleted: list[str] = []
    failed: list[dict] = []
    for branch in candidates:
        out = _run(["git", "branch", "-d", branch], timeout=20)
        if out["ok"]:
            deleted.append(branch)
        else:
            failed.append({"branch": branch, "error": (out.get("stderr") or out.get("stdout") or "")[:160]})

    return {
        "base_branch": base_branch,
        "merged_total": len(merged),
        "deleted_count": len(deleted),
        "deleted": deleted,
        "failed": failed,
    }


def _build_auto_commit_message(
    mode: str,
    diff_stat: str,
    cross_layer_mix: dict | None,
) -> str:
    """避免命中 pre_commit 的 VAGUE_COMMIT_PATTERNS（如「自动治理」），仍保持可读 stat。"""
    lines = (diff_stat or "").strip().split("\n")
    stat_line = lines[-1] if lines else "changes"
    mix = cross_layer_mix or {}
    if mode == "integrator" and mix.get("warn"):
        layers = mix.get("layers") or {}
        top = sorted(layers.items(), key=lambda x: -x[1])[:3]
        scope = ",".join(f"{k}:{v}" for k, v in top) if top else "multi"
        return f"chore(integrator): batch sync layers={scope} \u2014 {stat_line.strip()}"
    scope = "worker" if mode == "worker" else "integrator"
    return f"chore({scope}): batch commit \u2014 {stat_line.strip()}"


def _classify_commit_hook_output(text: str) -> dict:
    """区分硬闸失败与 advisory 输出；不解析业务语义，只用稳定标记。"""
    t = text or ""
    hard = any(
        m in t
        for m in (
            "治理强拦",
            "运行时门禁",
            "设计先行 SOP 门禁失败",
            "运行时自描述 Layer1 对账失败",
        )
    )
    adv = any(
        m in t
        for m in (
            "治理advisory",
            "治理警告",
            "⚠️ 警告",
            "[pre-commit] ⚠️",
        )
    )
    return {"hard_gate_likely": hard, "had_advisory_markers": adv, "excerpt": t[:4000]}


def _collect_escape_hatches() -> list[str]:
    out: list[str] = []
    if os.environ.get("SIQQIS_ALLOW_CROSS_LAYER") == "1":
        out.append("SIQQIS_ALLOW_CROSS_LAYER=1")
    if os.environ.get("SIQQIS_GIT_GOV_MODE") == "integrator":
        out.append("SIQQIS_GIT_GOV_MODE=integrator")
    return out


def _promote_to_develop_and_cleanup(source_branch: str | None) -> dict:
    source = str(source_branch or "").strip()
    out: dict = {
        "ok": True,
        "source_branch": source,
        "merged_to_develop": False,
        "cleanup": {},
        "skipped": [],
    }
    if not source or source == "develop":
        out["skipped"].append("source_is_develop")
        out["cleanup"] = _cleanup_merged_branches(base_branch="develop", protected={"develop"})
        return out

    if _has_dirty_worktree():
        out["ok"] = False
        out["error"] = "worktree_not_clean_before_promote"
        return out

    checkout_develop = _run(["git", "checkout", "develop"], timeout=30)
    if not checkout_develop["ok"]:
        out["ok"] = False
        out["error"] = (
            f"checkout_develop_failed: {(checkout_develop.get('stderr') or checkout_develop.get('stdout') or '')[:160]}"
        )
        return out

    merge_msg = f"merge: 合并{source}到develop（治理自动收尾）"
    merge = _run(["git", "merge", source, "-m", merge_msg], timeout=120)
    if not merge["ok"]:
        out["ok"] = False
        out["error"] = f"merge_failed: {(merge.get('stderr') or merge.get('stdout') or '')[:200]}"
        return out

    out["merged_to_develop"] = True
    out["cleanup"] = _cleanup_merged_branches(base_branch="develop", protected={"develop"})
    return out


def run_governance(
    commit_message: str | None = None,
    auto_message: bool = False,
    push: bool = True,
    mode: str = DEFAULT_MODE,
    session_id: str | None = None,
    files: list[str] | None = None,
    promote_develop: bool = False,
    tracked_only: bool = False,
) -> dict:
    resolved_session_id = _current_session_id(session_id)
    mode = mode if mode in {"worker", "integrator"} else DEFAULT_MODE
    start = time.time()
    result = {
        "session_id": resolved_session_id,
        "mode": mode,
        "git_branch": _get_current_branch(),
        "git_worktree_root": _get_current_worktree_root(),
        "started_at": datetime.now(timezone.utc).isoformat(),
        "steps": {},
        "success": True,
        "escape_hatches": _collect_escape_hatches(),
    }

    if mode == "integrator":
        print("[git-gov] 1/5 索引刷新...")
        r = _run(["python", str(BASE_DIR / "scripts" / "search" / "build_all_indexes.py")], timeout=120)
        result["steps"]["index_refresh"] = r["ok"]
        if not r["ok"]:
            print(f"  ⚠️ 索引刷新失败: {r['stderr'][:100]}")
        print("[git-gov] 2/5 文档治理同步...")
        r = _run(["python", str(BASE_DIR / "scripts" / "governance" / "doc_governance_sync.py")], timeout=30)
        result["steps"]["doc_sync"] = r["ok"]
    else:
        result["steps"]["index_refresh"] = "skipped(worker)"
        result["steps"]["doc_sync"] = "skipped(worker)"

    explicit_files = _normalize_files(files)
    if mode == "worker":
        candidate_files = explicit_files or _get_staged_files()
    else:
        if explicit_files:
            candidate_files = explicit_files
        elif tracked_only:
            candidate_files = _get_changed_tracked_vs_head()
        else:
            candidate_files = _get_changed_files()
    governable_files = _filter_governable_files(candidate_files)
    result["candidate_files"] = governable_files

    # P0: 检查 index 排他锁 — safe_stage.py 持锁时跳过 git add，防暂存区覆写
    if is_index_locked():
        lock_info = get_lock_info()
        print(
            f"  🔒 index lock held by {lock_info.get('holder', '?')} "
            f"(remaining={lock_info.get('remaining_seconds', '?')}s) — skipping git add"
        )
        result["steps"]["git_add"] = "skipped(index_locked)"
        result["staged_files"] = []
        result["index_lock_contention"] = True
        result["nothing_to_commit"] = True
        result["success"] = True
        return result

    print("[git-gov] 3/5 暂存显式文件集...")
    r = _git_add_files(governable_files)
    result["steps"]["git_add"] = r["ok"]
    result["staged_files"] = r.get("files", [])

    mix = _detect_cross_layer_mix(result["staged_files"])
    result["cross_layer_mix"] = mix
    if mix.get("warn"):
        print(
            f"  ⚠️ 跨层混吃警告: 暂存文件跨 {mix['layer_count']} 个 layer "
            f"({mix['layers']}) · 若 commit message 为泛 message · pre_commit 会拒"
        )

    # Step 4: Git commit
    # EXP-GOV-007：worker 模式若暂存区为空（常见于"daemon 自动治理 + 无法治理文件 + 未跟踪"），
    # 直接标 nothing_to_commit 并短路，避免后续 `git commit` 失败时将 pre-commit hook 的 stdout
    # （"[跳过] 暂存区无文件\n[pre-commit] ✅ 通过"）误上报为 important 级"Git 治理失败"告警。
    if not result["staged_files"]:
        result["steps"]["git_commit"] = True
        result["nothing_to_commit"] = True
        result["empty_staging"] = True
        print("  ℹ️ 暂存区为空（governable_files=0），跳过提交")
    else:
        if not commit_message and auto_message:
            diff_r = _run(["git", "diff", "--cached", "--stat"])
            commit_message = _build_auto_commit_message(
                mode, diff_r.get("stdout", ""), mix if mix else result.get("cross_layer_mix")
            )

        if not commit_message:
            commit_message = f"chore({mode}): batch commit (git governance)"

        print(f"[git-gov] 4/5 提交: {commit_message[:60]}...")
        # ADR-0380 W1 血证：上面所有「要不要 git add」的所有权/声明过滤，对这笔提交
        # 完全无效 —— `git commit` 不带 pathspec 也不 reset，**任何已经在索引里的路径
        # 都会被原样带走**。2026-09-09 本窗 13 个在途文件就是这样被
        # `chore(worker): batch commit`（commit e01a91a）扫走，语义归属当场丢失。
        # 故提交前必把「非本次清单」的索引残留撤回未暂存态（工作区不动）。
        stray = _foreign_staged(_get_staged_files(), result["staged_files"])
        if stray:
            un = _unstage_paths(stray)
            if not un["ok"]:
                # fail-closed：撤回失败就不能提 —— 宁可这一轮不提交，
                # 也不能明知会吞他窗在途改动还照提。
                result["steps"]["git_commit"] = "skipped(unstage_failed)"
                result["foreign_staged_paths"] = stray
                result["error"] = f"从索引撤回 {len(un['failed'])} 个非本次清单路径失败，放弃提交"
                print(f"  ❌ {result['error']} → 本轮不提交，以免吞他窗在途改动")
                return result
            result["unstaged_foreign"] = stray
            print(f"  ↩︎ 已从索引撤回 {len(stray)} 个非本次清单的在途路径（工作区未动，防吞他窗）：")
            for p in stray[:8]:
                print(f"     · {p}")
            if len(stray) > 8:
                print(f"     … 另有 {len(stray) - 8} 个")

        _identity_ok = _author_resolves()
        _env_extra = _gov_commit_env(_identity_ok)
        if _env_extra:
            # 补了身份就要出声：静默兜底等于把「本机没配身份」这件事藏起来，
            # 下一位调查者又会看见一批不知道署给谁的自动提交。
            result["author_identity"] = (
                "git 无法解析作者身份 → 本次提交用进程级署名 SIQQIS_CORE <siqqis_core@localhost>"
                "（本仓惯例：不改 git config，只给这一次子进程传 env）"
            )
            print("  ⚠️ [git-gov] git config 无 user.*，已按本仓惯例注入进程级署名后提交")
        r = _run(["git", "commit", "-m", commit_message], timeout=300, env_extra=_env_extra)
        result["steps"]["git_commit"] = r["ok"]
        if not r["ok"]:
            combined = f"{r['stdout']}\n{r['stderr']}"
            if "nothing to commit" in combined:
                result["steps"]["git_commit"] = True
                result["nothing_to_commit"] = True
                print("  ℹ️ 无变更需提交")
            else:
                result["success"] = False
                cls = _classify_commit_hook_output(combined)
                result["commit_failure"] = cls
                result["hard_gate_failed"] = bool(cls.get("hard_gate_likely"))
                result["commit_log_excerpt"] = cls.get("excerpt", "")[:4000]
                one_line = " ".join((combined or "").split())[:320]
                result["error"] = one_line
                if cls.get("had_advisory_markers") and not cls.get("hard_gate_likely"):
                    print("  ℹ️ 输出含 advisory/警告标记；若同时失败，优先查看硬闸段落")
                print(f"  ❌ 提交失败: {one_line[:200]}")

    # Step 5: Integrator 可选执行「落 develop + 清理已合并分支」
    if mode == "integrator" and promote_develop:
        print("[git-gov] 5/6 收尾: 落 develop + 清理已合并分支...")
        promote_res = _promote_to_develop_and_cleanup(source_branch=result.get("git_branch"))
        result["steps"]["promote_develop"] = promote_res.get("ok", False)
        result["promote_develop"] = promote_res
        if not promote_res.get("ok", False):
            result["success"] = False
            result["error"] = promote_res.get("error", "promote_develop_failed")
            print(f"  ❌ 收尾失败: {result['error']}")
    else:
        result["steps"]["promote_develop"] = f"skipped(mode={mode},flag={promote_develop})"

    # Step 6: Git push（仅 integrator 模式）
    push_failed = False
    if (
        mode == "integrator"
        and push
        and result["steps"].get("git_commit")
        and not result.get("nothing_to_commit")
        and result.get("success", True)
    ):
        print("[git-gov] 6/6 推送...")
        push_target = "develop" if promote_develop else (result.get("git_branch") or "")
        r = _run(["git", "push", "origin", push_target] if push_target else ["git", "push"], timeout=30)
        result["steps"]["git_push"] = r["ok"]
        if not r["ok"]:
            push_failed = True
            result["push_status"] = "failed"
            result["push_error"] = r["stderr"][:200]
            print(f"  ⚠️ 推送失败（已降级，不影响治理结果）: {r['stderr'][:100]}")
        else:
            result["push_status"] = "ok"
    else:
        result["steps"]["git_push"] = f"skipped({mode})"
        result["push_status"] = "skipped"

    # Step 7: Evolve Session（integrator 模式，非阻塞）
    if mode == "integrator":
        print("[git-gov] 7/7 演化一步 (session_evolve_step)...")
        evolve_r = _run(
            [sys.executable, str(BASE_DIR / "scripts" / "governance" / "session_evolve_step.py")],
            timeout=30,
        )
        result["steps"]["evolve_session"] = evolve_r["ok"]
        if not evolve_r["ok"]:
            print(f"  ⚠️ 演化一步失败（不影响治理结果）: {evolve_r.get('stderr', '')[:100]}")
    else:
        result["steps"]["evolve_session"] = "skipped(worker)"

    elapsed = round(time.time() - start, 1)
    result["elapsed_seconds"] = elapsed
    result["finished_at"] = datetime.now(timezone.utc).isoformat()

    _write_result(result, resolved_session_id)

    if result["success"]:
        suffix = "（push 失败已降级）" if push_failed else ""
        summary = f"✅ Git 治理完成 [{mode}] ({elapsed}s){suffix}"
        pl = {
            "success": True,
            "mode": mode,
            "session_id": resolved_session_id,
            "elapsed_seconds": elapsed,
            "steps": result.get("steps"),
            "push_status": result.get("push_status"),
            "escape_hatches": result.get("escape_hatches", []),
            "push_error": result.get("push_error"),
        }
        _notify_inbox(
            summary,
            "治理步骤与推送状态见下方结构化详情。",
            dedup_key=f"git_governance_{resolved_session_id}",
            payload=pl,
        )
        print(f"\n{summary}")
    else:
        summary = f"❌ Git 治理失败 [{mode}]: {result.get('error', 'unknown')[:80]}"
        pl = {k: v for k, v in result.items() if k not in ()}
        _notify_inbox(
            summary,
            "失败原因与步骤见下方结构化详情。",
            priority="important",
            dedup_key=f"git_governance_{resolved_session_id}",
            payload=pl if isinstance(pl, dict) else {"raw": pl},
        )
        print(f"\n{summary}")

    return result


def show_status(session_id: str | None = None):
    result_path = _result_path(_current_session_id(session_id))
    if result_path.exists():
        data = json.loads(result_path.read_text(encoding="utf-8"))
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print("无历史 git 治理记录")


def _is_daemon_alive(max_age: int = 60) -> bool:
    """检查 daemon 心跳是否在 max_age 秒内。"""
    try:
        data = json.loads(DAEMON_HEARTBEAT.read_text(encoding="utf-8"))
        ts = datetime.fromisoformat(data["timestamp"])
        age = (datetime.now(timezone.utc) - ts).total_seconds()
        return age < max_age
    except Exception:
        return False


def trigger_daemon(
    session_id: str | None = None,
    mode: str = DEFAULT_MODE,
    files: list[str] | None = None,
    promote_develop: bool = False,
) -> None:
    """写信号文件触发 daemon 异步执行 git 治理。daemon 不在线时降级同步执行。"""
    resolved_session_id = _current_session_id(session_id)
    trigger_path = _trigger_path(resolved_session_id)
    trigger_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "session_id": resolved_session_id,
        "triggered_at": datetime.now(timezone.utc).isoformat(),
        "source": "cursor_shell",
        "mode": mode if mode in {"worker", "integrator"} else DEFAULT_MODE,
        "promote_develop": bool(promote_develop),
        "git_branch": _get_current_branch(),
        "git_worktree_root": _get_current_worktree_root(),
        "files": _filter_governable_files(_normalize_files(files)),
    }
    trigger_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    if _is_daemon_alive():
        print(f"[git-gov] 已写入触发信号，daemon 将异步执行 git 治理")
        return

    print("[git-gov] daemon 未运行，降级为同步执行（180s 超时保护）")
    os.remove(str(trigger_path))
    _run_with_timeout(
        commit_message=None,
        auto_message=True,
        push=(payload["mode"] == "integrator"),
        mode=payload["mode"],
        session_id=resolved_session_id,
        files=payload["files"],
        promote_develop=bool(payload.get("promote_develop")),
    )


def _run_with_timeout(
    *,
    commit_message,
    auto_message,
    push,
    mode,
    session_id,
    files,
    promote_develop: bool = False,
    tracked_only: bool = False,
    timeout_sec: int = 180,
):
    """带整体超时保护的 run_governance 包装。"""

    def _force_exit():
        print(f"[git_governance] 整体超时{timeout_sec}s，强制退出")
        sys.stdout.flush()
        os._exit(1)

    timer = threading.Timer(timeout_sec, _force_exit)
    timer.daemon = True
    timer.start()
    try:
        run_governance(
            commit_message=commit_message,
            auto_message=auto_message,
            push=push,
            mode=mode,
            session_id=session_id,
            files=files,
            promote_develop=promote_develop,
            tracked_only=tracked_only,
        )
    finally:
        timer.cancel()


def main():
    parser = argparse.ArgumentParser(description="SIQQIS_CORE Git Governance (Async)")
    parser.add_argument("--message", "-m", help="Commit message")
    parser.add_argument("--auto-message", action="store_true", help="Auto-generate commit message from diff stats")
    parser.add_argument("--no-push", action="store_true", help="Skip git push")
    parser.add_argument("--status", action="store_true", help="Show last governance result")
    parser.add_argument("--trigger-daemon", action="store_true", help="Write trigger signal for daemon async execution")
    parser.add_argument("--mode", choices=["worker", "integrator"], default=DEFAULT_MODE, help="Governance mode")
    parser.add_argument("--session-id", help="Session identifier for result/trigger sharding")
    parser.add_argument("--files", nargs="*", help="Explicit files to govern/stage")
    parser.add_argument(
        "--promote-develop", action="store_true", help="Integrator模式：提交后自动落develop并清理已合并分支"
    )
    parser.add_argument(
        "--tracked-only",
        action="store_true",
        help="Integrator：仅 git diff HEAD 路径（不含未跟踪 ??），与 --files 互斥优先 --files",
    )
    args = parser.parse_args()

    if args.status:
        show_status(session_id=args.session_id)
        return

    if args.trigger_daemon:
        trigger_daemon(
            session_id=args.session_id,
            mode=args.mode,
            files=args.files,
            promote_develop=args.promote_develop,
        )
        return

    tracked_only = bool(args.tracked_only and args.mode == "integrator" and not args.files)
    _run_with_timeout(
        commit_message=args.message,
        auto_message=args.auto_message or not args.message,
        push=(not args.no_push and args.mode == "integrator"),
        mode=args.mode,
        session_id=args.session_id,
        files=args.files,
        promote_develop=args.promote_develop,
        tracked_only=tracked_only,
        timeout_sec=720,
    )


if __name__ == "__main__":
    main()
