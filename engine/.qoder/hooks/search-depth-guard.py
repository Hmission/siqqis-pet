#!/usr/bin/env python
"""Qoder PostToolUse hook — 搜索与子Agent深度硬阻断 (ADR-0190 v3).

L2 防线: 三维管控模型 (广度×深度×KG合规) 防止上下文爆炸。

v3 改进 (2026-06):
  - 三维管控: 广度(每轮并行≤5) × 深度(连续搜索≤8) × 合规(KG旁路检测)
  - Task 工具放宽至 10 次，7 次软警告
  - 外部搜索取消硬上限，改为每轮广度警告(≥5)
  - 本地搜索取消滑动窗口，改为广度+链式控制
  - KG 旁路检测: 连续 4 次非 KG 搜索→策略指南针，6 次→硬阻断
  - 生产复位: Edit/Write/Bash 重置搜索链深度 + 衰减响应体积
  - 新增 per_call 单次响应体积警告(200KB)
  - TTL 自愈: 30 分钟无更新自动重置计数器

设计:
  - PostToolUse 触发: 每次工具调用完成后更新追踪状态（**事后**统计职责）
  - 状态持久化: data/session_runtime/{session_id}/search_depth_tracker.json
  - exit 0: 放行 (正常 / 软警告 / 配额已用尽的事后提示)
  - **本 hook 不做阻断**：PostToolUse 时工具已执行完，exit 2 拦不住任何东西。
    事前硬阻断（HB1-HB5）由 `.qoder/hooks/search-depth-precheck.py` 在 PreToolUse 负责。
    ADR-0383 C2：旧实现在此 exit(2) 并回传「当前工具调用已拒绝」，与事实相反
    （实测 logs/search_depth_guard.jsonl 11031 条全 allow、block=0）。

关联: AGENTS.md §5.6 · kg-wenpu-protocol.mdc §KG_BYPASS_DETECT
"""
from __future__ import annotations

import calendar
import json
import os
import sys
import time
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

