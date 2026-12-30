#!/usr/bin/env python3
"""Operational CLI for the siqqis single release package: verify / repair / reset-state / smoke-test.

Contract: docs/ai/OPERATIONS_CLI_CONTRACT.md
No network, no service binding; all commands are safe to run from an installed target or the repo root.
"""

from __future__ import annotations

import argparse
import json
import os
import re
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

REPO = Path(__file__).resolve().parents[1]

REQUIRED_FILES = [
    "launch.py",
    "AGENTS.md",
    "siqqis.plugin.json",
    "package.json",
    "apps/pet/main.js",
    "apps/pet/public/index.html",
    "engine/siqqis_core/src/siqqis_core/api/serve.py",
    "engine/siqqis_core/src/siqqis_core/api/siqqis_core_router.py",
    "engine/scripts/ops/siqqis_core_supervisor.py",
    "engine/scripts/siqqis_core_experience_init.py",
    "engine/config/hook_settings_manifest.json",
    "engine/config/mcp_ssot.json",
    "engine/siqqis_core_manifest/profiles.json",
    "engine/data/agent_profiles.json",
    "engine/.qoder/settings.json",
    "scripts/verify_engine.py",
]

JSON_FILES = [
    "siqqis.plugin.json",
    "package.json",
    "engine/config/hook_settings_manifest.json",
    "engine/config/mcp_ssot.json",
    "engine/siqqis_core_manifest/profiles.json",
]

RUNTIME_DIRS = [
    "engine/data/runtime",
    "engine/data/session_runtime",
    "engine/data/session_context",
    "engine/data/context_cache",
    "engine/_hot_data",
    "engine/logs",
    "logs",
]

PROTECTED_PATHS = [
    "engine/data/chat",
    "engine/data/agent_memory",
    "engine/data/model_config.json",
    "engine/data/firewall",
    "engine/data/*.db*",
    "engine/config",
    "AGENTS.md",
    "ONBOARDING_PROFILE.json",
]

_HOOK_REF_RE = re.compile(r"\.qoder/hooks/([A-Za-z0-9_\-]+\.py)")


def _resolve_root(explicit: str | None) -> Path:
    return Path(explicit).expanduser().resolve() if explicit else REPO.resolve()


def _check_files(root: Path) -> dict:
    missing = [rel for rel in REQUIRED_FILES if not (root / rel).is_file()]
    return {"name": "required_files", "ok": not missing, "detail": ("missing: " + ", ".join(missing[:8])) if missing else f"{len(REQUIRED_FILES)} files present"}


def _check_json(root: Path) -> dict:
    bad = []
    for rel in JSON_FILES:
        p = root / rel
        if not p.is_file():
            bad.append(f"{rel}: missing")
            continue
        try:
            json.loads(p.read_text(encoding="utf-8"))
        except ValueError as exc:
            bad.append(f"{rel}: {exc}")
    return {"name": "json_configs", "ok": not bad, "detail": "; ".join(bad[:5]) if bad else f"{len(JSON_FILES)} json ok"}


def _check_host_pack(root: Path) -> dict:
    settings = root / "engine" / ".qoder" / "settings.json"
    hooks_dir = root / "engine" / ".qoder" / "hooks"
    if not settings.is_file() or not hooks_dir.is_dir():
        return {"name": "host_pack", "ok": False, "detail": "engine/.qoder/settings.json or hooks missing"}
    try:
        doc = json.loads(settings.read_text(encoding="utf-8"))
    except ValueError as exc:
        return {"name": "host_pack", "ok": False, "detail": f"settings.json invalid: {exc}"}
    refs: set[str] = set()
    for blocks in (doc.get("hooks") or {}).values():
        for block in blocks:
            for item in block.get("hooks") or []:
                cmd = str(item.get("command", ""))
                refs.update(_HOOK_REF_RE.findall(cmd))
                if "_qoder_batch.py" in cmd:
                    tail = cmd.split("--budget", 1)[-1].split()[1:]
                    refs.update(t for t in tail if t.endswith(".py"))
    missing = sorted(r for r in refs if not (hooks_dir / r).is_file())
    return {"name": "host_pack", "ok": not missing, "detail": ("missing hooks: " + ", ".join(missing[:6])) if missing else f"{len(refs)} hook refs ok"}


