#!/usr/bin/env python
#GT autonomy-guard | PreToolUse 问人通道语义闸: 技术外推/进度交回计次, 达阈值才拦 | ADR-0420 / ADR-0384 E7
#   SSOT: config/autonomy_policy.json / docs/platform/AGENT_AUTONOMY_CONSTRAINT_HARDENING_PLAN_20261210.md
#   铁律: 门禁过期不锁死问人 / 未命中一律放行(fail-open) / 阈值外置不写死
#   入口: DSH|Qoder PreToolUse(AskUserQuestion) -> 出口: exit 0|2 / logs/autonomy_ask.jsonl
#   测试: tests/hooks/test_autonomy_guard.py
"""Qoder/DSH PreToolUse hook — 自闭环问人通道语义闸 (autonomy-guard).

为什么不锁死通道
---------------
gate-guard.py `_is_soft_allowed_tool()` 与 mind-bootstrap-guard.py `_READONLY_TOOLS`
都明确把问人通道列为「永不锁死」的放行项 —— 门禁自身出问题时仍要能叫人。这是**正确设计**。
本守卫不推翻它，只在不锁死的前提下加语义分级：

  明确命中「技术执行外推」或「进度交回」的问题才计次，计满 escalate_after 才拦。

判定顺序（任一命中即放行，顺序不可颠倒）
---------------------------------------
  0  非问人工具                -> exit 0
  1  策略真源不可用            -> exit 0 + 出声（绝不因自身故障锁死宿主）
  2  逃生变量 / 双签标记        -> exit 0 + 留痕
  3  门禁无锚或锚过期           -> exit 0（保住「门禁过期不锁死问人」铁律）
  4  命中 king_scope           -> exit 0（方向/价值/风险敞口，本就该问）
  5  命中 self_serve/progress_punt -> 计次；< escalate_after 出声放行；>= 阻断
  6  其余全部                  -> exit 0（黑名单制，未知措辞一律放行）

为什么不写死阈值
---------------
见 funnel_policy.json `_note`：本仓已有「L3 docstring 2 vs 代码 4」「投影器拒绝文案
承诺 --force」两次实例。阈值与词表只在 config/autonomy_policy.json 改。

输出契约
-------
CC 方言：stderr 写理由 + exit 2。DSH 侧由 _dsh_runner._emit() 折算为
hookSpecificOutput.permissionDecision=deny（ADR-0420：桥接会吞 exit code 2）。

状态文件: data/session_runtime/{sid}/autonomy_ask.json
审计:     logs/autonomy_ask.jsonl
逃生:     SIQQIS_SKIP_AUTONOMY_GUARD=1
"""

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印中文即 UnicodeEncodeError；
# 本脚本判成败只信退出码 -> 崩溃会把「本该阻断」伪装成「放行」。自含导入 + 不抛。
try:
    for _s in (sys.stdout, sys.stderr):
        if hasattr(_s, "reconfigure"):
            _s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

BASE_DIR = Path(__file__).resolve().parent.parent.parent
POLICY_PATH = BASE_DIR / "config" / "autonomy_policy.json"
POLICY_SCHEMA = "siqqis.autonomy_policy.v1"
STATE_TTL = 7200          # 与 funnel-enforce-guard TRACKER_TTL 对齐
ANCHOR_MAX_AGE = 3600     # 与 gate-guard.py ANCHOR_MAX_AGE 对齐 (P0-1: 600->3600)


# ─────────────────────────── 基础工具 ───────────────────────────

def _emit_allow() -> None:
    sys.exit(0)


def _allow_with_note(note: str) -> None:
    """放行但出声——用于「豁免命中」与「自身故障」，保证不静默。"""
    try:
        sys.stderr.write(f"[autonomy-guard] {note}\n")
    except Exception:
        pass
    sys.exit(0)


def _deny(reason: str, guidance: str) -> None:
    try:
        sys.stderr.write(
            f"\n[autonomy-guard] ASK_BLOCKED: {reason}\n"
            f"{guidance}\n"
            f"  逃生（仅限本守卫自身 bug）: set SIQQIS_SKIP_AUTONOMY_GUARD=1\n"
            f"  策略真源: config/autonomy_policy.json | 审计: logs/autonomy_ask.jsonl\n"
        )
        sys.stderr.flush()
    except Exception:
        pass
    sys.exit(2)


