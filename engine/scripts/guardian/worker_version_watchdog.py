"""
Worker 版本看守 (L3.5) — Git HEAD 轮询 + 优雅重启

ADR: docs/adr/ADR-0197-worker-lifecycle-code-drift-auto-restart.md
设计: 独立进程运行，检测 develop 分支代码变更后向 worker 发送优雅退出信号

协议:
- 每 30s 轮询 git rev-parse HEAD
- HEAD 变更 → 读取 worker PID 文件 → 发送 SIGTERM (Windows: CTRL_BREAK_EVENT)
- Worker 收到信号后: drain 当前任务 → checkpoint → exit
- NSSM AppExit Restart 自动拉起新进程 → 加载最新代码

启动:
  python scripts/guardian/worker_version_watchdog.py
  # 可选: 通过 env 覆盖配置
  # SIQQIS_WORKER_WATCHDOG_POLL_INTERVAL=30
  # SIQQIS_WORKER_WATCHDOG_DISABLED=1  # 禁用
"""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# ── 配置 ──────────────────────────────────────────────────────────────────────

DEFAULT_POLL_INTERVAL = 30  # 秒
DEFAULT_GRACEFUL_TIMEOUT = 300  # 优雅退出最长等待
DEFAULT_BRANCH_RESTRICT = "develop"

# ADR-0226: 熔断器配置
CIRCUIT_BREAKER_MAX_FAILURES = 5  # 连续 git 失败次数上限

# Exit codes — ADR-0197 §3.3 SSOT
# 本文件定义协议常量；实际消费方:
#   - worker (start_execution_worker.py EXIT_CODE_VERSION_RESTART) 通过 marker 文件机制 exit 42
#   - NSSM 注册 (nssm_register_version_watchdog.ps1) AppExit 策略
EXIT_CODE_VERSION_RESTART = 42
EXIT_CODE_ERROR = 1

# 状态文件持久化
_STATE_ROOT = os.environ.get("SIQQIS_STORAGE_ROOT", os.getcwd())
_STATE_DIR = os.path.join(_STATE_ROOT, "data", "governance")
_STATE_FILE = os.path.join(_STATE_DIR, "version_watchdog_state.json")

# git 连续失败计数器（内存）
_git_consecutive_failures = 0

# 熔断器状态文件
_CIRCUIT_FILE = os.path.join(_STATE_DIR, "version_watchdog_circuit.json")


def _get_poll_interval() -> int:
    try:
        return int(os.environ.get("SIQQIS_WORKER_WATCHDOG_POLL_INTERVAL", DEFAULT_POLL_INTERVAL))
    except (ValueError, TypeError):
        return DEFAULT_POLL_INTERVAL


def _is_disabled() -> bool:
    if os.environ.get("SIQQIS_WORKER_WATCHDOG_DISABLED", "") in ("1", "true", "yes"):
        return True
    # ADR-0226: 启动时检查持久化熔断器状态，防止 NSSM Restart 后熔断丢失
    try:
        if os.path.isfile(_CIRCUIT_FILE):
            import json
            with open(_CIRCUIT_FILE, "r") as f:
                circuit = json.load(f)
            if circuit.get("disabled"):
                logger.warning(
                    "[version_watchdog] Circuit breaker persisted: disabled (reason: %s, ts: %s)",
                    circuit.get("reason", "unknown"), circuit.get("ts", "unknown"),
                )
                return True
    except Exception:
        pass
    return False


