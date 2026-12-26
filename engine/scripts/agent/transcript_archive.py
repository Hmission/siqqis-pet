#!/usr/bin/env python3
"""agent-transcripts 分层归档：hot/warm/cold + zst 冷盘 + 索引 + restore + purge-cold。

Tier（按 jsonl mtime）：
  hot:   <= hot_days（默认 3）— 不压缩不移动
  warm:  (hot_days, warm_max_days]（默认 3–30）— 压缩到冷盘，默认不删原文件
  cold:  > warm_max_days — 仅标记；可与蒸馏后 --purge-cold 删原文

用法：
  python scripts/agent/transcript_archive.py --dry-run --compress-warm
  python scripts/agent/transcript_archive.py --compress-warm
  python scripts/agent/transcript_archive.py --restore <uuid>
  python scripts/agent/transcript_archive.py --purge-cold --dry-run
  python scripts/agent/transcript_archive.py --guard --threshold-mb 120
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from utils.env_bootstrap import bootstrap

    bootstrap(verbose=False)
except Exception:
    pass

from scripts.agent.memory_graph_paths import (  # noqa: E402
    ARCHIVE_INDEX_PATH,
    HEALTH_PATH,
    TRANSCRIPTS_INDEX_DIR,
    NODES_PATH,
    default_cold_archive_root,
    default_transcripts_root,
    ensure_dirs,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _tier_for_mtime(mtime: float, now: datetime, hot_days: int, warm_max_days: int) -> str:
    mt = datetime.fromtimestamp(mtime, tz=timezone.utc)
    age = now - mt
    if age <= timedelta(days=hot_days):
        return "hot"
    if age <= timedelta(days=warm_max_days):
        return "warm"
    return "cold"


def iter_transcript_jsonl(transcripts_root: Path) -> Iterator[tuple[Path, str, str | None]]:
    """yield (path, uuid, parent_uuid) parent 仅 subagents 下有。"""
    for p in transcripts_root.rglob("*.jsonl"):
        rel = p.relative_to(transcripts_root)
        parts = rel.parts
        if len(parts) >= 2 and parts[-2] == "subagents":
            parent = parts[-3] if len(parts) >= 3 else None
            uuid = p.stem
            yield p, uuid, parent
        elif len(parts) == 2:
            uuid = p.stem
            yield p, uuid, None


def _compress_bytes(data: bytes) -> tuple[bytes, str]:
    """返回 (压缩后字节, 格式 zst|gz)。"""
    try:
        import zstandard as zstd  # type: ignore

        cctx = zstd.ZstdCompressor(level=19)
        return cctx.compress(data), "zst"
    except Exception:
        pass
    try:
        r = subprocess.run(
            ["zstd", "-19", "-c", "-q"],
            input=data,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=120,
        )
        if r.returncode == 0 and r.stdout:
            return r.stdout, "zst"
    except Exception:
        pass
    import gzip

    return gzip.compress(data, compresslevel=9), "gz"


def _decompress_bytes(blob: bytes, fmt: str) -> bytes:
    if fmt == "zst":
        try:
            import zstandard as zstd  # type: ignore

            dctx = zstd.ZstdDecompressor()
            return dctx.decompress(blob)
        except Exception:
            r = subprocess.run(
                ["zstd", "-d", "-c", "-q"],
                input=blob,
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=120,
            )
            if r.returncode == 0:
                return r.stdout
            raise RuntimeError("zstd decompress failed")
    if fmt == "gz":
        import gzip

        return gzip.decompress(blob)
    raise ValueError(f"unknown fmt {fmt}")


def _sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _load_index() -> list[dict]:
    if not ARCHIVE_INDEX_PATH.exists():
        return []
    out = []
    for line in ARCHIVE_INDEX_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def _append_index(entry: dict) -> None:
    ensure_dirs()
    with open(ARCHIVE_INDEX_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _index_by_uuid() -> dict[str, dict]:
    m: dict[str, dict] = {}
    for e in _load_index():
        u = e.get("uuid")
        if isinstance(u, str):
            m[u] = e
    return m


def _session_ids_in_graph() -> set[str]:
    """nodes.jsonl 中 kind=Session 的 id → session uuid。"""
    if not NODES_PATH.exists():
        return set()
    out: set[str] = set()
    for line in NODES_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            o = json.loads(line)
        except json.JSONDecodeError:
            continue
        if o.get("kind") != "Session":
            continue
        pid = o.get("id") or ""
        if isinstance(pid, str) and pid.startswith("session:"):
            out.add(pid.split(":", 1)[1])
    return out


def cmd_compress_warm(
    *,
    transcripts_root: Path,
    archive_root: Path,
    dry_run: bool,
    hot_days: int,
    warm_max_days: int,
    delete_after: bool,
    include_cold: bool = False,
) -> dict[str, Any]:
    now = _utc_now()
    tiers_target = {"warm"} | ({"cold"} if include_cold else set())
    stats: dict[str, Any] = {
        "scanned": 0,
        "target_files": 0,
        "compressed": 0,
        "skipped": 0,
        "tiers": sorted(tiers_target),
        "errors": [],
    }
    idx = _index_by_uuid()

    for path, uuid, parent in iter_transcript_jsonl(transcripts_root):
        stats["scanned"] += 1
        st = path.stat()
        tier = _tier_for_mtime(st.st_mtime, now, hot_days, warm_max_days)
        if tier not in tiers_target:
            continue
        stats["target_files"] += 1

        raw = path.read_bytes()
        digest = _sha256(raw)
        prev = idx.get(uuid)
        if prev and prev.get("source_sha256") == digest and prev.get("archive_path"):
            prev_ap = Path(prev.get("archive_path") or "")
            if prev_ap.exists():
                stats["skipped"] += 1
                continue

        ym = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).strftime("%Y-%m")
        comp, fmt = _compress_bytes(raw)
        ext = "jsonl.zst" if fmt == "zst" else "jsonl.gz"
        dest_dir = archive_root / ym
        dest = dest_dir / f"{uuid}.{ext}"

        entry = {
            "uuid": uuid,
            "role": "subagent" if parent else "main",
            "parent": parent,
            "mtime": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
            "size": st.st_size,
            "tier": tier,
            "archive_path": str(dest),
            "compression": fmt,
            "blob_sha256": _sha256(comp),
            "source_sha256": digest,
            "processed_at": now.isoformat().replace("+00:00", "Z"),
            "original_path": str(path),
        }

        if dry_run:
            stats["compressed"] += 1
            continue

        dest_dir.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(comp)
        _append_index(entry)
        stats["compressed"] += 1
        idx[uuid] = entry

        if delete_after:
            try:
                path.unlink()
            except OSError as e:
                stats["errors"].append({"uuid": uuid, "error": str(e)})

    return stats


def cmd_restore(uuid: str, *, transcripts_root: Path) -> dict[str, Any]:
    idx = _index_by_uuid()
    e = idx.get(uuid)
    if not e:
        return {"ok": False, "error": f"uuid not in index: {uuid}"}
    ap = Path(e["archive_path"])
    if not ap.exists():
        return {"ok": False, "error": f"archive missing: {ap}"}
    blob = ap.read_bytes()
    fmt = str(e.get("compression") or "zst")
    raw = _decompress_bytes(blob, fmt)
    if e.get("source_sha256"):
        if _sha256(raw) != e["source_sha256"]:
            return {"ok": False, "error": "sha256 mismatch after decompress"}

    orig = Path(e["original_path"])
    orig.parent.mkdir(parents=True, exist_ok=True)
    orig.write_bytes(raw)
    return {"ok": True, "restored": str(orig), "bytes": len(raw)}


def cmd_verify(uuid: str) -> dict[str, Any]:
    """解压后比较 sha256，不落盘。"""
    idx = _index_by_uuid()
    e = idx.get(uuid)
    if not e:
        return {"ok": False, "error": f"uuid not in index: {uuid}"}
    ap = Path(e["archive_path"])
    if not ap.exists():
        return {"ok": False, "error": f"archive missing: {ap}"}
    blob = ap.read_bytes()
    fmt = str(e.get("compression") or "zst")
    try:
        raw = _decompress_bytes(blob, fmt)
    except Exception as ex:
        return {"ok": False, "error": f"decompress_failed: {ex}"}
    src_sha = e.get("source_sha256")
    actual = _sha256(raw)
    ok = bool(src_sha) and actual == src_sha
    orig = Path(e.get("original_path", ""))
    orig_match = None
    if orig.exists():
        try:
            orig_match = _sha256(orig.read_bytes()) == actual
        except OSError:
            orig_match = None
    return {
        "ok": ok,
        "uuid": uuid,
        "archive_path": str(ap),
        "bytes": len(raw),
        "source_sha256": src_sha,
        "actual_sha256": actual,
        "original_still_matches": orig_match,
    }


def cmd_purge_cold(
    *,
    transcripts_root: Path,
    dry_run: bool,
    hot_days: int,
    warm_max_days: int,
) -> dict[str, Any]:
    """删除 cold tier 且同时 (a) 已蒸馏入图谱 (b) 已压缩入 archive 索引 的本地 jsonl。"""
    now = _utc_now()
    in_graph = _session_ids_in_graph()
    idx = _index_by_uuid()
    stats = {
        "candidates": 0,
        "deleted": 0,
        "skipped_not_cold": 0,
        "skipped_not_in_graph": 0,
        "skipped_not_archived": 0,
        "skipped_archive_missing": 0,
        "errors": [],
    }

    for path, uuid, _parent in iter_transcript_jsonl(transcripts_root):
        st = path.stat()
        tier = _tier_for_mtime(st.st_mtime, now, hot_days, warm_max_days)
        if tier != "cold":
            stats["skipped_not_cold"] += 1
            continue
        if uuid not in in_graph:
            stats["skipped_not_in_graph"] += 1
            continue
        entry = idx.get(uuid)
        if not entry:
            stats["skipped_not_archived"] += 1
            continue
        ap = Path(entry.get("archive_path") or "")
        if not ap.exists():
            stats["skipped_archive_missing"] += 1
            continue
        stats["candidates"] += 1
        if dry_run:
            stats["deleted"] += 1
            continue
        try:
            path.unlink()
            stats["deleted"] += 1
        except OSError as e:
            stats["errors"].append({"uuid": uuid, "error": str(e)})

    return stats


def cmd_guard(
    *,
    transcripts_root: Path,
    archive_root: Path,
    threshold_mb: float,
    hot_days: int,
    warm_max_days: int,
    dry_run: bool,
) -> dict[str, Any]:
    """若 agent-transcripts 总大小超过阈值则触发 compress-warm（不删原）。"""
    total = 0
    n = 0
    for p in transcripts_root.rglob("*.jsonl"):
        total += p.stat().st_size
        n += 1
    mb = total / 1024 / 1024
    out: dict[str, Any] = {
        "transcripts_root": str(transcripts_root),
        "files": n,
        "total_mb": round(mb, 2),
        "threshold_mb": threshold_mb,
        "triggered": mb >= threshold_mb,
    }
    if mb >= threshold_mb and not dry_run:
        out["compress_warm"] = cmd_compress_warm(
            transcripts_root=transcripts_root,
            archive_root=archive_root,
            dry_run=False,
            hot_days=hot_days,
            warm_max_days=warm_max_days,
            delete_after=False,
            include_cold=True,
        )
    return out


def _collect_health_snapshot(
    *,
    transcripts_root: Path,
    hot_days: int,
    warm_max_days: int,
) -> dict[str, Any]:
    now = _utc_now()
    counts = {"hot": 0, "warm": 0, "cold": 0}
    total_bytes = 0
    n_files = 0
    try:
        for path, _u, _p in iter_transcript_jsonl(transcripts_root):
            try:
                st = path.stat()
            except OSError:
                continue
            counts[_tier_for_mtime(st.st_mtime, now, hot_days, warm_max_days)] += 1
            total_bytes += st.st_size
            n_files += 1
    except OSError:
        pass

    idx = _load_index()
    archive_entries = len(idx)
    archive_uuids = {e.get("uuid") for e in idx if e.get("uuid")}
    graph_sessions = _session_ids_in_graph()

    return {
        "transcripts_root": str(transcripts_root),
        "files": n_files,
        "total_mb": round(total_bytes / 1024 / 1024, 2),
        "tier_counts": counts,
        "archive_entries": archive_entries,
        "graph_sessions": len(graph_sessions),
        "archived_and_in_graph": len(archive_uuids & graph_sessions),
    }


def _write_health(extra: dict, *, snapshot: dict | None = None) -> None:
    ensure_dirs()
    payload = {
        "ts": _utc_now().isoformat().replace("+00:00", "Z"),
        **extra,
    }
    if snapshot is not None:
        payload["snapshot"] = snapshot
    HEALTH_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description="agent-transcripts tiered archive")
    ap.add_argument("--transcripts-root", type=Path, default=None)
    ap.add_argument("--archive-root", type=Path, default=None)
    ap.add_argument("--hot-days", type=int, default=3)
    ap.add_argument("--warm-max-days", type=int, default=30)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--compress-warm", action="store_true", help="压缩 warm tier 到冷盘")
    ap.add_argument("--include-cold", action="store_true", help="压缩时把 cold tier 也纳入（与 --compress-warm 配合）")
    ap.add_argument("--delete-after-compress", action="store_true", help="压缩后删除原文件（默认否）")
    ap.add_argument("--restore", type=str, metavar="UUID", default="")
    ap.add_argument("--verify", type=str, metavar="UUID", default="")
    ap.add_argument("--verify-sample", type=int, default=0, help="从索引中随机抽 N 个校验")
    ap.add_argument("--purge-cold", action="store_true")
    ap.add_argument("--guard", action="store_true", help="超阈值则触发 compress-warm")
    ap.add_argument("--threshold-mb", type=float, default=120.0)
    args = ap.parse_args()

    tr = args.transcripts_root or default_transcripts_root()
    ar = args.archive_root or default_cold_archive_root()

    if args.restore:
        r = cmd_restore(args.restore.strip(), transcripts_root=tr)
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r.get("ok") else 1

    if args.verify:
        r = cmd_verify(args.verify.strip())
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r.get("ok") else 1

    if args.verify_sample > 0:
        import random

        idx = _load_index()
        sample = random.sample(idx, min(args.verify_sample, len(idx))) if idx else []
        results = [cmd_verify(str(e.get("uuid"))) for e in sample]
        ok_all = all(r.get("ok") for r in results)
        print(json.dumps({"ok_all": ok_all, "results": results}, ensure_ascii=False, indent=2))
        return 0 if ok_all else 1

    if args.purge_cold:
        r = cmd_purge_cold(
            transcripts_root=tr,
            dry_run=args.dry_run,
            hot_days=args.hot_days,
            warm_max_days=args.warm_max_days,
        )
        snap = _collect_health_snapshot(transcripts_root=tr, hot_days=args.hot_days, warm_max_days=args.warm_max_days)
        _write_health({"action": "purge_cold", "dry_run": args.dry_run, "result": r}, snapshot=snap)
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0

    if args.guard:
        r = cmd_guard(
            transcripts_root=tr,
            archive_root=ar,
            threshold_mb=args.threshold_mb,
            hot_days=args.hot_days,
            warm_max_days=args.warm_max_days,
            dry_run=args.dry_run,
        )
        snap = _collect_health_snapshot(transcripts_root=tr, hot_days=args.hot_days, warm_max_days=args.warm_max_days)
        _write_health({"action": "guard", "result": r}, snapshot=snap)
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0

    if args.compress_warm:
        r = cmd_compress_warm(
            transcripts_root=tr,
            archive_root=ar,
            dry_run=args.dry_run,
            hot_days=args.hot_days,
            warm_max_days=args.warm_max_days,
            delete_after=args.delete_after_compress,
            include_cold=args.include_cold,
        )
        snap = _collect_health_snapshot(transcripts_root=tr, hot_days=args.hot_days, warm_max_days=args.warm_max_days)
        _write_health(
            {
                "action": "compress_warm",
                "dry_run": args.dry_run,
                "archive_root": str(ar),
                "transcripts_root": str(tr),
                "result": r,
            },
            snapshot=snap,
        )
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0

    # 默认：列出 tier 统计 + 写 health
    snap = _collect_health_snapshot(transcripts_root=tr, hot_days=args.hot_days, warm_max_days=args.warm_max_days)
    _write_health({"action": "status"}, snapshot=snap)
    print(
        json.dumps(
            {**snap, "hint": "use --compress-warm --dry-run / --purge-cold / --guard"},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
