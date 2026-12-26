"""
孤儿探测器 — 找到"存在但没人引用/没人消费"的产物。

检查项：
1. 代码孤儿：scripts / siqqis_core / api 下无引用的 .py 模块
2. 配置孤儿：config 下未被代码引用的 JSON/YAML
3. 文档孤儿：docs 下不被任何索引、文档或代码链接的 .md
4. DEPRECATED 残留：含 DEPRECATED/_RETIRED/tmp_ 的文件仍被 import
5. lineage 悬停：accepted=true 但长期未 applied 的 lineage 条目

Usage:
    python scripts/governance/orphan_detector.py
    python scripts/governance/orphan_detector.py --json
"""

from __future__ import annotations

from utils.storage_roots import get_king_evolution_root as _KER  # P3 拆桥
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Set

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

REPORT_PATH = _ROOT / "data" / "governance" / "orphan_detection_report.json"

_LINEAGE_FILE = _KER() / "lineage.jsonl"
_LINEAGE_STALL_DAYS = 7

# 文件名含 `deprecated` 子串会命中 deprecated_remnants 启发式，本条豁免的理由是「工具可手动跑」，
# 不是「daemon 在巡」：ADR-0380 W2 已撤 PATROL-22 排班——它的信号宿主 api/editing_endpoints.py
# 已迁 onetake-mvp，母仓 logs/ 里 `DEPRECATED route` 实测恒 0（17 个日志），继续当活链巡只会是
# 一个只能报绿的监视器。豁免理由变了，注释跟着变；名字仍留在表里否则启发式误伤。
_DEPRECATED_FILENAME_ALLOWLIST = frozenset(
    {
        "deprecated_route_traffic_monitor.py",
    }
)

__siqqis_core_manifest__ = {
    "dimension": "governance",
    "capabilities": [
        {
            "id": "orphan_detection_forgotten_artifacts",
            "type": "script",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "scripts/governance/orphan_detector.py"},
            "upstream": ["scripts/", "api/", "docs/", "data/king_evolution/lineage.jsonl"],
            "downstream": ["data/governance/orphan_detection_report.json"],
        }
    ],
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _read_all_py_content() -> Dict[str, str]:
    """Read all .py files content for cross-reference. Returns {rel_path: content}."""
    result: Dict[str, str] = {}
    for d in [
        _ROOT / "scripts",
        _ROOT / "siqqis_core",
        _ROOT / "api",
        _ROOT / "utils",
        _ROOT / "config",
        _ROOT / "daemon",
        _ROOT / "king_console",
        _ROOT / "human_review",
        _ROOT / "events",
        _ROOT / "tests",
        _ROOT / "api_gateway",
        _ROOT / "pipeline",
        _ROOT / "auth",
        _ROOT / "operations",
        _ROOT / "services",
        _ROOT / "agents",
    ]:
        if not d.exists():
            continue
        for f in d.rglob("*.py"):
            try:
                result[str(f.relative_to(_ROOT)).replace("\\", "/")] = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
    main_py = _ROOT / "main.py"
    if main_py.exists():
        try:
            result["main.py"] = main_py.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
    return result


def _read_non_py_invocation_corpus() -> str:
    """扫描可能调用 Python 脚本的非 py 文本：.md / .mdc / .json / .yaml / .sh / .bat / .ps1 / .cmd / hooks.json 等。

    这样入口脚本（被 `python scripts/xxx.py` 调用而非 import）不会被误判为孤儿。
    """
    exts = (".md", ".mdc", ".json", ".yaml", ".yml", ".sh", ".bat", ".ps1", ".cmd", ".toml", ".ini", ".cfg")
    skip_dirs = {"node_modules", ".git", ".venv", "venv", "__pycache__", "dist", "build", ".pytest_cache"}
    chunks: List[str] = []
    for p in _ROOT.rglob("*"):
        if not p.is_file():
            continue
        if p.suffix.lower() not in exts:
            continue
        parts = set(p.parts)
        if parts & skip_dirs:
            continue
        try:
            # 采样：单文件最大 100KB，防止 NAS/大档拖慢
            text = p.read_text(encoding="utf-8", errors="replace")[:100_000]
            chunks.append(text)
        except OSError:
            continue
    return "\n".join(chunks)


