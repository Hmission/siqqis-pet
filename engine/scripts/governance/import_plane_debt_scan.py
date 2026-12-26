"""引用平面清债扫描器（只读）— 找「代码里 import 了但本仓与第三方都解析不到」的包。

为什么需要它（2026-09-15 大王定调"批量清历史债"）：
  能力清单平面（config/capability_manifest.json）已被 C9 契约扫干净（87/87 本仓实体、外仓 0）；
  但**清单平面与代码引用平面之间没有对账器** —— 于是 `king_console/app.py` 里
  十余处 `from api.* import` 长期 ImportError 静默降级（R5）而清单毫无察觉。
本扫描器补这条对账：全仓 AST 取 import 顶层名 → 三态判定：
  ok           解析得到（本仓包 / 第三方 / 标准库）
  legacy_remove 解析不到，且命中旧仓/已剥离包的已知名单 → **应剥离**（撤 import 或补声明）
  missing       解析不到且不在名单 → **真缺失或拼写错**（需人判）

只读：不写任何文件、不改任何 import。输出 JSON 供批量处置与守卫消费。
用法：
  python scripts/governance/import_plane_debt_scan.py --json
  python scripts/governance/import_plane_debt_scan.py --summary
"""
from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# 关键：以脚本方式运行时仓根不在 sys.path → 本仓包（utils/database/services…）会被
# find_spec 误判为“解析不到”。实测第一版就因此造出 2453 条假 missing。故必须先插仓根。
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 旧仓/已剥离包的已知名单（来自 2026-09-15 实测：<业务仓> 时代的分层）
# 判据：这些名字在本仓无对应目录、且不是第三方分发名。
LEGACY_MODULES = {"api", "review", "pipeline", "frontend"}

SKIP_DIR_PARTS = {".git", "node_modules", "__pycache__", "_archive", "tmp", ".cursor", "site-packages",
                 # 运行产物不得当源码扫（实测：ast_trim 剪枝产物 17 个假 SyntaxError 全部来自这里）
                 "session_runtime", "ast_trim", "data"}


def _top_level(name: str) -> str:
    return (name or "").split(".", 1)[0].strip()


_INDEX_CACHE: dict = {}


def _repo_index() -> tuple[set, set]:
    """一次性索引：含 __init__.py 的目录名集合 + .py 文件 stem 集合。

    原实现对每个解析不到的 import 名各做一次 `ROOT.rglob(name)`（N 名 × 整树），
    仓体涨到 3.6k 个 py 后从「慢」退化为「挂」（2026-11-24 实测单测 >150s 不返回）。
    语义不变：仍是「任意位置存在同名包目录/同名 py 文件」。
    """
    key = str(ROOT)
    hit = _INDEX_CACHE.get(key)
    if hit is not None:
        return hit
    dirs: set = set()
    stems: set = set()
    try:
        for p in ROOT.rglob("__init__.py"):
            dirs.add(p.parent.name)
        for p in ROOT.rglob("*.py"):
            stems.add(p.stem)
    except OSError:
        pass
    _INDEX_CACHE[key] = (dirs, stems)
    return dirs, stems


def _repo_internal(name: str) -> bool:
    """仓内包/模块，但不在 sys.path 上（例行靠 sys.path hack 可达，如 scripts/agent/*）。

    实测 48 个 “missing” 里绝大多数是这类（compass/hooks/middleware/…）或可选第三方依赖。
    把它们当债报 = 假阳性风暴；但也不能直接当“没问题”——单独归一类供人批量裁决。
    """
    if not name:
        return False
    dirs, stems = _repo_index()
    return name in dirs or name in stems


def _resolvable(name: str) -> bool:
    if not name:
        return True
    if name in sys.stdlib_module_names:
        return True
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError, ModuleNotFoundError):
        return False


def scan() -> dict:
    findings: list[dict] = []
    files = 0
    for f in ROOT.rglob("*.py"):
        # W32：用「相对 ROOT 的 parts」判 SKIP——绝对 parts 会把 ROOT 上层的同名目录（如仓内 tmp/）也算进去，
        # 导致合成根（测试 monkeypatch ROOT 时）被误跳（实踩：basetemp=tmp/ 时 scanned=0）。根内 tmp 语义不变。
        try:
            rel_parts = f.relative_to(ROOT).parts
        except ValueError:
            rel_parts = f.parts
        if any(part in SKIP_DIR_PARTS for part in rel_parts):
            continue
        try:
            # utf-8-sig：带 BOM 的源文件在 Python 导入时是合法的，
            # 拿 utf-8 读会把 BOM 当 U+FEFF 字符 → 假 SyntaxError（实测 .qoder/hooks 一例）。
            tree = ast.parse(f.read_text(encoding="utf-8-sig", errors="replace"))
        except SyntaxError as e:
            findings.append({"file": str(f.relative_to(ROOT)), "line": e.lineno or 0,
                             "module": "<syntax-error>", "state": "missing",
                             "detail": f"AST 解析失败: {e.msg}"})
            continue
        files += 1
        for node in ast.walk(tree):
            mods: list[str] = []
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level:          # 相对导入不进本扫描
                    continue
                mods = [node.module or ""]
            for m in mods:
                top = _top_level(m)
                if not top or top == "__future__":
                    continue
                if _resolvable(top):
                    continue
                if top in LEGACY_MODULES:
                    state = "legacy_remove"
                elif _repo_internal(top):
                    state = "repo_internal_path_hack"
                else:
                    state = "missing"
                findings.append({
                    "file": str(f.relative_to(ROOT)),
                    "line": getattr(node, "lineno", 0),
                    "module": m,
                    "state": state,
                    "detail": ("命中旧仓/已剥离包名单" if state == "legacy_remove"
                               else ("本仓存在但不在 sys.path（依赖 path hack）" if state == "repo_internal_path_hack"
                                     else "本仓与第三方均解析不到（可能是可选依赖）")),
                })

    by_state = Counter(x["state"] for x in findings)
    by_module = defaultdict(Counter)
    for x in findings:
        by_module[x["module"]][x["state"]] += 1
    by_file = Counter(x["file"] for x in findings if x["state"] == "legacy_remove")
    return {
        "scanned_py_files": files,
        "total_findings": len(findings),
        "by_state": dict(by_state),
        "legacy_top_modules": {m: dict(c) for m, c in sorted(
            by_module.items(), key=lambda kv: -sum(kv[1].values()))[:12]},
        "legacy_top_files": dict(by_file.most_common(12)),
        "findings": findings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="引用平面清债扫描（只读）")
    ap.add_argument("--json", action="store_true", help="输出完整 JSON")
    ap.add_argument("--summary", action="store_true", help="只输出摘要")
    args = ap.parse_args()

    r = scan()
    if args.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0

    print(f"扫描 {r['scanned_py_files']} 个 .py；命中 {r['total_findings']} 处")
    print("三态:", r["by_state"])
    print("\n按模块（top）:")
    for m, c in r["legacy_top_modules"].items():
        print(f"  {m:28} {c}")
    print("\n应剥离命中最多的文件（top）:")
    for f, n in r["legacy_top_files"].items():
        print(f"  {n:3}  {f}")
    if not args.summary:
        print("\n明细（前 30）:")
        for x in r["findings"][:30]:
            print(f"  [{x['state']:13}] {x['file']}:{x['line']}  {x['module']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())