BASE_DIR = Path(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
SESSION_RUNTIME_DIR = BASE_DIR / "data" / "session_runtime"
LOG_DIR = BASE_DIR / "logs"
TRACKER_LOG = LOG_DIR / "search_depth_guard.jsonl"

# ═══════════════════════════════════════════════════════════════
# 工具分层分类
# ═══════════════════════════════════════════════════════════════

# 外部搜索工具
EXTERNAL_SEARCH_PATTERNS = ("WebSearch", "WebFetch")

# 本地搜索工具
LOCAL_SEARCH_PATTERNS = (
    "Grep", "Glob",
    "search_codebase", "searchworkspace", "search_workspace",
    "search_symbol", "search_memory",
)

# Task / 子Agent 工具（Agent 是 Qoder 对 Task 的实际工具名）
TASK_TOOL_PATTERNS = ("Task", "Agent")

# KG 查询工具 — 调用后重置 KG 旁路计数器
KG_TOOL_PATTERNS = (
    "knowledge_graph", "kg_query", "kg_wenpu", "wenpu",
    "GitNexus", "gitnexus", "Mimir", "mimir",
    "mcp__gitnexus", "mcp__mimir",
)

# 生产类工具 — 调用后触发生产复位
PRODUCTIVE_TOOLS = (
    "Edit", "Write", "Bash",
)

# 非搜索类工具（重置 consecutive_search_rounds + per_round_search_count）
NON_SEARCH_TOOLS = (
    "Edit", "Write", "Bash", "Read",
    "TodoWrite", "AskUserQuestion", "Skill",
)

# ═══════════════════════════════════════════════════════════════
# 阈值配置 (v3 三维管控模型)
# ═══════════════════════════════════════════════════════════════

# ── 广度 (Breadth) ──

# 每轮并行搜索最大数（硬阻断，取代旧 sliding window）
SEARCH_BREADTH_MAX = 5

# 每轮搜索广度软警告阈值
SEARCH_BREADTH_WARN = 3

# 外部搜索每轮广度警告（≥5 时警告但不断）
EXTERNAL_SEARCH_BREADTH_WARN = 5

# 单次工具响应体积软警告 (bytes)
PER_CALL_SIZE_WARN = 200_000  # 200KB

# ── 深度 (Depth) ──

# Task/Agent 子智能体调用次数上限已取消（2026-12-24 ADR-0424 长链）：不再设 warn/limit，
# task_calls 仅保留为统计字段（供观测）。

# 连续搜索轮次最大数（取代旧 CONSECUTIVE_SEARCH_MAX=3）
SEARCH_CHAIN_MAX = 8

# 连续搜索轮次软警告阈值
SEARCH_CHAIN_WARN = 5

# ── 合规 (KG Compliance) ──

# KG 旁路软警告阈值: 连续 N 次非 KG 搜索后触发策略指南针
KG_BYPASS_WARN = 4

# KG 旁路硬阻断阈值
KG_BYPASS_HARD = 6

# ── 体积 ──

RESPONSE_SIZE_WARN = 300_000   # 软警告 (bytes)
RESPONSE_SIZE_HARD = 800_000   # 硬阻断 (bytes)

# ── 自愈 ──

TRACKER_TTL_SECONDS = 1800     # 30 分钟


# ═══════════════════════════════════════════════════════════════
# 工具函数
# ═══════════════════════════════════════════════════════════════

def _get_session_id() -> str:
    """窗口/日级身份。

    ADR-0383 C1：必须经 safe_path_segment 规范化。旧兜底 `day:YYYYMMDD` 在 Windows 上
    是**非法目录名**（mkdir ENOENT，已复现），叠加 _save_tracker 的静默吞异常
    → tracker 从未落盘（136 个执行体目录下 0 个文件）→ 计数每次从 0 起
    → HB1-HB5 五道阈值数学上不可达。
    """
    env = os.environ.get("DWS_SESSION")
    raw = env.strip() if env and env.strip() else "day-" + time.strftime("%Y%m%d", time.gmtime())
    return _safe_segment(raw)


def _safe_segment(segment: str) -> str:
    """接回既有器官 utils/storage_paths.safe_path_segment（Windows 目录名禁冒号）。

    hook 进程的 sys.path 未必含仓根，故保留同规则本地兜底，避免二次实现漂移。
    """
    try:
        if str(BASE_DIR) not in sys.path:
            sys.path.insert(0, str(BASE_DIR))
        from utils.storage_paths import safe_path_segment

        return safe_path_segment(segment)
    except Exception:
        return segment.replace(":", "_").replace("<", "_").replace(">", "_").replace("|", "_")


def _tracker_path(session_id: str) -> Path:
    return SESSION_RUNTIME_DIR / session_id / "search_depth_tracker.json"


def _fresh_tracker(session_id: str) -> dict:
    """创建全新的 tracker 数据结构 (v3)。"""
    return {
        "session_id": session_id,
        "version": 3,
        # 广度
        "per_round_search_count": 0,       # 当前轮本地搜索次数
        "per_round_external_count": 0,     # 当前轮外部搜索次数
        "task_calls": 0,                   # Task 累计调用
        # 深度
        "search_chain_depth": 0,           # 连续纯搜索轮次
        # KG 合规
        "kg_bypass_counter": 0,            # 连续非 KG 搜索次数
        # 体积
        "estimated_response_bytes": 0,
        # 元信息
        "last_updated_ts": "",
        "blocked_count": 0,
        "warned_count": 0,
        "tool_history": [],
    }


def _migrate_v2_tracker(tracker: dict) -> dict:
    """将 v2 tracker 迁移到 v3 格式。"""
    if tracker.get("version") == 3:
        return tracker

    # v2 → v3: 旧字段映射
    old_task = tracker.pop("task_calls", 0)
    old_csr = tracker.pop("consecutive_search_rounds", 0)
    old_ext = tracker.pop("external_search_calls", 0)
    old_window = tracker.pop("local_search_window", [])
    old_erb = tracker.get("estimated_response_bytes", 0)

    # 从 tool_history 估算 per_round 和 chain depth
    # (尽力而为 — v3 的新计数器从 0 开始)
    return {
        "session_id": tracker.get("session_id", "unknown"),
        "version": 3,
        "per_round_search_count": 0,
        "per_round_external_count": 0,
        "task_calls": old_task,
        "search_chain_depth": min(old_csr, SEARCH_CHAIN_MAX),
        "kg_bypass_counter": 0,
        "estimated_response_bytes": old_erb,
        "last_updated_ts": tracker.get("last_updated_ts", ""),
        "blocked_count": tracker.get("blocked_count", 0),
        "warned_count": tracker.get("warned_count", 0),
        "tool_history": tracker.get("tool_history", []),
    }


def _load_tracker(session_id: str) -> dict:
    path = _tracker_path(session_id)
    try:
        raw = path.read_text(encoding="utf-8")
        tracker = json.loads(raw)

        # TTL 自愈
        last_ts = tracker.get("last_updated_ts", "")
        if last_ts:
            try:
                last_dt = time.strptime(last_ts, "%Y-%m-%dT%H:%M:%SZ")
                last_epoch = calendar.timegm(last_dt)
                if time.time() - last_epoch > TRACKER_TTL_SECONDS:
                    fresh = _fresh_tracker(session_id)
                    fresh["tool_history"] = tracker.get("tool_history", [])
                    return fresh
            except (ValueError, OSError):
                pass

        # 版本迁移
        version = tracker.get("version", 1)
        if version < 2:
            # v1 → v2 → v3 链式迁移
            tracker = _migrate_v1_tracker(tracker)
        if tracker.get("version") == 2:
            tracker = _migrate_v2_tracker(tracker)

        return tracker
    except json.JSONDecodeError as exc:
        # GT02：坏档不得当「新会话 0」常量顶替。文件在盘却解析不了＝断供，
        # 与「文件不存在＝合法新会话」是两种病，旧写法压成同一个 _fresh_tracker 且无声，
        # 于是配额从 0 起算却看起来像「查过了没超」。必须可区分 + 留痕（GT01/GT06）。
        fresh = _fresh_tracker(session_id)
        fresh["supply_state"] = "corrupt_reset"
        fresh["supply_error"] = f"{type(exc).__name__}: {exc}"[:200]
        try:
            _log_event("tracker_corrupt_reset", {
                "session_id": session_id,
                "path": str(path),
                "error": fresh["supply_error"],
            })
        except Exception:
            pass
        try:
            sys.stderr.write(
                f"[search-depth] 断供留痕: tracker 坏档已重置计数 {path}"
                f" ({fresh['supply_error']}) → 本轮配额从 0 起算，非「查过了没超」\n"
            )
        except Exception:
            pass
        return fresh
    except OSError:
        # 文件不存在＝合法新会话，计数本就该从 0 起（这不是断供）
        return _fresh_tracker(session_id)


# 保留 v1→v2 迁移函数（v2→v3 链式依赖）
def _migrate_v1_tracker(tracker: dict) -> dict:
    """将 v1 tracker 迁移到 v2 格式。"""
    if tracker.get("version") == 2:
        return tracker

    old_search_calls = tracker.pop("search_tool_calls", 0)

    local_window = []
    for entry in tracker.get("tool_history", []):
        tname = entry.get("tool", "")
        local_window.append(_is_local_search(tname))

    ext_count = 0
    for entry in tracker.get("tool_history", []):
        if _is_external_search(entry.get("tool", "")):
            ext_count += 1

    return {
        "session_id": tracker.get("session_id", "unknown"),
        "version": 2,
        "task_calls": tracker.get("task_calls", 0),
        "external_search_calls": ext_count,
        "local_search_window": local_window,
        "consecutive_search_rounds": tracker.get("consecutive_search_rounds", 0),
        "estimated_response_bytes": tracker.get("estimated_response_bytes", 0),
        "last_updated_ts": tracker.get("last_updated_ts", ""),
        "blocked_count": tracker.get("blocked_count", 0),
        "warned_count": tracker.get("warned_count", 0),
        "tool_history": tracker.get("tool_history", []),
    }


_TRACKER_WRITE_WARNED = False


def _save_tracker(session_id: str, tracker: dict) -> bool:
    """写守卫状态。ADR-0383 C1：写失败一律出声留痕。

    旧实现 `except OSError: pass` 让「状态存不下」与「没超限」在日志上同形，
    是 tracker 永不落盘却无人察觉的直接原因（观测面伪健康家族）。
    """
    global _TRACKER_WRITE_WARNED
    path = _tracker_path(session_id)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tracker["last_updated_ts"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        path.write_text(json.dumps(tracker, ensure_ascii=False, indent=2), encoding="utf-8")
        return True
    except OSError as e:
        if not _TRACKER_WRITE_WARNED:
            _TRACKER_WRITE_WARNED = True
            try:
                sys.stderr.write(
                    f"[search-depth-guard] WARNING: tracker 写入失败 sid={session_id} "
                    f"path={path} err={e} — 计数无法累积，阈值判定将失效\n"
                )
            except Exception:
                pass
            _log_event("tracker_write_failed", {
                "session_id": session_id,
                "path": str(path),
                "error": str(e),
            })
        return False


def _log_event(kind: str, payload: dict) -> None:
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "kind": kind,
            "pid": os.getpid(),
            **(payload or {}),
        }
        with open(TRACKER_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
    except OSError:
        pass


def _extract_tool_name(payload: dict) -> str | None:
    for k in ("tool_name", "toolName", "name"):
        v = payload.get(k)
        if isinstance(v, str) and v:
            return v
    return None


def _extract_tool_response(payload: dict) -> str:
    for k in ("tool_response", "toolResponse", "response", "output", "result"):
        v = payload.get(k)
        if isinstance(v, str):
            return v
        if isinstance(v, dict):
            return json.dumps(v, ensure_ascii=False)
    return ""


def _estimate_response_size(response: str) -> int:
    return len(response.encode("utf-8", errors="replace"))


# ═══════════════════════════════════════════════════════════════
# 工具分类检测
# ═══════════════════════════════════════════════════════════════

def _is_task_tool(tool_name: str) -> bool:
    tlower = tool_name.lower()
    return any(p.lower() in tlower for p in TASK_TOOL_PATTERNS)


def _is_external_search(tool_name: str) -> bool:
    tlower = tool_name.lower()
    return any(p.lower() in tlower for p in EXTERNAL_SEARCH_PATTERNS)


def _is_local_search(tool_name: str) -> bool:
    tlower = tool_name.lower()
    return any(p.lower() in tlower for p in LOCAL_SEARCH_PATTERNS)


def _is_any_search(tool_name: str) -> bool:
    """是否为任何类型的搜索工具（external + local）。"""
    return _is_external_search(tool_name) or _is_local_search(tool_name)


def _is_kg_tool(tool_name: str) -> bool:
    """是否为 KG 查询工具（重置 KG 旁路计数器）。"""
    tlower = tool_name.lower()
    return any(p.lower() in tlower for p in KG_TOOL_PATTERNS)


def _is_productive_tool(tool_name: str) -> bool:
    """是否为生产类工具（Edit/Write/Bash — 触发生产复位）。"""
    tlower = tool_name.lower()
    return any(p.lower() in tlower for p in PRODUCTIVE_TOOLS)


def _is_non_search_tool(tool_name: str) -> bool:
    tlower = tool_name.lower()
    return any(p.lower() in tlower for p in NON_SEARCH_TOOLS)


# ═══════════════════════════════════════════════════════════════
# 核心逻辑
# ═══════════════════════════════════════════════════════════════

def _record_tool(tracker: dict, tool_name: str, response_size: int) -> None:
    """记录工具调用历史 (保留最近 50 条)。"""
    tracker["tool_history"].append({
        "tool": tool_name,
        "size": response_size,
        "ts": time.strftime("%H:%M:%S", time.localtime()),
    })
    if len(tracker["tool_history"]) > 50:
        tracker["tool_history"] = tracker["tool_history"][-50:]


def _check_limits(tracker: dict, tool_name: str, response_size: int) -> tuple[bool, str, bool]:
    """检查所有阈值 (v3 三维管控模型)。

    Returns:
        (should_block, reason, is_hard_block)
        - should_block=False → exit 0 放行
        - should_block=True, is_hard_block=True → exit 2 硬阻断
        - should_block=True, is_hard_block=False → exit 0 软警告（不丢结果）
    """

    prs = tracker["per_round_search_count"]
    pre = tracker["per_round_external_count"]
    scd = tracker["search_chain_depth"]
    kgb = tracker["kg_bypass_counter"]
    erb = tracker["estimated_response_bytes"]

    # ═══ 硬阻断检查 ═══

    # HB1（已移除）：子智能体调用次数不再限流（TASK_CALL_LIMIT 取消）

    # HB2: KG 旁路硬阻断 — 连续 N 次非 KG 搜索后强制问谱
    if _is_any_search(tool_name) and not _is_kg_tool(tool_name) and kgb >= KG_BYPASS_HARD:
        return True, (
            f"KG_BYPASS_HARD: 已连续{kgb}次搜索未走知识图谱(硬上限{KG_BYPASS_HARD})，"
            f"必须先查询KG: Wenpu.find()/blast()/impact() 或 GitNexus/Mimir"
        ), True

    # HB3: 累计响应体积硬阻断
    if erb > RESPONSE_SIZE_HARD:
        return True, (
            f"CONTEXT_SIZE_HARD: 工具响应累计约{erb//1000}KB(上限{RESPONSE_SIZE_HARD//1000}KB)，"
            f"继续搜索将导致LLM卡死。请立即建议 /compact 并停止搜索。"
        ), True

    # HB4: 每轮搜索广度硬阻断 (> 确保前 N 次放行, 同 Task 语义)
    if _is_local_search(tool_name) and prs > SEARCH_BREADTH_MAX:
        return True, (
            f"SEARCH_BREADTH_HARD: 本轮已发起{prs}次本地搜索(上限{SEARCH_BREADTH_MAX})，"
            f"请基于已有信息推进任务，或使用KG精准查询: kg_query.py --impact <文件>"
        ), True

    # HB5: 搜索链深度硬阻断 (>= 确保第 N 次即阻断, 不等到下一轮)
    if _is_any_search(tool_name) and scd >= SEARCH_CHAIN_MAX:
        return True, (
            f"SEARCH_CHAIN_HARD: 已连续{scd}轮纯搜索(硬上限{SEARCH_CHAIN_MAX})，"
            f"必须用 Edit/Write/Bash 推进生产或通过 KG 推理得出结论"
        ), True

    # ═══ 软警告（不阻断, stderr 信息）═══

    # SW1（已移除）：子智能体调用次数不再软警告

    # SW2: KG 旁路软警告 — 连续 N 次搜索未走 KG
    if _is_any_search(tool_name) and not _is_kg_tool(tool_name) and kgb >= KG_BYPASS_WARN:
        msg = (
            f"KG_BYPASS_WARN: 已连续{kgb}次搜索未走知识图谱(软上限{KG_BYPASS_WARN})，"
            f"考虑优先问谱: Wenpu.find()/who_calls()/impact() 或 kg_query.py --hotspots"
        )
        return False, msg, False

    # SW3: 搜索链深度警告 (仅在硬阻断以下发声)
    if _is_any_search(tool_name) and SEARCH_CHAIN_WARN <= scd < SEARCH_CHAIN_MAX:
        msg = (
            f"SEARCH_CHAIN_WARN: 已连续{scd}轮纯搜索(软上限{SEARCH_CHAIN_WARN})，"
            f"下一轮请用 KG 推理或推进生产: Wenpu.ask() 或 Edit/Write/Bash"
        )
        return False, msg, False

    # SW4: 每轮搜索广度警告
    if _is_local_search(tool_name) and prs >= SEARCH_BREADTH_WARN:
        msg = (
            f"SEARCH_BREADTH_WARN: 本轮已发起{prs}次本地搜索(软上限{SEARCH_BREADTH_WARN})，"
            f"考虑用 KG 代替继续搜索: kg_query.py --hotspots 或 Wenpu.blast()"
        )
        return False, msg, False

    # SW5: 外部搜索每轮广度警告
    if _is_external_search(tool_name) and pre >= EXTERNAL_SEARCH_BREADTH_WARN:
        msg = (
            f"EXTERNAL_SEARCH_WARN: 本轮已发起{pre}次外部搜索(软上限{EXTERNAL_SEARCH_BREADTH_WARN})，"
            f"KG检索可替代WebSearch: Wenpu.where_is() 或 Mimir MCP"
        )
        return False, msg, False

    # SW6: 单次响应体积警告
    if response_size > PER_CALL_SIZE_WARN:
        msg = (
            f"PER_CALL_SIZE_WARN: 本次工具响应约{response_size//1000}KB(软上限{PER_CALL_SIZE_WARN//1000}KB)，"
            f"建议用 KG 精准查询代替大面积结果: kg_query.py --impact"
        )
        return False, msg, False

    # SW7: 响应体积软警告
    if erb > RESPONSE_SIZE_WARN:
        msg = (
            f"CONTEXT_SIZE_WARN: 累计响应约{erb//1000}KB(软上限{RESPONSE_SIZE_WARN//1000}KB)，"
            f"建议 /compact；后续用 KG 精准查询代替大面积搜索"
        )
        return False, msg, False

    return False, "", False


# ═══════════════════════════════════════════════════════════════
# 指南针输出
# ═══════════════════════════════════════════════════════════════

def _emit_compass(reason: str, tracker: dict, severity: str = "hard") -> None:
    """输出指南针格式化警告（含 KG 替代路径引导）。"""
    try:
        sys.path.insert(0, str(BASE_DIR))
        from scripts.hooks.compass import format_compass_point, write_compass_to_stderr

        compass_type = "strategy"
        note_id = "SG-003"

        if "KG_BYPASS" in reason:
            note = format_compass_point(
                note_id,
                f"KG旁路检测：连续{tracker['kg_bypass_counter']}次搜索未走KG（硬上限{KG_BYPASS_HARD}）",
                "先查知识图谱；若 kg_query.py 返回 miss，请改走会 auto→lite→full 升阶的 knowledge_graph_query.py --impact，勿把 miss 当谱不到",
                [
                    "AGENTS.md §4.3 问谱优先协议 — 铁律：先问谱，谱不到再降级",
                    "ide/rules/kg-wenpu-protocol.mdc",
                    "分层口径(ADR-0383 C9)：kg_query.py=Wenpu 门面 lite-first 不自动升阶；knowledge_graph_query.py=auto→lite→full 升阶；full 仅显式 tier=full/Wenpu.upgrade() 加载",
                ],
                compass_type=compass_type,
            )
        elif "SEARCH_BREADTH" in reason:
            note = format_compass_point(
                note_id,
                f"本轮已发起{tracker['per_round_search_count']}次本地搜索（上限{SEARCH_BREADTH_MAX}）",
                "用知识图谱代替硬搜: Wenpu.find()/who_calls()/impact() 或 kg_query.py --hotspots",
                [
                    "AGENTS.md §4.3 问谱优先协议 — 宁写查询工具，不写 Grep",
                    "ide/rules/kg-wenpu-protocol.mdc",
                ],
                compass_type=compass_type,
            )
        elif "SEARCH_CHAIN" in reason:
            note = format_compass_point(
                note_id,
                f"已连续{tracker['search_chain_depth']}轮纯搜索（上限{SEARCH_CHAIN_MAX}）",
                "必须推进生产或退出一轮: 用 Edit/Write/Bash 或通过 KG 推理得出结论",
                [
                    "AGENTS.md §5.6 搜索预算控制 — 禁连续两轮纯搜索",
                    "ide/rules/kg-wenpu-protocol.mdc",
                ],
                compass_type=compass_type,
            )
        elif "EXTERNAL_SEARCH" in reason:
            note = format_compass_point(
                note_id,
                f"本轮已发起{tracker['per_round_external_count']}次外部搜索（软上限{EXTERNAL_SEARCH_BREADTH_WARN}）",
                "KG检索代替WebSearch: kg_query.py --blast <目标> 或 Mimir MCP",
                [
                    "AGENTS.md §4.3 降级链: ① KG(skeleton→lite→full) ② Grep ③ Glob→Read",
                    "ide/rules/kg-wenpu-protocol.mdc",
                ],
                compass_type=compass_type,
            )
        elif "CONTEXT_SIZE_HARD" in reason or "CONTEXT_SIZE_WARN" in reason:
            note = format_compass_point(
                note_id,
                f"工具响应累计约{tracker['estimated_response_bytes']//1000}KB（上限{RESPONSE_SIZE_HARD//1000}KB）",
                "建议 /compact；后续用 KG 精准查询代替大面积搜索: kg_query.py --impact <文件>",
                [
                    "AGENTS.md §5.6 搜索预算控制",
                    "kg_query.py --impact 精准影响分析，避免上下文爆炸",
                ],
                compass_type=compass_type,
            )
        elif "PER_CALL_SIZE" in reason:
            note = format_compass_point(
                note_id,
                f"本次响应过大（软上限{PER_CALL_SIZE_WARN//1000}KB）",
                "用 KG 精准查询代替大面积结果: kg_query.py --impact 或 Wenpu.find()",
                ["AGENTS.md §4.3", "ide/rules/kg-wenpu-protocol.mdc"],
                compass_type=compass_type,
            )
        else:
            note = format_compass_point(
                note_id,
                reason[:45],
                "KG降级链: Wenpu.ask() → kg_query.py → Grep → Glob → Read，不要硬搜",
                ["AGENTS.md §4.3", "ide/rules/kg-wenpu-protocol.mdc"],
                compass_type=compass_type,
            )

        if severity == "post":
            note += (
                "⚠ 配额已用尽 — 本次调用**已完成**（PostToolUse 事后统计）；"
                "下一次同类调用将由 search-depth-precheck 在事前拦截\n"
            )
        write_compass_to_stderr(note)
    except Exception:
        sys.stderr.write(f"[search-depth-guard] {reason}\n")


# ═══════════════════════════════════════════════════════════════
# 主入口
# ═══════════════════════════════════════════════════════════════

def main() -> None:
    # ── 1. 读取 stdin hook 事件 ──
    raw = ""
    payload: dict = {}
    try:
        raw = sys.stdin.read()
        if raw.strip():
            payload = json.loads(raw)
    except (json.JSONDecodeError, Exception):
        pass

    tool_name = _extract_tool_name(payload) or "unknown"
    tool_response = _extract_tool_response(payload)
    response_size = _estimate_response_size(tool_response)

    # ── 2. 加载 tracker（含 TTL 自愈 + 版本迁移）──
    session_id = _get_session_id()
    tracker = _load_tracker(session_id)

    # ── 3. 更新计数器 (v3 三维模型) ──

    # Task
    if _is_task_tool(tool_name):
        tracker["task_calls"] += 1

    # 广度: 每轮搜索计数
    if _is_local_search(tool_name):
        tracker["per_round_search_count"] += 1

    if _is_external_search(tool_name):
        tracker["per_round_external_count"] += 1

    # 深度: 连续搜索链
    if _is_any_search(tool_name):
        tracker["search_chain_depth"] += 1
    elif _is_non_search_tool(tool_name):
        tracker["search_chain_depth"] = 0

    # KG 合规: KG旁路检测
    if _is_any_search(tool_name) and not _is_kg_tool(tool_name):
        tracker["kg_bypass_counter"] += 1
    elif _is_kg_tool(tool_name):
        tracker["kg_bypass_counter"] = 0  # KG 查询重置旁路计数器
    elif _is_non_search_tool(tool_name):
        tracker["kg_bypass_counter"] = 0  # 非搜索工具也重置

    # 生产复位: Edit/Write/Bash 重置搜索链深度 + kg旁路 + 衰减体积
    if _is_productive_tool(tool_name):
        tracker["search_chain_depth"] = 0
        tracker["per_round_search_count"] = 0
        tracker["per_round_external_count"] = 0
        tracker["estimated_response_bytes"] = int(tracker["estimated_response_bytes"] * 0.5)

    # 响应体积累加
    if _is_any_search(tool_name) or _is_task_tool(tool_name):
        tracker["estimated_response_bytes"] += response_size
    elif _is_non_search_tool(tool_name) and not _is_productive_tool(tool_name):
        # 非生产非搜索工具（Read/TodoWrite/AskUserQuestion/Skill）轻微衰减
        tracker["estimated_response_bytes"] = int(tracker["estimated_response_bytes"] * 0.7)

    _record_tool(tracker, tool_name, response_size)

    # ── 4. 检查阈值 ──
    should_block, reason, is_hard = _check_limits(tracker, tool_name, response_size)

    if is_hard and reason:
        # ADR-0383 C2：本 hook 在 PostToolUse —— 工具已执行完，此处**不做**阻断。
        # 事前阻断由 .qoder/hooks/search-depth-precheck.py 在 PreToolUse 负责。
        # 只记「事后越限」事实并提示，绝不回传「已拒绝」这类与事实相反的断言。
        tracker["over_limit_count"] = int(tracker.get("over_limit_count", 0)) + 1
        _save_tracker(session_id, tracker)
        _log_event("over_limit_post", {
            "session_id": session_id,
            "tool_name": tool_name,
            "reason": reason,
            "over_limit_count": tracker["over_limit_count"],
            "task_calls": tracker["task_calls"],
            "per_round_search_count": tracker["per_round_search_count"],
            "per_round_external_count": tracker["per_round_external_count"],
            "search_chain_depth": tracker["search_chain_depth"],
            "kg_bypass_counter": tracker["kg_bypass_counter"],
            "estimated_response_bytes": tracker["estimated_response_bytes"],
        })
        _emit_compass(reason, tracker, severity="post")
        # 不 exit(2)：继续走正常收尾，保留 allow 记录以免日志出现「没记」与「健康」同形
        should_block = False
        reason = ""

    if reason:
        # 软警告: 指南针格式输出到 stderr，含 KG 替代路径引导
        _emit_compass(reason, tracker, severity="soft")
        tracker["warned_count"] += 1

    # ── 5. 正常通过 ──
    _save_tracker(session_id, tracker)
    _log_event("allow", {
        "session_id": session_id,
        "tool_name": tool_name,
        "response_size": response_size,
        "task_calls": tracker["task_calls"],
        "per_round_search_count": tracker["per_round_search_count"],
        "per_round_external_count": tracker["per_round_external_count"],
        "search_chain_depth": tracker["search_chain_depth"],
        "kg_bypass_counter": tracker["kg_bypass_counter"],
        "estimated_response_bytes": tracker["estimated_response_bytes"],
    })
    sys.exit(0)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:
        # fail-open: 永远不因自身异常阻断 LLM
        sys.stderr.write(f"[search-depth-guard] internal error (fail-open): {exc}\n")
        sys.exit(0)