def _run_py(root: Path, script_rel: str, args: list[str], timeout: int = 120, env_extra: dict | None = None) -> dict:
    script = root / script_rel
    if not script.is_file():
        return {"ok": False, "rc": -2, "detail": f"missing script: {script_rel}"}
    env = os.environ.copy()
    env.update(env_extra or {})
    try:
        r = subprocess.run(
            [sys.executable, str(script), *args], cwd=str(root), env=env,
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
        )
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "rc": -1, "detail": f"{type(exc).__name__}: {exc}"}
    tail = ((r.stdout or "") + "\n" + (r.stderr or "")).strip().splitlines()
    return {"ok": r.returncode == 0, "rc": r.returncode, "detail": tail[-1] if tail else "", "stdout": r.stdout or "", "stderr": r.stderr or ""}


_CORE_CHECK_CODE = (
    "import json, sys\n"
    "root = sys.argv[1]\n"
    "sys.path[:0] = [root + '/engine', root + '/engine/siqqis_core/src']\n"
    "try:\n"
    "    from siqqis_core.api.serve import _build_siqqis_core_app\n"
    "    app = _build_siqqis_core_app()\n"
    "    paths = {str(getattr(r, 'path', '')) for r in app.routes if str(getattr(r, 'path', '')).startswith('/api/')}\n"
    "    print(json.dumps({'ok': len(paths) >= 40, 'routes': len(paths)}))\n"
    "except Exception as exc:\n"
    "    print(json.dumps({'ok': False, 'error': type(exc).__name__ + ': ' + str(exc)}))\n"
)


def _check_core_import(root: Path) -> dict:
    try:
        r = subprocess.run(
            [sys.executable, "-c", _CORE_CHECK_CODE, str(root)], cwd=str(root),
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
        )
    except Exception as exc:  # noqa: BLE001
        return {"name": "core_import", "ok": False, "detail": f"{type(exc).__name__}: {exc}"}
    try:
        data = json.loads((r.stdout or "").strip().splitlines()[-1])
    except Exception:  # noqa: BLE001
        return {"name": "core_import", "ok": False, "detail": ((r.stdout or "") + (r.stderr or ""))[-200:]}
    if data.get("ok"):
        return {"name": "core_import", "ok": True, "detail": f"core routes={data.get('routes')}"}
    return {"name": "core_import", "ok": False, "detail": str(data.get("error") or f"routes={data.get('routes')} < 40")}


def verify(root: Path, quick: bool = False) -> dict:
    checks = [_check_files(root), _check_json(root), _check_host_pack(root)]
    if not quick:
        ve = _run_py(root, "scripts/verify_engine.py", [], timeout=120)
        checks.append({"name": "verify_engine", "ok": bool(ve.get("ok")), "detail": ve.get("detail", "")})
        checks.append(_check_core_import(root))
    ok = all(c["ok"] for c in checks)
    return {"ok": ok, "command": "verify", "quick": quick, "root": str(root), "checks": checks}


def _regenerate_start_here(root: Path, dry_run: bool) -> dict:
    script = root / "engine" / "scripts" / "siqqis_core_experience_init.py"
    if not script.is_file():
        return {"ok": True, "skipped": "experience_init missing"}
    if dry_run:
        return {"ok": True, "dry_run": True, "would": "regenerate START_HERE.md etc"}
    r = _run_py(root, "engine/scripts/siqqis_core_experience_init.py", ["--target-root", str(root), "--json"])
    return {"ok": bool(r.get("ok")), "detail": r.get("detail", "")}


