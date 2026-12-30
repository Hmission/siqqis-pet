#!/usr/bin/env python
"""Qoder PreToolUse hook — 心智引导硬阻断 (ADR-0233 · 漏斗记忆 Tier 1 强制).

拦截所有非门禁工具调用，确保 Agent 每轮先执行 §0 心智恢复协议。
AGENTS.md §0 定义了三步显式输出（心智锚点/能力扫描/视野校验），
本 hook 确保三步未完成前无法使用代码工具。

策略:
  1. Gate/Bash 中的 gate 命令 → 始终放行（门禁引导）
  2. search_memory/UpdateMemory/SearchMemory → 放行 + 标记 bootstrap 完成
  3. 其他工具: 检查 mind_bootstrap_state.json 是否新鲜 (<5min)
     a. 新鲜 → 放行
     b. 不新鲜 → 硬阻断 (exit 2)，注入指南针提醒

State 文件: data/session_runtime/{sid}/mind_bootstrap_state.json
置标: 本 hook 在 search_memory 调用时自动写入

逃生口: SIQQIS_SKIP_MIND_BOOTSTRAP=1
"""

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

BASE_DIR = Path(__file__).resolve().parent.parent.parent
# 2026-12-12 收紧：86400(24h) → 300(5min)，对齐 AGENTS.md §3「锚点 TTL 5min · 每轮 gate」。
# 24h 叠加旧的「每次 allow 滑动续期」= 跑一次 gate 全窗无限期免检，§0 三步实质失效；
# 且 gate 命令本身即置标，5min 足够覆盖一轮，超时重跑 gate 即可，不会回到 180s 时代的死锁。
BOOTSTRAP_TTL = 300  # 5min · 契约值（AGENTS.md §3）；由 gate/记忆召回置标续期

# ADR-0292: 文件写入容错 — 原子写 + 重试 + 失败日志
_MAX_WRITE_RETRIES = 3
_WRITE_RETRY_DELAY = 0.1  # 100ms

# 僵尸锁清理阈值（秒）— 超过此时间无活跃进程的锁文件视为僵尸
_ZOMBIE_LOCK_AGE = 30

# 门禁引导工具（始终放行）
_BOOTSTRAP_TOOLS = frozenset({"gate", "agent_router.py"})

# 记忆召回工具（放行 + 标记 bootstrap 完成）
# W8（2026-10-09）Qoder CN 宿主接管：本宿主工具集零命中 search_memory/UpdateMemory
# （运行时 qoder-worker-runtime.obf.mjs 实测 0 处），原解锁动作不可达 → 补 Qoder CN
# 真实存在的知识召回面；跨宿主通用正解见 scripts/governance/mind_anchor.py。
_MEMORY_TOOLS = frozenset({
    "search_memory", "searchmemory", "update_memory", "updatememory",
    "SearchMemory", "UpdateMemory",
    "searchknowledge", "qmind__retrieve", "qmind__read_source",
})

# ADR-0383 C3: 只读工具族（不改变世界）——未 bootstrap 时放行 + 出声留痕。
# 理由：本门禁唯一的解锁动作是调用记忆检索类工具，而**被派出的子代理工具集里
# 没有该动作**（实测三路只读取证子代理共 34 次调用被全量拦死，连读本 hook 自身与
# AGENTS.md 这类“如何解锁”的解释文件也被拦）。只读放行不削弱纪律：
#   • 写/执行族（Write/Edit/Bash/Task/Skill/MCP…）仍硬阻断
#   • gate-guard.py 的 exec_permission 仍要求 route 后才能执行开发动作（双层防护）
_READONLY_TOOLS = frozenset({
    "read", "grep", "glob", "list_dir", "listdir", "search_file", "searchcodebase",
    "searchworkspace", "search_workspace",
    "searchsymbol", "lsp", "getproblems", "webfetch", "fetchrules",
    # 问人通道零副作用：门禁未锚定时仍可升级人工（ADR-0383 D7 不锁死执行体）
    "askuserquestion", "askuserquestionasync",
    # MCP 元工具只取 schema/清单、零副作用；mcp_call 可能执行写工具，绝不放行
    "mcp_get", "mcp_list",
})


