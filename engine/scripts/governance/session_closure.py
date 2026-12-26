"""
session_closure.py — 一键会话闭环（零 Opus 多轮调用）

将 Opus 原本需要 20+ 次 tool call 的闭环流程压缩为 1 次 Shell 调用。
全部步骤纯 Python 串行执行，无 LLM 依赖。

流程:
  1. git add + commit（智能分批：代码/数据/索引）
  2. 索引重建（跳过 knowledge_graph 若超时）
  3. 治理检查（governance check）
  4. 效率打分（efficiency_tracker）
  5. 智能体回收（清理 stale sessions）

用法:
  python scripts/governance/session_closure.py
  python scripts/governance/session_closure.py --skip-index     # 跳过索引重建
  python scripts/governance/session_closure.py --skip-governance # 跳过治理检查
  python scripts/governance/session_closure.py --skip-pseudo-stability # 跳过声明漂移探针
  python scripts/governance/session_closure.py --skip-api-registrar     # 跳过 API→manifest 增量登记
  python scripts/governance/session_closure.py --dry-run         # 预览不执行
  python scripts/governance/session_closure.py --message "feat: xxx"  # 自定义提交消息

修改前置条件:
- 理解 git pre-commit hook 的运行时门禁逻辑
- 理解 build_all_indexes.py 的 --only 参数
修改约束:
- 本脚本不调用任何 LLM，保持零 token 消耗
- 所有输出使用 JSON 格式，便于 Opus 一次性解析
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
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Generator, List

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.chdir(PROJECT_ROOT)

DEFAULT_INDEX_TIMEOUT_SECONDS = 180
DEFAULT_SUBCONSCIOUS_TIMEOUT_SECONDS = 300  # 绝对超时天花板（心跳轮询优先）
DEFAULT_GIT_TIMEOUT_SECONDS = 120

# scheme-2 心跳轮询参数
DEFAULT_HEARTBEAT_IDLE_SECONDS = 45  # 连续无输出超时（秒）→ 子进程可能卡死
DEFAULT_HEARTBEAT_ABSOLUTE_SECONDS = 300  # 绝对超时（秒）→ 总时长天花板

# ── 多窗口并发互斥锁 ──────────────────────────────────
CLOSURE_LOCK_FILE = _KER() / "session_closure.lock"
CLOSURE_LOCK_TIMEOUT_SECONDS = 30
CLOSURE_LOCK_ZOMBIE_SECONDS = 120


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


@contextmanager
def _acquire_closure_lock(timeout_s: float = CLOSURE_LOCK_TIMEOUT_SECONDS) -> Generator[bool, None, None]:
    CLOSURE_LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd = None
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            fd = os.open(str(CLOSURE_LOCK_FILE), os.O_CREAT | os.O_EXCL | os.O_RDWR)
            os.write(fd, f"{os.getpid()} {datetime.now(timezone.utc).isoformat()}".encode("utf-8"))
            break
        except FileExistsError:
            try:
                lock_age = time.time() - CLOSURE_LOCK_FILE.stat().st_mtime
                if lock_age > CLOSURE_LOCK_ZOMBIE_SECONDS:
                    raw = CLOSURE_LOCK_FILE.read_text(encoding="utf-8", errors="replace").strip()
                    parts = raw.split()
                    lock_pid = int(parts[0]) if parts else 0
                    if lock_pid and not _pid_alive(lock_pid):
                        CLOSURE_LOCK_FILE.unlink(missing_ok=True)
                        continue
            except Exception:
                pass
            if time.monotonic() >= deadline:
                break
            time.sleep(0.2)
    try:
        yield fd is not None
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
            try:
                CLOSURE_LOCK_FILE.unlink(missing_ok=True)
            except OSError:
                pass


def _run_with_heartbeat(
    cmd: List[str],
    heartbeat_idle: int = DEFAULT_HEARTBEAT_IDLE_SECONDS,
    heartbeat_absolute: int = DEFAULT_HEARTBEAT_ABSOLUTE_SECONDS,
) -> tuple[int, str, int, List[str]]:
    """Popen + stderr 轮询：读到 [HB] 行就重置空闲计时器。

    返回 (returncode, stdout+stderr, elapsed_seconds, heartbeat_lines)。
    双层死线：
      - 空闲超时：连续 heartbeat_idle 秒无新 [HB] → 子进程可能卡死，返回 -1
      - 绝对超时：总执行时间 > heartbeat_absolute 秒 → 返回 -1

    防 pipe deadlock：stdout+stderr 双管道各开一线程消费。
    """
    started = time.time()
    heartbeat_lines: List[str] = []

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=str(PROJECT_ROOT),
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
    except Exception as e:
        return -2, str(e), 0, []

    last_hb = time.time()
    stdout_chunks: List[str] = []
    stderr_chunks: List[str] = []

    def _drain_stderr():
        nonlocal last_hb
        try:
            for line in proc.stderr:
                stderr_chunks.append(line)
                if line.startswith("[HB]"):
                    last_hb = time.time()
                    heartbeat_lines.append(line.strip())
        except Exception:
            pass

    def _drain_stdout():
        try:
            for line in proc.stdout:
                stdout_chunks.append(line)
        except Exception:
            pass

    stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
    stdout_thread = threading.Thread(target=_drain_stdout, daemon=True)
    stderr_thread.start()
    stdout_thread.start()

    try:
        while proc.poll() is None:
            elapsed = time.time() - started
            idle = time.time() - last_hb

            if elapsed > heartbeat_absolute:
                proc.kill()
                stderr_thread.join(timeout=2)
                stdout_thread.join(timeout=2)
                return (
                    -1,
                    (
                        f"heartbeat absolute timeout ({heartbeat_absolute}s) "
                        f"| hb_lines={len(heartbeat_lines)} | last=[{'…'.join(heartbeat_lines[-3:]) if heartbeat_lines else 'none'}]"
                    ),
                    int(elapsed),
                    heartbeat_lines,
                )

            if idle > heartbeat_idle:
                proc.kill()
                stderr_thread.join(timeout=2)
                stdout_thread.join(timeout=2)
                return (
                    -1,
                    (
                        f"heartbeat idle timeout ({heartbeat_idle}s) "
                        f"| hb_lines={len(heartbeat_lines)} | last=[{'…'.join(heartbeat_lines[-3:]) if heartbeat_lines else 'none'}]"
                    ),
                    int(elapsed),
                    heartbeat_lines,
                )

            time.sleep(0.3)

        stderr_thread.join(timeout=2)
        stdout_thread.join(timeout=2)
    except Exception as e:
        proc.kill()
        stderr_thread.join(timeout=2)
        stdout_thread.join(timeout=2)
        return -2, str(e), int(time.time() - started), heartbeat_lines

    combined = "".join(stdout_chunks) + "".join(stderr_chunks)
    return proc.returncode, combined.strip(), int(time.time() - started), heartbeat_lines


RUNTIME_BLOCKED = {
    # 自动重建索引（session_closure 自己重建的产物）
    "data/block_index.json",
    "data/call_graph.json",
    "data/code_index.json",
    "data/doc_index.json",
    "data/hotspot_index.json",
    # 运行时日志/诊断/报告/截图 — 每次运行都会变，不应进 repo
    "data/launcher_journal/",
    "data/debug/",
    "data/diagnostics/",
    "reports/",
    "cookies.txt",
    "onetake-videos-page.png",
    # 蒸馏/内部治理缓存
    "data/cognitive_distill/",
    "data/dazhi/",
    # Cursor session 运行时记录（docs/_cursor_session/ 保持排除）
    "docs/_cursor_session/",
    # data/ 根级临时/诊断脚本（_ 前缀 = 一次性探针，非持久资产）
    "data/_",
    # 仓库根级临时脚本
    "_tmp_",
}


def _make_git_cmd(cmd: list[str]) -> list[str]:
    """注入 --no-optional-locks，防多窗口并发抢锁挂死。
    仅对读类子命令注入（status/add/commit/diff/log/show/stash list 等）；
    不注入 push/fetch/merge/gc（需持锁保证一致性）。
    """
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
        "cherry",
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


def _run(cmd: list[str], timeout: int = 60, retry: bool = False) -> tuple[int, str]:
    cmd = _make_git_cmd(cmd)
    try:
        r = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=str(PROJECT_ROOT),
            encoding="utf-8",
            errors="replace",
        )
        if r.returncode != 0 and not retry:
            # 超时+网络/锁竞争时重试1次（2s退避）
            import time as _time

            _time.sleep(2)
            r2 = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                cwd=str(PROJECT_ROOT),
                encoding="utf-8",
                errors="replace",
            )
            if r2.returncode == 0:
                return r2.returncode, (r2.stdout + r2.stderr).strip()
        return r.returncode, (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        if not retry:
            import time as _time

            _time.sleep(2)
            try:
                r2 = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    cwd=str(PROJECT_ROOT),
                    encoding="utf-8",
                    errors="replace",
                )
                return r2.returncode, (r2.stdout + r2.stderr).strip()
            except subprocess.TimeoutExpired:
                return -1, f"timeout after {timeout}s (retry also timed out)"
            except Exception as e2:
                return -2, str(e2)
        return -1, f"timeout after {timeout}s"
    except Exception as e:
        return -2, str(e)


def _git_status() -> list[dict]:
    """Parse `git status --porcelain`. Format: XY<space>filename (XY = 2 chars)."""
    code, out = _run(["git", "status", "--porcelain"])
    if code != 0:
        return []
    items = []
    for line in out.splitlines():
        if len(line) < 4:
            continue
        status = line[:2]
        path = line[2:].lstrip().strip('"')
        if not path:
            continue
        items.append({"status": status.strip(), "path": path})
    return items


def _owner_claimed_paths() -> list[str]:
    """P2 集成: 查询当前被别 agent 认领的路径 · 这些不进任何 batch。"""
    try:
        from scripts.governance.agent_owner_registry import get_claimed_paths_by_others

        return [p for p, _, _ in get_claimed_paths_by_others()]
    except Exception:
        return []


def _classify_changes(items: list[dict]) -> dict[str, list[str]]:
    """Split changes into commit batches.

    Categories (priority order, first match wins):
      1. claimed_by_others — agent_owner_registry 归属保护
      2. runtime_blocked  — 运行时诊断/日志/自动重建索引，永不提交
      3. rules            — .cursor/rules/*.mdc，自动提交
      4. data             — data/ 下的运行时快照/业务数据(.jsonl 等)，默认 hold_back
      5. docs             — docs/**，平台层面设计文档，默认自动提交
      6. code             — 余下全算代码(api/services/scripts/config/...)，默认自动提交
    """
    code_files, data_files, rule_files, doc_files = [], [], [], []
    runtime_files, claimed_files = [], []
    try:
        from scripts.governance.agent_owner_registry import is_claimed_by_other, get_claimed_paths_by_others

        claims = get_claimed_paths_by_others()
    except Exception:
        claims = []
        is_claimed_by_other = None  # type: ignore

    for item in items:
        p = item["path"].replace("\\", "/")
        if is_claimed_by_other and claims:
            hit, owner, _ = is_claimed_by_other(p, claims=claims)
            if hit:
                claimed_files.append(f"{p} (owner={owner})")
                continue
        # runtime_blocked: 前缀匹配（含 data/_ 和 _tmp_ 前缀）
        if any(
            p.startswith(bl) or p == bl.rstrip("/")
            for bl in RUNTIME_BLOCKED
        ):
            runtime_files.append(p)
        elif p.startswith(".cursor/") or p.endswith(".mdc"):
            rule_files.append(p)
        elif p.startswith("data/"):
            data_files.append(p)
        elif p.startswith("docs/"):
            doc_files.append(p)
        else:
            code_files.append(p)
    return {
        "code": code_files,
        "data": data_files,
        "rules": rule_files,
        "docs": doc_files,
        "runtime_blocked": runtime_files,
        "claimed_by_others": claimed_files,
    }


def _smart_commit(
    files: list[str],
    message: str,
    force: bool = False,
    dry_run: bool = False,
    timeout: int = DEFAULT_GIT_TIMEOUT_SECONDS,
) -> dict:
    if not files:
        return {"ok": True, "skipped": True, "reason": "no files"}
    # P0: index 排他锁检查 — 其他进程持锁时跳过，防暂存区覆写竞态
    from scripts.governance.index_lock import is_index_locked, get_lock_info
    if is_index_locked():
        info = get_lock_info()
        holder = info.get("holder", "?")
        remaining = info.get("remaining_seconds", "?")
        from scripts.hooks.compass import format_and_write
        format_and_write(
            "CP-011",
            f"index 排他锁被 {holder} 持有（剩余 {remaining}s）",
            f"等待 {remaining}s 后重试，或用 safe_commit.py 原子化提交",
            ["scripts/governance/index_lock.py", "AGENTS.md §5.4"],
        )
        return {
            "ok": False, "step": "index_locked",
            "error": f"index lock held by {holder} ({remaining}s remaining)",
        }
    add_cmd = ["git", "add"] + (["-f"] if force else []) + ["--"] + files
    if dry_run:
        return {"ok": True, "dry_run": True, "files": len(files), "cmd": " ".join(add_cmd)}
    code, out = _run(add_cmd, timeout=timeout)
    if code != 0:
        return {"ok": False, "step": "add", "error": out, "timeout_seconds": timeout}
    # ── git index race 防御：二次校验 staged 文件是否只有本批 ──
    code_s, staged_out = _run(["git", "diff", "--cached", "--name-only"], timeout=10)
    if code_s == 0:
        staged_paths = set(p.strip().replace("\\", "/") for p in staged_out.splitlines() if p.strip())
        expected_paths = set(p.replace("\\", "/") for p in files)
        unexpected = staged_paths - expected_paths
        if unexpected:
            _run(["git", "reset", "HEAD", "--", "."], timeout=10)
            return {
                "ok": False,
                "step": "index_race",
                "error": f"staged files contain unexpected: {sorted(unexpected)[:10]}",
                "detail": "多窗口 git index race：其他窗口的 git add 串台了本窗口的 index",
                "recovery": "已执行 git reset HEAD .，请重试",
            }
    code, out = _run(["git", "commit", "-m", message], timeout=timeout)
    if code != 0:
        if "nothing to commit" in out:
            return {"ok": True, "skipped": True, "reason": "nothing to commit"}
        return {"ok": False, "step": "commit", "error": out[:500], "timeout_seconds": timeout}
    sha = ""
    for line in out.splitlines():
        if line.strip().startswith("["):
            parts = line.strip().split()
            if len(parts) >= 2:
                sha = parts[1].rstrip("]")
            break
    return {"ok": True, "sha": sha, "files": len(files), "timeout_seconds": timeout}


def step_git_commit(
    custom_message: str | None,
    dry_run: bool,
    commit_code: bool = True,
    commit_docs: bool = True,
    commit_data: bool = False,
    git_timeout: int = DEFAULT_GIT_TIMEOUT_SECONDS,
) -> dict:
    """会话收尾的 git 批量提交。

    提交策略（2026-05-21 重构，对齐大王「代码+文档→提交」原则）:
      - code 批:   **默认自动提交**（api/services/scripts/config 等，含 .py/.js/.ts/.html/.css/.yaml...）
      - docs 批:   **默认自动提交**（docs/** 设计文档/ADR/平台规划）
      - rules 批:  **默认自动提交**（.cursor/rules/*.mdc，规则独立流程）
      - data 批:   **默认 hold-back**（data/ 下运行时快照/业务数据/探测脚本/诊断输出等）

    设计意图:
      - docs/ 是平台知识资产，与代码同等对待——提交即归档，不可漏。
      - data/ 下绝大多数是运行时产物、一次性探针、业务快照——默认不进仓库，
        只当大王显式 --commit-data 或手动 git add 后才会进入。
      - 如需精细控制仍然可用 --commit-code/--commit-data 显式开关。
    """
    items = _git_status()
    if not items:
        return {"ok": True, "total_changes": 0, "commits": []}

    batches = _classify_changes(items)
    commits = []
    held_back: dict[str, list[str]] = {}

    # --- code batch: 默认自动提交 ---
    if batches.get("code"):
        if commit_code:
            msg = custom_message or "chore: session closure — code changes"
            r = _smart_commit(batches["code"], msg, dry_run=dry_run, timeout=git_timeout)
            commits.append({"batch": "code", **r})
        else:
            held_back.setdefault("code", batches["code"])
            commits.append(
                {
                    "batch": "code",
                    "ok": True,
                    "skipped": True,
                    "reason": "opt_out",
                    "files": len(batches["code"]),
                    "hint": "代码层改动被显式跳过 · 可用 --commit-code 恢复自动提交",
                }
            )

    # --- docs batch: 默认自动提交 ---
    if batches.get("docs"):
        if commit_docs:
            msg = "chore(docs): session closure — documentation changes"
            r = _smart_commit(batches["docs"], msg, dry_run=dry_run, timeout=git_timeout)
            commits.append({"batch": "docs", **r})
        else:
            held_back.setdefault("docs", batches["docs"])
            commits.append(
                {
                    "batch": "docs",
                    "ok": True,
                    "skipped": True,
                    "reason": "opt_out",
                    "files": len(batches["docs"]),
                    "hint": "文档改动被显式跳过 · 可用 --commit-docs 恢复自动提交",
                }
            )

    # --- rules batch: 始终自动提交 ---
    if batches.get("rules"):
        r = _smart_commit(
            batches["rules"],
            "chore(rules): update cursor rules",
            force=True,
            dry_run=dry_run,
            timeout=git_timeout,
        )
        commits.append({"batch": "rules", **r})

    # --- data batch: 默认 hold-back ---
    if batches.get("data"):
        if commit_data:
            r = _smart_commit(
                batches["data"],
                "chore(data): snapshot state and data files",
                dry_run=dry_run,
                timeout=git_timeout,
            )
            commits.append({"batch": "data", **r})
        else:
            held_back.setdefault("data", batches["data"])
            commits.append(
                {
                    "batch": "data",
                    "ok": True,
                    "skipped": True,
                    "reason": "held_back_default",
                    "files": len(batches["data"]),
                    "hint": "数据层改动默认不自动 commit · 用 --commit-data 显式打开 · 或人手 git add",
                }
            )

    result = {
        "ok": all(c.get("ok") for c in commits),
        "total_changes": len(items),
        "runtime_blocked": len(batches["runtime_blocked"]),
        "commits": commits,
    }
    if held_back:
        result["held_back"] = {k: v[:20] for k, v in held_back.items()}
        result["held_back_counts"] = {k: len(v) for k, v in held_back.items()}
    if batches.get("claimed_by_others"):
        result["claimed_by_others"] = batches["claimed_by_others"][:20]
        result["claimed_by_others_count"] = len(batches["claimed_by_others"])
    return result


def step_rebuild_indexes(skip: bool, timeout: int = DEFAULT_INDEX_TIMEOUT_SECONDS) -> dict:
    if skip:
        return {"ok": True, "skipped": True}
    fast_targets = ["doc", "code", "call", "hotspot", "block", "chain"]
    results = {}
    for target in fast_targets:
        cmd = [sys.executable, "scripts/search/build_all_indexes.py", "--only", target]
        started = time.time()
        code, out = _run(
            cmd,
            timeout=timeout,
        )
        elapsed = round(time.time() - started, 1)
        last_line = out.strip().splitlines()[-1] if out.strip() else ""
        results[target] = {
            "ok": code == 0,
            "exit_code": code,
            "elapsed_seconds": elapsed,
            "timeout_seconds": timeout,
            "command": " ".join(cmd),
            "summary": last_line[:200],
        }
    return {"ok": all(r["ok"] for r in results.values()), "indexes": results}


def step_rebuild_indexes_fire_and_forget(skip: bool) -> dict:
    """索引重建 fire-and-forget：轻索引同步跑，重型索引后台线程不阻塞闭合。

    D6 收束修复——原串行跑 doc+code+call+hotspot+block+chain 约 315s，
    现 doc/block/chain 同步（~23s），code/call/hotspot 扔 daemon 线程后台。
    """
    if skip:
        return {"ok": True, "skipped": True}

    light_targets = ["doc", "block", "chain"]
    heavy_targets = ["code", "call", "hotspot"]
    results = {}
    bg_threads: list[threading.Thread] = []

    # 轻索引同步跑
    for target in light_targets:
        cmd = [sys.executable, "scripts/search/build_all_indexes.py", "--only", target]
        started = time.time()
        code, out = _run(cmd, timeout=DEFAULT_INDEX_TIMEOUT_SECONDS)
        elapsed = round(time.time() - started, 1)
        last_line = out.strip().splitlines()[-1] if out.strip() else ""
        results[target] = {
            "ok": code == 0,
            "exit_code": code,
            "elapsed_seconds": elapsed,
            "summary": last_line[:200],
            "mode": "sync",
        }

    # 重型索引进 daemon 线程后台跑
    for target in heavy_targets:

        def _bg_build(tgt=target):
            cmd = [sys.executable, "scripts/search/build_all_indexes.py", "--only", tgt]
            started = time.time()
            code, out = _run(cmd, timeout=DEFAULT_INDEX_TIMEOUT_SECONDS)
            elapsed = round(time.time() - started, 1)
            last_line = out.strip().splitlines()[-1] if out.strip() else ""
            results[tgt] = {
                "ok": code == 0,
                "exit_code": code,
                "elapsed_seconds": elapsed,
                "summary": last_line[:200],
                "mode": "background",
            }

        t = threading.Thread(target=_bg_build, daemon=True)
        t.start()
        bg_threads.append(t)

    return {
        "ok": all(r["ok"] for r in results.values()),
        "indexes": results,
        "background_count": len(heavy_targets),
        "note": f"重型索引 {heavy_targets} 已投递后台线程，不计入 all_ok 判定",
    }


def step_api_registrar(skip: bool) -> dict:
    """API→manifest 增量登记（幂等 apply）；在假稳探针之前跑，自动收敛 C4。

    零 LLM，仅扫代码里注册的路由并追加到 `capability_manifest.dimensions.api_surface`。
    """
    if skip:
        return {"ok": True, "skipped": True}
    code, out = _run(
        [sys.executable, "scripts/governance/api_capability_registrar.py", "--apply"],
        timeout=60,
    )
    new_entries = None
    candidates = None
    if code == 0 and out.strip():
        try:
            data = json.loads(out)
            new_entries = data.get("new_entries")
            candidates = data.get("candidates")
        except Exception:
            pass
    return {
        "ok": code == 0,
        "exit_code": code,
        "candidates": candidates,
        "new_entries": new_entries,
        "log_tail": out.strip()[-200:] if out else "",
    }


def step_pseudo_stability_probe(skip: bool) -> dict:
    """声明漂移 / 假稳识别（零 LLM）；报告写入 data/governance/pseudo_stability_report.json。"""
    if skip:
        return {"ok": True, "skipped": True}
    code, out = _run(
        [sys.executable, "scripts/governance/pseudo_stability_probe.py"],
        timeout=120,
    )
    total = None
    report_path = PROJECT_ROOT / "data" / "governance" / "pseudo_stability_report.json"
    if report_path.exists():
        try:
            data = json.loads(report_path.read_text(encoding="utf-8"))
            total = data.get("summary", {}).get("total")
        except Exception:
            pass
    return {
        "ok": code == 0,
        "exit_code": code,
        "total_drifts": total,
        "log_tail": out.strip()[-300:] if out else "",
    }


def step_governance_check(skip: bool) -> dict:
    # 2026-09-21 退场（GOVERNANCE_ENTRY_DIAGNOSIS_20260921 方案A）：原实现 subprocess 调
    # scripts/governance/governance.py check——该入口为僵尸（6 注册项 5 死，check 全跳过后
    # 还报「全部通过」），本 step 长期输出假绿。真探针已是隔壁的 pseudo_stability_probe step，
    # 本 step 纯冗余 → 删除调用链。保留函数位以兼容旧 report 消费方，返回明确的 retired 语义。
    return {"ok": True, "retired": True, "reason": "governance.py entry removed 2026-09-21 (MOLT 方案A)"}


def step_efficiency_score() -> dict:
    code, out = _run(
        [sys.executable, "scripts/governance/efficiency_tracker.py"],
        timeout=30,
    )
    if code != 0:
        return {"ok": False, "error": out[:300]}
    try:
        data = json.loads(out)
        return {
            "ok": True,
            "overall": data.get("overall"),
            "cost": data.get("cost_index"),
            "speed": data.get("speed_index"),
            "quality": data.get("quality_index"),
            "bottleneck": data.get("bottleneck"),
        }
    except Exception:
        return {"ok": True, "raw": out[:300]}


def step_recycle_agents() -> dict:
    try:
        from scripts.agent.agent_router_state import cleanup_stale_sessions, get_session_id, read_state

        sid = get_session_id()
        cleaned = cleanup_stale_sessions(session_id=sid)
        state = read_state()
        active = state.get("active_agents", [])
        return {
            "ok": True,
            "session_id": sid,
            "stale_cleaned": cleaned,
            "remaining_active": len(active),
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}


def step_refresh_living_kg(tmp_dir: str | None = None) -> dict:
    """刷新流水线引擎活知识图谱（Living KG）· 24h TTL 自动保鲜。

    检测 data/pipeline_engine_living_kg.json 的 generated_at，
    若漂移 > 24h 则重新运行 build_pipeline_engine_living_kg.py。
    V0.1 策略：读 git + 手工硬编码状态，不接运行时 DB。
    """
    try:
        kg_path = PROJECT_ROOT / "data" / "pipeline_engine_living_kg.json"
        if not kg_path.exists():
            return {"ok": True, "refreshed": False, "reason": "living_kg_not_found"}
        try:
            data = json.loads(kg_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, ValueError):
            return {"ok": False, "error": "living_kg_parse_failed"}
        generated_at = data.get("generated_at")
        if not generated_at:
            return {"ok": True, "refreshed": False, "reason": "no_generated_at"}
        try:
            gen_time = datetime.fromisoformat(generated_at.replace("Z", "+00:00"))
        except (ValueError, TypeError):
            return {"ok": True, "refreshed": False, "reason": "bad_timestamp_format"}
        age_s = (datetime.now(timezone.utc) - gen_time).total_seconds()
        if age_s <= 86400:
            return {"ok": True, "refreshed": False, "reason": "fresh", "age_hours": round(age_s / 3600, 1)}
        code, out = _run(
            [sys.executable, "scripts/kg/build_pipeline_engine_living_kg.py"],
            timeout=60,
        )
        if code == 0:
            return {"ok": True, "refreshed": True, "age_hours": round(age_s / 3600, 1), "output": out[:400]}
        return {"ok": False, "refreshed": False, "error": out[:400]}
    except Exception as e:
        return {"ok": True, "refreshed": False, "error": str(e)}


def step_evolve_session(dry_run: bool = False) -> dict:
    """711 自进化主链：spot→lineage、边界、慢记忆（零 LLM）。"""
    try:
        code, out = _run(
            [sys.executable, "scripts/governance/session_evolve_step.py"] + (["--dry-run"] if dry_run else []),
            timeout=90,
        )
        if code == 0 and out.strip():
            try:
                return {"ok": True, **json.loads(out)}
            except json.JSONDecodeError:
                return {"ok": True, "raw": out[:400]}
        return {"ok": False, "exit_code": code, "error": out[:400]}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def step_refresh_subconscious(timeout: int = DEFAULT_SUBCONSCIOUS_TIMEOUT_SECONDS, skip_llm: bool = True) -> dict:
    """刷新潜意识信号包（干净态），确保新窗口默认不继承上轮任务上下文。

    方案2 治本：用 Popen+stderr 心跳轮询替代硬 deadline。
    - 子进程打印 [HB] 行到 stderr → 父进程每次读到就重置空闲计时器
    - 双层死线：空闲超时（45s 无脉冲）| 绝对超时（300s 总时长）
    - timeout 参数保留为绝对超时天花板（默认 60→改为控制绝对超时，但心跳优先）
    - closure_blocking 保持 false
    """
    try:
        cmd = [sys.executable, "scripts/agent/subconscious_loader.py", "--force", "--clean"]
        if skip_llm:
            cmd.append("--skip-llm")
        started = time.time()
        code, out, elapsed, hb_lines = _run_with_heartbeat(
            cmd,
            heartbeat_idle=DEFAULT_HEARTBEAT_IDLE_SECONDS,
            heartbeat_absolute=max(timeout, DEFAULT_HEARTBEAT_ABSOLUTE_SECONDS),
        )
        if code == 0:
            try:
                data = json.loads(out)
                return {
                    "ok": True,
                    "injected_to": data.get("injected_to", ""),
                    "inject_mode": "clean",
                    "cache_hit": False,
                    "elapsed_seconds": elapsed,
                    "timeout_seconds": timeout,
                    "absolute_timeout": max(timeout, DEFAULT_HEARTBEAT_ABSOLUTE_SECONDS),
                    "heartbeat_lines": len(hb_lines),
                    "command": " ".join(cmd),
                    "closure_blocking": False,
                }
            except Exception:
                return {
                    "ok": True,
                    "raw": out[:200],
                    "elapsed_seconds": elapsed,
                    "timeout_seconds": timeout,
                    "heartbeat_lines": len(hb_lines),
                    "command": " ".join(cmd),
                    "closure_blocking": False,
                }
        return {
            "ok": False,
            "error": out[:300],
            "elapsed_seconds": elapsed,
            "timeout_seconds": timeout,
            "heartbeat_lines": len(hb_lines),
            "hb_tail": hb_lines[-5:] if hb_lines else [],
            "command": " ".join(cmd),
            "closure_blocking": False,
            "next_suggestion": "可单跑该 command；若仍慢，先保留 partial closure 并新窗口处理心智续杯。",
        }
    except Exception as e:
        return {
            "ok": False,
            "error": str(e),
            "timeout_seconds": timeout,
            "closure_blocking": False,
        }


def _cleanup_stale_subconscious_files() -> dict:
    """Closure retains recent/current/referenced shards and reaps only expired files."""
    from utils.subconscious_files import cleanup_stale_subconscious_files

    try:
        return cleanup_stale_subconscious_files(PROJECT_ROOT / ".cursor" / "rules")
    except (OSError, ValueError) as exc:
        return {"ok": False, "error": str(exc), "cleaned": 0}


def step_refresh_session_mind() -> dict:
    """闭环收尾后强制刷新一次会话续杯快照。"""
    try:
        code, out = _run(
            [sys.executable, "scripts/agent/session_mind_snapshot.py"],
            timeout=30,
        )
        if code == 0:
            try:
                data = json.loads(out)
                return {
                    "ok": True,
                    "json_path": data.get("json_path", ""),
                    "md_path": data.get("md_path", ""),
                    "resume_recommended": bool(data.get("resume_recommended")),
                }
            except Exception:
                return {"ok": True, "raw": out[:200]}
        return {"ok": False, "error": out[:300]}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def main() -> int:
    parser = argparse.ArgumentParser(description="一键会话闭环")
    parser.add_argument("--skip-index", action="store_true", help="跳过索引重建")
    parser.add_argument("--skip-governance", action="store_true", help="跳过治理检查")
    parser.add_argument("--skip-pseudo-stability", action="store_true", help="跳过声明漂移探针")
    parser.add_argument("--skip-api-registrar", action="store_true", help="跳过 API→manifest 增量登记")
    parser.add_argument("--dry-run", action="store_true", help="预览不执行")
    parser.add_argument("--message", "-m", type=str, default=None, help="自定义提交消息")
    parser.add_argument(
        "--index-timeout",
        type=int,
        default=DEFAULT_INDEX_TIMEOUT_SECONDS,
        help="单个索引构建超时(秒)",
    )
    parser.add_argument(
        "--subconscious-timeout",
        type=int,
        default=DEFAULT_SUBCONSCIOUS_TIMEOUT_SECONDS,
        help="潜意识干净态刷新超时(秒)",
    )
    parser.add_argument(
        "--git-timeout",
        type=int,
        default=DEFAULT_GIT_TIMEOUT_SECONDS,
        help="closure 内部 git add/commit 超时(秒)",
    )
    parser.add_argument(
        "--commit-code",
        action="store_true",
        default=True,
        help="自动提交代码层(api/services/scripts/config...) · 默认开启 · 用 --no-commit-code 关闭",
    )
    parser.add_argument(
        "--no-commit-code",
        action="store_false",
        dest="commit_code",
        help="显式跳过代码层自动提交",
    )
    parser.add_argument(
        "--commit-docs",
        action="store_true",
        default=True,
        help="自动提交文档层(docs/**) · 默认开启 · 用 --no-commit-docs 关闭",
    )
    parser.add_argument(
        "--no-commit-docs",
        action="store_false",
        dest="commit_docs",
        help="显式跳过文档层自动提交",
    )
    parser.add_argument(
        "--commit-data",
        action="store_true",
        default=False,
        help="Opt-in: 显式允许提交数据层(data/ 下) · 默认 hold-back",
    )
    parser.add_argument(
        "--skip-llm",
        action="store_true",
        help="跳过 vLLM 远端调用（闭环路径零远端依赖）",
    )
    args = parser.parse_args()

    with _acquire_closure_lock() as locked:
        if not locked:
            report = {
                "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "dry_run": args.dry_run,
                "ok": False,
                "skipped": True,
                "reason": "session_closure_lock_busy",
                "hint": "另一个窗口正在执行 session_closure，请稍后重试",
                "next_action": "retry",
            }
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0

        return _run_closure(args)


def _run_closure(args: argparse.Namespace) -> int:
    t0 = time.time()
    report: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "dry_run": args.dry_run,
    }

    def _step(name: str, fn, *a, **kw):
        t1 = time.time()
        print(f"[closure] {name}...", end=" ", flush=True)
        result = fn(*a, **kw)
        dt = round(time.time() - t1, 1)
        ok = "ok" if result.get("ok") else "fail/skip"
        print(f"{ok} ({dt}s)", flush=True)
        return result

    report["git_commit"] = _step(
        "git_commit",
        step_git_commit,
        args.message,
        args.dry_run,
        commit_code=args.commit_code,
        commit_docs=args.commit_docs,
        commit_data=args.commit_data,
        git_timeout=args.git_timeout,
    )
    report["indexes"] = _step("indexes", step_rebuild_indexes_fire_and_forget, args.skip_index)
    report["governance"] = _step("governance", step_governance_check, args.skip_governance)
    report["api_registrar"] = _step("api_registrar", step_api_registrar, args.skip_api_registrar)
    report["pseudo_stability"] = _step("pseudo_stability", step_pseudo_stability_probe, args.skip_pseudo_stability)
    report["efficiency"] = _step("efficiency", step_efficiency_score)
    report["recycle"] = _step("recycle", step_recycle_agents)
    report["evolve_step"] = _step("evolve", step_evolve_session, dry_run=args.dry_run)
    report["living_kg"] = _step("living_kg", step_refresh_living_kg)
    report["subconscious"] = _step(
        "subconscious",
        step_refresh_subconscious,
        args.subconscious_timeout,
        skip_llm=args.skip_llm,
    )
    report["subconscious_cleanup"] = _step("subconscious_cleanup", _cleanup_stale_subconscious_files)
    report["session_mind"] = _step("session_mind", step_refresh_session_mind)

    elapsed = round(time.time() - t0, 1)
    report["elapsed_seconds"] = elapsed
    # 索引重建已后台化（fire-and-forget），不阻塞 all_ok
    report["all_ok"] = all(report[k].get("ok", False) for k in ("git_commit", "governance", "efficiency", "recycle"))
    report["next_action"] = "done" if report["all_ok"] else "new_chat"
    report["next_action_hint"] = (
        "全闭环，本轮对话可自然结束，不生成接力提示词。"
        if report["all_ok"]
        else "闭环不完整，请开新对话窗口（Ctrl+Shift+L）继续，接力提示词见 handoff_prompt 字段。"
    )

    brief_parts = []
    gc = report["git_commit"]
    committed = sum(1 for c in gc.get("commits", []) if c.get("sha"))
    brief_parts.append(f"git:{committed}commits/{gc.get('total_changes',0)}changes")
    idx = report["indexes"]
    if idx.get("skipped"):
        brief_parts.append("idx:skipped")
    else:
        ok_count = sum(1 for v in idx.get("indexes", {}).values() if v.get("ok"))
        bg = idx.get("background_count", 0)
        brief_parts.append(f"idx:{ok_count}/{len(idx.get('indexes', {}))}sync+{bg}bg")
    gov = report["governance"]
    if gov.get("skipped"):
        brief_parts.append("gov:skipped")
    else:
        brief_parts.append(f"gov:{'pass' if gov.get('ok') else 'fail'}")
    eff = report["efficiency"]
    brief_parts.append(f"eff:{eff.get('overall', '?')}")
    reg = report.get("api_registrar") or {}
    if reg.get("skipped"):
        brief_parts.append("reg:skipped")
    else:
        brief_parts.append(f"reg:+{reg.get('new_entries', '?')}")
    ps = report.get("pseudo_stability") or {}
    if ps.get("skipped"):
        brief_parts.append("drift:skipped")
    else:
        brief_parts.append(f"drift:{ps.get('total_drifts', '?')}")
    ev = report["evolve_step"]
    brief_parts.append(f"evo:{'ok' if ev.get('ok') else 'fail'}")
    sub = report["subconscious"]
    brief_parts.append(f"sub:{'ok' if sub.get('ok') else 'fail'}")
    sm = report["session_mind"]
    brief_parts.append(f"mind:{'ok' if sm.get('ok') else 'fail'}")
    brief_parts.append(f"{elapsed}s")
    brief_parts.append(f"→{'全闭环' if report['all_ok'] else '请开新窗口'}")
    report["brief"] = " | ".join(brief_parts)

    # ── 新窗口接力提示词（仅 next_action=new_chat 时生成）──
    if report["next_action"] == "new_chat":
        handoff_prompt = _build_handoff_prompt(report)
        if handoff_prompt:
            report["handoff_prompt"] = handoff_prompt
            report["handoff_prompt_hint"] = "复制以上 handoff_prompt 全文，粘贴到新 Cursor 窗口第一条消息，即可无缝接力"

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["all_ok"] else 1


def _build_handoff_prompt(report: dict) -> str | None:
    """从闭环报告 + active_snapshot + 最近 git log 拼装新窗口接力提示词。

    只取 already-existing 的零 LLM 数据源：
      - active_snapshot.md → north_star / current_focus / in_progress_todos / open_questions
      - report → efficiency / governance / brief
      - git log 最近 3 条 commit
    """
    from pathlib import Path as _Path

    lines: list[str] = []
    lines.append("【新窗口接力 · 无缝衔接提示词】")
    lines.append("")

    # 1. 北极星 + 当前焦点（从 active_snapshot 读取）
    snapshot_md = _Path("data/session_context/active_snapshot.md")
    north_star = ""
    current_focus = ""
    if snapshot_md.exists():
        content = snapshot_md.read_text(encoding="utf-8", errors="replace")
        for raw in content.splitlines():
            line = raw.strip()
            if line.startswith("focus:") and not current_focus:
                current_focus = line.removeprefix("focus:").strip()
            if line.startswith("北极星") or line.startswith("north_star"):
                north_star = line.split(":", 1)[-1].strip().strip("`")
    if north_star:
        lines.append(f"## 北极星")
        lines.append(north_star)
        lines.append("")
    if current_focus:
        lines.append(f"## 当前焦点")
        lines.append(f"上一窗口正在处理：{current_focus}")
        lines.append("")

    # 2. 治理状态摘要（从 report 的 brief 提取）
    brief = report.get("brief", "")
    if brief:
        lines.append("## 闭环状态")
        lines.append(f"`{brief}`")
        lines.append("")

    # 3. 最近 commit 指针
    import subprocess as _sp

    try:
        r = _sp.run(
            ["git", "log", "--oneline", "-3", "--no-decorate"],
            capture_output=True,
            text=True,
            timeout=10,
            encoding="utf-8",
            errors="replace",
        )
        if r.returncode == 0 and r.stdout.strip():
            lines.append("## 最近 commit")
            for commit_line in r.stdout.strip().splitlines():
                lines.append(f"  {commit_line.strip()}")
            lines.append("")
    except Exception:
        pass

    # 4. 新窗口第一动作模板
    lines.append("## 新窗口第一动作")
    lines.append("1. 先跑 `python scripts/agent/agent_router.py gate` 感知系统状态")
    lines.append("2. 读 `data/session_context/active_snapshot.md` 确认心智锚点")
    lines.append("3. 若需继续上轮任务：`python scripts/agent/subconscious_loader.py --carry-over`")
    lines.append("4. 按大王当前指令推进")

    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
