#!/usr/bin/env python3
"""MCP SSOT → host config generator.

SSOT: engine/config/mcp_ssot.json#servers
Outputs (default repo root):
  .mcp.json
  .qoder/mcp.json

Usage:
  python engine/scripts/config/mcp_ssot_sync.py generate [--root <dir>] [--json]
  python engine/scripts/config/mcp_ssot_sync.py check    [--root <dir>] [--json]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
for _s in (sys.stdout, sys.stderr):
    try:
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from pathlib import Path

HERE = Path(__file__).resolve()
SSOT = HERE.parents[2] / "config" / "mcp_ssot.json"
_DEFAULT_ROOT = HERE.parents[3] if (HERE.parents[3] / "engine").is_dir() else HERE.parents[2]

_PASS_KEYS = ("type", "command", "args", "env", "url", "headers", "transport")


def _resolve_root(explicit: str | None) -> Path:
    return Path(explicit).expanduser().resolve() if explicit else _DEFAULT_ROOT.resolve()


def load_servers(ssot_path: Path = SSOT) -> dict:
    doc = json.loads(ssot_path.read_text(encoding="utf-8"))
    servers = doc.get("servers")
    if not isinstance(servers, dict) or not servers:
        raise SystemExit(f"mcp_ssot 缺少非空 servers：{ssot_path}")
    out: dict = {}
    for name, meta in servers.items():
        if not isinstance(meta, dict) or not meta.get("command") and not meta.get("url"):
            raise SystemExit(f"mcp_ssot 条目缺少 command/url：{name}")
        entry = {k: meta[k] for k in _PASS_KEYS if k in meta}
        entry.setdefault("type", "stdio")
        out[str(name)] = entry
    return out


def build_payload(ssot_path: Path = SSOT) -> dict:
    return {"mcpServers": load_servers(ssot_path)}


def target_files(root: Path) -> list[tuple[Path, str]]:
    return [
        (root / ".mcp.json", ".mcp.json"),
        (root / ".qoder" / "mcp.json", ".qoder/mcp.json"),
    ]


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _existing_servers(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None
    if not isinstance(doc, dict):
        return None
    servers = doc.get("mcpServers")
    return servers if isinstance(servers, dict) else None


def cmd_generate(root: Path, as_json: bool) -> int:
    payload = build_payload()
    written, unchanged = [], []
    for path, rel in target_files(root):
        text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
        if path.is_file() and path.read_text(encoding="utf-8", errors="replace") == text:
            unchanged.append(rel)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(text, encoding="utf-8", newline="\n")
        os.replace(tmp, path)
        written.append(rel)
    result = {"ok": True, "root": str(root), "servers": len(payload["mcpServers"]), "written": written, "unchanged": unchanged}
    print(json.dumps(result, ensure_ascii=False, indent=2) if as_json else
          f"[mcp_ssot_sync] servers={result['servers']} written={written} unchanged={unchanged}")
    return 0


def cmd_check(root: Path, as_json: bool) -> int:
    expected = load_servers()
    mismatches = []
    for path, rel in target_files(root):
        actual = _existing_servers(path)
        if actual is None:
            mismatches.append(f"{rel}: missing or unreadable")
        elif _canon(actual) != _canon(expected):
            mismatches.append(f"{rel}: mcpServers differs from SSOT")
    result = {"ok": not mismatches, "root": str(root), "servers": len(expected), "mismatches": mismatches}
    print(json.dumps(result, ensure_ascii=False, indent=2) if as_json else
          ("[mcp_ssot_sync] ok" if result["ok"] else "[mcp_ssot_sync] FAIL " + "; ".join(mismatches)))
    return 0 if result["ok"] else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="sync MCP SSOT to host config files")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("generate", "check"):
        p = sub.add_parser(name)
        p.add_argument("--root", default=None)
        p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = _resolve_root(args.root)
    return cmd_generate(root, args.json) if args.cmd == "generate" else cmd_check(root, args.json)


if __name__ == "__main__":
    raise SystemExit(main())
