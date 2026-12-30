#!/usr/bin/env python
"""
#GT search-depth-precheck | 搜索/子代理配额事前硬阻断 | ADR-0383 C2 · ADR-0384 E8
  SSOT: docs/platform/GOVERNANCE_IRON_RULES_GT_SSOT.md · config/personhood_hook_audit.json v1.2
  铁律: GT05 拒绝型守卫必带正负对照 | GT06 状态必顶落盘可核 | GT01 写失败不得静默
        GT03 阻断文案必给可达出路（KG miss 时指明升阶命令，避免死循环）
  入口: PreToolUse(Task/Agent/Grep/Glob/SearchCodebase/SearchWorkspace/WebSearch) → 出口: exit 2 + BLOCK_CODE + 指南针
  测试: tests/hooks/test_guard_wiring_contract.py::TestC2TimingContract

Qoder PreToolUse hook — 搜索/子代理配额**事前**硬阻断 (ADR-0383 C2).

为什么需要本文件：
  `search-depth-guard.py` 注册在 PostToolUse —— 工具已执行完才运行，其 HB1-HB5
  五道"硬阻断"数学上拦不住任何东西（实测 logs/search_depth_guard.jsonl 11031 条
  全为 allow、block=0），且旧文案还回传「当前工具调用已拒绝」这类与事实相反的断言。
  本 hook 把可阻断判定搬到 PreToolUse，让配额真正生效。

职责切分（单一真源，不重复实现）：
  - 本文件：**事前**判定 + exit 2 阻断（只读 tracker，不更新计数）
  - search-depth-guard.py：**事后**计数、响应体积统计、软警告、越限留痕
  - 阈值与 tracker 结构一律从 search-depth-guard.py 动态加载，避免两处漂移

设计：
  - 只处理搜索/子代理类工具（settings.json 已按 matcher 限定），其余直接放行
  - 事前语义：本次调用尚未计数，故用 `>=` 阈值判定（放行本次即越限 → 拦）
  - fail-open：任何异常 exit 0，绝不因自身故障锁死宿主
  - TTL 自愈与 sid 规范化复用 guard 实现（含 ADR-0383 C1 的 safe_path_segment 修复）

关联: AGENTS.md §5.6 · ADR-0383 · .qoder/hooks/search-depth-guard.py
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_guard_sys
    for _siqqis_guard_s in (_siqqis_guard_sys.stdout, _siqqis_guard_sys.stderr):
        if hasattr(_siqqis_guard_s, "reconfigure"):
            _siqqis_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE_DIR = Path(__file__).resolve().parent.parent.parent
_GUARD_PATH = Path(__file__).resolve().parent / "search-depth-guard.py"


def _load_guard():
    """动态加载同目录 guard 模块（文件名带连字符，无法常规 import）。

    复用其阈值常量、tracker 读写与日志，保证"一处定义、两处消费"。
    """
    spec = importlib.util.spec_from_file_location("_search_depth_guard_impl", str(_GUARD_PATH))
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load guard impl: {_GUARD_PATH}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _extract_tool_name(payload: dict) -> str:
    for k in ("tool_name", "toolName", "name"):
        v = payload.get(k)
        if isinstance(v, str) and v:
            return v
    for field in ("tool", "tool_call"):
        nested = payload.get(field) if isinstance(payload.get(field), dict) else None
        if nested:
            for k in ("name", "tool_name", "function"):
                v = nested.get(k)
                if isinstance(v, str) and v:
                    return v
    return ""


def _deny(G, reason: str, tracker: dict, tool_name: str, sid: str) -> None:
    """事前阻断：exit 2 + 机器可读码 + 指南针（此时「已拒绝」是事实）。

    BLOCK_CODE 行是契约面：指南针文案是给人读的中文，不得作为程序判据
    （台账铁律：静态断言不查中文叙述）。reason 形如 "KG_BYPASS_HARD: ..."。
    """
    code = str(reason).split(":", 1)[0].strip() or "UNKNOWN"
    try:
        G._emit_compass(reason, tracker, severity="hard")
    except Exception:
        try:
            sys.stderr.write(f"[search-depth-precheck] {reason}\n")
        except Exception:
            pass
    try:
        sys.stderr.write(
            f"[search-depth-precheck] BLOCK_CODE={code} tool={tool_name}\n"
            "⚠ 事前硬阻断 — 本次工具调用**已被拒绝**（PreToolUse）\n"
        )
    except Exception:
        pass
    try:
        G._log_event("pre_block", {
            "session_id": sid,
            "tool_name": tool_name,
            "block_code": code,
            "reason": reason,
            "task_calls": tracker.get("task_calls", 0),
            "per_round_search_count": tracker.get("per_round_search_count", 0),
            "per_round_external_count": tracker.get("per_round_external_count", 0),
            "search_chain_depth": tracker.get("search_chain_depth", 0),
            "kg_bypass_counter": tracker.get("kg_bypass_counter", 0),
            "estimated_response_bytes": tracker.get("estimated_response_bytes", 0),
        })
    except Exception:
        pass
    sys.exit(2)


def main() -> None:
    try:
        G = _load_guard()
    except Exception:
        sys.exit(0)  # fail-open：加载不到阈值真源时不得拦人

    raw = ""
    payload: dict = {}
    try:
        raw = sys.stdin.read()
        if raw.strip():
            payload = json.loads(raw)
    except Exception:
        payload = {}

    tool_name = _extract_tool_name(payload) or "unknown"

    # 只判定搜索/子代理族；其余工具（Read/Edit/Write/Bash…）由 guard 事后统计
    is_task = G._is_task_tool(tool_name)
    is_search = G._is_any_search(tool_name)
    if not (is_task or is_search):
        sys.exit(0)

    sid = G._get_session_id()
    tracker = G._load_tracker(sid)  # 含 TTL 自愈 + 版本迁移

    prs = int(tracker.get("per_round_search_count", 0) or 0)
    kgb = int(tracker.get("kg_bypass_counter", 0) or 0)
    scd = int(tracker.get("search_chain_depth", 0) or 0)
    erb = int(tracker.get("estimated_response_bytes", 0) or 0)

    # HB1（已移除，2026-12-24）：子智能体(Task/Agent)调用次数不再限流

    # HB3（事前）：累计响应体积已超硬上限 → 任何搜索/子代理都拦
    if erb > G.RESPONSE_SIZE_HARD:
        _deny(G, (
            f"CONTEXT_SIZE_HARD: 工具响应累计约 {erb // 1000}KB（上限 {G.RESPONSE_SIZE_HARD // 1000}KB），"
            "继续搜索将导致上下文失控。请先 /compact 或改用 KG 精准查询。"
        ), tracker, tool_name, sid)

    # HB2（事前）：本次是非 KG 搜索且旁路计数已达硬上限 → 强制先问谱
    if is_search and not G._is_kg_tool(tool_name) and kgb >= G.KG_BYPASS_HARD:
        _deny(G, (
            f"KG_BYPASS_HARD: 已连续 {kgb} 次搜索未走知识图谱（硬上限 {G.KG_BYPASS_HARD}），必须先查 KG。"
            " 【分层口径·必读】kg_query.py（问谱门面）是 lite-first 设计，默认只查精简层且**不会自动升阶**，"
            "对多数文件会返回 status=miss；这不是图谱里没有。miss 时请走会 auto→lite→full 升阶的"
            " `python scripts/search/knowledge_graph_query.py --impact <文件>`，或显式升阶（Wenpu.upgrade() / tier=full / 模块 slice）。"
            " 切勿把 miss 当成谱不到就直接降级 Grep（ADR-0383 C9 实测：全量图 40782 节点/268327 边已落盘，"
            "三个 .qoder/hooks 守卫节点均可由升阶查询命中）。"
        ), tracker, tool_name, sid)

    # HB4（事前）：本轮本地搜索广度已达上限
    if G._is_local_search(tool_name) and prs >= G.SEARCH_BREADTH_MAX:
        _deny(G, (
            f"SEARCH_BREADTH_HARD: 本轮已发起 {prs} 次本地搜索（上限 {G.SEARCH_BREADTH_MAX}），"
            "请基于已有信息推进生产，或用 KG 精准查询：kg_query.py --impact <文件>。"
        ), tracker, tool_name, sid)

    # HB5（事前）：连续纯搜索轮次已达上限 → 必须推进生产
    if is_search and scd >= G.SEARCH_CHAIN_MAX:
        _deny(G, (
            f"SEARCH_CHAIN_HARD: 已连续 {scd} 轮纯搜索（硬上限 {G.SEARCH_CHAIN_MAX}），"
            "必须用 Edit/Write/Bash 推进生产，或通过 KG 推理得出结论。"
        ), tracker, tool_name, sid)

    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:
        try:
            sys.stderr.write(f"[search-depth-precheck] internal error (fail-open): {exc}\n")
        except Exception:
            pass
        sys.exit(0)  # fail-open
