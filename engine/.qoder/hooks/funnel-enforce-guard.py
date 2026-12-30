#!/usr/bin/env python
"""Qoder PreToolUse hook — 漏斗层级程序化强制 (Wave D D1-R1).

拦截 Skill/Task(Agent)/SearchCodebase(SearchWorkspace) 调用，确保 Agent 遵守 funnel_level 预算。
遵循 persona.mdc §STEP0.f 漏斗层级协议。

策略（阈值与关键词的真源＝config/funnel_policy.json，本件不写死数字）:
  1. 非 Skill/Task/SearchCodebase → 放行 (exit 0)
  2. 无 funnel_level 状态 → 放行（漏斗未初始化）
  3. 策略真源不可用 → 放行并出声告警（绝不因自身故障锁死宿主；但 stderr 留痕，不静默）
  4. L3(C精简): 拦截所有 Skill；SearchCodebase 上限取 policy.levels.3.search_limit
  5. L2(B中等): Skill 上限取 policy.levels.2.skill_limit；SearchCodebase 上限取 policy.levels.2.search_limit
  6. L1(A全量): 全部放行
  7. 逃生口: SIQQIS_SKIP_FUNNEL_ENFORCE=1

为什么不再写死数字：2026-11-23 实撞——docstring 声明的小次数与代码实际阈值不一致，文案与实现漂移且无可追溯定值依据。
写死数值必然漂移；阈值统一移入 config/funnel_policy.json，改值只改配置并留 _basis 修订记录。
定级侧同波改为「取宽不取严」（见 agent_router_state.compute_funnel_level）。

Session state 文件: data/session_runtime/{sid}/funnel_level.json
置标: agent_router gate 阶段自动写入
"""

import json
import os
import sys
import time
from datetime import datetime, timezone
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
TRACKER_TTL = 7200  # 2 hours
POLICY_PATH = BASE_DIR / "config" / "funnel_policy.json"
POLICY_SCHEMA = "siqqis.funnel_policy.v1"
LOG_PATH = BASE_DIR / "logs" / "funnel_enforce.jsonl"


def _log_decision(sid: str, level: int, tool: str, skill_count: int, search_count: int,
                  decision: str, extra: dict | None = None) -> None:
    """事件驱动观测流（EVENT_DRIVEN，已在 utils/writer_liveness.py 登记）。

    为什么需要：给 funnel 自己口径（search_codebase）攒分布，供
    scripts/governance/funnel_calibration.py 按分位数校准阈值。
    禁拿 search-depth-guard 的口径互推——两者工具集不同（量具量错对象）。

    为什么带 sid：校准要的是「一次会话最多搜多深」，不是「每次调用时的快照」——
    后者被早期低计数稀释，取出的分位会系统性偏低。
    写失败绝不阻断判定（守卫本职是判预算，不是保日志）；但按 GT01 出声，不静默。
    """
    row = {
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sid": sid, "level": level, "tool": tool,
        "skill_count": skill_count, "search_count": search_count,
        "decision": decision,
    }
    if extra:
        row.update(extra)
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception as exc:
        try:
            sys.stderr.write(f"[funnel-enforce-guard] observation write failed (not blocking): {type(exc).__name__}\n")
        except Exception:
            pass


def _load_policy() -> tuple[dict, str]:
    """读阈值真源。返回 (policy, error)；error 非空时调用方放行并出声告警，不静默。"""
    try:
        data = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        return {}, f"策略真源不可用: {type(e).__name__}"
    if not isinstance(data, dict) or str(data.get("schema") or "") != POLICY_SCHEMA:
        return {}, "策略真源 schema 不符"
    if not isinstance(data.get("levels"), dict):
        return {}, "策略真源缺 levels"
    return data, ""


def _limit(policy: dict, level: int, key: str) -> int | None:
    """取某档的限制值。null 表示不限；缺键视为配置缺项（返回 None 由调用方按不限处理并告警）。"""
    lv = (policy.get("levels") or {}).get(str(level))
    if not isinstance(lv, dict):
        return None
    v = lv.get(key)
    return v if isinstance(v, int) else None

# 漏斗管控的工具
_FUNNEL_TOOLS = frozenset({
    "skill", "task", "agent",
    "search_codebase", "searchcodebase", "searchworkspace", "search_workspace",
})


def _session_id() -> str:
    return os.environ.get("DWS_SESSION", "unknown")


def _funnel_path(sid: str) -> Path:
    return BASE_DIR / "data" / "session_runtime" / sid / "funnel_level.json"


def _load_funnel(path: Path) -> dict:
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if time.time() - data.get("updated_at", 0) < TRACKER_TTL:
                return data
    except Exception:
        pass
    return {"level": 0, "updated_at": time.time()}


def _extract_tool_name(payload: dict) -> str:
    for k in ("tool_name", "toolName", "name"):
        v = payload.get(k)
        if isinstance(v, str) and v:
            return v.lower()
    for field in ("tool", "tool_call"):
        nested = payload.get(field) if isinstance(payload.get(field), dict) else None
        if nested:
            for k in ("name", "tool_name", "function"):
                v = nested.get(k)
                if isinstance(v, str) and v:
                    return v.lower()
    return ""


def _read_counter(sid: str, activation_id: str = "") -> tuple[int, int]:
    """读取漏斗计数器: (skill_count, search_count)。

    作用域＝一次任务激活周期：activation_id 不匹配或 updated_at 超 TRACKER_TTL
    即视为新周期清零，避免旧任务用掉的 Skill 额度永久锁死后续任务。
    """
    cp = BASE_DIR / "data" / "session_runtime" / sid / "funnel_counter.json"
    try:
        if cp.exists():
            data = json.loads(cp.read_text(encoding="utf-8"))
            if time.time() - float(data.get("updated_at", 0)) >= TRACKER_TTL:
                return 0, 0
            if activation_id and str(data.get("activation_id") or "") != activation_id:
                return 0, 0
            return int(data.get("skill_count", 0)), int(data.get("search_count", 0))
    except Exception:
        pass
    return 0, 0


