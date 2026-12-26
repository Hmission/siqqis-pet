# D-FORMAT:v1
"""
Storage Bridge 共享基础设施 — 连接管理、后端检测、工具函数。

所有 Bridge 子模块共用此模块的导出。
"""

import json
import os
import time
import logging
import threading
from pathlib import Path
from datetime import datetime
from typing import Any, Dict, List, Optional

from utils.storage_roots import get_data_root

try:
    import psycopg2
    import psycopg2.extras
    import psycopg2.pool
    import psycopg2.extensions
    _HAS_PSYCOPG2 = True
except ImportError:
    _HAS_PSYCOPG2 = False

logger = logging.getLogger(__name__)

_pool = None

# 自愈引导：当 STORAGE_BACKEND 未设置时（SC 服务默认不传环境变量），
# 在模块级常量冻结前自动加载 .env.development。bootstrap() 幂等安全。
if not os.getenv("STORAGE_BACKEND"):
    try:
        from utils.env_bootstrap import bootstrap as _bootstrap
        _bootstrap()
    except Exception:
        pass

_BACKEND_ENV = os.getenv("STORAGE_BACKEND", "").lower()
if _BACKEND_ENV in ("postgres", "postgresql"):
    _BACKEND = _BACKEND_ENV
elif _BACKEND_ENV == "json":
    _BACKEND = "json"
elif _BACKEND_ENV == "sqlite":
    raise RuntimeError(
        "STORAGE_BACKEND=sqlite 已废弃（2026-02-16）。"
        "请使用 postgres 或 json。如需迁移数据：python scripts/init_postgres.py --migrate-only"
    )
elif _BACKEND_ENV:
    raise RuntimeError(f"未知的 STORAGE_BACKEND: {_BACKEND_ENV!r}。支持: postgres / json")
else:
    _BACKEND = "json"
    logger.warning(
        "⚠ STORAGE_BACKEND 未设置，降级为 JSON 后端！"
        "服务器/脚本读写的是 JSON 文件而非 PostgreSQL 数据库。"
        "如需连接 PG，请先 load_dotenv('.env.development') 或设置环境变量 STORAGE_BACKEND=postgres。"
        "快捷方式：from utils.env_bootstrap import bootstrap; bootstrap()"
    )


def _get_backend() -> str:
    """Lazy backend accessor — 返回模块级 _BACKEND。

    ADR-0145 (2026-05-25): _storage_main.py 中通过此函数取 backend，
    避免直接引用可能因 bootstrap 时序问题而冻结的模块级常量。
    """
    return _BACKEND


def _is_db() -> bool:
    return _BACKEND in ("postgres", "postgresql")


def _is_pg() -> bool:
    return _BACKEND in ("postgres", "postgresql")


def _resolve_pg_dsn() -> str:
    """从环境变量解析 PostgreSQL 连接串（psycopg2 格式）。"""
    url = os.getenv("DATABASE_URL", "").strip()
    if url:
        for prefix in ("postgresql+asyncpg://", "postgresql+psycopg2://"):
            if url.startswith(prefix):
                url = url.replace(prefix, "postgresql://", 1)
        if url:
            return url
    raise RuntimeError(
        "DATABASE_URL 未设置或为空，无法初始化 PostgreSQL 连接。"
        "请先执行 from utils.env_bootstrap import bootstrap; bootstrap() "
        "或显式设置 DATABASE_URL。当前禁止静默回退到 localhost。"
    )


def _redact_pg_dsn(dsn: str) -> str:
    if "://" not in dsn or "@" not in dsn:
        return dsn
    prefix, rest = dsn.split("://", 1)
    creds, host = rest.split("@", 1)
    user = creds.split(":", 1)[0] if ":" in creds else creds
    return f"{prefix}://{user}:***@{host}"


_pool_lock = threading.Lock()


def _ensure_pool():
    """Lazy init 进程级连接池（double-checked locking，线程安全）。"""
    global _pool
    if _pool is not None:
        return _pool
    with _pool_lock:
        if _pool is not None:
            return _pool
        if not _HAS_PSYCOPG2:
            raise RuntimeError(
                "psycopg2 未安装。运行: pip install psycopg2-binary\n"
                "PostgreSQL 是唯一支持的数据库后端。"
            )
        dsn = _resolve_pg_dsn()
        try:
            _minconn = max(1, int(os.getenv("SIQQIS_PG_MINCONN", "2") or "2"))
            _maxconn = max(_minconn + 1, int(os.getenv("SIQQIS_PG_MAXCONN", "25") or "25"))
            _pool = psycopg2.pool.ThreadedConnectionPool(
                minconn=_minconn, maxconn=_maxconn, dsn=dsn
            )
        except psycopg2.OperationalError as e:
            raise RuntimeError(
                f"PostgreSQL 连接池初始化失败: {e}\n"
                f"连接串: {_redact_pg_dsn(dsn)}\n"
                f"请确保 PostgreSQL 正在运行，并检查 DATABASE_URL 环境变量。"
            ) from e
    return _pool


