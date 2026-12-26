"""
Git 操作工具 — 预定义安全的 git 命令集。

支持：状态查询/分支管理/提交推送/日志/diff
"""
from __future__ import annotations

import subprocess
import re
import time
from pathlib import Path
from typing import Any, Dict, List

from .sandbox import BASE_DIR

TIMEOUT_SECONDS = 30


def _governance_uncommitted_count(file_lines: List[str]) -> int:
    """用已获取的 git status 行做治理口径过滤（排除 data/** 等运行态），不再重跑 git status。"""
    try:
        import sys
        from fnmatch import fnmatch

        root = BASE_DIR
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        from scripts.governance.uncommitted_changes_core import (
            UNCOMMITTED_DEFAULT_EXCLUDE_PATTERNS,
            load_uncommitted_policy_rules,
        )

        rule = load_uncommitted_policy_rules().get("rules", {}).get("uncommitted_changes_warn_files", {})
        exclude_patterns = list(rule.get("exclude_patterns") or UNCOMMITTED_DEFAULT_EXCLUDE_PATTERNS)
        count = 0
        for line in file_lines:
            # porcelain=v2: 前2字符为状态标记，后续为路径（可能含子模块标记等）
            rel = line[3:].strip() if len(line) > 3 else ""
            if " -> " in rel:
                rel = rel.split(" -> ", 1)[1].strip()
            rel = rel.replace("\\", "/")
            excluded = any(fnmatch(rel, pat) for pat in exclude_patterns)
            if not excluded:
                count += 1
        return count
    except Exception:
        return len(file_lines)
MAX_OUTPUT = 8000
STATUS_BAR_CACHE_TTL_SECONDS = 10.0
_status_bar_cache: Dict[str, Any] | None = None
_status_bar_cache_at = 0.0

_ALLOWED_ACTIONS = {
    "status":       ["git", "status", "--short"],
    "diff":         ["git", "diff", "--stat", "--no-color"],
    "diff_detail":  ["git", "diff", "--no-color"],
    "log":          ["git", "log", "--oneline", "-20", "--no-color"],
    "branch":       ["git", "rev-parse", "--abbrev-ref", "HEAD"],
    "branch_list":  ["git", "branch", "-a", "--no-color"],
    "stash_list":   ["git", "stash", "list", "--oneline"],
    "stash_pop":    ["git", "stash", "pop"],
    # "add_all" 已删除(2026-04 漏洞修复): `git add -A` 会吃跨 agent 产物 · 改用 add_file 显式路径
    "push":         ["git", "push"],
    "pull":         ["git", "pull", "--no-rebase"],
    "remote":       ["git", "remote", "-v"],
}


def stash_checkpoint(label: str = "siqqis_core_checkpoint") -> Dict[str, Any]:
    """创建 git stash 检查点，用于沙箱回滚。

    2026-04 漏洞修复: 原先先 `git add -A` 再 stash · 会把索引弄脏并可能
    影响其他 agent 的 staged 状态。改用 `git stash push -u -m` · `-u`
    包含未追踪文件 · 等效但不污染 index(stash 结束后不留痕迹)。
    """
    r = _run(["git", "stash", "push", "-u", "-m", label])
    if r["ok"] or "No local changes" in r.get("stderr", ""):
        return {"ok": True, "label": label, "had_changes": r["ok"]}
    return {"ok": False, "error": r.get("stderr", "stash failed")}


def stash_rollback() -> Dict[str, Any]:
    """弹出最近的 stash 检查点，恢复到修改前状态。"""
    return _run(["git", "stash", "pop"])


def stash_drop_top() -> Dict[str, Any]:
    """丢弃栈顶 stash（验证通过后清理检查点）。"""
    return _run(["git", "stash", "drop"])


def _run(cmd: List[str], timeout: int = TIMEOUT_SECONDS) -> Dict[str, Any]:
    """执行 git 命令并返回标准结果。"""
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
            cwd=str(BASE_DIR), encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        stdout = result.stdout
        if len(stdout) > MAX_OUTPUT:
            stdout = stdout[:MAX_OUTPUT] + f"\n... [截断，原始 {len(result.stdout)} 字符]"
        return {
            "ok": result.returncode == 0,
            "stdout": stdout.strip(),
            "stderr": result.stderr.strip() if result.returncode != 0 else "",
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "stdout": "", "stderr": f"超时（>{timeout}秒）"}
    except Exception as e:
        return {"ok": False, "stdout": "", "stderr": str(e)}


