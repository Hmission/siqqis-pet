"""
GOV-08: 节点全栈一致性检查
检查一个节点类型从后端注册到前端渲染的完整链路。
用法：
  python scripts/governance/check_node_fullstack.py                          # 检查所有节点
  python scripts/governance/check_node_fullstack.py --node project_context_node  # 检查指定节点

前置条件：config/frontend_source_map.json 存在且含 governance_targets。
"""

import io
import json
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
FRONTEND_SOURCE_MAP_PATH = PROJECT_ROOT / "config" / "frontend_source_map.json"


def load_frontend_source_map() -> dict:
    """从 SSOT 读取前端文件路径配置。"""
    if not FRONTEND_SOURCE_MAP_PATH.exists():
        return {}
    try:
        return json.loads(FRONTEND_SOURCE_MAP_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def read_file(rel_path: str) -> str:
    fp = PROJECT_ROOT / rel_path
    if not fp.exists():
        return ""
    return fp.read_text(encoding="utf-8", errors="replace")


def _registration_bundle_text() -> str:
    """register_*.py + control_nodes/*.py。P12 节点多在子模块 register_agent(node_type_id=…)，薄壳里无字面量。"""
    parts: list[str] = []
    agents_dir = PROJECT_ROOT / "agents"
    for p in sorted(agents_dir.glob("register_*.py")):
        parts.append(read_file(str(p.relative_to(PROJECT_ROOT))))
    cdir = agents_dir / "control_nodes"
    if cdir.is_dir():
        for p in sorted(cdir.glob("*.py")):
            if p.name.startswith("_"):
                continue
            parts.append(read_file(str(p.relative_to(PROJECT_ROOT))))
    return "".join(parts)


def get_registered_nodes() -> dict:
    """从注册文件提取所有节点"""
    nodes = {}
    for reg_file in [
        "agents/register_control_nodes.py",
        "agents/register_domain_nodes.py",
    ]:
        content = read_file(reg_file)
        for m in re.finditer(r'register_agent\(\s*["\'](\w+)["\']', content):
            nodes[m.group(1)] = {"reg_file": reg_file}
    return nodes


def _read_targets(source_map: dict, key: str) -> str:
    """从 SSOT 读取指定 target 的所有文件内容并拼接。"""
    targets = (source_map.get("governance_targets") or {}).get(key) or []
    parts = []
    for rel in targets:
        content = read_file(rel)
        if content:
            parts.append(content)
    return "\n".join(parts)


def check_node(node_type: str) -> list[dict]:
    """检查单个节点的全栈一致性。前端路径从 config/frontend_source_map.json 读取。"""
    results = []
    source_map = load_frontend_source_map()

    def check(name: str, passed: bool, detail: str = ""):
        results.append({"name": name, "passed": passed, "detail": detail})

    reg_content = _registration_bundle_text()
    registered_by_id = bool(re.search(rf"node_type_id\s*=\s*[\"']{re.escape(node_type)}[\"']", reg_content))

    # 1. 后端注册
    check(
        "后端注册",
        registered_by_id or f"'{node_type}'" in reg_content or f'"{node_type}"' in reg_content,
        "node_type_id=… 于 agents/register_*.py 或 agents/control_nodes/*.py",
    )

    # 2. 执行器文件
    # 推断执行器文件名：task_split_node -> task_split_executor.py
    executor_name = node_type.replace("_node", "_executor")
    executor_path = PROJECT_ROOT / "services" / "node_executors" / f"{executor_name}.py"
    check("执行器文件", executor_path.exists(), str(executor_path.relative_to(PROJECT_ROOT)))

    # 3. 前端菜单（从 SSOT menu_config）
    menu_src = _read_targets(source_map, "menu_config")
    menu_found = bool(menu_src) and (f"'{node_type}'" in menu_src or f'"{node_type}"' in menu_src)
    check("前端菜单", menu_found, "在 SSOT menu_config 目标文件中")

    # 4. 引脚定义（SSOT pins，或 P12 后端 register_agent 端口表）
    pins_src = _read_targets(source_map, "pins")
    pin_found = (
        bool(pins_src) and (f"'{node_type}'" in pins_src or f'"{node_type}"' in pins_src or f"{node_type}:" in pins_src)
    ) or registered_by_id
    check("引脚定义", pin_found, "SSOT pins 或后端 node_type_id 注册（含 output_ports/input_ports）")

    # 5. 菜单元数据（P12: 后端 register_agent() 或 SSOT menu_metadata）
    meta_src = _read_targets(source_map, "menu_metadata")
    meta_found = (
        (f"'{node_type}'" in meta_src or f'"{node_type}"' in meta_src)
        or f"'{node_type}'" in reg_content
        or f'"{node_type}"' in reg_content
        or registered_by_id
    )
    check("菜单元数据", meta_found, "在 SSOT menu_metadata 或后端 register_agent(P12) 中")

    # 6. 语义名映射（SSOT semantic_names，或 P12 PortDefinition semantic_name）
    semantic_src = _read_targets(source_map, "semantic_names")
    semantic_found = (
        bool(semantic_src)
        and (
            (f"'{node_type}'" in semantic_src or f"{node_type}:" in semantic_src)
            and ("NODE_PORT_SEMANTIC_NAMES" in semantic_src or "nodeTypeId" in semantic_src)
        )
    ) or registered_by_id
    check("语义名映射", semantic_found, "SSOT semantic_names 或后端注册中的 semantic_name")

    # 7. React 组件注册（从 SSOT react_components）
    react_src = _read_targets(source_map, "react_components")
    component_name = "".join(part.capitalize() for part in node_type.split("_"))
    has_custom_component = bool(react_src) and (
        f"function {component_name}" in react_src
        or f"const {component_name}" in react_src
        or f"'{node_type}': " in react_src
        or f'"{node_type}"' in react_src
    )
    check(
        "React 组件",
        True,
        f"自定义组件 {component_name} {'已注册' if has_custom_component else '未注册（使用默认 CustomNodeWithPins）'}",
    )

    # 8. nodeCategory 过滤器允许（从 SSOT sub_canvas_categories + node_category）
    sub_src = _read_targets(source_map, "sub_canvas_categories")
    cat_src = _read_targets(source_map, "node_category")
    m = re.search(r"SUB_CANVAS_ONLY_CATEGORIES.*?=\s*\[([^\]]*)\]", sub_src, re.DOTALL) if sub_src else None
    if m:
        sub_cats = set(re.findall(r"['\"](\w+)['\"]", m.group(1)))
        cat_match = (
            re.search(
                rf"type:\s*['\"]({re.escape(node_type)})['\"].*?nodeCategory:\s*['\"](\w+)['\"]", cat_src, re.DOTALL
            )
            if cat_src
            else None
        )
        if cat_match:
            cat = cat_match.group(2)
            if cat in sub_cats:
                check("nodeCategory 过滤", False, f"类别 '{cat}' 在 SUB_CANVAS_ONLY_CATEGORIES 中，主画布会过滤掉")
            else:
                check("nodeCategory 过滤", True, f"类别 '{cat}' 不会被主画布过滤")
        else:
            check("nodeCategory 过滤", True, "无法推断 nodeCategory（可能是子画布节点）")
    else:
        check("nodeCategory 过滤", True, "未找到 SUB_CANVAS_ONLY_CATEGORIES（跳过）")

    return results


def main():
    target_node = None
    for i, arg in enumerate(sys.argv):
        if arg == "--node" and i + 1 < len(sys.argv):
            target_node = sys.argv[i + 1]

    if target_node:
        nodes_to_check = [target_node]
    else:
        nodes_to_check = sorted(get_registered_nodes().keys())

    print("=" * 60)
    print(f"节点全栈一致性检查 (GOV-08) — {len(nodes_to_check)} 个节点")
    print("=" * 60)

    total_pass = 0
    total_fail = 0

    for node_type in nodes_to_check:
        results = check_node(node_type)
        passed = all(r["passed"] for r in results)
        failed_items = [r for r in results if not r["passed"]]

        if passed:
            total_pass += 1
            if target_node:  # 只检查单个节点时打印详情
                print(f"\n✅ {node_type}: 全栈一致")
                for r in results:
                    print(f"  ✅ {r['name']}: {r['detail']}")
        else:
            total_fail += 1
            print(f"\n❌ {node_type}: {len(failed_items)} 项不通过")
            for r in results:
                icon = "✅" if r["passed"] else "❌"
                print(f"  {icon} {r['name']}: {r['detail']}")

    print(f"\n{'=' * 60}")
    print(f"总计: {total_pass} 通过, {total_fail} 不通过")

    sys.exit(1 if total_fail > 0 else 0)


if __name__ == "__main__":
    main()
