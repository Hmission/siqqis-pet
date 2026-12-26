"""Audit the host memory index against its byte budget (read-only).

The host injects ``MEMORY.md`` every turn. Entries that never make it into the
index are invisible even though their files exist on disk. This module measures
that gap, plans evictions, and reports how many orphan entries could fit.

Host-agnostic: root/budget come from the host caps ``memory_index`` face
(`config/ide_hosts.json#hosts[].caps.memory_index`). A host without that face is
reported as ``UNKNOWN`` — never as a zero-byte index.

Read-only by design: this module has no apply path.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))
MANIFEST_PATH = BASE_DIR / "config" / "context_bootstrap_manifest.json"

FRESH_DAYS = 30

LINK_RE = re.compile(r"\(([^)]+\.md)\)")
TITLE_RE = re.compile(r"^-\s*\[([^\]]*)\]\(([^)]+)\)")
SECTIONS = ("user", "feedback", "project", "reference")

CATEGORY_WEIGHT = {
    "feedback": 3,
    "project": 3,
    "user": 3,
    "reference": 1,
}
UNKNOWN_WEIGHT = 1


# ── path resolution ──────────────────────────────────────────────────────────


class MemoryIndexUnavailable(RuntimeError):
    """宿主 caps 未声明 memory_index 面，或该面缺路径/预算：报 UNKNOWN，不猜默认。"""


def _project_slug(path: Path) -> str:
    """Mirror the host's project folder naming: each non-alphanumeric becomes '-'."""
    text = str(path)
    return re.sub(r"[^0-9A-Za-z]", "-", text)


def _face_memory_dir(face: dict[str, Any], scope: str, host: str) -> Path:
    if scope == "user":
        user_path = str(face.get("user_path") or "")
        if not user_path:
            raise MemoryIndexUnavailable(f"user_memory_root_unknown:{host}")
        return Path(os.path.expanduser(user_path))
    pattern = str(face.get("path") or "")
    if not pattern:
        raise MemoryIndexUnavailable(f"memory_path_unknown:{host}")
    directory = Path(os.path.expanduser(pattern)).parent
    if "<project>" in str(directory):
        return Path(str(directory).replace("<project>", _project_slug(BASE_DIR)))
    return directory


def resolve_root(scope: str = "project", explicit: str | None = None, host: str | None = None) -> Path:
    """Resolve the memory root from the host caps face (explicit/env override wins)."""
    if explicit:
        return Path(explicit)
    env = os.environ.get("SIQQIS_MEMORY_ROOT")
    if env:
        return Path(env)
    from scripts.agent import host_faces

    host_id = host or host_faces.resolve_host()
    face = host_faces.memory_index_face(host_id)
    if not face:
        raise MemoryIndexUnavailable(f"memory_index_face_absent:{host_id}")
    return _face_memory_dir(face, scope, host_id)


def load_budget(explicit: int | None = None, host: str | None = None) -> dict[str, Any]:
    """预算：caps 面为宿主能力真源；manifest.memory_index 提供 SIQQIS_CORE 策略覆盖（P6 收敛）。"""
    from scripts.agent import host_faces

    host_id = host or host_faces.resolve_host()
    face = host_faces.memory_index_face(host_id)
    if not face:
        raise MemoryIndexUnavailable(f"memory_index_face_absent:{host_id}")
    budget = face.get("budget_bytes")
    host_limit = face.get("host_limit_bytes")
    source = "caps"
    try:
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        section = manifest.get("memory_index") or {}
        if isinstance(section.get("hot_budget_bytes"), int):
            budget = int(section["hot_budget_bytes"])
            source = "manifest"
        if isinstance(section.get("host_limit_bytes"), int):
            host_limit = int(section["host_limit_bytes"])
    except Exception:  # noqa: BLE001
        pass
    if explicit is not None:
        budget = int(explicit)
        source = "cli"
    if not isinstance(budget, int) or not isinstance(host_limit, int):
        raise MemoryIndexUnavailable(f"memory_budget_unknown:{host_id}")
    return {"hot_budget_bytes": budget, "host_limit_bytes": host_limit, "basis": "raw_bytes", "source": source}


