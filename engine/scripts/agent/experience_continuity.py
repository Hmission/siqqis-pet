"""Remember public reflections in existing 9D memory; recall private prose on demand.

Used by session bootstrap/snapshot/query. No model calls, emotion scores, private
diary injection, or additional memory store. Reflections remain evidence, not
instructions. Another session needs an explicitly selected recovery source.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.agent import nine_d_memory_api as memory
from utils.subconscious_files import session_file_path

KIND = "experience_reflection.v1"
DIMENSION = "D8"
MAX_RECORDS = 50
_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
_PRIVATE_MARKERS = ("data/private", "nv_yao_inner", "[sealed-thought]")
_FIELDS = {"title": 80, "summary": 180, "source_fact": 1200,
           "interpretation": 1200, "next_change": 600, "open_question": 600}


def _owner(session_id: str | None) -> str:
    sid = str(os.environ.get("DWS_SESSION", "") if session_id is None else session_id).strip()
    if sid:
        session_file_path(ROOT / "data/session_context/active_snapshot.json", session_id=sid)
    return sid


def _check_store() -> None:
    # The existing JSON fallback treats unreadable data as empty. Do not allow a
    # new reflection to turn that into an overwrite of existing memories.
    store = memory._store
    if not store._is_db() and store.JSON_STORE_PATH.exists():
        data = json.loads(store.JSON_STORE_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data = data.get("memories")
        if not isinstance(data, list):
            raise ValueError("invalid_nine_d_store")


def normalize_reflection(payload: Any) -> dict[str, Any]:
    """Whitelist public interpretation fields; free diary prose is separate."""
    if not isinstance(payload, dict) or not isinstance(payload.get("id"), str) or not _ID.fullmatch(payload["id"]):
        raise ValueError("invalid_reflection_id")
    result: dict[str, Any] = {"id": payload["id"]}
    for key, limit in _FIELDS.items():
        value = payload.get(key, "")
        if not isinstance(value, str) or len(value) > limit:
            raise ValueError(f"invalid_{key}")
        result[key] = value.strip()
    if not all(result[key] for key in ("title", "summary", "source_fact", "interpretation")):
        raise ValueError("reflection_fields_missing")
    topics = payload.get("topics", [])
    if not isinstance(topics, list) or len(topics) > 8 or any(not isinstance(t, str) or len(t) > 32 for t in topics):
        raise ValueError("invalid_topics")
    result["topics"] = [t.strip() for t in topics if t.strip()]
    refs = payload.get("source_refs", [])
    if not isinstance(refs, list) or not 1 <= len(refs) <= 4:
        raise ValueError("public_source_required")
    result["source_refs"] = []
    for ref in refs:
        if not isinstance(ref, str) or len(ref) > 240 or "\n" in ref or "\r" in ref:
            raise ValueError("invalid_source_ref")
        path = (ROOT / ref.split("#", 1)[0]).resolve()
        if not path.is_relative_to((ROOT / "docs").resolve()) or not path.is_file():
            raise ValueError("public_document_source_required")
        result["source_refs"].append(ref)
    public_text = json.dumps(result, ensure_ascii=False).replace("\\\\", "/").casefold()
    if any(marker in public_text for marker in _PRIVATE_MARKERS):
        raise ValueError("private_reflection_not_projected")
    return result


def _rows(owner: str, reflection_id: str | None = None) -> list[dict[str, Any]]:
    _check_store()
    key = f"experience-key:{owner}:{reflection_id}" if reflection_id else f"experience-owner:{owner}"
    return memory.search_memory(query=key, dimension=DIMENSION,
                                scope="workspace", limit=MAX_RECORDS, use_kg=False)


def _reflection(row: dict[str, Any], owner: str) -> dict[str, Any] | None:
    meta = row.get("metadata")
    if not isinstance(row.get("id"), str) or not isinstance(meta, dict) or meta.get("kind") != KIND or meta.get("owner_session") != owner:
        return None
    if meta.get("visibility") != "public" or row.get("deleted_at") or row.get("scope") != "workspace":
        return None
    try:
        value = normalize_reflection(meta.get("reflection"))
    except ValueError:
        return None
    return {**value, "memory_id": row["id"], "source_session": owner,
            "recorded_at": row.get("created_at", ""), "sync_status": row.get("sync_status", "")}


def read_experiences(*, session_id: str | None = None, task: str = "", limit: int = 2) -> dict[str, Any]:
    """Read only the named owner, filtering unsupported/private memory records."""
    owner = _owner(session_id)
    result: dict[str, Any] = {"status": "session_required", "source": "nine_d_memory_api:D8",
                             "source_session": owner, "cards": []}
    if not owner:
        return result
    try:
        cards = [card for row in _rows(owner) if (card := _reflection(row, owner))]
    except Exception as exc:
        return {**result, "status": "unavailable", "error": type(exc).__name__}
    if task:
        cards.sort(key=lambda c: sum(topic.casefold() in task.casefold() for topic in c["topics"]), reverse=True)
    return {**result, "status": "loaded" if cards else "empty", "cards": cards[:max(0, min(limit, 2))]}


def remember_reflection(payload: dict[str, Any], *, session_id: str | None = None) -> dict[str, Any]:
    """Search before writing, then persist through the canonical API and queue."""
    owner = _owner(session_id)
    if not owner:
        raise ValueError("session_required")
    reflection = normalize_reflection(payload)
    rows = _rows(owner, reflection["id"])
    for row in rows:
        card = _reflection(row, owner)
        meta = row.get("metadata") or {}
        previous = meta.get("reflection") or {}
        if not card and meta.get("owner_session") == owner and previous.get("id") == reflection["id"]:
            raise ValueError("existing_reflection_not_public_or_valid")
        if card and card["id"] == reflection["id"]:
            if any(card[key] != value for key, value in reflection.items()):
                raise ValueError("reflection_changed_use_new_id")
            return {"status": "existing", "memory_id": row["id"], "sync_status": row.get("sync_status", "")}
    content = "\n\n".join(f"{key}: {reflection[key]}" for key in _FIELDS)
    record = memory.create_memory(
        title=reflection["title"], content=content, dimension=DIMENSION,
        keywords=",".join(["siqqis_core_experience_reflection", f"experience-owner:{owner}", f"experience-key:{owner}:{reflection['id']}", *reflection["topics"]]),
        usage_scenario="相关成长、体验和关系交流；以证据回读，不替代当前指令。",
        metadata={"kind": KIND, "owner_session": owner, "visibility": "public", "reflection": reflection},
        sync_to_qoder=True,
    )
    saved = memory.get_memory(record["id"])
    if not saved or not _reflection(saved, owner):
        raise RuntimeError("reflection_readback_failed")
    return {"status": "created", "memory_id": saved["id"], "sync_status": saved.get("sync_status", "")}


def read_diary_entry(entry_id: str, *, max_chars: int = 4000) -> dict[str, Any]:
    """Explicit private reading only; never called by bootstrap or snapshots."""
    if not _ID.fullmatch(entry_id):
        raise ValueError("invalid_diary_entry_id")
    path = ROOT / "data/private/diary.ccn"
    if path.stat().st_size > 512 * 1024:
        raise ValueError("diary_read_limit_exceeded")
    entry = re.compile(r"^(?:###\s+entry\.([^\s|]+)\s*\||---entry\.(.+?)---\s*$)")
    kept: list[str] = []
    active = False
    for line in path.read_text(encoding="utf-8").splitlines():
        match = entry.match(line)
        if match:
            if active:
                break
            active = (match.group(1) or match.group(2)) == entry_id
        if active:
            if line == "---end---":
                break
            kept.append(line)
    if not kept:
        raise ValueError("diary_entry_missing")
    text = "\n".join(kept)
    return {"kind": "historical_diary_text", "evidence_only": True, "entry_id": entry_id,
            "text": text[:max(1, min(max_chars, 10000))], "truncated": len(text) > min(max_chars, 10000)}


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    remember = commands.add_parser("remember", help="从 UTF-8 文件保存公共理解；先检索，再写9D")
    remember.add_argument("--input", type=Path, required=True)
    recall = commands.add_parser("recall", help="只读本会话理解，可明确指定继承来源")
    recall.add_argument("--task", default="")
    recall.add_argument("--inherit-session")
    diary = commands.add_parser("diary", help="显式回读一篇私人日记；不注入启动卡")
    diary.add_argument("--entry", required=True)
    args = parser.parse_args()
    try:
        if args.action == "remember":
            result = remember_reflection(json.loads(args.input.read_text(encoding="utf-8-sig")))
        elif args.action == "diary":
            result = read_diary_entry(args.entry)
        else:
            from scripts.agent.session_mind_sources import load_owned_snapshot
            _, source = load_owned_snapshot(ROOT / "data/session_context/active_snapshot.json", inherit_session=args.inherit_session)
            owner = source["source_session"] or source["current_session"]
            result = read_experiences(session_id=owner, task=args.task)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