def git_status_bar() -> Dict[str, Any]:
    """获取完整的 Git 状态栏信息（模拟 Cursor 底部状态栏）。

    返回：分支名、脏标记、ahead/behind、未提交文件数、远程信息。
    """
    global _status_bar_cache, _status_bar_cache_at
    now = time.time()
    if _status_bar_cache is not None and (now - _status_bar_cache_at) < STATUS_BAR_CACHE_TTL_SECONDS:
        return dict(_status_bar_cache)

    info: Dict[str, Any] = {
        "ok": True,
        "branch": "",
        "is_dirty": False,
        "uncommitted_count": 0,
        "untracked_count": 0,
        "staged_count": 0,
        "ahead": 0,
        "behind": 0,
        "remote": "",
        "last_commit": "",
        "last_commit_time": "",
    }

    st = _run(["git", "status", "--porcelain=v2", "--branch"])
    if st["ok"]:
        lines = [l for l in st["stdout"].split("\n") if l.strip()]
        for line in lines:
            if line.startswith("# branch.head "):
                head = line.replace("# branch.head ", "", 1).strip()
                info["branch"] = "" if head == "(detached)" else head
                continue
            if line.startswith("# branch.ab "):
                match = re.search(r"\+(\d+)\s+-(\d+)", line)
                if match:
                    info["ahead"] = int(match.group(1))
                    info["behind"] = int(match.group(2))
                continue
        file_lines = [l for l in lines if not l.startswith("#")]
        info["uncommitted_count"] = _governance_uncommitted_count(file_lines)
        info["is_dirty"] = len(file_lines) > 0
        info["untracked_count"] = sum(1 for l in file_lines if l.startswith("? "))
        info["staged_count"] = sum(1 for l in file_lines if l.startswith("1 ") and l[2] in "MADRC")

    rm = _run(["git", "remote", "get-url", "origin"])
    if rm["ok"]:
        info["remote"] = rm["stdout"]

    lc = _run(["git", "log", "-1", "--format=%h%x1f%s%x1f%cr", "--no-color"])
    if lc["ok"]:
        parts = lc["stdout"].split("\x1f")
        if len(parts) >= 3:
            info["last_commit"] = f"{parts[0]} {parts[1]}".strip()
            info["last_commit_time"] = parts[2].strip()
        else:
            info["last_commit"] = lc["stdout"]

    _status_bar_cache = dict(info)
    _status_bar_cache_at = now

    return info


def git_ops(action: str, message: str = "", file_path: str = "",
            branch_name: str = "") -> Dict[str, Any]:
    """执行预定义的 git 操作。

    Args:
        action: 操作类型
        message: commit 时的提交信息
        file_path: add_file 时的文件路径
        branch_name: checkout/create_branch 时的分支名
    """
    if action == "status_bar":
        return git_status_bar()

    if action == "commit":
        if not message:
            return {"ok": False, "error": "commit 需要 message 参数"}
        cmd = ["git", "commit", "-m", message]
    elif action == "add_file":
        if not file_path:
            return {"ok": False, "error": "add_file 需要 file_path 参数"}
        cmd = ["git", "add", file_path]
    elif action == "checkout":
        if not branch_name:
            return {"ok": False, "error": "checkout 需要 branch_name 参数"}
        cmd = ["git", "checkout", branch_name]
    elif action == "create_branch":
        if not branch_name:
            return {"ok": False, "error": "create_branch 需要 branch_name 参数"}
        cmd = ["git", "checkout", "-b", branch_name]
    elif action == "push_upstream":
        br = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"])
        if not br["ok"]:
            return {"ok": False, "error": "无法获取当前分支"}
        cmd = ["git", "push", "-u", "origin", br["stdout"]]
    elif action == "commit_push":
        if not message:
            return {"ok": False, "error": "commit_push 需要 message 参数"}
        if not file_path:
            return {
                "ok": False,
                "error": "commit_push 需要 file_path 参数(明确路径 · 2026-04 漏洞修复后不再默认 git add -A) · "
                         "多文件时传空格分隔的路径或分次调用 add_file",
                "action": "commit_push",
            }
        add_paths = [p for p in file_path.split() if p]
        add_r = _run(["git", "add", "--"] + add_paths)
        if not add_r["ok"]:
            return {"ok": False, "error": f"git add 失败: {add_r['stderr']}",
                    "action": "commit_push"}
        commit_r = _run(["git", "commit", "-m", message])
        if not commit_r["ok"]:
            return {"ok": False, "action": "commit_push",
                    "stdout": commit_r["stdout"],
                    "stderr": commit_r["stderr"]}
        push_r = _run(["git", "push"], timeout=30)
        return {
            "ok": push_r["ok"],
            "action": "commit_push",
            "stdout": f"commit: {commit_r['stdout']}\npush: {push_r['stdout']}",
            "stderr": push_r["stderr"] if not push_r["ok"] else "",
        }
    elif action == "log_pretty":
        cmd = ["git", "log", "--oneline", "--graph", "--decorate", "-20", "--no-color"]
    elif action == "diff_file":
        if not file_path:
            return {"ok": False, "error": "diff_file 需要 file_path 参数"}
        cmd = ["git", "diff", "--no-color", "--", file_path]
    elif action in _ALLOWED_ACTIONS:
        cmd = list(_ALLOWED_ACTIONS[action])
    else:
        all_actions = sorted(
            list(_ALLOWED_ACTIONS.keys()) +
            ["commit", "add_file", "checkout", "create_branch",
             "push_upstream", "commit_push", "status_bar",
             "log_pretty", "diff_file"]
        )
        return {"ok": False, "error": f"不支持: {action}。可用: {', '.join(all_actions)}"}

    r = _run(cmd)
    r["action"] = action
    return r
