#!/usr/bin/env python
#GT gate-guard | PreToolUse 门禁强制: 无新鲜锚点则阻断开发类工具 (含热路径自愈节流) | ADR-0148
#   SSOT: docs/platform/GOVERNANCE_IRON_RULES_GT_SSOT.md / config/siqqis_core_mind_bootstrap.md
#   铁律: 门禁不可跳过 (AGENTS 3) / 自愈不得在热路径空转
#   入口: DSH|Qoder PreToolUse -> 出口: exit 0|2 / logs/hook_decisions.jsonl
#   测试: tests/hooks/
"""Qoder PreToolUse hook - Gate enforcement guard (ADR-0148).

Upgraded from informational-only (ADR-0146) to hard enforcement.
Blocks tool calls when no fresh gate session exists, forcing LLM to run
gate protocol before executing any development work.

Enforcement logic (ADR-0421 窗身份单源):
  1. Gate commands (agent_router.py gate) -> ALWAYS ALLOW + hook 侧写本窗锚点
  2. 本窗 bucket 锚点新鲜 (< TTL)          -> ALLOW
  3. 无窗口身份 / 本窗无锚                -> BLOCK (exit 2，不借他窗锚)

Side effects (preserved from v1):
  - subconscious.mdc staleness monitoring
  - active_snapshot.json auto-heal when stale/epoch_drift
  - Session mind event logging

--- 2026-08-09 修复 (P0-1 死锁 + P1-4 + P1-7 + P2-8, 用户钦定: 门禁不挡正常执行) ---
1. P0-1 死锁: ANCHOR_MAX_AGE 600→3600s, ACTIVE_TTL 900→3600s;
   TTL 过期不再对全部工具硬阻断 → 只读/治理/门禁类工具软提醒 (warn+exit 0),
   仅 Write/Edit 仍硬阻断; 补 SIQQIS_SKIP_GATE_GUARD=1 逃生口
   (文件标记 .skip-gate-guard 仅用户级 _guard_runner 处理；项目级直连不读取，勿依赖)
2. P2-8: 治理命令统一放行 (scripts/agent/ scripts/governance/ scripts/search/
   kg_wenpu.py starmap_query.py agent_router.py gate/route/return)
3. P1-7: BASE_DIR 优先 SIQQIS_REPO_ROOT (由 _guard_runner 注入, 连仓场景)
4. P1-4: stdout/stderr 跟随流编码 + errors=replace (2026-08-09 复查修正 —
   宿主 GBK 解码 hook 输出, 强制 UTF-8 会触发宿主 UnicodeDecodeError,
   em dash/盒线等字符由 replace 降级为 '?'), 阻断信息附 ASCII 逃生码
5. compass import 失败时 (连仓无 scripts/hooks/compass.py) 保持阻断语义,
   降级为纯文本 stderr + exit 2
6. 2026-08-10 复查: R5 同轮工具计数硬阻断→软提醒 (tool_history 跨轮累积
   导致永久拦截 Task/search 死锁口); PER_TURN_MAX_TOOLS 8→24
7. 2026-08-10: _is_soft_allowed_tool 补全 PowerShell/shell/terminal 等
   宿主工具名 (枚举不全导致运维工具在门禁过期时被全拦)
8. 2026-08-10: §5 stale_snapshot 阈值 600→effective_ttl (与 §4 TTL 同步,
   消除 600~3600s 区间行为矛盾)
"""
import json
import os
import re
import sys
import time
from pathlib import Path

# P1-4 (2026-08-09 复查修正): 保持流编码 + errors=replace, 不强制 UTF-8.
# 宿主 GBK 链路下 UTF-8 输出会触发宿主解码崩 → 工具调用失败 (死锁级)。
for _s in (sys.stdout, sys.stderr):
    try:
        if _s.isatty():
            _s.reconfigure(encoding="utf-8", errors="replace")
        else:
            _s.reconfigure(encoding="gbk", errors="replace")
    except Exception:
        try:
            _s.reconfigure(errors="replace")
        except Exception:
            pass

BASE_DIR = os.environ.get("SIQQIS_REPO_ROOT") or os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..")
)
SUBCONSCIOUS = os.path.join(BASE_DIR, "ide", "rules", "subconscious.mdc")
SNAPSHOT_JSON = os.path.join(BASE_DIR, "data", "session_context", "active_snapshot.json")
SESSION_RUNTIME_DIR = os.path.join(BASE_DIR, "data", "session_runtime")
STALE_THRESHOLD = 600  # subconscious staleness threshold (seconds)
# P0-1: TTL 放宽 600→3600s (1h), 深度会话不再因门禁过期被连环死锁
ANCHOR_MAX_AGE = 3600   # session anchor max age: 1 hour (was 600s)
PER_TURN_MAX_TOOLS = 24  # same-turn tool call limit (2026-08-10: 8→24, R5 已软提醒化)
ACTIVE_TTL = 3600       # ADR-0248: extended TTL for active sessions (was 900s)
ACTIVE_TOOL_THRESHOLD = 3  # ADR-0248: consecutive tool calls to trigger active TTL

# Git discipline: block raw git add/commit -a per AGENTS.md §5.4
# Catches: git add (all variants), git commit -a/--all
# Deliberately avoids over-matching git commit -m (no auto-stage)
GIT_ADD_RAW_PATTERN = re.compile(
    r'git\s+add\b|git\s+commit\s+.*(?:-a(?:\s|$|m)|--all)',
    re.IGNORECASE,
)