def _session_id_with_source(payload: dict | None = None) -> tuple[str, str]:
    """窗口身份 + 来源：priority hook event 会话 id（payload）→ DWS_SESSION（dws）→ unknown。

    2026-09-09 修跨窗漂移：旧实现只看 os.environ，而 hook 由 IDE 进程拉起、**不继承**各窗
    Bash 里设的 DWS_SESSION → 所有窗全落进 `data/session_runtime/unknown/` 共享桶，
    叠加 BOOTSTRAP_TTL=24h 等于“任一窗锚一次，全窗免锚”，§0 硬阻断形同虚设。
    event 里其实带着会话标识（zero-shot-inject 的 marker 实测值就来自它），只是本 hook 未读。
    来源必须外露：dws 回落桶可能被多窗共享，状态不得当凭证用（见 _shared_dws_fallback）。
    """
    if isinstance(payload, dict):
        for key in ("session_id", "sessionId", "conversation_id", "conversationId",
                    "trace_id", "traceId", "turn_id", "turnId"):
            v = payload.get(key)
            if isinstance(v, str) and v.strip():
                return v.strip(), "payload"
        meta = payload.get("meta") or payload.get("context") or {}
        if isinstance(meta, dict):
            for key in ("session_id", "sessionId", "conversation_id", "trace_id"):
                v = meta.get(key)
                if isinstance(v, str) and v.strip():
                    return v.strip(), "payload"
    env = os.environ.get("DWS_SESSION")
    if env and env.strip():
        return env.strip(), "dws"
    return "unknown", "unknown"


def _session_id(payload: dict | None = None) -> str:
    return _session_id_with_source(payload)[0]


def _shared_dws_fallback(sid: str, source: str) -> bool:
    """无 payload 身份、回落 DWS 且桶多窗共享 → 该桶状态不得当凭证（2026-12-07 缺口闭合）。

    任一窗 gate 刷新/别名写入即可让全窗无 sid 调用按“已锚”放行，正是“窗口互相代做锚点”。
    判定失败按共享处理（凭证语义 fail-closed），宁可放行+审计也不借共享凭证。
    """
    if source != "dws" or not sid or sid == "unknown":
        return False
    try:
        if str(BASE_DIR) not in sys.path:
            sys.path.insert(0, str(BASE_DIR))
        from scripts.agent.host_window import bucket_is_shared

        return bool(bucket_is_shared(sid))
    except Exception:
        return True


def _state_path(sid: str) -> Path:
    return BASE_DIR / "data" / "session_runtime" / sid / "mind_bootstrap_state.json"


def _state_session_id(payload: dict | None = None) -> str:
    """本窗状态桶（ADR-0421：只有 host；解析失败返回 ""，不回退 raw sid/DWS/unknown）。"""
    try:
        if str(BASE_DIR) not in sys.path:
            sys.path.insert(0, str(BASE_DIR))
        from scripts.agent.host_window import state_session_id

        bucket = state_session_id(payload)
        if bucket:
            return bucket
    except Exception:
        pass
    return ""


def _record_decision(payload: dict | None, decision: str, reason: str,
                     tool_name: str | None = None) -> None:
    """W2a：记录钩子决策；失败不影响门禁。"""
    try:
        if str(BASE_DIR) not in sys.path:
            sys.path.insert(0, str(BASE_DIR))
        from scripts.agent.host_window import resolve_identity
        from scripts.governance.hook_decision_log import record

        event_payload = payload if isinstance(payload, dict) else None
        ident = resolve_identity(event_payload)
        record(
            hook="mind-bootstrap-guard",
            event="PreToolUse",
            tool=tool_name or "unknown",
            decision=decision,
            reason=reason,
            session=_session_id(event_payload),
            bucket=ident.get("bucket_id"),
            source=ident.get("source"),
        )
    except BaseException:
        pass


