"""
统一文件存储根解析。

修改前置条件:
- 修改路径解析规则前，先核对 docs/storage/DATA_STORAGE_STANDARD.md 与 docs/storage/DATABASE_ARCHITECTURE.md 的当前契约
- 新增存储域前，先确认是否已有对应环境变量或统一目录约定，避免重复造根
修改约束:
- 相对路径必须稳定解析到统一根，禁止再回退到当前工作目录
- 业务文件根与数据库连接串分离管理，禁止在这里处理 DATABASE_URL

UNC 兜底（2026-05-23 v1.1, NSSM service SMB 凭证失效场景）:
- 设计源：docs/platform/STORAGE_ROOT_UNC_FALLBACK_DESIGN.md
- 运维 SOP：docs/sop/NSSM_SERVICE_ENV_RESET_SOP.md
- 触发条件：候选路径 .resolve() 抛 OSError（典型 WinError 1312/53/64）
- 行为：log warning + 写 data/runtime_health/storage_unc_fallback.jsonl + 返回 PROJECT_ROOT/<default_relative>
- 设计原则：不退回 CWD（不稳）、不抛错（让服务能起来）、可观测（snapshot 暴露 flag）

ADR-0164 文件元数据缓存 (v1.2, 2026-06-01):
- 设计源：docs/adr/ADR-0164-nas-io-pattern-optimization.md
- 目的：减少 siqqis API 对 NAS SMB 的 stat/glob/mtime 重复调用
- 策略：进程内短 TTL dict 缓存 stat 结果与 glob 结果，miss 时穿透
- 环境变量：FILE_META_CACHE_TTL_SECONDS (默认 15s)
"""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any, Dict, List, Optional, Tuple

import functools
import concurrent.futures
import subprocess
import sys


logger = logging.getLogger(__name__)

# ADR-0308: single path anchor — all path resolution anchored here
from utils.path_anchor import PROJECT_ROOT

DEFAULT_STORAGE_ROOT = PROJECT_ROOT
DEFAULT_HOT_LOCAL_ROOT = PROJECT_ROOT / "output" / "storage_hot_local"

# 进程级 fallback flag · 任一 _resolve_root 调用触发即置 True · 仅供 snapshot 与诊断读取
_UNC_FALLBACK_TRIGGERED: bool = False

# 进程级 NAS 降级模式 · 启动预检 NAS 不可达时置 True · 所有 get_data_root() 自动路由到本地
# ADR-0225: 防止服务在 NAS 高并发/不可达时进入崩溃重启循环
_NAS_DEGRADED_MODE: bool = False

# 进程级强制本地模式 · 运维/调试台主动切换 · 优先级高于自动降级
# 置 True 后所有读写走本地，NAS 恢复也不会自动切回
# ADR-0270: 存储降级完整方案 — 配置驱动的读写路由
_FORCE_LOCAL_MODE: bool = False

# ── ADR-0141 (2026-05-24): UNC SMB cred drop 雪崩防护 ──
# 背景: settings 服务单 worker, target.resolve() 同步 IO, 一次 SMB 重连 5-10s 阻塞
#       会卡死整个 asyncio loop -> /health/live timeout + WS 升级失败 + 雪崩重启。
#
# 策略: 永生缓存 + 后台 refresh（stale-while-revalidate）
# - _RESOLVE_CACHE 命中即返回, 无 TTL → 请求路径永不阻塞 SMB
# - 首次 miss 时同步 resolve（不可避免, 但只发生一次/key）
# - 后台 keepalive task 周期通过 refresh_resolve_cache_in_executor()
#   在 thread pool 内 re-resolve 已知 key, 成功后覆盖缓存
#   ("resolve 成功才 set" 模式 → 绝不留 cache 空窗给请求路径撞)
#
# 同时: fallback 事件日志加同 key 60s 去重, 防 19335 条同路径噪音。
_RESOLVE_CACHE: Dict[Tuple[str, str], Path] = {}
_RESOLVE_CACHE_LOCK = Lock()
_FALLBACK_LOG_DEDUP_SEC = 60.0
_FALLBACK_LOG_LAST_TS: Dict[Tuple[str, str], float] = {}
_FALLBACK_LOG_LOCK = Lock()


