"""Single-window workspace compatibility shim.

修改前置条件:
- 先理解历史上这里负责 session 级 worker 分支/worktree 的创建。

修改约束:
- 现已切换为单窗口直修 `develop`；本文件只能返回兼容状态，不能再创建新分支或新 worktree。
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _resolve_project_root() -> Path:
    """Always anchor session worktrees under the main repo root."""
    fallback = Path(__file__).resolve().parent.parent.parent
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            cwd=str(fallback),
            capture_output=True,
            text=True,
            creationflags=NO_WINDOW, encoding="utf-8", errors="replace",
        )
        common_dir = (result.stdout or "").strip()
        if result.returncode == 0 and common_dir:
            common_path = Path(common_dir)
            if common_path.name == ".git":
                return common_path.parent
            return common_path
    except Exception:
        pass
    return fallback


BASE_DIR = _resolve_project_root()
WORKTREE_ROOT = BASE_DIR / ".worktrees"
DIRECT_BRANCH = "develop"


def _run(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        cwd=str(cwd or BASE_DIR),
        capture_output=True,
        text=True,
        creationflags=NO_WINDOW, encoding="utf-8", errors="replace",
    )


def _sanitize(value: str) -> str:
    text = re.sub(r"[^a-zA-Z0-9._-]+", "-", value.strip())
    return text.strip("-._") or "session"


def _normalize_path_text(value: str | Path) -> str:
    return str(value).replace("\\", "/").rstrip("/").lower()


def _branch_name(session_id: str, role: str = "worker") -> str:
    """兼容旧调用：单窗口模式始终回到 develop。"""
    return DIRECT_BRANCH


def _worktree_path(session_id: str) -> Path:
    """兼容旧调用：单窗口模式始终使用主仓根目录。"""
    return BASE_DIR


def expected_workspace(session_id: str, role: str = "worker") -> dict:
    sanitized = _sanitize(session_id)
    return {
        "session_id": session_id,
        "sanitized_session_id": sanitized,
        "role": "single_window",
        "branch": DIRECT_BRANCH,
        "worktree": str(BASE_DIR),
    }


def get_status(session_id: str, role: str = "worker") -> dict:
    expected = expected_workspace(session_id, role)
    branch = expected["branch"]
    worktree = Path(expected["worktree"])
    branch_check = _run(["git", "rev-parse", "--verify", branch])
    root_check = _run(["git", "rev-parse", "--show-toplevel"])
    current_root = (root_check.stdout or "").strip() or str(BASE_DIR)
    return {
        **expected,
        "branch": branch,
        "branch_exists": branch_check.returncode == 0,
        "worktree": str(worktree),
        "worktree_exists": worktree.exists() and (_normalize_path_text(current_root) == _normalize_path_text(worktree)),
        "mode": "single_window_develop",
    }


def ensure_workspace(session_id: str, role: str = "worker", base_branch: str = "develop") -> dict:
    """兼容旧入口：单窗口模式不再创建任何 branch/worktree。"""
    final_status = get_status(session_id, role)
    final_status["base_branch"] = base_branch
    final_status["provisioned"] = False
    return final_status


def main() -> None:
    parser = argparse.ArgumentParser(description="Single-window develop workspace compatibility shim")
    parser.add_argument("--session-id", required=True, help="Session identifier")
    parser.add_argument("--role", default="worker", help="Workspace role, e.g. worker/integrator")
    parser.add_argument("--base-branch", default="develop", help="Base branch for new workspace")
    parser.add_argument("--status", action="store_true", help="Only print current workspace status")
    args = parser.parse_args()

    if args.status:
        result = get_status(args.session_id, role=args.role)
    else:
        result = ensure_workspace(args.session_id, role=args.role, base_branch=args.base_branch)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
