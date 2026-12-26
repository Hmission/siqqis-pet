"""
workspace_growth_scanner.py — 工作区生长感知引擎（v0.1）

定位：
- 把未提交变更从“数量惩罚”升级为“生长 / 代谢 / 污染”分型
- 输出结构化 ledger，供 dev_kickoff 与 governance_health_check 消费
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

BASE_DIR = Path(__file__).resolve().parents[2]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

LEDGER_PATH = BASE_DIR / "data" / "governance" / "workspace_growth_ledger.json"

RUNTIME_PATTERNS = (
    "data/_governance/**",
    "data/firewall/**",
    "data/archive/**",
    "data/session_runtime/**",
    "docs/_cursor_session/**",
    "logs/**",
    "reports/**",
)

POLLUTION_PATTERNS = (
    "*.tmp",
    "*.temp",
    "*~",
    "*.bak",
    "*.swp",
    ".env",
    ".env.*",
    "*credentials*.json",
    "*secret*.json",
    "*.pem",
    "*.key",
    "data/tmp_*.json",
    "scripts/*_tmp.py",
)

KNOWN_ROOTS = (
    "api/",
    "services/",
    "human_review/",
    "workflow_studio/",
    "scripts/",
    "tests/",
    "docs/",
    "data/",
    "siqqis_core/",
    "config/",
    ".cursor/",
    ".github/",
    "database/",
    "utils/",
    "archive/",
    "editing_center/",
    "settings_center/",
    "courses/",
    "creative/",
    ".qoder/",
    "api_gateway_data/",
    "nginx/",
    "daemon/",
    "middleware/",
    "observability/",
    "king_console/",
    "digital_teacher/",
    "dispatch/",
    "pipeline/",
    "assistants/",
    "quality_control/",
    "video_center/",
    "dashboard_center/",
    "operations/",
    "optimization/",
    "tools/",
    "site/",
    "sdk/",
    "schema/",
    "models/",
    "ab_tests/",
    "contracts/",
    "core/",
    "events/",
)


def _norm(path: str) -> str:
    return (path or "").replace("\\", "/").strip()


def _match_any(path: str, patterns: Iterable[str]) -> bool:
    p = _norm(path)
    return any(fnmatch.fnmatch(p, pat) for pat in patterns)


def _parse_porcelain_line(line: str) -> Dict[str, str]:
    raw = line.rstrip("\n")
    status = raw[:2] if len(raw) >= 2 else "??"
    path_part = raw[3:].strip() if len(raw) >= 4 else raw.strip()
    path = path_part.split(" -> ")[-1].strip()
    return {"status": status, "path": _norm(path)}


def _git_status_entries() -> List[Dict[str, str]]:
    r = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=str(BASE_DIR),
        capture_output=True,
        text=True,
        timeout=10,
        creationflags=_NO_WINDOW, encoding="utf-8", errors="replace",
    )
    lines = [ln for ln in (r.stdout or "").splitlines() if ln.strip()]
    return [_parse_porcelain_line(ln) for ln in lines]


def _load_owner_claims() -> List[Dict[str, Any]]:
    try:
        from scripts.governance.agent_owner_registry import list_active_owners
    except Exception:
        return []
    claims = []
    for marker in list_active_owners(include_expired=False):
        owner = str(marker.get("agent_id", "")).strip()
        for p in marker.get("paths_i_own", []) or []:
            claims.append(
                {
                    "owner": owner or "unknown",
                    "claim_path": _norm(str(p)),
                    "task_label": str(marker.get("task_label", "")),
                }
            )
    return claims


def _resolve_owner(path: str, claims: List[Dict[str, Any]]) -> Optional[str]:
    p = _norm(path)
    for c in claims:
        cp = c["claim_path"]
        if not cp:
            continue
        if cp.endswith("/") and p.startswith(cp):
            return c["owner"]
        if p == cp or p.startswith(cp + "/"):
            return c["owner"]
    return None


def _domain(path: str) -> str:
    p = _norm(path)
    if "/" not in p:
        return "root"
    return p.split("/", 1)[0]


def _path_age_hours(path: str) -> Optional[float]:
    fp = BASE_DIR / path
    if not fp.exists():
        return None
    try:
        return round((time.time() - fp.stat().st_mtime) / 3600, 2)
    except OSError:
        return None


def classify_workspace_growth(entries: List[Dict[str, str]]) -> Dict[str, Any]:
    claims = _load_owner_claims()
    bucket_items: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    by_owner: Counter[str] = Counter()
    by_domain: Counter[str] = Counter()
    oldest_unowned = 0.0

    for row in entries:
        path = row["path"]
        status = row["status"]
        owner = _resolve_owner(path, claims)
        domain = _domain(path)
        by_domain.update([domain])
        age = _path_age_hours(path)

        if _match_any(path, POLLUTION_PATTERNS):
            kind = "contamination"
        elif _match_any(path, RUNTIME_PATTERNS):
            kind = "runtime_metabolism"
        elif not any(path.startswith(root) for root in KNOWN_ROOTS):
            kind = "contamination" if status.startswith("??") else "needs_owner"
        elif owner:
            kind = "healthy_growth"
        else:
            kind = "needs_owner"

        if owner:
            by_owner.update([owner])
        if kind == "needs_owner" and age is not None:
            oldest_unowned = max(oldest_unowned, age)

        bucket_items[kind].append(
            {
                "path": path,
                "status": status,
                "owner": owner or "unknown",
                "domain": domain,
                "age_hours": age,
            }
        )

    contamination_count = len(bucket_items["contamination"])
    needs_owner_count = len(bucket_items["needs_owner"])
    if contamination_count > 0:
        action_hint = "先隔离污染，再继续主线"
    elif needs_owner_count > 0:
        action_hint = "先补归属与收口方式，再推进提交"
    else:
        action_hint = "健康生长，可按主线推进"

    return {
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "total_changes": len(entries),
        "healthy_growth_count": len(bucket_items["healthy_growth"]),
        "needs_owner_count": needs_owner_count,
        "runtime_metabolism_count": len(bucket_items["runtime_metabolism"]),
        "contamination_count": contamination_count,
        "oldest_unowned_hours": round(oldest_unowned, 2),
        "by_owner": dict(by_owner),
        "by_domain": dict(by_domain),
        "action_hint": action_hint,
        "examples": {
            "healthy_growth": bucket_items["healthy_growth"][:8],
            "needs_owner": bucket_items["needs_owner"][:8],
            "runtime_metabolism": bucket_items["runtime_metabolism"][:8],
            "contamination": bucket_items["contamination"][:8],
        },
    }


def scan_workspace_growth(write_ledger: bool = True) -> Dict[str, Any]:
    entries = _git_status_entries()
    result = classify_workspace_growth(entries)
    if write_ledger:
        LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
        LEDGER_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="工作区生长分型扫描")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--no-write", action="store_true", help="不写 ledger 文件")
    args = parser.parse_args()

    result = scan_workspace_growth(write_ledger=not args.no_write)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(
            f"changes={result['total_changes']} "
            f"healthy={result['healthy_growth_count']} "
            f"needs_owner={result['needs_owner_count']} "
            f"runtime={result['runtime_metabolism_count']} "
            f"contamination={result['contamination_count']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
