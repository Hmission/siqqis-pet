"""硅炁产品本地记忆桥（跨项目记忆）：SQLite 单库 engine/data/agent_memory/memories.db。

- scope=user    用户长期记忆（偏好/经验；可从宿主记忆目录只读导入，如 ~/.qoder-cn/memory/*.md）
- scope=project 项目记忆（按 project_id 归属，如连仓登记的肢体仓 id；可导入显式目录的 markdown）
边界：只读写本机 memories.db；不访问网络；不写宿主 MEMORY.md（只读导入）；不触碰 siqqis_core.db（哨兵镜像库）。
env：SIQQIS_MEMORY_DB 覆盖库路径；SIQQIS_HOST_MEMORY_DIRS（os.pathsep 分隔）覆盖宿主记忆候选目录。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

ENGINE = Path(__file__).resolve().parents[2]
DEFAULT_DB = ENGINE / "data" / "agent_memory" / "memories.db"
SCHEMA = "siqqis.memory.v1"
SCOPES = ("user", "project")
DEFAULT_KINDS = ("preference", "decision", "pattern", "fact", "note")
MAX_INGEST_FILE_BYTES = 512 * 1024
MAX_INGEST_FILES = 800
MAX_CONTENT_CHARS = 20000
MAX_QUERY_LIMIT = 200


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def db_path(path: Path | str | None = None) -> Path:
    if path is not None and str(path).strip():
        return Path(str(path))
    raw = os.environ.get("SIQQIS_MEMORY_DB", "").strip()
    return Path(raw) if raw else DEFAULT_DB


def _connect(path: Path | str | None = None) -> sqlite3.Connection:
    p = db_path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
    except sqlite3.DatabaseError:
        pass
    _ensure_schema(conn)
    return conn


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS core_memories (
            id TEXT PRIMARY KEY,
            stable_id TEXT NOT NULL UNIQUE,
            scope TEXT NOT NULL,
            project_id TEXT NOT NULL DEFAULT '',
            kind TEXT NOT NULL DEFAULT 'note',
            title TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            content TEXT NOT NULL,
            tags TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT 'manual',
            source_file TEXT NOT NULL DEFAULT '',
            content_hash TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            deleted_at TEXT,
            metadata TEXT NOT NULL DEFAULT '{}'
        );
        CREATE INDEX IF NOT EXISTS idx_core_memories_scope ON core_memories(scope, deleted_at);
        CREATE INDEX IF NOT EXISTS idx_core_memories_project ON core_memories(project_id, deleted_at);
        CREATE INDEX IF NOT EXISTS idx_core_memories_updated ON core_memories(updated_at);
        """
    )
    conn.commit()


def init_db(path: Path | str | None = None) -> str:
    conn = _connect(path)
    try:
        return str(db_path(path))
    finally:
        conn.close()


def _norm_scope(scope: Any) -> str:
    s = str(scope or "").strip().lower() or "user"
    if s not in SCOPES:
        raise ValueError(f"invalid_scope:{s}")
    return s


def _norm_tags(tags: Any) -> str:
    if tags is None:
        return ""
    if isinstance(tags, str):
        items = re.split(r"[,，;；\s]+", tags)
    elif isinstance(tags, (list, tuple, set)):
        items = [str(t) for t in tags]
    else:
        items = [str(tags)]
    out, seen = [], set()
    for t in items:
        s = str(t).strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return ",".join(out)


def _tags_list(tags_s: str) -> List[str]:
    return [t for t in str(tags_s or "").split(",") if t]


def _hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8", errors="replace")).hexdigest()


