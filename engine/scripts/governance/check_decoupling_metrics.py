"""
解耦度量检查器

计算各模块的解耦指标，作为 711 评分的补充维度。

指标：
1. 契约覆盖率 — 模块接口有多少通过 contracts/ 定义
2. 反向依赖数 — services→api 等违反分层的依赖（应为 0）
3. 文件行数合规率 — ≤500 行的文件占比
4. 门面覆盖率 — 有多少模块通过 Facade 访问
5. MCP Server 覆盖率 — 有多少模块有 MCP Server 包装

用法: python scripts/governance/check_decoupling_metrics.py
"""

import sys
import json
import re
from pathlib import Path
from datetime import datetime, timezone
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))


def count_contract_coverage():
    """计算契约覆盖率"""
    contracts_dir = BASE_DIR / "contracts"
    if not contracts_dir.exists():
        return 0, 0

    contract_files = list(contracts_dir.glob("*.py"))
    contract_files = [f for f in contract_files if f.name != "__init__.py" and f.name != "manifest.py"]

    # Count Protocol classes defined
    protocol_count = 0
    for f in contract_files:
        content = f.read_text(encoding="utf-8")
        protocol_count += len(re.findall(r"class \w+Protocol\(Protocol\)", content))

    # Target: 6 core modules should have contracts
    target_modules = 6
    return protocol_count, target_modules


# 允许的 api 导入（向后兼容 shim 等）
_REVERSE_DEP_ALLOWED = frozenset({"lab_workflow_models"})

_REVERSE_DEP_FACADE_FILES = frozenset(
    {
        "services/plumber_facade.py",
        "services/audit_facade.py",
        "services/workflow_engine_facade.py",
        "services/workflow_helpers_facade.py",
        "services/review_runtime_facade.py",
        "services/dashboard_data_facade.py",
        "services/creative_task_status_facade.py",
    }
)

# 需检查反向依赖的目录：services（含子模块）、pipeline、agents
# 这些层不应 import api（api 为 HTTP 层，应在最上层）
_REVERSE_DEP_CHECK_DIRS = ("services", "pipeline", "agents")

# 匹配 from api.xxx import / from api.xxx.yyy import / import api.xxx
_REVERSE_DEP_PATTERNS = [
    r"^from api\.\w+(?:\.\w+)* import",  # from api.xxx.yyy import
    r"^import api\.\w+",  # import api.xxx [as ...]
]

# SIQQIS_CORE 边界检查：siqqis_core/ 内不应 import 业务根包（单根目录，rglob 自动覆盖子目录）
_SIQQIS_CHECK_DIRS = (Path("siqqis_core"),)
_SIQQIS_REVERSE_PATTERNS = [
    r"^from (api|database|contracts|utils|services|scripts|agents|king_console|api_gateway)\.\w+",
    r"^import (api|database|contracts|utils|services|scripts|agents|king_console|api_gateway)\.\w+",
]


def _load_siqqis_core_boundary_allowlist():
    """加载 SIQQIS_CORE 边界 allowlist，允许过渡期的已知反向依赖。"""
    allowlist_path = BASE_DIR / "config" / "siqqis_core_boundary_allowlist.json"
    if not allowlist_path.exists():
        return set()
    try:
        data = json.loads(allowlist_path.read_text(encoding="utf-8"))
        return {e["file"] for e in data.get("entries", []) if e.get("status") != "resolved"}
    except Exception:
        return set()


def _load_reverse_dep_allowlist():
    """加载反向依赖 allowlist，允许过渡期的已知反向依赖。"""
    allowlist_path = BASE_DIR / "config" / "reverse_dep_allowlist.json"
    if not allowlist_path.exists():
        return set()
    try:
        data = json.loads(allowlist_path.read_text(encoding="utf-8"))
        return {e["file"] for e in data.get("entries", []) if e.get("status") != "resolved"}
    except Exception:
        return set()