def repair(root: Path, dry_run: bool = False) -> dict:
    actions: list[str] = []
    errors: list[str] = []
    for rel in RUNTIME_DIRS:
        p = root / rel
        if p.is_dir():
            continue
        actions.append(f"mkdir {rel}")
        if not dry_run:
            try:
                p.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                errors.append(f"mkdir {rel}: {exc}")
    if not (root / "START_HERE.md").is_file():
        actions.append("regenerate START_HERE.md / ONBOARDING_*")
        r = _regenerate_start_here(root, dry_run)
        if not r.get("ok"):
            errors.append(f"guided init: {r.get('detail')}")
    result: dict = {"ok": not errors, "command": "repair", "root": str(root), "dry_run": dry_run, "actions": actions, "errors": errors, "deleted": 0}
    if not dry_run:
        v = verify(root, quick=True)
        result["verify"] = {"ok": v["ok"], "checks": [{"name": c["name"], "ok": c["ok"], "detail": c["detail"]} for c in v["checks"]]}
        result["ok"] = result["ok"] and v["ok"]
    return result


def _clear_dir(d: Path) -> int:
    n = 0
    for child in list(d.iterdir()):
        if child.is_dir() and not child.is_symlink():
            n += sum(1 for _ in child.rglob("*") if _.is_file()) + 1
            shutil.rmtree(child)
        else:
            child.unlink(missing_ok=True)
            n += 1
    return n


def reset_state(root: Path, yes: bool, dry_run: bool) -> dict:
    if not dry_run and not yes:
        return {"ok": False, "command": "reset-state", "error": "--yes is required to reset runtime state (use --dry-run to preview)", "reset_targets": RUNTIME_DIRS}
    targets = []
    removed = 0
    for rel in RUNTIME_DIRS:
        p = root / rel
        if not p.is_dir():
            continue
        children = [c.name for c in p.iterdir()]
        targets.append({"path": rel, "entries": len(children)})
        if not dry_run:
            removed += _clear_dir(p)
    return {
        "ok": True, "command": "reset-state", "root": str(root), "dry_run": dry_run,
        "reset_targets": targets, "removed_entries": removed, "preserved": PROTECTED_PATHS,
    }


def smoke_test(root: Path) -> dict:
    v = verify(root, quick=True)
    checks = list(v["checks"]) + [_check_core_import(root)]
    ve = _run_py(root, "scripts/verify_engine.py", [], timeout=120)
    checks.append({"name": "verify_engine", "ok": bool(ve.get("ok")), "detail": ve.get("detail", "")})
    ok = all(c["ok"] for c in checks)
    return {"ok": ok, "command": "smoke-test", "root": str(root), "checks": checks}


def _print(result: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if result.get("error") and not result.get("ok"):
        print(f"[siqqis_ops] {result.get('error')}", file=sys.stderr)
        return
    status = "OK" if result.get("ok") else "FAIL"
    print(f"[siqqis_ops] {result.get('command')} {status} root={result.get('root')}")
    for c in result.get("checks") or []:
        print(f"  {'PASS' if c.get('ok') else 'FAIL'} {c.get('name')}: {c.get('detail')}")
    for t in result.get("reset_targets") or []:
        print(f"  {'WOULD CLEAR' if result.get('dry_run') else 'CLEARED'} {t.get('path')} entries={t.get('entries')}")
    for a in result.get("actions") or []:
        print(f"  action: {a}")
    for e in result.get("errors") or []:
        print(f"  error: {e}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="siqqis operations CLI (verify / repair / reset-state / smoke-test)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_v = sub.add_parser("verify"); p_v.add_argument("--quick", action="store_true")
    p_r = sub.add_parser("repair"); p_r.add_argument("--dry-run", action="store_true")
    p_s = sub.add_parser("reset-state"); p_s.add_argument("--yes", action="store_true"); p_s.add_argument("--dry-run", action="store_true")
    sub.add_parser("smoke-test")
    for p in sub.choices.values():
        p.add_argument("--root", default=None)
        p.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    root = _resolve_root(args.root)

    if args.cmd == "verify":
        res = verify(root, quick=args.quick)
        _print(res, args.json)
        return 0 if res["ok"] else 1
    if args.cmd == "repair":
        res = repair(root, dry_run=args.dry_run)
        _print(res, args.json)
        return 0 if res["ok"] else 1
    if args.cmd == "reset-state":
        res = reset_state(root, yes=args.yes, dry_run=args.dry_run)
        _print(res, args.json)
        return 0 if res["ok"] else 2
    res = smoke_test(root)
    _print(res, args.json)
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
