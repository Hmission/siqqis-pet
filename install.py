"""siqqis plugin installer.

Installs the portable payload (launcher, UI, engine, adapters and public docs)
into a host extension directory or an explicit target. It does not register an
IDE extension API that has not been verified; it writes a receipt and leaves
`launch.py` as the entry point.

After copying, it also generates guided-init files (START_HERE.md etc.), projects
the host gate pack to the workspace root `.qoder/`, generates MCP configs from
engine/config/mcp_ssot.json and installs `.githooks` when the target is a git repo.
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

from datetime import datetime, timezone
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent
MANIFEST = PLUGIN_DIR / "siqqis.plugin.json"
RECEIPT = ".siqqis-install.json"

sys.path.insert(0, str(PLUGIN_DIR / "scripts"))
import payload_scope  # noqa: E402  (single source of truth for what ships)

HOST_TARGETS = {
    "qoder": Path.home() / ".qoder" / "extensions" / "siqqis",
    "cursor": Path.home() / ".cursor" / "extensions" / "siqqis",
}

REQUIRED_SOURCE = [
    "launch.py",
    "AGENTS.md",
    "engine/king_agent_daemon.py",
    "engine/siqqis_core/src/siqqis_core/api/serve.py",
    "engine/scripts/siqqis_core_experience_init.py",
    "engine/scripts/config/mcp_ssot_sync.py",
    "scripts/siqqis_ops.py",
    "scripts/hooks/sync_root_host_pack.py",
    "scripts/install_git_hooks.py",
    ".githooks/pre-commit",
    "ui/index.html",
    "ui/body.js",
    "ui/chat.js",
    "siqqis.plugin.json",
]

GUIDED_FILES = [
    "START_HERE.md",
    "ONBOARDING_PROMPTS.md",
    "ONBOARDING_PROFILE.template.json",
    "init_session.ps1",
    "init_session.sh",
]


def load_manifest() -> dict:
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if data.get("schema") != "siqqis.plugin.v1":
        raise ValueError(f"unsupported plugin schema: {data.get('schema')!r}")
    for key in ("name", "version", "license", "hosts", "entry"):
        if not data.get(key):
            raise ValueError(f"plugin manifest missing required field: {key}")
    return data


def _iter_payload():
    return payload_scope.iter_payload(PLUGIN_DIR)


def _copy_payload(stage: Path) -> tuple[int, int]:
    count = 0
    size = 0
    for source, rel in _iter_payload():
        dest = stage / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, dest)
        count += 1
        size += source.stat().st_size
    return count, size


def _merge_payload(stage: Path, target: Path) -> None:
    """Copy new code, but never overwrite the installed life's runtime data."""
    for root, dirs, files in os.walk(stage):
        root_path = Path(root)
        rel_root = root_path.relative_to(stage)
        dirs[:] = [d for d in dirs if d not in payload_scope.EXCLUDED_DIRS]
        for name in files:
            rel = rel_root / name
            dest = target / rel
            if rel.parts[:2] == ("engine", "data") and dest.exists():
                continue
            if rel.parts[:2] in {("engine", "logs"), ("engine", "_hot_data")}:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root_path / name, dest)


