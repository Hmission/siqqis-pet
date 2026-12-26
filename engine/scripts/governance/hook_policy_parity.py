#!/usr/bin/env python
"""W1a 钩子策略双仓 parity：清单采样 vs 运行时钩子函数/逃生字面量。

不改变任何钩子行为；只读文件 + 纯函数采样。漂移 exit 1。
用法：
  python scripts/governance/hook_policy_parity.py
  python scripts/governance/hook_policy_parity.py --json
  python scripts/governance/hook_policy_parity.py --repo siqqis_core --manifest config/hook_policy.json
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _restore_streams() -> None:
    """钩子模块导入时会按宿主改 stdout/stderr 编码；对账器输出必须回到 UTF-8。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _restore_streams()
    return mod


def _has_literal(text: str, value: str) -> bool:
    return f'"{value}"' in text or f"'{value}'" in text


def _check_escape_file(text: str, marker: str) -> bool:
    return marker in text and "exists()" in text


def _check_hook(repo_name: str, repo_root: Path, hook: dict) -> list[str]:
    errors: list[str] = []
    rel = (hook.get("files") or {}).get(repo_name)
    if not rel:
        return [f"{hook['id']}: manifest 缺少 {repo_name} 文件"]
    path = repo_root / rel
    if not path.is_file():
        return [f"{hook['id']}: 文件不存在 {path}"]
    text = path.read_text(encoding="utf-8", errors="replace")
    for var in hook.get("escape_env") or []:
        if not _has_literal(text, var):
            errors.append(f"{hook['id']}: 缺少逃生字面量 {var}")
    for marker in hook.get("escape_file") or []:
        if not _check_escape_file(text, marker):
            errors.append(f"{hook['id']}: 文件标记未实现 {marker}")
    if hook["id"] == "mind-bootstrap-guard":
        mod = _load_module(path, f"parity_mind_{repo_name}")
        for tool in hook.get("readonly_allow") or []:
            if not mod._is_readonly_tool(tool):
                errors.append(f"{hook['id']}: readonly 应放行 {tool}")
        for tool in hook.get("readonly_deny") or []:
            if mod._is_readonly_tool(tool):
                errors.append(f"{hook['id']}: readonly 不应放行 {tool}")
    elif hook["id"] == "gate-guard":
        mod = _load_module(path, f"parity_gate_{repo_name}")
        for tool in hook.get("soft_allow") or []:
            if not mod._is_soft_allowed_tool(tool):
                errors.append(f"{hook['id']}: soft 应放行 {tool}")
        for tool in hook.get("soft_deny") or []:
            if mod._is_soft_allowed_tool(tool):
                errors.append(f"{hook['id']}: soft 不应放行 {tool}")
    return errors


def run(manifest_path: Path, repo: str) -> dict:
    cfg = json.loads(manifest_path.read_text(encoding="utf-8"))
    names = ["siqqis_core", "bugshangxue"] if repo == "all" else [repo]
    report = {"ok": True, "manifest": str(manifest_path), "repos": {}, "errors": []}
    for name in names:
        raw_root = str((cfg.get("repos") or {}).get(name) or "")
        if name == "bugshangxue":
            raw_root = os.environ.get("SIQQIS_BUGSANGXUE_ROOT", raw_root)
        repo_root = (ROOT / raw_root) if raw_root and not Path(raw_root).is_absolute() else Path(raw_root)
        entry = {"root": str(repo_root), "checked": 0, "skipped": False, "errors": []}
        report["repos"][name] = entry
        if not raw_root or not repo_root.is_dir():
            entry["skipped"] = True
            if name == "siqqis_core":
                entry["errors"].append("SIQQIS_CORE 仓库根不存在")
            continue
        for hook in cfg.get("hooks") or []:
            entry["checked"] += 1
            entry["errors"].extend(_check_hook(name, repo_root, hook))
        report["errors"].extend(f"{name}: {e}" for e in entry["errors"])
    report["ok"] = not report["errors"]
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="钩子策略双仓 parity")
    ap.add_argument("--manifest", default=str(ROOT / "config" / "hook_policy.json"))
    ap.add_argument("--repo", choices=("siqqis_core", "bugshangxue", "all"), default="all")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    report = run(Path(args.manifest), args.repo)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for name, entry in report["repos"].items():
            status = "SKIP" if entry["skipped"] else ("OK" if not entry["errors"] else "FAIL")
            print(f"[parity] {name}: {status} hooks={entry['checked']}")
            for e in entry["errors"]:
                print(f"  - {e}")
        print("[parity] OK" if report["ok"] else "[parity] FAIL")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())