def _record_fallback_event(target: Path, fallback: Path, exc: OSError) -> None:
    """best-effort 写一行 JSONL 到 PROJECT_ROOT/data/runtime_health/storage_unc_fallback.jsonl。

    永不抛错；写盘失败也不阻塞主流程（fallback 路径已就绪）。
    ADR-0141: 同 (target, winerror) key 60s 内只记录一次，防 19335 条噪音。
    """
    dedup_key = (str(target), str(getattr(exc, "winerror", None)))
    now = time.monotonic()
    with _FALLBACK_LOG_LOCK:
        last = _FALLBACK_LOG_LAST_TS.get(dedup_key)
        if last is not None and (now - last) < _FALLBACK_LOG_DEDUP_SEC:
            return
        _FALLBACK_LOG_LAST_TS[dedup_key] = now
    try:
        evt = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "target": str(target),
            "fallback": str(fallback),
            "winerror": getattr(exc, "winerror", None),
            "errno": exc.errno,
            "msg": str(exc),
        }
        log_path = PROJECT_ROOT / "data" / "runtime_health" / "storage_unc_fallback.jsonl"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(evt, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _resolve_with_timeout(target: Path, timeout: float) -> Path:
    """ADR-0219: 在独立线程中解析路径，带超时保护。

    LocalSystem 下 UNC 路径的 Path.resolve() 可能阻塞 10-30s（SMB 重连协商）。
    此函数将 resolve 委托到线程池，超时后抛出 OSError → 触发 fallback。
    """
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(target.resolve)
        try:
            return future.result(timeout=timeout)
        except concurrent.futures.TimeoutError:
            raise OSError(
                0,
                f"UNC path resolve timed out after {timeout}s: {target}",
            )
        except OSError:
            raise
        except Exception as exc:
            raise OSError(0, f"UNC resolve failed: {target} — {exc}") from exc


def _fallback_to_project_root(target: Path, default_relative: str, exc: OSError) -> Path:
    """UNC/路径解析失败兜底：回退到 PROJECT_ROOT 同名子路径。

    对应 STORAGE_ROOT_UNC_FALLBACK_DESIGN §3.2。
    """
    global _UNC_FALLBACK_TRIGGERED
    fallback = PROJECT_ROOT / default_relative
    try:
        fallback = fallback.resolve()
    except OSError:
        # 兜底的兜底：本地盘也异常时仍返回未 resolve 的 Path（业务侧再决定怎么用）
        fallback = PROJECT_ROOT / default_relative
    logger.warning(
        "[storage_roots] path resolve failed (likely UNC SMB cred drop), fallback to PROJECT_ROOT: "
        "target=%s -> fallback=%s winerror=%s errno=%s msg=%s",
        target,
        fallback,
        getattr(exc, "winerror", None),
        exc.errno,
        exc,
    )
    _record_fallback_event(target, fallback, exc)
    _UNC_FALLBACK_TRIGGERED = True
    return fallback


def _resolve_root(raw: str | os.PathLike[str] | None, *, base: Path, default_relative: str) -> Path:
    value = str(raw or "").strip() or default_relative
    candidate = Path(value)
    target = candidate if candidate.is_absolute() else (base / candidate)

    cache_key = (str(target), default_relative)
    with _RESOLVE_CACHE_LOCK:
        cached = _RESOLVE_CACHE.get(cache_key)
        if cached is not None:
            return cached

    try:
        _target_s = str(target)
        _bs = "\\"
        # ADR-0219: UNC 路径超时保护 — LocalSystem 下 Path.resolve() 可能阻塞 10-30s
        # 仅在 Windows 且目标为 UNC 路径时启用超时机制
        if sys.platform == "win32" and _target_s.startswith(_bs * 2):
            _timeout = float(os.environ.get("UNC_RESOLVE_TIMEOUT_SECONDS", "5") or "5")
            result = _resolve_with_timeout(target, _timeout)
        else:
            result = target.resolve()
        # UNC 静默降级检测 (2026-06-11):
        # Python 3.12 的 Path.resolve() 对不可达 UNC 路径不抛 OSError，
        # 而是静默映射到当前驱动器 (如 D:\10.0.11.250\...)。
        # 检测: target 是 UNC 但 result 不是 → 视为失败，走 fallback。
        _result_s = str(result)
        if _target_s.startswith(_bs * 2) and not _result_s.startswith(_bs * 2):
            raise OSError(
                0,
                f"UNC path silently resolved to local drive: {target} -> {result}",
                target,
            )
    except OSError as exc:
        result = _fallback_to_project_root(target, default_relative, exc)

    with _RESOLVE_CACHE_LOCK:
        _RESOLVE_CACHE[cache_key] = result

    return result


def refresh_resolve_cache_for(target: Path, default_relative: str) -> Path | None:
    """ADR-0141: keepalive 后台 refresh 入口（在 executor 线程跑, 同步阻塞 OK）。

    "resolve 成功才覆盖缓存"模式：
    - 在 thread pool 跑 target.resolve()
    - 成功 → 写 cache
    - 失败（OSError）→ 不动 cache, 让旧值继续服务请求
    - 这样请求路径绝不会 cache miss 撞 SMB
    """
    try:
        result = target.resolve()
    except OSError:
        return None
    cache_key = (str(target), default_relative)
    with _RESOLVE_CACHE_LOCK:
        _RESOLVE_CACHE[cache_key] = result
    return result


def get_cached_resolve_keys() -> list[Tuple[str, str]]:
    """返回当前缓存中的所有 (target_str, default_relative)，供 keepalive 遍历刷新。"""
    with _RESOLVE_CACHE_LOCK:
        return list(_RESOLVE_CACHE.keys())


def invalidate_resolve_cache() -> int:
    """主动清理缓存（仅测试场景用; 生产不要调用以免引入 cache miss 阻塞窗口）。"""
    with _RESOLVE_CACHE_LOCK:
        n = len(_RESOLVE_CACHE)
        _RESOLVE_CACHE.clear()
        return n


def _probe_unc_reachability(unc_path: str, timeout: float = 2.0) -> bool:
    """主动探测 UNC 路径是否真实可达。

    Python 3.12 ``os.path.exists`` 对不可达 UNC 可能返回 True（静默映射到本地盘符）。
    此函数使用两层探测：
    1. ``cmd /c dir`` 做真实可达性检查（不依赖 Python 文件系统模拟层）
    2. 若 cmd 失败，回退到 ``Path.exists()`` + ``Path.resolve()`` 检测静默映射

    Args:
        unc_path: UNC 路径（形如 ``\\\\server\\share``）
        timeout: 探测超时秒数（默认 2.0）

    Returns:
        ``True`` 若路径真实可达，``False`` 若不可达或超时。
    """
    import subprocess

    if os.environ.get("SIQQIS_SKIP_UNC_PROBE", "").strip() in {"1", "true", "yes", "on"}:
        return True

    # 第一层：cmd /c dir（快速可靠，但某些 NAS 环境可能失败）
    try:
        result = subprocess.run(
            ["cmd", "/c", f"dir \"{unc_path}\" >nul 2>&1"],
            timeout=timeout,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if result.returncode == 0:
            return True
    except Exception:
        pass

    # 第二层：Path.exists() + Path.resolve() 检测静默映射
    # Python 3.12 对不可达 UNC 可能返回 exists()=True 但 resolve() 映射到本地盘符
    try:
        p = Path(unc_path)
        if not p.exists():
            return False
        # exists() 返回 True，检查 resolve() 是否仍为 UNC 路径
        resolved = p.resolve()
        resolved_str = str(resolved)
        # 若 resolve() 后不再是 UNC 路径，说明被静默映射（不可达）
        return resolved_str.startswith("\\\\")
    except Exception:
        return False


def get_storage_root() -> Path:
    """统一文件存储根。未设置时默认使用仓库根。"""
    return _resolve_root(
        os.getenv("SIQQIS_STORAGE_ROOT"),
        base=PROJECT_ROOT,
        default_relative=".",
    )


def get_hot_local_root() -> Path:
    """本机热路径根。用于后续缓存/临时落盘，不默认落到 NAS。"""
    return _resolve_root(
        os.getenv("SIQQIS_HOT_LOCAL_ROOT"),
        base=PROJECT_ROOT,
        default_relative=str(DEFAULT_HOT_LOCAL_ROOT.relative_to(PROJECT_ROOT)),
    )


def resolve_storage_path(
    raw: str | os.PathLike[str] | None,
    *,
    default_relative: str,
    base: Path | None = None,
) -> Path:
    """将绝对路径直接保留；相对路径稳定解析到统一文件存储根。"""
    return _resolve_root(raw, base=base or get_storage_root(), default_relative=default_relative)


def get_data_root() -> Path:
    """统一 data 根，兼容历史 SIQQIS_DATA_PATH。

    若 SIQQIS_DATA_PATH 指向 UNC，先探测可达性；不可达时 fallback 到本地 data root
    并写 warning 日志，防止静默退化到本地盘符。

    ADR-0225: 若 startup_nas_health_check() 已设置全局降级模式，
    直接返回本地 data root，不再尝试 NAS 路径。
    """
    if _NAS_DEGRADED_MODE or _FORCE_LOCAL_MODE:
        return get_local_data_root()
    data_path = os.getenv("SIQQIS_DATA_PATH", "")
    if data_path.startswith("\\\\"):
        if not _probe_unc_reachability(data_path):
            logger.warning(
                "[storage_roots] UNC path %s unreachable (probe failed), "
                "falling back to local data root. "
                "Run `scripts/diagnostics/probe_unc.ps1` to diagnose.",
                data_path,
            )
            return get_local_data_root()
    root = resolve_storage_path(os.getenv("SIQQIS_DATA_PATH"), default_relative="data")
    _warn_ghost_data_root(root)
    return root


def _warn_ghost_data_root(root: Path) -> None:
    """叠层幽灵目录防呆（SOP v0.3 §2.4）：SIQQIS_STORAGE_ROOT 指向 data 子目录时，
    get_data_root() 会解析成 根/data/data，读侧全 miss 致面板数值归零。
    仅告警不阻断——部分历史环境可能依赖旧解析，由巡检/人工处置。"""
    try:
        s = str(root).replace("/", "\\")
        if s.endswith("\\data\\data") or s.endswith("/data/data"):
            logger.warning(
                "[storage_roots] 叠层幽灵目录告警: get_data_root()=%s 以 data\\data 结尾。"
                "检查 .env.development: SIQQIS_STORAGE_ROOT 必须指仓库根（. 或绝对路径），"
                "禁止指向 data 子目录（SOP v0.3 §2.4）。",
                root,
            )
    except Exception:
        pass


def get_local_data_root() -> Path:
    """永远的本地 data 根（仓库目录 / data）· 不受 SIQQIS_DATA_PATH 环境变量影响。

    用途: `siqqis` 面板系列 API reader 强制读本地 → 对应 writer 需双写本地。
    相关合约: reader/writer schema 契约（参 `ide/rules/data-root-consistency.mdc`）。
    """
    return PROJECT_ROOT / "data"


def dual_write_data_json(relative_path: str | os.PathLike[str], payload: str) -> list[Path]:
    """把一份 JSON/文本内容同时写到 UNC 数据根 + 本地数据根。

    - relative_path: 相对 data/ 的子路径（例: "governance/unknown_unknowns_summary.json"）
    - payload: 已序列化的字符串内容（utf-8）
    返回实际写入的路径列表（用于日志与断言）。

    设计原则:
    - UNC 写失败不应阻塞本地（反之亦然）
    - 若两根已解析到同一 resolve(), 只写一份避免 race
    """
    rel = Path(relative_path)
    if rel.is_absolute():
        raise ValueError(f"dual_write_data_json 只接受相对路径, 不接受: {rel}")
    written: list[Path] = []
    for root in (get_data_root(), get_local_data_root()):
        try:
            target = root / rel
            if any(target.resolve() == w.resolve() for w in written):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(payload, encoding="utf-8")
            written.append(target)
        except (OSError, PermissionError):
            continue
    return written


def get_auth_data_root() -> Path:
    return resolve_storage_path(os.getenv("AUTH_DATA_PATH"), default_relative="data/auth")


def get_review_data_root() -> Path:
    return resolve_storage_path(os.getenv("REVIEW_DATA_PATH"), default_relative="data/review_data")


def get_api_gateway_data_root() -> Path:
    return resolve_storage_path(os.getenv("API_GATEWAY_DATA_ROOT"), default_relative="data/gateway")


def get_api_gateway_config_file() -> Path:
    raw = os.getenv("API_GATEWAY_CONFIG_PATH")
    if raw:
        return resolve_storage_path(raw, default_relative="data/gateway/configs.json")
    return get_api_gateway_data_root() / "configs.json"


def get_runtime_health_root() -> Path:
    raw = os.getenv("SIQQIS_RUNTIME_DATA_PATH")
    if raw:
        return resolve_storage_path(raw, default_relative="data/runtime_health")
    return get_data_root() / "runtime_health"


def get_log_root() -> Path:
    """统一日志根路径。

    所有日志 I/O（读/写/轮转/治理）必须通过此函数获取日志根目录，
    禁止在业务代码中 hardcode ``Path(__file__).parent.parent / "logs"``
    或相对路径 ``"logs/..."``（依赖 CWD）。

    优先级：
    1. 环境变量 ``SIQQIS_LOG_ROOT``（生产通常指向外部热目录）
    2. 默认回退 ``PROJECT_ROOT / "logs"``（开发/单机模式）
    """
    raw = os.getenv("SIQQIS_LOG_ROOT")
    if raw:
        return _resolve_root(raw, base=get_hot_local_root(), default_relative="logs")
    # 默认回退到项目根 logs/ — 不使用 get_hot_local_root() 以避免散落到 output/storage_hot_local/
    return PROJECT_ROOT / "logs"


def get_creative_storage_root() -> Path:
    return resolve_storage_path(
        os.getenv("SIQQIS_CREATIVE_STORAGE_ROOT"),
        default_relative="data/creative",
    )


def get_creative_data_root() -> Path:
    raw = os.getenv("SIQQIS_CREATIVE_DATA_ROOT")
    if raw:
        return resolve_storage_path(raw, default_relative="data/creative")
    return get_data_root() / "creative"


def get_review_editing_assets_root() -> Path:
    return resolve_storage_path(
        os.getenv("SIQQIS_REVIEW_EDITING_ASSETS_ROOT"),
        default_relative="data/assets/review_editing",
    )


def get_dispatch_root() -> Path:
    return resolve_storage_path(
        os.getenv("SIQQIS_DISPATCH_ROOT"),
        default_relative="data/dispatch",
    )


def get_dispatch_config_root() -> Path:
    return resolve_storage_path(
        os.getenv("SIQQIS_DISPATCH_CONFIG_ROOT"),
        default_relative="data/config/dispatch",
    )


# ── ADR-0225 P3: 热数据迁移 — 高频读写小文件(<1MB)走本地 SSD ──
# 以下 root 函数返回 _hot_data/data/* 路径（本地），NAS 通过 dual_write / nas_spool 异步同步

def get_tasks_data_root() -> Path:
    """任务数据根 — 本地热路径。大文件仍走 NAS get_data_root()。"""
    return ensure_hot_dir("data/tasks")


def get_video_tasks_root() -> Path:
    """视频任务根 — NAS（大文件不宜本地热路径）。"""
    return get_data_root() / "video_tasks"


def get_artifacts_root() -> Path:
    """产出物根 — NAS（大文件不宜本地热路径）。"""
    return get_data_root() / "artifacts"


def get_cluster_presets_root() -> Path:
    """集群预设配置 — 本地热路径。"""
    return ensure_hot_dir("data/config/cluster_presets")


def get_agent_inbox_root() -> Path:
    """Agent 收件箱 — 本地热路径。"""
    return ensure_hot_dir("data/agent_inbox")


def get_governance_data_root() -> Path:
    """治理数据根 — 本地热路径。"""
    return ensure_hot_dir("data/governance")


def get_king_evolution_root() -> Path:
    """大王进化数据 — 本地热路径。"""
    return ensure_hot_dir("data/king_evolution")


def get_feedback_aggregation_path() -> Path:
    """反馈聚合缓存唯一权威落点：king_evolution 热根 siqqis_core/（daemon/siqqis_core_tasks.py 写）。

    2026-12-22 波次12 修分叉：3 个读者曾硬写 data/siqqis_core/feedback_aggregation.json（不存在），
    与写方 KING_DIR/siqqis_core 永不相见 → feedback_risk/OEL/nightly 全读空。读者统一走本出口。
    """
    return get_king_evolution_root() / "siqqis_core" / "feedback_aggregation.json"


def get_review_runtime_root() -> Path:
    """审核运行时数据 — 本地热路径。"""
    return ensure_hot_dir("data/review")


def get_review_events_root() -> Path:
    """审核事件数据 — 本地热路径。"""
    return ensure_hot_dir("data/events")


def get_session_runtime_root() -> Path:
    """Agent session runtime 数据根 — 永远本地。

    设计原则：session runtime 数据（progress_card、route_detail、
    gate_full_packet 等）是单机生命周期数据，天然不应该跨 NAS。
    硬重启后 NAS 挂载延迟不应影响 agent 会话状态的读写。

    ADR-0232: 将此路径从 get_data_root()（可能走 NAS）迁移到
    get_local_data_root()（永远本地），消除 DEGRADED MODE 对
    agent 会话数据的影响。
    """
    return get_local_data_root() / "session_runtime"


def get_session_context_root() -> Path:
    """Agent session context 数据根 — 永远本地。

    active_snapshot、session mind events 等上下文数据与 session_runtime
    同生命周期，不应依赖 NAS。
    """
    return get_local_data_root() / "session_context"


def get_agent_routing_root() -> Path:
    """Agent routing 运行时数据根 — 永远本地。

    workflow_graph.json、rooms.json 等路由拓扑数据是高频读写的
    进程间通信状态，不应走 NAS。
    """
    return get_local_data_root() / "agent_routing"


def get_service_events_root() -> Path:
    """Service events 日志根 — 永远本地。

    服务生命周期事件（service_events_*.jsonl）是本地时序日志，
    不需要 NAS 持久化。
    """
    return get_local_data_root() / "service_events"


# ──────────────────────────────────────────────
# Tiered Storage: hot_local vs nas_backup (v2.0, 2026-06-03)
# ──────────────────────────────────────────────
# 
# 设计理念：
# - 小文件（<1MB，频繁读写）→ get_hot_data_root() → 本机 SSD 磁盘，零网络 I/O
# - NAS 作为长期备份 → scripts/storage/backup_storage_to_nas.py 异步推
# - 大文件（视频、素材、上传物）→ 直访 NAS，不走任何中间层
#
# 已本地化的小数据域：
#   data/creative_projects/*.json          ← 创意项目状态 (几KB~几十KB)
#   data/knowledge_graph/kg_*_lite.json    ← KG 轻量拓扑索引
#
# 待本地化的候选：
#   data/governance/latest_check.json      ← 治理健康快照
#   data/agent_router_state.json           ← 路由器状态
#   data/config/dispatch/*.json            ← 分发配置
#   data/business_capabilities/*.json      ← 业务能力定义

_HOT_DATA_DIR = "_hot_data"  # 与 repo root 同级，不在 .git 中

_HYBRID_LOCKS: dict[str, asyncio.Lock | threading.Lock] = {}  # keyed per domain


def get_hot_data_root() -> Path:
    """热数据根 — 始终本机 PATH，不受 SIQQIS_STORAGE_ROOT/NAS 影响。
    
    小文件（<1MB，高频读写）的落地目录。NAS 通过后台备份任务做冷备份。
    """
    return PROJECT_ROOT / _HOT_DATA_DIR


def ensure_hot_dir(relative: str | os.PathLike[str]) -> Path:
    """确保热数据子目录存在，返回绝对路径。"""
    target = get_hot_data_root() / relative
    target.mkdir(parents=True, exist_ok=True)
    return target


def read_hot_file(relative: str | os.PathLike[str]) -> str | None:
    """读热数据文件，不存在返回 None。"""
    path = get_hot_data_root() / relative
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, FileNotFoundError):
        return None


def read_hot_json(relative: str | os.PathLike[str]) -> dict | list | None:
    """读热数据 JSON 文件，解析为 Python 对象。"""
    import json
    content = read_hot_file(relative)
    if content is None:
        return None
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        return None


def write_hot_file(relative: str | os.PathLike[str], content: str, *, backup_to_nas: bool = True) -> list[Path]:
    """写热数据文件到本地热盘。可选同时备份到 NAS。
    
    返回写入路径列表。
    """
    rel = Path(relative)
    if rel.is_absolute():
        raise ValueError(f"write_hot_file 只接受相对路径: {rel}")
    
    written: list[Path] = []
    hot_path = get_hot_data_root() / rel
    hot_path.parent.mkdir(parents=True, exist_ok=True)
    hot_path.write_text(content, encoding="utf-8")
    written.append(hot_path)
    
    if backup_to_nas:
        # 同步双写到 NAS — 不阻塞主线程时可用此；主循环内请用 background scheduler 异步
        try:
            nas_path = get_data_root() / rel
            nas_path.parent.mkdir(parents=True, exist_ok=True)
            nas_path.write_text(content, encoding="utf-8")
            written.append(nas_path)
        except OSError:
            pass  # NAS 失败不抛错
    
    return written


# ── ADR-0225 P1: 本地优先读取 ─────────────────────────────────

def read_data_file(relative_path: str | os.PathLike[str], *, encoding: str = "utf-8") -> str | None:
    """读取 data 文件，本地优先。

    策略：
    1. 先读本地副本 (get_local_data_root())
    2. 本地无 → 读 NAS (get_data_root())
    3. NAS 有 → 自动镜像到本地（下次本地优先命中）
    4. 都无 → 返回 None

    NAS 不可达时优雅降级：不抛异常，返回 None 或本地旧版本。
    """
    import shutil as _shutil

    rel = Path(relative_path)
    if rel.is_absolute():
        raise ValueError(f"read_data_file 只接受相对路径: {rel}")

    # 1) 本地优先
    local_path = get_local_data_root() / rel
    try:
        if local_path.exists():
            return local_path.read_text(encoding=encoding)
    except OSError:
        pass  # 本地读失败 → 继续尝试 NAS

    # 2) NAS fallback
    if not _NAS_DEGRADED_MODE:
        try:
            nas_path = get_data_root() / rel
            if nas_path.exists() and not local_path.exists():
                content = nas_path.read_text(encoding=encoding)
                # 3) 自动镜像到本地
                try:
                    local_path.parent.mkdir(parents=True, exist_ok=True)
                    local_path.write_text(content, encoding=encoding)
                except OSError:
                    pass
                return content
        except OSError:
            pass

    # 4) 都失败 → 返回 None（调用方自行处理）
    return None


def read_data_json(relative_path: str | os.PathLike[str]) -> dict | list | None:
    """读取 data JSON 文件，本地优先。返回解析后的 Python 对象。"""
    import json as _json

    content = read_data_file(relative_path)
    if content is None:
        return None
    try:
        return _json.loads(content)
    except _json.JSONDecodeError:
        logger.warning("[storage_roots] JSON decode failed for: %s", relative_path)
        return None


def ensure_local_mirror(relative_path: str | os.PathLike[str]) -> bool:
    """确保指定相对路径在本地有镜像副本。

    NAS 正常时从 NAS 拉取到本地；NAS 不可达时不做任何操作。
    返回 True 表示本地已有副本（或镜像成功）。
    """
    rel = Path(relative_path)
    if rel.is_absolute():
        return False

    local_path = get_local_data_root() / rel
    if local_path.exists():
        return True

    if _NAS_DEGRADED_MODE:
        return False

    try:
        nas_path = get_data_root() / rel
        if nas_path.exists():
            local_path.parent.mkdir(parents=True, exist_ok=True)
            if nas_path.is_file():
                import shutil as _shutil
                _shutil.copy2(str(nas_path), str(local_path))
            elif nas_path.is_dir():
                import shutil as _shutil
                _shutil.copytree(str(nas_path), str(local_path), dirs_exist_ok=True)
            return True
    except OSError:
        pass
    return False


# ── ADR-0225 P2: 通用双写 + spool 异步回传 ──────────────────────

def dual_write(
    relative_path: str | os.PathLike[str],
    content: str | bytes,
    *,
    encoding: str = "utf-8",
) -> dict[str, bool]:
    """通用双写：本地 data root + NAS data root。

    策略：
    - 本地写入必须成功（本地 SSD 极少故障）
    - NAS 写入尽力而为，失败 → spool 到 nas_spool 等异步回传
    - 若两根已解析到同一路径（NAS 不可达降级），只写一次

    Returns:
        {"local": True, "nas": True/False, "spooled": True/False}
    """
    result = {"local": False, "nas": False, "spooled": False}
    rel = Path(relative_path)
    if rel.is_absolute():
        raise ValueError(f"dual_write 只接受相对路径: {rel}")

    is_bytes = isinstance(content, bytes)

    # 1) 本地写入（必须成功）
    local_path = get_local_data_root() / rel
    try:
        local_path.parent.mkdir(parents=True, exist_ok=True)
        if is_bytes:
            local_path.write_bytes(content)
        else:
            local_path.write_text(content, encoding=encoding)
        result["local"] = True
    except OSError as exc:
        logger.error("[storage_roots] dual_write local failed: %s — %s", rel, exc)
        return result  # 本地都写不了，放弃

    # 2) NAS 写入（尽力而为）
    nas_path = get_data_root() / rel
    # 检测是否同路径（降级模式下可能相同）
    try:
        if nas_path.resolve() == local_path.resolve():
            result["nas"] = True  # 同路径，已写入
            return result
    except OSError:
        pass

    try:
        nas_path.parent.mkdir(parents=True, exist_ok=True)
        if is_bytes:
            nas_path.write_bytes(content)
        else:
            nas_path.write_text(content, encoding=encoding)
        result["nas"] = True
    except OSError as exc:
        # 3) NAS 写入失败 → spool 到本地 nas_spool 目录
        logger.warning(
            "[storage_roots] dual_write NAS failed, spooling: %s — %s", rel, exc
        )
        try:
            _spool_for_nas_sync(rel, content, encoding=encoding)
            result["spooled"] = True
        except Exception as spool_exc:
            logger.error("[storage_roots] dual_write spool failed: %s — %s", rel, spool_exc)

    return result


def dual_write_json(
    relative_path: str | os.PathLike[str],
    payload: dict | list,
) -> dict[str, bool]:
    """双写 JSON 数据。payload 会自动序列化。"""
    import json as _json
    content = _json.dumps(payload, ensure_ascii=False, indent=2, default=str)
    return dual_write(relative_path, content, encoding="utf-8")


def get_nas_spool_dir() -> Path:
    """NAS spool 目录 — 本地暂存待异步回传的文件。"""
    spool_dir = get_hot_local_root() / "nas_spool"
    spool_dir.mkdir(parents=True, exist_ok=True)
    return spool_dir


def _spool_for_nas_sync(relative_path: Path, content: str | bytes, *, encoding: str = "utf-8") -> None:
    """将写入内容暂存到 nas_spool 目录，等待 nas_spool_uploader 异步回传。"""
    import json as _json

    spool_root = get_nas_spool_dir()
    # 在 spool 下镜像相同目录结构
    spool_file = spool_root / relative_path
    spool_file.parent.mkdir(parents=True, exist_ok=True)

    is_bytes = isinstance(content, bytes)
    if is_bytes:
        spool_file.write_bytes(content)
    else:
        spool_file.write_text(content, encoding=encoding)

    # 写 .pending_upload.json 标记文件
    marker = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "rel_path": str(relative_path).replace("\\", "/"),
        "io_type": "bytes" if is_bytes else "text",
        "encoding": encoding if not is_bytes else None,
        "size": len(content),
    }
    # 标记文件放在同目录的 .pending_upload.json（追加模式）
    marker_path = spool_file.parent / ".pending_upload.json"
    try:
        existing: list = []
        if marker_path.exists():
            existing = _json.loads(marker_path.read_text(encoding="utf-8"))
        # 去重：同 rel_path 只保留最新
        existing = [e for e in existing if e.get("rel_path") != marker["rel_path"]]
        existing.append(marker)
        marker_path.write_text(_json.dumps(existing, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        # 标记写入失败不阻塞主流程
        pass


def get_creative_projects_hot_root() -> Path:
    """创意项目 JSON 存储根（本地热数据）。"""
    return ensure_hot_dir("data/creative_projects")


def get_creative_hot_root() -> Path:
    """创意任务元数据 + 历史数据热路径（本地 SSD，不走 NAS）。

    读取端：_common_support.load_metadata / _endpoints_creative.get_history_list 优先读此路径
    写入端：save_metadata / 任务创建双写 NAS + hot

    ADR-0190: 创意任务元数据（tasks_metadata.json 3.2MB）和历史数据（history/*.json）
    原走 NAS SMB，API 延迟 2-4s。迁移到 _hot_data/data/creative/ 后 < 50ms。
    """
    return ensure_hot_dir("data/creative")


def get_creative_hot_metadata_path() -> Path:
    """tasks_metadata.json 热路径。"""
    return get_creative_hot_root() / "tasks_metadata.json"


def get_creative_hot_history_dir() -> Path:
    """history/ 热路径。"""
    return get_creative_hot_root() / "history"


def get_governance_check_hot_path() -> Path:
    """治理健康快照 latest_check.json 的本地热路径。
    
    写入端（governance_health_check 等脚本）→ dual-write 到 _hot_data/data/governance/latest_check.json + NAS
    读取端（orcerry/skyeye/north_star/dashboard 等 ~30+ API）→ 优先读本地，fallback 到 NAS
    
    ADR-0165 P1: 高频读取的治理快照必须走本地 SSD（~KB 文件，每次治理检查后写，被数十个面板高频读）
    """
    return ensure_hot_dir("data/governance/latest_check.json")


def get_agent_router_state_hot_path() -> Path:
    """路由器状态 agent_router_state.json 的本地热路径。
    
    写入端（router perception/hooks）→ dual-write
    读取端（orcerry/nodes/dashboard ~8 个读者）→ 优先读本地
    
    ADR-0165 P2: 路由器状态切换时写，低频写高频读场景
    """
    return ensure_hot_dir("data/agent_router_state.json")


def is_unc_fallback_active() -> bool:
    """当前进程是否在某次 _resolve_root 中触发过 UNC fallback。

    供运维 / 诊断 / observability snapshot 读取（对应 STORAGE_ROOT_UNC_FALLBACK_DESIGN §2.3）。
    """
    return _UNC_FALLBACK_TRIGGERED


_NAS_REACHABLE_CACHE: Tuple[float, bool] = (0.0, False)
_NAS_REACHABLE_CACHE_TTL = 60.0  # 缓存 60 秒


def nas_reachable(timeout: float = 5.0) -> bool:
    """ADR-0219: 快速检测 NAS SMB 是否可达。

    使用 _probe_unc_reachability 做 cmd /c dir 检测，结果缓存 60 秒。
    各启动脚本可在 port guard 之后、heavy import 之前调用，避免盲目尝试 20+ 次 UNC resolve。

    Args:
        timeout: cmd /c dir 探测超时秒数（默认 5.0）

    Returns:
        True 若 NAS 可达，False 若不可达或超时。
    """
    global _NAS_REACHABLE_CACHE
    now = time.monotonic()
    last_ts, last_result = _NAS_REACHABLE_CACHE
    if now - last_ts < _NAS_REACHABLE_CACHE_TTL:
        return last_result

    stor_root = os.environ.get("SIQQIS_STORAGE_ROOT", "")
    if not stor_root.startswith("\\\\"):
        _NAS_REACHABLE_CACHE = (now, True)
        return True

    result = _probe_unc_reachability(stor_root, timeout=timeout)
    _NAS_REACHABLE_CACHE = (now, result)
    if not result:
        logger.warning(
            "[storage_roots] NAS unreachable (probe failed): %s — "
            "services will use local PROJECT_ROOT fallback paths",
            stor_root,
        )
    return result


def is_nas_degraded() -> bool:
    """返回当前进程是否处于 NAS 降级模式。

    供 health endpoint / 治理看板 / 诊断脚本读取。
    """
    return _NAS_DEGRADED_MODE


def is_force_local_mode() -> bool:
    """返回当前进程是否处于强制本地模式（运维主动切换）。

    ADR-0270: 强制本地模式优先级高于自动降级——
    即使用户手动切到本地后 NAS 恢复，也不会自动切回。
    """
    return _FORCE_LOCAL_MODE


def force_local_mode() -> None:
    """ADR-0270: 强制切换到本地存储模式。

    调用后所有 get_data_root() 返回本地路径，所有写入走本地+spool。
    与 _NAS_DEGRADED_MODE（自动降级）为 OR 关系。
    供调试台 /health/nas/force-local 端点调用。
    """
    global _FORCE_LOCAL_MODE
    _FORCE_LOCAL_MODE = True
    logger.warning(
        "[storage_roots] ⚠ FORCE LOCAL MODE activated — "
        "all reads/writes will use local storage. "
        "NAS writes will be spooled for later sync. "
        "Call restore_nas_mode() to revert."
    )


def restore_nas_mode() -> None:
    """ADR-0270: 取消强制本地模式，恢复自动路由。

    恢复后 get_data_root() 的行为取决于 _NAS_DEGRADED_MODE：
    - NAS 恢复 → 返回 NAS 路径
    - NAS 仍不可达 → 继续返回本地路径（自动降级）
    spool 中积压的文件由 nas_spool_uploader 自动回传。
    """
    global _FORCE_LOCAL_MODE
    if _FORCE_LOCAL_MODE:
        _FORCE_LOCAL_MODE = False
        logger.info(
            "[storage_roots] Force local mode deactivated — "
            "storage routing restored to automatic (NAS if reachable)."
        )


def startup_nas_health_check(timeout: float = 5.0) -> bool:
    """ADR-0225: 服务启动时调用一次，探测 NAS 可达性。

    NAS 不可达 → 自动设置 _NAS_DEGRADED_MODE → 所有 get_data_root()
    及依赖它的 get_*_root() 自动路由到 get_local_data_root()。

    设计原则：
    - 宁可降级启动（用本地数据），也不阻塞启动（等 NAS 恢复）
    - 降级模式下写路径走 dual_write（本地 + nas_spool 异步回传）
    - NAS 恢复后无需重启，nas_spool_uploader 自动同步

    Args:
        timeout: 探测超时秒数（默认 5.0）

    Returns:
        True 若 NAS 可达（正常模式），False 若不可达（降级模式）。
    """
    global _NAS_DEGRADED_MODE

    stor_root = os.environ.get("SIQQIS_STORAGE_ROOT", "")
    if not stor_root.startswith("\\\\"):
        # 非 UNC 路径（本地开发或已映射盘符）→ 正常模式
        logger.info("[storage_roots] STORAGE_ROOT is local path, NAS health check skipped")
        return True

    if os.environ.get("SIQQIS_SKIP_NAS_STARTUP_CHECK", "").strip() in {"1", "true", "yes", "on"}:
        logger.info("[storage_roots] NAS startup check skipped (SIQQIS_SKIP_NAS_STARTUP_CHECK=1)")
        return True

    reachable = nas_reachable(timeout=timeout)
    if not reachable:
        _NAS_DEGRADED_MODE = True
        logger.warning(
            "[storage_roots] ⚠ NAS UNREACHABLE at startup: %s — "
            "entering DEGRADED MODE (all data roots → local). "
            "Services will use local PROJECT_ROOT/data for reads/writes. "
            "nas_spool_uploader will sync back when NAS recovers.",
            stor_root,
        )
    else:
        logger.info("[storage_roots] NAS reachable at startup: %s ✓", stor_root)

    return reachable


def get_storage_contract_snapshot() -> Dict[str, Any]:
    """返回当前解析后的核心存储契约，供诊断/脚本/运维文档复用。

    ADR-0225: 新增 nas_degraded / nas_spool_depth 等可观测性字段。
    """
    # 计算 nas_spool 队列深度
    spool_depth = 0
    spool_dir = get_hot_local_root() / "nas_spool"
    if spool_dir.exists():
        try:
            spool_depth = sum(1 for _ in spool_dir.rglob(".pending_upload.json"))
        except OSError:
            pass

    return {
        "project_root": str(PROJECT_ROOT),
        "unc_fallback_active": _UNC_FALLBACK_TRIGGERED,
        "nas_degraded": _NAS_DEGRADED_MODE,
        "force_local": _FORCE_LOCAL_MODE,
        "nas_reachable": nas_reachable() if not _NAS_DEGRADED_MODE and not _FORCE_LOCAL_MODE else False,
        "nas_spool_depth": spool_depth,
        "storage_root": str(get_storage_root()),
        "hot_local_root": str(get_hot_local_root()),
        "data_root": str(get_data_root()),
        "auth_data_root": str(get_auth_data_root()),
        "review_data_root": str(get_review_data_root()),
        "api_gateway_data_root": str(get_api_gateway_data_root()),
        "api_gateway_config_file": str(get_api_gateway_config_file()),
        "runtime_health_root": str(get_runtime_health_root()),
        "log_root": str(get_log_root()),
        "creative_storage_root": str(get_creative_storage_root()),
        "creative_data_root": str(get_creative_data_root()),
        "review_editing_assets_root": str(get_review_editing_assets_root()),
        "dispatch_root": str(get_dispatch_root()),
        "dispatch_config_root": str(get_dispatch_config_root()),
        "tasks_data_root": str(get_tasks_data_root()),
        "video_tasks_root": str(get_video_tasks_root()),
        "artifacts_root": str(get_artifacts_root()),
        "cluster_presets_root": str(get_cluster_presets_root()),
        "agent_inbox_root": str(get_agent_inbox_root()),
        "governance_data_root": str(get_governance_data_root()),
        "king_evolution_root": str(get_king_evolution_root()),
        "review_runtime_root": str(get_review_runtime_root()),
        "review_events_root": str(get_review_events_root()),
        "env": {
            "SIQQIS_STORAGE_ROOT": os.getenv("SIQQIS_STORAGE_ROOT", ""),
            "SIQQIS_HOT_LOCAL_ROOT": os.getenv("SIQQIS_HOT_LOCAL_ROOT", ""),
            "SIQQIS_DATA_PATH": os.getenv("SIQQIS_DATA_PATH", ""),
            "AUTH_DATA_PATH": os.getenv("AUTH_DATA_PATH", ""),
            "REVIEW_DATA_PATH": os.getenv("REVIEW_DATA_PATH", ""),
            "API_GATEWAY_DATA_ROOT": os.getenv("API_GATEWAY_DATA_ROOT", ""),
            "API_GATEWAY_CONFIG_PATH": os.getenv("API_GATEWAY_CONFIG_PATH", ""),
            "SIQQIS_RUNTIME_DATA_PATH": os.getenv("SIQQIS_RUNTIME_DATA_PATH", ""),
            "SIQQIS_LOG_ROOT": os.getenv("SIQQIS_LOG_ROOT", ""),
            "SIQQIS_CREATIVE_STORAGE_ROOT": os.getenv("SIQQIS_CREATIVE_STORAGE_ROOT", ""),
            "SIQQIS_CREATIVE_DATA_ROOT": os.getenv("SIQQIS_CREATIVE_DATA_ROOT", ""),
            "SIQQIS_REVIEW_EDITING_ASSETS_ROOT": os.getenv("SIQQIS_REVIEW_EDITING_ASSETS_ROOT", ""),
            "SIQQIS_DISPATCH_ROOT": os.getenv("SIQQIS_DISPATCH_ROOT", ""),
            "SIQQIS_DISPATCH_CONFIG_ROOT": os.getenv("SIQQIS_DISPATCH_CONFIG_ROOT", ""),
        },
    }


def get_nas_spool_stats() -> dict[str, int | str]:
    """返回 NAS spool 队列统计信息，供治理看板/health endpoint 使用。

    Returns:
        {"depth": 待回传标记数, "oldest_age_s": 最老标记的年龄秒数,
         "status": "idle"|"backlog"|"stale"}
    """
    spool_dir = get_hot_local_root() / "nas_spool"
    if not spool_dir.exists():
        return {"depth": 0, "oldest_age_s": 0, "status": "idle"}

    markers = []
    try:
        for p in spool_dir.rglob(".pending_upload.json"):
            markers.append((p.stat().st_mtime, p))
    except OSError:
        return {"depth": -1, "oldest_age_s": -1, "status": "error"}

    depth = len(markers)
    if depth == 0:
        return {"depth": 0, "oldest_age_s": 0, "status": "idle"}

    oldest_mtime = min(m[0] for m in markers)
    oldest_age_s = time.monotonic() - oldest_mtime

    if oldest_age_s > 3600:
        status = "stale"  # 超过 1 小时未回传 → 告警
    elif depth > 20:
        status = "backlog"  # 积压超过 20 个标记
    else:
        status = "pending"

    return {"depth": depth, "oldest_age_s": round(oldest_age_s, 1), "status": status}


def nas_status() -> dict[str, Any]:
    """ADR-0225 P4: NAS 全状态快照，供 health endpoint / 治理看板 / 诊断脚本。

    Returns:
        {
            "degraded": bool,           # 是否全局降级模式
            "reachable": bool,           # NAS 是否当前可达
            "unc_fallback": bool,        # UNC fallback 是否触发过
            "spool": {...},              # spool 队列统计
            "unc_root": str,             # NAS 根路径
            "local_root": str,           # 本地降级路径
            "hot_root": str,             # 热数据本地根
            "contract": {...},           # 完整存储契约快照（精简 key）
        }
    """
    return {
        "degraded": _NAS_DEGRADED_MODE,
        "force_local": _FORCE_LOCAL_MODE,
        "reachable": nas_reachable() if not _NAS_DEGRADED_MODE and not _FORCE_LOCAL_MODE else False,
        "unc_fallback": _UNC_FALLBACK_TRIGGERED,
        "spool": get_nas_spool_stats(),
        "unc_root": str(get_data_root() if not _NAS_DEGRADED_MODE and not _FORCE_LOCAL_MODE else get_local_data_root()),
        "local_root": str(get_local_data_root()),
        "hot_root": str(get_hot_local_root()),
        "contract": {
            k: v for k, v in get_storage_contract_snapshot().items()
            if k in ("unc_fallback_active", "nas_degraded", "force_local", "nas_reachable",
                     "nas_spool_depth", "data_root", "hot_local_root",
                     "tasks_data_root", "dispatch_root", "review_runtime_root",
                     "governance_data_root")
        },
    }


# ── ADR-0164: 文件元数据缓存层 ──────────────────────────────────
# 减少 siqqis API 对 NAS SMB 的重复 stat/glob/mtime 调用
# 每源独立 TTL，miss 时穿透文件系统

_FILE_META_CACHE_TTL = float(os.getenv("FILE_META_CACHE_TTL_SECONDS", "15") or "15")
_FILE_META_GLOB_TTL = float(os.getenv("FILE_META_GLOB_TTL_SECONDS", "30") or "30")  # glob 结果变化慢，TTL 更长


class LocalFileMetaCache:
    """ADR-0164 进程内文件元数据缓存 — 减少 NAS stat/glob/mtime 穿透。

    用法:
        cache = LocalFileMetaCache()
        mtime, size = cache.stat(path)  # 缓存 stat 结果
        files = cache.glob(dir, "*.json")  # 缓存 glob 结果
        age = cache.mtime_age(path)  # 缓存 mtime 检查
    """

    def __init__(self) -> None:
        self._lock = Lock()
        self._stat_cache: Dict[str, tuple[float, os.stat_result]] = {}   # str(path) → (ts, stat_result)
        self._glob_cache: Dict[str, tuple[float, List[Path]]] = {}       # str(dir)/pattern → (ts, [paths])
        self._mtime_cache: Dict[str, tuple[float, float]] = {}           # str(path) → (ts, mtime)
        self._stats: Dict[str, int] = {"hit": 0, "miss": 0}

    def stat(self, path: Path, ttl: float | None = None) -> os.stat_result | None:
        """缓存 stat 调用。未命中返回 None，调用方应自行穿透。"""
        key = str(path)
        ttl_val = ttl if ttl is not None else _FILE_META_CACHE_TTL
        now = time.monotonic()
        with self._lock:
            entry = self._stat_cache.get(key)
            if entry is not None and (now - entry[0]) <= ttl_val:
                self._stats["hit"] += 1
                return entry[1]
        self._stats["miss"] += 1
        return None

    def set_stat(self, path: Path, result: os.stat_result) -> None:
        """写入 stat 缓存。"""
        with self._lock:
            self._stat_cache[str(path)] = (time.monotonic(), result)

    def mtime(self, path: Path, ttl: float | None = None) -> float | None:
        """缓存 st_mtime 检查。返回 Unix timestamp 或 None。"""
        key = str(path)
        ttl_val = ttl if ttl is not None else _FILE_META_CACHE_TTL
        now = time.monotonic()
        with self._lock:
            entry = self._mtime_cache.get(key)
            if entry is not None and (now - entry[0]) <= ttl_val:
                self._stats["hit"] += 1
                return entry[1]
        # 穿透
        try:
            mtime_val = path.stat().st_mtime
        except OSError:
            self._stats["miss"] += 1
            return None
        with self._lock:
            self._mtime_cache[key] = (time.monotonic(), mtime_val)
        self._stats["miss"] += 1
        return mtime_val

    def exists(self, path: Path, ttl: float | None = None) -> bool:
        """缓存 exists 检查。"""
        return self.mtime(path, ttl) is not None

    async def async_mtime(self, path: Path, ttl: float | None = None) -> Optional[float]:
        """异步版 mtime：将 path.stat() 跑在线程池中，避免 SMB/NAS 阻塞事件循环。"""
        import asyncio
        import concurrent.futures

        key = str(path)
        ttl_val = ttl if ttl is not None else _FILE_META_CACHE_TTL
        now = time.monotonic()
        with self._lock:
            entry = self._mtime_cache.get(key)
            if entry is not None and (now - entry[0]) <= ttl_val:
                self._stats["hit"] += 1
                return entry[1]
        # 穿透：在线程池中执行 stat，避免阻塞事件循环
        try:
            _loop = asyncio.get_running_loop()
            mtime_val = await _loop.run_in_executor(
                None, lambda: path.stat().st_mtime
            )
        except (OSError, concurrent.futures.CancelledError):
            self._stats["miss"] += 1
            return None
        with self._lock:
            self._mtime_cache[key] = (time.monotonic(), mtime_val)
        self._stats["miss"] += 1
        return mtime_val

    async def async_exists(self, path: Path, ttl: float | None = None) -> bool:
        """异步版 exists 检查。"""
        return await self.async_mtime(path, ttl) is not None

    def glob(self, directory: Path, pattern: str, ttl: float | None = None) -> list[Path] | None:
        """缓存 glob 调用。未命中返回 None，调用方应自行穿透。"""
        key = f"{str(directory)}|{pattern}"
        ttl_val = ttl if ttl is not None else _FILE_META_GLOB_TTL
        now = time.monotonic()
        with self._lock:
            entry = self._glob_cache.get(key)
            if entry is not None and (now - entry[0]) <= ttl_val:
                self._stats["hit"] += 1
                return list(entry[1])
        self._stats["miss"] += 1
        return None

    def set_glob(self, directory: Path, pattern: str, result: list[Path]) -> None:
        """写入 glob 缓存。"""
        with self._lock:
            self._glob_cache[f"{str(directory)}|{pattern}"] = (time.monotonic(), list(result))

    def get_stats(self) -> dict[str, int]:
        """诊断用：缓存命中统计。"""
        hit = self._stats["hit"]
        miss = self._stats["miss"]
        total = hit + miss
        return {
            "hit": hit,
            "miss": miss,
            "total": total,
            "hit_rate": round(hit / total, 3) if total else 0,
            "stat_entries": len(self._stat_cache),
            "glob_entries": len(self._glob_cache),
            "mtime_entries": len(self._mtime_cache),
        }

    def clear(self) -> int:
        """清空所有缓存（测试用）。返回清除的条目数。"""
        with self._lock:
            n = len(self._stat_cache) + len(self._glob_cache) + len(self._mtime_cache)
            self._stat_cache.clear()
            self._glob_cache.clear()
            self._mtime_cache.clear()
            return n


# ── 单例 ────────────────────────────────────────────────────────

_file_meta_cache_singleton: LocalFileMetaCache | None = None
_file_meta_cache_lock = Lock()


def get_file_meta_cache() -> LocalFileMetaCache:
    """获取文件元数据缓存单例。"""
    global _file_meta_cache_singleton
    with _file_meta_cache_lock:
        if _file_meta_cache_singleton is None:
            _file_meta_cache_singleton = LocalFileMetaCache()
        return _file_meta_cache_singleton
