#!/usr/bin/env python3
"""发行载荷三层边界 · SSOT（release.payload.v1）。

判断一个文件在发行包里属于哪一层：

    L1_capability  能力层 —— 引擎代码、门禁链路、记忆机制、KG、路由、观测
    L2_factory     出厂态 —— 能力的初始配置与种子，装完即可用
    L3_user_data   用户数据 —— 用户使用中长出来的东西，**发行包里必须为空**

核心规则：**`data/` 下默认全部是 L3，只有显式列出的出厂态子目录才是 L2。**
这条 deny-by-default 是 2026-12 那次泄漏（25 文件 / ~140KB 治理与会话数据随包）
的直接对策：按目录名猜白名单会漏，默认拒绝才不会漏。

用法：
    python scripts/payload_scope.py check <root>     # 检查边界（G2 门）
    python scripts/payload_scope.py classify <path>  # 单路径归类
    python scripts/payload_scope.py stats <root>     # 分层统计
    python scripts/payload_scope.py selftest         # 自测（不依赖真实树）
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

L1 = "L1_capability"
L2 = "L2_factory"
L3 = "L3_user_data"
UNKNOWN = "unknown"

# ── G-2 断言：发行引擎运行链上不许再有指向 8888 的出站引用（2026-12-12 D 节）──
# 病灶回顾：8099 曾把 /api/dawangshan/* 与 /api/siqqis/* 整体转发给 AIOS_ADMIN_HOST
# （默认 http://127.0.0.1:8888），而发行包里根本没有那个生命服务 → 干净设备整面 502。
# 这条断言就是防它偷偷回来的钉子。
#
# 边界（写死在代码里，不用口头约定）：
#   - 只扫**运行链**目录（见 PORT_SCAN_DIRS）+ 引擎根目录下的散装 .py；
#   - 只认**出站形态**（scheme://host:8888 / 127.0.0.1:8888 / localhost:8888），
#     裸 "8888" 不算——`api/serve.py --port` 的默认值那种是**监听端口**，不是转发；
#   - .py 走 AST，注释天然不算、docstring 也排除（只有可执行字符串才可能是真转发）；
#   - scripts/ / deploy/ / config/ / static/ 不在范围内：那是开发工具与声明表，
#     它们指向本机 8888 是**开发语义**，不是发行链路的取数路径（残留清单仍会打印，供人工判读）。
LEGACY_LIFE_PORT = 8888
PORT_SCAN_DIRS = (
    "king_console", "daemon", "services", "agents", "core", "utils", "events",
    "auth", "database", "models", "schemas", "contracts", "observability",
    "aios", "kernel",
)
PORT_SCAN_SUFFIXES = {".py", ".js", ".mjs", ".ps1", ".sh", ".bat", ".cmd"}
PORT_REF_RE = re.compile(
    r"(?:https?://[^\s\"'()]*?:8888(?:\b|/)|127\.0\.0\.1:8888\b|localhost:8888\b)"
)

# ── L2 出厂态：data/ 下仅这些子目录可以随包 ──────────────────────────────
# 注意：aios_capability_exports / thinking_framework 含实例信息，标 REVIEW 需人工核。
FACTORY_SEED_DIRS = {
    "config",
    "aios_capability_exports",
    "thinking_framework",
    "prompt_assembly",
}
FACTORY_SEED_REVIEW = {"aios_capability_exports", "thinking_framework"}

# ── L3 用户数据目录名（出现在任意层级即判 L3）────────────────────────────
L3_DIR_NAMES = {
    "data",
    "_hot_data",
    "logs",
    "session_runtime",
    "session",
    "session_context",
    "session_memory",
    "agent_memory",
    "king_evolution",
    "kal_inner_life",
    "homecoming",
    "brotherhood",
    "family_crypto",
    "family_doorbell",
    "offspring_capsules",
    "vectors",
    "checkpoints",
    "debug_snapshots",
    "debug_sessions",
    "browser_sessions",
    "cost",
    "metrics",
    "task_graph",
    "execution",
    "dispatch",
    "gateway",
    "memory_bus_snapshots",
    "chain_logs",
    "cognitive_distill",
    "context_cache",
    "governance",
    "runs",
}

# ── L3 文件特征 ─────────────────────────────────────────────────────────
L3_SUFFIXES = {".bak", ".log", ".pyc", ".tmp", ".stamp"}
L3_NAMES = {"personal_notes.json"}

# ── L2 根文件（引擎根部的依赖与配置清单）────────────────────────────────
L2_ROOT_FILES = {
    "requirements.txt",
    "requirements-code-facts.txt",
    "pyproject.toml",
    "alembic.ini",
    "ruff.toml",
}

_DEAD_PATH = Path(__file__).resolve().parent / "payload_deadcode.json"

# 代码根：这些目录下的同名子目录（governance/、execution/、session/…）是**代码**，
# 不是用户数据。2026-12 首版扫描曾把 engine/scripts/governance/ 误判成 L3，
# 就是因为没区分"代码根下的命名"和"运行时根下的命名"。
CODE_ROOTS = {
    "scripts",
    "aios",
    "utils",
    "daemon",
    "agents",
    "services",
    "models",
    "auth",
    "database",
    "core",
    "events",
    "contracts",
    "king_console",
    "sdk",
    "tools",
    "tests",
    "test",
}

# 不属于"载荷内容"的目录：版本库内部、字节码缓存、依赖与构建产物。
# 发行打包本就不会封这些，扫描时必须剪掉，否则 L3 计数被噪声淹没。
PRUNE_DIRS = {
    ".git",
    "__pycache__",
    "node_modules",
    ".venv",
    ".pytest_cache",
    ".mypy_cache",
    "dist",
}


def load_deadcode() -> set[str]:
    try:
        data = json.loads(_DEAD_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    return set(data.get("paths") or [])


DEADCODE = load_deadcode()


def _parts(rel: str) -> list[str]:
    return [p for p in rel.replace("\\", "/").split("/") if p and p != "."]


def classify(rel: str) -> str:
    """把相对路径归到 L1/L2/L3。"""
    parts = _parts(rel)
    if not parts:
        return UNKNOWN
    lower = [p.lower() for p in parts]
    name = lower[-1]

    # 1) 文件特征优先（备份/日志/私有笔记一律 L3，不管在哪）
    if Path(name).suffix in L3_SUFFIXES or name in L3_NAMES:
        return L3

    # 2) data/ 之下：deny-by-default，只有出厂态白名单是 L2
    if "data" in lower:
        idx = lower.index("data")
        rest = lower[idx + 1 :]
        if not rest:
            return L3  # data 目录本身
        if rest[0] in FACTORY_SEED_DIRS:
            return L2
        return L3

    # 3) 其他用户数据目录名：只在前两层判定，且整条路径不能落在代码根之下
    if not any(p in CODE_ROOTS for p in lower):
        if any(p in L3_DIR_NAMES and p != "data" for p in lower[:2]):
            return L3

    # 4) 引擎根部出厂态清单
    if name in {f.lower() for f in L2_ROOT_FILES}:
        return L2

    # 5) 其余 = 能力层
    return L1


def is_dead(rel: str) -> bool:
    norm = rel.replace("\\", "/")
    if norm.startswith("engine/"):
        norm = norm[len("engine/") :]
    return norm in DEADCODE


def _in_port_scan_scope(rel: str) -> bool:
    parts = _parts(rel)
    if not parts:
        return False
    if len(parts) == 1:
        return parts[0].endswith(".py")
    return parts[0] in PORT_SCAN_DIRS


def _py_executable_strings(text: str) -> list[str]:
    """取 Python 源码里"会被执行到"的字符串常量：注释没有、docstring 排除。"""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return [
            ln.strip()
            for ln in text.splitlines()
            if PORT_REF_RE.search(ln) and not ln.lstrip().startswith("#")
        ]
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None) or []
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                docstrings.add(id(body[0].value))
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) in docstrings:
                continue
            if PORT_REF_RE.search(node.value):
                out.append(node.value.strip()[:160])
    return out


def port_refs(path: Path) -> list[str]:
    """单个文件里的 8888 出站引用（注释/文档不计）。"""
    if path.suffix not in PORT_SCAN_SUFFIXES:
        return []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    if path.suffix == ".py":
        return _py_executable_strings(text)
    hits: list[str] = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith(("#", "//", "*", "rem ", "REM ")):
            continue
        if PORT_REF_RE.search(line):
            hits.append(s[:160])
    return hits


def scan(root: Path) -> dict:
    root = root.resolve()
    layers: Counter[str] = Counter()
    violations: list[str] = []
    dead_included: list[str] = []
    port_hits: list[dict] = []
    for p in root.rglob("*"):
        if not p.is_file():
            continue
        rel = str(p.relative_to(root))
        if any(part in PRUNE_DIRS for part in _parts(rel)):
            continue
        layer = classify(rel)
        layers[layer] += 1
        if layer == L3:
            violations.append(rel.replace("\\", "/"))
        if is_dead(rel):
            dead_included.append(rel.replace("\\", "/"))
        if layer == L1 and _in_port_scan_scope(rel):
            for hit in port_refs(p):
                port_hits.append({"file": rel.replace("\\", "/"), "hit": hit})
    return {
        "root": str(root),
        "total_files": sum(layers.values()),
        "layers": dict(layers),
        "l3_violations": sorted(violations),
        "l3_count": len(violations),
        "dead_included": sorted(dead_included),
        "dead_count": len(dead_included),
        "deadcode_known": len(DEADCODE),
        "review_dirs": sorted(FACTORY_SEED_REVIEW),
        "legacy_life_port_refs": port_hits,
        "legacy_life_port_count": len(port_hits),
    }


def check(root: Path, *, strict: bool = False) -> dict:
    report = scan(root)
    port_ok = (not strict) or report["legacy_life_port_count"] == 0
    ok = report["l3_count"] == 0 and (not strict or report["dead_count"] == 0) and port_ok
    report["ok"] = ok
    report["strict"] = strict
    if report["l3_count"]:
        report["fail_reason"] = f"G2 不过：发现 {report['l3_count']} 个 L3 用户数据文件"
    elif strict and report["dead_count"]:
        report["fail_reason"] = f"strict 不过：发现 {report['dead_count']} 个已知死码文件"
    elif not port_ok:
        report["fail_reason"] = (
            f"strict 不过：运行链上仍有 {report['legacy_life_port_count']} 处指向 8888 的出站引用"
            f"（G-2 要求 0）"
        )
    return report


def _selftest() -> int:
    cases = [
        ("engine/scripts/agent/agent_router.py", L1),
        ("engine/aios/src/aios/api/serve.py", L1),
        ("engine/requirements.txt", L2),
        ("engine/data/config/pet.json", L2),
        ("engine/data/aios_capability_exports/capability_pack.json", L2),
        ("engine/scripts/governance/check_release.py", L1),
        ("engine/scripts/session/session_manager.py", L1),
        ("engine/scripts/agent/execution_client_error.py", L1),
        ("engine/_hot_data/data/king_evolution/daemon.log", L3),
        ("engine/data/governance/latest_check.json", L3),
        ("engine/data/king_evolution/king-chat.json", L3),
        ("engine/data/agent_memory/nine_d_memories.json", L3),
        ("engine/data/session_runtime/gate_full_packet.json", L3),
        ("engine/logs/run.log", L3),
        ("data/config.json", L3),
        ("engine/data/king_evolution/king-chat.json.bak", L3),
        ("engine/data/king_evolution/personal_notes.json", L3),
    ]
    failed = 0
    for rel, want in cases:
        got = classify(rel)
        flag = "ok " if got == want else "FAIL"
        if got != want:
            failed += 1
        print(f"[selftest] {flag} {rel}  want={want} got={got}")

    # 目录扫描自测：一个 L3 文件就该让 check 失败
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "engine" / "scripts").mkdir(parents=True)
        (root / "engine" / "scripts" / "ok.py").write_text("x", encoding="utf-8")
        (root / "engine" / "data" / "king_evolution").mkdir(parents=True)
        (root / "engine" / "data" / "king_evolution" / "king-chat.json").write_text("{}", encoding="utf-8")
        rep = check(root)
        if rep["ok"] or rep["l3_count"] != 1:
            failed += 1
            print(f"[selftest] FAIL 泄漏树应被拒，got ok={rep['ok']} l3={rep['l3_count']}")
        else:
            print("[selftest] ok  泄漏树被正确拒绝")

        clean = Path(td) / "clean"
        (clean / "engine" / "data" / "config").mkdir(parents=True)
        (clean / "engine" / "data" / "config" / "pet.json").write_text("{}", encoding="utf-8")
        rep2 = check(clean)
        if not rep2["ok"]:
            failed += 1
            print(f"[selftest] FAIL 干净树应通过，got {rep2.get('fail_reason')}")
        else:
            print("[selftest] ok  干净树通过")

    print(f"[selftest] {'PASS' if failed == 0 else f'FAIL ({failed})'}")
    return 0 if failed == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="发行载荷三层边界（release.payload.v1）")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_check = sub.add_parser("check", help="检查边界（G2 门）")
    p_check.add_argument("root", nargs="?", default=".")
    p_check.add_argument("--strict", action="store_true", help="同时拒绝已知死码文件")
    p_check.add_argument("--json", action="store_true")

    p_cls = sub.add_parser("classify", help="单路径归类")
    p_cls.add_argument("path")

    p_stats = sub.add_parser("stats", help="分层统计")
    p_stats.add_argument("root", nargs="?", default=".")
    p_stats.add_argument("--json", action="store_true")

    sub.add_parser("selftest", help="自测")

    args = parser.parse_args()

    if args.cmd == "classify":
        print(classify(args.path))
        return 0

    if args.cmd == "selftest":
        return _selftest()

    root = Path(args.root)
    if not root.exists():
        print(f"[payload] 路径不存在: {root}", file=sys.stderr)
        return 2

    if args.cmd == "stats":
        rep = scan(root)
        if args.json:
            print(json.dumps({k: v for k, v in rep.items() if k != "l3_violations"}, ensure_ascii=False, indent=2))
        else:
            print(f"root={rep['root']}")
            print(f"total={rep['total_files']}")
            for layer in (L1, L2, L3, UNKNOWN):
                if rep["layers"].get(layer):
                    print(f"  {layer:<14} {rep['layers'][layer]:>6}")
            print(f"已知死码随包={rep['dead_count']} / deny list={rep['deadcode_known']}")
        return 0

    # check
    rep = check(root, strict=args.strict)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(f"[payload] root={rep['root']}")
        print(f"[payload] 文件总数 {rep['total_files']}  "
              f"L1={rep['layers'].get(L1, 0)} L2={rep['layers'].get(L2, 0)} L3={rep['layers'].get(L3, 0)}")
        if rep["l3_count"]:
            print(f"[payload] ❌ L3 用户数据 {rep['l3_count']} 个（示例前 5）:")
            for rel in rep["l3_violations"][:5]:
                print(f"    - {rel}")
        else:
            print("[payload] ✅ 无 L3 用户数据随包")
        if rep["dead_count"]:
            print(f"[payload] ⚠️ 已知死码随包 {rep['dead_count']} 个"
                  f"（{'strict 已拒绝' if args.strict else '未计入门禁'}）")
        if rep["legacy_life_port_count"]:
            print(f"[payload] ❌ 运行链上仍有 8888 出站引用 {rep['legacy_life_port_count']} 处"
                  f"（G-2 要求 0）:")
            for item in rep["legacy_life_port_refs"][:10]:
                print(f"    - {item['file']} :: {item['hit']}")
        else:
            print("[payload] ✅ 运行链上无 8888 出站引用（G-2）")
        print(f"[payload] {'PASS' if rep['ok'] else 'FAIL'}"
              + (f" · {rep.get('fail_reason')}" if not rep["ok"] else ""))
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())