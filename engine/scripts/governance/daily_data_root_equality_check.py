"""冷热双根数据面日检：对 dual-write JSON 做 SHA256 对账，偏斜超 24h 告警。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(_BASE_DIR) not in sys.path:
    sys.path.insert(0, str(_BASE_DIR))

from utils.env_bootstrap import bootstrap as _bootstrap
from utils.storage_roots import dual_write_data_json, get_data_root, get_local_data_root

_bootstrap(verbose=False)

_SKEW_ALERT_SEC = 24 * 3600


def _sha256(path: Path) -> str | None:
    if not path.exists() or not path.is_file():
        return None
    h = hashlib.sha256()
    try:
        with path.open("rb") as fh:
            while True:
                chunk = fh.read(1024 * 1024)
                if not chunk:
                    break
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


def _expand_targets(root: Path, pattern: str) -> list[Path]:
    if any(ch in pattern for ch in "*?[]"):
        return sorted(root.glob(pattern))
    return [root / pattern]


def run_daily_equality_check(
    targets: list[str] | None = None,
    *,
    skew_alert_sec: int = _SKEW_ALERT_SEC,
) -> dict[str, Any]:
    local_root = get_local_data_root()
    nas_root = get_data_root()
    target_patterns = targets or [
        "agent_inbox/system_state.json",
        "governance/kernel_events.jsonl",
        "governance/unknown_unknowns_summary.json",
        "governance/evolution_triage*.json",
    ]

    rows: list[dict[str, Any]] = []
    for pattern in target_patterns:
        local_candidates = _expand_targets(local_root, pattern)
        if any(ch in pattern for ch in "*?[]"):
            rels = [p.relative_to(local_root).as_posix() for p in local_candidates]
        else:
            rels = [pattern]
        if not rels:
            rels = [pattern]

        for rel in rels:
            local_path = local_root / rel
            nas_path = nas_root / rel
            local_exists = local_path.exists()
            nas_exists = nas_path.exists()
            local_mtime = local_path.stat().st_mtime if local_exists else None
            nas_mtime = nas_path.stat().st_mtime if nas_exists else None
            mtime_skew_sec = None
            if local_mtime is not None and nas_mtime is not None:
                mtime_skew_sec = int(abs(local_mtime - nas_mtime))

            local_size = local_path.stat().st_size if local_exists else None
            nas_size = nas_path.stat().st_size if nas_exists else None
            size_match = local_size == nas_size if local_size is not None and nas_size is not None else None

            local_sha = _sha256(local_path)
            nas_sha = _sha256(nas_path)
            hash_match = local_sha == nas_sha if local_sha is not None and nas_sha is not None else None

            rows.append(
                {
                    "relative_path": rel,
                    "local_exists": local_exists,
                    "nas_exists": nas_exists,
                    "local_mtime": local_mtime,
                    "nas_mtime": nas_mtime,
                    "mtime_skew_sec": mtime_skew_sec,
                    "local_size": local_size,
                    "nas_size": nas_size,
                    "size_match": size_match,
                    "hash_match": hash_match,
                    "status": (
                        "drift"
                        if (
                            (mtime_skew_sec is not None and mtime_skew_sec > skew_alert_sec)
                            or size_match is False
                            or hash_match is False
                        )
                        else "ok"
                    ),
                }
            )

    drifts = [r for r in rows if r.get("status") == "drift"]
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "local_root": str(local_root),
        "nas_root": str(nas_root),
        "skew_alert_sec": int(skew_alert_sec),
        "targets": target_patterns,
        "rows": rows,
        "summary": {
            "total": len(rows),
            "drift_count": len(drifts),
            "ok_count": len(rows) - len(drifts),
        },
    }

    day_tag = datetime.now(timezone.utc).strftime("%Y%m%d")
    rel_report = f"_governance/daily_equality_check_{day_tag}.json"
    dual_write_data_json(rel_report, json.dumps(report, ensure_ascii=False, indent=2))

    if drifts:
        try:
            from scripts.agent.agent_inbox_utils import write_message

            write_message(
                source="daily_data_root_equality_check",
                title="DATA_ROOT 双根等式漂移告警",
                body=(
                    f"发现 {len(drifts)} 条漂移，最大 mtime_skew="
                    f"{max((d.get('mtime_skew_sec') or 0) for d in drifts)}s。"
                    f"报告: data/{rel_report}"
                ),
                priority="high",
                action_required="investigate",
                dedup_key=f"daily_data_root_equality_check:{day_tag}",
            )
        except Exception:
            pass

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Daily local/NAS data-root equality checker")
    parser.add_argument("--target", action="append", default=[], help="relative path or glob under data/")
    parser.add_argument("--skew-alert-sec", type=int, default=_SKEW_ALERT_SEC)
    args = parser.parse_args()

    report = run_daily_equality_check(args.target or None, skew_alert_sec=int(args.skew_alert_sec))
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
