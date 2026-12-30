"""SIQQIS_CORE Survival · Lineage 多地备份 v0.1

问题: data/king_evolution/ 在 .gitignore 里 · lineage.jsonl 作为"皇家族谱"
不随 git 备份。机器毁了就没了。

方案: 双轨备份 · 都 tracked

  Digest 轨   docs/_ancestry/lineage_digest_YYYY-MM-DD.md
              当日新增条目的 human-readable 清单 · git-friendly · 可 grep
              一天一文件 · append-only

  Capsule 轨  data/offspring_capsules/capsule-lineage-<ts>-<hash>.tar.gz
              整段 lineage.jsonl 的压缩包 · 字节级完整还原
              一天一包 · 偏冗余但绝对安全

用法:
  # 两轨都跑
  python scripts/survival/snapshot_lineage.py

  # 只做 digest
  python scripts/survival/snapshot_lineage.py --digest-only

  # 只做 capsule
  python scripts/survival/snapshot_lineage.py --capsule-only

  # 指定日期 (UTC)
  python scripts/survival/snapshot_lineage.py --date 2026-04-19
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import io
import json
import re
import sys
import tarfile
from pathlib import Path
from typing import Any

import sys as _sys
from pathlib import Path as _Path
_ROOT_ENGINE = _Path(__file__).resolve().parents[2]
if str(_ROOT_ENGINE) not in _sys.path:
    _sys.path.insert(0, str(_ROOT_ENGINE))
from utils.storage_roots import get_king_evolution_root as _KER  # P3 拆桥

ROOT = Path(__file__).resolve().parents[2]
LINEAGE_FILE = _KER() / "lineage.jsonl"
ANCESTRY_DIR = ROOT / "docs" / "_ancestry"
CAPSULE_DIR = ROOT / "data" / "offspring_capsules"


def _today_utc() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%d")


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _load_lineage() -> list[dict[str, Any]]:
    if not LINEAGE_FILE.exists():
        return []
    records: list[dict[str, Any]] = []
    for line in LINEAGE_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except Exception:
            continue
    return records


def _filter_by_date(records: list[dict[str, Any]], date_ymd: str) -> list[dict[str, Any]]:
    """筛选 ts 在指定 UTC 日期的条目 (格式: YYYY-MM-DD)"""
    out = []
    for r in records:
        ts = str(r.get("ts", ""))
        if ts.startswith(date_ymd):
            out.append(r)
    return out


def _format_entry_md(rec: dict[str, Any], idx: int) -> str:
    type_ = rec.get("type", "?")
    id_ = rec.get("id") or rec.get("record_id") or "-"
    ts = rec.get("ts", "-")
    posted_by = rec.get("posted_by") or rec.get("agent_id") or "-"
    lines = [
        f"### [{idx:>3}] {type_}  ·  `{id_}`",
        "",
        f"- **ts**: {ts}",
        f"- **posted_by**: `{posted_by}`",
    ]
    # 尝试提炼一些常见字段
    window = rec.get("window")
    if window:
        lines.append(f"- **window**: {window}")
    files_added = rec.get("files_added")
    if files_added:
        lines.append(f"- **files_added** ({len(files_added)}):")
        for f in files_added[:8]:
            lines.append(f"    - `{f}`")
        if len(files_added) > 8:
            lines.append(f"    - … +{len(files_added)-8} more")
    files_modified = rec.get("files_modified")
    if files_modified:
        lines.append(f"- **files_modified** ({len(files_modified)}):")
        for f in files_modified[:6]:
            lines.append(f"    - `{f}`")
        if len(files_modified) > 6:
            lines.append(f"    - … +{len(files_modified)-6} more")
    pending = rec.get("pending_king_decisions") or rec.get("pending_decisions")
    if pending:
        lines.append(f"- **pending_king_decisions**:")
        for p in pending[:6]:
            lines.append(f"    - {p}")
    notes = rec.get("self_notes") or rec.get("notes")
    if notes:
        lines.append(f"- **notes**:")
        for n in notes[:4]:
            lines.append(f"    - {n}")

    # 未提炼的部分打一个 code block · 截断到 1500 字
    raw = json.dumps(rec, ensure_ascii=False, indent=2)
    if len(raw) > 1800:
        raw = raw[:1800] + "\n  ... (truncated)"
    lines.append("")
    lines.append("<details><summary>raw json</summary>")
    lines.append("")
    lines.append("```json")
    lines.append(raw)
    lines.append("```")
    lines.append("")
    lines.append("</details>")
    lines.append("")
    return "\n".join(lines)


def write_digest(date_ymd: str, records_all: list[dict[str, Any]]) -> tuple[Path, int]:
    ANCESTRY_DIR.mkdir(parents=True, exist_ok=True)
    day_records = _filter_by_date(records_all, date_ymd)
    total_rec = len(records_all)
    total_day = len(day_records)

    # 计算当前 lineage.jsonl 的 hash (整文件)
    lineage_hash = "-"
    lineage_bytes = 0
    if LINEAGE_FILE.exists():
        raw = LINEAGE_FILE.read_bytes()
        lineage_hash = hashlib.sha256(raw).hexdigest()[:16]
        lineage_bytes = len(raw)

    # 统计 type 分布 (全部 lineage)
    type_counter: dict[str, int] = {}
    for r in records_all:
        t = r.get("type", "?")
        type_counter[t] = type_counter.get(t, 0) + 1
    top_types = sorted(type_counter.items(), key=lambda kv: -kv[1])[:10]

    # 统计 posted_by 分布 (当日)
    day_by: dict[str, int] = {}
    for r in day_records:
        k = r.get("posted_by") or r.get("agent_id") or "-"
        day_by[k] = day_by.get(k, 0) + 1

    out = [
        f"# SIQQIS_CORE · lineage digest · {date_ymd} (UTC)",
        "",
        f"_生成时间_: `{_now_iso()}`",
        f"_docs/_ancestry/lineage_digest_{date_ymd}.md_",
        "",
        "## 文件指纹 · 当前 `data/king_evolution/lineage.jsonl`",
        "",
        f"- bytes: **{lineage_bytes:,}**",
        f"- sha256_16: `{lineage_hash}`",
        f"- total_records: **{total_rec}**",
        f"- today_records: **{total_day}**",
        "",
        "## 全量 type 分布 (top 10)",
        "",
    ]
    for t, n in top_types:
        pct = (n / max(total_rec, 1)) * 100
        out.append(f"- `{t}` · {n}  ({pct:.1f}%)")
    out.append("")

    out.append("## 当日 posted_by 分布")
    out.append("")
    if day_by:
        for k, n in sorted(day_by.items(), key=lambda kv: -kv[1]):
            out.append(f"- `{k}` · {n}")
    else:
        out.append("_(当日无新记录)_")
    out.append("")

    out.append(f"## 当日条目 · {total_day} 条")
    out.append("")
    if not day_records:
        out.append("_(空)_")
    else:
        for i, rec in enumerate(day_records, 1):
            out.append(_format_entry_md(rec, i))

    out.append("---")
    out.append("")
    out.append(
        "_恢复指南_: 若 `data/king_evolution/lineage.jsonl` 丢失 · "
        "可从任意一天的 `capsule-lineage-*.tar.gz` 解压 · "
        "或从连续的 digest 手工重建关键条目 (raw json 都在折叠区)。"
    )

    path = ANCESTRY_DIR / f"lineage_digest_{date_ymd}.md"
    path.write_text("\n".join(out), encoding="utf-8")
    return path, total_day


def write_capsule(date_ymd: str) -> tuple[Path, int, str] | None:
    if not LINEAGE_FILE.exists():
        return None
    CAPSULE_DIR.mkdir(parents=True, exist_ok=True)
    raw = LINEAGE_FILE.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()[:10]
    ts = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    name = f"capsule-lineage-{ts}-{sha}.tar.gz"
    path = CAPSULE_DIR / name

    manifest = {
        "capsule_id": f"lineage-{ts}-{sha}",
        "capsule_type": "lineage_snapshot",
        "date_utc": date_ymd,
        "generated_at": _now_iso(),
        "source": "data/king_evolution/lineage.jsonl",
        "source_bytes": len(raw),
        "source_sha256_16": sha,
        "restore_hint": (
            "解压后把 lineage.jsonl 放回 data/king_evolution/ 即可恢复。"
            "若与本地版本冲突 · 以日期较新的为准 · 或 concat 后去重 (id)。"
        ),
    }

    with tarfile.open(path, "w:gz") as t:
        # lineage.jsonl
        info1 = tarfile.TarInfo(name="lineage.jsonl")
        info1.size = len(raw)
        info1.mtime = int(_dt.datetime.now(_dt.timezone.utc).timestamp())
        t.addfile(info1, io.BytesIO(raw))
        # manifest
        mbytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
        info2 = tarfile.TarInfo(name="MANIFEST.json")
        info2.size = len(mbytes)
        info2.mtime = info1.mtime
        t.addfile(info2, io.BytesIO(mbytes))

    return path, path.stat().st_size, sha


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Lineage 多地备份 · digest + capsule")
    p.add_argument("--date", default=None, help="YYYY-MM-DD (UTC) · 默认今天")
    p.add_argument("--digest-only", action="store_true")
    p.add_argument("--capsule-only", action="store_true")
    p.add_argument("--quiet", action="store_true")
    args = p.parse_args(argv)

    if args.digest_only and args.capsule_only:
        print("--digest-only 和 --capsule-only 互斥", file=sys.stderr)
        return 2

    date_ymd = args.date or _today_utc()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_ymd):
        print(f"bad date: {date_ymd}", file=sys.stderr)
        return 2

    if not LINEAGE_FILE.exists():
        print(f"lineage.jsonl not found: {LINEAGE_FILE}", file=sys.stderr)
        return 1

    records = _load_lineage()
    results: dict[str, Any] = {
        "date_utc": date_ymd,
        "generated_at": _now_iso(),
        "total_records_in_lineage": len(records),
    }

    if not args.capsule_only:
        path, n_day = write_digest(date_ymd, records)
        results["digest"] = {
            "path": str(path.relative_to(ROOT)),
            "bytes": path.stat().st_size,
            "today_records": n_day,
        }

    if not args.digest_only:
        cap = write_capsule(date_ymd)
        if cap is not None:
            path, size, sha = cap
            results["capsule"] = {
                "path": str(path.relative_to(ROOT)),
                "bytes": size,
                "sha256_16": sha,
            }

    if not args.quiet:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