def _ensure_git_safe_directory() -> None:
    """ADR-0226: 添加仓库到 git safe.directory，解决 SYSTEM 账户 dubious ownership。

    在 NSSM 以 SYSTEM 身份运行时，git 命令会因仓库所有者不匹配而失败。
    此函数抑制该错误，避免 1.1GB 重复日志累积。
    """
    try:
        repo_root = os.path.dirname(os.path.abspath(__file__)) + "/../.."
        repo_root = os.path.abspath(repo_root)
        # 用 %(prefix) 做幂等检查：已存在则不重复添加
        check = subprocess.run(
            ["git", "config", "--global", "--get", "safe.directory"],
            capture_output=True, text=True, timeout=5, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if repo_root.replace("\\", "/") not in check.stdout:
            subprocess.run(
                ["git", "config", "--global", "--add", "safe.directory", repo_root],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            logger.info("[version_watchdog] Added safe.directory: %s", repo_root)
    except Exception:
        pass  # 静默失败，不影响主循环


def _get_current_head() -> str:
    """获取当前 git HEAD hash (短格式) 和 commit 时间。

    ADR-0226: 内建熔断器。连续 git 失败超过阈值后自动禁用 watchdog，
    避免 1.1GB+ 重复错误日志。
    """
    global _git_consecutive_failures
    try:
        result = subprocess.run(
            ["git", "log", "-1", "--format=%H %aI"],
            capture_output=True, text=True, timeout=10,
            cwd=os.path.dirname(os.path.abspath(__file__)) + "/../..", encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0:
            _git_consecutive_failures += 1
            stderr_stripped = result.stderr.strip()
            _log_git_failure("git log failed", stderr_stripped)
            return ""
        # success: reset counter
        _git_consecutive_failures = 0
        return result.stdout.strip()
    except Exception as exc:
        _git_consecutive_failures += 1
        _log_git_failure("git log exception", str(exc))
        return ""


def _log_git_failure(prefix: str, detail: str) -> None:
    """ADR-0226: 熔断感知日志。连续相同失败只记录首/尾/每N次。"""
    global _last_git_failure_msg
    if _git_consecutive_failures <= 1:
        logger.warning("[version_watchdog] %s: %s", prefix, detail)
    elif _git_consecutive_failures == CIRCUIT_BREAKER_MAX_FAILURES:
        logger.error(
            "[version_watchdog] CIRCUIT BREAKER: git 连续失败 %d 次，禁用 watchdog。"
            "原因: %s。重启需手动 SIQQIS_WORKER_WATCHDOG_DISABLED=0",
            _git_consecutive_failures, detail,
        )
        os.environ["SIQQIS_WORKER_WATCHDOG_DISABLED"] = "1"
        # 持久化禁用状态
        try:
            os.makedirs(_STATE_DIR, exist_ok=True)
            import json
            with open(_CIRCUIT_FILE, "w") as f:
                json.dump({
                    "disabled": True,
                    "reason": f"{prefix}: {detail}",
                    "consecutive_failures": _git_consecutive_failures,
                    "ts": datetime.now(timezone.utc).isoformat(),
                }, f, indent=2)
        except Exception:
            pass
    elif _git_consecutive_failures % 10 == 0:
        # 每 10 次记录一次摘要
        logger.warning(
            "[version_watchdog] git 连续失败 %d 次: %s (stderr 已降级)", 
            _git_consecutive_failures, prefix,
        )


def _get_current_branch() -> str:
    """获取当前分支名。"""
    try:
        result = subprocess.run(
            ["git", "branch", "--show-current"],
            capture_output=True, text=True, timeout=10,
            cwd=os.path.dirname(os.path.abspath(__file__)) + "/../..", encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode != 0:
            return ""
        return result.stdout.strip()
    except Exception:
        return ""


def _write_state(head: str, last_checked: str) -> None:
    """持久化版本看守状态。"""
    try:
        os.makedirs(_STATE_DIR, exist_ok=True)
        import json
        state = {
            "last_head": head,
            "last_checked": last_checked,
            "last_restart": None,
            "restart_count_24h": 0,
        }
        with open(_STATE_FILE, "w") as f:
            json.dump(state, f, indent=2)
    except Exception as exc:
        logger.debug("Failed to write watchdog state: %s", exc)


async def _request_graceful_restart(new_head: str) -> bool:
    """向 worker 发送优雅退出信号（SIGTERM）。

    Worker 已注册 signal handler（start_execution_worker.py _graceful_stop），
    收到 SIGTERM 后会：
    1. 设置 stop_event
    2. 等待当前任务完成
    3. 写 checkpoint
    4. 退出（exit 42 表示版本看守触发）
    5. NSSM 自动拉起新进程加载最新代码

    Returns:
        True if signal was sent successfully.
    """
    import signal as signal_module

    # 从 heartbeat 目录读取 worker PID
    heartbeat_dir = os.environ.get(
        "SIQQIS_RUNTIME_HEALTH_DIR",
        "D:/OneTakeHot/runtime_health"
    )
    pid_files = list(Path(heartbeat_dir).glob("execution_worker_*.pid"))

    if not pid_files:
        logger.warning(
            "[version_watchdog] No worker PID files found in %s — worker may not be running",
            heartbeat_dir,
        )
        return False

    # ADR-0197 §3.3: 写 marker 文件，worker 退出时据此决定 exit code
    # watchdog 先写标记 → 再发信号 → worker drain 后检查标记 → exit 42
    marker_path = Path(heartbeat_dir) / ".version_restart_pending"
    try:
        marker_path.write_text(
            f"new_head={new_head}\nts={datetime.now(timezone.utc).isoformat()}\n",
            encoding="utf-8",
        )
        logger.info("[version_watchdog] Wrote restart marker: %s", marker_path)
    except Exception as exc:
        logger.warning("[version_watchdog] Failed to write restart marker: %s", exc)

    sent_count = 0
    for pid_file in pid_files:
        try:
            pid_str = pid_file.read_text(encoding="utf-8").strip()
            if not pid_str:
                continue
            pid = int(pid_str)

            # ADR-0197 §3.3 + ADR-0249: 优雅重启双通道协议
            # ① marker 文件（主机制）: worker 在任务循环结束时检查 .version_restart_pending → exit 42
            # ② 信号（加速机制）: 尝试发送 SIGBREAK/CTRL_BREAK_EVENT 中断当前任务
            #    限制: GenerateConsoleCtrlEvent 要求 PID 为 process group leader
            #    NSSM Session 0 进程无控制台 → WinError 87 → 回退到 marker 机制
            try:
                if os.name == "nt":
                    os.kill(pid, signal_module.CTRL_BREAK_EVENT)
                else:
                    os.kill(pid, signal_module.SIGTERM)
                logger.info(
                    "[version_watchdog] Sent signal to worker PID=%d (from %s), new_head=%s",
                    pid, pid_file.name, new_head[:8] if len(new_head) > 8 else new_head,
                )
            except ProcessLookupError:
                logger.warning(
                    "[version_watchdog] Worker PID from %s no longer exists — may already be restarting",
                    pid_file.name,
                )
            except (OSError, ValueError) as exc:
                # OSError WinError 87 = ERROR_INVALID_PARAMETER
                # NSSM Session 0 进程无控制台 → GenerateConsoleCtrlEvent 不可用
                # 标记文件机制不受影响: worker 任务循环结束时自动触发重启
                logger.info(
                    "[version_watchdog] Signal not available for PID=%d (%s): %s. "
                    "Restart relies on marker file — worker will restart at end of current task.",
                    pid, pid_file.name, exc,
                )
            sent_count += 1
        except (ValueError, OSError) as exc:
            logger.warning(
                "[version_watchdog] Failed to read or parse PID file %s: %s",
                pid_file.name, exc,
            )

    return sent_count > 0


async def _poll_loop() -> None:
    """主轮询循环。"""
    poll_interval = _get_poll_interval()
    last_head = _get_current_head()

    if not last_head:
        logger.error("[version_watchdog] Cannot read git HEAD — watchdog disabled for this run")
        return

    logger.info(
        "[version_watchdog] Started: poll=%ds, branch=%s, head=%s",
        poll_interval,
        _get_current_branch(),
        last_head[:8] if len(last_head) > 8 else last_head,
    )

    branch = _get_current_branch()
    if branch != DEFAULT_BRANCH_RESTRICT:
        logger.info(
            "[version_watchdog] Branch '%s' != '%s' — watchdog disabled on non-develop branches",
            branch, DEFAULT_BRANCH_RESTRICT,
        )
        return

    _write_state(last_head, datetime.now(timezone.utc).isoformat())

    while True:
        await asyncio.sleep(poll_interval)

        try:
            current_head = _get_current_head()
        except Exception as exc:
            logger.warning("[version_watchdog] git HEAD check failed: %s", exc)
            continue

        if not current_head:
            continue

        _write_state(current_head, datetime.now(timezone.utc).isoformat())

        if current_head != last_head:
            head_short = current_head[:8] if len(current_head) > 8 else current_head
            last_short = last_head[:8] if last_head else "none"
            logger.info(
                "[version_watchdog] Git HEAD changed: %s -> %s — triggering graceful restart",
                last_short, head_short,
            )

            success = await _request_graceful_restart(current_head)
            if success:
                logger.info(
                    "[version_watchdog] Restart signal sent — watchdog exiting. "
                    "Worker will restart and load new code."
                )
            else:
                logger.warning(
                    "[version_watchdog] Worker did not accept restart. "
                    "Code drift will persist until next manual restart."
                )

            # 无论成功与否，本轮只触发一次重启
            break

    # 终止看门狗自身（等待 worker 重启后，NSSM 会同时拉起看门狗）
    logger.info("[version_watchdog] Watchdog loop ended — exiting")


def _is_pid_alive(pid: int) -> bool:
    """ADR-0294: ?? PID ?????????????? PID ??"""
    try:
        os.kill(pid, 0)
        return True
    except (OSError, ProcessLookupError):
        return False


def _cleanup_stale_pid_files() -> int:
    """ADR-0294: ????????? PID ?????????"""
    cleaned = 0
    heartbeat_dir = Path(os.environ.get(
        "SIQQIS_WORKER_HEARTBEAT_DIR",
        os.path.join(os.path.dirname(__file__), "..", "..", "data")
    ))
    if not heartbeat_dir.exists():
        return 0
    for pid_file in heartbeat_dir.glob("execution_worker_*.pid"):
        try:
            pid_str = pid_file.read_text(encoding="utf-8").strip()
            if not pid_str:
                pid_file.unlink(missing_ok=True)
                cleaned += 1
                continue
            pid = int(pid_str)
            if not _is_pid_alive(pid):
                pid_file.unlink(missing_ok=True)
                cleaned += 1
                logger.info("[version_watchdog] Cleaned stale PID file: %s (PID %d dead)", pid_file.name, pid)
        except (ValueError, OSError) as e:
            try:
                pid_file.unlink(missing_ok=True)
                cleaned += 1
            except Exception:
                pass
    return cleaned


def main() -> None:
    """入口: 启动版本看门狗。"""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    if _is_disabled():
        logger.info("[version_watchdog] Disabled by env SIQQIS_WORKER_WATCHDOG_DISABLED=1")
        return

    # ADR-0226: 预先修复 git safe.directory（解决 SYSTEM 账户权限问题）
    _ensure_git_safe_directory()

    logger.info("[version_watchdog] Worker Version Watchdog L3.5 — ADR-0197 + ADR-0226")
    asyncio.run(_poll_loop())


if __name__ == "__main__":
    main()