def count_reverse_dependencies():
    """计算反向依赖数（services/pipeline/agents 不应 import api）"""
    allowlist = _load_reverse_dep_allowlist()
    violations = 0
    allowed_count = 0
    violation_details = []  # [(rel_path, line_content), ...]

    for dir_name in _REVERSE_DEP_CHECK_DIRS:
        check_dir = BASE_DIR / dir_name
        if not check_dir.exists():
            continue
        for py_file in check_dir.rglob("*.py"):
            if py_file.name.startswith("__"):
                continue
            rel_file = str(py_file.relative_to(BASE_DIR)).replace("\\", "/")
            if rel_file in _REVERSE_DEP_FACADE_FILES:
                continue
            if rel_file in allowlist:
                allowed_count += 1
                continue
            try:
                content = py_file.read_text(encoding="utf-8")
                for line in content.splitlines():
                    for pat in _REVERSE_DEP_PATTERNS:
                        if re.match(pat, line.strip()):
                            if any(a in line for a in _REVERSE_DEP_ALLOWED):
                                break
                            violations += 1
                            violation_details.append((rel_file, line.strip()[:80]))
                            break
            except Exception:
                pass

    return violations, allowed_count, violation_details


def count_siqqis_core_boundary_violations():
    """计算 siqqis_core/ 内对业务根包的反向依赖（违反 SIQQIS_CORE 边界铁律）。"""
    allowlist = _load_siqqis_core_boundary_allowlist()
    violations = 0
    allowed_count = 0
    violation_details = []

    for rel_dir in _SIQQIS_CHECK_DIRS:
        check_dir = BASE_DIR / rel_dir
        if not check_dir.exists():
            continue
        for py_file in check_dir.rglob("*.py"):
            if py_file.name.startswith("__"):
                continue
            rel_path = str(py_file.relative_to(BASE_DIR)).replace("\\", "/")
            try:
                content = py_file.read_text(encoding="utf-8")
                for line in content.splitlines():
                    stripped = line.strip()
                    for pat in _SIQQIS_REVERSE_PATTERNS:
                        if re.match(pat, stripped):
                            if rel_path in allowlist:
                                allowed_count += 1
                                break
                            violations += 1
                            violation_details.append((rel_path, stripped[:100]))
                            break
            except Exception:
                pass

    return violations, allowed_count, violation_details


# ── W4: services/ 内部跨域导入检测 (ADR-0223) ──

# 合法跨域入口（Facade + Contract + 公共基础）
_CROSS_DOMAIN_ALLOWED_IMPORTS = frozenset({
    "contracts",           # 契约层
    "utils",               # 工具层
    "database",            # 数据层
    "api_gateway",         # API 网关
    "models",              # 共享数据模型
    "core",                # 核心抽象
    "pipeline",            # 流水线
    "config",              # 配置
})

# Facade 文件（顶级，不属任何子域，允许被任何域导入）
_CROSS_DOMAIN_FACADE_PATTERNS = (
    "_facade.py",
    "facade",
)

# 函数体内导入前缀（不计为顶层跨域）
_DEFERRED_IMPORT_INDENT = (" ", "\t")


def _get_services_domains():
    """从 services/ 子目录推导业务域列表"""
    services_dir = BASE_DIR / "services"
    if not services_dir.exists():
        return {}
    domains = {}
    for entry in sorted(services_dir.iterdir()):
        if entry.is_dir() and not entry.name.startswith("_") and not entry.name.startswith("."):
            # 收集该域下的所有 .py 文件
            py_files = []
            for py_file in entry.rglob("*.py"):
                if py_file.name.startswith("__"):
                    continue
                py_files.append(py_file)
            if py_files:
                domains[entry.name] = py_files
    return domains


def _is_deferred_import(line: str) -> bool:
    """判断导入是否在函数体内（有缩进 = 非顶层）"""
    return line and line[0] in _DEFERRED_IMPORT_INDENT