# ── parsing helpers ──────────────────────────────────────────────────────────


def read_index(index_path: Path) -> dict[str, Any]:
    raw = index_path.read_bytes()
    text = raw.decode("utf-8")
    lines = text.splitlines()
    offsets: list[int] = []
    acc = 0
    for chunk in text.splitlines(keepends=True):
        acc += len(chunk.encode("utf-8"))
        offsets.append(acc)
    return {
        "raw_bytes": len(raw),
        "normalized_bytes": len(text.replace("\r\n", "\n").encode("utf-8")),
        "crlf_count": raw.count(b"\r\n"),
        "logical_lines": len(lines),
        "lines": lines,
        "line_end_offsets": offsets,
    }


def parse_links(lines: list[str]) -> list[dict[str, Any]]:
    links: list[dict[str, Any]] = []
    for idx, line in enumerate(lines):
        match = TITLE_RE.match(line.strip())
        if match:
            links.append({"line": idx, "title": match.group(1), "target": match.group(2)})
            continue
        fallback = LINK_RE.search(line)
        if fallback:
            links.append({"line": idx, "title": "", "target": fallback.group(1)})
    return links


def frontmatter_meta(path: Path) -> dict[str, Any]:
    meta: dict[str, Any] = {"type": "", "protected": False, "date": None}
    try:
        text = path.read_text(encoding="utf-8", errors="replace")[:2000]
    except OSError:
        return meta
    if not text.startswith("---"):
        return meta
    end = text.find("\n---", 3)
    block = text[3:end] if end != -1 else text[3:]
    type_match = re.search(r"^\s{2}type:\s*([A-Za-z_]+)\s*$", block, re.MULTILINE)
    if type_match:
        meta["type"] = type_match.group(1).strip().lower()
    if re.search(r"^\s*(?:protected|pinned):\s*true\s*$", block, re.MULTILINE | re.IGNORECASE):
        meta["protected"] = True
    date_match = re.search(r"^created:\s*\"?(\d{4}-\d{2}-\d{2})", block, re.MULTILINE)
    if date_match:
        meta["date"] = date_match.group(1)
    return meta


def file_date(name: str, meta: dict[str, Any], now: datetime) -> tuple[str | None, str]:
    """Return (iso_date, source). No mtime fallback: mtimes are bulk-reset here."""
    if meta.get("date"):
        return str(meta["date"]), "frontmatter"
    match = re.match(r"^(\d{4}-\d{2}-\d{2})", name)
    if match:
        return match.group(1), "filename"
    match = re.match(r"^(\d{2})-(\d{2})-", name)
    if match:
        month, day = int(match.group(1)), int(match.group(2))
        try:
            candidate = now.replace(month=month, day=day, hour=0, minute=0, second=0, microsecond=0)
        except ValueError:
            return None, "unknown"
        if candidate > now + timedelta(days=1):
            candidate = candidate.replace(year=candidate.year - 1)
        return candidate.date().isoformat(), "filename"
    return None, "unknown"


def score_entry(meta: dict[str, Any], date_iso: str | None, now: datetime) -> dict[str, Any]:
    category = meta.get("type") or ""
    weight = CATEGORY_WEIGHT.get(category, UNKNOWN_WEIGHT)
    freshness = 0
    if date_iso:
        try:
            delta = (now.date() - datetime.fromisoformat(date_iso).date()).days
            freshness = 1 if 0 <= delta <= FRESH_DAYS else 0
        except ValueError:
            freshness = 0
    protected = bool(meta.get("protected")) or category == "user"
    return {
        "score": weight + freshness,
        "weight": weight,
        "freshness": freshness,
        "category": category or "unknown",
        "protected": protected,
    }


# ── audit ────────────────────────────────────────────────────────────────────


