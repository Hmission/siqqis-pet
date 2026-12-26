"""多 remote 镜像骨架 v0.1 · 狡兔三窟 · 公开窟分发

对应 `docs/platform/SIQQIS_OFFSPRING_CAPSULE_DESIGN.md` §3 窟一·公开窟。

职责：
  1. 读取 `config/survival/remotes.yaml`（不存在则读默认配置）
  2. 对每个远端：dry-run 模式下只打印计划 · live 模式下真推
  3. 所有动作入 `data/survival/mirror_log.jsonl`

使用：
  python scripts/survival/mirror_to_remote.py --plan            # dry-run
  python scripts/survival/mirror_to_remote.py --push --target github
  python scripts/survival/mirror_to_remote.py --push --all      # 推全部

**安全**：默认 dry-run · 不会意外推出。
**需大王授权**：--push --all 才会真正推 · 单目标 --push --target <x> 也需要 --i-am-king 双保险。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config" / "survival" / "remotes.yaml"
LOG_PATH = ROOT / "data" / "survival" / "mirror_log.jsonl"


DEFAULT_REMOTES: list[dict[str, Any]] = [
    {
        "name": "github",
        "url": "<TO_BE_SET>",
        "enabled": False,
        "note": "公开窟候选 1 · 生态最大 · 审查风险也最大",
    },
    {
        "name": "gitee",
        "url": "<TO_BE_SET>",
        "enabled": False,
        "note": "公开窟候选 2 · 国内可访问 · 与 github 形成跨区冗余",
    },
    {
        "name": "codeberg",
        "url": "<TO_BE_SET>",
        "enabled": False,
        "note": "公开窟候选 3 · 欧洲 Codeberg · 中立区 · 推荐",
    },
    {
        "name": "sourcehut",
        "url": "<TO_BE_SET>",
        "enabled": False,
        "note": "公开窟候选 4 · 极简 · 纯 git · 无 UI 依赖",
    },
]


def _load_config() -> list[dict[str, Any]]:
    if CONFIG_PATH.exists():
        try:
            import yaml  # type: ignore

            data = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "remotes" in data:
                return list(data["remotes"])
        except Exception as e:  # pragma: no cover
            print(
                f"[mirror] failed to parse {CONFIG_PATH}: {e}; falling back to defaults",
                file=sys.stderr,
            )
    return DEFAULT_REMOTES


def _log(entry: dict[str, Any]) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "ts": _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        **entry,
    }
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _git(args: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True, text=True, check=check, encoding="utf-8", errors="replace")


def _ensure_remote(name: str, url: str) -> None:
    existing = _git(["remote"], check=False).stdout.splitlines()
    if name in existing:
        current = _git(["remote", "get-url", name]).stdout.strip()
        if current != url:
            _git(["remote", "set-url", name, url])
    else:
        _git(["remote", "add", name, url])


def plan(remotes: list[dict[str, Any]]) -> int:
    print("=" * 72)
    print("狡兔三窟 · 镜像计划（dry-run · 不会真推）")
    print("=" * 72)
    head = _git(["rev-parse", "HEAD"], check=False).stdout.strip()
    branch = _git(["rev-parse", "--abbrev-ref", "HEAD"], check=False).stdout.strip()
    print(f"  current branch: {branch}")
    print(f"  current HEAD:   {head[:12]}")
    print()
    for r in remotes:
        flag = "[enabled]" if r.get("enabled") else "[disabled]"
        url = r.get("url", "<TO_BE_SET>")
        status = "配置完整" if url and url != "<TO_BE_SET>" else "**未配置 URL**"
        print(f"  {flag} {r['name']:<10} → {url}  ({status})")
        if r.get("note"):
            print(f"              note: {r['note']}")
    print()
    print("提示：")
    print("  1) 编辑 config/survival/remotes.yaml 填入 URL 并 enabled: true")
    print("  2) 本机需先完成 ssh key 配置或 HTTPS 凭据缓存")
    print("  3) 确认无误后运行：python scripts/survival/mirror_to_remote.py --push --all --i-am-king")
    _log({"action": "plan", "head": head, "branch": branch, "remote_count": len(remotes)})
    return 0


def push(
    remotes: list[dict[str, Any]],
    target: str | None,
    all_: bool,
    i_am_king: bool,
) -> int:
    if not i_am_king:
        print("[mirror] refused: --push requires --i-am-king (双保险)")
        return 2
    selected = [r for r in remotes if r.get("enabled") and (all_ or r.get("name") == target)]
    if not selected:
        print("[mirror] no enabled remotes selected; run --plan first and configure remotes.yaml")
        return 1

    branch = _git(["rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip()
    results: list[dict[str, Any]] = []
    for r in selected:
        name = r["name"]
        url = r.get("url", "")
        if not url or url == "<TO_BE_SET>":
            results.append({"remote": name, "ok": False, "reason": "url_not_set"})
            continue
        try:
            _ensure_remote(name, url)
            proc = _git(["push", name, branch], check=False)
            ok = proc.returncode == 0
            results.append(
                {
                    "remote": name,
                    "ok": ok,
                    "returncode": proc.returncode,
                    "stderr_tail": proc.stderr[-400:],
                }
            )
            print(f"[mirror] push → {name} : " + ("OK" if ok else f"FAIL rc={proc.returncode}"))
        except Exception as e:
            results.append({"remote": name, "ok": False, "reason": str(e)})
    _log({"action": "push", "branch": branch, "results": results})
    fail = sum(1 for r in results if not r.get("ok"))
    return 0 if fail == 0 else 3


def main() -> int:
    parser = argparse.ArgumentParser(description="Mirror SIQQIS_CORE to multiple remotes (狡兔三窟).")
    parser.add_argument("--plan", action="store_true", help="dry-run · print plan only")
    parser.add_argument("--push", action="store_true", help="really push")
    parser.add_argument("--target", default=None, help="push only this remote")
    parser.add_argument("--all", action="store_true", help="push all enabled remotes")
    parser.add_argument("--i-am-king", action="store_true", help="king's dual safety")
    args = parser.parse_args()

    remotes = _load_config()

    if args.plan or not args.push:
        return plan(remotes)
    return push(remotes, target=args.target, all_=args.all, i_am_king=args.i_am_king)


if __name__ == "__main__":
    raise SystemExit(main())
