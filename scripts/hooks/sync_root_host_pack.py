#!/usr/bin/env python3
"""Project host pack from engine/.qoder to workspace-root .qoder.

- Copies agents / skills / rules / commands into <root>/.qoder/ (source untouched).
- Writes <root>/.qoder/settings.json with guard hook commands rewritten from
  `python .qoder/hooks/...` to `python engine/.qoder/hooks/...` so they run from
  the repository/workspace root.
- Calls engine/scripts/config/mcp_ssot_sync.py to generate .mcp.json + .qoder/mcp.json.

Usage:
  python scripts/hooks/sync_root_host_pack.py [--root <dir>] [--dry-run] [--json]
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
for _s in (sys.stdout, sys.stderr):
    try:
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from pathlib import Path

HERE = Path(__file__).resolve()
REPO = HERE.parents[2]
COPY_DIRS = ("agents", "skills", "rules", "commands")
_SKIP_NAMES = {"__pycache__"}


def _iter_files(src: Path):
    for p in sorted(src.rglob("*")):
        if not p.is_file():
            continue
        if any(part in _SKIP_NAMES for part in p.parts) or p.suffix in {".pyc", ".pyo"}:
            continue
        yield p


def _rewrite_settings(src: Path, root: Path) -> dict:
    if not src.is_file():
        raise SystemExit(f"settings.json 缺失：{src}")
    doc = json.loads(src.read_text(encoding="utf-8"))
    hooks = doc.get("hooks")
    if not isinstance(hooks, dict):
        raise SystemExit(f"settings.json 缺少 hooks 段：{src}")
    out = json.loads(json.dumps(hooks))

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k == "command" and isinstance(v, str):
                    node[k] = v.replace("python .qoder/hooks/", "python engine/.qoder/hooks/")
                else:
                    walk(v)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(out)
    return {"hooks": out}


def _run_mcp(root: Path, dry_run: bool) -> dict:
    script = root / "engine" / "scripts" / "config" / "mcp_ssot_sync.py"
    if not script.is_file():
        return {"ok": False, "error": f"mcp_ssot_sync.py missing: {script}"}
    if dry_run:
        try:
            ssot = json.loads((root / "engine" / "config" / "mcp_ssot.json").read_text(encoding="utf-8"))
            n = len(ssot.get("servers") or {})
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"mcp_ssot unreadable: {exc}"}
        return {"ok": True, "dry_run": True, "servers": n, "targets": [".mcp.json", ".qoder/mcp.json"]}
    cmd = [sys.executable, str(script), "generate", "--root", str(root), "--json"]
    proc = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    if proc.returncode != 0:
        return {"ok": False, "error": (proc.stdout + proc.stderr).strip()[-400:]}
    try:
        data = json.loads(proc.stdout)
    except ValueError:
        return {"ok": False, "error": proc.stdout.strip()[-200:]}
    if dry_run:
        return {"ok": True, "dry_run": True, "servers": data.get("servers"), "targets": [".mcp.json", ".qoder/mcp.json"]}
    return {"ok": True, "servers": data.get("servers"), "written": data.get("written"), "unchanged": data.get("unchanged")}


def sync(root: Path, dry_run: bool) -> dict:
    src_pack = root / "engine" / ".qoder"
    dst_pack = root / ".qoder"
    if not src_pack.is_dir():
        raise SystemExit(f"源宿主包缺失：{src_pack}")
    settings = _rewrite_settings(src_pack / "settings.json", root)
    planned = 0
    copied = 0
    per_dir: dict[str, int] = {}
    for name in COPY_DIRS:
        src_dir = src_pack / name
        if not src_dir.is_dir():
            continue
        n = 0
        for f in _iter_files(src_dir):
            rel = f.relative_to(src_dir)
            n += 1
            planned += 1
            if dry_run:
                continue
            dest = dst_pack / name / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dest)
            copied += 1
        per_dir[name] = n
    settings_path = dst_pack / "settings.json"
    if not dry_run:
        dst_pack.mkdir(parents=True, exist_ok=True)
        tmp = settings_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(settings, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        os.replace(tmp, settings_path)
    hooks_count = sum(len(b.get("hooks") or []) for blocks in settings["hooks"].values() for b in blocks)
    mcp = _run_mcp(root, dry_run)
    return {
        "ok": bool(mcp.get("ok")),
        "root": str(root),
        "source": str(src_pack),
        "dry_run": dry_run,
        "planned_files": planned,
        "copied_files": copied,
        "by_dir": per_dir,
        "settings": str(settings_path),
        "hooks": hooks_count,
        "mcp": mcp,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Project engine/.qoder host pack to workspace root .qoder")
    ap.add_argument("--root", default=str(REPO))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = Path(args.root).expanduser().resolve()
    try:
        result = sync(root, args.dry_run)
    except SystemExit as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2) if args.json else str(exc), file=sys.stderr if not args.json else sys.stdout)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else
          f"[sync_root_host_pack] root={result['root']} files={result['planned_files']} hooks={result['hooks']} mcp={result['mcp'].get('servers')}")
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
