#!/usr/bin/env python3
"""引擎打包器（C2）：把工作仓的引擎变成发行仓的「裸引擎」。

四件事，按顺序：
    1. 三层裁剪   —— 复用 payload_scope：只带 L1 + L2，L3 一律不进
    2. 死码排除   —— 复用 payload_deadcode.json（285 条）
    3. D3 重写    —— aios → kernel（目录名 + 文本引用），受保护令牌除外
    4. import 冒烟 —— 重写后必须能 import，否则产物不可发布

设计要点：
- **改打包产线，不改工作仓**。源仓保持原名，发行产物是无名裸引擎。
- **广义重写优于精准重写**：静态 import、字符串点号、路径串、sys.path 共 400+ 处，
  逐类正则极易漏；这里用"整词替换 + 受保护令牌占位"兜住全部形态。
- **受保护令牌**是那些被外部宿主/协议约定死的标识符（env 名、协议 tag），
  改了会断链，必须原样保留并单独登记。

用法：
    python scripts/build_engine.py --src F:/siqqis/engine --out build/stage/engine
    python scripts/build_engine.py --src ... --out ... --no-rewrite
    python scripts/build_engine.py --src ... --out ... --smoke
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import tempfile
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import payload_scope as scope  # noqa: E402

# ── 重写映射（保序：先大写，再首字母大写，最后小写）────────────────────
RENAME_MAP = (("AIOS", "KERNEL"), ("Aios", "Kernel"), ("aios", "kernel"))
PKG_FROM, PKG_TO = "aios", "kernel"

# ── 受保护令牌：被外部宿主或已发布协议约定，改了就断链 ───────────────────
PROTECTED_TOKENS = (
    "AIOS_HOST_SESSION",
    "AIOS_ALLOW_IMPLICIT_RETURN",
    "AIOS_SKIP_NSSM_GUARD",
    "AIOS_ROUTER_STDOUT_FULL",
    "AIOS_TOOL_SEQUENCE_DISABLE",
    "AIOS-MANIFEST-1",
    "AIOS_ROUTER_STATE",
)

TEXT_SUFFIXES = {
    ".py", ".json", ".jsonl", ".md", ".mdc", ".toml", ".yaml", ".yml",
    ".txt", ".cfg", ".ini", ".sh", ".ps1", ".bat", ".cmd", ".mjs", ".js", ".html", ".css",
}

RESIDUE_RE = re.compile(r"aios", re.IGNORECASE)

# ── 保守重写：只动"确定的"，其余留给人工 ────────────────────────────────
# 依据 qwen4 评审：字符串里的 `aios.rules.gates` 与文件名 `governance_gates.py`
# 不一致，说明它是**逻辑 ID / 注册键**而非可导入路径；盲替换会静默断链。
IMPORT_LINE = re.compile(r"^(\s*)(from|import)\s+aios(\b[\w.]*)", re.M)
STRING_LIT = re.compile(r"""(["'])((?:(?!\1).)*?)\1""")
SYS_PATH_LIT = re.compile(r"""sys\.path\.(?:insert|append)\(\s*[^,]+,\s*(["'])([^"']+)\1""")

# ── import 冒烟的默认靶子（2026-12-12 链路修复 B 节）────────────────────
# 8099 发行引擎要**原生**承载 /api/dawangshan/* 与 /api/siqqis/*，所以这四个 router
# 必须在产物里能 import。它们曾被两次静默搞坏，且两次都逃过了「只冒烟 serve/data_service」：
#   ① 死码裁剪把 *_body 的活依赖（life_rhythm / north_star_truth）当死码排除；
#   ② 包名重写把 `aios.src.aios.X` 改成不存在的 `kernel.src.aios.X`。
# 放默认靶子＝让这类回归在打包时就炸，而不是等干净设备上 502。
DEFAULT_SMOKE_TARGETS = [
    f"{PKG_TO}.api.serve",
    f"{PKG_TO}.data_service",
    f"{PKG_TO}.api.mother_projection_router",
    f"{PKG_TO}.api.dawangshan_router",
    f"{PKG_TO}.services.siqqis.body_projection",
    f"{PKG_TO}.services.siqqis.chat_projection",
    # 2026-12-12 断流修复：生命面（/api/siqqis/life）。它只活在母仓 serve.py 里，
    # 引擎源仓长期没有这份文件；D-1 拆转发帘后桌宠立刻判"断流"。
    f"{PKG_TO}.services.siqqis.life_projection",
]


def _rewrite_string_literal(body: str) -> str:
    """只重写"看起来是真实路径或包目录名"的字符串；点号逻辑 ID 原样保留。"""
    # 裸包名：如 os.path.join(_THIS_DIR, "src", "aios") —— 目录已改名，必须同步。
    # 依据：aios/__init__.py 用 __path__.append() 合并双层包，这里漏改会让内层不可达。
    if body == "aios":
        return "kernel"
    looks_like_path = (
        "aios/src" in body
        or ("/" in body and ("aios/" in body or "/aios" in body))
    )
    if not looks_like_path:
        return body
    return body.replace("aios/", "kernel/").replace("/aios", "/kernel")


def rewrite_text_conservative(text: str) -> str:
    body, _ = protect(text)

    def _import_sub(m: re.Match) -> str:
        # 2026-12-12 链路修复：只换首段的旧写法，会把 `from aios.src.aios.X import` 改成
        # `kernel.src.aios.X` —— 产物里根本不存在 `src/aios`（重写后是 src/kernel），
        # 于是这条 import 在发行包里 100% ModuleNotFoundError（app.py 的 cognitive_distill
        # 与 blocks_body 的 scripts 引用都踩到过）。这一段里后续的 `.aios` 也必须同步换掉。
        tail = re.sub(r"\.aios(?=\.|$)", f".{PKG_TO}", m.group(3))
        return f"{m.group(1)}{m.group(2)} {PKG_TO}{tail}"

    body = IMPORT_LINE.sub(_import_sub, body)

    def _str_sub(m: re.Match) -> str:
        quote, inner = m.group(1), m.group(2)
        return f"{quote}{_rewrite_string_literal(inner)}{quote}"

    body = STRING_LIT.sub(_str_sub, body)
    return unprotect(body)


def rewrite_text_broad(text: str) -> str:
    body, _ = protect(text)
    for src, dst in RENAME_MAP:
        body = body.replace(src, dst)
    return unprotect(body)


def protect(text: str) -> tuple[str, list[str]]:
    saved: list[str] = []
    for i, token in enumerate(PROTECTED_TOKENS):
        marker = f"\x00PROT{i}\x00"
        while token in text:
            text = text.replace(token, marker, 1)
            saved.append(token)
    return text, saved


def unprotect(text: str) -> str:
    for i, token in enumerate(PROTECTED_TOKENS):
        text = text.replace(f"\x00PROT{i}\x00", token)
    return text


def rewrite_rel(rel: Path) -> Path:
    parts = [PKG_TO if p == PKG_FROM else p for p in rel.parts]
    return Path(*parts)


def build(src: Path, out: Path, *, rewrite: bool, clean: bool, mode: str = "conservative") -> dict:
    if clean and out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)

    copied = 0
    skipped_l3 = 0
    skipped_dead = 0
    skipped_prune = 0
    rewritten = 0
    dead = scope.DEADCODE

    for p in sorted(src.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(src)
        parts = rel.parts
        if any(part in scope.PRUNE_DIRS for part in parts):
            skipped_prune += 1
            continue
        layer = scope.classify(str(rel).replace("\\", "/"))
        if layer == scope.L3:
            skipped_l3 += 1
            continue
        if str(rel).replace("\\", "/") in dead:
            skipped_dead += 1
            continue

        dest_rel = rewrite_rel(rel) if rewrite else rel
        dest = out / dest_rel
        dest.parent.mkdir(parents=True, exist_ok=True)

        if rewrite and p.suffix.lower() in TEXT_SUFFIXES:
            try:
                text = p.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                shutil.copy2(p, dest)
                copied += 1
                continue
            new = (
                rewrite_text_broad(text) if mode == "broad" else rewrite_text_conservative(text)
            )
            if new != text:
                rewritten += 1
            dest.write_text(new, encoding="utf-8")
        else:
            shutil.copy2(p, dest)
        copied += 1

    return {
        "copied": copied,
        "skipped_l3": skipped_l3,
        "skipped_dead": skipped_dead,
        "skipped_prune": skipped_prune,
        "rewritten_files": rewritten,
    }


def residue(out: Path) -> dict:
    """统计产物里残留的 aios 字样，并区分受保护与非受保护。"""
    hits = {"total": 0, "protected": 0, "samples": []}
    for p in out.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for m in RESIDUE_RE.finditer(text):
            hits["total"] += 1
            ctx = text[max(0, m.start() - 30) : m.end() + 30].replace("\n", " ")
            is_prot = any(tok in ctx for tok in PROTECTED_TOKENS)
            if is_prot:
                hits["protected"] += 1
            elif len(hits["samples"]) < 10:
                hits["samples"].append(f"{p.relative_to(out)} :: {ctx.strip()[:80]}")
    return hits


def smoke(out: Path, targets: list[str]) -> dict:
    results = []
    env_paths = [str(out), str(out / PKG_TO / "src")]
    import os

    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(env_paths + [env.get("PYTHONPATH", "")])
    env["PYTHONIOENCODING"] = "utf-8"
    # 冒烟会 import 产物里的模块，默认会在产物目录里生成 __pycache__。
    # 用 PYCACHEPREFIX 把字节码导到临时目录，产物保持干净（否则 install 时
    # 会出现「跳过 5 个 .pyc」这种噪声，且产物带编译残留）。
    pycache = tempfile.mkdtemp(prefix="engine-pycache-")
    env["PYTHONPYCACHEPREFIX"] = pycache
    for target in targets:
        proc = subprocess.run(
            [sys.executable, "-c", f"import {target}"],
            cwd=str(out),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        results.append(
            {
                "target": target,
                "ok": proc.returncode == 0,
                "error": (proc.stderr or "").strip().splitlines()[-1][:200] if proc.returncode else None,
            }
        )
    return {"results": results, "ok": all(r["ok"] for r in results)}


def entry_smoke(out: Path, entry: str, timeout: int = 90) -> dict:
    """入口级冒烟：真的把入口进程跑起来（--status 模式，不常驻）。

    比 import 冒烟更硬：它验证整条入口 import 链 + 参数解析 + 首屏输出，
    能抓到「模块被误排除」这类只在启动时暴露的问题。
    """
    import os

    entry_path = out / entry
    if not entry_path.exists():
        return {"ok": False, "entry": entry, "error": f"入口不存在: {entry}"}
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env["SIQQIS_STANDALONE"] = "1"

    # 守护进程启动会真实写心跳/日志，且不认 ONETAKE_STORAGE_ROOT（实测仍写回
    # _hot_data/data/king_evolution/daemon.log）。为了既验证启动、又保证产物干净，
    # 冒烟在**产物的临时副本**里跑，跑完连同副作用一起删掉。
    workspace = Path(tempfile.mkdtemp(prefix="engine-smoke-"))
    sandbox = workspace / "stage"
    try:
        shutil.copytree(out, sandbox)
    except OSError as exc:
        shutil.rmtree(workspace, ignore_errors=True)
        return {"ok": False, "entry": entry, "error": f"冒烟沙箱创建失败: {exc}"}
    env["ONETAKE_STORAGE_ROOT"] = str(workspace / "storage")
    env["PYTHONPATH"] = str(sandbox)

    entry_path = sandbox / entry
    if not entry_path.exists():
        shutil.rmtree(workspace, ignore_errors=True)
        return {"ok": False, "entry": entry, "error": f"入口不存在: {entry}"}
    try:
        proc = subprocess.run(
            [sys.executable, entry, "--status"],
            cwd=str(sandbox),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        shutil.rmtree(workspace, ignore_errors=True)
        return {"ok": False, "entry": entry, "error": f"入口超时（>{timeout}s）"}
    finally:
        shutil.rmtree(workspace, ignore_errors=True)
    tail = (proc.stderr or "").strip().splitlines()
    return {
        "ok": proc.returncode == 0,
        "entry": entry,
        "returncode": proc.returncode,
        "stdout_head": (proc.stdout or "").strip()[:160],
        "error": tail[-1][:200] if tail else None,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="引擎打包器（三层裁剪 + D3 重写 + 冒烟）")
    ap.add_argument("--src", required=True, help="源引擎根（如 F:/siqqis/engine）")
    ap.add_argument("--out", required=True, help="产物根（如 build/stage/engine）")
    ap.add_argument("--no-rewrite", action="store_true", help="只裁剪不重写（对比用）")
    ap.add_argument(
        "--rewrite-mode",
        choices=("conservative", "broad"),
        default="conservative",
        help="conservative=只改 import 与真实路径串；broad=整词替换（有静默断链风险）",
    )
    ap.add_argument("--no-clean", action="store_true", help="不清理已有产物")
    ap.add_argument("--smoke", action="store_true", help="重写后跑 import 冒烟")
    ap.add_argument(
        "--entry-smoke",
        default="",
        help="入口级冒烟：对指定入口跑 --status（如 king_agent_daemon.py）",
    )
    ap.add_argument(
        "--smoke-target",
        action="append",
        default=[],
        help="冒烟目标模块，可多次；默认按包名自动给两条",
    )
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    src = Path(args.src)
    out = Path(args.out)
    if not src.exists():
        print(f"[build] 源不存在: {src}", file=sys.stderr)
        return 2

    stats = build(src, out, rewrite=not args.no_rewrite, clean=not args.no_clean, mode=args.rewrite_mode)
    report: dict = {
        "src": str(src),
        "out": str(out),
        "rewrite": not args.no_rewrite,
        "rewrite_mode": args.rewrite_mode,
        **stats,
    }

    report["residue"] = residue(out)

    if args.smoke:
        targets = args.smoke_target or DEFAULT_SMOKE_TARGETS
        report["smoke"] = smoke(out, targets)

    if args.entry_smoke:
        report["entry_smoke"] = entry_smoke(out, args.entry_smoke)

    ok = True
    unprotected = report["residue"]["total"] - report["residue"]["protected"]
    if unprotected > 0:
        # 保守模式下残留是**预期**的：点号逻辑 ID 与符号名需要人工逐条确认，
        # 不是失败，而是待办。broad 模式下残留才意味着改漏了。
        if args.rewrite_mode == "broad" and not args.no_rewrite:
            ok = False
            report["fail_reason"] = "产物仍残留非受保护的 aios 字样"
        else:
            report["residue_pending_review"] = unprotected
    if args.smoke and not report["smoke"]["ok"]:
        ok = False
        report["fail_reason"] = "import 冒烟未通过"
    if args.entry_smoke and not report.get("entry_smoke", {}).get("ok"):
        ok = False
        report["fail_reason"] = "入口级冒烟未通过"
    report["ok"] = ok

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"[build] {src} → {out}")
        print(f"  拷贝 {stats['copied']} 文件（重写 {stats['rewritten_files']}）")
        print(f"  跳过: L3={stats['skipped_l3']} 死码={stats['skipped_dead']} 工具目录={stats['skipped_prune']}")
        r = report["residue"]
        print(f"  残留 aios 字样: 共 {r['total']}（受保护 {r['protected']}）")
        for s in r["samples"]:
            print(f"    ! {s}")
        if args.smoke:
            for item in report["smoke"]["results"]:
                print(f"  smoke {item['target']}: {'OK' if item['ok'] else 'FAIL ' + str(item['error'])}")
        if args.entry_smoke:
            e = report.get("entry_smoke", {})
            print(f"  entry {e.get('entry')}: {'OK' if e.get('ok') else 'FAIL ' + str(e.get('error'))}")
            if e.get("stdout_head"):
                print(f"    out: {e['stdout_head'][:100]}")
        print(f"[build] {'PASS' if ok else 'FAIL · ' + report.get('fail_reason', '')}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())