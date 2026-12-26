"""List paths counted by check_uncommitted_changes（轻量 SSOT，无 siqqis_core 重依赖）.

SSOT: scripts.governance.uncommitted_changes_core.collect_uncommitted_changes_metrics
与 governance_health_check.check_uncommitted_changes 同源计数。

用法:
  python scripts/governance/inventory_uncommitted_for_governance.py
  python scripts/governance/inventory_uncommitted_for_governance.py --max-ignored 120
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.governance.uncommitted_changes_core import (  # noqa: E402
    collect_uncommitted_changes_metrics,
    load_uncommitted_policy_rules,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="未提交清单（与治理健康检同源计数）")
    parser.add_argument(
        "--max-ignored",
        type=int,
        default=80,
        help="IGNORED 段最多列出的路径数（余下省略）",
    )
    args = parser.parse_args(argv)

    pol = load_uncommitted_policy_rules()
    m = collect_uncommitted_changes_metrics(pol, cwd=ROOT)
    if not m["ok"]:
        print(m.get("message", "git error"), file=sys.stderr)
        return 1

    tracked = sorted(m["tracked_files"])
    ignored = sorted(m["ignored_files"])
    warn = m["warn_threshold"]
    commit_th = m["commit_threshold"]
    status = "fail" if m["count"] > warn else "pass"

    lines_out = [
        "# inventory_uncommitted_for_governance.py",
        "# SSOT: scripts.governance.uncommitted_changes_core.collect_uncommitted_changes_metrics",
        f"# warn_threshold={warn} => latest_check status {status} when count_tracked > {warn}",
        f"# git_commit_due={m['git_commit_due']} when count_tracked >= commit_threshold={commit_th}",
        f"# exclude_patterns: {len(m['exclude_patterns'])} entries (config/governance_policy.json)",
        (
            f"count_tracked={m['count']} threshold_warn={warn} raw_porcelain_lines={m['raw_count']} "
            f"ignored_by_policy={m['ignored_count']} git_commit_due={m['git_commit_due']}"
        ),
        "",
        "TRACKED (counted toward governance uncommitted_changes.count):",
        *tracked,
        "",
        f"IGNORED (policy exclude_patterns; showing up to {args.max_ignored}):",
    ]
    cap = max(0, args.max_ignored)
    if cap == 0:
        lines_out.append("(skipped --max-ignored 0)")
    elif len(ignored) <= cap:
        lines_out.extend(ignored)
    else:
        lines_out.extend(ignored[:cap])
        lines_out.append(f"... ({len(ignored) - cap} more ignored paths omitted)")

    out = ROOT / "data" / "governance" / "uncommitted_inventory.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines_out) + "\n", encoding="utf-8")
    print(out.relative_to(ROOT).as_posix())
    print(
        f"tracked={m['count']} ignored={m['ignored_count']} "
        f"status_vs_warn={status} git_commit_due={m['git_commit_due']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
