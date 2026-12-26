"""Git post-commit：写入 chain_log 并投影短记忆（无 agent return 时的开发收尾）。

- SSOT：先 `chain_logger.write_entry`，再 `write_session_memory_from_chain_log`（与 return 路径一致）。
- 环境变量 `SKIP_SESSION_MEMORY_HOOK=1` 跳过。
- 提交标题含 `[skip-memory]`（大小写不敏感）跳过。

修改前置条件:
  - 已配置 `git config core.hooksPath .githooks`（与本仓 `.githooks/post-commit` 配套）
修改约束:
  - 失败不得影响提交结果（由 shell 钩子 `|| true` 保证）；本脚本 exit 0。
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
from pathlib import Path

if sys.stdout.encoding != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from scripts.agent.agent_router_hooks import write_session_memory_from_chain_log  # noqa: E402
from scripts.agent.agent_router_state import get_session_id, read_state  # noqa: E402
from scripts.agent.chain_logger import write_entry  # noqa: E402

_POST_COMMIT_CIP_TIMEOUT_S = 0.2
_POST_COMMIT_CIP_RETRIES = 1


def _git_out(args: list[str]) -> str:
    r = subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        cwd=str(_ROOT),
        timeout=60, encoding="utf-8", errors="replace",
    )
    return (r.stdout or "").strip()


def run_commit_memory_hook() -> int:
    if os.environ.get("SKIP_SESSION_MEMORY_HOOK", "").strip() in ("1", "true", "yes"):
        return 0

    subject = _git_out(["log", "-1", "--pretty=%s"])
    if not subject:
        return 0
    if "[skip-memory]" in subject.lower():
        return 0

    commit_full = _git_out(["rev-parse", "HEAD"])
    if not commit_full:
        return 0

    raw_files = _git_out(["diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD"])
    files = [ln.strip() for ln in raw_files.splitlines() if ln.strip()][:20]
    if not files:
        files = ["-"]

    branch = _git_out(["branch", "--show-current"]) or None

    state = read_state()
    session_id = get_session_id()
    trace_raw = (state.get("trace_id") or "").strip()
    if trace_raw:
        trace_id = trace_raw[:8]
    else:
        trace_id = (session_id or "gitlocal")[:8]

    activation_id = f"git-{commit_full[:12]}"
    summary = (subject.replace("\n", " ").strip())[:40] or "git commit"

    try:
        write_entry(
            trace_id=trace_id,
            agent_id="session-sync",
            agent_name="会话同步",
            status="success",
            phase="git_commit",
            files_touched=files,
            summary=summary,
            session_id=session_id,
            activation_id=activation_id,
            git_branch=branch,
            git_worktree_root=str(_ROOT),
            cip_timeout_s=_POST_COMMIT_CIP_TIMEOUT_S,
            cip_retries=_POST_COMMIT_CIP_RETRIES,
        )
        write_session_memory_from_chain_log(trace_id)
    except Exception:
        return 0
    return 0


def main() -> None:
    raise SystemExit(run_commit_memory_hook())


if __name__ == "__main__":
    main()
