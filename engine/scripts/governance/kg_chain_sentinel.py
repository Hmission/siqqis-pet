#!/usr/bin/env python3
"""kg_chain_sentinel.py — 知识链哨兵（P5 · 2026-11-17 锋利化手术）

四项哨兵（默认全跑，快检 <2s）：
  S1 GHOST_REF     教学面幽灵引用：AGENTS.md / kg-governor SKILL 教的 *.py 必须存在
  S2 DEAD_REF      死引用：全仓对 scripts.search.* 的 import（含函数内动态 import）必须可解析
  S3 RETIRED_WALL  退役墙：P0/P1 处决路径不得复活；主干/评测入口必须在位
  S4 METRICS_ORDER 单写者时序：主图 mtime 不得晚于 kg_metrics 超过 900s（多写者漂移信号）

用法:
  python scripts/governance/kg_chain_sentinel.py              # 全量快检
  python scripts/governance/kg_chain_sentinel.py --quiet      # 仅摘要行（pre-commit 用）
  python scripts/governance/kg_chain_sentinel.py --deep       # 追加主图↔metrics 计数深度对账（慢）
  python scripts/governance/kg_chain_sentinel.py --self-test  # 正负对照自检

退出码: 0=通过 / 1=违规 / 2=自检失败
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import tempfile
import time
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[2]

SCAN_ROOTS = ("scripts", "daemon", "tools", "king_console")
SKIP_PARTS = {"__pycache__", "output", "_archive", "tmp", "node_modules"}
TEACHING_SURFACES = ("AGENTS.md", ".qoder/skills/kg-governor/SKILL.md")
RETIRED_PATHS = (
    "scripts/search/graph_retriever.py",
    "scripts/search/kg_wenpu/rag_service.py",
    "scripts/search/kg_wenpu/rag_index_refresh.py",
    "siqqis_core/src/siqqis_core/mcp_servers/kg_wenpu_server.py",
)
PILLAR_PATHS = (
    "scripts/search/kg_wenpu/wenpu_core.py",
    "scripts/search/kg_eval.py",
    "config/kg_eval_golden.json",
)
METRICS_ORDER_TOLERANCE_S = 900

_CMD_RE = re.compile(r"python\s+((?:scripts|tools|\.qoder)[\w\\/.@\-]+\.py)")
_TICK_RE = re.compile(r"`((?:scripts|tools|\.qoder)/[\w./@\-]+\.py)`")


# ── S1 教学面幽灵引用 ─────────────────────────────────────────────
def check_ghost_refs(root: Path = ROOT) -> list[str]:
    problems: list[str] = []
    for rel in TEACHING_SURFACES:
        f = root / rel
        if not f.is_file():
            problems.append(f"S1 {rel}: 教学面文件缺失")
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        refs = set(_CMD_RE.findall(text)) | set(_TICK_RE.findall(text))
        for ref in sorted(refs):
            if "{" in ref or "<" in ref:
                continue
            if not (root / ref.replace("\\", "/")).is_file():
                problems.append(f"S1 {rel}: 教了不存在的脚本 {ref}")
    return problems


# ── S2 死引用（含函数内动态 import） ─────────────────────────────
def _module_targets(root: Path, dotted: str) -> tuple[Path | None, bool]:
    """dotted → (模块路径, 是否包)。scripts.search.a → scripts/search/a(.py|/__init__.py)"""
    p = root.joinpath(*dotted.split("."))
    if p.with_suffix(".py").is_file():
        return p.with_suffix(".py"), False
    if p.is_dir() and (p / "__init__.py").is_file():
        return p, True
    return None, False


def _star_target(root: Path, path: Path, node: ast.ImportFrom) -> Path | None:
    """解析 import * 的源模块文件（支持绝对与相对导入）。"""
    if node.level == 0:
        if not node.module:
            return None
        target, is_pkg = _module_targets(root, node.module)
        if target is None:
            return None
        return (target / "__init__.py") if is_pkg else target
    base = path.parent
    for _ in range(node.level - 1):
        base = base.parent
    if not node.module:
        init = base / "__init__.py"
        return init if init.is_file() else None
    p = base.joinpath(*node.module.split("."))
    if p.with_suffix(".py").is_file():
        return p.with_suffix(".py")
    if p.is_dir() and (p / "__init__.py").is_file():
        return p / "__init__.py"
    return None


def _collect_stmt(stmts, names: set, path: Path, root: Path, cache: dict, depth: int) -> None:
    """收集模块级语句块中的定义名（下钻 Try/If/For/With，不下钻函数/类体）。"""
    for node in stmts:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    names.add(t.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if alias.name != "*":
                    names.add(alias.asname or alias.name.split(".")[0])
            if isinstance(node, ast.ImportFrom) and any(a.name == "*" for a in node.names):
                src = _star_target(root, path, node)
                if src is not None:
                    sub = _top_names(src, cache, root, depth + 1)
                    if sub:
                        names |= sub
        elif isinstance(node, ast.Try):
            _collect_stmt(node.body, names, path, root, cache, depth)
            for handler in node.handlers:
                _collect_stmt(handler.body, names, path, root, cache, depth)
            _collect_stmt(node.orelse, names, path, root, cache, depth)
            _collect_stmt(node.finalbody, names, path, root, cache, depth)
        elif isinstance(node, ast.If):
            _collect_stmt(node.body, names, path, root, cache, depth)
            _collect_stmt(node.orelse, names, path, root, cache, depth)
        elif isinstance(node, (ast.For, ast.AsyncFor, ast.While)):
            _collect_stmt(node.body, names, path, root, cache, depth)
            _collect_stmt(node.orelse, names, path, root, cache, depth)
        elif isinstance(node, ast.With):
            _collect_stmt(node.body, names, path, root, cache, depth)


def _top_names(path: Path, cache: dict, root: Path = ROOT, depth: int = 0) -> set[str] | None:
    key = str(path)
    if key in cache:
        return cache[key]
    if depth > 4:
        return set()
    try:
        import warnings as _w

        with _w.catch_warnings():
            _w.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
    except SyntaxError:
        cache[key] = None
        return None
    names: set[str] = set()
    _collect_stmt(tree.body, names, path, root, cache, depth)
    cache[key] = names
    return names


def check_dead_refs(root: Path = ROOT) -> list[str]:
    problems: list[str] = []
    cache: dict = {}
    for top in SCAN_ROOTS:
        base = root / top
        if not base.is_dir():
            continue
        for py in base.rglob("*.py"):
            parts = set(py.parts)
            if parts & SKIP_PARTS:
                continue
            try:
                import warnings as _w

                with _w.catch_warnings():
                    _w.simplefilter("ignore", SyntaxWarning)
                    tree = ast.parse(py.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module and node.module.startswith("scripts.search"):
                    target, is_pkg = _module_targets(root, node.module)
                    if target is None:
                        problems.append(f"S2 {py.relative_to(root)}:{node.lineno}: 模块已不存在 {node.module}")
                        continue
                    for alias in node.names:
                        if alias.name == "*":
                            continue
                        if is_pkg:
                            sub_py = target / f"{alias.name}.py"
                            sub_pkg = target / alias.name / "__init__.py"
                            if sub_py.is_file() or sub_pkg.is_file():
                                continue
                            names = _top_names(target / "__init__.py", cache, root)
                            if names is None or alias.name in names:
                                continue
                            problems.append(f"S2 {py.relative_to(root)}:{node.lineno}: {node.module} 无导出 {alias.name}")
                        else:
                            names = _top_names(target, cache, root)
                            if names is None or alias.name in names:
                                continue
                            problems.append(f"S2 {py.relative_to(root)}:{node.lineno}: {node.module} 无导出 {alias.name}")
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.startswith("scripts.search"):
                            target, _ = _module_targets(root, alias.name)
                            if target is None:
                                problems.append(f"S2 {py.relative_to(root)}:{node.lineno}: 模块已不存在 {alias.name}")
    return problems


# ── S3 退役墙 + 主干在位 ────────────────────────────────────────
def check_retired(root: Path = ROOT) -> list[str]:
    problems: list[str] = []
    for rel in RETIRED_PATHS:
        if (root / rel).exists():
            problems.append(f"S3 退役路径复活: {rel}")
    for rel in PILLAR_PATHS:
        if not (root / rel).exists():
            problems.append(f"S3 主干/评测入口缺失: {rel}")
    return problems


# ── S4 单写者时序 + 深度计数对账 ────────────────────────────────
def check_metrics_order(root: Path = ROOT, deep: bool = False) -> list[str]:
    problems: list[str] = []
    graph = root / "data/knowledge_graph.json"
    metrics = root / "data/kg_metrics.json"
    if not graph.exists() or not metrics.exists():
        return []  # 产物缺失属构建态，不归哨兵管
    lag = graph.stat().st_mtime - metrics.stat().st_mtime
    if lag > METRICS_ORDER_TOLERANCE_S:
        problems.append(f"S4 主图晚于 kg_metrics {int(lag)}s（>{METRICS_ORDER_TOLERANCE_S}s，多写者漂移信号）")
    if deep:
        try:
            g = json.loads(graph.read_text(encoding="utf-8"))
            m = json.loads(metrics.read_text(encoding="utf-8"))
            counts = m.get("counts") or {}
            if counts.get("node_count") != len(g.get("nodes") or []):
                problems.append("S4-deep node_count 与主图漂移")
            if counts.get("edge_count") != len(g.get("edges") or []):
                problems.append("S4-deep edge_count 与主图漂移")
        except (OSError, json.JSONDecodeError) as exc:
            problems.append(f"S4-deep 读取失败: {exc}")
    return problems


def run_all(root: Path = ROOT, deep: bool = False) -> list[str]:
    problems: list[str] = []
    problems += check_ghost_refs(root)
    problems += check_dead_refs(root)
    problems += check_retired(root)
    problems += check_metrics_order(root, deep=deep)
    return problems


# ── 自检：正负对照 ──────────────────────────────────────────────
def self_test() -> int:
    fails: list[str] = []

    def _expect(name: str, cond: bool) -> None:
        if not cond:
            fails.append(name)
        print(f"  [{'PASS' if cond else 'FAIL'}] {name}")

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        # S3 正对照：干净 fixture
        for rel in PILLAR_PATHS:
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text("x", encoding="utf-8")
        _expect("S3 正对照(主线在位, 墙空)通过", check_retired(root) == [])
        # S3 负对照：复活退役路径
        (root / RETIRED_PATHS[0]).write_text("x", encoding="utf-8")
        _expect("S3 负对照(退役路径复活)被抓", len(check_retired(root)) == 1)
        (root / RETIRED_PATHS[0]).unlink()

        # S1 负对照：教学面幽灵
        (root / "AGENTS.md").write_text("python scripts/nope_ghost.py\n", encoding="utf-8")
        (root / ".qoder/skills/kg-governor").mkdir(parents=True, exist_ok=True)
        (root / ".qoder/skills/kg-governor/SKILL.md").write_text("`scripts/search/real.py`\n", encoding="utf-8")
        _expect("S1 负对照(幽灵脚本)被抓", any("nope_ghost" in p for p in check_ghost_refs(root)))
        (root / "scripts/search").mkdir(parents=True, exist_ok=True)
        (root / "scripts/search/real.py").write_text("", encoding="utf-8")
        (root / "AGENTS.md").write_text("python scripts/search/real.py\n", encoding="utf-8")
        _expect("S1 正对照(引用真实)通过", check_ghost_refs(root) == [])

        # S2 负对照：死模块 / 死导出 / 包内子模块引用
        pkg = root / "scripts/search/demo"
        pkg.mkdir(parents=True, exist_ok=True)
        (pkg / "__init__.py").write_text("def alive():\n    return 1\n", encoding="utf-8")
        (pkg / "submod.py").write_text("", encoding="utf-8")
        consumer = root / "scripts/consumer.py"
        consumer.write_text(
            "from scripts.search.demo import alive, submod\n"
            "def f():\n    from scripts.search.demo import ghost_export\n",
            encoding="utf-8",
        )
        probs = check_dead_refs(root)
        _expect("S2 负对照(函数内死导出)被抓", any("ghost_export" in p for p in probs))
        _expect("S2 正对照(包内子模块/真实导出)不误报", not any("submod" in p or "alive" in p for p in probs))
        consumer.write_text("from scripts.search.gone_mod import x\n", encoding="utf-8")
        _expect("S2 负对照(死模块)被抓", any("gone_mod" in p for p in check_dead_refs(root)))

        # S2 正对照：模块级 try/except 内定义（常见模式）不误报
        (root / "scripts/search/demo/try_mod.py").write_text(
            "try:\n    COND = 'a'\nexcept Exception:\n    COND = 'b'\n", encoding="utf-8"
        )
        consumer.write_text("from scripts.search.demo.try_mod import COND\n", encoding="utf-8")
        _expect("S2 正对照(try/except 内定义)不误报", check_dead_refs(root) == [])

        # S4 正负对照
        (root / "data").mkdir()
        (root / "data/knowledge_graph.json").write_text('{"nodes":[],"edges":[]}', encoding="utf-8")
        (root / "data/kg_metrics.json").write_text('{"counts":{"node_count":0,"edge_count":0}}', encoding="utf-8")
        now = time.time()
        import os as _os

        _os.utime(root / "data/kg_metrics.json", (now, now))
        _os.utime(root / "data/knowledge_graph.json", (now - 60, now - 60))
        _expect("S4 正对照(指标晚于主图)通过", check_metrics_order(root, deep=True) == [])
        _os.utime(root / "data/knowledge_graph.json", (now + 2000, now + 2000))
        _expect("S4 负对照(主图晚于指标)被抓", len(check_metrics_order(root)) == 1)
        (root / "data/kg_metrics.json").write_text('{"counts":{"node_count":9,"edge_count":0}}', encoding="utf-8")
        _os.utime(root / "data/kg_metrics.json", (now, now))
        _os.utime(root / "data/knowledge_graph.json", (now - 60, now - 60))
        _expect("S4 deep 负对照(计数漂移)被抓", any("node_count" in p for p in check_metrics_order(root, deep=True)))

    print(f"[kg_sentinel] self-test: {len(fails)} failed")
    return 0 if not fails else 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="知识链哨兵（P5）")
    parser.add_argument("--self-test", action="store_true", help="正负对照自检")
    parser.add_argument("--deep", action="store_true", help="追加主图↔metrics 深度计数对账（慢）")
    parser.add_argument("--quiet", action="store_true", help="仅摘要行")
    args = parser.parse_args(argv)

    if args.self_test:
        return self_test()

    problems = run_all(ROOT, deep=args.deep)
    if problems:
        if not args.quiet:
            for p in problems[:50]:
                print(f"[kg_sentinel] {p}")
        print(f"[kg_sentinel] FAIL: {len(problems)} 项违规")
        return 1
    print("[kg_sentinel] OK: S1-S4 全过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())