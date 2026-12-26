"""9D 记忆独立存储层 — PG-bridge 模式 (ADR-0240).

遵循 ADR-0193：PG-first + JSON-fallback，禁止直接使用 sqlite3。
对标 Qoder UpdateMemory/SearchMemory 的数据模型。

架构：
  PG 模式  → database.bridges.common._get_conn() 连接池
  JSON 模式 → data/agent_memory/nine_d_memories.json 降级

SSOT: docs/platform/NINE_D_MEMORY_INDEPENDENT_STORE_SSOT.md
"""

from __future__ import annotations

import json
import logging
import os
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

# NS-collision 保护：确保项目根在 sys.path 中
_PROJ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _PROJ not in sys.path:
    sys.path.insert(0, _PROJ)

# C11 修复（2026-09-19）：get_data_root 前先 bootstrap，防 env 未注入时静默回退本地路径
from utils.env_bootstrap import bootstrap as _env_bootstrap  # noqa: E402

_env_bootstrap(verbose=False)

logger = logging.getLogger("siqqis_core.nine_d_memory_store")

# ── PG-bridge 基础设施导入 ──
# 遵循 ADR-0193：lazy import + _resolve_backend 模式
try:
    from database.bridges.common import _is_db, _get_conn, _json_parse
except ImportError:
    # 测试环境或未初始化时的降级
    _is_db = lambda: False  # noqa: E731
    _get_conn = None
    _json_parse = lambda v: v  # noqa: E731

try:
    from utils.storage_roots import get_data_root as _gdr
    DATA_DIR = _gdr()
except Exception:
    DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"

from utils.file_mutex import file_mutex

JSON_STORE_PATH = DATA_DIR / "agent_memory" / "nine_d_memories.json"


