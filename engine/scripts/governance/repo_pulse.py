#!/usr/bin/env python3
"""连仓脉动巡逻（产品侧）：只读探测 repo_registry 中的母仓/肢体仓，落脉动快照。

边界（与 ADR-0297 §2.5 一致）：
- 只读肢体仓的 git 元数据（head/branch/提交数/已跟踪文件脏数）；不读写肢体仓文件内容、
  不执行肢体仓脚本、不代修子仓；只读注册表，不改写注册表。
- 输出 engine/data/runtime/repo_pulse.json（schema=siqqis.repo_pulse.v1，原子替换）；
  由 core_scheduler 每周期调用，也可手跑 CLI。

用法:
  python engine/scripts/governance/repo_pulse.py --json
  python engine/scripts/governance/repo_pulse.py --registry <path> --out <path> --json
退出码：0=已生成快照（个别仓不可达是观测结果，不算失败）；2=注册表缺失/损坏/用法错误
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    for _s in (sys.stdout, sys.stderr):
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ENGINE = Path(__file__).resolve().parents[2]
_GOV_DIR = Path(__file__).resolve().parent
if str(_GOV_DIR) not in sys.path:
    sys.path.insert(0, str(_GOV_DIR))
import repo_link  # noqa: E402

DEFAULT_REGISTRY = ENGINE / "config" / "repo_registry.json"
DEFAULT_OUT = ENGINE / "data" / "runtime" / "repo_pulse.json"
SCHEMA = "siqqis.repo_pulse.v1"
GIT_TIMEOUT_S = 15


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _git(path: Path, *args: str) -> str | None:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        r = subprocess.run(
            ["git", "-C", str(path), "-c", "core.quotepath=false", *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=GIT_TIMEOUT_S, creationflags=flags,
        )
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _as_int(raw: str | None) -> int | None:
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return None


def probe_repo(entry: dict, root: Path = ENGINE.parent) -> dict:
    raw = str(entry.get("path") or "").strip()
    base = {
        "id": str(entry.get("id") or ""),
        "name": str(entry.get("name") or entry.get("id") or ""),
        "role": entry.get("role"),
        "kind": entry.get("kind"),
        "tier": entry.get("tier"),
        "lifecycle": entry.get("lifecycle"),
        "path": raw,
    }
    if not raw:
        return {**base, "state": "invalid", "reason": "path_missing",
                "reachable": False, "is_git": False, "head": None, "branch": None,
                "head_date": None, "git_commits": None, "dirty_count": None}
    p = Path(raw)
    if not p.is_absolute():
        p = root / p
    try:
        p = p.resolve()
    except OSError:
        pass
    if not p.is_dir():
        return {**base, "state": "unreachable", "reason": "path_not_found",
                "reachable": False, "is_git": False, "head": None, "branch": None,
                "head_date": None, "git_commits": None, "dirty_count": None}
    is_git = (p / ".git").exists()
    if not is_git:
        return {**base, "state": "not_git", "reason": "not_a_git_repo",
                "reachable": True, "is_git": False, "head": None, "branch": None,
                "head_date": None, "git_commits": None, "dirty_count": None}
    head = _git(p, "rev-parse", "--short", "HEAD")
    if not head:
        return {**base, "state": "empty_repo", "reason": "no_commits",
                "reachable": True, "is_git": True, "head": None, "branch": _git(p, "rev-parse", "--abbrev-ref", "HEAD"),
                "head_date": None, "git_commits": 0, "dirty_count": None}
    porcelain = _git(p, "status", "--porcelain", "--untracked-files=no")
    dirty_count = None
    if porcelain is not None:
        dirty_count = len([ln for ln in porcelain.splitlines() if ln.strip()])
    return {
        **base,
        "state": "ok",
        "reason": "",
        "reachable": True,
        "is_git": True,
        "head": head,
        "branch": _git(p, "rev-parse", "--abbrev-ref", "HEAD"),
        "head_date": _git(p, "log", "-1", "--format=%cI"),
        "git_commits": _as_int(_git(p, "rev-list", "--count", "HEAD")),
        "dirty_count": dirty_count,
    }


def _summary(results: list[dict]) -> dict:
    def _count(pred) -> int:
        return sum(1 for r in results if pred(r))

    return {
        "total": len(results),
        "limbs": _count(lambda r: r.get("role") == "limb"),
        "mothers": _count(lambda r: r.get("role") == "mother"),
        "ok": _count(lambda r: r.get("state") == "ok"),
        "dirty": _count(lambda r: isinstance(r.get("dirty_count"), int) and r.get("dirty_count") > 0),
        "not_git": _count(lambda r: r.get("state") == "not_git"),
        "unreachable": _count(lambda r: r.get("state") in ("unreachable", "invalid")),
        "empty_repo": _count(lambda r: r.get("state") == "empty_repo"),
    }


def _write_json(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def pulse(
    registry_path: Path = DEFAULT_REGISTRY,
    out_path: Path = DEFAULT_OUT,
    *,
    write: bool = True,
) -> dict:
    t0 = time.time()
    registry_path = Path(registry_path)
    out_path = Path(out_path)
    try:
        reg = repo_link.load_registry(registry_path)
        registry_error = None
    except repo_link.RepoLinkError as exc:
        reg = None
        registry_error = f"{exc.code}: {exc.message}"
    stamp = _now_iso()
    if reg is None:
        doc = {
            "schema": SCHEMA,
            "probed_at": stamp,
            "duration_ms": int((time.time() - t0) * 1000),
            "registry": str(registry_path.resolve()).replace("\\", "/"),
            "registry_ok": False,
            "registry_error": registry_error,
            "mother_repo_id": None,
            "summary": _summary([]),
            "repos": [],
        }
    else:
        repos = [r for r in (reg.get("repos") or []) if isinstance(r, dict) and str(r.get("id") or "").strip()]
        results = [probe_repo(r) for r in repos]
        doc = {
            "schema": SCHEMA,
            "probed_at": stamp,
            "duration_ms": int((time.time() - t0) * 1000),
            "registry": str(registry_path.resolve()).replace("\\", "/"),
            "registry_ok": True,
            "registry_error": None,
            "mother_repo_id": repo_link._mother_id(reg) or None,
            "summary": _summary(results),
            "repos": results,
        }
    if write:
        _write_json(out_path, doc)
    return doc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="硅炁连仓脉动巡逻（只读探测注册表仓）")
    ap.add_argument("--registry", default=str(DEFAULT_REGISTRY))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    doc = pulse(Path(args.registry), Path(args.out))
    if args.json:
        print(json.dumps(doc, ensure_ascii=False, indent=2))
    else:
        s = doc["summary"]
        print(f"[repo_pulse] {doc['probed_at']} total={s['total']} ok={s['ok']} dirty={s['dirty']} unreachable={s['unreachable']}")
        for r in doc["repos"]:
            print(f"  {r['id']:<24} {r['state']:<12} head={r.get('head') or '-':<10} dirty={r.get('dirty_count') if r.get('dirty_count') is not None else '-'} {r.get('branch') or ''}")
    return 0 if doc["registry_ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