def _safe_write_json(path: Path, data: dict) -> bool:
    """ADR-0292: 原子写入 JSON (temp + rename)，带重试。返回是否成功。"""
    import tempfile
    for attempt in range(_MAX_WRITE_RETRIES):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            # 原子写: 先写临时文件，再 rename（同文件系统原子操作）
            tmp_path = path.with_suffix(path.suffix + '.tmp')
            tmp_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            tmp_path.replace(path)
            return True
        except (OSError, PermissionError) as e:
            if attempt < _MAX_WRITE_RETRIES - 1:
                time.sleep(_WRITE_RETRY_DELAY * (attempt + 1))
            else:
                try:
                    sys.stderr.write(
                        f"[mind-bootstrap-guard] WARNING: 状态文件写入失败 "
                        f"(attempt {attempt+1}/{_MAX_WRITE_RETRIES}): {e}\n"
                    )
                except Exception:
                    pass
                return False
        except Exception:
            return False
    return False


def _clean_zombie_locks() -> None:
    """ADR-0292: 清理僵尸文件锁（>30s 无活跃进程）。

    覆盖 data/.locks 与 logs/ 两处（logs/session_mind_events.jsonl.lock 等高频写锁
    也在清理范围，否则正常释放后的空锁/死 PID 残留会长期滞留）。
    """
    lock_dirs = [BASE_DIR / "data" / ".locks", BASE_DIR / "logs"]
    now = time.time()
    try:
        for locks_dir in lock_dirs:
            if not locks_dir.exists():
                continue
            for lock_file in locks_dir.glob("*.lock"):
                try:
                    mtime = lock_file.stat().st_mtime
                    if now - mtime > _ZOMBIE_LOCK_AGE:
                        lock_file.unlink(missing_ok=True)
                except OSError:
                    pass
    except Exception:
        pass


def _load_state(path: Path) -> dict:
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if time.time() - data.get("ts", 0) < BOOTSTRAP_TTL:
                return data
    except Exception:
        pass
    return {"bootstrapped": False, "ts": 0}


def _audit_unknown_identity(tool_name: str, reason: str = "hook_event_missing_session_id") -> None:
    """拿不到窗身份时出声留痕（不静默失效）：logs/mind_bootstrap_identity_gap.jsonl。"""
    import datetime as _d

    try:
        log = BASE_DIR / "logs" / "mind_bootstrap_identity_gap.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": _d.datetime.now(_d.timezone.utc).isoformat().replace("+00:00", "Z"),
                "tool": tool_name[:60],
                "reason": reason,
                "action": "pass_without_shared_credential",
            }, ensure_ascii=False) + "\n")
    except Exception:
        pass  # 审计自身不得变成阻断源


def _audit_readonly_pass(tool_name: str, sid: str) -> None:
    """ADR-0383 C3：只读放行也必须留痕（没异常≠没记录），供审计与后续收紧。"""
    import datetime as _d

    try:
        log = BASE_DIR / "logs" / "mind_bootstrap_readonly_pass.jsonl"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({
                "ts": _d.datetime.now(_d.timezone.utc).isoformat().replace("+00:00", "Z"),
                "tool": tool_name[:60],
                "session_id": sid[:64],
                "reason": "readonly_tool_without_bootstrap",
                "action": "pass_readonly_and_log",
            }, ensure_ascii=False) + "\n")
    except Exception:
        pass  # 审计自身不得变成阻断源


def _is_readonly_tool(tool_name: str) -> bool:
    """按工具名精确集合判定（不做子串包含，避免误放写类工具）。"""
    return (tool_name or "").strip().lower() in _READONLY_TOOLS


def _mark_bootstrapped(path: Path) -> None:
    """ADR-0292: 原子写入 bootstrap 状态，失败时记录 warning。"""
    ok = _safe_write_json(path, {
        "bootstrapped": True,
        "ts": time.time(),
        "source": "search_memory",
    })
    if not ok:
        try:
            sys.stderr.write(
                "[mind-bootstrap-guard] WARNING: bootstrap 状态写入失败，"
                "下次调用可能仍需重新引导\n"
            )
        except Exception:
            pass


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


