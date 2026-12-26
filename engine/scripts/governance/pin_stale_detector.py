"""
GOV-PIN: 引脚过时检测
对比 node_registry.json 引脚定义 vs workflow JSON 实际引脚使用，标记不一致。

用法：
  python scripts/governance/pin_stale_detector.py                    # 扫描所有 workflow
  python scripts/governance/pin_stale_detector.py --workflow <path>  # 扫描指定 workflow
  python scripts/governance/pin_stale_detector.py --json             # JSON 输出
  python scripts/governance/pin_stale_detector.py --quick            # 快速模式
"""

import io
import json
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
REGISTRY_PATH = PROJECT_ROOT / "data" / "node_registry.json"
REPORT_DIR = PROJECT_ROOT / "data" / "governance_reports"
REPORT_PATH = REPORT_DIR / "pin_stale_report.json"

# Handle 解析正则
_RE_DATA_IN = re.compile(r"^(.+)-data-in-(\d+)$")
_RE_DATA_OUT = re.compile(r"^(.+)-data-out-(\d+)$")
_RE_EXEC_IN = re.compile(r"^(.+)-execution-in$")
_RE_EXEC_OUT = re.compile(r"^(.+)-execution-out-(\d+)$")


def load_registry() -> dict[str, dict]:
    """加载 node_registry.json，返回 node_type_id -> {pins: {input:[], output:[]}} 映射。"""
    if not REGISTRY_PATH.exists():
        return {}
    try:
        data = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"[WARN] 无法解析 node_registry.json: {e}", file=sys.stderr)
        return {}
    result = {}
    for node in data.get("nodes", []):
        nid = node.get("node_type_id")
        if nid:
            result[nid] = {"pins": node.get("pins", {})}
    return result


def find_workflows(quick: bool, single_path: str | None) -> list[tuple[str, Path]]:
    """
    查找待扫描的 workflow 文件。
    返回 [(workflow_id_or_name, path), ...]
    """
    if single_path:
        p = Path(single_path)
        if not p.is_absolute():
            p = PROJECT_ROOT / p
        if p.exists():
            return [(p.stem, p)]
        return []

    workflows_dir = PROJECT_ROOT / "data" / "workflows"
    definitions_dir = workflows_dir / "definitions"
    migration_dir = PROJECT_ROOT / "data" / "migration_backups"

    result: list[tuple[str, Path]] = []

    if quick:
        # 只检查 data/workflows/ 下的定义文件，不递归子目录
        if definitions_dir.exists():
            for f in definitions_dir.glob("*.json"):
                result.append((f.stem, f))
        # 顶层 workflows 目录下的 json（若有）
        if workflows_dir.exists():
            for f in workflows_dir.glob("*.json"):
                result.append((f.stem, f))
    else:
        # 全量：definitions + migration_backups
        if definitions_dir.exists():
            for f in definitions_dir.glob("*.json"):
                result.append((f.stem, f))
        if workflows_dir.exists():
            for f in workflows_dir.glob("*.json"):
                if (f.stem, f) not in result:
                    result.append((f.stem, f))
        if migration_dir.exists():
            for f in migration_dir.glob("llm_pins_*.json"):
                result.append((f.stem, f))

    return result


def parse_handle(handle: str) -> tuple[str | None, str | None, int | None]:
    """
    解析 handle ID。
    返回 (node_id, direction, index)，direction 为 'data-in'|'data-out'|'execution-in'|'execution-out'。
    无法解析时返回 (None, None, None)。
    """
    if not handle or not isinstance(handle, str):
        return (None, None, None)
    m = _RE_DATA_IN.match(handle)
    if m:
        return (m.group(1), "data-in", int(m.group(2)))
    m = _RE_DATA_OUT.match(handle)
    if m:
        return (m.group(1), "data-out", int(m.group(2)))
    m = _RE_EXEC_IN.match(handle)
    if m:
        return (m.group(1), "execution-in", 0)
    m = _RE_EXEC_OUT.match(handle)
    if m:
        return (m.group(1), "execution-out", int(m.group(2)))
    return (None, None, None)


def _get_node_type_id(node: dict) -> str | None:
    """从 workflow node 提取 nodeTypeId。"""
    data = node.get("data") or {}
    return data.get("nodeTypeId")