def _unknown(reason: str, root: Path, scope: str) -> dict[str, Any]:
    return {
        "schema_version": "memory-index-audit.v1",
        "status": "UNKNOWN",
        "reason": reason,
        "sampled_at": _now_iso(),
        "scope": scope,
        "root": str(root),
        "backend": "filesystem",
    }


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def audit(
    root: Path,
    scope: str = "project",
    budget_bytes: int | None = None,
    now: datetime | None = None,
    index_name: str = "MEMORY.md",
) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    try:
        budget = load_budget(budget_bytes)
    except MemoryIndexUnavailable as exc:
        return _unknown(str(exc), root, scope)
    if not root.exists() or not root.is_dir():
        return _unknown("root_missing", root, scope)
    index_path = root / index_name
    if not index_path.exists():
        return _unknown("index_missing", root, scope)

    try:
        parsed = read_index(index_path)
    except OSError as exc:
        result = _unknown("index_unreadable", root, scope)
        result["error"] = str(exc)
        return result

    links = parse_links(parsed["lines"])
    targets = [item["target"] for item in links]
    unique_targets = set(targets)
    files = {p.name for p in root.glob("*.md") if p.name != index_name}

    dangling = sorted(unique_targets - files)
    orphan = sorted(files - unique_targets)
    duplicate_links = sorted({t for t in targets if targets.count(t) > 1})

    orphan_by_type: dict[str, int] = {}
    orphan_with_date = 0
    indexed_titles = {item["title"] for item in links if item["title"]}
    orphan_title_collision = 0
    for name in orphan:
        meta = frontmatter_meta(root / name)
        key = meta.get("type") or "unknown"
        orphan_by_type[key] = orphan_by_type.get(key, 0) + 1
        if file_date(name, meta, now)[0]:
            orphan_with_date += 1
        title = _guess_title(root / name)
        if title and title in indexed_titles:
            orphan_title_collision += 1

    over_by = parsed["raw_bytes"] - budget["hot_budget_bytes"]
    status = "OK" if over_by <= 0 else "OVER_BUDGET"
    host_limit = budget["host_limit_bytes"]
    offsets = parsed["line_end_offsets"]
    visible_lines = sum(1 for off in offsets if off <= host_limit)
    truncated_entries = sum(1 for item in links if offsets[item["line"]] > host_limit)
    try:
        last_write = (
            datetime.fromtimestamp(index_path.stat().st_mtime, tz=timezone.utc)
            .isoformat()
            .replace("+00:00", "Z")
        )
    except OSError:
        last_write = None
    file_count = len(files)
    return {
        "schema_version": "memory-index-audit.v1",
        "status": status,
        "sampled_at": now.isoformat().replace("+00:00", "Z"),
        "scope": scope,
        "root": str(root),
        "backend": "filesystem",
        "index_file": index_name,
        "budget": budget,
        "bytes": {
            "raw": parsed["raw_bytes"],
            "normalized": parsed["normalized_bytes"],
            "crlf_count": parsed["crlf_count"],
            "over_budget_by": max(0, over_by),
            "host_limit_bytes": budget["host_limit_bytes"],
            "over_host_limit_by": max(0, parsed["raw_bytes"] - budget["host_limit_bytes"]),
        },
        "counts": {
            "logical_lines": parsed["logical_lines"],
            "index_links": len(links),
            "unique_links": len(unique_targets),
            "files_on_disk": len(files),
            "orphan": len(orphan),
            "dangling": len(dangling),
            "duplicate_links": len(duplicate_links),
            "visible_lines_within_host_limit": visible_lines,
            "truncated_entries": truncated_entries,
        },
        "index_last_write": last_write,
        "coverage": {
            "files_on_disk": file_count,
            "indexed": len(unique_targets & files),
            "orphan_rate": round(len(orphan) / file_count, 4) if file_count else None,
        },
        "orphan_breakdown": {
            "by_type": dict(sorted(orphan_by_type.items())),
            "with_date_signal": orphan_with_date,
            "title_collision_with_index": orphan_title_collision,
        },
        "samples": {
            "orphan": orphan[:10],
            "dangling": dangling[:10],
            "duplicate_links": duplicate_links[:10],
        },
    }


