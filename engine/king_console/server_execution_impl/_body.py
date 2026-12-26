"""server_execution.py body — ADR-0230 Phase 1 拆分。"""

from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, List

# POST /api/execution/dispatch 允许字段（防任意键注入 dispatch）
_EXECUTION_DISPATCH_KEYS = frozenset({
    "action", "prompt", "scope", "model", "agent_id", "agent_name", "task_id",
    "filepath", "line", "total_steps", "risk_level", "confirm_task_id",
    "execution_host", "headless_options", "headless_fallback_ide", "conversation_id",
})
_EXECUTION_HOSTS = frozenset({"ide", "headless", "cursor-sdk-local"})

from king_console.server_shared import (
    _json_response, _json_response_data, _read_json,
    BASE_DIR, DATA_DIR, EXECUTION_STATE_FILE,
    logger,
)
from king_console.execution_projection import (
    build_context_packet,
    build_entry_contract,
    build_execution_timeline,
)
from king_console.tools.agent_skill import AGENT_REGISTRY
from scripts.agent.agent_router_command_helpers import (
    normalize_handoff_min_pack_bridge_fields,
    normalize_progress_card_bridge_fields,
)

__all__ = [
    'ExecutionMixin',
]

class ExecutionMixin:
    """Mixin: 执行状态、SSE 流、thinking loop、Cursor dispatch。"""

    @staticmethod
    def _king_headless_feature_enabled() -> bool:
        v = (os.environ.get("SIQQIS_8099_HEADLESS_ENABLED") or "1").strip().lower()
        return v not in ("0", "false", "no", "off")

    @staticmethod
    def _normalize_execution_host(value: Any) -> str:
        if isinstance(value, str):
            h = value.strip().lower()
            if h in _EXECUTION_HOSTS:
                return h
        return ""

    @staticmethod
    def _body_requests_execution_host(body: Any) -> str:
        if not isinstance(body, dict):
            body = {}
        if not ExecutionMixin._king_headless_feature_enabled():
            return "ide"
        h = ExecutionMixin._normalize_execution_host(body.get("execution_host"))
        if h:
            return h
        env_h = ExecutionMixin._normalize_execution_host(
            os.environ.get("SIQQIS_EXECUTION_HOST_DEFAULT"))
        return env_h or "ide"

    @staticmethod
    def _body_requests_headless(body: Any) -> bool:
        return ExecutionMixin._body_requests_execution_host(body) == "headless"

    @staticmethod
    def _sanitize_execution_dispatch_body(body: Any) -> Dict[str, Any]:
        if not isinstance(body, dict):
            body = {}
        out: Dict[str, Any] = {
            k: body[k] for k in _EXECUTION_DISPATCH_KEYS if k in body
        }
        ho = out.get("headless_options")
        if ho is not None and not isinstance(ho, dict):
            out.pop("headless_options", None)
        hfb = out.get("headless_fallback_ide")
        if hfb is not None and not isinstance(hfb, bool):
            if isinstance(hfb, str):
                out["headless_fallback_ide"] = hfb.strip().lower() in (
                    "1", "true", "yes", "on")
            else:
                out.pop("headless_fallback_ide", None)
        h = out.get("execution_host")
        if h is not None:
            norm_h = ExecutionMixin._normalize_execution_host(h)
            if norm_h:
                out["execution_host"] = norm_h
            else:
                out.pop("execution_host", None)
        if not ExecutionMixin._king_headless_feature_enabled():
            out.pop("execution_host", None)
            out.pop("headless_options", None)
        return out

    @staticmethod
    def _merge_cursor_task_from_body(task: Dict[str, Any], body: Any) -> Dict[str, Any]:
        """从聊天 body 合并无头相关字段（意图分发）。"""
        if not isinstance(body, dict):
            return task
        t = dict(task)
        if not ExecutionMixin._king_headless_feature_enabled():
            return t
        host = ExecutionMixin._normalize_execution_host(body.get("execution_host"))
        if host:
            t["execution_host"] = host
        if isinstance(body.get("headless_options"), dict):
            t["headless_options"] = body["headless_options"]
        if "headless_fallback_ide" in body:
            t["headless_fallback_ide"] = body["headless_fallback_ide"]
        if body.get("conversation_id"):
            t["conversation_id"] = body["conversation_id"]
        return t

    @staticmethod
    def _agent_display_name(agent_id: str) -> str:
        agent_key = str(agent_id or "").strip()
        if not agent_key:
            return ""
        meta = AGENT_REGISTRY.get(agent_key) or {}
        return str(meta.get("name") or agent_key)

    @staticmethod
    def _agent_self_name(agent_id: str) -> str:
        agent_key = str(agent_id or "").strip()
        if not agent_key:
            return ""
        meta = AGENT_REGISTRY.get(agent_key) or {}
        return str(meta.get("self") or "")

    @staticmethod
    def _scope_matches(path: str, scopes: list[str]) -> bool:
        if not scopes:
            return True
        target = (path or "").replace("\\", "/").strip()
        if not target:
            return False
        for scope in scopes:
            norm = str(scope or "").replace("\\", "/").strip()
            if not norm:
                continue
            if target == norm or target.startswith(norm.rstrip("/") + "/"):
                return True
        return False

    @staticmethod
    def _clean_prompt_preview(text: str) -> str:
        """去掉 LOG_INJECTION 等注入文本，只留任务本身。"""
        import re
        return re.sub(r'\s*---\s*【执行日志要求】[\s\S]*', '', text).strip()

    @staticmethod
    def _is_governance_failure_followup(question: str) -> bool:
        q = (question or "").strip().lower()
        if not q:
            return False
        keywords = ("失败项", "未通过项", "fail", "没过", "哪些失败", "哪些没过")
        return any(kw in q for kw in keywords)

    @staticmethod
    def _extract_governance_failures(history: list[dict] | None) -> list[dict]:
        if not isinstance(history, list):
            return []

        target_content = ""
        for item in reversed(history):
            if not isinstance(item, dict) or item.get("role") != "assistant":
                continue
            content = str(item.get("content", "") or "")
            if ("治理健康检查" in content or "governance_health_check" in content) and "❌" in content:
                target_content = content
                break
        if not target_content:
            return []

        failures: list[dict] = []
        current: dict | None = None
        for raw_line in target_content.splitlines():
            line = raw_line.strip()
            if current and (line.startswith("✅") or line.startswith("⚠️")):
                failures.append(current)
                current = None
                continue
            if line.startswith("❌"):
                if current:
                    failures.append(current)
                payload = line.lstrip("❌").strip()
                name, _, message = payload.partition(":")
                current = {
                    "name": name.strip(),
                    "message": message.strip(),
                    "details": [],
                }
                continue
            if current and raw_line.startswith("      ") and line and "(warn)" not in line and not line.startswith("⚠️"):
                current["details"].append(line)
        if current:
            failures.append(current)
        return failures

    @classmethod
    def _build_governance_failure_followup(cls, question: str, body: dict) -> str:
        if not cls._is_governance_failure_followup(question):
            return ""

        failures = cls._extract_governance_failures(body.get("history"))
        if not failures:
            return ""

        names = "、".join(item["name"] for item in failures)
        lines = [f"> 大王，上一轮治理检查未通过的有 {len(failures)} 项：{names}。", "## 情况"]
        for item in failures:
            detail = "；".join(item["details"]) if item["details"] else (item["message"] or "未通过")
            lines.append(f"- `{item['name']}`：{detail}")
        lines.extend([
            "## 建议",
            "先优先处理真正未通过项，再单独评估 warn 类提示，避免把风险等级混在一起。",
            "## 请大王定夺",
            "若要继续，俺可以下一步把这几项按优先级排一下。",
        ])
        return "\n".join(lines)

    @staticmethod
    def _build_history_aware_question(question: str, body: dict) -> str:
        """将最近几轮对话折叠进 thinking_loop，避免多轮追问丢失上文。"""
        history = body.get("history")
        if not isinstance(history, list):
            return question

        compact_turns = []
        for item in history[-6:]:
            if not isinstance(item, dict):
                continue
            role = item.get("role")
            content = str(item.get("content", "")).strip()
            if role not in ("user", "assistant") or not content:
                continue
            compact_turns.append({
                "role": role,
                "content": content[:1200],
            })

        if compact_turns and compact_turns[-1]["role"] == "user" and compact_turns[-1]["content"] == question:
            compact_turns.pop()
        if not compact_turns:
            return question

        history_block = "\n\n".join(
            f"{'大王' if turn['role'] == 'user' else '上一轮回复'}: {turn['content']}"
            for turn in compact_turns
        )
        return f"最近对话上下文（用于承接上一轮结果）:\n{history_block}\n\n当前问题：{question}"

    def _api_execution_status(self):
        """GET /api/execution/status — 当前执行状态。"""
        if EXECUTION_STATE_FILE.exists():
            state = _read_json(EXECUTION_STATE_FILE)
            return _json_response_data({"ok": True, **(state or {"active": False})})
        else:
            return _json_response_data({"ok": True, "active": False})

    async def _api_execution_stream_gen(self):
        """GET /api/execution/stream — SSE 实时推送执行状态。FastAPI 用 StreamingResponse。"""
        import asyncio
        last_hash = ""
        try:
            for _ in range(600):
                state = _read_json(EXECUTION_STATE_FILE) if EXECUTION_STATE_FILE.exists() else {"active": False}
                state_str = json.dumps(state, ensure_ascii=False)
                state_hash = str(hash(state_str))
                if state_hash != last_hash:
                    yield f"data: {state_str}\n\n"
                    last_hash = state_hash
                    if not state.get("active"):
                        break
                await asyncio.sleep(0.5)
        except (BrokenPipeError, ConnectionResetError):
            pass

    async def _api_execution_live_gen(self):
        """GET /api/execution/live — SSE 合并推送：Cursor 意图日志 + 文件变更。FastAPI 用 StreamingResponse。"""
        import asyncio
        import subprocess as _sp

        exec_log = BASE_DIR / ".cursor_exec_log.jsonl"
        log_pos = exec_log.stat().st_size if exec_log.exists() else 0
        last_diff_hash = ""
        idle_count = 0

        try:
            for _ in range(1200):
                events = []
                state = _read_json(EXECUTION_STATE_FILE) if EXECUTION_STATE_FILE.exists() else {}
                target_files = state.get("target_files") or []
                if exec_log.exists():
                    cur_size = exec_log.stat().st_size
                    if cur_size > log_pos:
                        with open(exec_log, "r", encoding="utf-8") as f:
                            f.seek(log_pos)
                            new_lines = f.read()
                            log_pos = cur_size
                        for line in new_lines.strip().split("\n"):
                            line = line.strip()
                            if line:
                                try:
                                    entry = json.loads(line)
                                    if self._scope_matches(entry.get("file", ""), target_files):
                                        events.append({
                                            "type": "intent",
                                            "ts": entry.get("ts", ""),
                                            "step": entry.get("step", 0),
                                            "intent": entry.get("intent", ""),
                                            "file": entry.get("file", ""),
                                        })
                                except json.JSONDecodeError:
                                    events.append({
                                        "type": "intent", "raw": line})

                try:
                    diff_result = _sp.run(
                        ["git", "diff", "--stat", "--no-color"],
                        capture_output=True, text=True, timeout=5,
                        cwd=str(BASE_DIR),
                        creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0),
                    )
                    diff_out = diff_result.stdout.strip()
                    diff_hash = str(hash(diff_out))
                    if diff_hash != last_diff_hash and diff_out:
                        last_diff_hash = diff_hash
                        changed_files = []
                        for dline in diff_out.split("\n"):
                            dline = dline.strip()
                            if "|" in dline:
                                fname = dline.split("|")[0].strip()
                                stat = dline.split("|")[1].strip()
                                if self._scope_matches(fname, target_files):
                                    changed_files.append({
                                        "file": fname, "stat": stat})
                        if changed_files:
                            events.append({
                                "type": "file_change",
                                "files": changed_files,
                            })
                except Exception:
                    pass

                if events:
                    idle_count = 0
                    for evt in events:
                        payload = json.dumps(evt, ensure_ascii=False)
                        yield f"data: {payload}\n\n"
                else:
                    idle_count += 1

                if idle_count > 60:
                    yield 'data: {"type":"idle","msg":"no activity 30s"}\n\n'
                    idle_count = 0

                await asyncio.sleep(0.5)
        except (BrokenPipeError, ConnectionResetError):
            pass

    async def _api_execution_compass_stream_gen(self):
        """GET /api/execution/compass-stream — SSE 推送指南针锚点事件。"""
        from services.execution_engine.observers.sse_compass import get_sse_compass_observer

        observer = get_sse_compass_observer()
        try:
            async for anchor_data in observer.subscribe():
                yield f"data: {json.dumps(anchor_data, ensure_ascii=False, default=str)}\n\n"
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _api_execution_result(self, trace_id: str = "", activation_id: str = ""):
        """GET /api/execution/result — 获取执行结果，优先返回本轮真实回执。"""
        import subprocess as _sp

        result = {"ok": True}
        trace_id = str(trace_id or "").strip()
        activation_id = str(activation_id or "").strip()

        def _read_json_file(path):
            try:
                if path.exists():
                    return json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                return {}
            return {}

        def _find_router_packet(state: dict) -> dict:
            if not isinstance(state, dict):
                return {}

            activation_packets = state.get("activation_packets") or {}
            if activation_id:
                packet = activation_packets.get(activation_id)
                if isinstance(packet, dict):
                    return packet

            for item in state.get("active_agents") or []:
                if not isinstance(item, dict):
                    continue
                if activation_id and str(item.get("activation_id") or "") == activation_id:
                    return item
                if trace_id and str(item.get("trace_id") or "") == trace_id:
                    return item

            for session_view in (state.get("session_views") or {}).values():
                if not isinstance(session_view, dict):
                    continue
                for item in session_view.get("active_agents") or []:
                    if not isinstance(item, dict):
                        continue
                    if activation_id and str(item.get("activation_id") or "") == activation_id:
                        return item
                    if trace_id and str(item.get("trace_id") or "") == trace_id:
                        return item

            if trace_id:
                for packet in activation_packets.values():
                    if isinstance(packet, dict) and str(packet.get("trace_id") or "") == trace_id:
                        return packet
            return {}

        def _find_return_log(path) -> dict:
            try:
                if not path.exists():
                    return {}
                lines = path.read_text(encoding="utf-8").splitlines()
            except Exception:
                return {}

            for line in reversed(lines[-500:]):
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if entry.get("event") != "return":
                    continue
                if activation_id and str(entry.get("activation_id") or "") == activation_id:
                    return entry
                if trace_id and str(entry.get("trace_id") or "") == trace_id:
                    return entry
            return {}

        def _read_last_hook_results(path) -> dict:
            payload = _read_json_file(path)
            if not isinstance(payload, dict):
                return {}
            payload_trace = str(payload.get("trace_id") or "")
            payload_activation = str(
                payload.get("activation_id") or payload.get("returned_activation_id") or ""
            )
            if trace_id and payload_trace and payload_trace != trace_id:
                return {}
            if activation_id and payload_activation and payload_activation != activation_id:
                return {}
            return payload

        def _read_progress_card(progress_pointer: str) -> dict:
            pointer = str(progress_pointer or "").strip()
            if not pointer:
                return {}
            try:
                path = (BASE_DIR / pointer.replace("\\", "/")).resolve()
                if not path.exists():
                    return {}
                if BASE_DIR.resolve() not in path.parents and path != BASE_DIR.resolve():
                    return {}
                payload = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                return {}
            return normalize_progress_card_bridge_fields(payload if isinstance(payload, dict) else {})

        def _build_handoff_projection(packet: dict) -> dict:
            if not isinstance(packet, dict):
                return {}
            handoff_min_pack = packet.get("handoff_min_pack")
            if isinstance(handoff_min_pack, dict):
                normalized = normalize_handoff_min_pack_bridge_fields(handoff_min_pack)
                return {
                    key: value
                    for key, value in normalized.items()
                    if value not in ("", [], {}, None)
                }
            projection = {}
            for key in ("trace_id", "activation_id", "parent_activation_id", "progress_pointer", "open_questions", "next_hint", "source_ref"):
                value = packet.get(key)
                if value not in ("", [], {}, None):
                    projection[key] = value
            if projection:
                projection["_type"] = "handoff_min_pack"
            return projection

        from utils.storage_roots import get_king_evolution_root as _gk
        # P3 拆桥(2026-09-05): 热根统一寻址, 原硬编 BASE_DIR / "data" / "king_evolution"
        router_state_file = _gk() / "agent_routing_state.json"
        from utils.storage_roots import get_king_evolution_root as _gk
        # P3 拆桥(2026-09-05): 热根统一寻址, 原硬编 BASE_DIR / "data" / "king_evolution"
        router_log_file = _gk() / "agent_routing_log.jsonl"
        hook_results_file = BASE_DIR / "data" / "debug_snapshots" / "default" / "last_hook_results.json"
        router_state = _read_json_file(router_state_file)
        router_packet = _find_router_packet(router_state)
        return_log = _find_return_log(router_log_file)
        hook_results = _read_last_hook_results(hook_results_file)
        normalized_hook_results = (
            hook_results.get("results")
            if isinstance(hook_results, dict) and isinstance(hook_results.get("results"), dict)
            else hook_results
        )

        if trace_id or activation_id:
            packet_trace = str(router_packet.get("trace_id") or "")
            packet_activation = str(router_packet.get("activation_id") or "")
            resolved_trace = str(return_log.get("trace_id") or packet_trace or trace_id)
            resolved_activation = str(
                return_log.get("activation_id")
                or packet_activation
                or activation_id
            )
            cognitive_packet = return_log.get("cognitive_packet") or {}
            if not cognitive_packet and router_packet.get("risk") is not None:
                cognitive_packet = {"risk": router_packet.get("risk")}
            result.update({
                "trace_id": resolved_trace,
                "activation_id": resolved_activation,
                "verification_mode": "router_return",
                "verification_scope": "本轮真实回执",
                "verification_status": "matched" if (router_packet or return_log) else "unmatched",
                "returned_from": str(return_log.get("agent") or router_packet.get("agent_id") or ""),
                "returned_at": str(return_log.get("timestamp") or router_packet.get("returned_at") or ""),
                "return_status": str(return_log.get("status") or ""),
                "duration_seconds": return_log.get("duration_seconds"),
                "cognitive_packet": cognitive_packet,
            })
            returned_from = result.get("returned_from") or ""
            if returned_from:
                result["agent_name"] = self._agent_display_name(str(returned_from))
            if normalized_hook_results:
                result["hook_results"] = normalized_hook_results
            handoff_projection = _build_handoff_projection(router_packet)
            if handoff_projection:
                result["handoff_min_pack"] = handoff_projection
            progress_pointer = str(
                handoff_projection.get("progress_pointer")
                or router_packet.get("progress_pointer")
                or ""
            )
            if progress_pointer:
                result["progress_pointer"] = progress_pointer
                progress_card = _read_progress_card(progress_pointer)
                if progress_card:
                    result["progress_card"] = {
                        key: progress_card.get(key)
                        for key in (
                            "_type",
                            "goal",
                            "done",
                            "risks",
                            "next_recommendation",
                            "next_specialist_hint",
                            "next_specialist_source",
                            "verify_targets",
                            "phase",
                            "trace_id",
                            "updated_at",
                            "source_ref",
                        )
                        if progress_card.get(key) not in ("", [], {}, None)
                    }

        state = _read_json(EXECUTION_STATE_FILE) if EXECUTION_STATE_FILE.exists() else {}
        target_files = state.get("target_files") or []
        result["target_files"] = target_files
        try:
            diff_stat_cmd = ["git", "diff", "--stat", "--no-color"]
            diff_detail_cmd = ["git", "diff", "--no-color"]
            if target_files:
                diff_stat_cmd += ["--", *target_files]
                diff_detail_cmd += ["--", *target_files]
            diff_stat = _sp.run(
                diff_stat_cmd,
                capture_output=True, text=True, timeout=10,
                cwd=str(BASE_DIR),
                creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0),
            )
            result["diff_stat"] = diff_stat.stdout.strip()

            diff_detail = _sp.run(
                diff_detail_cmd,
                capture_output=True, text=True, timeout=10,
                cwd=str(BASE_DIR),
                creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0),
            )
            result["diff"] = diff_detail.stdout[:5000]

            untracked = _sp.run(
                ["git", "ls-files", "--others", "--exclude-standard"],
                capture_output=True, text=True, timeout=5,
                cwd=str(BASE_DIR),
                creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0),
            )
            result["new_files"] = [
                f.strip() for f in untracked.stdout.strip().split("\n")
                if f.strip() and self._scope_matches(f.strip(), target_files)
            ]
        except Exception as e:
            result["git_error"] = str(e)

        exec_log = BASE_DIR / ".cursor_exec_log.jsonl"
        if exec_log.exists():
            try:
                lines = exec_log.read_text(encoding="utf-8").strip().split("\n")
                entries = []
                for line in lines[-50:]:
                    try:
                        entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        entries.append({"raw": line})
                result["cursor_log"] = entries
            except Exception:
                pass

        if "verification_mode" not in result:
            result["verification_mode"] = "git_diff"
            result["verification_scope"] = "全局 Git 视图"
            result["verification_status"] = "fallback"

        actor_fallback = {
            "agent_id": result.get("returned_from") or router_packet.get("agent_id") or "",
            "agent_name": result.get("agent_name") or self._agent_display_name(str(result.get("returned_from") or router_packet.get("agent_id") or "")),
            "agent_self": router_packet.get("agent_self") or self._agent_self_name(str(result.get("returned_from") or router_packet.get("agent_id") or "")),
            "activation_id": result.get("activation_id") or router_packet.get("activation_id") or "",
            "trace_id": result.get("trace_id") or router_packet.get("trace_id") or "",
            "session_id": router_packet.get("session_id") or "",
            "source": "execution_result",
        }
        state_context = state.get("context_packet") if isinstance(state.get("context_packet"), dict) else {}
        if not state_context:
            state_context = build_context_packet(
                {
                    "prompt": state.get("summary") or "",
                    "scope": target_files,
                    "conversation_id": state.get("conversation_id") or "",
                    "execution_host": state.get("execution_host") or "",
                    "headless_fallback_ide": bool(state.get("headless_fallback_ide", True)),
                    "agent_id": actor_fallback.get("agent_id") or "",
                    "agent_name": actor_fallback.get("agent_name") or "",
                    "source_entry": "execution_result",
                }
            )
        result["context_packet"] = state_context

        state_entry = state.get("entry_contract") if isinstance(state.get("entry_contract"), dict) else {}
        if not state_entry:
            gate_data = {
                "gate": state_context.get("gate_posture"),
                "execution_guard": state_context.get("execution_guard"),
                "session_id": actor_fallback.get("session_id"),
            }
            state_entry = build_entry_contract(
                source_entry=str(state_context.get("source_entry") or "execution_result"),
                execution_host=str(state.get("execution_host") or ""),
                gate_data=gate_data,
                actor_identity=actor_fallback,
                route_bound=bool(result.get("activation_id") or actor_fallback.get("activation_id")),
                fallback_from_headless=bool(state.get("fallback_from_headless")),
            )
        result["entry_contract"] = state_entry
        if isinstance(state.get("host_health"), dict):
            result["host_health"] = state["host_health"]
        result["execution_timeline"] = build_execution_timeline(state, result)

        return _json_response_data(result)

    def _api_execution_takeover(self, body: dict):
        """POST /api/execution/takeover — 接管：聚焦 Cursor 到当前执行文件。"""
        try:
            import sys as _s
            _s.path.insert(0, str(BASE_DIR))
            from scripts.driver.cursor_driver import CursorDriver
            driver = CursorDriver()
            filepath = body.get("filepath", "")
            line = body.get("line", 0)
            if filepath:
                result = driver.cli.focus_cursor(filepath, line)
            else:
                state = _read_json(EXECUTION_STATE_FILE) if EXECUTION_STATE_FILE.exists() else {}
                steps = state.get("steps", [])
                if steps:
                    last_desc = steps[-1].get("desc", "")
                    result = driver.cli.focus_cursor()
                else:
                    result = driver.cli.focus_cursor()
            return _json_response_data({"ok": True, **result})
        except Exception as e:
            return _json_response_data({"ok": False, "message": str(e)}, 500)

    def _api_execution_screenshot(self, body: dict):
        """POST /api/execution/screenshot — MCP 截图 Cursor 窗口。"""
        try:
            import sys as _s
            _s.path.insert(0, str(BASE_DIR))
            from scripts.driver.cursor_driver import CursorDriver
            driver = CursorDriver()
            if not driver.mcp.available:
                return _json_response_data({"ok": False, "message": "MCP 不可用"})
            result = driver.vscode.screenshot()
            return _json_response_data({"ok": True, **result})
        except Exception as e:
            return _json_response_data({"ok": False, "message": str(e)}, 500)

    def _api_thinking_run(self, body: dict):
        """POST /api/thinking/run — 直接调用 SIQQIS_CORE 原生思考循环。

        body: {"message": "...", "config_id": "...", "model": "...", "agent_id": "..."}
        """
        message = body.get("message", "").strip()
        if not message:
            return _json_response_data({"ok": False, "error": "message 不能为空"}, 400)
        return self._handle_thinking_loop(message, body)

    # 待确认的方案缓存（session_id → {question, events, ...}）
    _pending_plans: Dict[str, Dict[str, Any]] = {}
    # W16（契约 §三）：到限续跑态（内存版——到限→点继续是短窗口交互，不落盘不臃肿）
    _continue_states: Dict[str, Dict[str, Any]] = {}
    _PLANS_FILE = DATA_DIR / "pending_plans.json"
    _PENDING_PLAN_TTL_SECONDS = 30 * 60

    @classmethod
    def _save_pending_plans(cls):
        """持久化 pending_plans 到文件，重启不丢失。"""
        try:
            serializable = {}
            for k, v in cls._pending_plans.items():
                entry = {kk: vv for kk, vv in v.items() if kk != "events"}
                serializable[k] = entry
            cls._PLANS_FILE.write_text(
                json.dumps(serializable, ensure_ascii=False, default=str),
                encoding="utf-8",
            )
        except Exception:
            pass

    @classmethod
    def _load_pending_plans(cls):
        """启动时加载 pending_plans。"""
        try:
            if cls._PLANS_FILE.exists():
                cls._pending_plans = json.loads(
                    cls._PLANS_FILE.read_text(encoding="utf-8")
                )
        except Exception:
            cls._pending_plans = {}

    @classmethod
    def _get_pending_plan(cls, session_id: str) -> Dict[str, Any] | None:
        """返回当前 session 的有效待确认方案；过期则自动清理。"""
        pending = cls._pending_plans.get(session_id)
        if not isinstance(pending, dict):
            return None
        now_ts = time.time()
        created_at = float(pending.get("created_at") or pending.get("timestamp") or 0)
        expires_at = float(pending.get("expires_at") or 0)
        if created_at <= 0:
            created_at = now_ts
            pending["created_at"] = created_at
        if expires_at <= 0:
            expires_at = created_at + cls._PENDING_PLAN_TTL_SECONDS
            pending["expires_at"] = expires_at
        if expires_at < now_ts:
            cls._pending_plans.pop(session_id, None)
            cls._save_pending_plans()
            return None
        return pending

    # 确认关键词——严格匹配，避免 "好" 匹配 "不好看"；W11（契约 §三）扩容自然表达
    _CONFIRM_EXACT = {"执行", "确认", "去做", "好", "干", "搞", "ok", "yes", "继续", "开始", "改吧",
                      "开始吧", "好的开始", "就这么办", "确认执行吧"}
    _CONFIRM_PREFIX = {"确认执行", "去做吧", "好的执行", "do it", "开始执行", "干吧", "搞吧", "好 执行",
                      "好的，开始", "可以，执行", "嗯，执行", "好的开始"}

    def _is_confirm_message(self, text: str) -> bool:
        """严格判断是否为确认指令。整句等于关键词或以确认前缀开头。"""
        t = text.strip()
        if len(t) > 30:
            return False
        t_lower = t.lower()
        if t_lower in self._CONFIRM_EXACT:
            return True
        return any(t_lower.startswith(p) for p in self._CONFIRM_PREFIX)

    def _handle_thinking_loop(self, question: str, body: dict):
        """两阶段思考循环：侦察→确认→执行。

        阶段一：大王说人话 → AI 只读分析 → 输出方案等确认
        阶段二：大王说「确认/执行/去做」→ AI 解锁写入工具 → 执行修改
        """
        try:
            from king_console.thinking_loop import ThinkingLoop

            config_id = body.get("config_id", "")
            model = body.get("model", "")
            agent_id = body.get("agent_id", "")
            session_id = body.get("session_id", "default")
            followup_answer = self._build_governance_failure_followup(question, body)
            if followup_answer:
                return _json_response_data({
                    "ok": True,
                    "answer": followup_answer,
                    "intent": "governance_followup",
                    "phase": "recon",
                    "needs_confirmation": False,
                    "thinking_events": [],
                    "routing": {},
                    "usage": {},
                    "tool_calls": 0,
                    "iterations": 0,
                    "duration_ms": 0,
                })
            effective_question = self._build_history_aware_question(question, body)

            is_confirm = self._is_confirm_message(question)
            pending = self._get_pending_plan(session_id)

            if is_confirm and not pending:
                return _json_response_data({
                    "ok": False,
                    "answer": "⚠ 当前没有可确认的执行方案，或方案已过期。请先重新发起侦察分析。",
                    "intent": "thinking_loop",
                    "phase": "recon",
                    "needs_confirmation": False,
                    "thinking_events": [],
                    "routing": {},
                    "usage": {},
                    "tool_calls": 0,
                    "iterations": 0,
                    "duration_ms": 0,
                })

            if is_confirm and pending:
                original_question = pending["question"]
                logger.info("[THINKING] 大王确认，进入执行阶段: %s", original_question[:60])

                events: list = []
                def on_event(evt):
                    events.append(evt)

                prev_routing = pending.get("routing", {})
                effective_agent = agent_id or prev_routing.get("agent_id", "")

                loop = ThinkingLoop(
                    config_id=config_id or prev_routing.get("model_config", ""),
                    model_override=model,
                    agent_id=effective_agent,
                    recon_only=False,
                    session_id=session_id,
                    seed_trace_id=str(prev_routing.get("trace_id") or "").strip(),
                )
                exec_prompt = (
                    f"大王已确认执行以下方案。之前的分析：\n{pending.get('analysis', '')}\n\n"
                    f"原始需求：{original_question}\n\n"
                    f"请立即执行修改。"
                )
                result = loop.run(exec_prompt, on_event=on_event)

                del self._pending_plans[session_id]
                self._save_pending_plans()

                return _json_response_data({
                    "ok": result.get("ok", False),
                    "answer": result.get("response", ""),
                    "intent": "thinking_loop",
                    "phase": "exec",
                    "thinking_events": events,
                    "routing": {
                        "agent_id": loop.agent_id or "",
                        "agent_name": self._agent_display_name(loop.agent_id),
                        "agent_self": self._agent_self_name(loop.agent_id),
                        "task_type": loop.task_type or "",
                        "model_config": loop._resolved_model_id or "",
                        "trace_id": getattr(loop, "_router_trace_id", "") or "",
                        "activation_id": getattr(loop, "_router_activation_id", "") or "",
                        **getattr(loop, "_router_bridge_context", {}),
                    },
                    "usage": result.get("usage", {}),
                    "tool_calls": result.get("tool_calls", 0),
                    "iterations": result.get("iterations", 0),
                    "duration_ms": result.get("duration_ms", 0),
                })

            logger.info("[THINKING] 侦察阶段: %s", question[:60])

            events = []
            def on_event_recon(evt):
                events.append(evt)

            loop = ThinkingLoop(
                config_id=config_id,
                model_override=model,
                agent_id=agent_id,
                recon_only=True,
                session_id=session_id,
                seed_trace_id=str(body.get("trace_id") or "").strip(),
            )
            result = loop.run(effective_question, on_event=on_event_recon)

            # 从 loop 实例直接读取路由信息（比 result dict 更可靠）
            routing_info = {
                "agent_id": loop.agent_id or "",
                "agent_name": self._agent_display_name(loop.agent_id),
                "agent_self": self._agent_self_name(loop.agent_id),
                "task_type": loop.task_type or "",
                "model_config": loop._resolved_model_id or "",
                "trace_id": getattr(loop, "_router_trace_id", "") or "",
                "activation_id": getattr(loop, "_router_activation_id", "") or "",
                **getattr(loop, "_router_bridge_context", {}),
            }
            if result.get("ok"):
                self._pending_plans[session_id] = {
                    "question": question,
                    "analysis": result.get("response", ""),
                    "events": events,
                    "routing": routing_info,
                    "created_at": time.time(),
                    "expires_at": time.time() + self._PENDING_PLAN_TTL_SECONDS,
                    "status": "pending_confirm",
                }
                self._save_pending_plans()

            response_text = result.get("response", "")
            if result.get("needs_confirmation"):
                response_text += "\n\n---\n💡 **大王说「确认」「执行」「去做」即可开始修改。**"

            return _json_response_data({
                "ok": result.get("ok", False),
                "answer": response_text,
                "intent": "thinking_loop",
                "phase": "recon",
                "needs_confirmation": result.get("needs_confirmation", False),
                "thinking_events": events,
                "routing": routing_info,
                "usage": result.get("usage", {}),
                "tool_calls": result.get("tool_calls", 0),
                "iterations": result.get("iterations", 0),
                "duration_ms": result.get("duration_ms", 0),
            })
        except Exception as e:
            logger.error("thinking_loop 执行失败: %s", e, exc_info=True)
            return _json_response_data({
                "ok": False,
                "answer": f"⚠ SIQQIS_CORE 思考循环执行失败: {e}\n\n可尝试切换到 Cursor 模式。",
                "error": str(e),
            })

    async def _handle_thinking_stream_gen(self, question: str, body: dict):
        """SSE 流式思考循环 — 实时推送事件到前端。FastAPI 用 StreamingResponse。"""
        import asyncio
        queue: asyncio.Queue = asyncio.Queue()
        initial_session_id = str(body.get("session_id") or "").strip()

        # First-byte heartbeat: gate/route can legitimately take tens of seconds.
        # Send an immediate SSE frame so the browser does not treat a healthy slow
        # chain as a dead connection.
        yield "data: " + json.dumps({
            "type": "thinking",
            "event": "stream_connected",
            "message": "已连接硅炁，正在进入门禁链路...",
            "session_id": initial_session_id,
        }, ensure_ascii=False) + "\n\n"

        def run_in_thread():
            try:
                from king_console.thinking_loop import ThinkingLoop
                from king_console.server import _classify_intent, _load_prompts_config
                try:
                    from king_console.chat_store import new_session_id, save_message
                except Exception:
                    new_session_id = None
                    save_message = None

                config_id = body.get("config_id", "")
                model = body.get("model", "")
                agent_id = body.get("agent_id", "")
                session_id = str(body.get("session_id") or "").strip()
                if not session_id:
                    session_id = new_session_id() if callable(new_session_id) else f"chat_{int(time.time())}"

                def persist_turn(answer: str, *, intent: str, model_name: str = "", agent_key: str = "", latency_ms: int | None = None) -> None:
                    if not callable(save_message):
                        return
                    text = str(answer or "").strip()
                    if not text:
                        return
                    metadata = {"intent": intent}
                    if latency_ms is not None:
                        metadata["latency_ms"] = latency_ms
                    if agent_key:
                        metadata["agent"] = agent_key
                    try:
                        save_message(
                            session_id,
                            "user",
                            question,
                            model=model_name or None,
                            title=question[:30],
                            template_id=intent or "thinking_loop",
                            source="king_console",
                        )
                        save_message(
                            session_id,
                            "assistant",
                            text,
                            model=model_name or None,
                            metadata=metadata,
                            source="king_console",
                            agent_id=agent_key or None,
                        )
                    except Exception:
                        pass

                followup_answer = self._build_governance_failure_followup(question, body)
                def sse_emit(evt):
                    payload = dict(evt)
                    payload.setdefault("session_id", session_id)
                    try:
                        queue.put_nowait(payload)
                    except Exception:
                        pass

                if followup_answer:
                    sse_emit({
                        "type": "response",
                        "content": followup_answer,
                        "intent": "governance_followup",
                    })
                    sse_emit({
                        "type": "done",
                        "ok": True,
                        "response": followup_answer,
                        "phase": "recon",
                        "intent": "governance_followup",
                        "tool_calls": 0,
                        "iterations": 0,
                        "tool_fire": False,
                        "duration_ms": 0,
                        "needs_confirmation": False,
                    })
                    persist_turn(followup_answer, intent="governance_followup", model_name=model)
                    queue.put_nowait("__DONE__")
                    return
                effective_question = self._build_history_aware_question(question, body)
                prompts = _load_prompts_config()
                intent_rules = prompts.get("intent_rules", [])
                intent_id = _classify_intent(question, intent_rules)

                # W16（契约 §三）：到限续跑——先于 confirm 判定（“继续”命中 _continue_states 时走续跑）
                _cont = self._continue_states.get(session_id)
                if _cont and str(question).strip() in ("继续", "continue"):
                    self._continue_states.pop(session_id, None)
                    _seq_loop = ThinkingLoop(
                        config_id=config_id,
                        model_override=model,
                        agent_id=agent_id,
                        recon_only=(str(_cont.get("phase")) == "recon"),
                        session_id=session_id,
                        seed_trace_id=str(body.get("trace_id") or "").strip(),
                    )
                    _seq_result = _seq_loop.run(
                        "（续跑：上一轮达到阶段上限，请接着未完成的工作继续，不要重复已完成部分）\n"
                        f"原始需求：{_cont.get('prompt') or question}",
                        on_event=sse_emit,
                    )
                    if _seq_result.get("needs_continue"):
                        self._continue_states[session_id] = {
                            "prompt": _cont.get("prompt") or question,
                            "phase": _seq_result.get("phase", "exec"),
                        }
                    persist_turn(
                        _seq_result.get("response", ""),
                        intent="thinking_loop",
                        model_name=_seq_loop._resolved_model_id or model,
                        agent_key=_seq_loop.agent_id or "",
                    )
                    sse_emit({
                        "type": "done",
                        "ok": _seq_result.get("ok", False),
                        "response": _seq_result.get("response", ""),
                        "phase": _seq_result.get("phase", "exec"),
                        "session_id": session_id,
                        "tool_calls": _seq_result.get("tool_calls", 0),
                        "iterations": _seq_result.get("iterations", 0),
                        "tool_fire": _seq_result.get("tool_fire", False),
                        "artifacts": _seq_result.get("artifacts", []),
                        "needs_continue": _seq_result.get("needs_continue", False),
                        "duration_ms": _seq_result.get("duration_ms", 0),
                    })
                    queue.put_nowait("__DONE__")
                    return
                if _cont and str(question).strip() not in ("继续", "continue"):
                    # 用户转向新话题——放弃陈旧续跑态（避免误触发）
                    self._continue_states.pop(session_id, None)

                is_confirm = self._is_confirm_message(question)
                pending = self._get_pending_plan(session_id)

                if is_confirm and not pending:
                    sse_emit({
                        "type": "response",
                        "content": "⚠ 当前没有可确认的执行方案，或方案已过期。请先重新发起侦察分析。",
                        "intent": "thinking_loop",
                    })
                    sse_emit({
                        "type": "done",
                        "ok": False,
                        "response": "⚠ 当前没有可确认的执行方案，或方案已过期。请先重新发起侦察分析。",
                        "phase": "recon",
                        "intent": "thinking_loop",
                        "tool_calls": 0,
                        "iterations": 0,
                        "tool_fire": False,
                        "duration_ms": 0,
                        "needs_confirmation": False,
                    })
                    persist_turn(
                        "⚠ 当前没有可确认的执行方案，或方案已过期。请先重新发起侦察分析。",
                        intent="thinking_loop",
                        model_name=model,
                    )
                    queue.put_nowait("__DONE__")
                    return

                if intent_id == "governance_action":
                    started_at = time.time()
                    _, gov_payload = self._handle_governance_action(question, body)
                    response_text = gov_payload.get("answer", "")
                    if response_text:
                        sse_emit({
                            "type": "response",
                            "content": response_text,
                            "intent": "governance_action",
                        })
                    sse_emit({
                        "type": "done",
                        "ok": gov_payload.get("ok", False),
                        "response": response_text,
                        "phase": "exec",
                        "intent": "governance_action",
                        "execution": gov_payload.get("execution", {}),
                        "tool_calls": 1 if gov_payload.get("execution") else 0,
                        "iterations": 1,
                        "tool_fire": bool(gov_payload.get("execution")),
                        "duration_ms": int((time.time() - started_at) * 1000),
                    })
                    persist_turn(
                        response_text,
                        intent="governance_action",
                        model_name=model,
                        latency_ms=int((time.time() - started_at) * 1000),
                    )
                    queue.put_nowait("__DONE__")
                    return

                recon_only = not (is_confirm and pending)

                if not recon_only:
                    original_question = pending["question"]
                    prev_routing = pending.get("routing", {}) if isinstance(pending, dict) else {}
                    loop = ThinkingLoop(
                        config_id=config_id or prev_routing.get("model_config", ""),
                        model_override=model,
                        agent_id=agent_id or prev_routing.get("agent_id", ""),
                        recon_only=False,
                        session_id=session_id,
                        seed_trace_id=str(prev_routing.get("trace_id") or "").strip(),
                    )
                    exec_prompt = (
                        f"大王已确认执行以下方案。之前的分析：\n{pending.get('analysis', '')}\n\n"
                        f"原始需求：{original_question}\n\n请立即执行修改。"
                    )
                    result = loop.run(exec_prompt, on_event=sse_emit)
                    del self._pending_plans[session_id]
                    # W16：exec 到限——登记续跑态（“▶ 继续”接着跑）
                    if result.get("needs_continue"):
                        self._continue_states[session_id] = {"prompt": original_question, "phase": "exec"}
                else:
                    loop = ThinkingLoop(
                        config_id=config_id,
                        model_override=model,
                        agent_id=agent_id,
                        recon_only=True,
                        session_id=session_id,
                        seed_trace_id=str(body.get("trace_id") or "").strip(),
                    )
                    result = loop.run(effective_question, on_event=sse_emit)
                    # W16：recon 到限——登记续跑态（“▶ 继续”继续侦察）
                    if result.get("needs_continue"):
                        self._continue_states[session_id] = {"prompt": question, "phase": "recon"}

                    if result.get("ok"):
                        self._pending_plans[session_id] = {
                            "question": question,
                            "analysis": result.get("response", ""),
                            "routing": {
                                "agent_id": loop.agent_id or "",
                                "agent_name": self._agent_display_name(loop.agent_id),
                                "agent_self": self._agent_self_name(loop.agent_id),
                                "task_type": loop.task_type or "",
                                "model_config": loop._resolved_model_id or "",
                                "trace_id": getattr(loop, "_router_trace_id", "") or "",
                                "activation_id": getattr(loop, "_router_activation_id", "") or "",
                                **getattr(loop, "_router_bridge_context", {}),
                            },
                            "created_at": time.time(),
                            "expires_at": time.time() + self._PENDING_PLAN_TTL_SECONDS,
                            "status": "pending_confirm",
                        }
                        self._save_pending_plans()

                final_event = {
                    "type": "done",
                    "ok": result.get("ok", False),
                    "response": result.get("response", ""),
                    "phase": "exec" if not recon_only else "recon",
                    "session_id": session_id,
                    "routing": {
                        "agent_id": loop.agent_id or "",
                        "agent_name": self._agent_display_name(loop.agent_id),
                        "agent_self": self._agent_self_name(loop.agent_id),
                        "task_type": loop.task_type or "",
                        "model_config": loop._resolved_model_id or "",
                        "trace_id": getattr(loop, "_router_trace_id", "") or "",
                        "activation_id": getattr(loop, "_router_activation_id", "") or "",
                        **getattr(loop, "_router_bridge_context", {}),
                    },
                    "usage": result.get("usage", {}),
                    "tool_calls": result.get("tool_calls", 0),
                    "iterations": result.get("iterations", 0),
                    "tool_fire": result.get("tool_fire", bool(result.get("tool_calls"))),
                    "needs_continue": result.get("needs_continue", False),
                    "artifacts": result.get("artifacts", []),
                    "duration_ms": result.get("duration_ms", 0),
                    "needs_confirmation": result.get("needs_confirmation", False),
                }
                persist_turn(
                    result.get("response", ""),
                    intent="thinking_loop",
                    model_name=loop._resolved_model_id or model,
                    agent_key=loop.agent_id or "",
                    latency_ms=int(result.get("duration_ms", 0) or 0),
                )
                sse_emit(final_event)
                queue.put_nowait("__DONE__")
            except Exception as e:
                logger.error("thinking_stream 失败: %s", e, exc_info=True)
                try:
                    queue.put_nowait({"type": "error", "error": str(e)})
                except Exception:
                    pass
                queue.put_nowait("__DONE__")

        loop_exec = asyncio.get_event_loop().run_in_executor(None, run_in_thread)
        while True:
            try:
                evt = await asyncio.wait_for(queue.get(), timeout=25.0)
            except asyncio.TimeoutError:
                yield "data: " + json.dumps({
                    "type": "thinking",
                    "event": "stream_keepalive",
                    "message": "后台仍在执行，等待下一段门禁/路由/模型输出...",
                    "session_id": initial_session_id,
                }, ensure_ascii=False) + "\n\n"
                continue
            if evt == "__DONE__":
                yield "data: [DONE]\n\n"
                break
            yield f"data: {json.dumps(evt, ensure_ascii=False)}\n\n"
        await loop_exec

    def _handle_cursor_dispatch(self, intent_id: str, question: str, body: dict):
        """意图检测到开发/流水线任务时，分发到 cursor_driver 而非 LLM 问答。"""
        try:
            import sys as _s
            _s.path.insert(0, str(BASE_DIR))
            from scripts.driver.cursor_driver import CursorDriver
            driver = CursorDriver()
            status = driver.status
            requested_host = self._body_requests_execution_host(body)
            if requested_host == "ide" and not status["cli"]["available"]:
                return _json_response_data({
                    "ok": True,
                    "answer": "⚠ 检测到开发意图，但 Cursor IDE 未运行。请先打开 Cursor 并加载本项目。\n\n"
                              f"您的问题：{question}\n\n"
                              "我可以先用 LLM 分析方案，您确认后再执行。",
                    "intent": intent_id, "cursor_required": True,
                })
            scope = ["pipeline/", "workflow_studio/"] if intent_id == "pipeline_task" else None
            if not scope:
                import re as _re
                scope = _re.findall(
                    r'(?:[\w./-]+\.(?:py|js|ts|md|json|html|css|mdc|yaml|yml))',
                    question)
            action = "plumber_execute" if intent_id == "pipeline_task" else "agent_execute"
            task = {
                "action": action,
                "prompt": question,
                "scope": scope,
                "model": "claude-opus-4-6",
                "agent_id": str(body.get("agent_id") or "cursor-driver"),
                "agent_name": str(body.get("agent_name") or "Cursor 驱动"),
            }
            task = self._merge_cursor_task_from_body(task, body)
            # W11（契约 §四）：执行手三拍 —— route 前置（激活执行手，gate 方能放行）
            self._cursor_three_beat_route(task)
            result = driver.dispatch(task)
            # W11：return 后置（按执行结果归航；挂起待确认记 partial）
            self._cursor_three_beat_return(task, result)
            mode = result.get("mode", "")
            if mode == "awaiting_confirmation":
                answer = result.get("message", "")
                return _json_response_data({
                    "ok": True, "answer": answer,
                    "intent": intent_id, "task_id": result.get("task_id"),
                    "awaiting_confirmation": True, "cursor_result": result,
                })
            if mode == "ops_direct":
                act_count = result.get("actions_count", 0)
                results_preview = []
                for r in result.get("results", [])[:5]:
                    if r.get("type") == "report":
                        results_preview.append(f"  - {r.get('message', '')[:100]}")
                    elif r.get("status") == "written":
                        results_preview.append(f"  - 写入: {r.get('path')}")
                    elif r.get("status") == "appended":
                        results_preview.append(f"  - 追加: {r.get('path')}")
                    elif r.get("status") == "executed":
                        results_preview.append(f"  - 命令: {r.get('command', '')[:60]}")
                    elif r.get("status") == "skipped":
                        results_preview.append(f"  - 跳过: {r.get('path')} ({r.get('reason')})")
                detail = "\n".join(results_preview) if results_preview else "（无操作）"
                answer = (f"🔧 运维直执行完成 ({act_count} 项操作)\n\n"
                          f"{detail}")
            elif mode == "ops_llm_failed":
                answer = result.get("message", "LLM 不可用")
            elif mode == "ops_report":
                answer = f"📋 运维分析报告：\n\n{result.get('message', '')[:2000]}"
            elif mode == "forwarded_auto":
                ctx_k = result.get("context_tokens", 0) // 1000
                new_flag = " (新窗口)" if result.get("new_chat") else ""
                preview = self._clean_prompt_preview(result.get('prompt_preview', question))[:120]
                answer = (f"✅ 任务已送达 Cursor Agent Chat{new_flag}\n\n"
                          f"**任务**：{preview}\n\n"
                          f"上下文已用: ~{ctx_k}k tokens\n\n"
                          f"实时进度请查看执行面板（Cursor 会写入执行日志）。")
            elif mode == "forwarded_manual":
                preview = self._clean_prompt_preview(result.get('prompt_preview', question))[:120]
                answer = (f"📋 任务已写入 `.tmp_cursor_prompt.md`\n\n"
                          f"请打开 Cursor Agent Chat 粘贴执行。\n\n"
                          f"**任务预览**：{preview}")
            elif result.get("fallback_from_headless"):
                why = (result.get("headless_error") or "")[:280]
                preview = self._clean_prompt_preview(
                    result.get('prompt_preview', question))[:120]
                answer = (
                    f"⚠ 无头执行未成功（{why}），已回退为 Cursor IDE 交接。\n\n"
                    f"**任务预览**：{preview}")
                if mode == "forwarded_auto":
                    answer += "\n\n✅ 已尝试自动粘贴到 Agent Chat。"
            elif mode == "headless":
                out = (result.get("stdout") or result.get("message") or "")[:1500]
                answer = f"🖥 无头 Agent 已完成。\n\n```\n{out}\n```"
            elif result.get("ok"):
                answer = "✅ 执行完毕。"
                if result.get("stdout"):
                    answer += f"\n\n```\n{result['stdout'][:1000]}\n```"
            else:
                answer = f"❌ 执行失败：{result.get('error', '未知错误')}"
            # W11（契约 §五）：附执行台深链（8099 控制台——执行进度/接管/截图在彼处）
            answer = (answer or "") + "\n\n[打开执行台（8099 控制台）](http://127.0.0.1:8099/)"
            return _json_response_data({
                "ok": True, "answer": answer,
                "intent": intent_id, "cursor_result": result,
            })
        except Exception as e:
            logger.error("cursor dispatch failed: %s", e, exc_info=True)
            return _json_response_data({
                "ok": True,
                "answer": f"⚠ Cursor 驱动调用异常：{e}\n\n您的问题将改为 LLM 对话模式处理。",
                "intent": intent_id,
            })

    # ── W11（ADR-0388 契约 §四）：执行手三拍 —— route 前置 / return 后置（两入口同轨）──
    @staticmethod
    def _cursor_three_beat_route(task: Dict[str, Any]) -> Dict[str, Any]:
        """派发前 route(cursor-driver)：激活执行手 → agent_active（gate 拒绝条件即“须先 route”）。

        失败不抛：如实记入 task['route_evidence'].ok=False（可观测，不兜底不装懂）。
        """
        evidence: Dict[str, Any] = {"ok": False}
        try:
            from king_console.execution_gate import run_agent_router_route

            info = run_agent_router_route(
                "cursor-driver", context=str((task or {}).get("prompt") or ""))
            evidence = {
                "ok": bool(info.get("ok")),
                "activation_id": info.get("activation_id") or "",
                "trace_id": info.get("trace_id") or "",
                "gate": info.get("gate") or "",
            }
        except Exception as e:
            logger.warning("cursor-driver route failed: %s", e)
            evidence = {"ok": False, "error": str(e)[:200]}
        task["route_evidence"] = evidence
        return evidence

    @staticmethod
    def _cursor_three_beat_return(task: Dict[str, Any], result: Dict[str, Any]) -> None:
        """派发后 return：按执行结果归航（三态）——ok→success；awaiting_confirmation→partial；否则 failed。"""
        try:
            from king_console.execution_gate import run_agent_router_return

            res = result or {}
            mode = str(res.get("mode") or "")
            if res.get("ok") and mode == "awaiting_confirmation":
                status = "partial"
            elif res.get("ok"):
                status = "success"
            else:
                status = "failed"
            act = str(((task or {}).get("route_evidence") or {}).get("activation_id") or "")
            info = run_agent_router_return(status, activation_id=act)
            task["return_evidence"] = {
                "ok": bool(info.get("ok")), "status": status,
                "trace_id": info.get("trace_id") or "",
            }
        except Exception as e:
            logger.warning("cursor-driver return failed: %s", e)

    @staticmethod
    def _dispatch_action_requires_gate(action: str) -> bool:
        """与 cursor 执行任务相关的 action 需先过 agent_router gate（HTTP 层）。"""
        a = (action or "").strip().lower()
        return a in ("agent_execute", "plumber_execute", "confirm_forward")

    def _api_execution_dispatch(self, body: dict):
        """POST /api/execution/dispatch — 分发执行任务到 cursor_driver。

        当 ``SIQQIS_8099_DISPATCH_GATE_ENFORCED`` 非 off 时，对 agent_execute /
        plumber_execute / confirm_forward 先执行 ``agent_router gate``；若
        ``execution_guard.allow_execute`` 为 False 则 403（与 thinking_loop 硬门一致）。
        关闭门禁：``set SIQQIS_8099_DISPATCH_GATE_ENFORCED=0``（仅本机/CI）。
        """
        try:
            from king_console.execution_gate import (
                dispatch_allowed_by_gate,
                gate_enforcement_enabled,
                run_agent_router_gate,
            )

            safe = self._sanitize_execution_dispatch_body(body)
            action = str(safe.get("action") or "")
            safe["source_entry"] = "execution_dispatch"
            # W11（契约 §四）：执行手三拍 —— route 必须先于 gate 复核
            #（gate 拒绝条件：“须先 route 成功并使专工进入 agent_active”）
            self._cursor_three_beat_route(safe)
            gate_data: Dict[str, Any] = {}
            if (
                gate_enforcement_enabled()
                and self._dispatch_action_requires_gate(action)
            ):
                try:
                    gate_data = run_agent_router_gate()
                except Exception as e:
                    logger.warning("execution dispatch gate failed: %s", e)
                    failed_context = build_context_packet(safe, {})
                    return _json_response_data(
                        {
                            "ok": False,
                            "error": "gate_unavailable",
                            "message": (
                                "无法执行 agent_router gate，已阻断分发。"
                                f" 详情：{str(e)[:800]}"
                            ),
                            "context_packet": failed_context,
                            "entry_contract": build_entry_contract(
                                source_entry="execution_dispatch",
                                execution_host=str(safe.get("execution_host") or ""),
                                actor_identity={
                                    "agent_id": safe.get("agent_id") or "",
                                    "agent_name": safe.get("agent_name") or "",
                                    "source": "dispatch_blocked",
                                },
                            ),
                        },
                        503,
                    )
                allowed, reason = dispatch_allowed_by_gate(gate_data)
                safe["context_packet"] = build_context_packet(safe, gate_data)
                safe["entry_contract"] = build_entry_contract(
                    source_entry="execution_dispatch",
                    execution_host=str(safe.get("execution_host") or ""),
                    gate_data=gate_data,
                )
                if not allowed:
                    guard = gate_data.get("execution_guard")
                    brief = gate_data.get("brief") if isinstance(
                        gate_data.get("brief"), dict) else {}
                    return _json_response_data(
                        {
                            "ok": False,
                            "error": "gate_blocked",
                            "message": (
                                "agent_router gate 拒绝执行：须先 route 成功并使专工进入 "
                                "agent_active 后再从 8099 分发执行。"
                                f" reason={reason}"
                            ),
                            "execution_guard": guard,
                            "gate_hint": brief.get("human_brief"),
                            "gate_posture": gate_data.get("gate"),
                            "context_packet": safe.get("context_packet"),
                            "entry_contract": safe.get("entry_contract"),
                        },
                        403,
                    )
            else:
                safe["context_packet"] = build_context_packet(safe, gate_data)
                safe["entry_contract"] = build_entry_contract(
                    source_entry="execution_dispatch",
                    execution_host=str(safe.get("execution_host") or ""),
                    gate_data=gate_data,
                    actor_identity={
                        "agent_id": safe.get("agent_id") or "",
                        "agent_name": safe.get("agent_name") or "",
                        "source": "dispatch_task",
                    },
                )

            import sys as _s
            _s.path.insert(0, str(BASE_DIR))
            from scripts.driver.cursor_driver import CursorDriver
            driver = CursorDriver()
            driver_status = driver.status
            safe["host_health"] = driver_status.get("host_health") if isinstance(driver_status, dict) else {}
            result = driver.dispatch(safe)
            # W11（契约 §四）：return 后置（按执行结果归航）
            self._cursor_three_beat_return(safe, result)
            return _json_response_data(
                {
                    "ok": True,
                    **result,
                    "context_packet": safe.get("context_packet"),
                    "entry_contract": safe.get("entry_contract"),
                    "host_health": safe.get("host_health") or {},
                }
            )
        except Exception as e:
            logger.error("execution dispatch failed: %s", e, exc_info=True)
            return _json_response_data({"ok": False, "message": str(e)}, 500)

    def _api_execution_confirm(self, body: dict):
        """POST /api/execution/confirm — 确认高风险任务，走 forwarder。"""
        try:
            import sys as _s
            _s.path.insert(0, str(BASE_DIR))
            from scripts.driver.cursor_driver import CursorDriver
            driver = CursorDriver()
            task_id = body.get("task_id", "")
            result = driver.dispatch({
                "action": "confirm_forward",
                "confirm_task_id": task_id,
                "agent_id": "cursor-driver",
                "agent_name": "Cursor 驱动",
            })
            return _json_response_data(result)
        except Exception as e:
            return _json_response_data({"ok": False, "message": str(e)}, 500)

    def _api_execution_reject(self, body: dict):
        """POST /api/execution/reject — 拒绝高风险任务。"""
        try:
            import sys as _s
            _s.path.insert(0, str(BASE_DIR))
            from scripts.driver.cursor_driver import CursorDriver
            driver = CursorDriver()
            task_id = body.get("task_id", "")
            result = driver.reject_task(task_id)
            return _json_response_data(result)
        except Exception as e:
            return _json_response_data({"ok": False, "message": str(e)}, 500)

    def _api_cost_dashboard(self):
        """GET /api/cost/dashboard — 成本仪表盘。

        读取 chain_logs 统计 token 用量和费用估算。
        """
        try:
            from pathlib import Path
            from datetime import datetime, timezone
            chain_dir = BASE_DIR / "data" / "chain_logs"

            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            today_file = chain_dir / f"{today}.jsonl"

            total_tokens = 0
            total_calls = 0
            by_model: dict = {}
            by_agent: dict = {}
            entries = []

            if today_file.exists():
                for line in today_file.read_text(encoding="utf-8").strip().split("\n"):
                    if not line.strip():
                        continue
                    try:
                        entry = json.loads(line)
                        entries.append(entry)
                        usage = entry.get("usage", {})
                        tokens = usage.get("total_tokens", 0)
                        calls = usage.get("calls", 0)
                        total_tokens += tokens
                        total_calls += calls

                        model = entry.get("model_config", "unknown")
                        if model not in by_model:
                            by_model[model] = {"tokens": 0, "calls": 0}
                        by_model[model]["tokens"] += tokens
                        by_model[model]["calls"] += calls

                        agent = entry.get("agent_id", "unknown")
                        if agent not in by_agent:
                            by_agent[agent] = {"tokens": 0, "calls": 0, "tasks": 0}
                        by_agent[agent]["tokens"] += tokens
                        by_agent[agent]["calls"] += calls
                        by_agent[agent]["tasks"] += 1
                    except json.JSONDecodeError:
                        continue

            cost_rates = {
                "sub_brain": 0.0,
                "qwen235b_1777314480908": 0.0,  # 80b 小脑（旧别名 qwen235b_awq 已废弃，ADR-0071）
            }
            estimated_cost = 0.0
            for model, stats in by_model.items():
                rate = cost_rates.get(model, 0.001)
                model_cost = stats["tokens"] * rate / 10000
                stats["estimated_cost_usd"] = round(model_cost, 4)
                estimated_cost += model_cost

            return _json_response_data({
                "ok": True,
                "date": today,
                "total_tokens": total_tokens,
                "total_calls": total_calls,
                "total_tasks": len(entries),
                "estimated_cost_usd": round(estimated_cost, 4),
                "by_model": by_model,
                "by_agent": by_agent,
                "recent": entries[-5:] if entries else [],
            })
        except Exception as e:
            return _json_response_data({"ok": False, "error": str(e)}, 500)

    # ── Git 操作 API ──────────────────────────────────

    def _api_git_status_bar(self):
        """GET /api/git/status-bar — 完整 Git 状态栏（模拟 Cursor 底栏）。"""
        try:
            from king_console.tools.git_ops import git_status_bar
            return _json_response_data(git_status_bar())
        except Exception as e:
            return _json_response_data({"ok": False, "error": str(e)}, 500)

    def _api_git_branches(self):
        """GET /api/git/branches — 分支列表。"""
        try:
            from king_console.tools.git_ops import git_ops
            result = git_ops("branch_list")
            branches = []
            current = ""
            if result["ok"]:
                for line in result["stdout"].split("\n"):
                    line = line.strip()
                    if not line:
                        continue
                    is_current = line.startswith("*")
                    name = line.lstrip("* ").strip()
                    branches.append({"name": name, "current": is_current})
                    if is_current:
                        current = name
            return _json_response_data({
                "ok": True, "current": current,
                "branches": branches, "count": len(branches),
            })
        except Exception as e:
            return _json_response_data({"ok": False, "error": str(e)}, 500)

    def _api_git_log(self):
        """GET /api/git/log — 美化的 Git 提交历史。"""
        try:
            from king_console.tools.git_ops import git_ops
            result = git_ops("log_pretty")
            return _json_response_data({
                "ok": result.get("ok", False),
                "log": result.get("stdout", ""),
            })
        except Exception as e:
            return _json_response_data({"ok": False, "error": str(e)}, 500)

    def _api_git_action(self, body: dict):
        """POST /api/git/action — 执行 Git 操作。

        body: { action, message?, file_path?, branch_name? }
        """
        try:
            from king_console.tools.git_ops import git_ops
            action = body.get("action", "")
            if not action:
                return _json_response_data({"ok": False, "error": "缺少 action"}, 400)
            result = git_ops(
                action=action,
                message=body.get("message", ""),
                file_path=body.get("file_path", ""),
                branch_name=body.get("branch_name", ""),
            )
            return _json_response_data(result)
        except Exception as e:
            return _json_response_data({"ok": False, "error": str(e)}, 500)

    # ── TODO 任务看板 API ────────────────────────────

    _todo_items: List = []

    def _api_todo_list(self):
        """GET /api/todo/list — 当前任务列表。"""
        return _json_response_data({
            "ok": True,
            "items": self.__class__._todo_items,
            "counts": {
                "total": len(self.__class__._todo_items),
                "pending": sum(1 for t in self.__class__._todo_items if t.get("status") == "pending"),
                "in_progress": sum(1 for t in self.__class__._todo_items if t.get("status") == "in_progress"),
                "completed": sum(1 for t in self.__class__._todo_items if t.get("status") == "completed"),
            },
        })

    def _api_todo_update(self, body: dict):
        """POST /api/todo/update — 更新任务列表。

        body: { items: [{id, content, status}], merge?: bool }
        """
        try:
            items = body.get("items", [])
            merge = body.get("merge", False)

            if merge:
                existing = {t["id"]: t for t in self.__class__._todo_items}
                for item in items:
                    existing[item["id"]] = {**existing.get(item["id"], {}), **item}
                self.__class__._todo_items = list(existing.values())
            else:
                self.__class__._todo_items = items

            return _json_response_data({"ok": True, "count": len(self.__class__._todo_items)})
        except Exception as e:
            return _json_response_data({"ok": False, "error": str(e)}, 500)

    # ── GAP-04: 目标驱动 API ────────────────────────────────

    def _api_goals_list(self):
        try:
            from king_console.goal_driven import GoalDrivenEngine
            engine = GoalDrivenEngine()
            return _json_response_data({"ok": True, "goals": engine.list_goals()})
        except Exception as e:
            return _json_response_data({"ok": False, "error": str(e)}, 500)

    def _api_goals_create(self, body: dict):
        try:
            from king_console.goal_driven import GoalDrivenEngine
            engine = GoalDrivenEngine()
            goal = engine.create_goal(
                description=body.get("description", ""),
                constraints=body.get("constraints", []),
                success_metrics=body.get("success_metrics", []),
            )
            return _json_response_data({"ok": True, "goal_id": goal.id, "status": goal.status.value})
        except Exception as e:
            return _json_response_data({"ok": False, "error": str(e)}, 500)

    # ── GAP-02: 并行任务 API ────────────────────────────────

    def _api_parallel_status(self):
        try:
            from king_console.task_scheduler import get_scheduler
            return _json_response_data({"ok": True, **get_scheduler().status()})
        except Exception as e:
            return _json_response_data({"ok": False, "error": str(e)}, 500)

    def _api_parallel_submit(self, body: dict):
        try:
            from king_console.task_scheduler import get_scheduler
            tasks = body.get("tasks", [])
            if not tasks:
                return _json_response_data({"ok": False, "error": "tasks 不能为空"}, 400)
            scheduler = get_scheduler()
            pts = scheduler.submit_batch(tasks)
            return _json_response_data({
                "ok": True,
                "submitted": len(pts),
                "task_ids": [t.task_id for t in pts],
            })
        except Exception as e:
            return _json_response_data({"ok": False, "error": str(e)}, 500)

    # ── GAP-06: 动态路由 API ────────────────────────────────

    def _api_router_profiles(self):
        try:
            from king_console.dynamic_router import get_dynamic_router
            profiles = get_dynamic_router().get_profiles()
            return _json_response_data({"ok": True, "profiles": profiles})
        except Exception as e:
            return _json_response_data({"ok": False, "error": str(e)}, 500)

    # ── GAP-05: 进化仪表盘 API ──────────────────────────────

    def _api_evolution_dashboard(self):
        try:
            from king_console.evolution_engine import get_evolution_engine
            return _json_response_data({"ok": True, **get_evolution_engine().dashboard()})
        except Exception as e:
            return _json_response_data({"ok": False, "error": str(e)}, 500)

    def _api_evolution_create(self, body: dict):
        try:
            from king_console.evolution_engine import get_evolution_engine
            engine = get_evolution_engine()
            obj = engine.create_objective(
                metric_name=body.get("metric_name", ""),
                description=body.get("description", ""),
                target_value=float(body.get("target_value", 0)),
                direction=body.get("direction", "lower_is_better"),
            )
            return _json_response_data({"ok": True, "objective_id": obj.id})
        except Exception as e:
            return _json_response_data({"ok": False, "error": str(e)}, 500)

    # ── GAP-07: 上下文优化器 API ────────────────────────────

    def _api_context_optimizer_status(self):
        try:
            from king_console.context_optimizer import get_context_optimizer
            opt = get_context_optimizer()
            strategy = opt.get_active_strategy()
            return _json_response_data({
                "ok": True,
                "active_strategy": strategy.to_dict(),
                "has_experiment": opt._experiment_id is not None,
            })
        except Exception as e:
            return _json_response_data({"ok": False, "error": str(e)}, 500)

    def _api_context_experiment(self, body: dict):
        try:
            from king_console.context_optimizer import get_context_optimizer
            opt = get_context_optimizer()
            action = body.get("action", "start")
            if action == "start":
                variant = opt.suggest_variant()
                exp_id = opt.start_experiment(variant)
                return _json_response_data({"ok": True, "experiment_id": exp_id,
                                            "variant": variant.to_dict()})
            elif action == "analyze":
                result = opt.analyze_experiment()
                return _json_response_data({"ok": True, **result})
            elif action == "adopt":
                result = opt.auto_adopt()
                return _json_response_data({"ok": True, **result})
            else:
                return _json_response_data({"ok": False, "error": f"未知 action: {action}"}, 400)
        except Exception as e:
            return _json_response_data({"ok": False, "error": str(e)}, 500)
