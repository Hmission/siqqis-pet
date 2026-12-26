#!/usr/bin/env python3
"""母子连仓（单发行包 0.5.0）：把本机其他项目仓登记为硅炁的肢体。

真源：engine/config/repo_registry.json（schema siqqis_core.repo_registry.v3）。
边界（与母仓 ADR-0297 §2.5 一致）：只读写注册表 + 只读肢体仓的 git 元数据，
不读写肢体仓文件内容、不执行肢体仓脚本、不代修子仓。

用法:
  python engine/scripts/governance/repo_link.py add --path D:/work/my-project
  python engine/scripts/governance/repo_link.py add --path D:/work/my-project --id my-project --kind agent_light --tier light
  python engine/scripts/governance/repo_link.py list [--json]
  python engine/scripts/governance/repo_link.py remove --id my-project
  python engine/scripts/governance/repo_link.py check [--json]

退出码: 0 = ok；1 = 校验失败/冲突；2 = 用法或路径错误
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

try:
    for _s in (sys.stdout, sys.stderr):
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ENGINE = Path(__file__).resolve().parents[2]
REPO_ROOT = ENGINE.parent
DEFAULT_REGISTRY = ENGINE / "config" / "repo_registry.json"

VALID_KINDS = ("agent_independent", "agent_light", "resource", "artifact")
VALID_TIERS = ("full", "light", "passive")
VALID_LIFECYCLES = ("active", "paused", "archived")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
DEFAULT_MOTHER_ID = "siqqis_core-mother"


class RepoLinkError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _posix(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/")


def _git(path: Path, *args: str) -> str | None:
    try:
        r = subprocess.run(
            ["git", "-C", str(path), *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
        )
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _evidence(path: Path) -> dict:
    p = _posix(path)
    is_git = (path / ".git").exists()
    out = {
        "probed_at": _now_iso(),
        "source": "repo_link.py",
        "reachable": path.is_dir(),
        "path": p,
        "path_kind": "abs",
        "is_git": is_git,
    }
    if is_git:
        head = _git(path, "rev-parse", "--short", "HEAD")
        out.update({
            "head": head,
            "head_date": _git(path, "log", "-1", "--format=%cI") if head else None,
            "branch": _git(path, "rev-parse", "--abbrev-ref", "HEAD") if head else None,
            "git_commits": _git(path, "rev-list", "--count", "HEAD") if head else None,
        })
    return out


def load_registry(path: Path = DEFAULT_REGISTRY) -> dict:
    if not path.is_file():
        raise RepoLinkError("registry_missing", f"注册表缺失: {path}")
    raw = path.read_bytes()
    if raw[:3] == b"\xef\xbb\xbf":
        raise RepoLinkError("registry_bom", "注册表带 UTF-8 BOM，拒绝写入（先修复编码）")
    if b"\x00" in raw:
        raise RepoLinkError("registry_nul", "注册表含 NUL 字节，拒绝写入（先修复编码）")
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError as exc:
        raise RepoLinkError("registry_invalid", f"注册表不是合法 JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise RepoLinkError("registry_invalid", "注册表顶层不是对象")
    data.setdefault("repos", [])
    data.setdefault("authority", {})
    data.setdefault("scan_roots", [])
    data.setdefault("unregistered_watch", [])
    data.setdefault("ignore", [])
    return data


def write_registry(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".repo-registry-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp, path)
    except Exception:
        Path(tmp).unlink(missing_ok=True)
        raise


def _mother_id(reg: dict) -> str:
    mid = str((reg.get("authority") or {}).get("mother_repo_id") or "").strip()
    if mid:
        return mid
    for r in reg.get("repos") or []:
        if r.get("role") == "mother":
            return str(r.get("id") or "")
    return ""


def ensure_mother(reg: dict, root: Path = REPO_ROOT) -> tuple[bool, str]:
    existing = [r for r in reg.get("repos") or [] if r.get("role") == "mother"]
    if existing:
        mid = str(existing[0].get("id") or "")
        if not str((reg.get("authority") or {}).get("mother_repo_id") or "").strip():
            reg["authority"]["mother_repo_id"] = mid
        return False, mid
    mid = str((reg.get("authority") or {}).get("mother_repo_id") or DEFAULT_MOTHER_ID)
    reg.setdefault("authority", {})["mother_repo_id"] = mid
    entry = {
        "id": mid,
        "name": "硅炁 siqqis（本机安装）",
        "path": _posix(root),
        "role": "mother",
        "tier": "full",
        "kind": "mother",
        "lifecycle": "active",
        "vcs": "git" if (root / ".git").exists() else None,
        "linked_at": None,
        "endpoints": [{"name": "siqqis-core-8899", "port": 8899, "probe": True}],
        "status_export": None,
        "capability_source": None,
        "runtime_depends_on": None,
        "evidence": _evidence(root),
        "registered_by": "repo_link.py 0.5.0",
    }
    reg["repos"].append(entry)
    return True, mid


def _sanitize_id(raw: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(raw or "").strip()).strip("-.")
    return s[:64]


def add_repo(
    registry_path: Path,
    repo_path: str | Path,
    *,
    repo_id: str | None = None,
    name: str | None = None,
    kind: str = "agent_light",
    tier: str = "light",
    root: Path = REPO_ROOT,
) -> dict:
    p = Path(str(repo_path)).expanduser()
    if not p.exists() or not p.is_dir():
        raise RepoLinkError("path_not_found", f"项目目录不存在或不是目录: {repo_path}")
    p = p.resolve()
    if p == root.resolve():
        raise RepoLinkError("path_is_mother", "不能把硅炁自身登记为肢体")
    if kind not in VALID_KINDS:
        raise RepoLinkError("kind_invalid", f"kind 必须是 {' | '.join(VALID_KINDS)}")
    if tier not in VALID_TIERS:
        raise RepoLinkError("tier_invalid", f"tier 必须是 {' | '.join(VALID_TIERS)}")

    reg = load_registry(registry_path)
    rid = _sanitize_id(repo_id or p.name)
    if not rid or not ID_RE.match(rid):
        raise RepoLinkError("id_invalid", f"无法从目录名生成合法 id（请用 --id 指定）: {repo_id or p.name!r}")

    if rid == _mother_id(reg):
        raise RepoLinkError("id_exists", f"id 与母仓冲突: {rid}")
    for r in reg.get("repos") or []:
        if str(r.get("id") or "") == rid:
            raise RepoLinkError("id_exists", f"id 已存在: {rid}")
        try:
            if str(Path(str(r.get("path") or "")).resolve()) == str(p):
                raise RepoLinkError("path_exists", f"该目录已登记为 {r.get('id')}: {_posix(p)}")
        except OSError:
            continue

    created_mother, mother_id = ensure_mother(reg, root)
    repos = reg["repos"]
    entry = {
        "id": rid,
        "name": str(name or rid),
        "path": _posix(p),
        "role": "limb",
        "tier": tier,
        "kind": kind,
        "lifecycle": "active",
        "vcs": "git" if (p / ".git").exists() else None,
        "linked_at": date.today().isoformat(),
        "endpoints": [],
        "status_export": None,
        "capability_source": None,
        "runtime_depends_on": None,
        "evidence": _evidence(p),
        "registered_by": "repo_link.py 0.5.0",
    }
    repos.append(entry)
    reg["repos"] = repos
    reg["updated"] = date.today().isoformat()
    write_registry(registry_path, reg)
    return {"ok": True, "action": "add", "entry": entry, "created_mother": created_mother, "mother_id": mother_id}


def remove_repo(registry_path: Path, repo_id: str) -> dict:
    reg = load_registry(registry_path)
    repos = reg.get("repos") or []
    target = None
    for r in repos:
        if str(r.get("id") or "") == repo_id:
            target = r
            break
    if target is None:
        raise RepoLinkError("id_not_found", f"未找到已登记仓: {repo_id}")
    if target.get("role") == "mother":
        raise RepoLinkError("cannot_remove_mother", "不能移除母仓（自身安装）")
    reg["repos"] = [r for r in repos if str(r.get("id") or "") != repo_id]
    reg["updated"] = date.today().isoformat()
    write_registry(registry_path, reg)
    return {"ok": True, "action": "remove", "id": repo_id}


def list_repos(registry_path: Path) -> dict:
    reg = load_registry(registry_path)
    repos = reg.get("repos") or []
    return {
        "ok": True,
        "registry": _posix(registry_path),
        "mother_repo_id": _mother_id(reg),
        "repos": repos,
        "count": len(repos),
    }


def check_registry(registry_path: Path, *, root: Path = REPO_ROOT) -> dict:
    reg = load_registry(registry_path)
    repos = reg.get("repos") or []
    problems: list[dict] = []
    ids = [str(r.get("id") or "") for r in repos]
    if len(ids) != len(set(ids)):
        problems.append({"kind": "duplicate_id", "detail": "repos[].id 存在重复"})
    if any(not i for i in ids):
        problems.append({"kind": "missing_id", "detail": "存在无 id 的仓条目"})
    mothers = [r for r in repos if r.get("role") == "mother"]
    if len(mothers) != 1:
        problems.append({"kind": "mother_count_invalid", "detail": f"role=mother 计数={len(mothers)}，必须恰为 1"})
    else:
        mid = _mother_id(reg)
        if mid and mothers[0].get("id") != mid:
            problems.append({"kind": "mother_id_mismatch", "detail": f"authority.mother_repo_id={mid} 与 mother 条目不一致"})
    for r in repos:
        rid = r.get("id") or "?"
        if r.get("role") not in ("mother", "limb"):
            problems.append({"kind": "role_invalid", "repo": rid, "detail": f"role={r.get('role')!r}"})
        if r.get("tier") not in VALID_TIERS:
            problems.append({"kind": "tier_invalid", "repo": rid, "detail": f"tier={r.get('tier')!r}"})
        if r.get("kind") not in (*VALID_KINDS, "mother"):
            problems.append({"kind": "kind_invalid", "repo": rid, "detail": f"kind={r.get('kind')!r}"})
        if r.get("lifecycle") not in VALID_LIFECYCLES:
            problems.append({"kind": "lifecycle_invalid", "repo": rid, "detail": f"lifecycle={r.get('lifecycle')!r}"})
        p = str(r.get("path") or "")
        if not p:
            problems.append({"kind": "path_missing", "repo": rid, "detail": "path 为空"})
        elif not Path(p).is_dir():
            problems.append({"kind": "unreachable", "repo": rid, "detail": f"path 不存在: {p}"})
        if not str((r.get("evidence") or {}).get("probed_at") or ""):
            problems.append({"kind": "evidence_missing", "repo": rid, "detail": "evidence.probed_at 缺失"})
    return {"ok": not problems, "registry": _posix(registry_path), "count": len(repos), "problems": problems}


def _print_human_list(data: dict) -> None:
    if not data["repos"]:
        print("尚未登记任何仓（先运行 add --path <项目目录>）")
        return
    print(f"母仓: {data.get('mother_repo_id') or '(none)'}")
    for r in data["repos"]:
        mark = "母" if r.get("role") == "mother" else "肢"
        ev = r.get("evidence") or {}
        head = ev.get("head") or "-"
        print(f"  [{mark}] {r.get('id'):<24} {r.get('kind') or '-':<18} {r.get('tier') or '-':<8} {r.get('path')}  head={head}")


def main() -> int:
    ap = argparse.ArgumentParser(description="硅炁母子连仓：登记/查看/移除肢体项目仓")
    ap.add_argument("--registry", default=str(DEFAULT_REGISTRY), help="注册表路径（默认 engine/config/repo_registry.json）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_add = sub.add_parser("add", help="登记一个项目仓为肢体")
    p_add.add_argument("--path", required=True, help="项目目录（绝对路径或相对当前目录）")
    p_add.add_argument("--id", dest="repo_id", default=None, help="仓 id（默认取目录名）")
    p_add.add_argument("--name", default=None, help="显示名")
    p_add.add_argument("--kind", default="agent_light", choices=VALID_KINDS)
    p_add.add_argument("--tier", default="light", choices=VALID_TIERS)
    p_add.add_argument("--json", action="store_true")

    p_list = sub.add_parser("list", help="列出自登记仓")
    p_list.add_argument("--json", action="store_true")

    p_rm = sub.add_parser("remove", help="移除已登记肢体（不可移除母仓）")
    p_rm.add_argument("--id", dest="repo_id", required=True)
    p_rm.add_argument("--json", action="store_true")

    p_chk = sub.add_parser("check", help="校验注册表一致性")
    p_chk.add_argument("--json", action="store_true")

    args = ap.parse_args()
    registry = Path(args.registry).expanduser()
    try:
        if args.cmd == "add":
            out = add_repo(registry, args.path, repo_id=args.repo_id, name=args.name, kind=args.kind, tier=args.tier)
            if args.json:
                print(json.dumps(out, ensure_ascii=False, indent=2))
            else:
                print(f"已连仓: {out['entry']['id']} → {out['entry']['path']}")
                print("提示：若尚未接入 IDE 活动 hook，运行 python scripts/hooks/install_hook.py --host qoder --json")
                print("      （可选）每个项目根可自行导出 SIQQIS_SUBSTATUS.json，详见 docs/design/SINGLE_RELEASE_PACKAGE.md")
            return 0
        if args.cmd == "list":
            out = list_repos(registry)
            if args.json:
                print(json.dumps(out, ensure_ascii=False, indent=2))
            else:
                _print_human_list(out)
            return 0
        if args.cmd == "remove":
            out = remove_repo(registry, args.repo_id)
            print(json.dumps(out, ensure_ascii=False, indent=2) if args.json else f"已解除连仓: {args.repo_id}")
            return 0
        if args.cmd == "check":
            out = check_registry(registry)
            if args.json:
                print(json.dumps(out, ensure_ascii=False, indent=2))
            else:
                print("registry check: " + ("PASS" if out["ok"] else "FAIL"))
                for p in out["problems"]:
                    print(f"  - {p['kind']}: {p.get('repo', '')} {p.get('detail', '')}".rstrip())
            return 0 if out["ok"] else 1
    except RepoLinkError as exc:
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "code": exc.code, "error": exc.message}, ensure_ascii=False))
        else:
            print(f"ERROR [{exc.code}] {exc.message}", file=sys.stderr)
        return 2 if exc.code in ("path_not_found", "id_invalid") else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