def close_pool():
    """清理连接池。"""
    global _pool
    if _pool is not None:
        try:
            _pool.closeall()
        except Exception:
            pass
        _pool = None


def pool_stats() -> Dict[str, Any]:
    """ADR-0212 B4: 连接池状态快照（零 SQL 开销，仅读池内部计数器）。

    Returns:
        {
            "backend": "postgres" | "json",
            "initialized": bool,
            "minconn": int,
            "maxconn": int,
            "available": int,    # 空闲连接数
            "in_use": int,       # 正在使用
            "total": int,        # 已创建
            "health": "healthy" | "degraded" | "exhausted" | "uninitialized",
        }
    """
    if not _is_db() or _pool is None:
        return {
            "backend": _BACKEND if _BACKEND else "unknown",
            "initialized": False,
            "health": "uninitialized",
        }
    try:
        # ThreadedConnectionPool 内部属性
        # _pool 是一个 list，minconn/maxconn 是构造参数
        minconn = getattr(_pool, "minconn", 0)
        maxconn = getattr(_pool, "maxconn", 0)
        # _pool._pool 是底层 deque/list
        # _pool._used 是 dict 记录被借出的连接
        _internal = getattr(_pool, "_pool", None)
        _used = getattr(_pool, "_used", None)
        available = len(_internal) if _internal is not None else -1
        in_use = len(_used) if _used is not None else -1
        total = available + in_use if available >= 0 and in_use >= 0 else -1

        if available <= 0 and in_use >= maxconn:
            health = "exhausted"
        elif available <= max(1, maxconn // 5):
            health = "degraded"
        else:
            health = "healthy"

        return {
            "backend": _BACKEND,
            "initialized": True,
            "minconn": minconn,
            "maxconn": maxconn,
            "available": available,
            "in_use": in_use,
            "total": total,
            "health": health,
        }
    except Exception as exc:
        logger.warning("[pool_stats] 读取失败: %s", exc)
        return {"backend": _BACKEND, "initialized": True, "health": "error", "error": str(exc)}


def pool_health_check() -> Dict[str, Any]:
    """ADR-0212 B4: 连接池活性检查（取一连接执行 SELECT 1 验证）。

    Returns:
        {"alive": bool, "latency_ms": float, "error": str | None}
    """
    if not _is_db() or _pool is None:
        return {"alive": False, "latency_ms": -1, "error": "pool not initialized"}
    conn = None
    t0 = time.time()
    try:
        conn = _get_conn()
        cur = conn.execute("SELECT 1 AS alive")
        row = cur.fetchone()
        latency = (time.time() - t0) * 1000
        return {"alive": row["alive"] == 1 if row else False, "latency_ms": round(latency, 2), "error": None}
    except Exception as exc:
        latency = (time.time() - t0) * 1000
        return {"alive": False, "latency_ms": round(latency, 2), "error": str(exc)}
    finally:
        if conn:
            conn.close()


class _DbConn:
    """PostgreSQL 数据库连接封装。
    
    - execute() 自动将 ? 占位符转为 PostgreSQL 的 %s（兼容旧代码）
    - 返回值支持 .fetchone() / .fetchall() / .rowcount
    - row 统一支持 row["column"] 字典式访问（RealDictCursor）
    - close() 将连接归还连接池
    """

    def __init__(self, conn, pool):
        self._conn = conn
        self._pool = pool
        # 仅当 autocommit 当前为 True 且连接空闲时才显式切换，避免在已启动的
        # 事务中触发 psycopg2 "set_session cannot be used inside a transaction"。
        # _get_conn() 已在本次取连接后调用 apply_tenant_guc()，其 SET LOCAL 会
        # 隐式开启一个事务；此时若继续写 autocommit=False 会抛错并让调用方把
        # 此连接抛给上层判定为失败。默认从 psycopg2 池里取出的连接
        # autocommit 就是 False，所以绝大多数情况下这里是 no-op。
        try:
            if getattr(self._conn, "autocommit", False):
                if _HAS_PSYCOPG2:
                    status = self._conn.info.transaction_status
                    if status == psycopg2.extensions.TRANSACTION_STATUS_IDLE:
                        self._conn.autocommit = False
                else:
                    self._conn.autocommit = False
        except psycopg2.Error:
            # 忽略切换失败：保留当前 autocommit 即可，execute() 内部按 psycopg2
            # 默认行为处理。
            pass
        # 防止单条 SQL 长时间阻塞（可 SIQQIS_PG_STATEMENT_TIMEOUT_MS=0 关闭）
        _ms = os.getenv("SIQQIS_PG_STATEMENT_TIMEOUT_MS", "30000").strip()
        if _ms.isdigit() and int(_ms) > 0:
            try:
                cur = self._conn.cursor()
                cur.execute("SET statement_timeout = %s", (f"{int(_ms)}ms",))
                cur.close()
            except Exception:
                pass

    def cursor(self, *args, **kwargs):
        """兼容旧代码 ``conn.cursor()``（如 api/invite_endpoints 手写事务块）。"""
        return self._conn.cursor(*args, **kwargs)

    def execute(self, sql: str, params=None):
        """执行 SQL，返回游标。

        W8-3 加固：任何 psycopg2.Error（含 statement_timeout /
        InFailedSqlTransaction）触发后，先 rollback 清掉 aborted transaction
        再抛原异常；防止连接被放回连接池时仍处于脏事务态，污染下一个复用者。
        """
        sql = sql.replace("?", "%s")
        cur = self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        try:
            cur.execute(sql, params)
        except psycopg2.Error:
            try:
                cur.close()
            except Exception:
                pass
            try:
                self._conn.rollback()
            except Exception:
                pass
            raise
        return cur

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        if self._conn and self._pool:
            try:
                self._conn.rollback()
            except Exception:
                pass
            self._pool.putconn(self._conn)
            self._conn = None
            self._pool = None


def _get_conn() -> _DbConn:
    """获取 PostgreSQL 数据库连接。从进程级连接池获取，close() 时归还。

    W8-3 加固：每次 getconn 后，如连接仍处于非 IDLE（含 INERROR/INTRANS）
    状态，先 rollback 再交给调用方；防御上一次持有者异常退出未清理留下
    的脏 transaction。

    2026-04-20 多租户加固：取连接后立刻将 database.session 里 ContextVar 中
    的 tenant_id / rls_mode 注入到 PG GUC，配合 20260420_tenant_rls.sql 的
    RLS 策略生效。失败不抛，保持旧行为向下兼容。
    """
    pool = _ensure_pool()
    try:
        conn = pool.getconn()
    except psycopg2.pool.PoolError as e:
        raise RuntimeError(
            f"连接池已耗尽（maxconn={pool.maxconn}）: {e}\n"
            f"请检查是否有未关闭的连接，或设置 SIQQIS_PG_MAXCONN 增大连接池。当前值可通过环境变量覆盖。"
        ) from e
    try:
        status = conn.info.transaction_status
    except Exception:
        status = None
    if status is not None and status != psycopg2.extensions.TRANSACTION_STATUS_IDLE:
        try:
            conn.rollback()
        except Exception:
            pass
    # 注入租户 GUC（ContextVar → SET LOCAL app.current_tenant / app.rls_mode）
    try:
        from database.session import apply_tenant_guc
        apply_tenant_guc(conn)
    except Exception:
        pass
    return _DbConn(conn, pool)


def _json_parse(val) -> Any:
    """安全解析 JSON 字段（DB 存为 TEXT）。"""
    if val is None:
        return None
    if isinstance(val, (dict, list)):
        return val
    try:
        return json.loads(val)
    except (json.JSONDecodeError, TypeError):
        return val


def _auto_register_pitfall(operation: str, entity_id: str, error_msg: str) -> None:
    """711 自进化：异常时自动注册 pitfall。DB 模式写 DB + JSON fallback；JSON 模式仅写 JSON。"""
    pitfall_id = f"pitfall-db-{operation}-{datetime.now().strftime('%Y%m%d%H%M%S')}"
    pitfall_record = {
        "id": pitfall_id,
        "title": f"DB {operation} 失败: {entity_id}",
        "pitfall_type": "infrastructure",
        "domain": ["database", "storage_bridge"],
        "problem": error_msg,
        "root_cause": f"StorageBridge.{operation} 写入异常",
        "fix": "检查 DB 连接和磁盘空间",
        "prevention": "监控 DB 健康状态",
        "created_at": datetime.now().isoformat(),
    }

    # DB 模式：写入 pitfalls 表
    if _is_db():
        try:
            conn = _get_conn()
            try:
                conn.execute(
                    "INSERT INTO pitfalls (id, title, pitfall_type, domain, specialists, problem, root_cause, fix, prevention, created_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        pitfall_id,
                        pitfall_record["title"],
                        pitfall_record["pitfall_type"],
                        json.dumps(pitfall_record["domain"], ensure_ascii=False),
                        json.dumps([], ensure_ascii=False),
                        pitfall_record["problem"],
                        pitfall_record["root_cause"],
                        pitfall_record["fix"],
                        pitfall_record["prevention"],
                        pitfall_record["created_at"],
                    ),
                )
                conn.commit()
                logger.info("Auto-registered pitfall (DB): %s", pitfall_id)
            finally:
                conn.close()
        except Exception as e:
            logger.warning("Pitfall DB insert failed, fallback to JSON: %s", e)
            # 失败时继续写 JSON

    # JSON fallback：始终写入，确保 JSON 模式下 D4 有数据可读
    try:
        pitfall_path = get_data_root() / "agent_memory" / "pitfalls.json"
        pitfalls = []
        if pitfall_path.exists():
            with open(pitfall_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                pitfalls = data if isinstance(data, list) else data.get("pitfalls", [])
        pitfalls.append(pitfall_record)
        pitfall_path.parent.mkdir(parents=True, exist_ok=True)
        with open(pitfall_path, "w", encoding="utf-8") as f:
            json.dump(pitfalls, f, ensure_ascii=False, indent=2)
        if not _is_db():
            logger.info("Auto-registered pitfall (JSON): %s", pitfall_id)
    except Exception as e:
        logger.error("Failed to register pitfall: %s", e)