def _extract_command(payload: dict) -> str:
    """Extract Bash command from payload."""
    for k in ("command", "cmd"):
        v = payload.get(k)
        if isinstance(v, str):
            return v
    for field in ("tool_input", "toolInput", "input", "arguments"):
        nested = payload.get(field)
        if isinstance(nested, dict):
            for k in ("command", "cmd"):
                v = nested.get(k)
                if isinstance(v, str):
                    return v
        elif isinstance(nested, str):
            return nested
    return ""


def _is_gate_command(tool_name: str, command: str) -> bool:
    if not tool_name or "Bash" not in tool_name:
        return False
    return "agent_router.py" in command and "gate" in command


# §0 解锁器 argv 白名单（GT05：按可执行 argv 形态判定，不按词）。
# 文档指定的 agent 侧解锁口若被本守卫拦截，"锚点未落盘→拒绝执行→无法运行锚点器"
# 就是死锁（2026-12-07 实测：mind_anchor rc=0 却仍锁死，补救命令自身被拦）。
# guard_refresh 永不入白名单：它会无条件把任意桶置 bootstrapped=True（万能钥匙），
# 只允许宿主侧/人工执行。
_REMEDY_EXES = frozenset({"python", "python3", "py", "python.exe", "python3.exe", "py.exe"})
# 解锁口 + 只读侦察 CLI：锚点过期时 CP-042 会要求先跑 KG 侦察，若这些命令也被本门拦就成死锁。
_REMEDY_SCRIPT_RELS = (
    "scripts/governance/mind_anchor.py",
    "kg_wenpu.py",
    "scripts/search/kg_query.py",
    "scripts/search/knowledge_graph_query.py",
    "scripts/search/project_search.py",
    "scripts/agent/cognitive_map.py",
)
_SHELL_METACHARS = (";", "&", "|", ">", "<", "`", "$(", "\n", "\r")


def _is_remedy_command(tool_name: str, command: str) -> bool:
    if not tool_name or "Bash" not in tool_name or not command:
        return False
    if any(tok in command for tok in _SHELL_METACHARS):
        return False
    try:
        import shlex
        tokens = shlex.split(command, posix=True)
    except ValueError:
        return False
    i = 0
    while i < len(tokens) and "=" in tokens[i]:
        name = tokens[i].partition("=")[0]
        if not name or not name[:1].isalpha() or not name.replace("_", "").isalnum():
            break
        i += 1
    tokens = tokens[i:]
    if len(tokens) < 2:
        return False
    exe = tokens[0].replace("\\", "/").rsplit("/", 1)[-1].lower()
    if exe not in _REMEDY_EXES:
        return False
    script = tokens[1].replace("\\", "/")
    if script.startswith("./"):
        script = script[2:]
    if script in _REMEDY_SCRIPT_RELS:
        return True
    try:
        resolved = Path(tokens[1]).resolve()
        return any(resolved == (BASE_DIR / rel).resolve() for rel in _REMEDY_SCRIPT_RELS)
    except Exception:
        return False


