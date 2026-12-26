"""未提交变更治理计数：轻量 SSOT（无 siqqis_core / storage 重依赖）。

Wave70：inventory 与健康检共用，避免 import governance_health_check 拉全链。
"""

from __future__ import annotations

import fnmatch
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


# 注入 --no-optional-locks 的 git status 包装
def _make_git_cmd(cmd: list) -> list:
    """注入 --no-optional-locks，防多窗口并发抢锁挂死。"""
    if len(cmd) < 2 or cmd[0] != "git":
        return cmd
    safe_subcommands = {"status", "add", "commit", "diff", "log", "show"}
    subcmd = cmd[1]
    if subcmd in safe_subcommands and "--no-optional-locks" not in cmd:
        return ["git", "--no-optional-locks"] + cmd[1:]
    return cmd


def _run_git_status(cmd: list, **kwargs):
    return subprocess.run(_make_git_cmd(cmd), **kwargs)


ROOT = Path(__file__).resolve().parents[2]
POLICY_FILE = ROOT / "config" / "governance_policy.json"

UNCOMMITTED_DEFAULT_EXCLUDE_PATTERNS: List[str] = [
    "data/**",
    "reports/**",
    "out/**",
    "events_data/**",
    "creative_storage/**",
    "logs/**",
    "review_data/**",
    "**/__pycache__/**",
    "*.pyc",
    ".worktrees/**",
    "data/**/events.jsonl",
]


def load_uncommitted_policy_rules() -> Dict[str, Any]:
    """仅读取策略 JSON（失败时返回空 rules）。"""
    if not POLICY_FILE.exists():
        return {"rules": {}}
    try:
        return json.loads(POLICY_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"rules": {}}


def matches_exclude(rel_path: str, patterns: List[str]) -> bool:
    """fnmatch 风格排除（与 governance_health_check 语义一致）。"""
    for pat in patterns:
        if fnmatch.fnmatch(rel_path, pat):
            return True
    return False


def partition_uncommitted_porcelain(stdout: str, exclude_patterns: List[str]) -> Tuple[List[str], List[str], List[str]]:
    """解析 git status --porcelain；禁止对 stdout 整体 lstrip。"""
    raw_files = [line for line in (stdout or "").splitlines() if line.strip()]
    tracked_files: List[str] = []
    ignored_files: List[str] = []
    for line in raw_files:
        rel = line[3:].strip() if len(line) > 3 else ""
        if " -> " in rel:
            rel = rel.split(" -> ", 1)[1].strip()
        rel = rel.replace("\\", "/")
        if matches_exclude(rel, exclude_patterns):
            ignored_files.append(rel)
            continue
        tracked_files.append(rel)
    return tracked_files, ignored_files, raw_files


def collect_uncommitted_changes_metrics(policy: Dict[str, Any], *, cwd: Path | None = None) -> Dict[str, Any]:
    """与 check_uncommitted_changes 同源指标。"""
    rule = policy.get("rules", {}).get("uncommitted_changes_warn_files", {})
    warn = int(rule.get("warn_threshold", 20))
    exclude_patterns: List[str] = list(rule.get("exclude_patterns") or UNCOMMITTED_DEFAULT_EXCLUDE_PATTERNS)
    commit_due_rule = policy.get("rules", {}).get("git_commit_due", {})
    commit_threshold = int(commit_due_rule.get("trigger_threshold", 10))
    root = cwd or ROOT

    try:
        result = _run_git_status(
            ["git", "status", "--porcelain"],
            capture_output=True,
            text=True,
            cwd=str(root),
            timeout=10,
            creationflags=_NO_WINDOW,
        )
        _out = result.stdout or ""
    except (subprocess.SubprocessError, FileNotFoundError) as exc:
        return {
            "ok": False,
            "message": f"git not available: {exc}",
            "not_a_repo": False,
            "tracked_files": [],
            "ignored_files": [],
            "raw_count": 0,
            "count": 0,
            "ignored_count": 0,
            "warn_threshold": warn,
            "commit_threshold": commit_threshold,
            "git_commit_due": False,
            "exclude_patterns": exclude_patterns,
        }

    # ADR-0067: subprocess 成功运行 ≠ git 命令成功，rc 是唯一可靠信号。
    # rc=128 + "not a git repository" 时 stdout="" → 若不校验将静默返回 ok=True,count=0（假成功）。
    if result.returncode != 0:
        stderr_text = (result.stderr or "").strip()
        not_a_repo = "not a git repository" in stderr_text
        return {
            "ok": False,
            "message": stderr_text or f"git status failed (rc={result.returncode})",
            "not_a_repo": not_a_repo,
            "tracked_files": [],
            "ignored_files": [],
            "raw_count": 0,
            "count": 0,
            "ignored_count": 0,
            "warn_threshold": warn,
            "commit_threshold": commit_threshold,
            "git_commit_due": False,
            "exclude_patterns": exclude_patterns,
        }

    tracked_files, ignored_files, raw_kept = partition_uncommitted_porcelain(_out, exclude_patterns)
    count = len(tracked_files)
    return {
        "ok": True,
        "message": "",
        "tracked_files": tracked_files,
        "ignored_files": ignored_files,
        "raw_count": len(raw_kept),
        "count": count,
        "ignored_count": len(ignored_files),
        "warn_threshold": warn,
        "commit_threshold": commit_threshold,
        "git_commit_due": count >= commit_threshold,
        "exclude_patterns": exclude_patterns,
    }