def _load_policy() -> tuple[dict, str]:
    """读策略真源。返回 (policy, error)；error 非空 → 调用方放行并出声。"""
    try:
        data = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        return {}, f"策略真源不可用: {type(e).__name__}"
    if not isinstance(data, dict) or str(data.get("schema") or "") != POLICY_SCHEMA:
        return {}, "策略真源 schema 不符"
    if not isinstance(data.get("king_scope"), dict):
        return {}, "策略真源缺 king_scope"
    return data, ""


def _iter_strings(node):
    """递归取出 tool_input 里所有字符串——问问题面结构各宿主不同，取全量最稳。"""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from _iter_strings(v)
    elif isinstance(node, (list, tuple)):
        for v in node:
            yield from _iter_strings(v)


def _session_id(payload: dict) -> str:
    for key in ("session_id", "sessionId", "conversation_id", "conversationId"):
        v = payload.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return (os.environ.get("DWS_SESSION") or "unknown").strip() or "unknown"


# ─────────────────────────── 门禁锚点 ───────────────────────────

def _anchor_fresh(sid: str) -> bool:
    """门禁锚点是否新鲜。无锚/读不出/已过期 → False（调用方据此放行）。

    复用 gate-guard 的落盘契约：data/session_runtime/{sid}/session_anchor.json。
    读 gate_ts（ISO8601Z）；解析失败退回文件 mtime，两路都失败按「无锚」处理。
    """
    path = BASE_DIR / "data" / "session_runtime" / sid / "session_anchor.json"
    now = time.time()
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            ts = data.get("gate_ts")
            if isinstance(ts, str) and ts:
                dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                return (now - dt.timestamp()) <= ANCHOR_MAX_AGE
    except Exception:
        pass
    try:
        if path.exists():
            return (now - path.stat().st_mtime) <= ANCHOR_MAX_AGE
    except Exception:
        pass
    return False


# ─────────────────────────── 计数状态 ───────────────────────────

def _state_path(sid: str) -> Path:
    return BASE_DIR / "data" / "session_runtime" / sid / "autonomy_ask.json"


def _load_count(sid: str) -> int:
    try:
        p = _state_path(sid)
        if p.exists():
            data = json.loads(p.read_text(encoding="utf-8"))
            if time.time() - float(data.get("updated_at") or 0) < STATE_TTL:
                return int(data.get("count") or 0)
    except Exception:
        pass
    return 0


