"""生成 NODE_TYPE 治理全表 Markdown（MULTIDIM §十五 / Wave B §十四-3）。

修改前置条件:
  - 已读 docs/workflow_studio/MULTIDIM_GOVERNANCE_711_CONVERGENCE_PLAN.md §十五、§十四
  - 理解 AgentRegistry 与 menuBindings 扁平菜单行格式
修改约束:
  - 禁止手改产出 `NODE_TYPE_GOVERNANCE_TABLE.md` 正文；改列定义请改本脚本后重跑
  - 不修改 pipeline/、workflow 扁平执行引擎；仅治理脚本与文档产物
"""

from __future__ import annotations

import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

MENU_BINDINGS = PROJECT_ROOT / "human_review" / "web_ui" / "src" / "features" / "context-menus" / "menuBindings.ts"
OUTPUT_MD = PROJECT_ROOT / "docs" / "workflow_studio" / "NODE_TYPE_GOVERNANCE_TABLE.md"

# 与执行可视 / SSE / 轮询相关的节点（MULTIDIM §十一 对齐用粗粒度标记，非穷尽）
_SSE_OR_POLL_HINT = frozenset(
    {
        "video_polling_list_node",
        "task_dispatch_node",
        "api_video_node",
        "api_image_node",
        "video_generate",
        "image_generate",
        "preview_video_node",
        "preview_image_node",
    }
)


def _md_cell(s: str) -> str:
    return s.replace("|", "\\|").replace("\n", " ")


def collect_menu_bindings_map() -> dict[str, list[str]]:
    """从 menuBindings.ts 抽取 menu id → node_type_id（含 create-cluster 的集群类型）。"""
    text = MENU_BINDINGS.read_text(encoding="utf-8")
    mp: dict[str, list[str]] = defaultdict(list)

    for line in text.splitlines():
        if "type:" not in line:
            continue
        m_typ = re.search(r"type: '([^']+)'", line)
        if not m_typ:
            continue
        nid = m_typ.group(1)
        m_mid = re.search(r"id: '([^']+)'", line)
        if not m_mid:
            continue
        menu_id = m_mid.group(1)
        if "create-node" in line:
            mp[nid].append(menu_id)
        elif "create-cluster" in line:
            mp[nid].append(f"{menu_id}(cluster)")

    # 去重保序
    out: dict[str, list[str]] = {}
    for k, v in mp.items():
        seen: set[str] = set()
        uniq = []
        for x in v:
            if x not in seen:
                seen.add(x)
                uniq.append(x)
        out[k] = uniq
    return out


def main() -> None:
    from scripts.generation.gen_canvas_pin_index import get_registered_nodes
    from services.workflow_engine_node_handlers import NODE_TYPE_HANDLERS

    if not MENU_BINDINGS.is_file():
        raise FileNotFoundError(MENU_BINDINGS)

    nodes = get_registered_nodes()
    by_id = {n.node_type_id: n for n in nodes}
    ordered = sorted(by_id.keys())
    menu_map = collect_menu_bindings_map()

    built = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines = [
        "---",
        "doc_id: node-type-governance-table",
        "title: 节点类型治理全表（自动生成）",
        "type: reference",
        f"updated: {built[:10]}",
        "generated_at: " + built,
        "status: active",
        "module: workflow_studio",
        "relates:",
        "  - multidim-governance-711-convergence-plan",
        "  - NODE_REGISTRATION_AND_PINS_SPEC",
        "  - CANVAS_NODE_PIN_INDEX",
        "---",
        "",
        "# 节点类型治理全表",
        "",
        "> **自动生成**：在仓库根执行 `python scripts/governance/gen_node_type_governance_table.py`",
        "> **用途**：落盘全量 `node_type_id` 与 **注册表 / 引擎 handler / 右键菜单** 对齐关系；引脚字段级索引见 "
        "[`CANVAS_NODE_PIN_INDEX.md`](./CANVAS_NODE_PIN_INDEX.md)。 **`port_registry` 细项**见 `schemas/port_registry.py` 与契约单刷用例。",
        "",
        f"> **行数**：{len(ordered)}（与当前 `AgentRegistry` 注册快照一致）",
        "",
        "| `node_type_id` | 显示名 | category / 资产 node_type | executor | "
        "`workflow_engine_node_handlers` | 菜单项 id (`menuBindings`) | qc_retry | SSE/轮询粗标 | design_doc |",
        "|---|---|---|---|---|---|---|---|---|",
    ]

    for nid in ordered:
        n = by_id[nid]
        ex = n.executor_class
        if ex is not None:
            ex_s = f"`{ex.__module__}.{ex.__name__}`"
        else:
            ex_s = "—"

        h = NODE_TYPE_HANDLERS.get(nid)
        if callable(h):
            h_s = f"`{getattr(h, '__name__', type(h).__name__)}`"
        else:
            h_s = "—"

        menus = menu_map.get(nid, [])
        menu_s = ", ".join(f"`{m}`" for m in menus) if menus else "—"

        qc_bits = []
        if n.qc_retry_in:
            qc_bits.append("in")
        if n.qc_retry_out:
            qc_bits.append("out")
        qc_s = "·".join(qc_bits) if qc_bits else "—"

        sse_s = "Y" if nid in _SSE_OR_POLL_HINT else "—"

        ddoc = n.design_doc or "—"
        lines.append(
            "| `{nid}` | {name} | {cat} / {nt} | {ex} | {hdl} | {mu} | {qc} | {sse} | {doc} |".format(
                nid=nid,
                name=_md_cell(n.name),
                cat=n.category.value,
                nt=n.node_type.value,
                ex=ex_s,
                hdl=h_s,
                mu=menu_s,
                qc=qc_s,
                sse=sse_s,
                doc=_md_cell(ddoc),
            )
        )

    OUTPUT_MD.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    rel = OUTPUT_MD.relative_to(PROJECT_ROOT)
    print(f"[OK] {len(ordered)} rows -> {rel}")


if __name__ == "__main__":
    main()
