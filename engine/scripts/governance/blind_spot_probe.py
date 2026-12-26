"""
盲区探针 — 主动发现"我不知道我有什么"。

检查项：
1. 未声明能力：代码中注册的 API 端点但 capability_manifest 未声明
2. 规则版本熵：.mdc RULE_VERSION 分布是否退化为单一值
3. 知识图谱完整性：文件系统有但图谱节点没有的文件
4. 配置-实现落差：example 配置存在但实际配置不存在
5. 数据路径假设验证：代码中硬编码的 Path("data/...") 是否存在

Usage:
    python scripts/governance/blind_spot_probe.py
    python scripts/governance/blind_spot_probe.py --json
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

_ROOT = Path(__file__).resolve().parent.parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

# 必须先 bootstrap() 再解析 data root —— 否则 SIQQIS_DATA_PATH 环境变量未注入，
# get_data_root() 会落到本地 PROJECT_ROOT/data（stale）而非 NAS 主源，
# 引发 "C13 bootstrap-asymmetry" 假稳（见 SESSION_TECH_DEBT_LEDGER_WIN_0AED8CDE §4）。
from utils.env_bootstrap import bootstrap as _bootstrap  # noqa: E402

_bootstrap(verbose=False)
from utils.storage_roots import get_data_root, get_log_root  # noqa: E402

_DATA_ROOT = get_data_root()

REPORT_PATH = _DATA_ROOT / "governance" / "blind_spot_report.json"

_MANIFEST_PATH = _ROOT / "config" / "capability_manifest.json"
_KG_PATH = _DATA_ROOT / "knowledge_graph.json"

__siqqis_core_manifest__ = {
    "dimension": "governance",
    "capabilities": [
        {
            "id": "blind_spot_probe_unknown_unknowns",
            "type": "script",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "scripts/governance/blind_spot_probe.py"},
            "upstream": ["config/capability_manifest.json", ".cursor/rules/", "config/"],
            "downstream": ["data/governance/blind_spot_report.json"],
        }
    ],
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _extract_registered_routes() -> Dict[str, str]:
    """Extract all registered API routes from router files. Returns {route: file}."""
    routes: Dict[str, str] = {}
    route_re = re.compile(r'@\w*router\.\w+\(\s*["\'](/[^"\']+)["\']')
    for d in [_ROOT / "api", _ROOT / "siqqis_core" / "src" / "siqqis_core" / "api", _ROOT / "events", _ROOT / "api_gateway"]:
        if not d.exists():
            continue
        for f in d.rglob("*.py"):
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            rel = str(f.relative_to(_ROOT)).replace("\\", "/")
            for m in route_re.finditer(text):
                routes[m.group(1)] = rel
    return routes


# 内部/基础设施路由：健康检查、就绪探针、指标、管理端点等，不属于业务能力，不需要声明
_INTERNAL_ROUTE_PATTERNS = (
    "/livez", "/readyz", "/healthz", "/health", "/alive",
    "/metrics", "/stats", "/introspect",
    "/alerts", "/overview",
    "/restart", "/shutdown", "/reload",
    "/version", "/info",
)

_INTERNAL_ROUTE_PREFIXES = (
    "/internal/",
    "/_debug/",
    "/_admin/",
)

# 内部实现文件目录：这些目录的端点是内部实现细节，不需要在能力清单中声明
_INTERNAL_SOURCE_PATTERNS = (
    "_impl/",
    "_parts/",
    "_internal/",
)


def check_undeclared_capabilities() -> Dict[str, Any]:
    """Find API endpoints registered in code but not declared in capability_manifest."""
    code_routes = _extract_registered_routes()

    manifest_ids: Set[str] = set()
    manifest_files: Set[str] = set()
    manifest_routes: Set[str] = set()
    manifest_route_prefixes: Set[str] = set()

    def _normalize_route(route: str) -> str:
        return re.sub(r"\{[^}]+\}", "{param}", route.rstrip("/"))

    def _add_manifest_route(route: Any) -> None:
        if not isinstance(route, str) or not route.startswith("/"):
            return
        norm = _normalize_route(route)
        if norm.endswith("/*"):
            manifest_route_prefixes.add(norm[:-1])
        else:
            manifest_routes.add(norm)

    if _MANIFEST_PATH.exists():
        try:
            manifest = json.loads(_MANIFEST_PATH.read_text(encoding="utf-8"))
            for dim in manifest.get("dimensions", {}).values():
                for cap in dim.get("capabilities", []):
                    cid = cap.get("id", "")
                    if cid:
                        manifest_ids.add(cid)
                    cf = cap.get("file", "")
                    if cf:
                        manifest_files.add(cf)
                    for route in cap.get("downstream", []) or []:
                        _add_manifest_route(route)
                    for route_spec in cap.get("routes", []) or []:
                        if isinstance(route_spec, dict):
                            _add_manifest_route(route_spec.get("path"))
        except Exception:
            pass

    manifest_text = ""
    if _MANIFEST_PATH.exists():
        try:
            manifest_text = _MANIFEST_PATH.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass

    undeclared: List[Dict[str, str]] = []
    for route, source_file in code_routes.items():
        norm_route = _normalize_route(route)
        # 跳过内部/基础设施路由
        route_lower = norm_route.lower()
        if route_lower in _INTERNAL_ROUTE_PATTERNS:
            continue
        if any(route_lower.startswith(p) for p in _INTERNAL_ROUTE_PREFIXES):
            continue
        # 跳过内部实现目录的端点
        if any(pat in source_file for pat in _INTERNAL_SOURCE_PATTERNS):
            continue
        route_stem = norm_route.strip("/").replace("/", "_").replace("-", "_")
        if norm_route in manifest_routes:
            continue
        if any(norm_route.startswith(prefix) for prefix in manifest_route_prefixes):
            continue
        if source_file not in manifest_files and route_stem not in manifest_ids:
            if source_file not in manifest_text:
                undeclared.append({"route": route, "source": source_file})

    return {
        "check": "undeclared_capabilities",
        "code_route_count": len(code_routes),
        "manifest_capability_count": len(manifest_ids),
        "undeclared_count": len(undeclared),
        "undeclared": undeclared[:30],
        "status": "pass" if len(undeclared) == 0 else ("warn" if len(undeclared) < 10 else "fail"),
    }


def check_rule_version_entropy() -> Dict[str, Any]:
    """Check if RULE_VERSION values have degenerated to a single value."""
    rules_dir = _ROOT / ".cursor" / "rules"
    if not rules_dir.exists():
        return {"check": "rule_version_entropy", "status": "skip"}

    version_re = re.compile(r"RULE_VERSION[:\s]+(\S+)")
    versions: List[str] = []
    no_version: List[str] = []

    for mdc in rules_dir.glob("*.mdc"):
        try:
            text = mdc.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        m = version_re.search(text)
        if m:
            versions.append(m.group(1))
        else:
            no_version.append(mdc.name)

    total = len(versions)
    if total == 0:
        return {"check": "rule_version_entropy", "status": "skip", "reason": "no versioned rules"}

    counter = Counter(versions)
    most_common_ver, most_common_count = counter.most_common(1)[0]
    uniformity = most_common_count / total

    entropy = 0.0
    for count in counter.values():
        p = count / total
        if p > 0:
            entropy -= p * math.log2(p)

    # 精度调整（Wave S）：若所有规则都已戳上 RULE_VERSION 且都是同一初始版本（1.0.0/v1 等），
    # 视为 bootstrap 阶段正常态，不再判 degenerated。
    bootstrap_initial = {"1.0.0", "v1.0.0", "1.0", "v1"}
    is_bootstrap = len(no_version) == 0 and most_common_ver in bootstrap_initial and uniformity == 1.0
    degenerated = (uniformity > 0.8) and not is_bootstrap

    return {
        "check": "rule_version_entropy",
        "total_versioned": total,
        "unversioned_count": len(no_version),
        "unversioned": no_version[:20],
        "version_distribution": dict(counter),
        "most_common": most_common_ver,
        "uniformity": round(uniformity, 3),
        "entropy_bits": round(entropy, 3),
        "degenerated": degenerated,
        "status": "warn" if degenerated else "pass",
    }


def check_knowledge_graph_completeness() -> Dict[str, Any]:
    """Find files that exist on disk but are absent from knowledge_graph.json."""
    if not _KG_PATH.exists():
        return {"check": "kg_completeness", "status": "skip", "reason": "knowledge_graph.json missing"}

    try:
        kg = json.loads(_KG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {"check": "kg_completeness", "status": "skip", "reason": "parse error"}

    kg_paths: Set[str] = set()
    kg_labels: Set[str] = set()
    for node in kg.get("nodes", []):
        meta = node.get("meta", {})
        p = meta.get("path", "")
        if p:
            kg_paths.add(p.replace("\\", "/"))
        lbl = node.get("label", "")
        if lbl:
            kg_labels.add(lbl)

    kg_text = json.dumps(kg, ensure_ascii=False)

    key_dirs = {
        "docs": "*.md",
        "scripts/governance": "*.py",
        "scripts/agent": "*.py",
        ".cursor/rules": "*.mdc",
        ".cursor/skills": "*.md",
    }

    # 与 build_all_indexes.build_doc_index() 的扫描排除规则对齐，否则会把
    # 构图器明确不收录的文件误判为"盲点"（见 SESSION_TECH_DEBT_LEDGER §4
    # "scan-scope asymmetry"）。新增排除项时务必同步 build_all_indexes。
    _EXCLUDE_PATH_SUBSTRINGS = ("_cursor_session",)  # session 日志，build_all_indexes 明确跳过

    blind_spots: List[str] = []
    checked = 0
    for dir_rel, pattern in key_dirs.items():
        d = _ROOT / dir_rel
        if not d.exists():
            continue
        for f in d.rglob(pattern):
            rel = str(f.relative_to(_ROOT)).replace("\\", "/")
            if any(ex in rel for ex in _EXCLUDE_PATH_SUBSTRINGS):
                continue
            checked += 1
            if rel not in kg_paths and f.stem not in kg_labels and f.name not in kg_text:
                blind_spots.append(rel)

    return {
        "check": "kg_completeness",
        "graph_nodes": len(kg.get("nodes", [])),
        "fs_files_checked": checked,
        "blind_spot_count": len(blind_spots),
        "blind_spots": blind_spots[:40],
        "status": "pass" if len(blind_spots) == 0 else ("warn" if len(blind_spots) < 20 else "fail"),
    }


def check_config_implementation_gap() -> Dict[str, Any]:
    """Find .example.json configs without corresponding actual config.

    精度调整（Wave S）：以下模板不视为 gap，属设计上"提供样板需用户填"的正常形态：
    - config.example.json：开发者本地填，不入库（已 gitignore）
    - license_contract.*.example.json：许可模板，真实许可由企业 deployer 提供
    - daemon_quiet_hours.example.json：用户偏好模板
    """
    config_dir = _ROOT / "config"
    if not config_dir.exists():
        return {"check": "config_impl_gap", "status": "skip"}

    template_by_design = (
        "config.example.json",
        "license_contract.enterprise-private.example.json",
        "license_contract.",
        "daemon_quiet_hours.example.json",
    )

    gaps: List[Dict[str, str]] = []
    template_only: List[Dict[str, str]] = []
    for f in config_dir.iterdir():
        if ".example" in f.name:
            actual_name = f.name.replace(".example", "")
            actual = config_dir / actual_name
            if actual.exists():
                continue
            entry = {"example": f.name, "expected": actual_name}
            if any(f.name == t or f.name.startswith(t) for t in template_by_design):
                template_only.append(entry)
            else:
                gaps.append(entry)

    return {
        "check": "config_impl_gap",
        "gap_count": len(gaps),
        "template_only_count": len(template_only),
        "gaps": gaps[:20],
        "template_only": template_only[:20],
        "status": "pass" if len(gaps) == 0 else "warn",
    }


def check_data_path_existence() -> Dict[str, Any]:
    """Find hardcoded Path('data/...')/Path('logs/...') that don't exist on disk.

    精度调整（Wave S）：一次性脚本 (`_tmp_*`、`_archive/`、`scripts/migration/_*`)
    里写的硬编码路径不参与盲区判定（它们本身不是活链路）。
    """
    path_re = re.compile(r'Path\(\s*["\']((data|logs)/[^"\']+)["\']\s*\)')

    missing: List[Dict[str, str]] = []
    onetime_excluded: List[Dict[str, str]] = []
    checked_paths: Set[str] = set()

    def _is_onetime_source(rel: str) -> bool:
        return (
            "/_archive/" in rel
            or rel.startswith("_archive/")
            or "/_tmp_" in rel
            or Path(rel).name.startswith("_tmp_")
            or rel.startswith("scripts/migration/_")
        )

    for d in [_ROOT / "scripts", _ROOT / "siqqis_core", _ROOT / "api", _ROOT / "utils", _ROOT / "daemon"]:
        if not d.exists():
            continue
        for f in d.rglob("*.py"):
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            rel_file = str(f.relative_to(_ROOT)).replace("\\", "/")
            for m in path_re.finditer(text):
                p = m.group(1)
                if p in checked_paths:
                    continue
                checked_paths.add(p)
                if "*" in p or "{" in p:
                    continue
                full = _ROOT / p
                parent = full.parent
                if not parent.exists():
                    entry = {"path": p, "source": rel_file, "issue": "parent dir missing"}
                    if _is_onetime_source(rel_file):
                        onetime_excluded.append(entry)
                    else:
                        missing.append(entry)
                elif full.suffix and not full.exists():
                    pass

    return {
        "check": "data_path_existence",
        "paths_checked": len(checked_paths),
        "missing_parent_count": len(missing),
        "onetime_excluded_count": len(onetime_excluded),
        "missing": missing[:20],
        "onetime_excluded_sample": onetime_excluded[:5],
        "status": "pass" if len(missing) == 0 else "warn",
    }


def check_phantom_write_recent(window_hours: float = 1.0) -> Dict[str, Any]:
    """扫 logs/governance/phantom_write_alerts.jsonl 近 window_hours 小时的 verified=false 活体。

    活体来源：`scripts/governance/governance_health_check.py` 写入 `latest_check.json` 后
    立即做 write-then-readback-verify；declared-sha ≠ readback-sha → 追加本日志。

    产出：C9b_race_overwrite_recent 盲区项（见 PSEUDO_STABILITY_GOVERNANCE_SSOT §3.2 C9b）。

    **第九班 §14.4**：自动 reclassify 保鲜：扫描前先 dry-run `phantom_alerts_reclassify`。
    若发现未打 legacy 标签的"早于 TEXTMODE_FIX_CUTOFF 条目"超过 0 条，
    自动 apply 一次 —— 防 legacy 条目漂到"近 1h 窗口"里假报 C9b。
    """
    from datetime import timedelta

    alert_path = get_log_root() / "governance" / "phantom_write_alerts.jsonl"
    if not alert_path.exists():
        return {
            "check": "phantom_write_recent",
            "window_hours": window_hours,
            "phantom_recent_count": 0,
            "samples": [],
            "status": "pass",
            "note": "no alert log yet (write-verify mechanism idle or healthy)",
        }

    # 第九班 §14.4：静默自动 reclassify（dry-run 统计 + 必要时 apply）
    # 第十班 §15.3：apply 事件同步写入 logs/structured/auto_reclassify-<date>.jsonl
    #   供回溯（L14-02 "治理可观测 = 治理即诊断" —— 自动操作必须可审计）
    _auto_reclassify_meta: Dict[str, Any] = {"auto_reclassify": "skipped"}
    _audit_event: Optional[Dict[str, Any]] = None
    try:
        from scripts.governance.phantom_alerts_reclassify import reclassify as _reclassify

        _dry = _reclassify(dry_run=True)
        _need = int(_dry.get("legacy_flagged", 0))
        if _need > 0:
            _apply = _reclassify(dry_run=False)
            _auto_reclassify_meta = {
                "auto_reclassify": "applied",
                "legacy_flagged_delta": int(_apply.get("legacy_flagged", 0)),
                "still_suspect_after": int(_apply.get("still_suspect_true_c9b", 0)),
            }
            _audit_event = {
                "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "event": "auto_reclassify.applied",
                "probe": "blind_spot_probe.check_phantom_write_recent",
                "trigger": "legacy_textmode_bug_suspect_flagged_on_scan",
                "legacy_flagged_delta": int(_apply.get("legacy_flagged", 0)),
                "still_suspect_true_c9b_after": int(_apply.get("still_suspect_true_c9b", 0)),
                "dry_run_found": _need,
                "pid": os.getpid(),
                "writer_id": os.environ.get("SIQQIS_WRITER_ID"),
            }
        else:
            _auto_reclassify_meta = {
                "auto_reclassify": "not_needed",
                "legacy_flagged": 0,
            }
    except Exception as _exc:
        _auto_reclassify_meta = {"auto_reclassify": "error", "reason": str(_exc)[:160]}
        _audit_event = {
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "event": "auto_reclassify.error",
            "probe": "blind_spot_probe.check_phantom_write_recent",
            "reason": str(_exc)[:240],
        }

    # 审计写盘（ERROR + APPLIED 都写；not_needed / skipped 不写 — 避免日志噪声）
    if _audit_event is not None:
        try:
            _os_audit = os
            _audit_dir = get_log_root() / "structured"
            _audit_dir.mkdir(parents=True, exist_ok=True)
            _day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            _audit_path = _audit_dir / f"auto_reclassify-{_day}.jsonl"
            # append-only + binary mode，避开 Windows text-mode \r\n 漂移
            _bin = getattr(_os_audit, "O_BINARY", 0)
            _fh = _os_audit.open(
                str(_audit_path),
                _os_audit.O_WRONLY | _os_audit.O_CREAT | _os_audit.O_APPEND | _bin,
                0o644,
            )
            try:
                _os_audit.write(_fh, (json.dumps(_audit_event, ensure_ascii=False) + "\n").encode("utf-8"))
            finally:
                _os_audit.close(_fh)
        except Exception:
            pass  # 审计失败不影响探针本职工作

    cutoff = datetime.now(timezone.utc) - timedelta(hours=window_hours)
    recent: List[Dict[str, Any]] = []
    try:
        for ln in alert_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not ln.strip():
                continue
            try:
                rec = json.loads(ln)
            except Exception:
                continue
            if rec.get("verified") is True:
                continue
            # 第八班 §13.2：跳过已重审的 text-mode 假警，避免盲区探针把历史噪音反复复活
            if rec.get("legacy_textmode_bug_suspect") is True:
                continue
            at_s = rec.get("at", "")
            try:
                t = datetime.fromisoformat(at_s.replace("Z", "+00:00"))
            except Exception:
                continue
            if t >= cutoff:
                recent.append(
                    {
                        "at": at_s,
                        "writer_id": rec.get("writer_id"),
                        "pid": rec.get("pid"),
                        "path": rec.get("path"),
                        "expected_sha1_12": (rec.get("sha1") or "")[:12],
                        "readback_sha1_12": (rec.get("readback_sha1") or "")[:12],
                        "category": rec.get("category", "C9b_race_overwrite"),
                    }
                )
    except OSError:
        pass

    return {
        "check": "phantom_write_recent",
        "window_hours": window_hours,
        "phantom_recent_count": len(recent),
        "samples": recent[-10:],
        "status": "pass" if not recent else "warn",
        **_auto_reclassify_meta,
        "note": "C9b_race_overwrite activity window",
    }


def run_blind_spot_probe() -> Dict[str, Any]:
    """Run all blind spot checks."""
    results = [
        check_undeclared_capabilities(),
        check_rule_version_entropy(),
        check_knowledge_graph_completeness(),
        check_config_implementation_gap(),
        check_data_path_existence(),
        check_phantom_write_recent(),
    ]

    total_issues = sum(
        r.get("undeclared_count", 0)
        + r.get("blind_spot_count", 0)
        + r.get("gap_count", 0)
        + r.get("missing_parent_count", 0)
        + r.get("phantom_recent_count", 0)
        + (1 if r.get("degenerated") else 0)
        for r in results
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
        "engine": "blind_spot_probe",
        "overall": overall,
        "total_blind_spot_issues": total_issues,
        "checks": results,
    }

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    return report


def _main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Blind Spot Probe — unknown unknowns")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    report = run_blind_spot_probe()

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Blind Spot Probe: {report['overall']} ({report['total_blind_spot_issues']} issues)")
        for c in report["checks"]:
            print(f"  {c['check']}: {c['status']}")


if __name__ == "__main__":
    _main()