def check_code_orphans() -> Dict[str, Any]:
    """Find Python modules that are never imported by any other Python file.

    精度增强（Wave R · 破无明第一铲）：
    - 除 .py 外，扩展到 .md / .mdc / .json / .yaml / .sh / .bat / .ps1 等文本资产
    - 加入完整相对路径匹配（如 `scripts/foo.py`），覆盖『非 import 调用但被脚本/文档/hook 引用』的入口脚本
    - 排除约定入口目录下以 `scripts/hooks/`、`scripts/testing/`、`scripts/review/` 等为代表的显式入口
    """
    scan_dirs = ["scripts", "siqqis_core/src/siqqis_core", "api", "utils", "daemon"]
    all_py = _read_all_py_content()

    full_corpus = "\n".join(all_py.values()) + "\n" + _read_non_py_invocation_corpus()

    candidates: List[str] = []
    archived_excluded = 0
    for d in scan_dirs:
        dp = _ROOT / d
        if not dp.exists():
            continue
        for f in dp.rglob("*.py"):
            if f.name.startswith("__"):
                continue
            rel = str(f.relative_to(_ROOT)).replace("\\", "/")
            # 归档目录（_archive/）自身就是死代码沉淀，非孤儿议题
            if "/_archive/" in rel or rel.startswith("_archive/"):
                archived_excluded += 1
                continue
            # 保留脚本：符号泄漏检查(diag)、进程诊断(diag)、静态资源压缩(testing)、fixture回归(testing)
            _KEPT = frozenset(
                {
                    "scripts/ops/_check_symbol_leaks.py",
                    "scripts/diag/_peek_procs.py",
                    "scripts/testing/recompress_assets.py",
                    "scripts/testing/archive_layout_truth_fixture_run.py",
                    "scripts/ops/_risk_nas_core.py",
                    "scripts/testing/playwright_agent_console_system_modalities.py",
                    "scripts/diag/_peek_archive.py",
                }
            )
            if rel in _KEPT:
                continue
            # _tmp_ 前缀的临时脚本：作为 deprecated_remnants 检查处理，不在这里重复计孤儿
            if Path(rel).name.startswith("_tmp_"):
                archived_excluded += 1
                continue
            candidates.append(rel)

    orphans: List[str] = []
    for c in candidates:
        stem = Path(c).stem
        if stem.startswith("test_") or stem.endswith("_test"):
            continue

        module_dot = c.replace("/", ".").replace(".py", "")
        full_path_fwd = c
        full_path_bwd = c.replace("/", "\\")

        mentioned = (
            stem in full_corpus
            or module_dot in full_corpus
            or full_path_fwd in full_corpus
            or full_path_bwd in full_corpus
        )
        if not mentioned:
            orphans.append(c)

    return {
        "check": "code_orphans",
        "candidates_scanned": len(candidates),
        "archived_excluded": archived_excluded,
        "orphan_count": len(orphans),
        "orphans": orphans[:50],
        "status": "pass" if len(orphans) == 0 else ("warn" if len(orphans) < 10 else "fail"),
    }


def check_config_orphans() -> Dict[str, Any]:
    """Find config files (JSON/YAML) not referenced by any Python file."""
    config_dir = _ROOT / "config"
    if not config_dir.exists():
        return {"check": "config_orphans", "status": "skip", "reason": "config dir missing"}

    all_py = _read_all_py_content()
    full_corpus = "\n".join(all_py.values())

    also_check_mdc = ""
    rules_dir = _ROOT / ".cursor" / "rules"
    if rules_dir.exists():
        for mdc in rules_dir.glob("*.mdc"):
            try:
                also_check_mdc += mdc.read_text(encoding="utf-8", errors="replace") + "\n"
            except OSError:
                continue

    combined = full_corpus + "\n" + also_check_mdc

    orphans: List[str] = []
    checked = 0
    for f in config_dir.iterdir():
        if not f.is_file():
            continue
        if f.suffix not in (".json", ".yaml", ".yml"):
            continue
        checked += 1
        fname = f.name
        stem = f.stem
        if fname in combined or stem in combined or f"config/{fname}" in combined:
            continue
        orphans.append(fname)

    return {
        "check": "config_orphans",
        "configs_scanned": checked,
        "orphan_count": len(orphans),
        "orphans": orphans[:30],
        "status": "pass" if len(orphans) == 0 else "warn",
    }