# RCA-020: precompress staleness check — warn when .gz is older than source
_STATIC_SCAN_DIRS = [
    os.path.join(BASE_DIR, "human_review", "web_ui", "static"),
    os.path.join(BASE_DIR, "editing_center", "static"),
]
_STATIC_EXTS = {".js", ".css", ".mjs"}


def _extract_tool_name(payload: dict) -> str | None:
    """Extract tool name from Qoder hook stdin event JSON."""
    for k in ("tool_name", "toolName", "name", "tool", "tool_use_id"):
        v = payload.get(k)
        if isinstance(v, str) and v:
            return v
    nested = payload.get("tool") if isinstance(payload.get("tool"), dict) else None
    if isinstance(nested, dict):
        for k in ("name", "tool_name", "id"):
            v = nested.get(k)
            if isinstance(v, str) and v:
                return v
    return None


def _extract_tool_input(payload: dict) -> dict | str:
    """Extract tool input/arguments from hook event JSON."""
    for k in ("tool_input", "toolInput", "input", "arguments", "params"):
        v = payload.get(k)
        if isinstance(v, (dict, str)):
            return v
    return {}


def _is_gate_command(tool_name: str, tool_input) -> bool:
    """Check if current tool call is the gate protocol command."""
    if not tool_name or "Bash" not in tool_name:
        return False
    cmd = ""
    if isinstance(tool_input, dict):
        cmd = str(tool_input.get("command", ""))
    elif isinstance(tool_input, str):
        cmd = tool_input
    return "agent_router.py" in cmd and "gate" in cmd


def _is_governance_command(tool_name: str, tool_input) -> bool:
    """P2-8 (2026-08-09): 治理命令统一放行, 不再靠关键字零散匹配.

    放行范围: agent_router.py 全系 (gate/route/return/status/...) +
    scripts/agent/ scripts/governance/ scripts/search/ 前缀 +
    根目录治理脚本 (kg_wenpu.py / starmap_query.py 等).
    """
    if not tool_name or "Bash" not in tool_name:
        return False
    cmd = ""
    if isinstance(tool_input, dict):
        cmd = str(tool_input.get("command", ""))
    elif isinstance(tool_input, str):
        cmd = tool_input
    if not cmd:
        return False
    low = cmd.lower().replace("\\", "/")
    # agent_router.py 全系命令 (gate/route/return/status/list/stats/...)
    if "agent_router.py" in low:
        return True
    # 统一放行治理目录前缀
    for prefix in ("scripts/agent/", "scripts/governance/", "scripts/search/"):
        if prefix in low:
            return True
    # 根目录治理脚本 (仅真实存在者；2026-11-17 移除 starmap_query.py/kg_preflight.py 幽灵)
    for root_script in ("kg_wenpu.py",):
        if root_script in low:
            return True
    return False


def _subconscious_age_seconds() -> float:
    try:
        return time.time() - os.path.getmtime(SUBCONSCIOUS)
    except OSError:
        return float("inf")


def _read_snapshot():
    try:
        sys.path.insert(0, BASE_DIR)
        from scripts.agent.session_mind_sources import load_owned_snapshot

        snapshot, _ = load_owned_snapshot(Path(SNAPSHOT_JSON))
        return snapshot or None
    except (ImportError, OSError, ValueError):
        return None


def _runtime_roots() -> list[str]:
    """双端查找根目录 (连仓撕裂根治, 2026-08-12).

    agent_router.py 用 Path.resolve() 解析 junction → 写 anchor/tracker 到母仓
    data/session_runtime/；本 hook 用 os.path.abspath (不解析 junction) → 默认
    只读本仓 data/session_runtime/。双端都查才能保证 gate 后 hook 不误拦。
    """
    roots = [SESSION_RUNTIME_DIR]
    try:
        resolved = Path(__file__).resolve().parent.parent.parent
        mother = resolved / "data" / "session_runtime"
        if str(mother) != str(SESSION_RUNTIME_DIR) and os.path.isdir(mother):
            roots.append(str(mother))
    except Exception:
        pass
    return roots


def _resolve_window_identity(payload: dict | None) -> tuple[str, str]:
    """本窗 (window_id, bucket_id)（ADR-0421：payload 是身份真源）。

    解析不出返回 ("", "") → 调用方 deny（fail-closed）。host_window 导入失败时不猜、
    不回退 DWS 共享桶（那正是“任一窗 gate 全桶免检”的旧路径）。
    """
    try:
        if BASE_DIR not in sys.path:
            sys.path.insert(0, BASE_DIR)
        from scripts.agent.host_window import resolve_identity

        ident = resolve_identity(payload if isinstance(payload, dict) else None)
        return str(ident.get("window_id") or ""), str(ident.get("bucket_id") or "")
    except Exception:
        return _extract_session_id(payload), ""