class AuthoritativeStateError(RuntimeError):
    """权威记忆状态不可读或结构损坏；禁止降级为空视图。"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _compact_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


_UPSERT_FIELDS = (
    "title", "content", "category", "dimension", "keywords",
    "usage_scenario", "scope", "precedence", "stale_after_sec",
    "supersedes", "metadata",
)


def _build_record(
    title: str,
    content: str,
    *,
    category: str = "",
    dimension: str = "",
    keywords: str = "",
    usage_scenario: str = "",
    scope: str = "workspace",
    stable_id: str = "",
    precedence: int = 0,
    stale_after_sec: Optional[int] = None,
    supersedes: Optional[list[str]] = None,
    metadata: Optional[dict] = None,
    qoder_memory_id: str = "",
) -> dict:
    now = _now_iso()
    return {
        "id": str(uuid.uuid4()),
        "title": title[:100],
        "content": content,
        "category": category,
        "dimension": dimension,
        "keywords": keywords,
        "usage_scenario": usage_scenario,
        "scope": scope,
        "stable_id": stable_id,
        "precedence": precedence,
        "stale_after_sec": stale_after_sec,
        "supersedes": supersedes or [],
        "metadata": metadata or {},
        "deleted_at": None,
        "created_at": now,
        "updated_at": now,
        "qoder_memory_id": qoder_memory_id,
        "sync_status": "",
    }


# ── JSON 降级存储 ──

_JSON_MISSING = object()


def _read_json_store() -> Any:
    """读取并校验权威 JSON；仅 FileNotFoundError 返回缺失哨兵。"""
    try:
        data = json.loads(JSON_STORE_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _JSON_MISSING
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise AuthoritativeStateError(
            f"9D authoritative JSON store is unreadable or corrupt: {JSON_STORE_PATH}: {exc}"
        ) from exc

    if isinstance(data, dict) and "memories" in data:
        data = data["memories"]
    if not isinstance(data, list) or any(not isinstance(item, dict) for item in data):
        raise AuthoritativeStateError(
            f"9D authoritative JSON store has an invalid structure: {JSON_STORE_PATH}"
        )
    return data


def _json_load() -> list[dict]:
    """加载权威 JSON；缺失表示尚未初始化，损坏必须显式失败。"""
    data = _read_json_store()
    return [] if data is _JSON_MISSING else data


def _json_save(memories: list[dict]) -> None:
    """原子保存全部记忆，避免读者看到半写 JSON。"""
    JSON_STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{JSON_STORE_PATH.name}.", suffix=".tmp", dir=str(JSON_STORE_PATH.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(memories, fh, ensure_ascii=False, indent=2)
        os.replace(tmp_name, JSON_STORE_PATH)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _json_filter(mem: dict, category: str, dimension: str, keywords: str,
                 query: str, scope: str, include_stale: bool) -> bool:
    """JSON 模式的过滤逻辑。"""
    if mem.get("deleted_at"):
        return False
    if not include_stale and mem.get("stale_after_sec"):
        # 粗略过期判定
        created = mem.get("created_at", "")
        try:
            ct = datetime.fromisoformat(created.replace("Z", "+00:00"))
            age = (datetime.now(timezone.utc) - ct).total_seconds()
            if age > mem["stale_after_sec"]:
                return False
        except Exception:
            pass
    if category and mem.get("category") != category:
        return False
    if dimension and mem.get("dimension") != dimension:
        return False
    if scope and mem.get("scope") != scope:
        return False
    if keywords:
        kw_list = [k.strip() for k in keywords.split(",") if k.strip()]
        mem_kw = mem.get("keywords", "").lower()
        if not any(k.lower() in mem_kw for k in kw_list):
            return False
    if query:
        ql = query.lower()
        text = (mem.get("title", "") + mem.get("content", "") + mem.get("keywords", "")).lower()
        from scripts.agent._cjk_tokens import cjk_query_terms

        cjk_terms, ascii_words = cjk_query_terms(query)
        if cjk_terms:
            if not all(term in text for term in cjk_terms + ascii_words):
                return False
        else:
            words = ascii_words or [w for w in query.split() if len(w) >= 1]
            if words:
                if not all(w in text for w in words):
                    return False
            elif ql not in text:
                return False
    return True


def _superseded_ids(memories: list[dict]) -> set:
    """收集被任何记忆 supersedes 指向的 stable_id —— 这些条目已被废止，不再召回。"""
    dead: set = set()
    for m in memories:
        if m.get("deleted_at"):
            continue
        sup = m.get("supersedes") or []
        if isinstance(sup, str):
            sup = _json_parse(sup) or []
        for sid in sup:
            if sid:
                dead.add(str(sid))
    return dead


# ── 公共行转换 ──

def _row_to_mem(row: dict) -> dict:
    """将 DB 行或 JSON dict 转换为标准记忆 dict。"""
    d = dict(row)
    for field in ("supersedes", "metadata"):
        val = d.get(field)
        if isinstance(val, str):
            d[field] = _json_parse(val) or ([] if field == "supersedes" else {})
    return d


# ── CRUD 操作 ──


def create(
    title: str,
    content: str,
    *,
    category: str = "",
    dimension: str = "",
    keywords: str = "",
    usage_scenario: str = "",
    scope: str = "workspace",
    stable_id: str = "",
    precedence: int = 0,
    stale_after_sec: Optional[int] = None,
    supersedes: Optional[list[str]] = None,
    metadata: Optional[dict] = None,
    qoder_memory_id: str = "",
) -> dict:
    """创建一条 9D 记忆。"""
    record = _build_record(
        title,
        content,
        category=category,
        dimension=dimension,
        keywords=keywords,
        usage_scenario=usage_scenario,
        scope=scope,
        stable_id=stable_id,
        precedence=precedence,
        stale_after_sec=stale_after_sec,
        supersedes=supersedes,
        metadata=metadata,
        qoder_memory_id=qoder_memory_id,
    )
    mem_id = record["id"]

    if _is_db() and _get_conn:
        conn = _get_conn()
        try:
            conn.execute(
                """INSERT INTO nine_d_memories
                   (id, title, content, category, dimension, keywords,
                    usage_scenario, scope, stable_id, precedence, stale_after_sec,
                    supersedes, metadata, deleted_at, created_at, updated_at,
                    qoder_memory_id, sync_status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?)""",
                (
                    record["id"], record["title"], record["content"],
                    record["category"], record["dimension"], record["keywords"],
                    record["usage_scenario"], record["scope"], record["stable_id"],
                    record["precedence"], record["stale_after_sec"],
                    _compact_json(record["supersedes"]), _compact_json(record["metadata"]),
                    record["created_at"], record["updated_at"],
                    record["qoder_memory_id"], record["sync_status"],
                ),
            )
            conn.commit()
        except Exception as e:
            logger.error("9D 记忆 PG 创建失败: %s", e)
            conn.rollback()
            raise
        finally:
            conn.close()
    else:
        with file_mutex(Path(f"{JSON_STORE_PATH}.lock")):
            memories = _json_load()
            if stable_id and any(
                m.get("stable_id") == stable_id and not m.get("deleted_at")
                for m in memories
            ):
                raise ValueError(f"活动 stable_id 已存在: {stable_id}")
            memories.append(record)
            _json_save(memories)

    logger.debug("9D 记忆创建: %s (%s)", mem_id[:8], title[:50])
    return record


def get_by_stable_id(stable_id: str, *, include_deleted: bool = False) -> Optional[dict]:
    """按稳定 ID 获取活条目；include_deleted 时取最近一条历史条目。"""
    if not stable_id:
        return None
    if _is_db() and _get_conn:
        conn = _get_conn()
        try:
            where = "stable_id = ?" if include_deleted else "stable_id = ? AND deleted_at IS NULL"
            row = conn.execute(
                f"SELECT * FROM nine_d_memories WHERE {where} ORDER BY updated_at DESC LIMIT 1",
                (stable_id,),
            ).fetchone()
            return _row_to_mem(row) if row else None
        finally:
            conn.close()
    matches = [
        mem for mem in _json_load()
        if mem.get("stable_id") == stable_id and (include_deleted or not mem.get("deleted_at"))
    ]
    matches.sort(key=lambda mem: mem.get("updated_at", ""), reverse=True)
    return _row_to_mem(matches[0]) if matches else None


def upsert_by_stable_id(
    stable_id: str,
    title: str,
    content: str,
    *,
    category: str = "",
    dimension: str = "",
    keywords: str = "",
    usage_scenario: str = "",
    scope: str = "workspace",
    precedence: int = 0,
    stale_after_sec: Optional[int] = None,
    supersedes: Optional[list[str]] = None,
    metadata: Optional[dict] = None,
    qoder_memory_id: str = "",
) -> dict:
    """按稳定 ID 原子新增或更新；同内容不重写，软删条目可恢复。"""
    if not stable_id:
        raise ValueError("stable_id is required for upsert")
    incoming = _build_record(
        title,
        content,
        category=category,
        dimension=dimension,
        keywords=keywords,
        usage_scenario=usage_scenario,
        scope=scope,
        stable_id=stable_id,
        precedence=precedence,
        stale_after_sec=stale_after_sec,
        supersedes=supersedes,
        metadata=metadata,
        qoder_memory_id=qoder_memory_id,
    )

    if _is_db() and _get_conn:
        existing = get_by_stable_id(stable_id)
        if existing and all(existing.get(k) == incoming[k] for k in _UPSERT_FIELDS):
            return existing
        conn = _get_conn()
        try:
            row = conn.execute(
                """INSERT INTO nine_d_memories
                   (id, title, content, category, dimension, keywords,
                    usage_scenario, scope, stable_id, precedence, stale_after_sec,
                    supersedes, metadata, deleted_at, created_at, updated_at,
                    qoder_memory_id, sync_status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?)
                   ON CONFLICT (stable_id) WHERE deleted_at IS NULL AND stable_id <> ''
                   DO UPDATE SET
                    title = EXCLUDED.title, content = EXCLUDED.content,
                    category = EXCLUDED.category, dimension = EXCLUDED.dimension,
                    keywords = EXCLUDED.keywords, usage_scenario = EXCLUDED.usage_scenario,
                    scope = EXCLUDED.scope, precedence = EXCLUDED.precedence,
                    stale_after_sec = EXCLUDED.stale_after_sec,
                    supersedes = EXCLUDED.supersedes, metadata = EXCLUDED.metadata,
                    updated_at = EXCLUDED.updated_at
                   RETURNING *""",
                (
                    incoming["id"], incoming["title"], incoming["content"],
                    incoming["category"], incoming["dimension"], incoming["keywords"],
                    incoming["usage_scenario"], incoming["scope"], incoming["stable_id"],
                    incoming["precedence"], incoming["stale_after_sec"],
                    _compact_json(incoming["supersedes"]), _compact_json(incoming["metadata"]),
                    incoming["created_at"], incoming["updated_at"],
                    incoming["qoder_memory_id"], incoming["sync_status"],
                ),
            ).fetchone()
            conn.commit()
            return _row_to_mem(row) if row else get_by_stable_id(stable_id)
        except Exception as e:
            logger.error("9D 记忆 PG upsert 失败: %s", e)
            conn.rollback()
            raise
        finally:
            conn.close()

    with file_mutex(Path(f"{JSON_STORE_PATH}.lock")):
        memories = _json_load()
        candidates = [mem for mem in memories if mem.get("stable_id") == stable_id]
        active = [mem for mem in candidates if not mem.get("deleted_at")]
        target = active[0] if active else (candidates[-1] if candidates else None)
        if target and all(target.get(k) == incoming[k] for k in _UPSERT_FIELDS) and not target.get("deleted_at"):
            return _row_to_mem(target)
        if target is None:
            memories.append(incoming)
            target = incoming
        else:
            for key in _UPSERT_FIELDS:
                target[key] = incoming[key]
            target["deleted_at"] = None
            target["updated_at"] = incoming["updated_at"]
        _json_save(memories)
        return _row_to_mem(target)


def get_by_id(mem_id: str) -> Optional[dict]:
    """按 ID 获取记忆。"""
    if _is_db() and _get_conn:
        conn = _get_conn()
        try:
            row = conn.execute(
                "SELECT * FROM nine_d_memories WHERE id = ? AND deleted_at IS NULL",
                (mem_id,),
            ).fetchone()
            return _row_to_mem(row) if row else None
        finally:
            conn.close()
    else:
        for mem in _json_load():
            if mem.get("id") == mem_id and not mem.get("deleted_at"):
                return _row_to_mem(mem)
        return None


def update(
    mem_id: str,
    *,
    title: Optional[str] = None,
    content: Optional[str] = None,
    category: Optional[str] = None,
    dimension: Optional[str] = None,
    keywords: Optional[str] = None,
    usage_scenario: Optional[str] = None,
    scope: Optional[str] = None,
    precedence: Optional[int] = None,
    stale_after_sec: Optional[int] = None,
    supersedes: Optional[list[str]] = None,
    metadata: Optional[dict] = None,
    qoder_memory_id: Optional[str] = None,
    sync_status: Optional[str] = None,
) -> Optional[dict]:
    """更新记忆。只更新提供的非 None 字段。"""
    existing = get_by_id(mem_id)
    if not existing:
        return None

    fields: dict = {}
    if title is not None:
        fields["title"] = title[:100]
    if content is not None:
        fields["content"] = content
    if category is not None:
        fields["category"] = category
    if dimension is not None:
        fields["dimension"] = dimension
    if keywords is not None:
        fields["keywords"] = keywords
    if usage_scenario is not None:
        fields["usage_scenario"] = usage_scenario
    if scope is not None:
        fields["scope"] = scope
    if precedence is not None:
        fields["precedence"] = precedence
    if stale_after_sec is not None:
        fields["stale_after_sec"] = stale_after_sec
    if supersedes is not None:
        fields["supersedes"] = _compact_json(supersedes)
    if metadata is not None:
        fields["metadata"] = _compact_json(metadata)
    if qoder_memory_id is not None:
        fields["qoder_memory_id"] = qoder_memory_id
    if sync_status is not None:
        fields["sync_status"] = sync_status

    if not fields:
        return existing

    fields["updated_at"] = _now_iso()

    if _is_db() and _get_conn:
        conn = _get_conn()
        try:
            set_clause = ", ".join(f"{k} = ?" for k in fields)
            fields["_id"] = mem_id
            conn.execute(
                f"UPDATE nine_d_memories SET {set_clause} WHERE id = ?",
                list(fields.values()),
            )
            conn.commit()
        except Exception as e:
            logger.error("9D 记忆 PG 更新失败: %s", e)
            conn.rollback()
            return existing
        finally:
            conn.close()
    else:
        with file_mutex(Path(f"{JSON_STORE_PATH}.lock")):
            memories = _json_load()
            for mem in memories:
                if mem.get("id") == mem_id and not mem.get("deleted_at"):
                    for k, v in fields.items():
                        if k == "_id":
                            continue
                        if k in ("supersedes", "metadata") and isinstance(v, str):
                            mem[k] = _json_parse(v) or []
                        else:
                            mem[k] = v
                    break
            _json_save(memories)

    return get_by_id(mem_id)


def delete(mem_id: str, soft: bool = True) -> bool:
    """删除记忆。soft=True 时软删除。"""
    now = _now_iso()
    if _is_db() and _get_conn:
        conn = _get_conn()
        try:
            if soft:
                conn.execute(
                    "UPDATE nine_d_memories SET deleted_at = ?, updated_at = ? WHERE id = ?",
                    (now, now, mem_id),
                )
            else:
                conn.execute("DELETE FROM nine_d_memories WHERE id = ?", (mem_id,))
            conn.commit()
        except Exception as e:
            logger.error("9D 记忆 PG 删除失败: %s", e)
            conn.rollback()
            return False
        finally:
            conn.close()
    else:
        with file_mutex(Path(f"{JSON_STORE_PATH}.lock")):
            memories = _json_load()
            for mem in memories:
                if mem.get("id") == mem_id:
                    if soft:
                        mem["deleted_at"] = now
                        mem["updated_at"] = now
                    else:
                        memories.remove(mem)
                    break
            _json_save(memories)

    return True


# ── 检索操作 ──


def mark_synced_by_stable_id(stable_id: str, status: str = "synced") -> bool:
    """W7 代谢：按 stable_id 回写 sync_status，消除 pending 积压无代谢。"""
    if not stable_id:
        return False
    if _is_db() and _get_conn:
        conn = _get_conn()
        try:
            cur = conn.execute(
                "UPDATE nine_d_memories SET sync_status = ?, updated_at = ? "
                "WHERE stable_id = ? AND deleted_at IS NULL",
                (status, _now_iso(), stable_id),
            )
            changed = cur.rowcount
            conn.commit()
            return changed > 0
        except Exception as e:
            logger.error("9D mark_synced PG 失败: %s", e)
            conn.rollback()
            return False
        finally:
            conn.close()
    with file_mutex(Path(f"{JSON_STORE_PATH}.lock")):
        memories = _json_load()
        hit = False
        for mem in memories:
            if mem.get("stable_id") == stable_id and not mem.get("deleted_at"):
                mem["sync_status"] = status
                mem["updated_at"] = _now_iso()
                hit = True
        if hit:
            _json_save(memories)
        return hit


def search(
    query: str = "",
    *,
    category: str = "",
    dimension: str = "",
    keywords: str = "",
    scope: str = "",
    limit: int = 10,
    include_stale: bool = False,
    order_by: str = "precedence",
) -> list[dict]:
    """关键词检索 9D 记忆。

    PG 模式：与 JSON 同判据的 ILIKE 全词过滤
    JSON 模式：内存过滤
    """
    if _is_db() and _get_conn:
        return _search_pg(
            query=query, category=category, dimension=dimension,
            keywords=keywords, scope=scope, limit=limit,
            include_stale=include_stale, order_by=order_by,
        )
    else:
        return _search_json(
            query=query, category=category, dimension=dimension,
            keywords=keywords, scope=scope, limit=limit,
            include_stale=include_stale, order_by=order_by,
        )


def _search_pg(
    query: str, category: str, dimension: str, keywords: str,
    scope: str, limit: int, include_stale: bool, order_by: str,
) -> list[dict]:
    """PG 模式检索。"""
    conn = _get_conn()
    try:
        conditions = [
            "m.deleted_at IS NULL",
            "NOT EXISTS (SELECT 1 FROM nine_d_memories AS s "
            "WHERE s.deleted_at IS NULL AND jsonb_exists(s.supersedes::jsonb, m.stable_id))",
        ]
        params: list = []

        if not include_stale:
            conditions.append(
                "(stale_after_sec IS NULL OR "
                "(EXTRACT(EPOCH FROM NOW() - created_at::timestamptz)) < stale_after_sec)"
            )
        if category:
            conditions.append("category = ?")
            params.append(category)
        if dimension:
            conditions.append("dimension = ?")
            params.append(dimension)
        if scope:
            conditions.append("scope = ?")
            params.append(scope)
        if keywords:
            kw_list = [k.strip() for k in keywords.split(",") if k.strip()]
            kw_conds = []
            for kw in kw_list:
                kw_conds.append("keywords ILIKE ?")
                params.append(f"%{kw}%")
            if kw_conds:
                conditions.append("(" + " OR ".join(kw_conds) + ")")

        if query and query.strip():
            from scripts.agent._cjk_tokens import cjk_query_terms

            cjk_terms, ascii_words = cjk_query_terms(query.strip())
            if cjk_terms:
                for term in cjk_terms + ascii_words:
                    wlike = f"%{term}%"
                    conditions.append("(m.title ILIKE ? OR m.content ILIKE ? OR m.keywords ILIKE ?)")
                    params.extend([wlike, wlike, wlike])
            else:
                words = ascii_words or [w for w in query.strip().split() if w]
                if words:
                    for word in words:
                        wlike = f"%{word}%"
                        conditions.append("(m.title ILIKE ? OR m.content ILIKE ? OR m.keywords ILIKE ?)")
                        params.extend([wlike, wlike, wlike])
                else:
                    conditions.append("(m.title ILIKE ? OR m.content ILIKE ? OR m.keywords ILIKE ?)")
                    like = f"%{query.strip()}%"
                    params.extend([like, like, like])

        order_map = {
            "precedence": "precedence DESC, created_at DESC",
            "created_at": "created_at DESC",
            "updated_at": "updated_at DESC",
        }
        order = order_map.get(order_by, order_map["precedence"])
        where = " AND ".join(conditions)
        rows = conn.execute(
            f"SELECT * FROM nine_d_memories AS m WHERE {where} ORDER BY {order} LIMIT ?",
            params + [limit],
        ).fetchall()
        return [_row_to_mem(r) for r in rows]
    finally:
        conn.close()


def _search_json(
    query: str, category: str, dimension: str, keywords: str,
    scope: str, limit: int, include_stale: bool, order_by: str,
) -> list[dict]:
    """JSON 模式检索。"""
    memories = _json_load()
    dead = _superseded_ids(memories)
    filtered = [
        m for m in memories
        if str(m.get("stable_id", "")) not in dead
        and _json_filter(m, category, dimension, keywords, query, scope, include_stale)
    ]
    # 排序：单次 sort 保证多键正确组合
    if order_by == "precedence":
        filtered.sort(key=lambda m: (m.get("precedence", 0), m.get("created_at", "")), reverse=True)
    elif order_by == "created_at":
        filtered.sort(key=lambda m: m.get("created_at", ""), reverse=True)
    elif order_by == "updated_at":
        filtered.sort(key=lambda m: m.get("updated_at", ""), reverse=True)
    return [_row_to_mem(m) for m in filtered[:limit]]


def list_all(
    category: str = "",
    dimension: str = "",
    include_deleted: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """列出记忆（分页）。"""
    if _is_db() and _get_conn:
        conn = _get_conn()
        try:
            conditions = []
            params: list = []
            if not include_deleted:
                conditions.append("deleted_at IS NULL")
            if category:
                conditions.append("category = ?")
                params.append(category)
            if dimension:
                conditions.append("dimension = ?")
                params.append(dimension)
            where = " AND ".join(conditions) if conditions else "1=1"
            rows = conn.execute(
                f"SELECT * FROM nine_d_memories WHERE {where} "
                f"ORDER BY created_at DESC LIMIT ? OFFSET ?",
                params + [limit, offset],
            ).fetchall()
            return [_row_to_mem(r) for r in rows]
        finally:
            conn.close()
    else:
        memories = _json_load()
        if not include_deleted:
            memories = [m for m in memories if not m.get("deleted_at")]
        if category:
            memories = [m for m in memories if m.get("category") == category]
        if dimension:
            memories = [m for m in memories if m.get("dimension") == dimension]
        memories.sort(key=lambda m: m.get("created_at", ""), reverse=True)
        return [_row_to_mem(m) for m in memories[offset:offset + limit]]


def count(category: str = "", dimension: str = "") -> int:
    """统计记忆数量。"""
    if _is_db() and _get_conn:
        conn = _get_conn()
        try:
            conditions = ["deleted_at IS NULL"]
            params: list = []
            if category:
                conditions.append("category = ?")
                params.append(category)
            if dimension:
                conditions.append("dimension = ?")
                params.append(dimension)
            where = " AND ".join(conditions)
            row = conn.execute(
                f"SELECT COUNT(*) as cnt FROM nine_d_memories WHERE {where}", params
            ).fetchone()
            return row["cnt"] if row else 0
        finally:
            conn.close()
    else:
        memories = [m for m in _json_load() if not m.get("deleted_at")]
        if category:
            memories = [m for m in memories if m.get("category") == category]
        if dimension:
            memories = [m for m in memories if m.get("dimension") == dimension]
        return len(memories)


def get_stats() -> dict:
    """获取存储统计。"""
    if _is_db() and _get_conn:
        conn = _get_conn()
        try:
            total = conn.execute(
                "SELECT COUNT(*) as cnt FROM nine_d_memories WHERE deleted_at IS NULL"
            ).fetchone()["cnt"]

            by_dim = {}
            for row in conn.execute(
                "SELECT dimension, COUNT(*) as cnt FROM nine_d_memories "
                "WHERE deleted_at IS NULL AND dimension != '' GROUP BY dimension"
            ).fetchall():
                by_dim[row["dimension"]] = row["cnt"]

            by_cat = {}
            for row in conn.execute(
                "SELECT category, COUNT(*) as cnt FROM nine_d_memories "
                "WHERE deleted_at IS NULL AND category != '' GROUP BY category"
            ).fetchall():
                by_cat[row["category"]] = row["cnt"]

            pending = conn.execute(
                "SELECT COUNT(*) as cnt FROM nine_d_memories WHERE sync_status = 'pending'"
            ).fetchone()["cnt"]

            return {
                "total": total,
                "by_dimension": by_dim,
                "by_category": by_cat,
                "pending_sync": pending,
                "backend": "postgres",
            }
        finally:
            conn.close()
    else:
        memories = [m for m in _json_load() if not m.get("deleted_at")]
        by_dim: dict[str, int] = {}
        by_cat: dict[str, int] = {}
        for m in memories:
            dim = m.get("dimension", "")
            cat = m.get("category", "")
            if dim:
                by_dim[dim] = by_dim.get(dim, 0) + 1
            if cat:
                by_cat[cat] = by_cat.get(cat, 0) + 1
        return {
            "total": len(memories),
            "by_dimension": by_dim,
            "by_category": by_cat,
            "pending_sync": sum(1 for m in memories if m.get("sync_status") == "pending"),
            "backend": "json",
            "store_path": str(JSON_STORE_PATH),
        }


def _ensure_active_stable_id_unique(conn) -> None:
    row = conn.execute(
        """SELECT i.indisunique, pg_get_expr(i.indpred, i.indrelid)
           FROM pg_index AS i
           JOIN pg_class AS c ON c.oid = i.indexrelid
           JOIN pg_class AS t ON t.oid = i.indrelid
           JOIN pg_namespace AS n ON n.oid = t.relnamespace
           WHERE n.nspname = current_schema()
             AND t.relname = 'nine_d_memories'
             AND c.relname = 'idx_ndm_stable_id'"""
    ).fetchone()
    predicate = str(row["pg_get_expr"] or "").lower() if row else ""
    if row and bool(row["indisunique"]) and "deleted_at is null" in predicate and "stable_id" in predicate:
        return
    duplicate = conn.execute(
        """SELECT stable_id FROM nine_d_memories
           WHERE deleted_at IS NULL AND stable_id <> ''
           GROUP BY stable_id HAVING count(*) > 1 LIMIT 1"""
    ).fetchone()
    if duplicate:
        raise RuntimeError(f"活动 stable_id 存在重复，拒绝替换唯一索引: {duplicate['stable_id']}")
    conn.execute("DROP INDEX IF EXISTS idx_ndm_stable_id")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_ndm_stable_id "
        "ON nine_d_memories(stable_id) WHERE deleted_at IS NULL AND stable_id <> ''"
    )


def initialize_store() -> bool:
    """初始化存储（PG 模式执行 migration，JSON 模式确保文件存在）。"""
    if _is_db() and _get_conn:
        conn = _get_conn()
        try:
            # 幂等执行 migration SQL（核心表结构）
            conn.execute("""
                CREATE TABLE IF NOT EXISTS nine_d_memories (
                    id              TEXT PRIMARY KEY,
                    title           TEXT NOT NULL,
                    content         TEXT NOT NULL,
                    category        TEXT NOT NULL DEFAULT '',
                    dimension       TEXT NOT NULL DEFAULT '',
                    keywords        TEXT NOT NULL DEFAULT '',
                    usage_scenario  TEXT NOT NULL DEFAULT '',
                    scope           TEXT NOT NULL DEFAULT 'workspace',
                    stable_id       TEXT NOT NULL DEFAULT '',
                    precedence      INTEGER NOT NULL DEFAULT 0,
                    stale_after_sec INTEGER,
                    supersedes      TEXT NOT NULL DEFAULT '[]',
                    metadata        TEXT NOT NULL DEFAULT '{}',
                    deleted_at      TEXT,
                    created_at      TEXT NOT NULL,
                    updated_at      TEXT NOT NULL,
                    qoder_memory_id TEXT NOT NULL DEFAULT '',
                    sync_status     TEXT NOT NULL DEFAULT ''
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_ndm_category ON nine_d_memories(category) WHERE deleted_at IS NULL")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_ndm_dimension ON nine_d_memories(dimension) WHERE deleted_at IS NULL")
            _ensure_active_stable_id_unique(conn)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_ndm_created ON nine_d_memories(created_at DESC)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_ndm_sync ON nine_d_memories(sync_status) WHERE sync_status = 'pending'")
            conn.commit()
            logger.info("9D 记忆 PG 存储初始化完成")
            return True
        except Exception as e:
            logger.error("9D 记忆 PG 初始化失败: %s", e)
            conn.rollback()
            return False
        finally:
            conn.close()
    else:
        JSON_STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
        if _read_json_store() is _JSON_MISSING:
            _json_save([])
        logger.info("9D 记忆 JSON 存储初始化完成: %s", JSON_STORE_PATH)
        return True