def check_doc_orphans() -> Dict[str, Any]:
    """Find docs/*.md not referenced by INDEX, other docs, or code."""
    docs_dir = _ROOT / "docs"
    if not docs_dir.exists():
        return {"check": "doc_orphans", "status": "skip", "reason": "docs dir missing"}

    all_md_files: List[Path] = list(docs_dir.rglob("*.md"))

    full_docs_text = ""
    for f in all_md_files:
        try:
            full_docs_text += f.read_text(encoding="utf-8", errors="replace") + "\n"
        except OSError:
            continue

    all_py = _read_all_py_content()
    full_py_text = "\n".join(all_py.values())

    rules_text = ""
    rules_dir = _ROOT / ".cursor" / "rules"
    if rules_dir.exists():
        for mdc in rules_dir.glob("*.mdc"):
            try:
                rules_text += mdc.read_text(encoding="utf-8", errors="replace") + "\n"
            except OSError:
                continue

    combined = full_docs_text + "\n" + full_py_text + "\n" + rules_text

    orphans: List[str] = []
    for f in all_md_files:
        rel = str(f.relative_to(_ROOT)).replace("\\", "/")
        fname = f.name
        stem = f.stem

        if fname in ("INDEX.md", "README.md"):
            continue
        # 会话归档目录是运行时沉淀，不算文档孤儿
        if "/archive/" in rel or "/_cursor_session/archive/" in rel:
            continue
        # 自动产物目录：retro_runs（return 自动复盘日志）、_ancestry（lineage digest 自动归档）
        if "/retro_runs/" in rel or "/_ancestry/" in rel:
            continue
        # docs/adr/ 和 docs/sop/ 使用 README 覆盖检测：只要文件名出现在对应 README.md 中即算引用
        if "/adr/" in rel or "/sop/" in rel:
            parent_dir = f.parent
            readme_path = parent_dir / "README.md"
            if readme_path.exists():
                try:
                    readme_text = readme_path.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    readme_text = ""
                if fname in readme_text or stem in readme_text:
                    continue

        ref_count = combined.count(fname) + combined.count(stem)
        self_refs = 1 if fname in full_docs_text else 0
        if ref_count <= self_refs:
            orphans.append(rel)

    return {
        "check": "doc_orphans",
        "docs_scanned": len(all_md_files),
        "orphan_count": len(orphans),
        "orphans": orphans[:50],
        "status": "pass" if len(orphans) == 0 else ("warn" if len(orphans) < 20 else "fail"),
    }