def _row_dict(row: sqlite3.Row) -> Dict[str, Any]:
    try:
        meta = json.loads(row["metadata"] or "{}")
        if not isinstance(meta, dict):
            meta = {}
    except ValueError:
        meta = {}
    return {
        "id": row["id"],
        "stable_id": row["stable_id"],
        "scope": row["scope"],
        "project_id": row["project_id"],
        "kind": row["kind"],
        "title": row["title"],
        "description": row["description"],
        "content": row["content"],
        "tags": _tags_list(row["tags"]),
        "source": row["source"],
        "source_file": row["source_file"],
        "content_hash": row["content_hash"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "deleted_at": row["deleted_at"],
        "metadata": meta,
    }


def upsert_memory(
    *,
    scope: str,
    content: str,
    title: str = "",
    project_id: str = "",
    kind: str = "note",
    description: str = "",
    tags: Any = None,
    source: str = "manual",
    source_file: str = "",
    stable_id: str = "",
    metadata: Optional[Dict[str, Any]] = None,
    db: Path | str | None = None,
) -> Dict[str, Any]:
    sc = _norm_scope(scope)
    body = str(content or "").strip()
    if not body:
        raise ValueError("content_required")
    if len(body) > MAX_CONTENT_CHARS:
        body = body[:MAX_CONTENT_CHARS]
    pid = str(project_id or "").strip() if sc == "project" else ""
    if sc == "project" and not pid:
        raise ValueError("project_id_required")
    ttl = str(title or "").strip()[:200] or (body.splitlines()[0][:80] if body else "未命名记忆")
    desc = str(description or "").strip()[:600]
    knd = str(kind or "note").strip()[:40] or "note"
    chash = _hash(body)
    sid = str(stable_id or "").strip() or f"manual:{uuid.uuid4().hex[:16]}"
    tags_s = _norm_tags(tags)
    meta_s = json.dumps(metadata or {}, ensure_ascii=False, sort_keys=True, default=str)
    now = _now_iso()
    conn = _connect(db)
    try:
        row = conn.execute("SELECT * FROM core_memories WHERE stable_id = ?", (sid,)).fetchone()
        if row is None:
            mid = f"mem_{uuid.uuid4().hex[:16]}"
            conn.execute(
                """INSERT INTO core_memories
                   (id, stable_id, scope, project_id, kind, title, description, content, tags,
                    source, source_file, content_hash, created_at, updated_at, deleted_at, metadata)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,NULL,?)""",
                (mid, sid, sc, pid, knd, ttl, desc, body, tags_s, source, source_file, chash, now, now, meta_s),
            )
            conn.commit()
            action = "inserted"
        else:
            same = (
                row["content_hash"] == chash and row["title"] == ttl and row["scope"] == sc
                and row["project_id"] == pid and row["tags"] == tags_s
                and row["description"] == desc and row["kind"] == knd and row["deleted_at"] is None
            )
            if same:
                return {"action": "unchanged", "entry": _row_dict(row)}
            conn.execute(
                """UPDATE core_memories
                   SET scope=?, project_id=?, kind=?, title=?, description=?, content=?, tags=?,
                       source=?, source_file=?, content_hash=?, updated_at=?, deleted_at=NULL, metadata=?
                   WHERE stable_id=?""",
                (sc, pid, knd, ttl, desc, body, tags_s, source, source_file, chash, now, meta_s, sid),
            )
            conn.commit()
            action = "updated"
        entry = _row_dict(conn.execute("SELECT * FROM core_memories WHERE stable_id = ?", (sid,)).fetchone())
        return {"action": action, "entry": entry}
    finally:
        conn.close()


def add_memory(
    *,
    scope: str,
    content: str,
    title: str = "",
    project_id: str = "",
    kind: str = "note",
    description: str = "",
    tags: Any = None,
    source: str = "manual",
    metadata: Optional[Dict[str, Any]] = None,
    db: Path | str | None = None,
) -> Dict[str, Any]:
    return upsert_memory(
        scope=scope, content=content, title=title, project_id=project_id, kind=kind,
        description=description, tags=tags, source=source, metadata=metadata, db=db,
    )["entry"]


def _escape_like(token: str) -> str:
    return token.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _query_tokens(q: str) -> List[str]:
    text = str(q or "").strip()
    if not text:
        return []
    tokens: List[str] = []
    for m in re.findall(r"[A-Za-z0-9_]{2,}", text):
        tokens.append(m.lower())
    for run in re.findall(r"[\u4e00-\u9fff]+", text):
        if len(run) <= 4:
            tokens.append(run)
        else:
            for i in range(len(run) - 1):
                tokens.append(run[i:i + 2])
    out, seen = [], set()
    for t in tokens:
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out[:16]


def search_memories(
    q: str = "",
    *,
    scope: Optional[str] = None,
    project_id: Optional[str] = None,
    kind: Optional[str] = None,
    limit: int = 50,
    include_deleted: bool = False,
    db: Path | str | None = None,
) -> List[Dict[str, Any]]:
    try:
        lim = max(1, min(int(limit or 50), MAX_QUERY_LIMIT))
    except (TypeError, ValueError):
        lim = 50
    where: List[str] = []
    params: List[Any] = []
    if not include_deleted:
        where.append("deleted_at IS NULL")
    sc = str(scope or "").strip().lower()
    if sc:
        if sc not in SCOPES:
            raise ValueError(f"invalid_scope:{sc}")
        where.append("scope = ?")
        params.append(sc)
    pid = str(project_id or "").strip()
    if pid:
        where.append("project_id = ?")
        params.append(pid)
    knd = str(kind or "").strip()
    if knd:
        where.append("kind = ?")
        params.append(knd)
    tokens = _query_tokens(q)
    if tokens:
        ors = []
        for tok in tokens:
            like = f"%{_escape_like(tok)}%"
            ors.append("(lower(title) LIKE ? ESCAPE '\\' OR lower(description) LIKE ? ESCAPE '\\' OR lower(content) LIKE ? ESCAPE '\\' OR lower(tags) LIKE ? ESCAPE '\\')")
            params.extend([like, like, like, like])
        where.append("(" + " OR ".join(ors) + ")")
    sql = "SELECT * FROM core_memories"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY updated_at DESC, rowid DESC LIMIT ?"
    params.append(lim)
    conn = _connect(db)
    try:
        return [_row_dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def list_memories(**kwargs: Any) -> List[Dict[str, Any]]:
    return search_memories("", **kwargs)


def get_memory(memory_id: str, *, db: Path | str | None = None) -> Optional[Dict[str, Any]]:
    conn = _connect(db)
    try:
        row = conn.execute("SELECT * FROM core_memories WHERE id = ?", (str(memory_id),)).fetchone()
        return _row_dict(row) if row is not None else None
    finally:
        conn.close()


def update_memory(
    memory_id: str,
    *,
    title: Optional[str] = None,
    content: Optional[str] = None,
    kind: Optional[str] = None,
    description: Optional[str] = None,
    tags: Any = None,
    project_id: Optional[str] = None,
    scope: Optional[str] = None,
    db: Path | str | None = None,
) -> Optional[Dict[str, Any]]:
    existing = get_memory(memory_id, db=db)
    if not existing or existing.get("deleted_at"):
        return None
    new_scope = _norm_scope(scope if scope is not None else existing.get("scope"))
    new_pid = str(project_id if project_id is not None else existing.get("project_id") or "").strip() if new_scope == "project" else ""
    if new_scope == "project" and not new_pid:
        raise ValueError("project_id_required")
    res = upsert_memory(
        scope=new_scope,
        content=content if content is not None else existing.get("content", ""),
        title=title if title is not None else existing.get("title", ""),
        project_id=new_pid,
        kind=kind if kind is not None else existing.get("kind", "note"),
        description=description if description is not None else existing.get("description", ""),
        tags=tags if tags is not None else existing.get("tags"),
        source=existing.get("source") or "manual",
        source_file=existing.get("source_file") or "",
        stable_id=existing.get("stable_id") or "",
        metadata=existing.get("metadata") or {},
        db=db,
    )
    return res["entry"]


def delete_memory(memory_id: str, *, hard: bool = False, db: Path | str | None = None) -> bool:
    conn = _connect(db)
    try:
        row = conn.execute("SELECT id, deleted_at FROM core_memories WHERE id = ?", (str(memory_id),)).fetchone()
        if row is None:
            return False
        if hard:
            conn.execute("DELETE FROM core_memories WHERE id = ?", (str(memory_id),))
        else:
            if row["deleted_at"]:
                return False
            conn.execute("UPDATE core_memories SET deleted_at = ?, updated_at = ? WHERE id = ?", (_now_iso(), _now_iso(), str(memory_id)))
        conn.commit()
        return True
    finally:
        conn.close()


def stats(*, db: Path | str | None = None) -> Dict[str, Any]:
    conn = _connect(db)
    try:
        total = int(conn.execute("SELECT COUNT(*) FROM core_memories WHERE deleted_at IS NULL").fetchone()[0])
        deleted = int(conn.execute("SELECT COUNT(*) FROM core_memories WHERE deleted_at IS NOT NULL").fetchone()[0])
        by_scope = {r["scope"]: int(r["n"]) for r in conn.execute("SELECT scope, COUNT(*) AS n FROM core_memories WHERE deleted_at IS NULL GROUP BY scope")}
        by_kind = {r["kind"]: int(r["n"]) for r in conn.execute("SELECT kind, COUNT(*) AS n FROM core_memories WHERE deleted_at IS NULL GROUP BY kind")}
        by_project = {r["project_id"]: int(r["n"]) for r in conn.execute("SELECT project_id, COUNT(*) AS n FROM core_memories WHERE deleted_at IS NULL AND scope='project' GROUP BY project_id") if str(r["project_id"] or "").strip()}
        return {"total": total, "deleted": deleted, "by_scope": {"user": by_scope.get("user", 0), "project": by_scope.get("project", 0)}, "by_kind": by_kind, "by_project": by_project, "db": str(db_path(db))}
    finally:
        conn.close()


def default_host_memory_dirs() -> List[Path]:
    raw = os.environ.get("SIQQIS_HOST_MEMORY_DIRS", "").strip()
    if raw:
        return [Path(p).expanduser() for p in raw.split(os.pathsep) if p.strip()]
    home = Path.home()
    return [home / ".qoder-cn" / "memory", home / ".cursor" / "memory", home / ".dsh" / "memory"]


def _parse_frontmatter(text: str) -> tuple[Dict[str, Any], str]:
    s = text.lstrip("\ufeff")
    if not s.startswith("---"):
        return {}, s
    end = s.find("\n---", 3)
    if end == -1:
        return {}, s
    block = s[3:end]
    body = s[end + 4:].lstrip("\r\n")
    fm: Dict[str, Any] = {}
    section: Optional[str] = None
    for raw in block.splitlines():
        if not raw.strip():
            continue
        if raw[0] in " \t":
            if section and ":" in raw:
                k, v = raw.strip().split(":", 1)
                fm[f"{section}.{k.strip()}"] = v.strip().strip('"').strip("'")
            continue
        if ":" in raw:
            k, v = raw.split(":", 1)
            k = k.strip()
            v = v.strip()
            if v == "":
                section = k
                fm.setdefault(k, {})
            else:
                section = None
                fm[k] = v.strip('"').strip("'")
        else:
            section = None
    return fm, body


def _walk_markdown(root: Path) -> List[Path]:
    out: List[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in ("node_modules", "__pycache__")]
        for name in filenames:
            low = name.lower()
            if not low.endswith(".md") or low == "memory.md" or ".bak" in low:
                continue
            out.append(Path(dirpath) / name)
            if len(out) >= MAX_INGEST_FILES:
                return sorted(out)
    return sorted(out)


def ingest_markdown(
    *,
    scope: str = "user",
    root: Optional[Path | str] = None,
    project_id: str = "",
    db: Path | str | None = None,
) -> Dict[str, Any]:
    sc = _norm_scope(scope)
    pid = str(project_id or "").strip() if sc == "project" else ""
    if sc == "project" and not pid:
        return {"ok": False, "error": "project_id_required", "scope": sc, "project_id": pid, "roots": [], "files_scanned": 0, "inserted": 0, "updated": 0, "unchanged": 0, "skipped": 0, "errors": []}
    explicit = root is not None and str(root).strip() != ""
    if explicit:
        rp = Path(str(root)).expanduser()
        if not rp.is_dir():
            return {"ok": False, "error": "root_not_found", "scope": sc, "project_id": pid, "roots": [], "files_scanned": 0, "inserted": 0, "updated": 0, "unchanged": 0, "skipped": 0, "errors": []}
        roots = [rp.resolve()]
    elif sc == "user":
        roots = [d for d in default_host_memory_dirs() if d.is_dir()]
        if not roots:
            return {"ok": True, "scope": sc, "project_id": pid, "roots": [], "files_scanned": 0, "inserted": 0, "updated": 0, "unchanged": 0, "skipped": 0, "errors": [], "note": "no_host_memory_dirs"}
    else:
        return {"ok": False, "error": "root_required", "scope": sc, "project_id": pid, "roots": [], "files_scanned": 0, "inserted": 0, "updated": 0, "unchanged": 0, "skipped": 0, "errors": []}

    files_scanned = inserted = updated = unchanged = skipped = 0
    errors: List[str] = []
    for base in roots:
        for fp in _walk_markdown(base):
            files_scanned += 1
            try:
                if fp.stat().st_size > MAX_INGEST_FILE_BYTES:
                    skipped += 1
                    continue
                raw = fp.read_text(encoding="utf-8", errors="replace")
            except OSError as exc:
                errors.append(f"{fp.name}: {type(exc).__name__}")
                continue
            fm, body = _parse_frontmatter(raw)
            content = body.strip()
            if not content:
                skipped += 1
                continue
            rel = str(fp.relative_to(base)).replace("\\", "/")
            title = str(fm.get("name") or fm.get("title") or fp.stem).strip()
            desc = str(fm.get("description") or "").strip()
            kind = str(fm.get("metadata.type") or fm.get("type") or ("preference" if fp.stem.startswith("feedback") else "note")).strip() or "note"
            if explicit:
                sid = f"file:{sc}:{pid}:{rel}"
            else:
                sid = f"host_memory:{base.name}:{fp.stem}"
            try:
                res = upsert_memory(
                    scope=sc, content=content, title=title, project_id=pid, kind=kind,
                    description=desc, source="host_memory" if not explicit else "project_file",
                    source_file=str(fp), stable_id=sid,
                    metadata={"frontmatter_name": fm.get("name"), "type": fm.get("metadata.type") or fm.get("type"), "root": base.name},
                    db=db,
                )
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{fp.name}: {type(exc).__name__}")
                continue
            action = res.get("action")
            if action == "inserted":
                inserted += 1
            elif action == "updated":
                updated += 1
            else:
                unchanged += 1
    return {
        "ok": True,
        "scope": sc,
        "project_id": pid,
        "roots": [str(r).replace("\\", "/") for r in roots],
        "files_scanned": files_scanned,
        "inserted": inserted,
        "updated": updated,
        "unchanged": unchanged,
        "skipped": skipped,
        "errors": errors[:20],
    }


def build_context(
    question: str,
    *,
    limit: int = 3,
    max_chars: int = 1200,
    project_id: str = "",
    db: Path | str | None = None,
) -> Dict[str, Any]:
    q = str(question or "").strip()
    if not q:
        return {"text": "", "ids": [], "count": 0}
    try:
        hits = search_memories(q, project_id=project_id or None, limit=limit, db=db)
    except Exception:  # noqa: BLE001 — 记忆注入失败绝不打断对话
        return {"text": "", "ids": [], "count": 0}
    if not hits:
        return {"text": "", "ids": [], "count": 0}
    lines = []
    for h in hits:
        content = " ".join(str(h.get("content") or "").split())
        lines.append(f"- [{h.get('scope')}/{h.get('kind')}] {h.get('title')}: {content[:220]}")
    text = "相关本地记忆（来自用户/项目记忆库，仅供参考；与问题无关则忽略）：\n" + "\n".join(lines)
    return {"text": text[:max_chars], "ids": [h["id"] for h in hits], "count": len(hits)}
