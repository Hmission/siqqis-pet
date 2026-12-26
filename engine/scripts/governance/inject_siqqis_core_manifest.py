"""SIQQIS_CORE Capability Manifest 源码注入器（正式工具版）.

背景
====
ADR-0022 Phase B · A 类批量补 ``__siqqis_core_manifest__`` 声明。
Sprint 1（一夜两击）和 Sprint 2（三更十击）期间用一次性临时脚本完成 16 个文件
的注入，沉淀了 7 条方法论教训（见 UNDECLARED_CAPABILITIES_SOP.md §十 注）。
Sprint 3 起，把这些教训固化为正式工具，供 SOP §C 第一指令直接调用。

核心不变量（`@assert` 于注入前后）
===================================
1. **Python literal 输出**：必须用 ``pprint.pformat`` 不用 ``json.dumps``
   （`null/true/false` 是 JSON 字面量，是 Python NameError）。
2. **顶层 Assign 注入**：目标位置必须在 ``Module.body`` 层级，不在任何
   ``APIRouter(...)`` 调用的 kwargs 区。
3. **双 AST 验证**：注入前 ``ast.parse`` 和注入后 ``ast.parse`` 都必须过；
   ``_has_manifest_at_top`` 必须在注入后返回 True；否则不写盘。
4. **幂等**：若目标文件顶层已存在 ``__siqqis_core_manifest__`` Assign，则跳过。
5. **定位方式**：用 ``ast.iter_child_nodes(tree)`` 寻找 ``router/app = APIRouter/FastAPI(...)``
   顶层赋值，取其 ``end_lineno`` 作为插入锚点（闭合 ``)`` 之后）。

Usage
=====
    # 预检（不写盘 · 所有验证 + 报告）
    python scripts/governance/inject_siqqis_core_manifest.py \\
        --config data/_governance/manifest_declarations/sprint3_top10.json \\
        --dry-run

    # 写盘
    python scripts/governance/inject_siqqis_core_manifest.py \\
        --config data/_governance/manifest_declarations/sprint3_top10.json \\
        --commit

    # 顺带 import 冒烟
    python scripts/governance/inject_siqqis_core_manifest.py \\
        --config data/_governance/manifest_declarations/sprint3_top10.json \\
        --commit --import-check

JSON 配置格式
=============
    {
      "version": 1,
      "notes": "ADR-0022 Sprint 3 Top10",
      "declarations": [
        {
          "file": "api/auth_endpoints.py",
          "manifest": {
            "dimension": "governance",
            "capabilities": [
              {
                "id": "auth_api",
                "type": "router",
                "tier": "core",
                "health_probe": {"method": "file_exists", "target": "api/auth_endpoints.py"},
                "upstream": ["auth/capability_policy.py"],
                "downstream": ["/api/auth/login", "/api/auth/logout", ...],
                "observability_surface": {
                  "siqqis_panel": "/settings/security",
                  "api_endpoint": "/api/auth/health",
                  "rationale_if_none": null
                },
                "adr_trace": ["ADR-0022"],
                "sop_ref": "docs/sop/AUTH_SOP.md",
                "notes": "..."
              }
            ]
          },
          "prefix_comment": "可选 · 注入块首部的额外单行注释"
        },
        ...
      ]
    }
"""

from __future__ import annotations

import argparse
import ast
import importlib
import json
import pprint
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__siqqis_core_manifest__ = {
    "dimension": "governance",
    "capabilities": [
        {
            "id": "siqqis_core_manifest_injector",
            "type": "governance_tool",
            "tier": "core",
            "health_probe": {
                "method": "file_exists",
                "target": "scripts/governance/inject_siqqis_core_manifest.py",
            },
            "upstream": ["scripts/governance/undeclared_capabilities_ledger.py"],
            "downstream": [
                "config/capability_manifest.json (via scripts/agent/capability_scanner.py)",
            ],
            "observability_surface": {
                "siqqis_panel": None,
                "api_endpoint": None,
                "rationale_if_none": ("CLI 工具 · 无 HTTP surface · 产物汇入 manifest " "+ ledger · 星图对齐自动覆盖"),
            },
            "adr_trace": ["ADR-0022"],
            "sop_ref": "docs/sop/UNDECLARED_CAPABILITIES_SOP.md",
            "notes": (
                "ADR-0022 Phase B Sprint 3 起的正式 A 类批量补声明工具 · "
                "承 Sprint 1/2 七条方法论教训 · 双 AST 验证 + pprint literal + "
                "幂等跳过 + JSON 配置 + dry-run/commit 双档 + 可选 import 冒烟"
            ),
        }
    ],
}

