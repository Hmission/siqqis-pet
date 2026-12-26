"""
kg_sphere3d_perf_probe.py — S6-0 sphere3d 性能探针

验证 sphere3d 镜头的数据吞吐量和降级阈值契约：
  1. 从知识图谱中采样节点（最多 600 个）
  2. 验证 MAX_LABEL_NODES=200 / MAX_EDGE_NODES=500 常量在 JS 文件中存在
  3. 估算渲染数据量是否符合 <30fps 风险阈值
  4. 输出 pass / warn / block 结论

用法：
  python scripts/governance/kg_sphere3d_perf_probe.py
  python scripts/governance/kg_sphere3d_perf_probe.py --node-count 600

ADR: ADR-0080-kg-all-lenses-full-chain
SSOT: docs/platform/KG_LENS_SPHERE3D_DESIGN_20260514.md
"""

from __future__ import annotations

import argparse
import json
import re
import sys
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

ROOT = Path(__file__).resolve().parents[2]
SPHERE3D_JS = ROOT / "human_review" / "web_ui" / "static" / "js" / "kg_lens_sphere3d.js"
KG_JSON_CANDIDATES = [
    ROOT / "data" / "knowledge_graph.json",
    ROOT / "data" / "knowledge_graph" / "knowledge_graph.json",
]

LOD_LABEL_THRESHOLD = 200
LOD_EDGE_THRESHOLD = 500
PERF_FPS_RISK_ABOVE = 500  # 节点 > 500 时 30fps 不保证


def _read_js_constants() -> dict[str, int]:
    js = SPHERE3D_JS.read_text(encoding="utf-8")
    constants: dict[str, int] = {}
    for match in re.finditer(r"var (MAX_LABEL_NODES|MAX_EDGE_NODES)\s*=\s*(\d+)", js):
        constants[match.group(1)] = int(match.group(2))
    return constants


def _load_sample_graph(node_count_hint: int = 600) -> tuple[int, int]:
    for p in KG_JSON_CANDIDATES:
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                nodes = data.get("nodes") or []
                edges = data.get("edges") or []
                return len(nodes), len(edges)
            except Exception:
                pass
    return node_count_hint, node_count_hint * 2


def main() -> int:
    parser = argparse.ArgumentParser(description="sphere3d 性能探针")
    parser.add_argument("--node-count", type=int, default=0, help="覆盖节点数（默认读取真实图谱）")
    args = parser.parse_args()

    print("=== kg_sphere3d_perf_probe · S6-0 ===\n")

    # 1. 验证 JS 常量
    if not SPHERE3D_JS.exists():
        print(f"BLOCK  kg_lens_sphere3d.js 不存在: {SPHERE3D_JS}")
        return 2
    constants = _read_js_constants()
    ok_label = constants.get("MAX_LABEL_NODES") == LOD_LABEL_THRESHOLD
    ok_edge = constants.get("MAX_EDGE_NODES") == LOD_EDGE_THRESHOLD
    print(
        f"[JS LOD] MAX_LABEL_NODES={constants.get('MAX_LABEL_NODES')} (expect {LOD_LABEL_THRESHOLD}) → {'✅' if ok_label else '❌'}"
    )
    print(
        f"[JS LOD] MAX_EDGE_NODES={constants.get('MAX_EDGE_NODES')}  (expect {LOD_EDGE_THRESHOLD}) → {'✅' if ok_edge else '❌'}"
    )

    if not (ok_label and ok_edge):
        print("\nBLOCK  JS LOD 常量不符合设计 — 请修复 kg_lens_sphere3d.js")
        return 2

    # 2. 节点数检查
    node_count, edge_count = _load_sample_graph()
    if args.node_count:
        node_count = args.node_count
        edge_count = node_count * 2
    print(f"\n[图谱规模] nodes={node_count}, edges={edge_count}")

    if node_count > PERF_FPS_RISK_ABOVE:
        verdict = "WARN"
        detail = f"节点 {node_count} > {PERF_FPS_RISK_ABOVE}，sphere3d 将触发 fallback2d 降级回 2D — 行为符合设计"
        exit_code = 0  # 降级是预期行为，不阻断
    elif node_count > LOD_LABEL_THRESHOLD:
        verdict = "PASS"
        detail = f"节点 {node_count} > {LOD_LABEL_THRESHOLD}，将隐藏标签（LOD 生效）"
        exit_code = 0
    else:
        verdict = "PASS"
        detail = f"节点 {node_count} ≤ {LOD_LABEL_THRESHOLD}，全量标签可渲染"
        exit_code = 0

    print(f"\n[结论] {verdict} — {detail}")
    print("\n=== 探针完成 ===")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