def _bump_count(sid: str, prev: int, hit: str) -> int:
    cur = prev + 1
    try:
        p = _state_path(sid)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({
            "count": cur,
            "last_hit": hit,
            "updated_at": time.time(),
        }, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return cur


def _audit(sid: str, hit: str, category: str, count: int, decision: str) -> None:
    """事件驱动观测流；写失败绝不阻断判定（守卫本职是判语义，不是保日志）。"""
    row = {
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sid": sid,
        "hit": hit,
        "category": category,
        "count": count,
        "decision": decision,
    }
    try:
        log = BASE_DIR / "logs" / "autonomy_ask.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        try:
            sys.stderr.write("[autonomy-guard] audit write failed (not blocking)\n")
        except Exception:
            pass


# ─────────────────────────── 词表匹配 ───────────────────────────

def _flatten(policy: dict, key: str) -> list[str]:
    """把 king_scope / self_serve 的分组字典摊平成词表；progress_punt 直接取 phrases。"""
    node = policy.get(key) or {}
    if not isinstance(node, dict):
        return []
    words: list[str] = []
    for k, v in node.items():
        if k.startswith("_"):
            continue
        if isinstance(v, list):
            words.extend(str(w) for w in v if str(w).strip())
        elif isinstance(v, str) and v.strip():
            words.append(v.strip())
    return words


def _match(text: str, words: list[str]) -> str:
    low = text.lower()
    for w in words:
        if w and w.lower() in low:
            return w
    return ""


# ─────────────────────────── 主判定 ───────────────────────────

def main() -> None:
    # ── 0. 读 payload；非问人工具直接放行 ──
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
    except Exception:
        payload = {}

    tool = str(payload.get("tool_name") or payload.get("toolName") or "").strip()
    policy, err = _load_policy()
    if err:
        _allow_with_note(f"{err} -> 放行（不因自身故障锁死宿主）")

    q_tools = {str(t).lower() for t in (policy.get("question_tools") or [])}
    if tool.lower() not in q_tools:
        _emit_allow()

    sid = _session_id(payload)

    # ── 1. 逃生变量 ──
    bypass = str(policy.get("bypass_env") or "SIQQIS_SKIP_AUTONOMY_GUARD")
    if os.environ.get(bypass, "").strip() in ("1", "true", "yes"):
        _audit(sid, "", "bypass", 0, "bypass_env")
        _emit_allow()

    # ── 2. 双签标记 / 显式授权 ──
    probe = "\n".join(_iter_strings(payload.get("tool_input")))
    marker = str((policy.get("carveouts") or {}).get("marker") or "[双签]")
    king_env = str((policy.get("carveouts") or {}).get("env_king") or "SIQQIS_ASK_KING")
    if marker in probe or os.environ.get(king_env, "").strip() in ("1", "true", "yes"):
        _audit(sid, marker, "carveout", 0, "allow_marker")
        _allow_with_note("已声明双签/显式授权 -> 放行")
    if not probe.strip():
        _emit_allow()

    # ── 3. 门禁锚点：未锚定或已过期 → 放行（铁律：门禁过期不锁死问人）──
    if not _anchor_fresh(sid):
        _audit(sid, "", "gate_not_fresh", 0, "allow")
        _allow_with_note("门禁锚点缺失/过期 -> 放行（问人通道不锁死）")

    # ── 4. king_scope：方向/价值/风险敞口，本就该问 ──
    king_hit = _match(probe, _flatten(policy, "king_scope"))
    if king_hit:
        _audit(sid, king_hit, "king_scope", 0, "allow")
        _emit_allow()

    # ── 5. 命中偷懒型词表 → 计次 ──
    hit, category = "", ""
    for cat in ("self_serve", "progress_punt"):
        w = _match(probe, _flatten(policy, cat))
        if w:
            hit, category = w, cat
            break
    if not hit:
        _emit_allow()

    prev = _load_count(sid)
    cur = _bump_count(sid, prev, hit)
    threshold = int(policy.get("escalate_after") or 3)
    mode = str(policy.get("mode") or "shadow").strip().lower()
    mode = (os.environ.get("SIQQIS_AUTONOMY_MODE") or mode).strip().lower()

    kind = "技术执行外推" if category == "self_serve" else "进度交回"
    if cur < threshold:
        _audit(sid, hit, category, cur, "shadow_warn")
        try:
            sys.stderr.write(
                f"\n[autonomy-guard][SHADOW {cur}/{threshold}] 疑似{kind}: 命中「{hit}」\n"
                f"  本轮该自办，不应问你。达 {threshold} 次将硬阻断。\n"
            )
            sys.stderr.flush()
        except Exception:
            pass
        sys.exit(0)

    if mode != "enforce":
        _audit(sid, hit, category, cur, "shadow_would_block")
        try:
            sys.stderr.write(
                f"\n[autonomy-guard][SHADOW {cur}/{threshold}] 已达阻断阈值，但 mode=shadow 故放行。"
                f"切 enforce: 改 config/autonomy_policy.json mode 或 set SIQQIS_AUTONOMY_MODE=enforce\n"
            )
            sys.stderr.flush()
        except Exception:
            pass
        sys.exit(0)

    _audit(sid, hit, category, cur, "block")
    if category == "self_serve":
        guidance = (
            "  这属于技术执行，按 AGENTS.md §1.6 边界锁自办：\n"
            "    - 要跑命令/脚本 -> 自己用 pwsh/Bash 跑，别让用户跑\n"
            "    - 要日志/报错 -> 自己读 logs/ 或重跑复现，别让用户贴\n"
            "    - 要判断代码对不对 -> 自己走 KG/测试验证，别让用户 review\n"
            "  只有方向/价值/风险敞口三类才该问（改问法或加 [双签] 标记）"
        )
    else:
        guidance = (
            "  这属于 L1 分包降级，按 AGENTS.md §1.6 粒度锁自办：\n"
            "    - 计划内步骤没走完就继续走，一轮=一条链=一次 return\n"
            "    - 仅在不可逆项（删数据/上线/改生产）与三类重大选择时停轮\n"
            "    - 若确属该停，请在题面加 [双签] 标记并说明为何不可自决"
        )
    _deny(f"连续 {cur} 次技术外推/进度交回（阈值 {threshold}），命中「{hit}」", guidance)


def L(s: str) -> str:  # noqa: N802 - 保持 ASCII 回退：宿主链路对非 ASCII 有过解码事故
    return s


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        # 守卫自身异常绝不阻断宿主（fail-open），但出声留痕，不静默
        try:
            sys.stderr.write("[autonomy-guard] internal error -> fail-open\n")
        except Exception:
            pass
        sys.exit(0)