def _write_counter(sid: str, skill_count: int, search_count: int,
                   activation_id: str = "") -> None:
    cp = BASE_DIR / "data" / "session_runtime" / sid / "funnel_counter.json"
    cp.parent.mkdir(parents=True, exist_ok=True)
    cp.write_text(json.dumps({
        "skill_count": skill_count,
        "search_count": search_count,
        "activation_id": activation_id,
        "updated_at": time.time(),
    }, ensure_ascii=False), encoding="utf-8")


def main() -> None:
    if os.environ.get("SIQQIS_SKIP_FUNNEL_ENFORCE") == "1":
        sys.exit(0)

    # ── 1. 读取 stdin hook 事件 ──
    raw = ""
    payload: dict = {}
    try:
        raw = sys.stdin.read()
        if raw.strip():
            payload = json.loads(raw)
    except (json.JSONDecodeError, Exception):
        pass

    tool_name = _extract_tool_name(payload)

    # ── 2. 非漏斗管控工具直接放行 ──
    if tool_name not in _FUNNEL_TOOLS:
        sys.exit(0)

    # ── 3. 加载漏斗层级 ──
    sid = _session_id()
    fp = _funnel_path(sid)
    funnel = _load_funnel(fp)
    level = funnel.get("level", 0)

    # ── 4. 未初始化 → 放行 ──
    if level == 0:
        sys.exit(0)

    # ── 5. L1 全量 → 放行 ──
    if level == 1:
        sys.exit(0)

    activation_id = str(funnel.get("activation_id") or "")
    skill_count, search_count = _read_counter(sid, activation_id)

    policy, perr = _load_policy()
    if perr:
        # 策略真源不可用：放行并出声（绝不因自身故障锁死宿主），但绝不静默。
        try:
            sys.stderr.write(
                f"[funnel-enforce-guard] INPUT_BAD: {perr} → 本次放行（阈值不可用，无法判定预算）\n"
            )
        except Exception:
            pass
        sys.exit(0)

    l3_search = _limit(policy, 3, "search_limit")
    l3_skill = _limit(policy, 3, "skill_limit")
    l2_search = _limit(policy, 2, "search_limit")
    l2_skill = _limit(policy, 2, "skill_limit")

    # 观测：只记录受管工具被调用时的**决策前**状态，供 funnel_calibration 按本口径攒分布。
    # 拒绝与否可由 observed + limit 推出，故单点记录即足够；不给每条判定都写一行。
    if tool_name in ("search_codebase", "searchcodebase", "searchworkspace", "search_workspace", "skill"):
        _log_decision(sid, level, tool_name, skill_count, search_count, "observed",
                      {"l2_search": l2_search, "l3_search": l3_search,
                       "l2_skill": l2_skill, "l3_skill": l3_skill})

    recovery_hint = (
        "  计数按任务激活周期自动清零（重新 route 即新周期；上限超 2h 亦清零）。\n"
        "  确需在本任务内继续：先 return 本任务再重新 route；\n"
        "  一次性逃生口: SIQQIS_SKIP_FUNNEL_ENFORCE=1\n"
    )

    # ── 6. L3(C精简): 最严格限制 ──
    if level == 3:
        if tool_name == "skill":
            if l3_skill is not None and skill_count >= l3_skill:
                msg = (
                    "\n❌ 漏斗层级违规！L3(C精简) 最多 "
                    f"{l3_skill} 个 Skill（本任务已用 {skill_count}）\n"
                    "  当前任务为简单查询/查看，仅需 alwaysApply 规则；请把任务描述写清或改 route。\n"
                    + recovery_hint
                )
                sys.stderr.write(msg)
                sys.exit(2)
            _write_counter(sid, skill_count + 1, search_count, activation_id)
            sys.exit(0)
        if tool_name in ("search_codebase", "searchcodebase", "searchworkspace", "search_workspace"):
            if l3_search is not None and search_count >= l3_search:
                msg = (
                    "\n❌ 漏斗层级违规！L3 搜索预算已耗尽 "
                    f"(已用 {search_count}/上限 {l3_search})\n"
                    + recovery_hint
                )
                sys.stderr.write(msg)
                sys.exit(2)
            _write_counter(sid, skill_count, search_count + 1, activation_id)
            sys.exit(0)

    # ── 7. L2(B中等): 有限制 ──
    if level == 2:
        if tool_name == "skill":
            if l2_skill is not None and skill_count >= l2_skill:
                msg = (
                    "\n❌ 漏斗层级违规！L2(B中等) 最多 "
                    f"{l2_skill} 个 Skill（本任务已用 {skill_count}/{l2_skill}）\n"
                    + recovery_hint
                )
                sys.stderr.write(msg)
                sys.exit(2)
            _write_counter(sid, skill_count + 1, search_count, activation_id)
            sys.exit(0)
        if tool_name in ("search_codebase", "searchcodebase", "searchworkspace", "search_workspace"):
            if l2_search is not None and search_count >= l2_search:
                msg = (
                    "\n❌ 漏斗层级违规！L2 搜索预算已耗尽 "
                    f"(已用 {search_count}/上限 {l2_search})\n"
                    + recovery_hint
                )
                sys.stderr.write(msg)
                sys.exit(2)
            _write_counter(sid, skill_count, search_count + 1, activation_id)
            sys.exit(0)

    # ── 放行 ──
    sys.exit(0)


if __name__ == "__main__":
    main()