def detect_stale_pins(
    workflow_data: dict,
    registry: dict[str, dict],
    workflow_id: str,
) -> list[dict]:
    """
    检测单个 workflow 的引脚过时问题。
    返回不一致项列表，每项含 type, workflow_id, edge_id, node_id, detail 等。
    """
    issues: list[dict] = []
    nodes = workflow_data.get("nodes", [])
    edges = workflow_data.get("edges", [])

    # 构建 node_id -> node_type_id
    node_id_to_type: dict[str, str] = {}
    for n in nodes:
        nid = n.get("id")
        if nid:
            tid = _get_node_type_id(n)
            if tid:
                node_id_to_type[nid] = tid
            else:
                # 可能为集群/子画布等，无 nodeTypeId 则跳过
                pass

    # 仅检查 data 类型的 edge
    for edge in edges:
        ed = edge.get("data") or {}
        conn_type = ed.get("connectionType") or ed.get("targetPinType")
        if conn_type and conn_type != "data":
            continue

        source_handle = edge.get("sourceHandle")
        target_handle = edge.get("targetHandle")
        edge_id = edge.get("id", "")

        src_node_id, src_dir, src_idx = parse_handle(source_handle)
        tgt_node_id, tgt_dir, tgt_idx = parse_handle(target_handle)

        if not src_node_id or not tgt_node_id:
            continue

        # 检查 source 端
        src_type = node_id_to_type.get(src_node_id)
        if src_type:
            if src_type not in registry:
                issues.append(
                    {
                        "type": "NODE_TYPE_NOT_IN_REGISTRY",
                        "workflow_id": workflow_id,
                        "edge_id": edge_id,
                        "node_id": src_node_id,
                        "node_type_id": src_type,
                        "detail": f"source 节点类型 {src_type} 不在 registry 中",
                    }
                )
            else:
                pins = registry[src_type].get("pins", {})
                out_pins = pins.get("output", [])
                if src_dir == "data-out" and src_idx is not None:
                    if src_idx >= len(out_pins):
                        issues.append(
                            {
                                "type": "PIN_INDEX_OUT_OF_RANGE",
                                "workflow_id": workflow_id,
                                "edge_id": edge_id,
                                "node_id": src_node_id,
                                "node_type_id": src_type,
                                "handle": source_handle,
                                "direction": "output",
                                "index": src_idx,
                                "registry_count": len(out_pins),
                                "detail": f"output 引脚索引 {src_idx} 超出 registry 定义数量 {len(out_pins)}",
                            }
                        )
                    elif len(out_pins) != 0 and src_idx < len(out_pins):
                        # 可选：PIN_COUNT_CHANGED 在汇总时统计
                        pass

        # 检查 target 端
        tgt_type = node_id_to_type.get(tgt_node_id)
        if tgt_type:
            if tgt_type not in registry:
                issues.append(
                    {
                        "type": "NODE_TYPE_NOT_IN_REGISTRY",
                        "workflow_id": workflow_id,
                        "edge_id": edge_id,
                        "node_id": tgt_node_id,
                        "node_type_id": tgt_type,
                        "detail": f"target 节点类型 {tgt_type} 不在 registry 中",
                    }
                )
            else:
                pins = registry[tgt_type].get("pins", {})
                in_pins = pins.get("input", [])
                if tgt_dir == "data-in" and tgt_idx is not None:
                    if tgt_idx >= len(in_pins):
                        issues.append(
                            {
                                "type": "PIN_INDEX_OUT_OF_RANGE",
                                "workflow_id": workflow_id,
                                "edge_id": edge_id,
                                "node_id": tgt_node_id,
                                "node_type_id": tgt_type,
                                "handle": target_handle,
                                "direction": "input",
                                "index": tgt_idx,
                                "registry_count": len(in_pins),
                                "detail": f"input 引脚索引 {tgt_idx} 超出 registry 定义数量 {len(in_pins)}",
                            }
                        )

        # 检查 portMappings
        port_mappings = (edge.get("data") or {}).get("portMappings") or []
        for pm in port_mappings:
            src_port = pm.get("source_port")
            tgt_port = pm.get("target_port")
            if not src_port and not tgt_port:
                continue

            src_type = node_id_to_type.get(src_node_id)
            tgt_type = node_id_to_type.get(tgt_node_id)

            if src_port and src_type and src_type in registry:
                out_pins = registry[src_type].get("pins", {}).get("output", [])
                names = {p.get("name") for p in out_pins if p.get("name")}
                if names and src_port not in names:
                    issues.append(
                        {
                            "type": "PORT_NAME_MISMATCH",
                            "workflow_id": workflow_id,
                            "edge_id": edge_id,
                            "node_id": src_node_id,
                            "node_type_id": src_type,
                            "port": src_port,
                            "role": "source_port",
                            "registry_names": list(names),
                            "detail": f"source_port '{src_port}' 在 registry output 中不存在，合法名: {names}",
                        }
                    )

            if tgt_port and tgt_type and tgt_type in registry:
                in_pins = registry[tgt_type].get("pins", {}).get("input", [])
                names = {p.get("name") for p in in_pins if p.get("name")}
                if names and tgt_port not in names:
                    issues.append(
                        {
                            "type": "PORT_NAME_MISMATCH",
                            "workflow_id": workflow_id,
                            "edge_id": edge_id,
                            "node_id": tgt_node_id,
                            "node_type_id": tgt_type,
                            "port": tgt_port,
                            "role": "target_port",
                            "registry_names": list(names),
                            "detail": f"target_port '{tgt_port}' 在 registry input 中不存在，合法名: {names}",
                        }
                    )

    return issues