def _guess_title(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")[:400]
    except OSError:
        return ""
    match = re.search(r"^name:\s*(.+)$", text, re.MULTILINE)
    return match.group(1).strip().strip("\"'") if match else ""


# ── plan (dry run) ───────────────────────────────────────────────────────────


def plan(
    root: Path,
    scope: str = "project",
    budget_bytes: int | None = None,
    now: datetime | None = None,
    index_name: str = "MEMORY.md",
) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    base = audit(root, scope=scope, budget_bytes=budget_bytes, now=now, index_name=index_name)
    if base["status"] == "UNKNOWN":
        return {**base, "evictions": [], "protected_over_budget": False}

    budget = base["budget"]
    parsed = read_index(root / index_name)
    links = parse_links(parsed["lines"])
    scored: list[dict[str, Any]] = []
    for item in links:
        target_path = root / item["target"]
        meta = frontmatter_meta(target_path) if target_path.exists() else {"type": "", "protected": False, "date": None}
        date_iso, date_source = file_date(item["target"], meta, now)
        entry = score_entry(meta, date_iso, now)
        scored.append(
            {
                "line": item["line"],
                "target": item["target"],
                "title": item["title"],
                "date": date_iso,
                "date_source": date_source,
                **entry,
            }
        )

    protected = [e for e in scored if e["protected"]]
    evictable = sorted(
        (e for e in scored if not e["protected"]),
        key=lambda e: (e["score"], e["target"]),
    )

    newline = "\r\n" if parsed["crlf_count"] else "\n"
    keep = set(range(len(parsed["lines"])))
    evictions: list[dict[str, Any]] = []
    current_bytes = parsed["raw_bytes"]
    for entry in evictable:
        if current_bytes <= budget["hot_budget_bytes"]:
            break
        line_idx = entry["line"]
        if line_idx not in keep:
            continue
        raw_line = parsed["lines"][line_idx].encode("utf-8") + newline.encode("utf-8")
        keep.discard(line_idx)
        current_bytes -= len(raw_line)
        evictions.append({k: entry[k] for k in ("line", "target", "title", "score", "category", "protected")})

    protected_bytes = sum(
        len(parsed["lines"][e["line"]].encode("utf-8")) + len(newline.encode("utf-8")) for e in protected
    )
    protected_over = protected_bytes > budget["hot_budget_bytes"]

    date_signal = sum(1 for e in scored if e["date_source"] != "unknown")
    low_confidence = bool(evictions) and all(
        e["date_source"] == "unknown" for e in scored if e["line"] in {x["line"] for x in evictions}
    )

    return {
        "schema_version": "memory-index-plan.v1",
        "status": "PROTECTED_OVER_BUDGET" if protected_over else base["status"],
        "sampled_at": now.isoformat().replace("+00:00", "Z"),
        "scope": scope,
        "root": str(root),
        "budget": budget,
        "bytes_before": parsed["raw_bytes"],
        "bytes_after": current_bytes,
        "evictions": evictions,
        "eviction_count": len(evictions),
        "protected_count": len(protected),
        "protected_bytes": protected_bytes,
        "protected_over_budget": protected_over,
        "orphan": base["counts"]["orphan"],
        "dangling": base["counts"]["dangling"],
        "signal_quality": {
            "entries_with_date_signal": date_signal,
            "entries_total": len(scored),
            "confidence": "low" if low_confidence else "normal",
        },
        "requires_human_review": low_confidence,
    }


# ── promote (dry run) ────────────────────────────────────────────────────────


def _entry_title(path: Path) -> str:
    name = _guess_title(path)
    return name or path.stem


def _title_tokens(text: str) -> set[str]:
    text = re.sub(r"^[0-9]{2,4}[-_.][0-9]{1,2}[-_.][0-9]{1,2}[-_]?", "", text).lower()
    text = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", " ", text)
    return set(text.split())


def _duplicate_clusters(entries: list[dict[str, Any]], threshold: float = 0.8) -> list[dict[str, Any]]:
    """Group near-duplicate titles. Reported, never auto-dropped."""
    tokens = {e["file"]: _title_tokens(e["title"]) for e in entries}
    parent = {name: name for name in tokens}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    names = sorted(tokens)
    for i, left in enumerate(names):
        for right in names[i + 1 :]:
            a, b = tokens[left], tokens[right]
            if not a or not b:
                continue
            if len(a & b) / len(a | b) >= threshold:
                ra, rb = find(left), find(right)
                if ra != rb:
                    parent[rb] = ra

    groups: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        if tokens[entry["file"]]:
            groups.setdefault(find(entry["file"]), []).append(entry)
    clusters = [
        {
            "files": sorted(e["file"] for e in members),
            "titles": sorted({e["title"] for e in members}),
        }
        for members in groups.values()
        if len(members) > 1
    ]
    return sorted(clusters, key=lambda c: (-len(c["files"]), c["files"][0]))


def _date_ordinal(date_iso: str | None) -> int:
    if not date_iso:
        return 0
    try:
        return datetime.fromisoformat(date_iso).toordinal()
    except ValueError:
        return 0


def promote(
    root: Path,
    scope: str = "project",
    budget_bytes: int | None = None,
    now: datetime | None = None,
    index_name: str = "MEMORY.md",
    limit: int = 20,
    duplicate_threshold: float = 0.8,
) -> dict[str, Any]:
    """Dry-run: how many orphan entries fit, and which ones to surface first.

    Orphans cannot all fit: the index is byte-capped by the host. This reports
    the arithmetic instead of pretending a bulk backfill is possible.
    """
    now = now or datetime.now(timezone.utc)
    base = audit(root, scope=scope, budget_bytes=budget_bytes, now=now, index_name=index_name)
    if base["status"] == "UNKNOWN":
        return {**base, "selected": [], "duplicate_clusters": [], "writes_performed": False}

    budget = base["budget"]
    parsed = read_index(root / index_name)
    links = parse_links(parsed["lines"])
    linked = {item["target"] for item in links}
    orphans = sorted(p.name for p in root.glob("*.md") if p.name != index_name and p.name not in linked)

    candidates: list[dict[str, Any]] = []
    for name in orphans:
        meta = frontmatter_meta(root / name)
        date_iso, date_source = file_date(name, meta, now)
        scored = score_entry(meta, date_iso, now)
        title = _entry_title(root / name)
        candidates.append(
            {
                "file": name,
                "title": title,
                "date": date_iso,
                "date_source": date_source,
                "category": scored["category"],
                "score": scored["score"],
                "cost_floor_bytes": len(f"- [{title}]({name}) — ".encode("utf-8")),
            }
        )
    candidates.sort(
        key=lambda c: (c["date"] is None, -_date_ordinal(c["date"]), -c["score"], c["file"])
    )

    line_count = max(1, parsed["logical_lines"])
    avg_line = -(-parsed["raw_bytes"] // line_count)  # ceil division, conservative
    headroom = budget["hot_budget_bytes"] - parsed["raw_bytes"]
    host_headroom = budget["host_limit_bytes"] - parsed["raw_bytes"]
    slots_available = max(0, headroom // avg_line) if avg_line > 0 else 0

    wanted = min(limit, len(candidates))
    selected = candidates[: min(wanted, slots_available)]
    shortfall = wanted - len(selected)
    bytes_needed = shortfall * avg_line
    deficit = max(0, -headroom) + bytes_needed
    required_evictions = -(-deficit // avg_line) if avg_line > 0 else 0

    dated = sum(1 for c in candidates if c["date_source"] != "unknown")
    if not candidates:
        status = "NO_CANDIDATES"
    elif slots_available == 0:
        status = "BUDGET_EXHAUSTED"
    else:
        status = "READY"

    return {
        "schema_version": "memory-index-promote.v1",
        "status": status,
        "sampled_at": now.isoformat().replace("+00:00", "Z"),
        "scope": scope,
        "root": str(root),
        "budget": budget,
        "bytes_before": parsed["raw_bytes"],
        "capacity": {
            "headroom_bytes": headroom,
            "host_headroom_bytes": host_headroom,
            "avg_line_bytes": avg_line,
            "slots_available": slots_available,
        },
        "candidates": {
            "total": len(candidates),
            "with_date_signal": dated,
            "without_date_signal": len(candidates) - dated,
        },
        "selected": selected,
        "deferred_counts": {
            "budget": shortfall,
            "limit": max(0, len(candidates) - wanted),
        },
        "required_evictions": required_evictions,
        "required_evictions_is_estimate": True,
        "duplicate_clusters": _duplicate_clusters(candidates, threshold=duplicate_threshold),
        "confidence": "low" if candidates and dated / len(candidates) < 0.5 else "normal",
        "requires_human_review": True,
        "writes_performed": False,
    }


# ── cli ──────────────────────────────────────────────────────────────────────


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit the host memory index (read-only)")
    parser.add_argument(
        "command",
        choices=["audit", "plan", "promote"],
        help="audit=measure, plan=dry-run eviction, promote=dry-run orphan intake",
    )
    parser.add_argument("--root", default=None, help="Memory root (else SIQQIS_MEMORY_ROOT or caps memory_index path)")
    parser.add_argument("--scope", choices=["project", "user"], default="project")
    parser.add_argument("--budget", type=int, default=None, help="Override HOT budget in raw bytes")
    parser.add_argument("--now", default=None, help="ISO timestamp for deterministic scoring")
    parser.add_argument("--limit", type=int, default=20, help="Max entries promote may select (default 20)")
    parser.add_argument("--json", action="store_true", help="Print JSON")
    args = parser.parse_args(argv)

    now = datetime.fromisoformat(args.now.replace("Z", "+00:00")) if args.now else None
    try:
        root = resolve_root(scope=args.scope, explicit=args.root)
    except MemoryIndexUnavailable as exc:
        result = _unknown(str(exc), Path(""), args.scope)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(f"UNKNOWN reason={result['reason']}")
        return 0
    if args.command == "audit":
        result = audit(root, scope=args.scope, budget_bytes=args.budget, now=now)
    elif args.command == "plan":
        result = plan(root, scope=args.scope, budget_bytes=args.budget, now=now)
    else:
        result = promote(root, scope=args.scope, budget_bytes=args.budget, now=now, limit=args.limit)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif result["status"] == "UNKNOWN":
        print(f"UNKNOWN root={result['root']} reason={result.get('reason')}")
    elif args.command == "promote":
        capacity = result["capacity"]
        candidates = result["candidates"]
        print(
            f"[{result['status']}] HOT={result['bytes_before']}B"
            f" budget={result['budget']['hot_budget_bytes']}B"
            f" ORPHAN={candidates['total']} slots={capacity['slots_available']}"
            f" selected={len(result['selected'])} evict={result['required_evictions']}"
        )
        for item in result["selected"][:10]:
            print(f"  + {item['file']} score={item['score']} date={item['date_source']}")
        if result["duplicate_clusters"]:
            print(f"  dup_clusters={len(result['duplicate_clusters'])}")
    elif args.command == "plan":
        print(
            f"[{result['status']}] HOT={result['bytes_before']}B"
            f" budget={result['budget']['hot_budget_bytes']}B"
            f" ORPHAN={result['orphan']} DANGLING={result['dangling']}"
        )
        print(f"bytes {result['bytes_before']} -> {result['bytes_after']}, evict {result['eviction_count']}")
    else:
        counts = result["counts"]
        print(
            f"[{result['status']}] HOT={counts['logical_lines']}lines/{result['bytes']['raw']}B"
            f" budget={result['budget']['hot_budget_bytes']}B"
            f" ORPHAN={counts['orphan']} DANGLING={counts['dangling']}"
        )
    # ADR-0400 D3：真在丢内容（宿主截断）才判失败；只超软预算不算失败。
    # 索引不在 git 里，pre-commit 管不到它——非零退出码才是可被任何调用方消费的执法原语。
    truncated = (result.get("counts") or {}).get("truncated_entries") or 0
    if truncated:
        return 1
    return 0 if result["status"] in ("OK", "OVER_BUDGET", "READY", "BUDGET_EXHAUSTED", "NO_CANDIDATES") else 1


if __name__ == "__main__":
    sys.exit(main())
