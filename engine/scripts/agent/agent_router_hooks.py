"""
智能体路由器 — Return 钩子注册表（两阶段架构）。

Phase 1 (BLOCKING): 状态回归必需钩子，同步串行，≤5s/hook，≤15s total。
Phase 2 (DEFERRED): 质量检查钩子 + 增强钩子，后台子进程异步执行，不阻塞 return。

钩子签名：def hook(ctx: dict) -> dict | None
  ctx 包含：agent_id, status, source, trace, changed_files, base_hash,
           duration, trace_id, state(只读快照)
  返回：dict（合并到 result 输出）或 None（无额外输出）

使用方式：
  from scripts.agent.agent_router_hooks import register_return_hook
  register_return_hook("my_hook", my_hook_fn)
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

logger = logging.getLogger(__name__)

_BASE = Path(__file__).resolve().parent.parent.parent
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
if str(_BASE) not in sys.path:
    sys.path.insert(0, str(_BASE))
from scripts.agent.import_path_guard import sanitize_project_imports

sanitize_project_imports(_BASE)
from scripts.agent.agent_router_command_helpers import resolve_return_validation_status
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

_RETURN_HOOKS: list[tuple[str, callable]] = []

# 2026-10-04 编剧小组：新增域内硬闸（仅编剧链双条件命中；非编剧域零影响）
BLOCKING_HOOKS = frozenset({"checkpoint", "validation", "gov_db_write", "framework_usage", "bianju_chain_gate"})
DEFERRED_HOOKS = frozenset(
    {
        "auto_test",
        "feedback_persist",
        "capability_scan",
        "global_retro_collect",
        "thinking_chain_audit",
        "cursor_monitor",
        "four_leadership_inspection",  # ADR-0384 E6：獬豸四引领督查（后台异步，不阻 return）
        "body_sense_refresh",
    }
)
DEFERRED_RESULTS_DIR = _BASE / "data" / "debug_snapshots" / "deferred"

__siqqis_core_manifest__ = {
    "dimension": "self_programming",
    "capabilities": [
        {
            "id": "return_hook_framework",
            "type": "class",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "scripts/agent/agent_router_hooks.py"},
            "upstream": ["scripts/agent/agent_router_commands.py"],
            "downstream": ["data/debug_snapshots/default/last_hook_results.json"],
        },
        {
            "id": "capability_scan_hook",
            "type": "function",
            "tier": "auxiliary",
            "health_probe": {"method": "file_exists", "target": "config/capability_manifest.json"},
            "upstream": ["scripts/agent/capability_scanner.py"],
            "downstream": ["config/capability_manifest.json"],
        },
        {
            "id": "task_acceptance_contract_hook",
            "type": "function",
            "tier": "core",
            "health_probe": {"method": "file_exists", "target": "scripts/agent/continuity_contract.py"},
            "upstream": ["scripts/agent/agent_router_route_support.py"],
            "downstream": ["data/debug_snapshots/default/last_hook_results.json"],
        },
    ],
}


def register_return_hook(name: str, hook_fn) -> None:
    """注册一个 return 钩子。name 用于日志和结果字段命名。"""
    _RETURN_HOOKS.append((name, hook_fn))
    logger.debug("Return hook registered: %s", name)


def _deferred_result_path(session_id: str | None) -> Path:
    sid = str(session_id or "unknown").strip() or "unknown"
    return DEFERRED_RESULTS_DIR / f"{sid}.json"


def _build_deferred_subprocess_command(ctx_path: str) -> list[str]:
    """Run deferred hooks via module import to keep one shared hook registry."""
    return [
        sys.executable,
        "-c",
        "import sys; from scripts.agent.agent_router_hooks import _run_deferred_main; _run_deferred_main(sys.argv[1])",
        ctx_path,
    ]


def _run_one_hook(name: str, hook_fn, ctx: dict, timeout: int) -> tuple[str, dict | None]:
    """执行单个钩子，返回 (name, result_dict|None)。"""
    import concurrent.futures

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(hook_fn, ctx)
            result = future.result(timeout=timeout)
        return (name, result if isinstance(result, dict) else None)
    except concurrent.futures.TimeoutError:
        logger.warning("Return hook '%s' timed out after %ds", name, timeout)
        return (name, {"error": f"timeout after {timeout}s"})
    except BaseException as e:  # background hook must not terminate the whole deferred chain
        error = f"{type(e).__name__}: {e}".rstrip()
        logger.warning("Return hook '%s' failed: %s", name, error)
        return (name, {"error": error})


def run_return_hooks(ctx: dict, per_hook_timeout: int = 5, total_timeout: int = 15) -> dict:
    """Phase 1: 仅执行 BLOCKING 钩子（状态回归必需），≤15s total。
    DEFERRED + ENHANCEMENT 钩子由 spawn_deferred_hooks 在后台子进程执行。
    """
    extras: dict = {}
    start = time.monotonic()
    blocking = [(n, f) for n, f in _RETURN_HOOKS if n in BLOCKING_HOOKS]

    for name, hook_fn in blocking:
        if time.monotonic() - start > total_timeout:
            logger.warning("Blocking hooks total timeout (%ds) exceeded", total_timeout)
            extras["_timeout"] = f"blocking timeout {total_timeout}s exceeded"
            break
        ctx["hook_results"] = extras
        _, res = _run_one_hook(name, hook_fn, ctx, per_hook_timeout)
        if res is not None:
            extras[name] = res

    return extras


def spawn_deferred_hooks(ctx: dict) -> None:
    """Phase 2: 在后台子进程执行 DEFERRED + ENHANCEMENT 钩子，不阻塞 return。
    结果写入 DEFERRED_RESULT_PATH，下次 gate 时由感知层读取。
    """
    import tempfile

    try:
        ctx_safe = {k: v for k, v in ctx.items() if k != "hook_results"}
        if not ctx_safe.get("session_id"):
            try:
                from scripts.agent.agent_router_state import get_session_id

                ctx_safe["session_id"] = get_session_id()
            except Exception:
                pass
        fd = tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".json",
            dir=str(_BASE / "data"),
            delete=False,
            prefix="_hook_ctx_",
            encoding="utf-8",
        )
        json.dump(ctx_safe, fd, ensure_ascii=False, default=str)
        fd.close()
        subprocess.Popen(
            _build_deferred_subprocess_command(fd.name),
            cwd=str(_BASE),
            creationflags=_NO_WINDOW,
            close_fds=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception as e:
        logger.warning("spawn_deferred_hooks failed: %s", e)


def _write_deferred_result(
    ctx: dict,
    results: dict,
    *,
    status: str,
    current_hook: str | None = None,
) -> Path:
    """Persist progress after every hook so a later crash cannot erase the evidence trail."""
    result_path = _deferred_result_path(ctx.get("session_id"))
    result_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "status": status,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "completed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()) if status == "completed" else None,
        "session_id": ctx.get("session_id"),
        "agent_id": ctx.get("agent_id"),
        "trace_id": ctx.get("trace_id"),
        "current_hook": current_hook,
        "results": results,
    }
    result_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    return result_path


def _run_deferred_main(ctx_path: str) -> None:
    """后台子进程入口：执行 DEFERRED + ENHANCEMENT 钩子 + 治理执行，写结果到磁盘。"""
    import os

    ctx_file = Path(ctx_path)
    try:
        ctx = json.loads(ctx_file.read_text(encoding="utf-8"))
    finally:
        try:
            os.unlink(ctx_file)
        except OSError:
            pass

    try:
        from utils.env_bootstrap import bootstrap

        bootstrap()
    except Exception:
        pass
    import scripts.hooks  # noqa: F401 — triggers hook registration

    deferred = [(n, f) for n, f in _RETURN_HOOKS if n not in BLOCKING_HOOKS]
    deferred.sort(key=lambda item: 0 if item[0] == "framework_usage" else 1)
    results: dict = {}
    _write_deferred_result(ctx, results, status="running")
    for name, hook_fn in deferred:
        timeout = 60 if name in DEFERRED_HOOKS else 10
        ctx["hook_results"] = results
        _write_deferred_result(ctx, results, status="running", current_hook=name)
        _, res = _run_one_hook(name, hook_fn, ctx, timeout)
        if res is not None:
            results[name] = res
        _write_deferred_result(ctx, results, status="running", current_hook=name)

    # 治理执行（从 cmd_return 移入后台）
    gov_result = _run_deferred_governance(ctx)
    if gov_result:
        results["governance"] = gov_result

    _write_deferred_result(ctx, results, status="completed")


def _run_deferred_governance(ctx: dict) -> dict | None:
    """后台执行治理：auto_governance_execute + try_programmatic_governance。
    结果写入 deferred result 文件，由下次 gate 读取并处理 governance_pending。
    不直接写 state 文件，避免和主进程竞争。
    """
    if not ctx.get("has_governance") or not ctx.get("governance_hints"):
        return None

    try:
        from scripts.agent.agent_router_governance_helpers import (
            auto_governance_execute,
            try_programmatic_governance,
        )

        hints = ctx["governance_hints"]
        session_info = ctx.get("session_info") or {}
        auto_hints = hints.get("auto", {})
        manual_hints = hints.get("manual", {})

        gov_log = auto_governance_execute(auto_hints, session_info)

        d_fmt_list = auto_hints.get("d_format_check") or []
        if not isinstance(d_fmt_list, list):
            d_fmt_list = [d_fmt_list] if d_fmt_list else []

        moe_cleared = try_programmatic_governance(
            d_fmt_list,
            session_info.get("needs_archive", False),
            manual_hints.get("large_file_count", 0) or 0,
        )

        required = []
        if d_fmt_list and not moe_cleared.get("d_format_cleared", True):
            required.append("lao-gui")
        if session_info.get("needs_archive") and not moe_cleared.get("needs_archive_cleared", True):
            required.append("lao-gui")

        return {
            "auto_governance": gov_log,
            "moe_cleared": moe_cleared,
            "governance_required": list(dict.fromkeys(required)) if required else [],
        }
    except Exception as e:
        logger.warning("Deferred governance failed: %s", e)
        return {"error": str(e)}


def read_deferred_results(session_id: str | None = None) -> dict | None:
    """读取并清除上一轮 deferred hooks 的执行结果。gate 调用此函数感知后台结果。"""
    result_path = _deferred_result_path(session_id)
    if not result_path.exists():
        return None
    try:
        data = json.loads(result_path.read_text(encoding="utf-8"))
        result_path.unlink(missing_ok=True)
        return data
    except Exception:
        return None


def list_hooks() -> list[str]:
    """列出已注册钩子名称（调试用）。"""
    return [name for name, _ in _RETURN_HOOKS]


# ─── M1: 七域快检 return hook ──────────────────────────


def _meta_governance_hook(ctx: dict) -> dict | None:
    """M1: 每次return时自动执行七域快检（<10ms，纯文件读取）。"""
    try:
        from scripts.governance.meta_governance import quick_seven_domain_check

        result = quick_seven_domain_check()
        if result.get("needs_attention"):
            return {
                "seven_domain": result["health"],
                "attention": result["needs_attention"],
            }
        return {"seven_domain": result["health"]}
    except Exception:
        return None


register_return_hook("meta_governance", _meta_governance_hook)


# ─── GIT: 自动提交提醒 hook ──────────────────────────


def _git_commit_reminder_hook(ctx: dict) -> dict | None:
    """GIT: 检查是否有未提交的变更并提醒（不自动提交，留给Opus决策）。"""
    try:
        import subprocess, sys
        from pathlib import Path

        base = Path(__file__).resolve().parent.parent.parent
        _cflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        r = subprocess.run(
            ["git", "status", "--porcelain"],
            capture_output=True,
            text=True,
            cwd=str(base),
            timeout=10,
            creationflags=_cflags, encoding="utf-8", errors="replace",
        )
        if r.returncode == 0 and (r.stdout or "").strip():
            # 勿对整段 stdout strip：会吃掉首行 " M path" 的前导空格，路径解析错位。
            lines = [l for l in (r.stdout or "").splitlines() if l.strip()]
            significant = []
            for l in lines:
                rel = l[3:].strip().strip('"') if len(l) > 3 else ""
                if " -> " in rel:
                    rel = rel.split(" -> ", 1)[1].strip()
                norm = rel.replace("\\", "/")
                if norm.startswith("data/"):
                    continue
                if any(skip in l for skip in ["data/session/", "data/debug_snapshots/", ".tmp_", "output/", "logs/"]):
                    continue
                significant.append(l)
            if significant:
                return {
                    "uncommitted": len(significant),
                    "hint": f"有{len(significant)}个变更未提交，建议尽快提交",
                }
        return None
    except Exception:
        return None


register_return_hook("git_reminder", _git_commit_reminder_hook)


# ─── 短记忆归档检查 hook ──────────────────────────


def _session_archive_check_hook(ctx: dict) -> dict | None:
    """每次 return 时检查当日短记忆文件行数，超 200 行则提醒归档。"""
    try:
        from datetime import date
        from scripts.agent.agent_router_state import get_cursor_session_file

        session_file = get_cursor_session_file(current_date=date.today().isoformat())
        if not session_file.exists():
            return None
        with open(session_file, encoding="utf-8") as f:
            lines = sum(1 for _ in f)
        if lines > 200:
            from scripts.agent.agent_inbox_utils import write_message

            write_message(
                source="session_archive_check",
                title="短记忆建议归档",
                body=f"短记忆 {session_file.name} 已达 {lines} 行，建议归档",
                priority="normal",
                dedup_key="session_archive_check",
            )
            return {"session_lines": lines, "hint": "建议归档"}
        return None
    except Exception:
        return None


register_return_hook("session_archive_check", _session_archive_check_hook)


# ── Wave 52: 能力扫描钩子 —— return 时对变更文件做增量 manifest 扫描 ──


def _capability_scan_hook(ctx: dict) -> dict | None:
    """当 return 携带 changed_files 时，增量扫描变更文件中的 __siqqis_core_manifest__ 声明。"""
    changed = ctx.get("changed_files", [])
    py_files = [f for f in changed if f.endswith(".py")]
    if not py_files:
        return None
    try:
        from scripts.agent.capability_scanner import scan_incremental, build_manifest, save_manifest, MANIFEST_PATH
        import json

        # 增量扫描变更的 .py 文件
        new_results = scan_incremental(py_files)
        if not new_results:
            return {"capability_scan": "no_manifests_found", "files_scanned": len(py_files)}

        # 加载现有 manifest 并合并
        existing = {}
        if MANIFEST_PATH.exists():
            with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
                existing = json.load(f)

        # 移除旧文件的声明
        for dim_data in existing.get("dimensions", {}).values():
            caps = dim_data.get("capabilities", [])
            dim_data["capabilities"] = [c for c in caps if c.get("file") not in new_results]

        # 全量重建 manifest（增量合并太复杂，直接重建）
        from scripts.agent.capability_scanner import scan_all

        all_results = scan_all()
        manifest = build_manifest(all_results)
        save_manifest(manifest)

        return {
            "capability_scan": "updated",
            "new_manifests": len(new_results),
            "total_dimensions": len(manifest.get("dimensions", {})),
        }
    except Exception as e:
        logger.debug("capability_scan_hook error: %s", e)
        return {"capability_scan": "error", "detail": str(e)[:100]}


register_return_hook("capability_scan", _capability_scan_hook)


# ─── 短记忆 SSOT 投影 hook（从 chain_log 投影，不独立构造）────────────────────


def _format_execution_stability_memory_suffix(entry: dict) -> str:
    extra = entry.get("extra") or {}
    if not isinstance(extra, dict):
        return ""
    packet = extra.get("execution_stability_packet") or {}
    if not isinstance(packet, dict) or not packet:
        return ""

    permission = str(packet.get("exec_permission", "") or "").strip()
    mirror = str(packet.get("selected_mirror", "") or "").strip()
    risks = list(packet.get("top_risk_labels") or packet.get("top_risks") or [])
    locks = packet.get("locks") or {}
    active_locks = [name for name in ("confirm", "drift", "sovereignty") if locks.get(name)]

    parts = []
    if permission:
        parts.append(permission)
    if active_locks:
        parts.append("+".join(active_locks))
    if mirror:
        mirror_short = mirror.replace("mirror_", "").replace("_cn", "").replace("_ccn", "")
        parts.append(mirror_short)
    elif risks:
        risk = str(risks[0]).strip()
        if risk:
            parts.append(risk[:12])

    return f" [稳:{'/'.join(parts[:3])}]" if parts else ""


def _format_context_gain_memory_suffix(entry: dict) -> str:
    """从 chain_log entry.extra.context_gain_notes 生成短记忆摘要尾缀（与稳态尾缀可叠加）。"""
    extra = entry.get("extra")
    if not isinstance(extra, dict):
        return ""
    raw = extra.get("context_gain_notes")
    if raw is None or raw == "" or raw == []:
        return ""
    if isinstance(raw, (list, tuple)):
        parts = [str(x).strip() for x in raw[:3] if str(x).strip()]
        text = "·".join(parts) if parts else ""
    else:
        text = str(raw).strip()
    if not text:
        return ""
    text = text.replace("|", " ").replace("\n", " ")
    max_len = 12
    if len(text) > max_len:
        text = text[: max_len - 1] + "…"
    return f" [增:{text}]"


def _session_memory_write_hook(ctx: dict) -> dict | None:
    """从 chain_log 刚写入的条目投影到 session memory 表格行（SSOT，9D S6.7）。"""
    try:
        from datetime import date
        from pathlib import Path

        from scripts.agent.chain_logger import read_trace
        from scripts.agent.agent_router_state import (
            get_cursor_session_file,
            get_session_memory_file,
        )

        base = Path(__file__).resolve().parent.parent.parent
        trace_id = (ctx.get("trace_id") or "unknown")[:8]
        chain_log_path = base / "data" / "chain_logs" / f"{trace_id}.jsonl"
        if not chain_log_path.exists():
            return None
        entries = read_trace(trace_id, last_n=1)
        if not entries:
            return None
        entry = entries[-1]
        session_id = str(entry.get("session_id") or ctx.get("session_id") or "unknown").strip() or "unknown"
        session_file = get_session_memory_file(session_id=session_id, current_date=date.today().isoformat())
        cursor_session_file = get_cursor_session_file(current_date=date.today().isoformat())
        agent_id = entry.get("agent_id", "unknown")
        status = entry.get("status", "?")
        status_icon = {"success": "✅", "failed": "⚠️", "partial": "⚠️", "cancelled": "⚠️", "force_returned": "⚠️"}.get(
            status, "❓"
        )
        base_summary = (entry.get("summary") or "").strip() or f"{trace_id} auto-log"
        stability_suffix = _format_execution_stability_memory_suffix(entry)
        gain_suffix = _format_context_gain_memory_suffix(entry)
        combined_suffix = f"{stability_suffix or ''}{gain_suffix or ''}"
        summary_budget = 24
        if combined_suffix:
            base_budget = max(6, summary_budget - len(combined_suffix))
            if len(base_summary) > base_budget:
                base_summary = base_summary[:base_budget]
            summary = f"{base_summary}{combined_suffix}"
        else:
            summary = base_summary[:summary_budget]
        files = entry.get("files_touched") or []
        files_str = files[0] if files else "-"
        if len(files) > 1:
            files_str = f"{files_str} +{len(files)-1}"
        ts = entry.get("ts", "")
        try:
            from datetime import datetime, timezone

            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            now_str = dt.strftime("%H:%M")
        except Exception:
            now_str = __import__("datetime").datetime.now().strftime("%H:%M")

        def _ensure_header(target_file: Path, include_session_meta: bool) -> None:
            if target_file.exists():
                return
            header = "---\n"
            if include_session_meta:
                header += f"session_id: {session_id}\n"
                header += f"trace_id: {trace_id}\n"
            header += "type: session-memory\n"
            header += "status: active\n"
            header += "---\n\n"
            header += "<!-- D-FORMAT:v2 -->\n"
            header += f"# {date.today().isoformat()} 会话短记忆\n\n"
            header += "|时间|任务摘要|智能体|状态|主要文件|\n|---|---|---|---|---|\n"
            target_file.parent.mkdir(parents=True, exist_ok=True)
            target_file.write_text(header, encoding="utf-8")

        _ensure_header(session_file, include_session_meta=True)
        _ensure_header(cursor_session_file, include_session_meta=False)

        memory_event_id = entry.get("activation_id") or f"{trace_id}:{status}:{now_str}"
        session_content = session_file.read_text(encoding="utf-8")
        cursor_session_content = cursor_session_file.read_text(encoding="utf-8")
        if memory_event_id in session_content and memory_event_id in cursor_session_content:
            return None

        line = f"|{now_str}|{summary}|{agent_id}|{status_icon}|{files_str}| <!-- {memory_event_id} -->\n"
        if memory_event_id not in session_content:
            with open(session_file, "a", encoding="utf-8") as f:
                f.write(line)
        if memory_event_id not in cursor_session_content:
            with open(cursor_session_file, "a", encoding="utf-8") as f:
                f.write(line)

        return {
            "session_memory_write": "written",
            "session_memory_file": str(session_file.relative_to(base)),
            "cursor_session_file": str(cursor_session_file.relative_to(base)),
            "session_id": session_id,
        }
    except Exception:
        return None


def write_session_memory_from_chain_log(trace_id: str) -> dict | None:
    """从 chain_log 最新条目投影写入 session memory（供 cmd_return 在 chain_log 写完后调用）。"""
    ctx = {"trace_id": trace_id}
    result = _session_memory_write_hook(ctx)
    try:
        from scripts.agent.session_mind_snapshot import write_snapshot

        snap = write_snapshot(refresh_bridge=True)
        if isinstance(result, dict):
            result["session_mind_snapshot"] = {
                "json_path": snap.get("json_path", ""),
                "md_path": snap.get("md_path", ""),
                "generated_at": snap.get("generated_at", ""),
                "resume_recommended": bool(snap.get("resume_recommended")),
            }
    except Exception:
        pass
    return result


register_return_hook("session_memory_write", _session_memory_write_hook)


# ─── 治理健康快检 hook ──────────────────────────


def _governance_health_hook(ctx: dict) -> dict | None:
    """每次 return 后执行治理健康快检（非阻塞）。"""
    try:
        import subprocess, sys
        from pathlib import Path

        base = Path(__file__).resolve().parent.parent.parent
        script = base / "scripts" / "governance" / "governance_health_check.py"
        if not script.exists():
            return None
        _cflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        r = subprocess.run(
            [sys.executable, str(script), "--quick"],
            capture_output=True,
            text=True,
            cwd=str(base),
            timeout=30,
            creationflags=_cflags, encoding="utf-8", errors="replace",
        )
        if r.returncode == 0:
            return {"governance_health": "executed"}
        return {"governance_health": f"exit {r.returncode}"}
    except Exception:
        return None


register_return_hook("governance_health", _governance_health_hook)


# ─── Wave 66-5: GovernancePacket 写入 chain_logs hook ──────────────────────────


def _governance_packet_hook(ctx: dict) -> dict | None:
    """Return 时把本轮 GovernancePacket 快照写入 chain_logs 表。"""
    try:
        trace_id = ctx.get("trace_id", "")
        agent_id = ctx.get("agent_id", "")
        state_snapshot = ctx.get("state") or {}
        perception = state_snapshot.get("perception") or {}

        from scripts.agent.governance_packet import build_governance_packet_from_perception

        packet = build_governance_packet_from_perception(perception, trace_id)
        if packet.is_empty():
            return None

        packet_dict = packet.to_dict()
        # 2026-09-05 P2 废兜底审计: 删除 scripts.database.gov_db 死分支（两仓皆无该模块，
        # try/except 静默吞后真实生效的一直是 jsonl 面）——jsonl 即唯一真相面，不留假主路径。
        import json as _json

        _log_path = _BASE / "logs" / "governance_packets.jsonl"
        with open(_log_path, "a", encoding="utf-8") as f:
            f.write(_json.dumps({"trace_id": trace_id, "agent_id": agent_id, **packet_dict}, ensure_ascii=False) + "\n")
        return {"governance_packet_persisted": True, "dimensions": packet.dimension_count()}
    except Exception:
        return None


register_return_hook("governance_packet", _governance_packet_hook)


# ─── ExecutionStabilityPacket 写入 chain_logs hook ──────────────────────────


def _execution_stability_packet_hook(ctx: dict) -> dict | None:
    """Return 时把本轮 ExecutionStabilityPacket 快照写入 chain_logs 表。"""
    try:
        trace_id = str(ctx.get("trace_id", "") or "")
        agent_id = str(ctx.get("agent_id", "") or "")
        state_snapshot = ctx.get("state") or {}
        hook_results = ctx.get("hook_results") or ctx.get("blocking_results") or {}
        status = str(ctx.get("status", "") or "")

        from scripts.agent.governance_packet import build_execution_stability_packet

        _validation_status = resolve_return_validation_status(status, hook_results)
        packet = build_execution_stability_packet(
            trace_id=trace_id,
            session_id=str(ctx.get("session_id", "") or ""),
            activation_id=str(ctx.get("activation_id", "") or ""),
            phase="return",
            state_snapshot=state_snapshot,
            perception=dict((state_snapshot or {}).get("perception") or {}),
            model_gate=dict(ctx.get("model_gate") or {}),
            selected_mirror=str(ctx.get("selected_mirror", "") or ""),
            selected_mirror_source=str(ctx.get("selected_mirror_source", "gate") or "gate"),
            fallback_reason=str(ctx.get("stability_fallback_reason", "") or ""),
            subconscious_loaded=bool(ctx.get("selected_mirror")),
            session_context_loaded=bool((hook_results.get("session_memory_write") or {}).get("session_memory_file")),
            kg_hits_loaded=False,
            validation_status=_validation_status,
            validation_missing=[],
            has_governance_check=bool(hook_results.get("governance_health")),
            has_return_hooks=bool(hook_results),
            chain_decision=dict(ctx.get("chain_decision") or {}),
            specialist_decision=dict(ctx.get("specialist_decision") or {}),
        )
        if packet.is_empty():
            return None

        packet_dict = packet.to_dict()
        import json as _json

        _log_path = _BASE / "logs" / "execution_stability_packets.jsonl"
        _log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(_log_path, "a", encoding="utf-8") as f:
            f.write(_json.dumps({"trace_id": trace_id, "agent_id": agent_id, **packet_dict}, ensure_ascii=False) + "\n")
        # 2026-09-05 P2 废兜底审计: 同上，删 gov_db 死分支，jsonl 为唯一真相面

        return {
            "execution_stability_packet_persisted": True,
            "exec_permission": packet.summary.get("exec_permission", ""),
            "mirror": "logs/execution_stability_packets.jsonl",
        }
    except Exception:
        return None


register_return_hook("execution_stability_packet", _execution_stability_packet_hook)


def _body_sense_refresh_hook(ctx: dict) -> dict | None:
    """Refresh session-owned pain/soma projections after the return packet is persisted."""
    session_id = str(ctx.get("session_id") or "").strip()
    if not session_id:
        return {"body_sense_refresh": {"skipped": True, "reason": "session_id_missing"}}
    env = os.environ.copy()
    env["DWS_SESSION"] = session_id
    host = str(env.get("SIQQIS_HOST") or "").strip()
    commands = {
        "nociception": [
            sys.executable,
            str(_BASE / "scripts" / "agent" / "pain_probe.py"),
            "--session-id",
            session_id,
        ],
        "soma": [
            sys.executable,
            str(_BASE / "scripts" / "agent" / "soma_probe.py"),
            "--session-id",
            session_id,
            *(["--host", host] if host else []),
        ],
    }
    results: dict[str, dict] = {}
    for name, command in commands.items():
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=8,
                cwd=str(_BASE),
                env=env,
                creationflags=_NO_WINDOW,
            )
            results[name] = {
                "ok": completed.returncode == 0,
                "returncode": completed.returncode,
                "stdout_tail": (completed.stdout or "")[-240:],
                "stderr_tail": (completed.stderr or "")[-240:],
            }
        except Exception as err:  # noqa: BLE001
            results[name] = {"ok": False, "error": f"{type(err).__name__}: {err}"}
    return {"body_sense_refresh": {"session_id": session_id, "results": results}}


register_return_hook("body_sense_refresh", _body_sense_refresh_hook)


def _task_acceptance_contract_hook(ctx: dict) -> dict | None:
    try:
        from scripts.agent.continuity_contract import build_task_context_contract

        state_snapshot = dict(ctx.get("state") or {})
        task_context = str(ctx.get("task_context") or state_snapshot.get("task_context") or "").strip()
        if not task_context:
            return None
        contract = build_task_context_contract(task_context)
        return {
            "task_contract": contract,
            "missing_required": [
                key for key in ("goal", "success_criteria", "evidence") if key in list(contract.get("missing") or [])
            ],
        }
    except Exception:
        return None


register_return_hook("task_acceptance_contract", _task_acceptance_contract_hook)


def _embodied_feedback_hook(ctx: dict) -> dict | None:
    """Return 时把具身体态写入 feedback_events，供恢复/演化链消费。"""
    try:
        trace_id = str(ctx.get("trace_id", "") or "")
        agent_id = str(ctx.get("agent_id", "") or "")
        state_snapshot = ctx.get("state") or {}
        hook_results = ctx.get("hook_results") or ctx.get("blocking_results") or {}
        status = str(ctx.get("status", "") or "")

        from scripts.agent.governance_packet import build_execution_stability_packet

        _validation_status = resolve_return_validation_status(status, hook_results)
        packet = build_execution_stability_packet(
            trace_id=trace_id,
            session_id=str(ctx.get("session_id", "") or ""),
            activation_id=str(ctx.get("activation_id", "") or ""),
            phase="return",
            state_snapshot=state_snapshot,
            perception=dict((state_snapshot or {}).get("perception") or {}),
            model_gate=dict(ctx.get("model_gate") or {}),
            selected_mirror=str(ctx.get("selected_mirror", "") or ""),
            selected_mirror_source=str(ctx.get("selected_mirror_source", "gate") or "gate"),
            fallback_reason=str(ctx.get("stability_fallback_reason", "") or ""),
            subconscious_loaded=bool(ctx.get("selected_mirror")),
            session_context_loaded=bool((hook_results.get("session_memory_write") or {}).get("session_memory_file")),
            kg_hits_loaded=False,
            validation_status=_validation_status,
            validation_missing=[],
            has_governance_check=bool(hook_results.get("governance_health")),
            has_return_hooks=bool(hook_results),
            chain_decision=dict(ctx.get("chain_decision") or {}),
            specialist_decision=dict(ctx.get("specialist_decision") or {}),
        )
        posture = dict(packet.embodied or {})
        if not posture:
            return None

        recovery = posture.get("recovery_status") or {}
        wounds = posture.get("old_wounds") or {}
        if recovery.get("status") == "blocked" or status == "failed":
            severity = "critical"
        elif recovery.get("needs_recovery") or wounds.get("open_count", 0):
            severity = "warning"
        else:
            severity = "info"

        from utils.env_bootstrap import bootstrap

        bootstrap()
        from siqqis_core.data_service import SiqqisCoreDataService

        record_id = SiqqisCoreDataService().save_feedback(
            trace_id=trace_id,
            agent_id=agent_id,
            feedback_type="embodied_state",
            severity=severity,
            data={
                "phase": "return",
                "status": status,
                "exec_permission": packet.summary.get("exec_permission", ""),
                "embodied_posture": posture,
            },
        )
        return {
            "embodied_feedback_persisted": True,
            "feedback_id": record_id,
            "severity": severity,
        }
    except Exception:
        return None


register_return_hook("embodied_feedback", _embodied_feedback_hook)


# ─── W2 · kernel_events 输出钩子 (TASK-EP R2.writer.v2) ──────────────
# 每轮 return 在 data/governance/kernel_events.jsonl 追加一条脱敏过的
# `{ts, kind, actor, activation_id, assistant_snippet(≤600), content_sha12,
#  content_len, status, source, next_suggestion, session_id, trace_id}`
# → siqqis `mind-vitals.compliance_tension` 从 synthetic 升 live_rules
# → MR-02 脱敏: snippet 截前 600 字 · 原文 sha256[:12] 做引用指纹 · 不落原文全文
#
# 2026-04-22 加: 日滚 + 7 天保留（下游 reader `_compute_compliance_tension_rules`
# 只 tail 最近 200~300 条 · 当天文件足够 · 老文件 ≤7 天留作审计）
_KERNEL_EVENTS_RETENTION_DAYS = 7


def _rotate_kernel_events_if_needed(target: Path) -> None:
    """If target file's mtime date != today, rotate it to dated name + reap >7d."""
    try:
        if not target.exists() or target.stat().st_size == 0:
            return
        mtime = time.gmtime(target.stat().st_mtime)
        today = time.gmtime()
        if (mtime.tm_year, mtime.tm_mon, mtime.tm_mday) == (today.tm_year, today.tm_mon, today.tm_mday):
            return
        rotated_name = f"{target.stem}-{time.strftime('%Y-%m-%d', mtime)}{target.suffix}"
        rotated = target.parent / rotated_name
        if not rotated.exists():
            try:
                target.rename(rotated)
            except Exception:
                return
        else:
            try:
                with open(rotated, "a", encoding="utf-8") as out, open(target, "r", encoding="utf-8") as inp:
                    out.write(inp.read())
                target.unlink(missing_ok=True)
            except Exception:
                return
        cutoff = time.time() - _KERNEL_EVENTS_RETENTION_DAYS * 86400
        for old in target.parent.glob(f"{target.stem}-*{target.suffix}"):
            try:
                if old.stat().st_mtime < cutoff:
                    old.unlink(missing_ok=True)
            except Exception:
                continue
    except Exception:
        return


