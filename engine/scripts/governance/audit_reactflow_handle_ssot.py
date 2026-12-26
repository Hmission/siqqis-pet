# -*- coding: utf-8 -*-
"""
Wave 65-9：React Flow 引脚 Handle SSOT 审计

业务 TS/TSX 禁止：
  - JSX `<Handle`（唯一允许：PinAnchorHandle.tsx）
  - `import { … Handle … } from 'reactflow'`（白名单：PinAnchorHandle、rfInit、rfEdgeComponents）

用法：
  python scripts/governance/audit_reactflow_handle_ssot.py
  python scripts/governance/audit_reactflow_handle_ssot.py --json
"""

from __future__ import annotations

import argparse
import io
import json
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
SRC_ROOT = PROJECT_ROOT / "human_review" / "web_ui" / "src"

ALLOWLIST_JSX_HANDLE = {
    SRC_ROOT / "core" / "components" / "nodes" / "PinAnchorHandle.tsx",
}

ALLOWLIST_IMPORT_HANDLE = {
    SRC_ROOT / "core" / "components" / "nodes" / "PinAnchorHandle.tsx",
    SRC_ROOT / "features" / "canvas-bootstrap" / "rfInit.ts",
    SRC_ROOT / "features" / "canvas-bootstrap" / "rfEdgeComponents.tsx",
}

SKIP_DIR_PARTS = frozenset({"__tests__", "node_modules", ".cache"})

JSX_HANDLE_RE = re.compile(r"<Handle(?:\s|/>|>)")

# import … from 'reactflow' / "reactflow"，块长度上限（含多行解构）
RF_IMPORT_BLOCK_RE = re.compile(
    r"import[\s\S]{0,2000}?from\s+['\"]reactflow['\"]",
    re.MULTILINE,
)


def _resolved(p: Path) -> Path:
    try:
        return p.resolve()
    except OSError:
        return p


def scan_file(path: Path) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    rel = path.relative_to(PROJECT_ROOT)
    text = path.read_text(encoding="utf-8", errors="replace")
    rpath = _resolved(path)

    for m in JSX_HANDLE_RE.finditer(text):
        if rpath not in ALLOWLIST_JSX_HANDLE:
            line = text.count("\n", 0, m.start()) + 1
            out.append((line, f"{rel}:{line}: JSX `<Handle` 仅允许 PinAnchorHandle.tsx（W65-9）"))

    if rpath not in ALLOWLIST_IMPORT_HANDLE:
        for im in RF_IMPORT_BLOCK_RE.finditer(text):
            block = im.group(0)
            if not re.search(r"\bHandle\b", block):
                continue
            start = im.start()
            line = text.count("\n", 0, start) + 1
            out.append(
                (line, f"{rel}:{line}: 禁止从 reactflow 具名 import `Handle`（请用 PinAnchorHandle/PinGroup；W65-9）"),
            )

    return out


def iter_ts_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        if p.suffix not in (".ts", ".tsx"):
            continue
        if any(part in SKIP_DIR_PARTS for part in p.parts):
            continue
        files.append(p)
    return sorted(files)


def main() -> int:
    ap = argparse.ArgumentParser(description="Audit React Flow Handle SSOT (Wave 65-9)")
    ap.add_argument("--json", action="store_true", help="Print JSON report")
    args = ap.parse_args()

    if not SRC_ROOT.is_dir():
        msg = f"missing src root: {SRC_ROOT}"
        if args.json:
            print(json.dumps({"ok": False, "error": msg}, ensure_ascii=False))
        else:
            print(msg, file=sys.stderr)
        return 2

    all_errors: list[str] = []
    for fp in iter_ts_files(SRC_ROOT):
        for _ln, err in scan_file(fp):
            all_errors.append(err)

    all_errors.sort()
    ok = len(all_errors) == 0

    if args.json:
        print(json.dumps({"ok": ok, "violations": all_errors, "count": len(all_errors)}, ensure_ascii=False, indent=2))
    else:
        if ok:
            print(f"audit_reactflow_handle_ssot: OK (0 violations under {SRC_ROOT})")
        else:
            print(f"audit_reactflow_handle_ssot: FAIL ({len(all_errors)} violation(s))", file=sys.stderr)
            for e in all_errors:
                print(e, file=sys.stderr)

    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