def _resolve_target(host: str, explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    if host == "generic":
        raise ValueError("--host generic requires --target")
    return HOST_TARGETS[host].expanduser().resolve()


def _validate_target(source: Path, target: Path, force: bool) -> None:
    if target == source or target.is_relative_to(source) or source.is_relative_to(target):
        raise ValueError("target must not be the source tree or inside it")
    if target.exists():
        if target.is_symlink() or not target.is_dir():
            raise ValueError(f"target is not a directory: {target}")
        if any(target.iterdir()) and not (target / RECEIPT).exists() and not force:
            raise ValueError(f"target is not empty and has no siqqis receipt: {target} (use --force)")


def _write_receipt(
    target: Path,
    *,
    host: str,
    mode: str,
    files: int,
    size: int,
    version: str,
) -> None:
    payload = {
        "schema": "siqqis.install.receipt.v1",
        "name": "siqqis",
        "version": version,
        "host": host,
        "mode": mode,
        "installed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": str(PLUGIN_DIR),
        "target": str(target),
        "python": sys.version.split()[0],
        "entry": "launch.py",
        "ui_path": "ui/index.html",
        "service_port": 8899,
        "core_port": 8899,
        "payload_files": files,
        "payload_bytes": size,
        "host_registration": "not_verified",
    }
    tmp = target / (RECEIPT + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, target / RECEIPT)


def _verify(target: Path, skip: bool) -> tuple[bool, str]:
    missing = [rel for rel in REQUIRED_SOURCE if not (target / rel).exists()]
    if missing:
        return False, "missing after install: " + ", ".join(missing)
    if skip:
        return True, "verification skipped"
    script = target / "scripts" / "verify_engine.py"
    if not script.exists():
        return True, "verify_engine.py not present"
    result = subprocess.run(
        [sys.executable, str(script)],
        cwd=str(target),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    if result.returncode != 0:
        return False, (result.stdout + result.stderr)[-2000:]
    return True, result.stdout.strip() or "verify ok"


def _run_json_step(target: Path, script_rel: str, args: list[str]) -> dict:
    script = target / script_rel
    if not script.is_file():
        return {"ok": False, "error": f"missing step script: {script_rel}"}
    try:
        r = subprocess.run(
            [sys.executable, str(script), *args], cwd=str(target),
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    if r.returncode != 0:
        return {"ok": False, "error": ((r.stderr or "") + (r.stdout or "")).strip()[-400:] or f"rc={r.returncode}"}
    try:
        data = json.loads(r.stdout)
    except ValueError:
        data = {}
    data.setdefault("ok", True)
    return data


def _post_install_steps(target: Path) -> dict:
    guided = _run_json_step(target, "engine/scripts/siqqis_core_experience_init.py", ["--target-root", str(target), "--json"])
    host = _run_json_step(target, "scripts/hooks/sync_root_host_pack.py", ["--root", str(target), "--json"])
    if (target / ".git").exists():
        git_hooks = _run_json_step(target, "scripts/install_git_hooks.py", ["--root", str(target), "--json"])
    else:
        git_hooks = {"ok": True, "skipped": "no .git in target"}
    return {"guided_init": guided, "host_pack": host, "git_hooks": git_hooks}


def main() -> int:
    parser = argparse.ArgumentParser(description="Install the siqqis portable payload")
    parser.add_argument("--host", required=True, choices=["qoder", "cursor", "generic"])
    parser.add_argument("--target", help="override the host target directory")
    parser.add_argument("--dry-run", action="store_true", help="show the plan; write nothing")
    parser.add_argument("--force", action="store_true", help="allow merging into a non-siqqis directory")
    parser.add_argument("--no-verify", action="store_true", help="skip post-install verification")
    parser.add_argument("--json", action="store_true", help="print one machine-readable result")
    args = parser.parse_args()

    try:
        manifest = load_manifest()
        if args.host not in manifest["hosts"]:
            raise ValueError(f"host {args.host!r} is not declared in siqqis.plugin.json")
        source = PLUGIN_DIR.resolve()
        missing = [rel for rel in REQUIRED_SOURCE if not (source / rel).exists()]
        if missing:
            raise ValueError("source payload incomplete: " + ", ".join(missing))
        if sys.version_info < (3, 10):
            raise ValueError("Python 3.10+ is required")
        target = _resolve_target(args.host, args.target)
        _validate_target(source, target, args.force)
        payload = list(_iter_payload())
        total_size = sum(path.stat().st_size for path, _ in payload)

        if args.dry_run:
            result = {
                "ok": True,
                "dry_run": True,
                "host": args.host,
                "target": str(target),
                "files": len(payload),
                "bytes": total_size,
                "version": manifest["version"],
                "guided_init_files": GUIDED_FILES,
                "host_pack": "would generate <root>/.qoder (agents/skills/rules/commands/settings) + .mcp.json",
                "git_hooks": "would install .githooks" if (target / ".git").exists() else "skipped (no .git)",
            }
            print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else
                  f"[siqqis] dry-run: {args.host} -> {target} · {len(payload)} files · {total_size / 1024 / 1024:.1f} MB")
            return 0

        target.parent.mkdir(parents=True, exist_ok=True)
        stage = target.parent / f".siqqis-install-{os.getpid()}"
        if stage.exists():
            shutil.rmtree(stage)
        try:
            files, size = _copy_payload(stage)
            mode = "upgrade" if target.exists() else "fresh"
            if target.exists():
                _merge_payload(stage, target)
            else:
                os.replace(stage, target)
            _write_receipt(target, host=args.host, mode=mode, files=files, size=size, version=manifest["version"])
        finally:
            if stage.exists():
                shutil.rmtree(stage, ignore_errors=True)

        steps = _post_install_steps(target)
        steps_ok = all(bool(s.get("ok")) for s in steps.values())

        ok, detail = _verify(target, args.no_verify)
        ok = ok and steps_ok
        step_error = "" if steps_ok else "; ".join(
            f"{k}: {v.get('error', 'failed')}" for k, v in steps.items() if not v.get("ok")
        )
        result = {
            "ok": ok,
            "dry_run": False,
            "host": args.host,
            "target": str(target),
            "mode": mode,
            "files": files,
            "bytes": size,
            "version": manifest["version"],
            "verification": detail.splitlines()[-1] if detail else "",
            "entry": str(target / "launch.py"),
            "core_url": "http://127.0.0.1:8899",
            "guided_init": steps["guided_init"].get("files", []),
            "host_pack": {"ok": steps["host_pack"].get("ok"), "files": steps["host_pack"].get("copied_files"), "hooks": steps["host_pack"].get("hooks"), "mcp": (steps["host_pack"].get("mcp") or {}).get("servers")},
            "git_hooks": steps["git_hooks"],
            "steps_error": step_error,
        }
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(f"[siqqis] installed {manifest['version']} -> {target} ({mode}, {files} files, {size / 1024 / 1024:.1f} MB)")
            print(f"[siqqis] start: npm start  (or double-click 硅炁桌宠.exe); core: {result['core_url']}")
            print(f"[siqqis] next: read {target / 'START_HERE.md'} · host pack: {target / '.qoder'} · mcp: {target / '.mcp.json'}")
            print("[siqqis] host registration: payload installed; IDE extension registration is not verified by this installer")
            print(f"[siqqis] verify: {detail.splitlines()[-1] if detail else ''}")
            if step_error:
                print(f"[siqqis] post-install steps error: {step_error}", file=sys.stderr)
        return 0 if ok else 1
    except Exception as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print(f"[siqqis] install failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())