def _write_own_anchor(payload: dict | None, window_id: str, bucket_id: str) -> None:
    """Gate 命令放行时由 hook 写本窗锚点（ADR-0421 §3-2/§3-3）。

    agent_router.py gate 是 Bash 侧 CLI，解析不出窗身份时会把锚写进 DWS 共享桶；
    而本守卫按本窗 bucket 目录校验 → 必须有 hook 侧写入，否则每窗 gate 后仍被自己拦死。
    写入失败不阻断 gate（锚点缺失会让下次工具调用落 deny，属可诊断态）。
    """
    if not window_id or not bucket_id:
        return
    now = time.time()
    iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
    anchor = {
        "session_id": window_id,
        "host": os.environ.get("SIQQIS_HOST") or "qoder",
        "gate_ts": iso,
        "last_active_ts": iso,
        "status": "active",
        "source": "gate-guard_passthrough",
        "schema_version": "2.0",
    }
    for runtime_dir in _runtime_roots():
        try:
            d = os.path.join(runtime_dir, bucket_id)
            os.makedirs(d, exist_ok=True)
            path = os.path.join(d, "session_anchor.json")
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(anchor, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        except OSError:
            continue
        except Exception:
            continue


def _maybe_emit_identity_message(window_id: str, bucket_id: str) -> None:
    """W0.8 显式身份注入提示：每窗一次，经 hookSpecificOutput.additionalContext 送到模型。

    宿主实证（2026-12-12，qoder-worker-runtime.obf.mjs）：Qoder CN 只消费
    `hookSpecificOutput.additionalContext`/`permissionDecision`，不认顶层
    `agent_message`（那是 ACP/其他宿主方言）。router 状态（gate/route/return）仍由
    Bash 侧 CLI 写入，只有带 `SIQQIS_HOST_SESSION=<window_id>` 前缀才会落到本窗 bucket。
    """
    if not window_id or not bucket_id:
        return
    marker = os.path.join(BASE_DIR, "data", "session_runtime", bucket_id,
                          ".gate_identity_message_shown")
    try:
        if os.path.exists(marker):
            return
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        with open(marker, "w", encoding="utf-8") as f:
            f.write(window_id)
    except OSError:
        return
    message = (
        f"[SIQQIS IDENTITY] 本窗 window_id={window_id} bucket={bucket_id} | "
        f"治理命令前缀: SIQQIS_HOST_SESSION={window_id}（router 状态按窗隔离；"
        f"不带前缀则落 DWS legacy bucket）"
    )
    try:
        sys.stdout.write(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "allow",
                "additionalContext": message,
            },
            # 其他宿主（DSH 桥接）兼容字段；Qoder 只读 hookSpecificOutput
            "permission": "allow",
            "agent_message": message,
        }, ensure_ascii=True))  # ASCII 转义：钩子管道可能是 GBK，防宿主 JSON 解码失败
    except Exception:
        pass


def _extract_session_id(payload: dict | None) -> str:
    """本窗身份（payload 优先；ADR-0421 后不再回退 DWS_SESSION 共享桶）。

    返回 "" 表示“无法归属”，调用方 deny（不猜、不借他窗锚）。
    """
    try:
        from scripts.agent.host_window import resolve_identity
        _wid = str((resolve_identity(payload).get("window_id") or "")).strip()
        if _wid:
            return _wid
    except Exception:
        pass
    for key in ("session_id", "sessionId", "conversation_id", "conversationId",
                "trace_id", "traceId", "turn_id", "turnId"):
        val = (payload or {}).get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    for nest in ("meta", "context"):
        blob = (payload or {}).get(nest)
        if isinstance(blob, dict):
            sub = _extract_session_id_from_dict(blob)
            if sub:
                return sub
    return ""


def _extract_session_id_from_dict(blob: dict) -> str:
    for key in ("session_id", "sessionId", "conversation_id", "conversationId"):
        val = blob.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _own_anchor_age(sid: str) -> float | None:
    """本窗自己的锚点年龄；None = 本窗从未 gate（或 sid 不可用）。"""
    if not sid:
        return None
    safe = sid.replace(":", "_").replace("/", "_")
    for runtime_dir in _runtime_roots():
        anchor = os.path.join(runtime_dir, safe, "session_anchor.json")
        if os.path.isfile(anchor):
            try:
                return time.time() - os.path.getmtime(anchor)
            except OSError:
                return None
    return None


def _pick_anchor(own_key: str) -> tuple[float, str] | None:
    """本窗锚点；None = 本窗无锚（ADR-0421：调用方 deny，不借他窗锚）。"""
    age = _own_anchor_age(own_key)
    if age is not None:
        return age, own_key
    return None


AUTO_HEAL_MIN_INTERVAL = 1800  # 2026-12-09: 30 分钟一修（真修，带 bridge 刷新）
AUTO_HEAL_STATE = os.path.join(BASE_DIR, "data", "runtime", "gate_guard_auto_heal.json")