_MARKER = "__siqqis_core_manifest__"

ROOT = Path(__file__).resolve().parent.parent.parent


@dataclass
class InjectionResult:
    """单文件注入结果."""

    file: str
    action: str  # "injected" / "skipped_already_has" / "failed"
    reason: str = ""
    inject_line: int | None = None
    downstream_count: int = 0

    def is_ok(self) -> bool:
        return self.action in {"injected", "skipped_already_has"}


@dataclass
class BatchReport:
    """整批注入报告."""

    ok: list[InjectionResult] = field(default_factory=list)
    skipped: list[InjectionResult] = field(default_factory=list)
    failed: list[InjectionResult] = field(default_factory=list)
    import_errors: list[tuple[str, str]] = field(default_factory=list)

    def summary(self) -> str:
        n_ok = len(self.ok)
        n_skip = len(self.skipped)
        n_fail = len(self.failed)
        n_ierr = len(self.import_errors)
        total_ds = sum(r.downstream_count for r in self.ok)
        return f"injected={n_ok} (downstream={total_ds}) " f"skipped={n_skip} failed={n_fail} import_errors={n_ierr}"


def _router_end_lineno(source: str) -> int | None:
    """找顶层 ``router/app/<name>_router = APIRouter/FastAPI(...)`` 的 ``end_lineno``.

    容错：
      - 匹配任何 ``Name = Call(Name in {APIRouter, FastAPI}, ...)`` 顶层 Assign
      - 若文件多个 router 定义，返回第一个（与 Sprint 1/2 经验一致）
      - 不关心 router 变量名是什么（``router``/``app``/``extended_router``/``sub_router``/...）
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    for node in ast.iter_child_nodes(tree):
        if not isinstance(node, ast.Assign):
            continue
        if not isinstance(node.value, ast.Call):
            continue
        func = node.value.func
        if not (isinstance(func, ast.Name) and func.id in {"APIRouter", "FastAPI"}):
            continue
        return node.end_lineno
    return None


def _has_manifest_at_top(source: str) -> bool:
    """幂等检查：顶层 Assign 已有 ``__siqqis_core_manifest__``."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return False
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == _MARKER:
                    return True
    return False


def _render_block(manifest_body: dict, prefix_comment: str = "") -> str:
    """产出合法 Python 源码块（pprint literal · 避 null/true/false NameError）."""
    header = "# ADR-0022 · A 类能力声明\n"
    if prefix_comment:
        header += f"# {prefix_comment}\n"
    literal = pprint.pformat(manifest_body, width=120, sort_dicts=False)
    return header + f"{_MARKER} = " + literal + "\n"


def inject_one(
    rel_path: str,
    manifest_body: dict,
    *,
    prefix_comment: str = "",
    dry_run: bool = True,
    root: Path = ROOT,
) -> InjectionResult:
    """对单个文件进行 `__siqqis_core_manifest__` 块注入（带全部不变量验证）."""

    target = root / rel_path
    if not target.exists():
        return InjectionResult(rel_path, "failed", f"文件不存在: {target}")

    before = target.read_text(encoding="utf-8")

    try:
        ast.parse(before)
    except SyntaxError as e:
        return InjectionResult(rel_path, "failed", f"注入前语法错: {e}")

    if _has_manifest_at_top(before):
        return InjectionResult(
            rel_path,
            "skipped_already_has",
            "顶层已有 __siqqis_core_manifest__ · 幂等跳过",
        )

    end_ln = _router_end_lineno(before)
    if end_ln is None:
        return InjectionResult(
            rel_path,
            "failed",
            "找不到顶层 router/app = APIRouter/FastAPI(...) 赋值",
        )

    lines = before.splitlines(keepends=True)
    if not (1 <= end_ln <= len(lines)):
        return InjectionResult(
            rel_path,
            "failed",
            f"end_lineno {end_ln} 越界（总行数 {len(lines)}）",
        )

    if not lines[end_ln - 1].endswith("\n"):
        lines[end_ln - 1] = lines[end_ln - 1] + "\n"

    block = _render_block(manifest_body, prefix_comment=prefix_comment)
    lines.insert(end_ln, "\n\n" + block + "\n")
    after = "".join(lines)

    try:
        ast.parse(after)
    except SyntaxError as e:
        return InjectionResult(rel_path, "failed", f"注入后语法错: {e}")

    if not _has_manifest_at_top(after):
        return InjectionResult(
            rel_path,
            "failed",
            "注入后 __siqqis_core_manifest__ 未落入顶层 Assign（位置异常）",
        )

    caps = manifest_body.get("capabilities", [])
    ds_count = sum(len(c.get("downstream", [])) for c in caps)

    if dry_run:
        return InjectionResult(
            rel_path,
            "injected",
            "dry-run · 已通过全部验证 · 未写盘",
            inject_line=end_ln + 1,
            downstream_count=ds_count,
        )

    target.write_text(after, encoding="utf-8")

    after_reread = target.read_text(encoding="utf-8")
    if not _has_manifest_at_top(after_reread):
        return InjectionResult(
            rel_path,
            "failed",
            "写盘后复读未见 __siqqis_core_manifest__ · 写入异常",
        )

    return InjectionResult(
        rel_path,
        "injected",
        f"已注入 @ line {end_ln + 1}",
        inject_line=end_ln + 1,
        downstream_count=ds_count,
    )


