#!/usr/bin/env python
"""W1.4 settings 期望态清单：seed / check / render / apply。

默认 check：比较各仓 .qoder/settings.json 的 hooks 段与清单。
seed：从当前 settings 一次性生成清单（bootstrap）。
render：输出清单中的 hooks 段（不写 settings）。
apply：显式替换 hooks 段，先备份；默认不执行。

清单只覆盖 hooks 段；MCP servers 等其余键不动。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST = ROOT / "config" / "hook_settings_manifest.json"
DEFAULT_REPOS = {
    "siqqis_core": ".qoder/settings.json",
    "bugshangxue": "<外部仓>/.qoder/settings.json",
}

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


def _resolve_repo_path(raw: str, name: str) -> Path:
    if name == "bugshangxue":
        override = os.environ.get("SIQQIS_BUGSANGXUE_ROOT", "").strip()
        if override:
            return Path(override) / ".qoder" / "settings.json"
    path = Path(raw)
    return path if path.is_absolute() else ROOT / path


def _hooks(settings: dict) -> dict:
    hooks = settings.get("hooks")
    return hooks if isinstance(hooks, dict) else {}


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _count(hooks: dict) -> int:
    total = 0
    for blocks in hooks.values():
        for block in blocks or []:
            total += len(block.get("hooks") or [])
    return total


def seed(manifest_path: Path) -> int:
    cfg = {
        "schema": "hook_settings_manifest.v1",
        "version": 1,
        "updated": time.strftime("%Y-%m-%d"),
        "repos": {},
    }
    for name, raw in DEFAULT_REPOS.items():
        path = _resolve_repo_path(raw, name)
        if not path.is_file():
            print(f"[seed] skip {name}: {path}")
            continue
        hooks = _hooks(_load(path))
        cfg["repos"][name] = {"settings": raw, "hooks": hooks}
        print(f"[seed] {name}: {_count(hooks)} hook entries")
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = manifest_path.with_suffix(manifest_path.suffix + ".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(manifest_path)
    print(f"[seed] written {manifest_path}")
    return 0


def check(manifest_path: Path, repo: str) -> int:
    manifest = _load(manifest_path)
    if not manifest:
        print(f"[check] manifest 缺失或不可读: {manifest_path}", file=sys.stderr)
        return 1
    names = ["siqqis_core", "bugshangxue"] if repo == "all" else [repo]
    report = {"ok": True, "manifest": str(manifest_path), "repos": {}, "errors": []}
    for name in names:
        entry = (manifest.get("repos") or {}).get(name) or {}
        raw = str(entry.get("settings") or DEFAULT_REPOS.get(name, ""))
        path = _resolve_repo_path(raw, name)
        item = {"settings": str(path), "checked": 0, "skipped": False, "errors": []}
        report["repos"][name] = item
        if not path.is_file():
            item["skipped"] = True
            continue
        current = _hooks(_load(path))
        expected = entry.get("hooks") or {}
        item["checked"] = _count(current)
        if _canon(current) != _canon(expected):
            item["errors"].append("hooks 段与清单不一致")
            report["errors"].append(f"{name}: hooks 段与清单不一致")
    report["ok"] = not report["errors"]
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


def render(manifest_path: Path, repo: str) -> int:
    if repo == "all":
        print("[render] 需要 --repo siqqis_core|bugshangxue", file=sys.stderr)
        return 1
    manifest = _load(manifest_path)
    entry = (manifest.get("repos") or {}).get(repo) or {}
    hooks = entry.get("hooks")
    if hooks is None:
        print(f"[render] 清单无 {repo}", file=sys.stderr)
        return 1
    print(json.dumps(hooks, ensure_ascii=False, indent=2))
    return 0


def apply(manifest_path: Path, repo: str) -> int:
    if repo == "all":
        print("[apply] 需要 --repo siqqis_core|bugshangxue", file=sys.stderr)
        return 1
    manifest = _load(manifest_path)
    entry = (manifest.get("repos") or {}).get(repo) or {}
    hooks = entry.get("hooks")
    if hooks is None:
        print(f"[apply] 清单无 {repo}", file=sys.stderr)
        return 1
    raw = str(entry.get("settings") or DEFAULT_REPOS.get(repo, ""))
    path = _resolve_repo_path(raw, repo)
    if not path.is_file():
        print(f"[apply] settings 不存在: {path}", file=sys.stderr)
        return 1
    settings = _load(path)
    backup = path.with_name(path.name + f".bak-hookmanifest-{time.strftime('%Y%m%d_%H%M%S')}")
    backup.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
    settings["hooks"] = hooks
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    print(f"[apply] {repo}: hooks 已替换；备份 {backup}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="settings hooks 期望态清单")
    ap.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    ap.add_argument("--repo", choices=("siqqis_core", "bugshangxue", "all"), default="all")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--seed", action="store_true")
    group.add_argument("--check", action="store_true")
    group.add_argument("--render", action="store_true")
    group.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    path = Path(args.manifest)
    if args.seed:
        return seed(path)
    if args.render:
        return render(path, args.repo)
    if args.apply:
        return apply(path, args.repo)
    return check(path, args.repo)


if __name__ == "__main__":
    raise SystemExit(main())