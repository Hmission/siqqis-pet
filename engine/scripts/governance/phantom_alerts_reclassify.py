"""一次性重审 logs/governance/phantom_write_alerts.jsonl —— 区分 "真 C9b race" 与
"Windows text-mode 假警"（详细诊断见 SESSION_TECH_DEBT_LEDGER §12.3 / PSEUDO_STABILITY_GOVERNANCE_SSOT §3.2 v1.4）。

判定准则：
  - 第七班 binary-mode 修复部署时刻前（`TEXTMODE_FIX_CUTOFF`）的 `verified=false` 条目
    强烈怀疑为 text-mode bug 假警 → 加 `legacy_textmode_bug_suspect=true`、`reclassified_at`、`reclassified_by`
  - 修复时刻之后的条目（如仍 verified=false）才算**真 C9b race 候选**，保留原样
  - 脚本**就地覆盖原文件**（binary-mode），并输出统计表到 stdout

设计权衡：
  - 为什么不彻底删除假警条目？因为它们是**宝贵的历史诊断素材**——留着带 `legacy_*` 标签可供后续
    探针研发、告警可信度复盘使用（L12-04：探针告警可信度必须定期复盘）
  - 为什么用就地覆盖而非副本？因为 blind_spot_probe 读的是同一文件，不想维护两条读路径

用法：
    python scripts/governance/phantom_alerts_reclassify.py [--dry-run]

输出：
    {"total": N, "legacy_flagged": K, "still_suspect": N-K, ...}

见 SESSION_TECH_DEBT_LEDGER §13（第八班战二）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
PHANTOM_LOG = PROJECT_ROOT / "logs" / "governance" / "phantom_write_alerts.jsonl"

TEXTMODE_FIX_CUTOFF = "2026-04-17T16:19:00Z"
"""第七班 binary-mode fix 部署时刻（UTC ISO8601）。之前的 verified=false 条目强烈怀疑为假警。"""

RECLASSIFIED_BY = "scripts/governance/phantom_alerts_reclassify.py@win-0aed8cde-eighth"


def _parse_iso_utc(s: str) -> datetime:
    s = (s or "").strip().replace("Z", "+00:00")
    return datetime.fromisoformat(s)


def reclassify(dry_run: bool = False) -> dict:
    if not PHANTOM_LOG.exists():
        return {"status": "no_log", "path": str(PHANTOM_LOG), "total": 0}

    raw = PHANTOM_LOG.read_text(encoding="utf-8").splitlines()
    cutoff = _parse_iso_utc(TEXTMODE_FIX_CUTOFF)

    legacy_flagged = 0
    still_suspect = 0
    already_tagged = 0
    bad_rows = 0
    cat_counter: Counter = Counter()
    out_lines: list[str] = []

    for line in raw:
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except Exception:
            out_lines.append(line)
            bad_rows += 1
            continue

        cat_counter[rec.get("category", "<none>")] += 1

        if rec.get("legacy_textmode_bug_suspect") is True:
            already_tagged += 1
            out_lines.append(json.dumps(rec, ensure_ascii=False))
            continue

        at = rec.get("at", "")
        verified = rec.get("verified", None)
        try:
            at_dt = _parse_iso_utc(at)
        except Exception:
            out_lines.append(line)
            bad_rows += 1
            continue

        if verified is False and at_dt < cutoff:
            rec["legacy_textmode_bug_suspect"] = True
            rec["reclassified_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            rec["reclassified_by"] = RECLASSIFIED_BY
            rec["reclassified_reason"] = (
                "pre-binary-mode-fix entry; likely Windows text-mode \\n->\\r\\n sha mismatch, "
                "not true race overwrite. See PSEUDO_STABILITY_GOVERNANCE_SSOT §3.2 v1.4"
            )
            legacy_flagged += 1
        else:
            still_suspect += 1

        out_lines.append(json.dumps(rec, ensure_ascii=False))

    summary = {
        "status": "dry_run" if dry_run else "applied",
        "path": str(PHANTOM_LOG),
        "total": len(out_lines),
        "legacy_flagged": legacy_flagged,
        "still_suspect_true_c9b": still_suspect,
        "already_tagged": already_tagged,
        "bad_rows": bad_rows,
        "cutoff": TEXTMODE_FIX_CUTOFF,
        "category_histogram": dict(cat_counter),
    }

    if not dry_run and (legacy_flagged or already_tagged != len(raw)):
        payload = "\n".join(out_lines) + "\n"
        bin_flag = getattr(os, "O_BINARY", 0)
        fh = os.open(str(PHANTOM_LOG), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | bin_flag, 0o644)
        try:
            os.write(fh, payload.encode("utf-8"))
            try:
                os.fsync(fh)
            except OSError:
                pass
        finally:
            os.close(fh)

    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description="重审 phantom_write_alerts.jsonl，标记 text-mode 假警")
    ap.add_argument("--dry-run", action="store_true", help="仅统计、不修改文件")
    args = ap.parse_args()

    summary = reclassify(dry_run=args.dry_run)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
