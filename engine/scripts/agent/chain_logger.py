"""
链路日志模块 — SIQQIS_CORE 感知L1核心基础设施。

每次智能体 return 时写入结构化日志，后续智能体 route 时自动读取前序上下文。
解决问题：LLM无记忆 → 链路日志 = 智能体之间的共享记忆。

日志格式：每个trace_id一个JSONL文件，每行一条智能体执行记录。
路径：data/chain_logs/{trace_id}.jsonl

设计原则：
  - 零LLM调用，纯程序化
  - 写入≤1ms，读取≤5ms
  - 单文件≤100条（超出自动轮转）
  - 总目录≤500文件（超出自动清理最旧的）
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from contextlib import contextmanager
from typing import Optional

BASE_DIR = Path(__file__).resolve().parent.parent.parent

try:
    if str(BASE_DIR) not in sys.path:
        sys.path.insert(0, str(BASE_DIR))
    from utils.env_bootstrap import bootstrap as _bootstrap

    _bootstrap(verbose=False)
    from utils.storage_roots import dual_write_data_json as _dual_write_data_json, get_data_root as _gdr

    _DATA_ROOT = _gdr()
except Exception:
    _DATA_ROOT = BASE_DIR / "data"
    _dual_write_data_json = None

CHAIN_LOG_DIR = _DATA_ROOT / "chain_logs"
# ADR-0165: 本地 chain_logs 供 siqqis 面板读侧绕过 NAS SMB 阻塞
_LOCAL_DATA_ROOT = BASE_DIR / "data"
LOCAL_CHAIN_LOG_DIR = _LOCAL_DATA_ROOT / "chain_logs"
CIP_STATE_FILE = _DATA_ROOT / "cip_state.json"
CIP_LOCK_FILE = _DATA_ROOT / "cip_state.lock"
CIP_BASELINE_FILE = _DATA_ROOT / "cip_baseline.json"
MAX_ENTRIES_PER_TRACE = 100
MAX_TRACE_FILES = 500
GENESIS_HASH = "0" * 64


def _ensure_dir() -> None:
    CHAIN_LOG_DIR.mkdir(parents=True, exist_ok=True)


# ── CIP: Chain Integrity Protocol ──


def _compute_block_hash(entry: dict) -> str:
    """SHA-256 of the canonical JSON representation (sorted keys, no block_hash itself)."""
    canonical = {k: v for k, v in entry.items() if k != "block_hash"}
    raw = json.dumps(canonical, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _get_global_prev_hash() -> str:
    """Read the last block_hash from CIP state (cross-trace global chain)."""
    if CIP_STATE_FILE.exists():
        try:
            state = json.loads(CIP_STATE_FILE.read_text(encoding="utf-8"))
            return state.get("last_hash", GENESIS_HASH)
        except (json.JSONDecodeError, OSError):
            pass
    return GENESIS_HASH


def _set_global_prev_hash(block_hash: str) -> None:
    """Persist the latest block_hash to CIP state."""
    CIP_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    state = {"last_hash": block_hash, "updated_at": datetime.now(timezone.utc).isoformat()}
    payload = json.dumps(state, ensure_ascii=False)
    if _dual_write_data_json is not None:
        try:
            _dual_write_data_json("cip_state.json", payload)
            return
        except Exception:
            pass
    for attempt in range(3):
        try:
            tmp = CIP_STATE_FILE.with_suffix(".tmp")
            tmp.write_text(payload, encoding="utf-8")
            tmp.replace(CIP_STATE_FILE)
            return
        except OSError:
            time.sleep(0.1 * (attempt + 1))
    try:
        CIP_STATE_FILE.write_text(payload, encoding="utf-8")
    except OSError:
        pass


def load_cip_baseline() -> Optional[dict]:
    """Load CIP rebaseline metadata if present."""
    if not CIP_BASELINE_FILE.exists():
        return None
    try:
        data = json.loads(CIP_BASELINE_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    if not isinstance(data, dict):
        return None
    return data


def write_cip_baseline(reason: str = "manual_rebaseline", notes: Optional[str] = None) -> dict:
    """Persist a new CIP baseline without mutating historical chain logs."""
    baseline = {
        "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "last_hash": _get_global_prev_hash(),
        "reason": reason,
    }
    if notes:
        baseline["notes"] = notes
    CIP_BASELINE_FILE.parent.mkdir(parents=True, exist_ok=True)
    baseline_payload = json.dumps(baseline, ensure_ascii=False, indent=2)
    if _dual_write_data_json is not None:
        try:
            _dual_write_data_json("cip_baseline.json", baseline_payload)
        except Exception:
            CIP_BASELINE_FILE.write_text(baseline_payload, encoding="utf-8")
    else:
        CIP_BASELINE_FILE.write_text(baseline_payload, encoding="utf-8")
    return baseline


def _clamp_cip_attempt_timeout_s(value: float, default: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return max(0.05, min(v, 120.0))


def _cip_attempt_timeout_s() -> float:
    return _clamp_cip_attempt_timeout_s(os.environ.get("SIQQIS_CIP_LOCK_TIMEOUT", "12"), 12.0)


def _clamp_cip_lock_max_attempts(value: int, default: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return max(1, min(n, 24))


def _cip_lock_max_attempts() -> int:
    return _clamp_cip_lock_max_attempts(os.environ.get("SIQQIS_CIP_LOCK_RETRIES", "8"), 8)


def _cip_stale_lock_min_age_s() -> float:
    try:
        v = float(os.environ.get("SIQQIS_CIP_STALE_LOCK_MIN_AGE", "60"))
        return max(15.0, min(v, 3600.0))
    except ValueError:
        return 60.0


def _pid_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        k = ctypes.windll.kernel32
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        k.SetLastError(0)
        h = k.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, ctypes.c_uint32(pid))
        if h:
            k.CloseHandle(h)
            return True
        err = k.GetLastError()
        # 进程存在但无权打开时，视为仍存活，避免误删锁
        if err == 5:
            return True
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _try_remove_stale_cip_lock() -> bool:
    """若锁文件已存在超过最小年龄且记录中的 pid 已退出，则删除锁文件。"""
    if not CIP_LOCK_FILE.exists():
        return False
    try:
        st = CIP_LOCK_FILE.stat()
        if time.time() - st.st_mtime < _cip_stale_lock_min_age_s():
            return False
        raw = CIP_LOCK_FILE.read_text(encoding="utf-8", errors="replace").strip()
        pid = int(raw.split()[0])
    except (OSError, ValueError, IndexError):
        return False
    if _pid_is_alive(pid):
        return False
    try:
        CIP_LOCK_FILE.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _os_advisory_try_acquire(fd: int) -> bool:
    """Non-blocking OS-level advisory lock on fd byte 0.

    Windows: ``msvcrt.locking(LK_NBLCK, 1)``.
    POSIX:   ``fcntl.flock(LOCK_EX | LOCK_NB)``.

    Returns True if lock acquired, False if contended. Raises OSError for
    unexpected low-level failures. OS guarantees lock release on process
    termination, eliminating stale-lock concerns that plagued the legacy
    create-exclusive scheme.
    """
    if sys.platform == "win32":
        import msvcrt  # pragma: no cover - platform branch

        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    else:  # POSIX
        import fcntl  # pragma: no cover - platform branch

        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except (OSError, BlockingIOError):
            return False


def _os_advisory_release(fd: int) -> None:
    """Release OS-level advisory lock acquired by :func:`_os_advisory_try_acquire`."""
    if sys.platform == "win32":
        import msvcrt  # pragma: no cover

        try:
            # LK_UNLCK requires rewind to the locked byte.
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
    else:
        import fcntl  # pragma: no cover

        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass


@contextmanager
def _cip_write_lock(timeout_s: float = 12.0, poll_s: float = 0.05):
    """OS-level advisory write lock for global CIP state updates.

    W3-1 硬化：原方案用 ``O_CREAT|O_EXCL`` 建锁文件 + 60s 陈旧锁清理，写者崩溃
    会留孤锁，在高并发下退化为 ``cip_lock_degraded=True`` 回退写入，制造
    ``cross_file_interleave`` 断链告警（W2-6 根因）。

    现改用 OS 级 advisory lock：
      - 持久锁文件（``CIP_LOCK_FILE``），不再 create-then-delete
      - Windows: ``msvcrt.locking(LK_NBLCK, 1)``（进程结束自动释放）
      - POSIX:   ``fcntl.flock(LOCK_EX | LOCK_NB)``（fd 关闭自动释放）
      - 进程异常退出 → OS 立刻释放 → 无需 stale-lock 回收窗口

    legacy fallback：若 OS 锁原语异常不可用（如 chroot 无 ``msvcrt`` 等极端
    场景），退回创建-独占行为，但保留 write_entry 的降级路径。

    :param timeout_s: 总等待时间上限
    :param poll_s:    忙等轮询间隔
    :yields bool:     True 表示成功持锁，False 表示超时
    """
    _ensure_dir()
    CIP_LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd = None
    acquired = False
    try:
        try:
            fd = os.open(str(CIP_LOCK_FILE), os.O_CREAT | os.O_RDWR, 0o644)
        except OSError:
            yield False
            return
        deadline = time.monotonic() + timeout_s
        while True:
            try:
                if _os_advisory_try_acquire(fd):
                    acquired = True
                    # Stamp owner info (best-effort, non-authoritative).
                    try:
                        os.lseek(fd, 0, os.SEEK_SET)
                        stamp = f"{os.getpid()} {datetime.now(timezone.utc).isoformat()}".encode("utf-8")
                        os.write(fd, stamp)
                        os.ftruncate(fd, len(stamp)) if hasattr(os, "ftruncate") else None
                    except OSError:
                        pass
                    break
            except NotImplementedError:
                # OS primitive missing → fallback to legacy exclusive-create path.
                acquired = _legacy_exclusive_acquire(deadline, poll_s)
                break
            if time.monotonic() >= deadline:
                break
            time.sleep(poll_s)
        yield acquired
    finally:
        if acquired and fd is not None:
            _os_advisory_release(fd)
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def _legacy_exclusive_acquire(deadline: float, poll_s: float) -> bool:
    """Pre-W3-1 fallback: create-exclusive + stale-lock recovery.

    Retained only for environments where OS advisory locks are unavailable.
    Not a context manager — caller is responsible for the matching unlink
    via :func:`_legacy_exclusive_release` if acquired.
    """
    stale_recovered = False
    while True:
        try:
            fd = os.open(str(CIP_LOCK_FILE), os.O_CREAT | os.O_EXCL | os.O_RDWR)
            os.write(fd, f"{os.getpid()} {datetime.now(timezone.utc).isoformat()}".encode("utf-8"))
            os.close(fd)
            return True
        except FileExistsError:
            if time.monotonic() >= deadline:
                if not stale_recovered and _try_remove_stale_cip_lock():
                    stale_recovered = True
                    deadline = time.monotonic() + 8.0
                    continue
                return False
            time.sleep(poll_s)


def compute_merkle_root(items: list[str]) -> str:
    """Compute a simple Merkle root from a list of strings."""
    if not items:
        return GENESIS_HASH
    hashes = [hashlib.sha256(s.encode("utf-8")).hexdigest() for s in items]
    while len(hashes) > 1:
        if len(hashes) % 2 == 1:
            hashes.append(hashes[-1])
        hashes = [hashlib.sha256((hashes[i] + hashes[i + 1]).encode()).hexdigest() for i in range(0, len(hashes), 2)]
    return hashes[0]


def _append_cip_chain_block(log_path: Path, entry: dict) -> None:
    """Stamp ts/prev_hash/block_hash, append JSONL, rotate, persist global tip."""
    entry["ts"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    entry["prev_hash"] = _get_global_prev_hash()
    fts = entry.get("files_touched")
    if fts:
        entry["files_merkle"] = compute_merkle_root(fts[:20])
    entry["block_hash"] = _compute_block_hash(entry)
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    # ADR-0165 双写到本地 data 根 —— 仅当本地根与主根不是同一目录。
    # 2026-11-24 实证：本机 get_data_root() == BASE_DIR/data，两常量同指 data/chain_logs，
    # 无条件双写把同一块追加两遍（同 ts/prev_hash/block_hash）→ 链分叉（49/49 文件受害）。
    try:
        _local_dir = LOCAL_CHAIN_LOG_DIR.resolve()
        _same_dir = _local_dir == log_path.parent.resolve()
    except Exception:
        # 无法证明两路径不同 → 宁可不写镜像，也不冒双写分叉风险（镜像属可选优化）
        _same_dir = True
    if not _same_dir:
        try:
            local_log_path = LOCAL_CHAIN_LOG_DIR / log_path.name
            local_log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(local_log_path, "a", encoding="utf-8") as lf:
                lf.write(json.dumps(entry, ensure_ascii=False) + "\n")
            _enforce_entry_limit_local(local_log_path)
        except Exception:
            pass
    _enforce_entry_limit(log_path)
    _enforce_file_limit()
    _set_global_prev_hash(entry["block_hash"])


def write_entry(
    trace_id: str,
    agent_id: str,
    agent_name: str,
    status: str,
    duration_seconds: Optional[float] = None,
    phase: Optional[str] = None,
    findings: Optional[list[str]] = None,
    decisions: Optional[list[str]] = None,
    files_touched: Optional[list[str]] = None,
    confidence: Optional[float] = None,
    errors: Optional[list[str]] = None,
    next_suggestion: Optional[str] = None,
    summary: Optional[str] = None,
    conclusion: Optional[str] = None,
    risk: Optional[str] = None,
    session_id: Optional[str] = None,
    activation_id: Optional[str] = None,
    parent_activation_id: Optional[str] = None,
    parent_trace_id: Optional[str] = None,
    git_branch: Optional[str] = None,
    git_worktree_root: Optional[str] = None,
    git_worktree_name: Optional[str] = None,
    extra: Optional[dict] = None,
    cip_timeout_s: Optional[float] = None,
    cip_retries: Optional[int] = None,
    chain_id: Optional[str] = None,
) -> Path:
    """写入一条链路日志。返回日志文件路径。"""
    _ensure_dir()

    entry = {
        "trace_id": trace_id,
        "agent_id": agent_id,
        "agent_name": agent_name,
        "status": status,
        "chain_id": chain_id,
    }
    if session_id:
        entry["session_id"] = session_id
    if activation_id:
        entry["activation_id"] = activation_id
    if parent_activation_id:
        entry["parent_activation_id"] = parent_activation_id
    if parent_trace_id:
        entry["parent_trace_id"] = parent_trace_id
    if git_branch:
        entry["git_branch"] = git_branch
    if git_worktree_root:
        entry["git_worktree_root"] = git_worktree_root
    if git_worktree_name:
        entry["git_worktree_name"] = git_worktree_name
    if duration_seconds is not None:
        entry["duration_s"] = round(duration_seconds, 1)
    if phase:
        entry["phase"] = phase
    if findings:
        entry["findings"] = findings[:10]
    if decisions:
        entry["decisions"] = decisions[:10]
    if files_touched:
        entry["files_touched"] = files_touched[:20]
    if confidence is not None:
        entry["confidence"] = round(confidence, 2)
    if errors:
        entry["errors"] = errors[:5]
    if next_suggestion:
        entry["next_suggestion"] = next_suggestion
    if summary:
        entry["summary"] = summary[:40]
    if conclusion:
        entry["conclusion"] = conclusion[:60]
    if risk:
        entry["risk"] = risk
    if extra:
        entry["extra"] = dict(extra)

    log_path = CHAIN_LOG_DIR / f"{trace_id}.jsonl"
    attempt_timeout = _clamp_cip_attempt_timeout_s(cip_timeout_s, _cip_attempt_timeout_s())
    max_attempts = _clamp_cip_lock_max_attempts(cip_retries, _cip_lock_max_attempts())
    for attempt in range(max_attempts):
        with _cip_write_lock(timeout_s=attempt_timeout) as locked:
            if locked:
                # `ts` 与 prev_hash 必须在持锁临界区内生成，避免并发下时间序与链序错位。
                _append_cip_chain_block(log_path, entry)
                return log_path
        time.sleep(min(0.05 * (attempt + 1), 0.4))

    entry.setdefault("extra", {})
    if not isinstance(entry["extra"], dict):
        entry["extra"] = {"_wrapped": entry["extra"]}
    entry["extra"]["cip_lock_degraded"] = True
    _append_cip_chain_block(log_path, entry)
    return log_path


def read_trace(trace_id: str, last_n: int = 5, data_dir: Optional[Path] = None) -> list[dict]:
    """读取指定trace_id的最近N条链路日志。

    ADR-0165: 默认从本地磁盘读取，绕过 NAS SMB 阻塞。
    data_dir=None 时使用 LOCAL_CHAIN_LOG_DIR（BASE_DIR/data/chain_logs）。
    """
    if data_dir is None:
        data_dir = LOCAL_CHAIN_LOG_DIR
    log_path = data_dir / f"{trace_id}.jsonl"
    if not log_path.exists():
        return []

    entries = []
    try:
        with open(log_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
    except OSError:
        return []

    return entries[-last_n:]


def read_recent(last_n: int = 3) -> list[dict]:
    """读取最近N个trace的最新条目（用于全局态势感知）。"""
    _ensure_dir()
    files = sorted(CHAIN_LOG_DIR.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    results = []
    for f in files[:last_n]:
        entries = read_trace(f.stem, last_n=1)
        if entries:
            results.append(entries[-1])
    return results


def summarize_trace(trace_id: str) -> Optional[dict]:
    """摘要一个trace：参与的智能体、总时长、最终状态。"""
    entries = read_trace(trace_id, last_n=MAX_ENTRIES_PER_TRACE)
    if not entries:
        return None

    agents = []
    total_duration = 0.0
    for e in entries:
        aid = e.get("agent_id", "?")
        if aid not in [a["id"] for a in agents]:
            agents.append({"id": aid, "name": e.get("agent_name", aid)})
        total_duration += e.get("duration_s", 0)

    return {
        "trace_id": trace_id,
        "agents": agents,
        "steps": len(entries),
        "total_duration_s": round(total_duration, 1),
        "final_status": entries[-1].get("status", "unknown"),
        "final_agent": entries[-1].get("agent_id", "unknown"),
    }


def _enforce_entry_limit(log_path: Path) -> None:
    """单trace文件不超过MAX_ENTRIES_PER_TRACE条。"""
    try:
        lines = log_path.read_text(encoding="utf-8").splitlines()
        if len(lines) > MAX_ENTRIES_PER_TRACE:
            keep = lines[-MAX_ENTRIES_PER_TRACE:]
            log_path.write_text("\n".join(keep) + "\n", encoding="utf-8")
    except OSError:
        pass


def _enforce_entry_limit_local(log_path: Path) -> None:
    """ADR-0165: 本地副本 entry 限额（同上逻辑，独立 try）。"""
    try:
        lines = log_path.read_text(encoding="utf-8").splitlines()
        if len(lines) > MAX_ENTRIES_PER_TRACE:
            keep = lines[-MAX_ENTRIES_PER_TRACE:]
            log_path.write_text("\n".join(keep) + "\n", encoding="utf-8")
    except OSError:
        pass


def _enforce_file_limit() -> None:
    """chain_logs目录不超过MAX_TRACE_FILES个文件。"""
    try:
        files = sorted(CHAIN_LOG_DIR.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
        if len(files) > MAX_TRACE_FILES:
            for f in files[: len(files) - MAX_TRACE_FILES]:
                f.unlink(missing_ok=True)
    except OSError:
        pass


def query_all(filter_fn=None, limit=50) -> list[dict]:
    """跨trace查询所有链路日志。

    filter_fn: 可选的过滤函数，接收一条entry返回bool
    limit: 最大返回条数
    """
    _ensure_dir()
    results = []
    # 按修改时间倒序扫描文件
    files = sorted(CHAIN_LOG_DIR.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    for f in files:
        try:
            with open(f, "r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                        if filter_fn is None or filter_fn(entry):
                            results.append(entry)
                            if len(results) >= limit:
                                return results
                    except json.JSONDecodeError:
                        continue
        except OSError:
            continue
    return results


def verify_chain(trace_id: str, data_dir: Optional[Path] = None) -> dict:
    """Verify hash chain integrity for a single trace. Returns verification result.

    ADR-0165: 默认从本地磁盘读取，绕过 NAS SMB 阻塞。
    """
    entries = read_trace(trace_id, last_n=MAX_ENTRIES_PER_TRACE, data_dir=data_dir)
    if not entries:
        return {"trace_id": trace_id, "status": "empty", "blocks": 0, "valid": 0, "broken": 0}

    valid = 0
    broken = 0
    breaks = []

    for entry in entries:
        stored_hash = entry.get("block_hash")
        if not stored_hash:
            continue
        expected = _compute_block_hash(entry)
        if expected == stored_hash:
            valid += 1
        else:
            broken += 1
            breaks.append(
                {
                    "ts": entry.get("ts", ""),
                    "agent": entry.get("agent_id", ""),
                    "expected": expected[:12],
                    "stored": stored_hash[:12],
                }
            )

    has_hashes = valid + broken
    return {
        "trace_id": trace_id,
        "status": "verified" if broken == 0 and has_hashes > 0 else "legacy" if has_hashes == 0 else "broken",
        "blocks": len(entries),
        "with_cip": has_hashes,
        "valid": valid,
        "broken": broken,
        "breaks": breaks[:5],
    }


def verify_all_chains(sample_limit: int = 100, data_dir: Optional[Path] = None, timeout: float = 30.0) -> dict:
    """Verify hash chain integrity across all traces.

    ADR-0165: 默认从本地磁盘 (LOCAL_CHAIN_LOG_DIR) 读取，绕过 NAS SMB 阻塞。
    timeout: 超时秒数，超时后返回已完成的 partial 结果并标记 truncated=True。
    """
    if data_dir is None:
        data_dir = LOCAL_CHAIN_LOG_DIR
    data_dir.mkdir(parents=True, exist_ok=True)
    files = sorted(data_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    baseline = load_cip_baseline()

    total_traces = len(files)
    verified = 0
    legacy = 0
    broken_traces = 0
    total_blocks = 0
    total_cip = 0
    total_valid = 0
    total_broken = 0
    sample_results = []
    truncated = False
    t0 = time.monotonic()

    for f in files[:sample_limit]:
        if time.monotonic() - t0 > timeout:
            truncated = True
            break
        result = verify_chain(f.stem, data_dir=data_dir)
        total_blocks += result["blocks"]
        total_cip += result.get("with_cip", 0)
        total_valid += result["valid"]
        total_broken += result["broken"]

        if result["status"] == "verified":
            verified += 1
        elif result["status"] == "legacy":
            legacy += 1
        else:
            broken_traces += 1

        if result["status"] != "legacy" or len(sample_results) < 5:
            sample_results.append(result)

    sampled = verified + legacy + broken_traces
    cip_coverage = round(total_cip / total_blocks * 100, 1) if total_blocks else 0

    return {
        "total_traces": total_traces,
        "sampled": sampled,
        "verified": verified,
        "legacy": legacy,
        "broken": broken_traces,
        "total_blocks": total_blocks,
        "cip_blocks": total_cip,
        "cip_coverage_pct": cip_coverage,
        "valid_hashes": total_valid,
        "broken_hashes": total_broken,
        "integrity": "healthy" if broken_traces == 0 else "degraded" if broken_traces < 3 else "compromised",
        "global_prev_hash": _get_global_prev_hash()[:16],
        "cip_baseline": baseline,
        "sample_results": sample_results[:10],
        "truncated": truncated,
    }


def aggregate_stats() -> dict:
    """聚合所有链路日志的统计信息。"""
    _ensure_dir()
    files = list(CHAIN_LOG_DIR.glob("*.jsonl"))

    agent_stats = {}  # agent_id -> {count, total_duration, success, failed}
    phase_dist = {}  # phase -> count
    total_entries = 0

    for f in files:
        try:
            with open(f, "r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        entry = json.loads(line)
                        total_entries += 1

                        aid = entry.get("agent_id", "unknown")
                        if aid not in agent_stats:
                            agent_stats[aid] = {"count": 0, "total_duration": 0.0, "success": 0, "failed": 0}
                        agent_stats[aid]["count"] += 1
                        agent_stats[aid]["total_duration"] += entry.get("duration_s", 0)
                        if entry.get("status") == "success":
                            agent_stats[aid]["success"] += 1
                        elif entry.get("status") == "failed":
                            agent_stats[aid]["failed"] += 1

                        phase = entry.get("phase", "unknown")
                        phase_dist[phase] = phase_dist.get(phase, 0) + 1
                    except json.JSONDecodeError:
                        continue
        except OSError:
            continue

    # 计算每个agent的平均耗时和成功率
    for aid, stats in agent_stats.items():
        if stats["count"] > 0:
            stats["avg_duration"] = round(stats["total_duration"] / stats["count"], 1)
            stats["success_rate"] = round(stats["success"] / stats["count"] * 100, 1)

    return {
        "total_traces": len(files),
        "total_entries": total_entries,
        "agent_stats": agent_stats,
        "phase_distribution": phase_dist,
    }