def _load_auto_heal_state() -> dict:
    try:
        with open(AUTO_HEAL_STATE, encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_auto_heal_state(payload: dict) -> None:
    try:
        os.makedirs(os.path.dirname(AUTO_HEAL_STATE), exist_ok=True)
        with open(AUTO_HEAL_STATE, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
    except OSError:
        pass


def _auto_heal_snapshot() -> dict | None:
    """Snapshot 自愈：低频、真修（2026-12-09 二修）。

    一修（同日早些时候）只做了节流，但实测发现根因不同：
      `freshness` 由 `env_anchors.bridge_generated_at` 推导，而旧实现用
      `write_snapshot(refresh_bridge=False)` —— 不刷新桥就永远推不出新 age。
      实测：refresh=False 耗时 1.8 s，且无论跑多少次结果都是 stale；
      refresh=True 耗时 ~2.5 s，能真正把卡刷成 fresh（实测 age=1s / cov=1.0）。
      更糟的是它会在 `return` 之后把卡重写成 stale，覆盖掉刚刷新的结果。

    二修口径：**要么真修，要么别修**。
      · 每 30 分钟最多一次，`refresh_bridge=True`（多 0.6 s，但能修好）；
      · 热路径（PreToolUse）每 5 分钟白烧 1.8 s 的做法取消；
      · 中途因"回合未结束"而 stale 是**真信号**，不拦、不猜。
    """
    snap = _read_snapshot()
    if not (snap and snap.get("freshness") in ("stale", "epoch_drift")):
        return snap

    now = time.time()
    state = _load_auto_heal_state()
    try:
        last = float(state.get("last_attempt") or 0)
    except (TypeError, ValueError):
        last = 0.0
    if now - last < AUTO_HEAL_MIN_INTERVAL:
        return snap

    try:
        sys.path.insert(0, BASE_DIR)
        from scripts.agent.session_mind_snapshot import write_snapshot

        write_snapshot(refresh_bridge=True, trigger="gate_guard_auto_heal")
        snap = _read_snapshot()
        _save_auto_heal_state(
            {"last_attempt": now, "freshness": (snap or {}).get("freshness", "")}
        )
        _log_event(
            "auto_heal",
            {
                "from_freshness": "stale_or_drift",
                "new_freshness": (snap or {}).get("freshness", ""),
                "new_epoch": (snap or {}).get("epoch_hash", ""),
                "refresh_bridge": True,
            },
        )
    except Exception:
        _save_auto_heal_state({"last_attempt": now, "failed": True})
    return snap


def _log_event(kind: str, payload: dict) -> None:
    try:
        path = os.path.join(BASE_DIR, "logs", "session_mind_events.jsonl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "kind": kind,
            "pid": os.getpid(),
            "host": "qoder",
        }
        rec.update(payload or {})
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
        if kind in ("gate_allow", "gate_deny", "gate_soft_warn"):
            try:
                if BASE_DIR not in sys.path:
                    sys.path.insert(0, BASE_DIR)
                from scripts.governance.hook_decision_log import record

                decision = {"gate_allow": "allow", "gate_deny": "deny",
                            "gate_soft_warn": "warn"}[kind]
                payload_sid = ""
                if isinstance(payload, dict):
                    for key in ("session_id", "sessionId", "conversation_id", "conversationId"):
                        value = payload.get(key)
                        if isinstance(value, str) and value.strip():
                            payload_sid = value.strip()
                            break
                bucket = None
                try:
                    from scripts.agent.host_window import resolve_identity

                    bucket = resolve_identity(payload if isinstance(payload, dict) else None).get("bucket_id")
                except Exception:
                    pass
                record(
                    hook="gate-guard",
                    event="PreToolUse",
                    tool=(payload or {}).get("tool"),
                    decision=decision,
                    reason=(payload or {}).get("reason"),
                    # ADR-0421：DWS_SESSION 退出身份体系，日志不再回落共享桶
                    session=payload_sid,
                    bucket=(payload or {}).get("bucket") or bucket,
                    source="gate_guard",
                )
            except BaseException:
                pass
    except OSError:
        pass


def _allow(reason: str, payload: dict | None = None) -> None:
    _log_event("gate_allow", {"reason": reason, **(payload or {})})
    sys.exit(0)


def _deny(reason: str, payload: dict | None = None) -> None:
    # W2c：治理型拒绝可按 hook_modes 软化为 warn/shadow；安全类永不放宽
    try:
        if BASE_DIR not in sys.path:
            sys.path.insert(0, BASE_DIR)
        from scripts.governance.hook_mode import MODEABLE_GATE_REASONS, allow_if_soft

        if reason in MODEABLE_GATE_REASONS:
            payload_sid = ""
            if isinstance(payload, dict):
                for key in ("session_id", "sessionId", "conversation_id", "conversationId"):
                    value = payload.get(key)
                    if isinstance(value, str) and value.strip():
                        payload_sid = value.strip()
                        break
            bucket = None
            try:
                from scripts.agent.host_window import resolve_identity

                bucket = resolve_identity(
                    payload if isinstance(payload, dict) else None
                ).get("bucket_id")
            except Exception:
                pass
            if allow_if_soft("gate-guard", reason, payload,
                             tool=(payload or {}).get("tool"),
                             session=payload_sid,
                             bucket=(payload or {}).get("bucket") or bucket):
                _log_event("gate_mode_allow", {"reason": reason, "mode": "soft", **(payload or {})})
                sys.exit(0)
    except BaseException:
        pass
    _log_event("gate_deny", {"reason": reason, **(payload or {})})
    # 指南针系统：使用共享库格式化
    # 2026-08-09: compass import 失败时 (连仓无 scripts/hooks/compass.py)
    # 降级为纯文本阻断, 保持 exit 2 语义 (fail-closed 而非 fail-open)
    try:
        sys.path.insert(0, BASE_DIR)
        from scripts.hooks.compass import format_compass_point, write_compass_to_stderr
    except Exception:
        _plain_deny(reason, payload)
        return

    if reason == "search_depth_limit":
        note = format_compass_point(
            note_id="CP-003",
            location="搜索工具调用已达上限，上下文累积过多",
            navigation="停止搜索，基于已有结果输出结论",
            deep_dive=["AGENTS.md §5.6", ".qoder/hooks/search-depth-guard.py:L160"],
        )
    elif reason == "raw_git_add":
        note = format_compass_point(
            note_id="CP-044",
            location="检测到 raw git add/commit -a，违反 git 纪律（AGENTS.md §5.4）",
            navigation="python scripts/governance/safe_commit.py -m \"<message>\" <path1> [<path2>...]",
            deep_dive=[
                "AGENTS.md §5.4 Git 纪律",
                "scripts/governance/safe_commit.py",
                "scripts/governance/safe_stage.py",
                "逃生口: SIQQIS_ALLOW_RAW_GIT_ADD=1",
            ],
        )
    elif reason == "stale_session_anchor":
        anchor_age = payload.get('anchor_age_seconds', 0)
        threshold = ANCHOR_MAX_AGE
        note = format_compass_point(
            note_id="CP-002",
            location=f"门禁会话过期（{anchor_age}秒 > {threshold}秒={threshold//60}分钟）",
            navigation="python scripts/agent/agent_router.py gate",
            deep_dive=["AGENTS.md §3.1", ".qoder/hooks/gate-guard.py:L272"],
        )
    elif reason == "human_review_dual_write":
        note = format_compass_point(
            note_id="CP-045",
            location=f"检测到 Write/Edit 目标在构建产物禁区：{payload.get('path', '?')}",
            navigation="human_review/web_ui/static/js/ 是 Vite 构建产物目录，禁止手动写入。源码在 human_review/web_ui/src/",
            deep_dive=[
                "AGENTS.md §5.8 前端源码目录写入防护（2026-06-12 修正）",
                "SSOT: docs/platform/STATIC_DOMAIN_ISOLATION_SSOT.md",
                "迁移规划: docs/platform/FRONTEND_SOURCE_MIGRATION_PLAN.md",
            ],
        )
    else:
        note = format_compass_point(
            note_id="CP-002",
            location=f"{reason}：无有效门禁会话",
            navigation="python scripts/agent/agent_router.py gate",
            deep_dive=["AGENTS.md §3.1", ".qoder/hooks/gate-guard.py:L148"],
        )
    write_compass_to_stderr(note)
    # P1-4: 阻断信息附 ASCII 逃生码 (GBK 控制台下中文乱码仍可读)
    sys.stderr.write(
        "\n[ESCAPE] SIQQIS_SKIP_GATE_GUARD=1\n"
    )
    sys.exit(2)


def _plain_deny(reason: str, payload: dict | None = None) -> None:
    """2026-08-09: compass 不可用时的降级阻断 (纯文本 + ASCII 逃生码)."""
    p = payload or {}
    if reason == "stale_session_anchor":
        age = int(p.get("anchor_age_seconds", 0))
        sys.stderr.write(
            f"\n[CP-002] GATE_STALE: session anchor expired ({age}s > {ANCHOR_MAX_AGE}s).\n"
            f"  Fix: python scripts/agent/agent_router.py gate\n"
        )
    elif reason == "no_session_anchor":
        sys.stderr.write(
            "\n[CP-002] GATE_NO_ANCHOR: no session anchor found.\n"
            "  Fix: python scripts/agent/agent_router.py gate\n"
        )
    else:
        sys.stderr.write(f"\n[CP-002] GATE_DENY: {reason}\n  Fix: python scripts/agent/agent_router.py gate\n")
    sys.stderr.write(
        "[ESCAPE] SIQQIS_SKIP_GATE_GUARD=1\n"
    )
    sys.exit(2)


def _soft_warn(reason: str, payload: dict | None = None) -> None:
    """P0-1 (2026-08-09): TTL 过期降级为软提醒 — warn + exit 0.

    死锁根源: 会话超时后所有工具被硬阻断, 而"先执行 gate"本身也是
    工具调用同样被拦, 无逃生。现在只读/治理/门禁类工具放行, AI 能
    读文档学协议、能跑 gate, 死锁解除。Write/Edit 仍走 _deny 硬阻断。
    """
    _log_event("gate_soft_warn", {"reason": reason, **(payload or {})})
    # 注意: em dash 等特殊字符在 GBK 宿主链路有解码风险, 统一用 ASCII 分隔符
    sys.stderr.write(
        f"\n[CP-002] GATE_WARN: {reason} - gate anchor 已过期, 建议尽快执行 "
        f"python scripts/agent/agent_router.py gate 刷新门禁\n"
        f"[ESCAPE] SIQQIS_SKIP_GATE_GUARD=1\n"
    )
    sys.exit(0)


def _is_soft_allowed_tool(tool_name: str | None) -> bool:
    """P0-1: 门禁过期时允许放行的工具类别 (只读/治理/门禁/任务编排)."""
    if not tool_name:
        return True
    tl = tool_name.lower()
    # 前缀匹配覆盖 TaskCreate/TaskUpdate/Agent/ReadFile/WebSearch 等变体
    soft_prefixes = (
        "read", "glob", "grep", "websearch", "webfetch", "notebook",
        "task", "skill", "agent", "search", "list", "get", "mcp__",
        # 问人通道永不锁死：门禁过期时仍可 AskUserQuestion / Question
        "ask", "question",
        # 2026-08-10: 补全宿主常用工具名 — PowerShell 等运维工具在
        # 门禁过期时也须放行, 否则被全拦卡死运维 (同类遗漏补全)
        "powershell", "shell", "terminal", "console",
    )
    if tl.startswith(soft_prefixes):
        return True
    if tl in ("bash", "run", "execute", "memory", "tools", "tasklist", "powershell"):
        return True
    return False


def _is_task_or_search_tool(tool_name: str | None) -> bool:
    """Check if tool is Task (sub-agent spawner) or a search tool."""
    if not tool_name:
        return False
    search_patterns = ("Task", "Agent", "WebSearch", "WebFetch",
                       "search_codebase", "searchworkspace", "search_workspace",
                       "search_symbol", "search_memory")
    tl = tool_name.lower()
    return any(p.lower() in tl for p in search_patterns)


def _is_raw_git_add(tool_name: str | None, tool_input) -> bool:
    """Check if Bash command contains raw git add/commit -a that should be blocked.
    Allow: safe_commit.py, safe_stage.py, and read-only git commands.
    Escape hatch: SIQQIS_ALLOW_RAW_GIT_ADD=1."""
    if not tool_name or "Bash" not in tool_name:
        return False
    cmd = ""
    if isinstance(tool_input, dict):
        cmd = str(tool_input.get("command", ""))
    elif isinstance(tool_input, str):
        cmd = tool_input
    if not cmd:
        return False
    # Allow safe alternatives
    if "safe_commit.py" in cmd or "safe_stage.py" in cmd:
        return False
    return bool(GIT_ADD_RAW_PATTERN.search(cmd))


def _detect_dual_write_target(tool_name: str | None, tool_input) -> str | None:
    """Detect Write/Edit targeting legacy build output zones.
    Blocks: human_review/web_ui/static/js/ (legacy build output, managed by Vite).
    Allows: human_review/web_ui/src/ (current physical SSOT per AGENTS.md §5.8 2026-06-12 修正).
    Returns the offending path or None."""
    if not tool_name:
        return None
    if "Write" not in tool_name and "Edit" not in tool_name:
        return None
    fp = ""
    if isinstance(tool_input, dict):
        fp = str(tool_input.get("file_path", "") or tool_input.get("path", ""))
    elif isinstance(tool_input, str):
        fp = tool_input
    if not fp:
        return None
    # Normalize path separators
    fp_norm = fp.replace("\\", "/").lower()
    # Block: human_review/web_ui/static/js/ — legacy build output, no manual edits
    if "human_review/web_ui/static/js/" in fp_norm and ("Write" in tool_name):
        return fp
    return None


def _find_stale_gz_files() -> list[str]:
    """RCA-020: Find static files whose .gz is older than the source.
    Scans only known static directories for speed (<50ms typical)."""
    stale: list[str] = []
    for scan_dir in _STATIC_SCAN_DIRS:
        if not os.path.isdir(scan_dir):
            continue
        for dirpath, _dirnames, filenames in os.walk(scan_dir):
            for fn in filenames:
                ext = os.path.splitext(fn)[1].lower()
                if ext not in _STATIC_EXTS:
                    continue
                src = os.path.join(dirpath, fn)
                gz = src + ".gz"
                try:
                    src_mt = os.path.getmtime(src)
                    if not os.path.exists(gz):
                        stale.append(src)
                        continue
                    gz_mt = os.path.getmtime(gz)
                    if src_mt - gz_mt > 5:  # 5s tolerance
                        stale.append(src)
                except OSError:
                    pass
            # Limit scan depth to 3 levels
            depth = dirpath.replace(scan_dir, "").count(os.sep)
            if depth >= 3:
                _dirnames.clear()
    return stale[:10]  # cap at 10 to keep message short


def _check_search_depth(tool_name: str | None) -> tuple[bool, str, bool]:
    """Pre-check search depth tracker before allowing Task/search tools.
    Returns (should_block, reason, soft).
    - soft=True  → 软提醒 (warn + allow), 用于弱信号规则
    - soft=False → 硬阻断 (exit 2), 用于上下文安全硬限制

    v2 (2026-06-26): R5 同轮工具计数。
    2026-08-10 复查修正: R5 改为软提醒 — tool_history 是跨轮累积窗口
    (search-depth-guard.py L354 追加+截断50, 非每轮清空), 原硬阻断会在
    累积超阈值后永久拦截 Task/search, 构成死锁口。
    """
    if not tool_name or not _is_task_or_search_tool(tool_name):
        return False, "", False

    # Find tracker from any recent session (双端查找: 本仓 + junction 母仓)
    try:
        best: tuple[float, dict] | None = None
        for runtime_dir in _runtime_roots():
            if not os.path.isdir(runtime_dir):
                continue
            for sid in os.listdir(runtime_dir):
                tracker_path = os.path.join(runtime_dir, sid, "search_depth_tracker.json")
                if os.path.isfile(tracker_path):
                    age = time.time() - os.path.getmtime(tracker_path)
                    if age < 600:  # 10 minutes freshness
                        try:
                            with open(tracker_path, "r", encoding="utf-8") as f:
                                tracker = json.load(f)
                            if best is None or age < best[0]:
                                best = (age, tracker)
                        except (OSError, json.JSONDecodeError):
                            pass
        if best is None:
            return False, "", False

        _, tracker = best
        sc = tracker.get("search_tool_calls", 0)
        erb = tracker.get("estimated_response_bytes", 0)
        blocked = tracker.get("blocked_count", 0)

        # R1（已移除）：子智能体(Task/Agent)调用次数不再设上限（ADR-0424 长链：子代理是省上下文主力，
        # 2026-12-24 起按需使用；task_calls 仅作统计保留）

        # R2: Search total exceeded
        if sc >= 15:
            return True, f"搜索工具已调用{sc}次(上限15)，上下文严重累积", False

        # R3: Response size hard limit approaching
        if erb > 600_000:
            return True, f"累计响应约{erb//1000}KB，再搜索将导致LLM卡死", False

        # R4: Already blocked in PostToolUse
        if blocked >= 1:
            return True, f"已触发{blocked}次搜索阻断，继续搜索不安全", False

        # R5: v2 同轮工具计数 — 2026-08-10 复查改为软提醒 (见函数 docstring)
        total_tools = len(tracker.get("tool_history", []))
        if total_tools >= PER_TURN_MAX_TOOLS:
            return True, f"同轮已执行{total_tools}次工具调用(上限{PER_TURN_MAX_TOOLS})，建议gate→route重置锚点防漂移", True

        return False, "", False

    except OSError:
        return False, "", False


def _track_session_activity():
    """ADR-0248: Track consecutive tool calls per session for adaptive TTL.
    Writes activity counter to session_runtime/<sid>/activity_tracker.json.
    """
    sid = os.environ.get("DWS_SESSION", "default")
    tracker_path = os.path.join(SESSION_RUNTIME_DIR, sid, "activity_tracker.json")
    now = time.time()
    tracker = {}
    try:
        if os.path.exists(tracker_path):
            with open(tracker_path, "r", encoding="utf-8") as f:
                tracker = json.load(f)
    except (OSError, json.JSONDecodeError):
        pass
    
    # Increment counter; reset if last call was > 10 min ago (new session)
    last_ts = tracker.get("last_tool_ts", 0)
    if now - last_ts > 600:
        tracker["consecutive_tools"] = 1
    else:
        tracker["consecutive_tools"] = tracker.get("consecutive_tools", 0) + 1
    tracker["last_tool_ts"] = now
    
    try:
        os.makedirs(os.path.dirname(tracker_path), exist_ok=True)
        with open(tracker_path, "w", encoding="utf-8") as f:
            json.dump(tracker, f)
    except OSError:
        pass


def _get_active_consecutive_tools() -> int:
    """ADR-0248: Get current session's consecutive tool count."""
    sid = os.environ.get("DWS_SESSION", "default")
    tracker_path = os.path.join(SESSION_RUNTIME_DIR, sid, "activity_tracker.json")
    try:
        if os.path.exists(tracker_path):
            with open(tracker_path, "r", encoding="utf-8") as f:
                return json.load(f).get("consecutive_tools", 0)
    except (OSError, json.JSONDecodeError):
        pass
    return 0


def main() -> None:
    # P0-1 (2026-08-09): 逃生口 — env（文件标记仅用户级 _guard_runner 处理）
    if os.environ.get("SIQQIS_SKIP_GATE_GUARD") == "1":
        try:
            if BASE_DIR not in sys.path:
                sys.path.insert(0, BASE_DIR)
            from scripts.governance.escape_audit import record_escape
            record_escape(guard="gate-guard", channel="env:SIQQIS_SKIP_GATE_GUARD",
                          session=os.environ.get("DWS_SESSION"))
        except BaseException:
            pass
        sys.exit(0)

    # ── 1. Read stdin hook event ──
    raw = ""
    payload: dict = {}
    try:
        raw = sys.stdin.read()
        if raw.strip():
            payload = json.loads(raw)
    except (json.JSONDecodeError, Exception):
        pass

    tool_name = _extract_tool_name(payload) if payload else None
    tool_input = _extract_tool_input(payload) if payload else {}

    # ADR-0248: Track session activity for adaptive TTL
    _track_session_activity()

    # ── 2. Gate command? Always allow (bootstrap) + hook 侧写本窗锚点 ──
    # ADR-0421：gate CLI 在 Bash 侧可能解析不出窗身份（写进 DWS 共享桶），
    # hook 手里有 payload.session_id，由 hook 按本窗 bucket 写锚才是真源。
    if tool_name and _is_gate_command(tool_name, tool_input):
        _gate_window, _gate_bucket = _resolve_window_identity(payload)
        _write_own_anchor(payload, _gate_window, _gate_bucket)
        _maybe_emit_identity_message(_gate_window, _gate_bucket)
        _allow("gate_command_passthrough",
               {"tool": tool_name, "session_id": _gate_window, "bucket": _gate_bucket})

    # ── 2.4. P2-8 (2026-08-09): 治理命令统一放行 ──
    if tool_name and _is_governance_command(tool_name, tool_input):
        _gov_window, _gov_bucket = _resolve_window_identity(payload)
        _allow("governance_command_passthrough",
               {"tool": tool_name, "session_id": _gov_window, "bucket": _gov_bucket})

    # ── 2.5. Search depth pre-check (ADR-0190) ──
    sd_block, sd_reason, sd_soft = _check_search_depth(tool_name)
    if sd_block:
        if sd_soft:
            # 2026-08-10: R5 弱信号 → 软提醒放行 (防漂移意图保留, 不硬断)
            sys.stderr.write(f"[CP-003] SEARCH_DEPTH_WARN: {sd_reason}\n")
        else:
            _deny("search_depth_limit", {
                "tool": tool_name or "unknown",
                "reason": sd_reason,
            })

    # ── 2.6. Raw git add interception (AGENTS.md §5.4) ──
    if _is_raw_git_add(tool_name, tool_input):
        escape = os.environ.get("SIQQIS_ALLOW_RAW_GIT_ADD", "")
        if escape == "1":
            _log_event("git_add_escape_hatch", {"tool": tool_name})
            try:
                if BASE_DIR not in sys.path:
                    sys.path.insert(0, BASE_DIR)
                from scripts.governance.escape_audit import record_escape
                record_escape(guard="gate-guard", channel="env:SIQQIS_ALLOW_RAW_GIT_ADD",
                              tool=tool_name, session=os.environ.get("DWS_SESSION"))
            except BaseException:
                pass
        else:
            _deny("raw_git_add", {
                "hint": "Use safe_commit.py or safe_stage.py instead of raw git add",
            })

    # ── 2.7. Dual-write to human_review/web_ui/src/ interception (AGENTS.md §5.8) ──
    dw_path = _detect_dual_write_target(tool_name, tool_input)
    if dw_path:
        escape = os.environ.get("SIQQIS_ALLOW_HUMAN_REVIEW_WRITE", "")
        if escape == "1":
            _log_event("human_review_write_escape", {"tool": tool_name, "path": dw_path})
        else:
            _deny("human_review_dual_write", {
                "path": dw_path,
                "hint": "human_review/web_ui/static/js/ is Vite build output. Source code is in human_review/web_ui/src/.",
            })

    # ── 3. Side effects: subconscious check + snapshot auto-heal ──
    age = _subconscious_age_seconds()
    if age > STALE_THRESHOLD:
        _log_event("stale_subconscious", {
            "age_seconds": int(age) if age != float("inf") else -1,
            "threshold": STALE_THRESHOLD,
        })

    snap = _auto_heal_snapshot()

    if snap and snap.get("resume_recommended") and snap.get("freshness") in ("fresh", "aging"):
        _log_event(
            "resume_recommended",
            {
                "epoch_hash": snap.get("epoch_hash", ""),
                "freshness": snap.get("freshness", ""),
                "focus": str(snap.get("current_focus", ""))[:60],
            },
        )

    # ── 4. Enforcement: 本窗锚点（ADR-0421：无身份=deny，不再借锚）──
    # 旧实现 PreToolUse 拿不到身份时借“全仓最新锚” → 任一窗 gate 一次，其他从未 gate
    # 的窗也能执行代码。ADR §2.5/§3-3：无身份即阻断（只读/治理类软提醒放行），
    # 本窗无锚 → 要求在本窗执行 gate，不再借用他窗锚点。
    own_window, own_bucket = _resolve_window_identity(payload)
    if not own_window:
        if _is_soft_allowed_tool(tool_name):
            _soft_warn("no_window_identity", {
                "hint": "hook payload 无窗口身份；桥接层须注入 SIQQIS_HOST_SESSION（ADR-0421 步骤2）",
            })
        _deny("no_window_identity", {
            "hint": "无法解析本窗身份。确认桥接层已注入 SIQQIS_HOST_SESSION，"
                    "并在本窗执行: python scripts/agent/agent_router.py gate",
        })

    # 锚点按本窗 state bucket 定位（与 agent_router/mind_anchor 的 state_session_id 同源）
    picked = _pick_anchor(own_bucket or own_window)
    if picked is None:
        if _is_soft_allowed_tool(tool_name):
            _soft_warn("no_own_anchor", {
                "session_id": own_window,
                "bucket": own_bucket,
                "hint": "本窗无 gate 锚点（不借他窗锚）；先执行 python scripts/agent/agent_router.py gate",
            })
        _deny("no_own_anchor", {
            "session_id": own_window,
            "bucket": own_bucket,
            "hint": "本窗从未 gate（ADR-0421 不再借他窗锚）。请在本窗执行: "
                    "python scripts/agent/agent_router.py gate",
        })
    anchor_age, anchor_sid = picked

    # ADR-0248: Adaptive TTL - extend when session is actively executing tools
    effective_ttl = ANCHOR_MAX_AGE
    consecutive = _get_active_consecutive_tools()
    if consecutive >= ACTIVE_TOOL_THRESHOLD:
        effective_ttl = ACTIVE_TTL

    if anchor_age > effective_ttl:
        # P0-1: TTL 过期 — 只读/治理/门禁类软提醒放行, Write/Edit 仍硬阻断
        if _is_soft_allowed_tool(tool_name):
            _soft_warn("stale_session_anchor", {
                "anchor_age_seconds": int(anchor_age),
                "threshold": effective_ttl,
                "session_id": anchor_sid,
            })
        _deny("stale_session_anchor", {
            "anchor_age_seconds": int(anchor_age),
            "threshold": ANCHOR_MAX_AGE,
            "session_id": anchor_sid,
            "hint": "gate session expired, re-run: python scripts/agent/agent_router.py gate",
        })

    # ── 5. Secondary check: active_snapshot freshness ──
    # Anchor fresh = strong signal; snapshot stale alone should NOT block.
    # Only deny if BOTH anchor aging (>600s) AND snapshot stale.
    snap = snap or _read_snapshot()
    # 2026-08-10: §5 阈值跟随 effective_ttl (原硬编码 600 与放宽后的 TTL 3600
    # 不同步, 导致 600<anchor_age<3600 区间 §4 放行但 §5 拦写操作的行为矛盾)
    if anchor_age > effective_ttl and snap and snap.get("freshness") in ("stale", "epoch_drift"):
        # P0-1 复查 (2026-08-10): stale_snapshot 分支同样走软放行分流,
        # 否则 Read/Edit 会被间歇性全拦 (snapshot 锁冲突时 auto-heal 失败),
        # 重演"读不了文件修不了 hook"死锁。
        if _is_soft_allowed_tool(tool_name):
            _soft_warn("stale_snapshot", {
                "freshness": snap.get("freshness", ""),
                "anchor_age_seconds": int(anchor_age),
            })
        _deny("stale_snapshot", {
            "freshness": snap.get("freshness", ""),
            "anchor_age_seconds": int(anchor_age),
            "hint": "both anchor aging and snapshot stale; re-run gate",
        })

    # ── 6. RCA-020: precompress staleness warning ──
    stale_gz = _find_stale_gz_files()
    if stale_gz:
        _log_event("stale_precompress", {
            "stale_count": len(stale_gz),
            "sample": stale_gz[:3],
        })
        # Allow but inject warning message for the LLM
        result = {
            "permission": "allow",
            "agent_message": (
                f"⚠ PRECOMPRESS STALE: {len(stale_gz)} 个静态源文件的 .gz 过期。"
                f"修改源码后必须先跑 precompress 再验证。\n"
                f"  python human_review/web_ui/scripts/precompress_static_assets.py --all --extra-dir editing_center/static\n"
                f"  示例过期文件: {', '.join(os.path.basename(f) for f in stale_gz[:3])}"
            ),
        }
        sys.stdout.write(json.dumps(result, ensure_ascii=False))
        sys.exit(0)

    _allow("fresh_anchor", {
        "session_id": own_window,
        "bucket": own_bucket or anchor_sid,
        "anchor_age_seconds": int(anchor_age),
    })


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        sys.exit(0)  # fail-open: never crash-block the LLM
