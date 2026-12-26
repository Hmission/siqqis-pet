#!/usr/bin/env python3
"""
kg_query — 问谱 CLI · KG 导航命令行入口

用法:
    python scripts/search/kg_query.py --node <文件名>        # 定位文件
    python scripts/search/kg_query.py --impact <文件名>      # 影响分析
    python scripts/search/kg_query.py --blast <文件名>       # 波及分析
    python scripts/search/kg_query.py --hotspots             # 热点检测
    python scripts/search/kg_query.py --coupling             # 耦合分析
    python scripts/search/kg_query.py --who-calls <文件名>   # 调用者查询
    python scripts/search/kg_query.py --related-docs <关键词> # 关联文档
    python scripts/search/kg_query.py --rag <查询>           # RAG 语义搜索
    
ADR-0232: 为 gate 输出的 kg_query_hints 提供标准 CLI 入口。

【ADR-0384 E10 · 分层口径必读】
本 CLI 是 Wenpu 门面，设计上 **lite-first**：`impact`/`blast` 走 lite 定位模块 → shard BFS，
而 `.qoder/`、`config/` 等不属于任何模块 slice 的路径会返回 `status: miss`。
**miss 不等于图谱里没有**（实测：全量图 40782 节点里三个 .qoder/hooks 守卫节点均在）。
因此：
  1) miss 时本 CLI 会**主动打印升阶命令**（避免代理误判为“谱不到”而直接降级 Grep，
     进而撞上 KG 旁路事前硬阻断形成死循环 —— ADR-0383 C15）；
  2) 提供 `--tier full`（显式升阶，调 Wenpu.upgrade）与 `--escalate-on-miss`（miss 后自动升阶重查）；
  3) 不默认自动跳 full（尊重 lite-first 设计纪律：full 图 300MB+、加载慢）。
"""
from __future__ import annotations

import argparse
import json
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

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))


def _ensure_bootstrap():
    try:
        from utils.env_bootstrap import bootstrap
        bootstrap(verbose=False)
    except Exception:
        pass


def main():
    parser = argparse.ArgumentParser(description="问谱 CLI — KG 导航")
    parser.add_argument("--node", help="定位文件/模块")
    parser.add_argument("--impact", help="影响分析: 此文件被谁依赖")
    parser.add_argument("--blast", help="波及分析: 此文件影响谁")
    parser.add_argument("--blast-up", action="store_true", help="blast 向上追溯")
    parser.add_argument("--depth", type=int, default=2, help="blast 深度")
    parser.add_argument("--hotspots", action="store_true", help="热点检测")
    parser.add_argument("--coupling", action="store_true", help="耦合分析")
    parser.add_argument("--who-calls", help="谁调用了此文件")
    parser.add_argument("--who-depends", help="谁依赖了此文件")
    parser.add_argument("--related-docs", help="关联文档搜索")
    parser.add_argument("--rag", help="RAG 语义检索")
    parser.add_argument("--tier", choices=["auto", "lite", "full"], default="auto",
                        help="数据层（ADR-0384 E10）：auto=现状 lite-first；full=先 Wenpu.upgrade 再查")
    parser.add_argument("--escalate-on-miss", action="store_true",
                        help="miss 时自动升阶到 full 重查一次（代价：加载全量图）")
    parser.add_argument("--json", action="store_true", help="JSON 输出")

    args = parser.parse_args()

    _ensure_bootstrap()

    try:
        from scripts.search.kg_wenpu import Wenpu
    except ImportError as e:
        result = {"ok": False, "error": f"问谱导入失败: {e}"}
        print(json.dumps(result, ensure_ascii=False))
        sys.exit(1)

    result = None

    # ADR-0384 E10：显式升阶（唯一 full 入口是 Wenpu.upgrade）
    if args.tier == "full":
        try:
            up = Wenpu.upgrade("full")
            if isinstance(up, dict) and up.get("error"):
                print(f"[kg_query] 升阶 full 失败: {up['error']}", file=sys.stderr)
        except Exception as e:
            print(f"[kg_query] 升阶 full 异常: {type(e).__name__}: {e}", file=sys.stderr)

    def _query():
        if args.node:
            return Wenpu.find(args.node)
        if args.impact:
            return Wenpu.impact(args.impact)
        if args.blast:
            return Wenpu.blast(args.blast, direction="upstream" if args.blast_up else "downstream",
                               depth=args.depth)
        if args.hotspots:
            return Wenpu.hotspots()
        if args.coupling:
            return Wenpu.coupling()
        if args.who_calls:
            return Wenpu.who_calls(args.who_calls)
        if args.who_depends:
            return Wenpu.who_depends(args.who_depends)
        if args.related_docs:
            return Wenpu.related_docs(args.related_docs)
        if args.rag:
            return Wenpu.rag(args.rag)
        return None

    if not any([args.node, args.impact, args.blast, args.hotspots, args.coupling,
                args.who_calls, args.who_depends, args.related_docs, args.rag]):
        parser.print_help()
        sys.exit(0)

    result = _query()

    # ADR-0384 E10：miss 判型与升阶（miss ≠ 图谱里没有）
    def _is_miss(res) -> bool:
        if res is None:
            return True
        if isinstance(res, dict):
            if str(res.get("status", "")).lower() == "miss":
                return True
            aff = res.get("affected")
            if isinstance(aff, list) and not aff and res.get("total") == 0:
                return True
        return False

    if _is_miss(result) and args.escalate_on_miss and args.tier != "full":
        try:
            Wenpu.upgrade("full")
            result = _query()
        except Exception as e:
            print(f"[kg_query] 升阶重查失败: {type(e).__name__}: {e}", file=sys.stderr)

    if _is_miss(result):
        target = args.impact or args.blast or args.node or args.who_calls or args.who_depends or "<文件>"
        print(
            "\n[kg_query] ⚠ status=miss 只代表**当前数据层**（lite/shard）没有该节点，不等于图谱里没有。\n"
            f"  升阶复查①（推荐，auto→lite→full）: python scripts/search/knowledge_graph_query.py --impact {target}\n"
            f"  升阶复查②（本 CLI 显式 full）:   python scripts/search/kg_query.py --impact {target} --tier full\n"
            "  切勿把 miss 当成「谱不到」就直接降级 Grep（GT03/ADR-0383 C15）。",
            file=sys.stderr,
        )

    if args.json or result is None:
        print(json.dumps(result, ensure_ascii=False, default=str, indent=2))
    else:
        print(result)


if __name__ == "__main__":
    main()