def main() -> None:
    args = sys.argv[1:]
    json_only = "--json" in args
    quick = "--quick" in args
    single_path: str | None = None
    for i, a in enumerate(args):
        if a == "--workflow" and i + 1 < len(args):
            single_path = args[i + 1]
            break

    registry = load_registry()
    if not registry:
        print("[ERROR] node_registry.json 不存在或为空", file=sys.stderr)
        sys.exit(1)

    workflows = find_workflows(quick=quick, single_path=single_path)
    if not workflows:
        scope = "data/workflows/ (quick)" if quick else "全量"
        print(f"[WARN] 未找到 workflow 文件 ({scope})", file=sys.stderr)
        if not json_only:
            print("未找到 workflow 文件")
        sys.exit(0)

    all_issues: list[dict] = []
    passed_count = 0
    failed_count = 0

    for wf_id, path in workflows:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as e:
            if not json_only:
                print(f"❌ {path.relative_to(PROJECT_ROOT)}: JSON 解析失败 - {e}")
            failed_count += 1
            all_issues.append(
                {
                    "type": "PARSE_ERROR",
                    "workflow_id": wf_id,
                    "path": str(path.relative_to(PROJECT_ROOT)),
                    "detail": str(e),
                }
            )
            continue

        issues = detect_stale_pins(data, registry, wf_id)
        if issues:
            failed_count += 1
            all_issues.extend(issues)
            if not json_only:
                print(f"❌ {path.relative_to(PROJECT_ROOT)}: {len(issues)} 项不一致")
                for iss in issues[:5]:
                    print(f"    - [{iss['type']}] {iss.get('detail', '')}")
                if len(issues) > 5:
                    print(f"    ... 共 {len(issues)} 项")
        else:
            passed_count += 1
            if not json_only:
                print(f"✅ {path.relative_to(PROJECT_ROOT)}")

    # 输出 JSON 报告
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    report = {
        "check": "pin_stale_detector",
        "total_workflows": len(workflows),
        "passed": passed_count,
        "failed": failed_count,
        "issues": all_issues,
    }
    try:
        REPORT_PATH.write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception as e:
        print(f"[WARN] 无法写入报告: {e}", file=sys.stderr)

    if not json_only:
        print(f"\n{'=' * 60}")
        print(f"总计: {passed_count} 通过, {failed_count} 不通过")
        print(f"报告: {REPORT_PATH.relative_to(PROJECT_ROOT)}")

    if json_only:
        print(json.dumps(report, ensure_ascii=False, indent=2))

    sys.exit(1 if failed_count > 0 else 0)


if __name__ == "__main__":
    main()
