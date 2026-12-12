#!/usr/bin/env python3
"""硅炁桌宠 · 一键安装器。

把「源码仓」变成「可运行的产品目录」，一条命令跑完四步：

    1. 装引擎    build/stage → <产品根>/engine（跳过所有用户数据与工具目录）
    2. 校验      engine 入口 + init 模板 + 引导脚本齐备
    3. 引导      scripts/init_pet.py → 生成 ONBOARDING_PROFILE / START_HERE / init_session
    4. 冒烟      payload 边界（G2）+ 引擎入口探活

路径契约（2026-12-12 定）：
    ROOT    = 产品根（本脚本所在仓的根）
    target  = ROOT/engine  —— 引擎装这里，不污染产品根
    init 永远跑在 ROOT，不在 target

用法：
    python scripts/install.py                     # 全自动：找 build/stage → 装 → 引导 → 冒烟
    python scripts/install.py --skip-smoke        # 只装不冒烟（CI 快路径）
    python scripts/install.py --payload X --target Y
    python scripts/install.py --name "小王" --call-me 老王 --self-style 我   # 直接带入引导答案
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import payload_scope as scope  # noqa: E402

DEFAULT_PAYLOAD = ROOT / "build" / "stage"
DEFAULT_TARGET = ROOT / "engine"
ENTRY = "king_agent_daemon.py"


def is_protected(rel: Path) -> bool:
    """只拒绝 L3 用户数据。

    这里**必须**复用 payload_scope 的判据，不能用「目录名叫 data/governance 就跳」的
    粗规则——那会把 `scripts/governance/` 下的能力代码一起跳掉（实测少拷 240 个文件，
    引擎表面能起、实际残废）。
    """
    return scope.classify(str(rel).replace("\\", "/")) == scope.L3


def copy_payload(payload: Path, target: Path) -> dict:
    copied = 0
    skipped: list[str] = []
    target.mkdir(parents=True, exist_ok=True)
    for src in sorted(payload.rglob("*")):
        if not src.is_file():
            continue
        rel = src.relative_to(payload)
        if is_protected(rel):
            skipped.append(str(rel).replace("\\", "/"))
            continue
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        copied += 1
    return {"copied": copied, "skipped_count": len(skipped), "skipped_sample": skipped[:10]}


def verify(root: Path, target: Path) -> dict:
    checks = {
        "engine_entry": (target / ENTRY).exists(),
        "engine_pkg": (target / "kernel" / "__init__.py").exists(),
        "init_templates": (root / "init" / "ONBOARDING_PROMPTS.md").exists(),
        "init_script": (root / "scripts" / "init_pet.py").exists(),
        "launcher": (root / "scripts" / "launch_engine.py").exists(),
    }
    return {"ok": all(checks.values()), "checks": checks}


def run_init(root: Path, force: bool, extra: list[str]) -> dict:
    script = root / "scripts" / "init_pet.py"
    if not script.exists():
        return {"ok": False, "error": "init_script_missing"}
    cmd = [sys.executable, str(script), "--json"]
    if force:
        cmd.append("--force")
    cmd.extend(extra)
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        cmd, cwd=str(root), capture_output=True, text=True,
        encoding="utf-8", errors="replace", env=env,
    )
    stdout = proc.stdout or ""
    detail = None
    if stdout.strip():
        try:
            detail = json.loads(stdout)
        except json.JSONDecodeError:
            detail = {"raw": stdout.strip()[:400]}
    # 2026-12-12 修复：`profile_exists` 是**重装时的正常态**，不是失败。
    # init_pet 的契约是"不覆盖用户已经答过的引导"，所以第二次安装必然退出码 2 + 这个 error；
    # 旧实现把它算成失败 → 每次升级引擎都报 [install] FAIL，把真事故淹掉。
    already = isinstance(detail, dict) and detail.get("error") == "profile_exists"
    return {
        "ok": proc.returncode == 0 or already,
        "returncode": proc.returncode,
        "already_initialized": already,
        "detail": detail,
    }


def run_cmd(cmd: list[str], cwd: Path) -> dict:
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        cmd, cwd=str(cwd), capture_output=True, text=True,
        encoding="utf-8", errors="replace", env=env,
    )
    tail = (proc.stderr or "").strip().splitlines()
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "stdout_tail": (proc.stdout or "").strip().splitlines()[-1:] or [],
        "stderr_tail": tail[-1:] or [],
    }


def run_smoke(root: Path, target: Path, payload: Path) -> dict:
    """冒烟：载荷边界（G2）+ 安装目录入口可起。

    2026-12-12 修复（链路修复副产物）：G2 断言的对象是**载荷**（build/stage），不是安装目录。
    安装目录只要跑过一次，就会合法地积累 `_hot_data/`、`logs/`、`data/` 等 L3 用户数据，
    拿它去跑 `payload_scope check --strict` 必然 FAIL —— 结果是"装成功却报失败"，
    每次重装都像一次事故。安装目录这边只验"入口还在、还能探活"。
    """
    scope = run_cmd(
        [sys.executable, str(root / "scripts" / "payload_scope.py"), "check", str(payload), "--strict"],
        root,
    )
    launch = run_cmd(
        [sys.executable, str(root / "scripts" / "launch_engine.py"),
         "--engine-dir", str(target), "--status"],
        root,
    )
    return {
        "ok": scope["ok"] and launch["ok"],
        "payload_root": str(payload),
        "payload": scope,
        "entry": launch,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="硅炁桌宠 · 一键安装器")
    ap.add_argument("--payload", default="", help="引擎载荷目录（默认 build/stage）")
    ap.add_argument("--target", default="", help="引擎安装目录（默认 <产品根>/engine）")
    ap.add_argument("--skip-init", action="store_true", help="跳过引导")
    ap.add_argument("--skip-smoke", action="store_true", help="跳过冒烟")
    ap.add_argument("--force-init", action="store_true", help="覆盖已有初始化设定")
    ap.add_argument("--json", action="store_true")
    args, passthrough = ap.parse_known_args()

    root = ROOT
    target = Path(args.target).resolve() if args.target else DEFAULT_TARGET
    payload = Path(args.payload).resolve() if args.payload else DEFAULT_PAYLOAD

    result: dict = {"ok": False, "root": str(root), "target": str(target), "steps": []}

    if not payload.exists():
        result["error"] = "payload_missing"
        result["message"] = (
            f"载荷不存在: {payload}\n"
            f"请先构建：python scripts/build_engine.py --src <引擎源> --out build/stage --smoke"
        )
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else f"[install] {result['message']}")
        return 2

    copy_info = copy_payload(payload, target)
    result["steps"].append({"step": "copy", **copy_info})

    verify_info = verify(root, target)
    result["steps"].append({"step": "verify", **verify_info})
    if not verify_info["ok"]:
        result["error"] = "verify_failed"
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(f"[install] 校验失败: {verify_info['checks']}", file=sys.stderr)
        return 3

    if args.skip_init:
        result["steps"].append({"step": "init", "skipped": True})
    else:
        init_info = run_init(root, args.force_init, passthrough)
        result["steps"].append({"step": "init", **init_info})

    if args.skip_smoke:
        result["steps"].append({"step": "smoke", "skipped": True})
        smoke_ok = True
    else:
        smoke_info = run_smoke(root, target, payload)
        result["steps"].append({"step": "smoke", **smoke_info})
        smoke_ok = smoke_info["ok"]

    init_ok = next(
        (s.get("ok", True) for s in result["steps"] if s["step"] == "init"), True
    )
    result["ok"] = bool(init_ok and smoke_ok)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"[install] 引擎 → {target}")
        for s in result["steps"]:
            if s["step"] == "copy":
                print(f"  拷贝 {s['copied']} 文件，跳过 {s['skipped_count']} 个受保护路径")
            elif s["step"] == "verify":
                print(f"  校验: {'通过' if s['ok'] else '失败 ' + str(s['checks'])}")
            elif s["step"] == "init":
                if s.get("skipped"):
                    print("  引导: 跳过")
                elif s.get("already_initialized"):
                    print("  引导: 已存在（保留原设定，未覆盖）")
                else:
                    print(f"  引导: {'已生成四件套' if s['ok'] else '失败'}")
            elif s["step"] == "smoke":
                if s.get("skipped"):
                    print("  冒烟: 跳过")
                else:
                    print(f"  边界(载荷): {'PASS' if s['payload']['ok'] else 'FAIL'}  ·  入口(安装目录): {'PASS' if s['entry']['ok'] else 'FAIL'}")
        print(f"[install] {'PASS' if result['ok'] else 'FAIL'}")
        if result["ok"]:
            print("[install] 下一步: 打开 START_HERE.md 按 6 步走；或 npm run launch:engine")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())