def count_cross_domain_imports():
    """检测 services/ 内部的顶层跨域导入（W4 边界守卫核心指标）

    services 子域（如 archive_engine, archive_workflow, dispatch, video 等）
    之间不应存在顶层 `from services.<other_domain> import`。
    合法例外：Facade 文件、contracts、公共基础层。
    """
    domains = _get_services_domains()
    violations = 0
    violation_details = []
    domain_names = set(domains.keys())

    for domain, py_files in domains.items():
        for py_file in py_files:
            rel_path = str(py_file.relative_to(BASE_DIR)).replace("\\", "/")
            # Facade 文件豁免
            if any(pat in py_file.name for pat in _CROSS_DOMAIN_FACADE_PATTERNS):
                continue
            try:
                content = py_file.read_text(encoding="utf-8")
                for lineno, line in enumerate(content.splitlines(), 1):
                    stripped = line.strip()
                    # 跳过函数体内延迟导入（这是合法的设计模式）
                    if _is_deferred_import(line):
                        continue
                    # 匹配：from services.<other_domain> import ...
                    if not stripped.startswith("from services."):
                        continue
                    # 提取目标域
                    parts = stripped.split()
                    if len(parts) < 2:
                        continue
                    target = parts[1]  # e.g. "services.archive_workflow.models"
                    if not target.startswith("services."):
                        continue
                    target_parts = target.split(".")
                    if len(target_parts) < 2:
                        continue
                    target_domain = target_parts[1]  # e.g. "archive_workflow"

                    # 同域允许
                    if target_domain == domain:
                        continue
                    # 公共基础层允许
                    if target_domain in _CROSS_DOMAIN_ALLOWED_IMPORTS:
                        continue
                    # 不是 services 子域允许（如 contracts.models 等）
                    if target_domain not in domain_names:
                        continue

                    # 违规
                    violations += 1
                    violation_details.append((rel_path, lineno, stripped[:120]))
            except Exception:
                pass

    return violations, violation_details


def count_file_compliance():
    """计算文件行数合规率"""
    target_dirs = [BASE_DIR / "api", BASE_DIR / "services", BASE_DIR / "contracts"]
    total_files = 0
    compliant_files = 0
    oversized = []

    for d in target_dirs:
        if not d.exists():
            continue
        for py_file in d.glob("*.py"):
            if py_file.name.startswith("__"):
                continue
            total_files += 1
            try:
                lines = sum(1 for _ in open(py_file, encoding="utf-8"))
                if lines <= 500:
                    compliant_files += 1
                else:
                    rel = py_file.relative_to(BASE_DIR)
                    oversized.append(f"{rel}: {lines} lines")
            except Exception:
                pass

    return compliant_files, total_files, oversized


def count_facade_coverage():
    """计算门面覆盖率（包含 W2 新增 8 个 Facade）"""
    facades = [
        BASE_DIR / "services" / "workflow_engine_facade.py",
        BASE_DIR / "services" / "node_executor_facade.py",
        BASE_DIR / "services" / "event_bus_adapter.py",
        BASE_DIR / "services" / "plumber_facade.py",
        BASE_DIR / "services" / "audit_facade.py",
        BASE_DIR / "services" / "workflow_helpers_facade.py",
        BASE_DIR / "services" / "review_runtime_facade.py",
        BASE_DIR / "services" / "dashboard_data_facade.py",
        BASE_DIR / "services" / "creative_task_status_facade.py",
        # W2 新增 8 个域 Facade (ADR-0223)
        BASE_DIR / "services" / "dispatch_facade.py",
        BASE_DIR / "services" / "video_facade.py",
        BASE_DIR / "services" / "billing_facade.py",
        BASE_DIR / "services" / "review_facade.py",
        BASE_DIR / "services" / "editing_facade.py",
        BASE_DIR / "services" / "fanout_facade.py",
        BASE_DIR / "services" / "taiji_facade.py",
        BASE_DIR / "services" / "api_node_facade.py",
    ]
    existing = sum(1 for f in facades if f.exists())
    target = len(facades)
    return existing, target


def count_mcp_coverage():
    """计算 MCP Server 覆盖率"""
    mcp_dir = BASE_DIR / "siqqis_core" / "src" / "siqqis_core" / "mcp"
    if not mcp_dir.exists():
        return 0, 4

    mcp_files = [f for f in mcp_dir.glob("*_mcp.py")]
    target = 4  # engine, executor, registry, gateway
    return len(mcp_files), target