def check_deprecated_remnants() -> Dict[str, Any]:
    """Find DEPRECATED/RETIRED/tmp_ files that are still imported by live code."""
    patterns = ["DEPRECATED", "_RETIRED", "tmp_"]
    deprecated_files: List[Path] = []
    for d in [_ROOT / "scripts", _ROOT / "siqqis_core", _ROOT / "api", _ROOT / "utils", _ROOT / "config", _ROOT / "docs"]:
        if not d.exists():
            continue
        for f in d.rglob("*"):
            if not f.is_file():
                continue
            if f.name in _DEPRECATED_FILENAME_ALLOWLIST:
                continue
            if any(p.lower() in f.name.lower() for p in patterns):
                deprecated_files.append(f)

    if not deprecated_files:
        return {"check": "deprecated_remnants", "status": "pass", "count": 0, "dangerous": []}

    all_py = _read_all_py_content()
    deprecated_abs = {str(f.resolve()) for f in deprecated_files}
    live_py = {
        path: text
        for path, text in all_py.items()
        if not any(p.lower() in Path(path).name.lower() for p in patterns)
        and str((_ROOT / path).resolve()) not in deprecated_abs
    }
    full_corpus = "\n".join(live_py.values())

    dangerous: List[Dict[str, str]] = []
    safe_to_clean: List[str] = []

    for f in deprecated_files:
        rel = str(f.relative_to(_ROOT)).replace("\\", "/")
        stem = f.stem
        if stem in full_corpus:
            dangerous.append({"file": rel, "issue": "still referenced in live code"})
        else:
            safe_to_clean.append(rel)

    return {
        "check": "deprecated_remnants",
        "deprecated_count": len(deprecated_files),
        "dangerous_count": len(dangerous),
        "dangerous": dangerous[:20],
        "safe_to_clean": safe_to_clean[:20],
        "status": "fail" if dangerous else "pass",
    }


def check_lineage_stalls() -> Dict[str, Any]:
    """Find lineage entries that are accepted but not applied for > N days."""
    if not _LINEAGE_FILE.exists():
        return {"check": "lineage_stalls", "status": "skip", "reason": "lineage.jsonl not found"}

    stalled: List[Dict[str, Any]] = []
    total = 0
    now = time.time()
    cutoff = now - _LINEAGE_STALL_DAYS * 86400

    try:
        with open(_LINEAGE_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                total += 1
                status = entry.get("status", "")
                accepted = entry.get("accepted")
                applied_at = entry.get("applied_at")

                if (status == "accepted" or accepted) and not applied_at:
                    # W6: 占位 ID 条目为追踪制品，非真实 lineage
                    entry_id = entry.get("id", "?")
                    if entry_id == "?" and entry.get("type", "?") == "?":
                        continue
                    ts = entry.get("accepted_at") or entry.get("ts") or entry.get("created_at", "")
                    if ts:
                        try:
                            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                            if dt.timestamp() < cutoff:
                                stalled.append(
                                    {
                                        "id": entry.get("id", "?"),
                                        "type": entry.get("type", "?"),
                                        "accepted_at": ts,
                                        "days_stalled": round((now - dt.timestamp()) / 86400, 1),
                                    }
                                )
                        except (ValueError, OSError):
                            stalled.append(
                                {
                                    "id": entry.get("id", "?"),
                                    "type": entry.get("type", "?"),
                                    "note": "unparseable timestamp",
                                }
                            )
    except OSError:
        return {"check": "lineage_stalls", "status": "skip", "reason": "cannot read lineage.jsonl"}

    return {
        "check": "lineage_stalls",
        "total_entries": total,
        "stalled_count": len(stalled),
        "stalled": stalled[:20],
        "status": "pass" if len(stalled) == 0 else "warn",
    }


def run_orphan_detection() -> Dict[str, Any]:
    """Run all orphan detection checks."""
    results = [
        check_code_orphans(),
        check_config_orphans(),
        check_doc_orphans(),
        check_deprecated_remnants(),
        check_lineage_stalls(),
    ]

    total_issues = sum(
        r.get("orphan_count", 0) + r.get("dangerous_count", 0) + r.get("stalled_count", 0) for r in results
    )

    statuses = [r.get("status", "skip") for r in results]
    if "fail" in statuses:
        overall = "fail"
    elif "warn" in statuses:
        overall = "warn"
    else:
        overall = "pass"

    report = {
        "ts": _now_iso(),
        "engine": "orphan_detector",
        "overall": overall,
        "total_orphan_issues": total_issues,
        "checks": results,
    }

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    return report


def _main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Orphan Detector — forgotten artifacts")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    report = run_orphan_detection()

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Orphan Detection: {report['overall']} ({report['total_orphan_issues']} issues)")
        for c in report["checks"]:
            print(f"  {c['check']}: {c['status']}")


if __name__ == "__main__":
    _main()
