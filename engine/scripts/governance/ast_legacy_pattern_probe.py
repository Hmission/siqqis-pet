"""AST legacy pattern 守卫探针 —— 第十二班战二立项（L15-04 固化）。

**背景**：第十一班 `writer_id_coverage_probe` 首版踩坑 L15-04 —— py3.9+ 的
``ast.Subscript.slice`` 已直接是值节点（不再外包 ``ast.Index``），但
``getattr(target.slice, "value", target.slice)`` 这种"优雅兼容"回退在
``ast.Constant`` 上取到的是**字面量值**（str）而非节点，`isinstance`
检查恒假 → 漏识别。修完 writer_id 探针后扫全项目发现**零漏洞**，但
零漏洞 ≠ 永久安全 —— 未来新写的 AST 遍历代码可能把该 pattern 带回来。

**本探针 = 装守卫**：扫全项目 py 文件，匹配三类 Python AST 版本漂移：

1. ``ast.Num`` / ``ast.Str`` / ``ast.NameConstant`` / ``ast.Bytes`` /
   ``ast.Ellipsis`` —— 在 py3.8+ 已统一为 ``ast.Constant``；继续使用
   会在 py3.12+ 触发 DeprecationWarning，py3.14 直接删除。

2. ``getattr(X.slice, "value", X.slice)`` 或 ``getattr(<any>.slice,
   "value", ...)`` —— 见 L15-04 陷阱描述。

3. ``isinstance(X, ast.Index)`` 且**没有**紧邻的 py3.8 legacy 注释 ——
   ``ast.Index`` 本身不是 bug，但合法使用必须**显式注释为兼容分支**，
   否则疑似 pre-3.9 残留。

**守卫策略**：全项目 grep → 命中就 warn（不 fail）；豁免走
``AST_LEGACY_EXEMPTION_REASONS`` 登记带理由，同 writer_id 规范。

**挂载**：``governance_health_check.full`` 必跑。

见 PSEUDO_STABILITY_GOVERNANCE_SSOT §3.2 v1.9 与 SESSION_TECH_DEBT_LEDGER §17.1。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

SCAN_DIRS = [
    "api",
    "daemon",
    "king_console",
    "king_agent_daemon.py",
    "scripts",
    "services",
    "database",
    "utils",
    "core",
    "pipeline",
    "agents",
    "contracts",
]

EXCLUDE_PARTS = (
    "__pycache__",
    ".venv",
    "venv",
    "node_modules",
    ".git",
    "_tmp_",
    "_archive",
    "agent-transcripts",
    "mcps",
)

DEPRECATED_AST_RE = re.compile(r"\bast\.(Num|Str|NameConstant|Bytes|Ellipsis)\b(?!\s*#\s*(noqa|legacy-ok))")

SUBSCRIPT_SLICE_FALLBACK_RE = re.compile(r"""getattr\(\s*[\w.]+\.slice\s*,\s*['"]value['"]""")

AST_INDEX_RE = re.compile(r"\bast\.Index\b")

LEGACY_OK_COMMENT_RE = re.compile(
    r"(?:#|'''|\"\"\").*(legacy-ok|py3\.?8\s*legacy|legacy\s*wrapper|backward\s*compat)",
    re.IGNORECASE,
)

AST_LEGACY_EXEMPTION_REASONS: dict[str, str] = {
    "scripts/governance/ast_legacy_pattern_probe.py": "self: this probe defines the patterns in docstring/regex, not a real usage",
    "scripts/governance/writer_id_coverage_probe.py": "legit py3.8 legacy branch with explicit `# py3.8 legacy wrapper` comment; "
    "intentional backward-compat path using ast.Index (guarded by isinstance)",
}

# 第十三班战二（§18.2）：豁免 hot-reload —— 复用 writer_id 探针的 loader
GOVERNANCE_EXEMPTION_YAML = PROJECT_ROOT / "config" / "governance_exemptions.yaml"


def _load_effective_exemptions() -> dict[str, str]:
    """读 config/governance_exemptions.yaml 的 ast_legacy_exemption 表；
    失败时 fallback 到 AST_LEGACY_EXEMPTION_REASONS。yaml 优先级更高。
    """
    fallback = AST_LEGACY_EXEMPTION_REASONS
    try:
        import yaml  # noqa: F401
    except ImportError:
        return dict(fallback)
    if not GOVERNANCE_EXEMPTION_YAML.exists():
        return dict(fallback)
    try:
        data = yaml.safe_load(GOVERNANCE_EXEMPTION_YAML.read_text(encoding="utf-8")) or {}
    except Exception:  # noqa: BLE001
        return dict(fallback)
    table = data.get("ast_legacy_exemption")
    if not isinstance(table, dict):
        return dict(fallback)
    clean: dict[str, str] = {}
    for k, v in table.items():
        if isinstance(k, str) and isinstance(v, str) and v.strip():
            clean[k] = v.strip()
    merged = dict(fallback)
    merged.update(clean)
    return merged


def _iter_py_files() -> list[Path]:
    out: list[Path] = []
    for entry in SCAN_DIRS:
        p = PROJECT_ROOT / entry
        if p.is_file() and p.suffix == ".py":
            out.append(p)
            continue
        if not p.is_dir():
            continue
        for f in p.rglob("*.py"):
            if any(part.startswith(EXCLUDE_PARTS) for part in f.parts):
                continue
            out.append(f)
    return out


def _rel(p: Path) -> str:
    try:
        return p.relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return str(p).replace("\\", "/")


def _collect_legacy_ok_lines(src_lines: list[str]) -> set[int]:
    """扫源码构建 ``legacy-ok`` 注释所覆盖的行集合。

    覆盖策略（战四新）：一条带 ``legacy-ok`` 关键字的注释覆盖 **自身行
    + 紧邻的下 1 行**。这样既支持"同行注释" pattern，也支持写在上一行
    的块前注释：

    ```python
    # py3.8 legacy wrapper     ← 注释在 N 行
    if isinstance(sl, ast.Index):  # ← 目标在 N+1 行，也算豁免
    ```

    修前：只看同行注释，上述代码会被误报为 ``ast_index_without_comment``。
    """
    ok: set[int] = set()
    for i, line in enumerate(src_lines, start=1):
        if LEGACY_OK_COMMENT_RE.search(line):
            ok.add(i)
            ok.add(i + 1)  # 让上一行注释覆盖下一行代码
    return ok


def _scan_file(path: Path) -> dict[str, list[dict[str, Any]]]:
    try:
        src = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return {}
    if not any(
        k in src
        for k in ("ast.Num", "ast.Str", "ast.NameConstant", "ast.Bytes", "ast.Ellipsis", "getattr", "ast.Index")
    ):
        return {}

    src_lines = src.splitlines()
    legacy_ok_lines = _collect_legacy_ok_lines(src_lines)

    hits = {"deprecated_ast_types": [], "subscript_slice_fallback": [], "ast_index_without_comment": []}
    for lineno, line in enumerate(src_lines, start=1):
        if lineno in legacy_ok_lines:
            continue
        for m in DEPRECATED_AST_RE.finditer(line):
            hits["deprecated_ast_types"].append(
                {
                    "line": lineno,
                    "name": m.group(1),
                    "snippet": line.strip()[:120],
                }
            )
        if SUBSCRIPT_SLICE_FALLBACK_RE.search(line):
            hits["subscript_slice_fallback"].append(
                {
                    "line": lineno,
                    "snippet": line.strip()[:120],
                }
            )
        if AST_INDEX_RE.search(line):
            hits["ast_index_without_comment"].append(
                {
                    "line": lineno,
                    "snippet": line.strip()[:120],
                }
            )
    return {k: v for k, v in hits.items() if v}


def ast_legacy_scan() -> dict[str, Any]:
    per_file: list[dict[str, Any]] = []
    deprecated_total = 0
    fallback_total = 0
    astindex_total = 0

    effective = _load_effective_exemptions()
    for f in _iter_py_files():
        rel = _rel(f)
        if rel in effective:
            continue
        found = _scan_file(f)
        if not found:
            continue
        entry: dict[str, Any] = {"path": rel, **found}
        per_file.append(entry)
        deprecated_total += len(found.get("deprecated_ast_types", []))
        fallback_total += len(found.get("subscript_slice_fallback", []))
        astindex_total += len(found.get("ast_index_without_comment", []))

    warn_total = deprecated_total + fallback_total + astindex_total
    status = "pass" if warn_total == 0 else "warn"
    return {
        "check": "ast_legacy_patterns",
        "status": status,
        "summary": {
            "files_flagged": len(per_file),
            "deprecated_ast_types": deprecated_total,
            "subscript_slice_fallback": fallback_total,
            "ast_index_without_comment": astindex_total,
            "warn_total": warn_total,
        },
        "hits": per_file,
        "exemptions_registered": list(effective.keys()),
        "exemptions_source": ("yaml+py-fallback" if GOVERNANCE_EXEMPTION_YAML.exists() else "py-fallback-only"),
    }


def main() -> int:
    result = ast_legacy_scan()
    if "--json" in sys.argv:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    s = result["summary"]
    print(f"[ast_legacy_patterns] status={result['status']}")
    print(
        f"  files_flagged={s['files_flagged']}  "
        f"deprecated_types={s['deprecated_ast_types']}  "
        f"slice_fallback={s['subscript_slice_fallback']}  "
        f"ast_index_uncommented={s['ast_index_without_comment']}"
    )
    if result["hits"]:
        print("\nHits:")
        for h in result["hits"]:
            print(f"  {h['path']}:")
            for cat in ("deprecated_ast_types", "subscript_slice_fallback", "ast_index_without_comment"):
                for x in h.get(cat, []):
                    print(f"    [{cat}] L{x['line']}: {x.get('snippet', '')}")
    else:
        print("  全项目零古董 AST pattern · 已守卫")
    return 0


if __name__ == "__main__":
    sys.exit(main())