def inject_batch(
    config: dict,
    *,
    dry_run: bool = True,
    import_check: bool = False,
    root: Path = ROOT,
) -> BatchReport:
    """按 JSON 配置批量注入 + 可选 import 冒烟."""
    report = BatchReport()

    decls = config.get("declarations", [])
    if not decls:
        print("[warn] 配置里无 declarations", file=sys.stderr)
        return report

    for d in decls:
        rel = d.get("file")
        manifest = d.get("manifest")
        prefix_comment = d.get("prefix_comment", "")
        if not rel or not isinstance(manifest, dict):
            report.failed.append(
                InjectionResult(
                    str(rel or "?"),
                    "failed",
                    "配置项缺 file 或 manifest",
                )
            )
            continue

        r = inject_one(
            rel,
            manifest,
            prefix_comment=prefix_comment,
            dry_run=dry_run,
            root=root,
        )
        if r.action == "injected":
            report.ok.append(r)
        elif r.action == "skipped_already_has":
            report.skipped.append(r)
        else:
            report.failed.append(r)

    if import_check and not dry_run:
        root_str = str(root.resolve())
        sys_path_added = False
        if root_str not in sys.path:
            sys.path.insert(0, root_str)
            sys_path_added = True
        try:
            for r in list(report.ok) + list(report.skipped):
                module_name = r.file.replace("\\", "/").rstrip("/").removesuffix(".py").replace("/", ".")
                try:
                    m = importlib.import_module(module_name)
                    if not hasattr(m, _MARKER):
                        report.import_errors.append((module_name, "导入成功但 __siqqis_core_manifest__ 属性缺失"))
                except Exception as e:
                    report.import_errors.append((module_name, f"{type(e).__name__}: {e}"))
        finally:
            if sys_path_added:
                sys.path.remove(root_str)

    return report


def print_report(report: BatchReport, *, dry_run: bool) -> None:
    mode = "DRY-RUN" if dry_run else "COMMIT"
    print(f"=== inject_siqqis_core_manifest · {mode} ===")
    for r in report.ok:
        ln = f"line {r.inject_line}" if r.inject_line else "?"
        print(f"  [ok    ] {r.file}  @{ln}  downstream={r.downstream_count}")
    for r in report.skipped:
        print(f"  [skip  ] {r.file}  {r.reason}")
    for r in report.failed:
        print(f"  [FAIL  ] {r.file}  {r.reason}")
    for mod, err in report.import_errors:
        print(f"  [IMPERR] {mod}  {err}")
    print("---")
    print(f"summary: {report.summary()}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="SIQQIS_CORE Capability Manifest 源码注入器 · ADR-0022 SOP §C 工具化版")
    ap.add_argument("--config", required=True, help="JSON 声明配置文件路径")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="只验证不写盘")
    mode.add_argument("--commit", action="store_true", help="实际写盘")
    ap.add_argument(
        "--import-check",
        action="store_true",
        help="commit 后额外 import 每个模块冒烟",
    )
    ap.add_argument(
        "--root",
        default=str(ROOT),
        help=f"仓库根目录（默认 {ROOT}）",
    )
    args = ap.parse_args(argv)

    cfg_path = Path(args.config)
    if not cfg_path.exists():
        print(f"[err] 配置不存在: {cfg_path}", file=sys.stderr)
        return 2

    try:
        config = json.loads(cfg_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        print(f"[err] 配置 JSON 解析失败: {e}", file=sys.stderr)
        return 2

    report = inject_batch(
        config,
        dry_run=args.dry_run,
        import_check=args.import_check and args.commit,
        root=Path(args.root),
    )
    print_report(report, dry_run=args.dry_run)

    return 1 if (report.failed or report.import_errors) else 0


if __name__ == "__main__":
    sys.exit(main())
