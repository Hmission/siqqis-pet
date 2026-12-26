#!/usr/bin/env python3
"""把桌宠活动 hook 注册进宿主设置（幂等，AI 可调的一条命令）。

用法:
    python scripts/hooks/install_hook.py --host qoder
    python scripts/hooks/install_hook.py --host dsh --settings <path> --json

设计约束:
- 只做无害旁观写入，绝不输出 allow/阻塞决策。
- platform 必须显式写进命令（V21 教训：靠 env 猜宿主会把 DSH 的活记成 Qoder）。
- 幂等：同一条命令已存在就跳过，不重复注册。
- 原子写（tmp + replace），失败不破坏原文件。
- 未验证过格式的宿主（如 cursor）**停止并如实报**，不猜着写用户配置。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
HOOK = HERE / "pet_activity_hook.py"

EVENTS = (
    "SessionStart",
    "UserPromptSubmit",
    "PostToolUse",
    "Stop",
    "SessionEnd",
    "PostToolUseFailure",
    "PermissionRequest",
)

# 只列已在本仓验证过 settings 形状的宿主。cursor 的 hook 注册 API 未经真机验证，
# 不猜格式；需要时按 docs/ai/HOOK_INSTALL_CONTRACT.md 的真机验证步骤补。
HOSTS: dict[str, dict] = {
    "qoder": {"settings": (".qoder", "settings.json"), "platform": "qoder"},
    "dsh": {"settings": (".dsh", "hooks.json"), "platform": "deepseek"},
}
UNVERIFIED = ("cursor",)


def settings_path(host: str, override: str | None) -> Path:
    if override:
        return Path(override).expanduser().resolve()
    sub, name = HOSTS[host]["settings"]
    return REPO / sub / name


def command_for(event: str, platform: str, python: str) -> str:
    return f'"{python}" "{HOOK}" {event} {platform}'


def load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise SystemExit(f"设置文件不是合法 JSON，停手：{path}（{exc}）")
    if not isinstance(data, dict):
        raise SystemExit(f"设置文件顶层不是对象，停手：{path}")
    return data


def write_json_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".hook-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp, path)
    except Exception:
        Path(tmp).unlink(missing_ok=True)
        raise


def existing_commands(node) -> list[str]:
    """收集某事件下已有的命令字符串（兼容 {hooks:[{command}]} 分组形态）。"""
    out: list[str] = []
    if isinstance(node, list):
        for group in node:
            if isinstance(group, dict):
                for h in group.get("hooks") or []:
                    if isinstance(h, dict) and h.get("command"):
                        out.append(str(h["command"]))
            elif isinstance(group, str):
                out.append(group)
    return out


def register(data: dict, event: str, command: str) -> bool:
    """返回是否真的新增。已存在同名 hook 视为已注册。"""
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise SystemExit("设置文件里的 hooks 不是对象，停手（结构异常，不猜）")
    node = hooks.setdefault(event, [])
    if not isinstance(node, list):
        raise SystemExit(f"hooks.{event} 不是数组，停手（结构异常，不猜）")
    marker = str(HOOK)
    for cmd in existing_commands(node):
        if marker in cmd and f" {event} " in cmd:
            return False
    node.append({"hooks": [{"type": "command", "command": command}]})
    return True


def verify_test_event(platform: str) -> dict:
    """真跑一次 hook 并回读落盘，证明链路通而不只是文件写成功。"""
    import subprocess

    env = dict(os.environ)
    env.setdefault("SIQQIS_ACTIVITY_ROOT", str(REPO / "engine"))
    try:
        proc = subprocess.run(
            [sys.executable, str(HOOK), "SessionStart", platform],
            env=env, capture_output=True, text=True, timeout=30,
        )
    except Exception as exc:
        return {"ok": False, "error": f"hook 执行失败：{exc}"}
    root = Path(env["SIQQIS_ACTIVITY_ROOT"])
    state = root / "data" / "runtime" / "pet_activity.json"
    if proc.returncode != 0:
        return {"ok": False, "error": (proc.stderr or proc.stdout or "")[:300]}
    if not state.is_file():
        return {"ok": False, "error": f"hook 跑完但未落盘：{state}"}
    try:
        doc = json.loads(state.read_text(encoding="utf-8"))
    except ValueError:
        return {"ok": False, "error": f"落盘文件不是合法 JSON：{state}"}
    return {
        "ok": doc.get("platform") == platform,
        "state_file": str(state),
        "platform": doc.get("platform"),
        "state": doc.get("state"),
        "ts": doc.get("ts"),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", required=True, help="qoder | dsh（cursor 未验证，会明确拒绝）")
    ap.add_argument("--settings", default=None, help="覆盖设置文件路径（默认按宿主约定）")
    ap.add_argument("--python", default=sys.executable, help="写进 hook 命令的解释器路径")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    host = args.host.strip().lower()
    report: dict = {"ok": False, "host": host}

    if host in UNVERIFIED:
        report["error"] = (
            f"{host} 的 hook 注册 API 未真机验证，按契约停手、不猜格式写用户配置。"
            "见 docs/ai/HOOK_INSTALL_CONTRACT.md 的验证步骤。"
        )
        print(json.dumps(report, ensure_ascii=False) if args.json else report["error"])
        return 2
    if host not in HOSTS:
        report["error"] = f"未验证宿主：{host}。已支持：{', '.join(HOSTS)}"
        print(json.dumps(report, ensure_ascii=False) if args.json else report["error"])
        return 2

    path = settings_path(host, args.settings)
    platform = HOSTS[host]["platform"]
    data = load_json(path)

    added, skipped = [], []
    for event in EVENTS:
        cmd = command_for(event, platform, args.python)
        (added if register(data, event, cmd) else skipped).append(event)

    report.update({
        "settings": str(path),
        "platform": platform,
        "added": added,
        "skipped": skipped,
        "dry_run": bool(args.dry_run),
    })

    if args.dry_run:
        report["ok"] = True
        print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else report)
        return 0

    write_json_atomic(path, data)
    report["test"] = verify_test_event(platform)
    report["ok"] = bool(report["test"].get("ok"))
    if not report["ok"]:
        report["error"] = "设置已写入，但测试事件未通过；链路未验证，按未完成报。"

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"宿主 {host} → {path}")
        print(f"新增 {len(added)} 个事件，跳过 {len(skipped)} 个（已存在）")
        print(f"测试事件：{'通过' if report['ok'] else '未通过'} {report['test']}")
    return 0 if report["ok"] else 3


if __name__ == "__main__":
    raise SystemExit(main())