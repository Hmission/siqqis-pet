"""siqqis payload audit — hard gate before any release artifact ships.

Scans a staging directory (or the live payload) for three classes of leaks:
  1. private paths      (.qoder / .cursor / runtime data / logs / secrets)  → HARD FAIL
  2. forbidden brand tokens + mother-repo references (see brand contract)   → SOFT WARN
  3. secret markers     (API keys, tokens, passwords in shipped content)    → SOFT WARN

Rationale (matches scan_purity.py design): the user-facing surface must carry
zero forbidden brand tokens, but engine-internal source may mention history.
Token spellings are assembled from fragments so this script never flags itself.

Any private-path hit => exit 1 (refuse to ship).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

# ── 1. private paths that must never appear in the payload (HARD FAIL) ─
PRIVATE_PATH_PATTERNS = [
    r"\.qoder/",
    r"\.cursor/",
    r"engine/data/(agent_inbox|\.locks|chain_logs|context_cache|cognitive_distill|debug_|dispatch|execution|family_|gateway|governance|guardian|homecoming|kal_inner_life|king_evolution|logs|memory_bus|metrics|offspring|prompt_assembly|runtime|session|task_graph|thinking_framework|vectors|workflows)",
    r"engine/logs/",
    r"engine/_hot_data/",
    r"\.env(?!.*\.example)",
]

# ── 2. forbidden brand tokens / mother-repo references (SOFT WARN) ─────
_B1 = "dawang" + "shan"
_B2 = "ai" + "os"
_B3 = "\u5927\u738b\u5c71"
CODENAME_PATTERNS = [
    rf"\b{_B2}\b",
    r"\bOneTakeMVP\b",
    rf"\b{_B1}\b",
    r"F:[/\\]" + _B2,
    r"C:[/\\]Users[/\\]90897",
    r"mother[-_ ]repo",
    _B3,
]

# ── 3. secret markers in shipped content (SOFT WARN) ───────────────────
SECRET_PATTERNS = [
    r"(api[_-]?key|token|password|secret)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{16,}",
    r"Bearer\s+[A-Za-z0-9_\-\.]{20,}",
]

# files we skip content-scanning (binary / huge / vendored)
SKIP_CONTENT_SUFFIX = {".png", ".jpg", ".jpeg", ".gif", ".zip", ".gz", ".pyc", ".woff", ".woff2", ".ttf", ".ico"}
SKIP_CONTENT_NAMES = {"three.module.js", "OrbitControls.js", "CSS2DRenderer.js"}
MAX_CONTENT_SCAN_BYTES = 512 * 1024


def _compile(patterns):
    return [re.compile(p, re.IGNORECASE) for p in patterns]


PRIVATE_RE = _compile(PRIVATE_PATH_PATTERNS)
CODENAME_RE = _compile(CODENAME_PATTERNS)
SECRET_RE = _compile(SECRET_PATTERNS)


def scan_paths(rel: Path) -> list[str]:
    hits = []
    s = rel.as_posix()
    for rx in PRIVATE_RE:
        if rx.search(s):
            hits.append(f"private path: {s}")
    return hits


def scan_content(path: Path, rel: Path) -> tuple[list[str], list[str]]:
    """Returns (codename_hits, secret_hits) — both soft warnings."""
    if path.suffix.lower() in SKIP_CONTENT_SUFFIX or path.name in SKIP_CONTENT_NAMES:
        return [], []
    try:
        if path.stat().st_size > MAX_CONTENT_SCAN_BYTES:
            return [], []
        text = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        return [], []
    code_hits, sec_hits = [], []
    for rx in CODENAME_RE:
        m = rx.search(text)
        if m:
            code_hits.append(f"codename '{m.group(0)}' in {rel.as_posix()}")
            break
    for rx in SECRET_RE:
        m = rx.search(text)
        if m:
            sec_hits.append(f"secret marker in {rel.as_posix()}")
            break
    return code_hits, sec_hits


def audit(root: Path) -> tuple[list[str], list[str], list[str], int]:
    hard, soft_code, soft_secret = [], [], []
    count = 0
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        count += 1
        hard.extend(scan_paths(rel))
        code_hits, sec_hits = scan_content(path, rel)
        soft_code.extend(code_hits)
        soft_secret.extend(sec_hits)
    return hard, soft_code, soft_secret, count


def main() -> int:
    parser = argparse.ArgumentParser(description="siqqis payload audit gate")
    parser.add_argument("--root", required=True, help="staging or payload directory to audit")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--strict", action="store_true", help="also fail on codename/secret warnings")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"audit: root not a directory: {root}", file=sys.stderr)
        return 2

    hard, soft_code, soft_secret, count = audit(root)
    ok = not hard and (not args.strict or not (soft_code or soft_secret))

    if args.json:
        print(json.dumps({
            "ok": ok,
            "files": count,
            "hard_fail": hard,
            "codename_warn": soft_code,
            "secret_warn": soft_secret,
        }, ensure_ascii=False, indent=2))
    else:
        print(f"audit: {count} files scanned")
        if hard:
            print(f"audit: {len(hard)} PRIVATE-PATH LEAK(S) — refuse to ship:")
            for h in hard[:40]:
                print(f"  - {h}")
            if len(hard) > 40:
                print(f"  ... and {len(hard) - 40} more")
        else:
            print("audit: no private-path leaks")
        if soft_code or soft_secret:
            print(f"audit: {len(soft_code)} codename + {len(soft_secret)} secret marker(s) — manual review (engine-internal refs allowed)")
            for h in (soft_code + soft_secret)[:10]:
                print(f"  - {h}")
        if ok:
            print("audit: PASS")
        else:
            print("audit: FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())