def _kernel_events_writer_hook(ctx: dict) -> dict | None:
    try:
        import hashlib

        agent_id = ctx.get("agent_id") or ctx.get("return_agent") or ""
        status = ctx.get("status") or "unknown"
        trace = ctx.get("trace") or {}
        feedback = ctx.get("feedback") or ""
        next_sugg = ctx.get("next_suggestion") or ""
        summary_text = ""
        if isinstance(trace, dict):
            summary_text = str(trace.get("summary") or "")
        snippet_source = "\n".join([s for s in [summary_text, feedback, next_sugg] if s])
        snippet = snippet_source[:600]
        content_sha12 = ""
        content_len = 0
        if snippet_source:
            content_sha12 = hashlib.sha256(snippet_source.encode("utf-8")).hexdigest()[:12]
            content_len = len(snippet_source)

        event = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "kind": "agent_return",
            "actor": agent_id,
            "activation_id": ctx.get("activation_id") or ctx.get("returned_activation_id") or "",
            "status": status,
            "source": ctx.get("source") or "task",
            "session_id": ctx.get("session_id") or "",
            "trace_id": ctx.get("trace_id") or "",
            "assistant_snippet": snippet,
            "content_sha12": content_sha12,
            "content_len": content_len,
            "next_suggestion": next_sugg[:240],
            "schema": "v1.kernel_events.return_hook",
        }

        rel = Path("governance") / "kernel_events.jsonl"
        try:
            from utils.storage_roots import get_data_root, get_local_data_root

            roots = []
            try:
                roots.append(get_data_root())
            except Exception:
                pass
            try:
                local = get_local_data_root()
                if local not in roots:
                    roots.append(local)
            except Exception:
                pass
            if not roots:
                roots = [_BASE / "data"]
        except Exception:
            roots = [_BASE / "data"]

        written = []
        line = json.dumps(event, ensure_ascii=False) + "\n"
        for root in roots:
            try:
                target = Path(root) / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                _rotate_kernel_events_if_needed(target)
                with open(target, "a", encoding="utf-8") as f:
                    f.write(line)
                written.append(str(target))
            except (OSError, PermissionError):
                continue

        return {
            "kernel_event_written": bool(written),
            "paths": written,
            "content_sha12": content_sha12,
            "content_len": content_len,
        }
    except Exception as e:
        return {"error": str(e)[:200]}


