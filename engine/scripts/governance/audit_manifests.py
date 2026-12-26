#!/usr/bin/env python3
"""
audit_manifests.py — 画布模块 manifest 审计脚本

扫描 editing_center/src、settings_center/web_ui/src、courses/web_ui/src 下所有 manifest 声明，校验：
  1. 必填字段完整性 (id, purpose, layer, owner, exports, imports, governance, aiHints)
  2. governance.currentLines 与实际行数偏差 ≤10%
  3. governance.testFile 在磁盘存在
  4. exports 列表中的符号在文件中有实际导出
  5. 文件行数不超过 governance.maxLines

用法：
  python scripts/governance/audit_manifests.py          # 审计并输出报告
  python scripts/governance/audit_manifests.py --json   # 仅输出 JSON 报告到 stdout

退出码：0 = 无错误，1 = 有错误
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

# ── PowerShell 编码兼容 ──────────────────────────────────
if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
if sys.stderr.encoding != "utf-8":
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]

# ── 常量 ───────────────────────────────────────────────────
SRC_DIRS = [
    Path("editing_center/src"),
    Path("settings_center/web_ui/src"),
    Path("courses/web_ui/src"),
]
REPORT_PATH = Path("data/canvas_manifest_audit.json")

REQUIRED_FIELDS = ("id", "purpose", "layer", "owner", "exports", "imports", "governance", "aiHints")
GOVERNANCE_FIELDS = ("lastAudit", "maxLines", "currentLines", "testFile")
LINE_TOLERANCE = 0.10  # currentLines 允许 10% 偏差

violations: list[dict[str, Any]] = []


# ── 扫描 manifest 文件 ──────────────────────────────────


def find_manifest_files() -> list[Path]:
    """扫描所有 .ts/.tsx（排除 __tests__ 和 templates）中含 `export const manifest` 的文件"""
    results: list[Path] = []
    for src_dir in SRC_DIRS:
        for pattern in ("**/*.ts", "**/*.tsx"):
            for f in src_dir.glob(pattern):
                if "__tests__" in f.parts or "templates" in f.parts:
                    continue
                try:
                    content = f.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                if "export const manifest" in content:
                    results.append(f)
    return sorted(set(results))


# ── 提取 manifest 属性（正则简易解析） ───────────────────


def _extract_str(content: str, key: str) -> str | None:
    m = re.search(rf"{key}:\s*['\"]([^'\"]*)['\"]", content)
    return m.group(1) if m else None


def _extract_int(content: str, key: str) -> int | None:
    m = re.search(rf"{key}:\s*(\d+)", content)
    return int(m.group(1)) if m else None


def _extract_str_list(content: str, key: str) -> list[str]:
    """提取形如 exports: ['foo', 'bar'] 的字符串数组"""
    m = re.search(rf"{key}:\s*\[([^\]]*)\]", content)
    if not m:
        return []
    items = re.findall(r"['\"]([^'\"]+)['\"]", m.group(1))
    return items


def _has_field(content: str, field: str) -> bool:
    """检查 manifest 对象中是否声明了指定字段"""
    return bool(re.search(rf"\b{field}\s*:", content))


def extract_manifest(filepath: Path) -> dict[str, Any]:
    """从文件提取 manifest 关键属性"""
    content = filepath.read_text(encoding="utf-8", errors="replace")
    start_match = re.search(r"export const manifest\s*=\s*\{", content)
    if not start_match:
        return {}
    block = content[start_match.start() :]
    return {
        "filepath": str(filepath),
        "actualLines": len(content.splitlines()),
        "id": _extract_str(block, "id") or "unknown",
        "purpose": _extract_str(block, "purpose") or "",
        "layer": _extract_str(block, "layer") or "",
        "owner": _extract_str(block, "owner"),
        "maxLines": _extract_int(block, "maxLines") or 400,
        "currentLines": _extract_int(block, "currentLines"),
        "testFile": _extract_str(block, "testFile"),
        "exports_list": _extract_str_list(block, "exports"),
        # 字段存在性检查用
        "_has_exports": _has_field(block, "exports"),
        "_has_imports": _has_field(block, "imports"),
        "_has_governance": _has_field(block, "governance"),
        "_has_aiHints": _has_field(block, "aiHints"),
    }


# ── 检查函数 ──────────────────────────────────────────────


def _add(severity: str, vtype: str, module: str, filepath: str, **extra: Any) -> None:
    violations.append({"severity": severity, "type": vtype, "module": module, "file": filepath, **extra})


def check_required_fields(m: dict[str, Any]) -> None:
    """检查 manifest 必填字段完整性"""
    mid, fp = m["id"], m["filepath"]
    if not m.get("id") or m["id"] == "unknown":
        _add("ERROR", "missing_field", mid, fp, field="id")
    if not m.get("purpose"):
        _add("WARNING", "missing_field", mid, fp, field="purpose")
    if not m.get("layer"):
        _add("WARNING", "missing_field", mid, fp, field="layer")
    if not m.get("owner"):
        _add("WARNING", "missing_field", mid, fp, field="owner")
    if not m["_has_exports"]:
        _add("ERROR", "missing_field", mid, fp, field="exports")
    if not m["_has_imports"]:
        _add("ERROR", "missing_field", mid, fp, field="imports")
    if not m["_has_governance"]:
        _add("ERROR", "missing_field", mid, fp, field="governance")
    if not m["_has_aiHints"]:
        _add("WARNING", "missing_field", mid, fp, field="aiHints")


def check_line_count(m: dict[str, Any]) -> None:
    """检查文件行数 ≤ maxLines"""
    if m["actualLines"] > m["maxLines"]:
        _add(
            "WARNING",
            "line_count_exceeded",
            m["id"],
            m["filepath"],
            maxLines=m["maxLines"],
            actualLines=m["actualLines"],
        )


def check_current_lines_accuracy(m: dict[str, Any]) -> None:
    """检查 governance.currentLines 与实际行数偏差 ≤10%"""
    declared = m.get("currentLines")
    if declared is None:
        return  # 无声明则跳过（missing_field 已覆盖）
    actual = m["actualLines"]
    if actual == 0:
        return
    deviation = abs(declared - actual) / actual
    if deviation > LINE_TOLERANCE:
        _add(
            "WARNING",
            "currentLines_drift",
            m["id"],
            m["filepath"],
            declared=declared,
            actual=actual,
            deviation=f"{deviation:.0%}",
        )


def check_test_exists(m: dict[str, Any]) -> None:
    """检查 governance.testFile 指向的测试文件存在"""
    tf = m.get("testFile")
    if not tf:
        _add("WARNING", "no_test_file", m["id"], m["filepath"])
        return
    test_path = Path(m["filepath"]).parent / tf
    if not test_path.exists():
        _add("ERROR", "test_file_missing", m["id"], m["filepath"], testFile=str(test_path))


def check_exports_exist(m: dict[str, Any]) -> None:
    """检查 exports 列表中的符号在模块文件里有实际导出"""
    exports = m.get("exports_list", [])
    if not exports:
        return
    fp = Path(m["filepath"])
    # 搜索同目录及 index 文件
    search_files = [fp]
    parent = fp.parent
    for candidate in ("index.ts", "index.tsx"):
        p = parent / candidate
        if p.exists():
            search_files.append(p)

    all_content = ""
    for sf in search_files:
        try:
            all_content += sf.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass

    for sym in exports:
        # 检查 export const/function/class/type/interface 或 re-export
        pattern = rf"export\s+(?:async\s+)?(?:const|function|class|type|interface|enum)\s+{re.escape(sym)}\b"
        if not re.search(pattern, all_content):
            # 也检查 named re-export
            re_export = rf"export\s*\{{[^}}]*\b{re.escape(sym)}\b[^}}]*\}}"
            if not re.search(re_export, all_content):
                _add("WARNING", "export_not_found", m["id"], m["filepath"], symbol=sym)


# ── 主函数 ────────────────────────────────────────────────


def main() -> int:
    """审计入口，返回退出码"""
    json_only = "--json" in sys.argv

    files = find_manifest_files()
    if not json_only:
        print(f"[audit_manifests] 扫描到 {len(files)} 个带 manifest 的模块")

    manifests: list[dict[str, Any]] = []
    for f in files:
        m = extract_manifest(f)
        if m:
            manifests.append(m)

    for m in manifests:
        check_required_fields(m)
        check_line_count(m)
        check_current_lines_accuracy(m)
        check_test_exists(m)
        check_exports_exist(m)

    errors = [v for v in violations if v["severity"] == "ERROR"]
    warnings = [v for v in violations if v["severity"] == "WARNING"]

    # JSON 报告
    report: dict[str, Any] = {
        "total_modules": len(manifests),
        "errors": len(errors),
        "warnings": len(warnings),
        "deviation_rate": round(len(violations) / max(len(manifests), 1), 3),
        "violations": violations,
        "modules": [
            {"id": m["id"], "layer": m["layer"], "lines": m["actualLines"], "file": m["filepath"]} for m in manifests
        ],
    }

    if json_only:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 1 if errors else 0

    # 控制台摘要
    print(f"\n{'=' * 60}")
    print(f"审计结果: {len(manifests)} 模块, {len(errors)} 错误, {len(warnings)} 警告")
    print(f"{'=' * 60}")

    if errors:
        print("\n❌ 错误:")
        for v in errors:
            detail = v.get("testFile") or v.get("import") or v.get("field") or ""
            print(f"  [{v['type']}] {v['module']}: {detail}")

    if warnings:
        print("\n⚠️  警告:")
        for v in warnings:
            if v["type"] == "line_count_exceeded":
                print(f"  [{v['type']}] {v['module']}: {v['actualLines']}/{v['maxLines']} 行")
            elif v["type"] == "currentLines_drift":
                print(f"  [{v['type']}] {v['module']}: 声明{v['declared']}行 实际{v['actual']}行 偏差{v['deviation']}")
            elif v["type"] == "export_not_found":
                print(f"  [{v['type']}] {v['module']}: 符号 '{v['symbol']}' 未找到实际导出")
            else:
                detail = v.get("field", "")
                print(f"  [{v['type']}] {v['module']}: {detail}")

    deviation_rate = len(violations) / max(len(manifests), 1)
    print(f"\n偏差率: {deviation_rate:.1%} (目标 < 10%)")

    # 写入报告文件
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"报告已写入: {REPORT_PATH}")

    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
