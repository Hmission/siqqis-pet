# pid_registry.py
# D-FORMAT:v1
"""中央 PID 注册表 — 服务状态 + restart intent 单文件 SSOT。

每服务一条记录，由 admin_service_router.py（写 intent）和
service_lifecycle_monitor.py（读 intent 判定是否真崩溃）共享。

文件锁: data/pid_registry.json — 通过 file_mutex 确保跨进程安全。
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from utils.file_mutex import file_mutex, STALE_LOCK_TTL, _pid_alive, _read_lock_pid

# ADR-0226 §L2: PG advisory lock 作为主锁，file_mutex 作为降级路径
import logging

logger = logging.getLogger(__name__)

# lock_id = hash("pid_registry") 常量，用于 pg_try_advisory_lock
_PG_LOCK_ID = 8769542135872145639  # hash("pid_registry") 固化

# 环境变量控制：FILE_MUTEX_FALLBACK=1 时降级到 file_mutex
_FILE_MUTEX_FALLBACK = os.environ.get("FILE_MUTEX_FALLBACK", "") == "1"


def _acquire_pg_lock(timeout: float = 3.0) -> bool:
    """非阻塞获取 PG advisory lock，带超时重试。

    返回 True 表示获取成功，False 表示超时或导入失败（降级到 file_mutex）。
    """
    try:
        import psycopg2
        from database.bridges.common import _get_conn as get_connection
    except ImportError as e:
        logger.warning("[pid_registry] PG driver 不可用 (%s)，降级到 file_mutex", e)
        return False

    deadline = time.monotonic() + timeout
    conn = None
    while True:
        try:
            conn = get_connection()
            with conn.cursor() as cur:
                cur.execute("SELECT pg_try_advisory_lock(%s)", (_PG_LOCK_ID,))
                acquired = cur.fetchone()[0]
            if acquired:
                # 把 conn 存在线程局部，供 _release_pg_lock 使用
                import threading
                _current_thread = threading.current_thread()
                if not hasattr(_current_thread, '_pg_lock_conn'):
                    _current_thread._pg_lock_conn = conn
                return True
            # 未获取 → 关闭连接，重试
            conn.close()
            conn = None
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)
        except Exception as e:
            logger.debug("[pid_registry] PG advisory lock 获取失败: %s，降级到 file_mutex", e)
            if conn:
                try:
                    conn.close()
                except Exception:
                    pass
            return False


def _release_pg_lock() -> None:
    """释放 PG advisory lock。"""
    import threading
    _current_thread = threading.current_thread()
    conn = getattr(_current_thread, '_pg_lock_conn', None)
    if conn:
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_unlock(%s)", (_PG_LOCK_ID,))
            conn.close()
        except Exception:
            pass
        finally:
            try:
                del _current_thread._pg_lock_conn
            except AttributeError:
                pass


from contextlib import contextmanager


@contextmanager
def _registry_lock():
    """pid_registry 统一锁上下文：PG advisory lock 优先，file_mutex 降级。"""
    if _FILE_MUTEX_FALLBACK:
        with file_mutex(str(_REGISTRY_PATH) + ".lock", timeout=_MUTEX_TIMEOUT):
            yield
        return

    # PG advisory lock 优先
    if _acquire_pg_lock(timeout=_MUTEX_TIMEOUT):
        try:
            yield
        finally:
            _release_pg_lock()
    else:
        # PG 锁获取失败 → 降级到 file_mutex（可能是 driver 不可用或超时）
        # 不重复 warning —— _acquire_pg_lock 已经记录了具体原因
        with file_mutex(str(_REGISTRY_PATH) + ".lock", timeout=_MUTEX_TIMEOUT):
            yield

# ADR-0226: 使用 __file__ 绝对路径，防止 CWD 漂移到 NAS/SMB 导致锁文件落在网络盘
# （msvcrt.locking 在 SMB redirector 上语义不保证，必须落在本地磁盘）
_REGISTRY_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "pid_registry.json"
_MUTEX_TIMEOUT = 3.0  # seconds
_INTENT_TTL = 120     # seconds — intent 有效期

# 缓存降级：锁不可用时返回最近一次成功读取的快照
# key: service_name → {"data": ..., "ts": float}
_registry_cache: Dict[str, Dict[str, Any]] = {}
_CACHE_TTL = 300  # 缓存有效期 5 分钟，过期后不降级

_PORT_MAP_PATH = Path("data/port_service_map.json")


def _cleanup_stale_lock() -> None:
    """启动时清理僵尸锁文件（纵深防御）。

    file_mutex() 入口已有 TTL+PID 自清理，此处作为模块首次导入时的额外保险。
    使用 _pid_alive 校验持锁进程是否存活，防止 NTP 回拨/VM 挂起导致误清理。
    """
    lock_path = Path(str(_REGISTRY_PATH) + ".lock")
    if lock_path.exists():
        try:
            lock_age = time.time() - os.path.getmtime(str(lock_path))
            if lock_age > STALE_LOCK_TTL:
                pid = _read_lock_pid(lock_path)
                if pid is not None:
                    if not _pid_alive(pid):
                        os.unlink(str(lock_path))
                else:
                    os.unlink(str(lock_path))
        except OSError:
            pass


# 模块导入时执行一次启动自检
_cleanup_stale_lock()

# ADR-0226 §L1: 启动时断言锁文件落在本地磁盘，检测 CWD/NAS 漂移
_lock_drive = _REGISTRY_PATH.resolve().drive
assert _lock_drive and _lock_drive[0].isalpha(), (
    f"pid_registry 锁文件路径不在本地磁盘: {_REGISTRY_PATH.resolve()}。"
    f"请检查 SIQQIS_STORAGE_ROOT 环境变量，确保 data/ 落在本地 NTFS。"
    f"当前盘符: {_lock_drive or '(未知)'}"
)


def _load_service_map() -> Dict[int, str]:
    """从 SSOT JSON 读取端口→服务名映射，不存在则返回内置默认。"""
    if not _PORT_MAP_PATH.exists():
        return {
            8000: "review-server",
            8001: "prod-api",
            8070: "dashboard-server",
            8080: "settings-server",
            8090: "gov-gw-server",
            8010: "archive-server",
            8020: "pipeline-server",
            8030: "kg-server",
            8040: "creative-server",
            8050: "edu-server",
            8060: "billing-server",
            8099: "king-daemon",
        }
    try:
        raw = _PORT_MAP_PATH.read_text(encoding="utf-8")
        data = json.loads(raw)
        return {int(k): v["name"] for k, v in data.get("services", {}).items()}
    except (json.JSONDecodeError, KeyError, ValueError):
        return {}

_SERVICE_KEYS: Dict[int, str] = _load_service_map()

# ── 内部帮助 ──

def _load() -> Dict[str, Any]:
    """读取完整注册表，不存在则返回默认结构。"""
    if not _REGISTRY_PATH.exists():
        return {"version": 2, "services": {}}
    raw = _REGISTRY_PATH.read_text(encoding="utf-8")
    return json.loads(raw) if raw.strip() else {"version": 2, "services": {}}


def _save(data: Dict[str, Any]):
    _REGISTRY_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = _REGISTRY_PATH.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    tmp.replace(_REGISTRY_PATH)


def _service_name(port: int) -> str:
    return _SERVICE_KEYS.get(port, f"port-{port}")


# ── 公开 API ──

def get_entry(port: int) -> Optional[Dict[str, Any]]:
    """返回某服务的注册表整条记录，或 None。

    锁获取失败时降级到缓存（300s TTL），防止 pid_registry.lock
    僵尸锁导致全集群 health check 级联超时。
    """
    name = _service_name(port)
    try:
        with _registry_lock():
            data = _load()
            entry = data.get("services", {}).get(name)
            if entry is not None:
                _registry_cache[name] = {"data": dict(entry), "ts": time.time()}
            return entry
    except Exception:
        cached = _registry_cache.get(name)
        if cached and (time.time() - cached["ts"]) < _CACHE_TTL:
            return dict(cached["data"], _cached=True)
        return None


def register_pid(port: int, pid: int):
    """服务启动时注册自身 PID 与时间戳。"""
    name = _service_name(port)
    with _registry_lock():
        data = _load()
        svc = data["services"].setdefault(name, {"port": port})
        svc.update({
            "port": port,
            "pid": pid,
            "state": "running",
            "started_at": _iso_now(),
            "last_seen": _iso_now(),
        })
        # 消费 intent：新进程启动说明 intent 已完成
        svc["intent"] = None
        _save(data)


def unregister(port: int):
    """服务停止时清除注册。"""
    name = _service_name(port)
    with _registry_lock():
        data = _load()
        data["services"].pop(name, None)
        _save(data)


def write_intent(port: int, action: str, agent_id: str = "",
                 window_id: str = "", ttl_seconds: int = _INTENT_TTL):
    """写 restart/stop intent，标记服务即将被 NSSM 重启。"""
    name = _service_name(port)
    with _registry_lock():
        data = _load()
        svc = data["services"].setdefault(name, {"port": port})
        svc["state"] = "restarting" if action == "restart" else "stopping"
        svc["intent"] = {
            "action": action,
            "agent_id": agent_id,
            "window_id": window_id,
            "started_at": _iso_now(),
            "ttl_seconds": ttl_seconds,
        }
        svc["last_seen"] = _iso_now()
        _save(data)


def clear_intent(port: int):
    """手动清除 intent（如服务启动时已标记为新 PID）。"""
    name = _service_name(port)
    with _registry_lock():
        data = _load()
        svc = data["services"].get(name)
        if svc:
            svc["intent"] = None
            svc["state"] = "running"
            svc["last_seen"] = _iso_now()
            _save(data)


def get_intent(port: int) -> Optional[Dict[str, Any]]:
    """读取 intent，返回 None 即无有效 intent。"""
    name = _service_name(port)
    with _registry_lock():
        data = _load()
        svc = data["services"].get(name)
        if not svc:
            return None
        return svc.get("intent")


def is_intent_valid(port: int) -> bool:
    """检查是否存在未过期的 restart intent。

    lifecycle_monitor 在判定 socket_dead 前调用此函数。

    返回 True = 有有效 intent，跳过 NSSM revive，等 NSSM 自动恢复。
    返回 False = 无 intent 或已过期，按崩溃处理。
    """
    intent = get_intent(port)
    if not intent:
        return False
    if intent.get("action") not in ("restart", "stop"):
        return False
    started = intent.get("started_at")
    ttl = intent.get("ttl_seconds", _INTENT_TTL)
    if not started:
        return False
    try:
        started_dt = datetime.fromisoformat(started)
    except (ValueError, TypeError):
        return False
    age = (datetime.now(timezone.utc) - started_dt).total_seconds()
    return 0 <= age <= ttl


def touch_seen(port: int):
    """保活探针探测成功时刷新 last_seen。"""
    name = _service_name(port)
    with _registry_lock():
        data = _load()
        svc = data["services"].get(name)
        if svc:
            svc["last_seen"] = _iso_now()
            svc["state"] = "running"
            _save(data)


def mark_crash(port: int):
    """保活探针判定真崩溃时记录。"""
    name = _service_name(port)
    with _registry_lock():
        data = _load()
        svc = data["services"].setdefault(name, {"port": port})
        svc["state"] = "crashed"
        svc["last_seen"] = _iso_now()
        _save(data)


def introspect_all() -> Dict[str, Any]:
    """返回完整注册表（用于 /__admin/introspect），含 active_intents 字段。"""
    with _registry_lock():
        data = _load()
    data["active_intents"] = list_active_intents()
    return data


def list_active_intents() -> list[Dict[str, Any]]:
    """返回当前所有活跃 intent 列表，方便运维调试。

    遍历所有服务，用 is_intent_valid 过滤，返回:
    [{port, service, action, agent_id, window_id, age_seconds, ttl_seconds}, ...]
    """
    active = []
    with _registry_lock():
        data = _load()
    now_ts = datetime.now(timezone.utc)
    for name, svc in data.get("services", {}).items():
        intent = svc.get("intent")
        if not intent:
            continue
        port = svc.get("port", 0)
        if not is_intent_valid(port):
            continue
        started = intent.get("started_at")
        age = 0.0
        if started:
            try:
                age = (now_ts - datetime.fromisoformat(started)).total_seconds()
            except (ValueError, TypeError):
                pass
        active.append({
            "port": port,
            "service": name,
            "action": intent.get("action"),
            "agent_id": intent.get("agent_id", ""),
            "window_id": intent.get("window_id", ""),
            "age_seconds": round(age, 1),
            "ttl_seconds": intent.get("ttl_seconds", _INTENT_TTL),
        })
    return active


# ── 违规记录 ──
_VIOLATION_LOG = Path("data/service_events/restart_violations.jsonl")


def record_violation(port: int, reason: str, agent_id: str = "",
                     detail: str = ""):
    """记录专工绕过 Restart Intent Protocol 的违规操作。

    调用方：service_lifecycle_monitor.py 检测到硬杀痕迹时调用，
    或 human_review/review_endpoints 等处的 hook 检测到禁止操作时调用。
    输出到 data/service_events/restart_violations.jsonl。
    """
    entry = {
        "ts": _iso_now(),
        "port": port,
        "service": _service_name(port),
        "reason": reason,
        "agent_id": agent_id,
        "detail": detail,
    }
    _VIOLATION_LOG.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(str(_VIOLATION_LOG), "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass  # 日志写入失败不应影响主流程


# ── 工具 ──

def _iso_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
