"""siqqis payload scope — the single source of truth for what ships.

install.py and release.py must both consume this module so the installer
payload and the release zip stay identical. Everything not explicitly
allowed is excluded (deny-by-default).
"""
from __future__ import annotations

from pathlib import Path

# ── top-level files that ship ──────────────────────────────────────────
PAYLOAD_FILES = [
    "launch.py",
    "install.py",
    "AGENTS.md",
    "siqqis.plugin.json",
    "quickstart.json",
    "README.md",
    "LICENSE",
    "NOTICE",
    "SECURITY.md",
    "CHANGELOG.md",
    "scan_purity.py",
]

# ── top-level directories that ship (walked recursively) ──────────────
PAYLOAD_DIRS = ["ui", "engine", "adapters", "docs/design", "docs/ai", "scripts", ".githooks"]

# ── directory-level exclusions (deny-by-default) ──────────────────────
# Any path containing one of these segments is excluded everywhere.
EXCLUDED_DIRS = {
    ".git",
    ".cursor",
    "logs",
    "_hot_data",
    "agent-transcripts",
    "__pycache__",
    ".pytest_cache",
    "node_modules",
    ".venv",
    "dist",
    # engine/deploy holds OneTake-era deployment stacks (systemd/nginx/openmaic/qnap).
    # Kept in source tree as history; siqqis ships no deployment residue.
    # King ruling 2026-12-07: "we are no longer OneTake, we are siqqis".
    "deploy",
}

# ── exact-path exclusions: legacy OneTake deployment residue ──────────
# Kept in source tree as history, but never shipped in a siqqis release.
# King ruling 2026-12-07: "we are no longer OneTake, we are siqqis".
EXCLUDED_PATHS = {
    "engine/docker-compose.yaml",
}

# ── file-suffix exclusions ────────────────────────────────────────────
EXCLUDED_SUFFIXES = {".pyc", ".gz", ".bak"}

# ── secret files (never ship) ─────────────────────────────────────────
SECRET_NAMES = {".env"}
SECRET_PREFIX = ".env."  # .env.* excluded unless .example


def is_secret_file(name: str) -> bool:
    if name in SECRET_NAMES:
        return True
    return name.startswith(SECRET_PREFIX) and not name.endswith(".example")


def is_excluded(rel: Path) -> bool:
    """Return True if this repo-relative path must not ship."""
    parts = rel.parts
    if any(part in EXCLUDED_DIRS for part in parts):
        return True
    # 唯一随包的 .qoder 面：引擎宿主门禁包（agents/hooks/rules/skills/settings）。
    # 其它任何位置的 .qoder 仍是私域，不得入包。
    if ".qoder" in parts and not (len(parts) >= 2 and parts[0] == "engine" and parts[1] == ".qoder"):
        return True
    if rel.as_posix() in EXCLUDED_PATHS:
        return True
    if rel.suffix in EXCLUDED_SUFFIXES:
        return True
    if is_secret_file(rel.name):
        return True
    return False


# ── engine/data whitelist (deny-by-default) ───────────────────────────
# Only these repo-relative paths under engine/data ship as public seeds.
# Everything else under engine/data is runtime / private and must not ship.
ENGINE_DATA_ALLOW = {
    "engine/data/cip_baseline.json",
    "engine/data/dna_registry.json",
    "engine/data/module_registry.json",
    "engine/data/agent_profiles.json",
}


def is_engine_data_allowed(rel: Path) -> bool:
    """engine/data is deny-by-default: only ENGINE_DATA_ALLOW ships."""
    if rel.parts[:2] != ("engine", "data"):
        return True  # not under engine/data; handled by is_excluded
    return rel.as_posix() in ENGINE_DATA_ALLOW


def allowed(rel: Path) -> bool:
    """Single gate: ship this path?"""
    return not is_excluded(rel) and is_engine_data_allowed(rel)


def iter_payload(root: Path):
    """Yield (abs_path, rel_path) for every file that ships, sorted."""
    for rel_name in PAYLOAD_FILES:
        path = root / rel_name
        if path.is_file() and allowed(Path(rel_name)):
            yield path, Path(rel_name)
    for dir_name in PAYLOAD_DIRS:
        base = root / dir_name
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(root)
            if allowed(rel):
                yield path, rel