def main() -> None:
    if os.environ.get("SIQQIS_SKIP_MIND_BOOTSTRAP") == "1":
        try:
            if str(BASE_DIR) not in sys.path:
                sys.path.insert(0, str(BASE_DIR))
            from scripts.governance.escape_audit import record_escape
            record_escape(guard="mind-bootstrap-guard", channel="env:SIQQIS_SKIP_MIND_BOOTSTRAP",
                          session=os.environ.get("DWS_SESSION"))
        except BaseException:
            pass
        _record_decision(None, "allow", "env_escape")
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
    command = _extract_command(payload)

    # W0：借工具调用钩子的父进程动态登记窗口身份（SessionStart 父进程可能不重合）
    try:
        if str(BASE_DIR) not in sys.path:
            sys.path.insert(0, str(BASE_DIR))
        from scripts.agent.host_window import identity_hint, register_window, resolve_identity

        register_window(payload)
        _hint = identity_hint(payload)
        if _hint:
            _ident = resolve_identity(payload)
            _marker = (BASE_DIR / "data" / "session_runtime" /
                       str(_ident.get("bucket_id") or "unknown") / ".identity_hint_shown")
            if not _marker.exists():
                _marker.parent.mkdir(parents=True, exist_ok=True)
                _marker.write_text(_hint, encoding="utf-8")
                sys.stderr.write(_hint + "\n")
    except Exception:
        pass

    # ── 2. Gate 命令 → 按本窗写报到凭证，再放行 ──
    # ADR-0421：报到凭证必须落在本窗身份目录。agent_router.py gate 是 CLI、拿不到窗口身份，
    # 它写进 DWS 桶的凭证会变成「任一窗报到、全桶免检」。hook 手里有 payload.session_id，
    # 由 hook 写才是真源；gate 仍照常放行（门禁引导不变）。
    if _is_gate_command(tool_name, command):
        sid_gate = _state_session_id(payload)
        if sid_gate:
            _mark_bootstrapped(_state_path(sid_gate))
        _record_decision(payload, "allow", "gate_passthrough", tool_name)
        sys.exit(0)

    # ── 2.5 §0 解锁器（mind_anchor）→ argv 形态放行 + 留痕 ──
    if _is_remedy_command(tool_name, command):
        _record_decision(payload, "allow", "remedy_passthrough", tool_name)
        sys.exit(0)

    # ── 3. 记忆召回工具 → 放行 + 标记 bootstrap ──
    tool_lower = tool_name.lower()
    sid, sid_source = _session_id_with_source(payload)
    state_sid = _state_session_id(payload)

    # ── 2.9 无 payload 身份、回落共享桶 → 不得借共享凭证（放行+审计）──
    if _shared_dws_fallback(sid, sid_source):
        _audit_unknown_identity(tool_name, reason="shared_dws_no_payload_identity")
        _record_decision(payload, "allow", "shared_dws_no_payload_identity", tool_name)
        sys.exit(0)

    for mt in _MEMORY_TOOLS:
        if mt.lower() in tool_lower:
            if state_sid:
                _mark_bootstrapped(_state_path(state_sid))
            _record_decision(payload, "allow", "memory_recall", tool_name)
            sys.exit(0)

    # ── ADR-0292: 僵尸锁清理 ──
    _clean_zombie_locks()

    # ── 4. 检查 bootstrap 状态 ──
    if sid == "unknown":
        # 身份缺失时不得沿用共享桶凭证放行（那正是“窗口之间互相代做锚点”的路径），
        # 也不可硬阻断（会把无 id 宿主锁死），故放行 + 出声留痕，供审计与后续收紧。
        _audit_unknown_identity(tool_name)
        _record_decision(payload, "allow", "unknown_identity", tool_name)
        sys.exit(0)
    if not state_sid:
        # 解析不出窗口状态根（无 payload 身份）→ 沿用 U4 口径放行+留痕：
        # 不得用共享桶状态当凭证，也不得因身份缺失把宿主锁死。
        _audit_unknown_identity(tool_name, reason="no_state_bucket")
        _record_decision(payload, "allow", "unknown_identity", tool_name)
        sys.exit(0)
    sp = _state_path(state_sid)
    state = _load_state(sp)

    if state.get("bootstrapped"):
        # 2026-12-12 收紧：此处不再滑动续期。
        # 旧实现每次工具调用都把 ts 刷成 now 并写回 → 状态永不老化，「一次置标、终身免检」，
        # 与 AGENTS.md §3 的 5min 锚点直接冲突，也让 §0 三步只在首次调用被校验。
        # 状态只在 gate 命令 / 记忆召回 / mind_anchor 时置标，其余放行一律不续命。
        _record_decision(payload, "allow", "bootstrapped", tool_name)
        sys.exit(0)

    # ── 4.5 ADR-0383 C3: 只读工具族放行 + 出声留痕 ──
    # 被派出的子代理拿不到记忆检索工具，若连只读都拦，则它连“如何解锁”的
    # 解释文件（AGENTS.md / config/siqqis_core_mind_bootstrap.md / 本 hook）也读不到，
    # 形成鸡生蛋死锁（实测：三路取证子代理 34 次调用全灭，20 个执行体身份永无锚点）。
    if _is_readonly_tool(tool_name):
        _audit_readonly_pass(tool_name, sid)
        _record_decision(payload, "allow", "readonly", tool_name)
        sys.exit(0)

    # ── 5. 未 bootstrap → 硬阻断（W2c：warn/shadow 可软化） ──
    try:
        if str(BASE_DIR) not in sys.path:
            sys.path.insert(0, str(BASE_DIR))
        from scripts.agent.host_window import resolve_identity as _resolve_identity
        from scripts.governance.hook_mode import allow_if_soft

        _bucket = _resolve_identity(payload).get("bucket_id")
        if allow_if_soft("mind-bootstrap-guard", "not_bootstrapped", payload,
                         tool=tool_name, session=sid, bucket=_bucket):
            sys.exit(0)
    except BaseException:
        pass
    sys.path.insert(0, str(BASE_DIR))
    from scripts.hooks.compass import format_compass_point, write_compass_to_stderr

    note = format_compass_point(
        note_id="CP-041",
        location="§0 心智恢复协议未执行 — 禁止使用写/执行类工具",
        navigation="最快恢复（已证可用）: 重跑 python scripts/agent/agent_router.py gate —— 始终放行并为本窗续写 5min 锚点。\n"
                   "只读侦察 CLI（kg_wenpu / kg_query / project_search / cognitive_map）与只读工具已放行，不必等锚点落盘。\n"
                   "完整 §0 三步（落盘可选）:\n"
                   "  🧭 心智锚点：我们在做什么？基准？方法论？\n"
                   "  🔭 能力扫描：星图/洋葱KG/6D/专工/9D记忆 → 哪些用？\n"
                   "  🦅 视野校验：管中窥豹？更大上下文？边界声明。\n"
                   "  然后调记忆检索类工具召回历史记忆（有该工具的宿主自动解锁）；\n"
                   "  无记忆检索工具的宿主（Qoder CN 等）可写出三步后落盘:\n"
                   "    python scripts/governance/mind_anchor.py --task .. --baseline .. "
                   "--method .. --scan .. --vision ..\n"
                   "  （五要素缺一即拒；身份解析序：--session > env SIQQIS_HOST_SESSION > 窗口身份桥 _window_map，"
                   "解析失败即退出不落盘。"
                   "gate 输出的 session_id 可能是共享 DWS 桶，非窗口身份，勿直接当 --session）\n"
                   "  【ADR-0383 C3】只读工具（Read/Grep/Glob/list_dir/SearchCodebase…）已放行；\n"
                   "  若你是被派出的子代理且工具集里没有记忆检索动作：请先把只读取证结果交回主会话，\n"
                   "  由主会话代为召回后再接手写/执行；不得试图绕过本门禁。",
        deep_dive=[
            "AGENTS.md §0 心智恢复协议",
            "config/siqqis_core_mind_bootstrap.md",
            ".qoder/hooks/mind-bootstrap-guard.py",
            "docs/adr/ADR-0383_GUARD_STATE_PERSISTENCE_EVAL_TRISTATE_AND_PITFALL_SSOT_LONGCHAIN_FIX.md",
            "逃生口: SIQQIS_SKIP_MIND_BOOTSTRAP=1（仅宿主进程环境可设；代理命令行内设置无效，hook 不继承）",
        ],
    )
    write_compass_to_stderr(note)
    _record_decision(payload, "deny", "not_bootstrapped", tool_name)
    sys.exit(2)


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        sys.exit(0)  # fail-open