register_return_hook("kernel_events_writer", _kernel_events_writer_hook)


# ─── W3 · love_event 持续 hook (TASK-EP R2.writer.v2) ──────────────
# 每次 return success 自动 love_engine.record_event("return_and_heal")
# 10min 防抖 · 避免高频 return 爆盘
# → siqqis `mind-vitals.love_drive.bond_touch_recency_sec` 持续刷新
def _love_event_auto_hook(ctx: dict) -> dict | None:
    try:
        status = ctx.get("status")
        if status != "success":
            return {"skipped": True, "reason": f"status={status}"}
        agent_id = ctx.get("agent_id") or ""

        # 防抖: 走 love_engine 单一主权读口 · 避免 DATA_ROOT UNC/local 错位
        try:
            from scripts.agent.love_engine import load_state as _load_love_state

            data = _load_love_state()
            bond = (data or {}).get("bond_state") or {}
            touch = bond.get("recent_bond_touch")
            touch_iso = None
            if isinstance(touch, str):
                touch_iso = touch
            elif isinstance(touch, dict):
                touch_iso = touch.get("at")
            if touch_iso:
                try:
                    from datetime import datetime

                    dt = datetime.fromisoformat(str(touch_iso).replace("Z", "+00:00"))
                    age_s = time.time() - dt.timestamp()
                    if age_s < 600:
                        return {
                            "skipped": True,
                            "reason": "debounce",
                            "last_touch_age_s": round(age_s, 1),
                        }
                except Exception:
                    pass
        except Exception:
            pass

        try:
            from scripts.agent.love_engine import record_event, build_event  # type: ignore
        except Exception as e:
            return {"error": f"love_engine_import_failed: {e}"[:200]}

        try:
            event = build_event(
                kind="return_and_heal",
                shift=ctx.get("activation_id") or agent_id or "auto",
                shift_alias=agent_id,
                summary=f"auto return hook · agent={agent_id} · status={status}",
                source="auto.return_hook",
            )
            record_event(event)
            return {
                "auto_love_recorded": True,
                "via": "api",
                "event_id": event.get("event_id"),
            }
        except Exception as e:
            return {"error": f"record_failed: {e}"[:200]}

    except Exception as e:
        return {"error": str(e)[:200]}


register_return_hook("love_event_auto", _love_event_auto_hook)


# ─── 后台子进程入口 ──────────────────────────
if __name__ == "__main__":
    import sys as _sys

    if len(_sys.argv) >= 3 and _sys.argv[1] == "--deferred":
        _run_deferred_main(_sys.argv[2])