def main():
    protocol_count, protocol_target = count_contract_coverage()
    reverse_deps, reverse_allowed, violation_details = count_reverse_dependencies()
    siqqis_core_violations, siqqis_core_allowed, siqqis_core_details = count_siqqis_core_boundary_violations()
    cross_domain_violations, cross_domain_details = count_cross_domain_imports()
    compliant, total, oversized = count_file_compliance()
    facade_count, facade_target = count_facade_coverage()
    mcp_count, mcp_target = count_mcp_coverage()

    # Calculate scores (0-100)
    contract_score = min(100, int(protocol_count / max(protocol_target, 1) * 100))
    reverse_dep_score = 100 if reverse_deps == 0 else max(0, 100 - reverse_deps * 20)
    siqqis_core_boundary_score = 100 if siqqis_core_violations == 0 else max(0, 100 - siqqis_core_violations * 5)
    # W4: 跨域导入评分——每违规扣 3 分，扣到 0 为止
    cross_domain_score = 100 if cross_domain_violations == 0 else max(0, 100 - cross_domain_violations * 3)
    file_compliance_score = int(compliant / max(total, 1) * 100)
    facade_score = int(facade_count / max(facade_target, 1) * 100)
    mcp_score = int(mcp_count / max(mcp_target, 1) * 100)

    overall = int(
        (contract_score + reverse_dep_score + siqqis_core_boundary_score + cross_domain_score
         + file_compliance_score + facade_score + mcp_score)
        / 7
    )

    results = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "overall_decoupling_score": overall,
        "metrics": {
            "contract_coverage": {
                "score": contract_score,
                "protocols_defined": protocol_count,
                "target": protocol_target,
            },
            "reverse_dependencies": {
                "score": reverse_dep_score,
                "violations": reverse_deps,
                "allowed_by_allowlist": reverse_allowed,
                "target": 0,
                "details": [{"file": f, "line": ln} for f, ln in violation_details],
            },
            "siqqis_core_boundary": {
                "score": siqqis_core_boundary_score,
                "violations": siqqis_core_violations,
                "allowed_by_allowlist": siqqis_core_allowed,
                "target": 0,
                "details": [{"file": f, "line": ln} for f, ln in siqqis_core_details],
            },
            "cross_domain_imports": {
                "score": cross_domain_score,
                "violations": cross_domain_violations,
                "target": 0,
                "details": [{"file": f, "line": ln, "content": c} for f, ln, c in cross_domain_details],
            },
            "file_compliance": {
                "score": file_compliance_score,
                "compliant": compliant,
                "total": total,
                "oversized": oversized,
            },
            "facade_coverage": {
                "score": facade_score,
                "facades": facade_count,
                "target": facade_target,
            },
            "mcp_coverage": {
                "score": mcp_score,
                "servers": mcp_count,
                "target": mcp_target,
            },
        },
    }

    # Print summary
    reverse_dep_detail = f"({reverse_deps} violations, {reverse_allowed} allowed)" if reverse_allowed else f"({reverse_deps} violations)"
    siqqis_core_boundary_detail = f"({siqqis_core_violations} violations, {siqqis_core_allowed} allowed)" if siqqis_core_allowed else f"({siqqis_core_violations} violations)"

    print("解耦度量报告")
    print("=" * 60)
    print(f"综合解耦分: {overall}/100")
    print("")
    print(f"  契约覆盖:       {contract_score:3d}% ({protocol_count}/{protocol_target} protocols)")
    print(f"  反向依赖:       {reverse_dep_score:3d}% {reverse_dep_detail}")
    print(f"  SIQQIS_CORE边界:       {siqqis_core_boundary_score:3d}% {siqqis_core_boundary_detail}")
    print(f"  services跨域:   {cross_domain_score:3d}% ({cross_domain_violations} top-level cross-domain imports)")
    print(f"  行数合规:       {file_compliance_score:3d}% ({compliant}/{total} files ≤500)")
    print(f"  门面覆盖:       {facade_score:3d}% ({facade_count}/{facade_target} facades)")
    print(f"  MCP覆盖:        {mcp_score:3d}% ({mcp_count}/{mcp_target} servers)")

    if violation_details:
        print("\n反向依赖违规:")
        for f, ln in violation_details:
            print(f"  ❌ {f}: {ln}")

    if siqqis_core_details:
        print("\nSIQQIS_CORE 边界违规:")
        for f, ln in siqqis_core_details:
            print(f"  ❌ {f}: {ln}")

    if cross_domain_details:
        print(f"\nservices 跨域导入违规 (W4 ADR-0223):")
        for f, ln, c in cross_domain_details:
            print(f"  ❌ {f}:{ln} — {c}")

    if oversized:
        print("\n超限文件:")
        for f in oversized:
            print(f"  ❌ {f}")

    # Save results
    output_path = BASE_DIR / "data" / "governance" / "decoupling_metrics.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\n结果保存到: {output_path}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
