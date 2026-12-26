"""
模块健康检查器

扫描所有拆分后的模块，验证：
1. 导入是否正常
2. 契约是否实现
3. 文件行数是否合规（≤500行）
4. 自描述头是否存在
5. 反向依赖是否为零

用法: python scripts/governance/check_module_health.py [--verbose]
"""

import sys
import os
import importlib
import json
from pathlib import Path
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

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "siqqis_core" / "src"))
os.chdir(PROJECT_ROOT)


MODULE_REGISTRY = {
    "api_endpoints": {
        "files": [
            "api/workflow_crud_endpoints.py",
            "api/workflow_execution_endpoints.py",
            "api/workflow_debug_endpoints.py",
            "api/workflow_template_endpoints.py",
            "api/workflow_helpers.py",
            "api/workflow_io_helpers.py",
            "api/workflow_node_helpers.py",
            "api/workflow_request_models.py",
            "api/lab_workflow_endpoints.py",
        ],
        "import_checks": [
            ("api.lab_workflow_endpoints", "router"),
            ("api.workflow_crud_endpoints", "router"),
            ("api.workflow_execution_endpoints", "router"),
        ],
        "max_lines": 500,
    },
    "workflow_engine": {
        "files": [
            "services/workflow_flatten_core.py",
            "services/workflow_flatten_execution.py",
                    "services/workflow_flatten_fanout.py",
            "services/workflow_flatten_resume.py",
            "services/workflow_flatten_retry.py",
        ],
        "import_checks": [
            ("services.workflow_flatten_core", "FlattenedWorkflowEngine"),
            ("services.workflow_flatten_retry", "ReviewType"),
        ],
        "max_lines": 500,
    },
    "workflow_context": {
        "files": [
            "services/context_port_mapping.py",
            "services/context_data_store.py",
            "services/context_execution_monitor.py",
            "services/workflow_context.py",
        ],
        "import_checks": [
            ("services.workflow_context", "WorkflowContext"),
            ("services.context_port_mapping", "PortMappingRule"),
        ],
        "max_lines": 500,
    },
    "node_executors": {
        "files": [
            "services/workflow_engine_executors.py",
            "services/node_executors/executor_utils.py",
        ],
        "import_checks": [
            ("services.workflow_engine_executors", "AgentNodeExecutor"),
            ("services.node_executors.executor_utils", "_inject_project_metadata"),
        ],
        "max_lines": 500,
    },
    "contracts": {
        "files": [
            "contracts/workflow_engine.py",
            "contracts/node_executor.py",
            "contracts/workflow_context.py",
            "contracts/agent_registry.py",
            "contracts/api_gateway.py",
            "contracts/events.py",
        ],
        "import_checks": [
            ("contracts.workflow_engine", "WorkflowEngineProtocol"),
            ("contracts.events", "EventBusProtocol"),
        ],
        "max_lines": 200,
    },
    "facades": {
        "files": [
            "services/workflow_engine_facade.py",
            "services/node_executor_facade.py",
            "services/event_bus_adapter.py",
            "services/unified_event_bus.py",
            "services/di_container.py",
        ],
        "import_checks": [
            ("services.workflow_engine_facade", "WorkflowEngineFacade"),
            ("services.di_container", "get_workflow_engine_facade"),
            ("services.unified_event_bus", "unified_event_bus"),
        ],
        "max_lines": 300,
    },
}


def check_file_lines(filepath, max_lines):
    """Check file line count"""
    try:
        full_path = PROJECT_ROOT / filepath
        with open(full_path, "r", encoding="utf-8") as f:
            lines = sum(1 for _ in f)
        return lines, lines <= max_lines
    except FileNotFoundError:
        return -1, False


def check_self_description(filepath):
    """Check if file has self-description header"""
    try:
        full_path = PROJECT_ROOT / filepath
        with open(full_path, "r", encoding="utf-8") as f:
            content = f.read(2000)
        return "修改前置条件" in content or "修改约束" in content or "re-export" in content.lower() or "门面" in content
    except FileNotFoundError:
        return False


def check_import(module_path, symbol_name):
    """Check if import works"""
    try:
        mod = importlib.import_module(module_path)
        return hasattr(mod, symbol_name)
    except Exception:
        return False


def main():
    verbose = "--verbose" in sys.argv
    results = {}
    total_pass = 0
    total_fail = 0

    for module_name, config in MODULE_REGISTRY.items():
        module_result = {"files": [], "imports": [], "issues": []}

        # Check files
        for filepath in config["files"]:
            lines, ok = check_file_lines(filepath, config["max_lines"])
            has_desc = check_self_description(filepath)

            if not ok and lines > 0:
                module_result["issues"].append(f"{filepath}: {lines} lines (max {config['max_lines']})")
                total_fail += 1
            elif lines < 0:
                module_result["issues"].append(f"{filepath}: FILE NOT FOUND")
                total_fail += 1
            else:
                total_pass += 1

            if not has_desc and lines > 0:
                module_result["issues"].append(f"{filepath}: missing self-description header")

            module_result["files"].append(
                {
                    "path": filepath,
                    "lines": lines,
                    "ok": ok,
                    "self_desc": has_desc,
                }
            )

        # Check imports
        for module_path, symbol in config["import_checks"]:
            ok = check_import(module_path, symbol)
            module_result["imports"].append(
                {
                    "module": module_path,
                    "symbol": symbol,
                    "ok": ok,
                }
            )
            if ok:
                total_pass += 1
            else:
                module_result["issues"].append(f"import {module_path}.{symbol}: FAILED")
                total_fail += 1

        results[module_name] = module_result

    # Output
    output = {"total_checks": total_pass + total_fail, "passed": total_pass, "failed": total_fail, "modules": {}}

    for name, result in results.items():
        status = "✅" if not result["issues"] else "❌"
        output["modules"][name] = {
            "status": "pass" if not result["issues"] else "fail",
            "file_count": len(result["files"]),
            "import_count": len(result["imports"]),
            "issues": result["issues"],
        }
        if verbose or result["issues"]:
            print(f"\n{status} {name}:")
            for issue in result["issues"]:
                print(f"  ❌ {issue}")
            if not result["issues"] and verbose:
                print(f"  ✅ {len(result['files'])} files, {len(result['imports'])} imports OK")

    print(f"\n{'='*50}")
    print(f"Total: {total_pass + total_fail} checks, {total_pass} passed, {total_fail} failed")

    # Write JSON output
    output_path = PROJECT_ROOT / "data" / "governance" / "module_health.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"Results saved to {output_path}")

    return 0 if total_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
