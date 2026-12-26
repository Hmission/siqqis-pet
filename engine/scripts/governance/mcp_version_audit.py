#!/usr/bin/env python
"""W3b MCP/插件供应链审计（只读）。

复用 config/mcp_ssot.json 与 mcp_ssot_sync.py，不造第二套清单。
输出：版本钉扎状态、重复包、插件启用/安装/版本重复、同步检查结果。
默认只报告；--fail-on-unpinned 时存在未钉扎 server 则 exit 1。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SSOT = ROOT / "config" / "mcp_ssot.json"
DEFAULT_USER_SETTINGS = Path("C:/Users/<USER>/.qoder-cn/settings.json")
DEFAULT_INSTALLED = Path("C:/Users/<USER>/.qoder-cn/plugins/installed_plugins_v2.json")
DEFAULT_REPORT = ROOT / "data" / "governance" / "mcp_inventory.json"

try:
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def _load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _package_from_args(args) -> tuple[str, str]:
    for token in args or []:
        text = str(token or "").strip()
        if not text or text.startswith("-"):
            continue
        if text.startswith("@"):
            body = text[1:]
            if "@" in body:
                name, version = body.rsplit("@", 1)
                return "@" + name, version
            return "@" + body, ""
        if "@" in text:
            name, version = text.rsplit("@", 1)
            return name, version
        return text, ""
    return "", ""


def audit_servers(ssot: dict) -> dict:
    servers = ssot.get("servers") or {}
    unpinned = []
    pinned = []
    remote = []
    packages: dict[str, list[str]] = {}
    for name, spec in servers.items():
        command = str(spec.get("command") or "")
        if spec.get("url") or command not in ("npx", ""):
            remote.append({"server": name, "command": command or None, "url": spec.get("url")})
            continue
        package, version = _package_from_args(spec.get("args") or [])
        if not package:
            remote.append({"server": name, "command": command, "url": spec.get("url")})
            continue
        packages.setdefault(package, []).append(name)
        item = {"server": name, "package": package, "version": version or "(none)"}
        if not version or version.lower() == "latest":
            unpinned.append(item)
        else:
            pinned.append(item)
    duplicates = [
        {"package": package, "servers": names}
        for package, names in sorted(packages.items()) if len(names) > 1
    ]
    return {
        "servers": len(servers),
        "unpinned": unpinned,
        "pinned": pinned,
        "remote": remote,
        "duplicates": duplicates,
    }


def audit_plugins(user_settings: dict, installed: dict) -> dict:
    enabled = {key for key, value in (user_settings.get("enabledPlugins") or {}).items() if value}
    records = installed.get("plugins") or {}
    versions = {}
    duplicate_records = {}
    for plugin_id, items in records.items():
        items = items if isinstance(items, list) else [items]
        versions[plugin_id] = sorted({str(item.get("version") or "") for item in items if isinstance(item, dict)} - {""})
        if len(items) > 1:
            duplicate_records[plugin_id] = [
                {"version": item.get("version"), "scope": item.get("scope"),
                 "installPath": item.get("installPath")}
                for item in items if isinstance(item, dict)
            ]
    installed_ids = set(versions)
    return {
        "enabled": len(enabled),
        "installed": len(installed_ids),
        "enabled_not_installed": sorted(enabled - installed_ids),
        "installed_not_enabled": sorted(installed_ids - enabled),
        "duplicate_records": duplicate_records,
        "versions": {key: versions[key] for key in sorted(versions)},
    }


def _sync_check() -> dict:
    try:
        r = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "config" / "mcp_ssot_sync.py"), "check"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        tail = (r.stdout or r.stderr or "").strip().splitlines()[-1:]
        return {"ok": r.returncode == 0, "rc": r.returncode, "message": tail[0] if tail else ""}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def build_report(ssot_path: Path, user_settings_path: Path, installed_path: Path,
                 *, skip_sync: bool = False) -> dict:
    ssot = _load(ssot_path)
    servers = audit_servers(ssot)
    plugins = audit_plugins(_load(user_settings_path), _load(installed_path))
    sync = {"ok": None, "skipped": True} if skip_sync else _sync_check()
    findings = []
    if servers["unpinned"]:
        findings.append(f"{len(servers['unpinned'])} MCP server(s) 未钉扎版本")
    if servers["duplicates"]:
        findings.append(f"{len(servers['duplicates'])} 个包被多个 server 重复引用")
    if plugins["enabled_not_installed"]:
        findings.append(f"{len(plugins['enabled_not_installed'])} 个启用插件未安装")
    if plugins["duplicate_records"]:
        findings.append(f"{len(plugins['duplicate_records'])} 个插件存在多份安装记录")
    if sync.get("ok") is False:
        findings.append("MCP SSOT 同步检查失败")
    return {
        "schema": "mcp_inventory.v1",
        "ssot": str(ssot_path),
        "servers": servers,
        "plugins": plugins,
        "sync": sync,
        "findings": findings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="MCP/插件供应链审计")
    ap.add_argument("--ssot", default=str(DEFAULT_SSOT))
    ap.add_argument("--user-settings", default=str(DEFAULT_USER_SETTINGS))
    ap.add_argument("--installed-plugins", default=str(DEFAULT_INSTALLED))
    ap.add_argument("--skip-sync", action="store_true")
    ap.add_argument("--fail-on-unpinned", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--report", default=str(DEFAULT_REPORT))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    report = build_report(
        Path(args.ssot), Path(args.user_settings), Path(args.installed_plugins),
        skip_sync=args.skip_sync,
    )
    if args.write:
        try:
            path = Path(args.report)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(path)
        except Exception as exc:
            print(f"[mcp-audit] report write failed: {exc}", file=sys.stderr)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        s = report["servers"]
        p = report["plugins"]
        print(f"[mcp-audit] servers={s['servers']} unpinned={len(s['unpinned'])} "
              f"pinned={len(s['pinned'])} remote={len(s['remote'])} "
              f"duplicate_pkgs={len(s['duplicates'])}")
        print(f"  plugins enabled={p['enabled']} installed={p['installed']} "
              f"enabled_not_installed={len(p['enabled_not_installed'])} "
              f"duplicate_records={len(p['duplicate_records'])}")
        print(f"  sync={report['sync']}")
        for finding in report["findings"]:
            print(f"  - {finding}")
        if s["unpinned"]:
            print("  unpinned list:")
            for item in s["unpinned"][:20]:
                print(f"    {item['server']}: {item['package']}@{item['version']}")
    if args.fail_on_unpinned and report["servers"]["unpinned"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())