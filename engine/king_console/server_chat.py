"""对话会话、配置、任务队列与动作 API 处理方法 (ChatMixin)。"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse
from typing import Dict

from king_console.server_shared import (
    _json_response, _json_response_data, _read_json, _write_json,
    BASE_DIR, DATA_DIR, CONFIG_FILE, HEARTBEAT_FILE,
    TASK_QUEUE_DIR, POLICY_FILE,
    logger,
)


class ChatMixin:
    """Mixin: 对话会话、配置管理、任务队列、快捷动作。"""

    def _api_chat_sessions(self):
        """GET /api/chat/sessions — 列出最近对话会话。"""
        try:
            from king_console.chat_store import list_sessions
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            limit = min(int(qs.get("limit", [50])[0]), 200)
            offset = max(int(qs.get("offset", [0])[0]), 0)
            sessions = list_sessions(limit=limit, offset=offset)
            for s in sessions:
                for k in ("created_at", "updated_at"):
                    if s.get(k):
                        s[k] = str(s[k])
            return _json_response_data({"ok": True, "sessions": sessions})
        except Exception:
            return _json_response_data({"ok": False, "message": "获取会话列表失败"})

    def _api_chat_session_messages(self, session_id: str):
        """GET /api/chat/session/<id> — 获取某个会话的消息。"""
        import re as _re
        if not _re.match(r'^[\w\-]{1,100}$', session_id):
            return _json_response_data({"ok": False, "message": "无效的 session_id"})
        try:
            from king_console.chat_store import get_session_messages
            messages = get_session_messages(session_id, limit=200)
            for m in messages:
                if m.get("ts"):
                    m["ts"] = str(m["ts"])
            return _json_response_data({"ok": True, "session_id": session_id, "messages": messages})
        except Exception:
            return _json_response_data({"ok": False, "message": "获取会话消息失败"})

    def _api_chat_history(self, session_id: str = None, source: str = None, limit: int = 50):
        """GET /api/chat/history — 统一对话历史（与主服务契约一致，8099 独立可用）。"""
        try:
            from king_console.chat_store import list_sessions, get_session_messages
        except ImportError:
            return _json_response_data({"ok": False, "message": "chat_store 不可用"})
        limit = min(max(int(limit), 1), 200)
        if session_id:
            messages = get_session_messages(session_id, limit=limit)
            for m in messages:
                if m.get("ts"):
                    m["ts"] = str(m["ts"])
            return _json_response_data({"ok": True, "session_id": session_id, "messages": messages})
        sessions = list_sessions(limit=limit)
        if source:
            sessions = [s for s in sessions if s.get("source") == source]
        for s in sessions:
            for k in ("created_at", "updated_at"):
                if s.get(k):
                    s[k] = str(s[k])
        return _json_response_data({"ok": True, "sessions": sessions})

    def _api_chat_poll(self, session_id: str, after_id: int = 0):
        """GET /api/chat/poll — 双端实时同步轮询（id > after_id 的新消息）。"""
        try:
            from king_console.chat_store import get_new_messages
        except ImportError:
            return _json_response_data({"ok": False, "message": "chat_store 不可用"})
        messages = get_new_messages(session_id, after_id, limit=50)
        for m in messages:
            if m.get("ts"):
                m["ts"] = str(m["ts"])
        return _json_response_data({"ok": True, "messages": messages})

    def _api_chat_sync_state(self, source: str = None, session_id: str = None):
        """GET /api/chat/sync-state — 仅同步指定 session，避免新页面误认领全局最近会话。"""
        try:
            from king_console.chat_store import get_session, get_session_messages
        except ImportError:
            return _json_response_data({"ok": False, "message": "chat_store 不可用"})

        if not session_id:
            return _json_response_data({"ok": True, "has_session": False, "session_id": "", "latest_message_id": 0})

        latest = get_session(session_id)
        if not latest:
            return _json_response_data({"ok": True, "has_session": False, "session_id": "", "latest_message_id": 0})
        if source and latest.get("source") != source:
            return _json_response_data({"ok": True, "has_session": False, "session_id": "", "latest_message_id": 0})

        session_id = latest.get("id", "") or ""
        latest_message_id = 0
        if session_id:
            try:
                messages = get_session_messages(session_id, limit=1)
                if messages:
                    latest_message_id = int(messages[-1].get("id") or 0)
            except Exception:
                latest_message_id = 0
        for k in ("created_at", "updated_at"):
            if latest.get(k):
                latest[k] = str(latest[k])
        return _json_response_data({
            "ok": True,
            "has_session": bool(session_id),
            "session_id": session_id,
            "latest_message_id": latest_message_id,
            "session": latest,
        })

    def _api_chat_stats(self):
        """GET /api/chat/stats — 对话统计（日均轮数、意图分布）。"""
        try:
            from king_console.chat_store import get_daily_stats
            stats = get_daily_stats(days=7)
            for s in stats:
                if s.get("day"):
                    s["day"] = str(s["day"])
            return _json_response_data({"ok": True, "stats": stats})
        except Exception:
            return _json_response_data({"ok": False, "message": "获取对话统计失败"})

    def _api_chat_system_prompt_get(self):
        """GET /api/chat/system-prompt — 获取系统提示词版本列表及当前内容。"""
        try:
            from king_console.chat_engine import get_system_prompt_versions
            data = get_system_prompt_versions()
            return _json_response_data({"ok": True, **data})
        except Exception as e:
            return _json_response_data({"ok": False, "message": str(e)}, 500)

    def _api_chat_system_prompt_put(self, body: dict):
        """PUT /api/chat/system-prompt — 切换激活版本或新增版本。"""
        try:
            from king_console.chat_engine import (
                _load_system_prompts_config,
                SYSTEM_PROMPTS_FILE,
            )
            cfg = _load_system_prompts_config()
            if not cfg:
                cfg = {"active": "v1", "default": "v1", "versions": {}}

            if "active" in body:
                vid = str(body["active"]).strip()
                if vid in cfg.get("versions", {}):
                    cfg["active"] = vid
            if "version_id" in body and "content" in body:
                vid = str(body["version_id"]).strip()
                if vid:
                    versions = cfg.get("versions", {})
                    versions[vid] = {
                        "content": body["content"],
                        "description": body.get("description", ""),
                        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                    }
                    cfg["versions"] = versions

            SYSTEM_PROMPTS_FILE.parent.mkdir(parents=True, exist_ok=True)
            if _write_json(SYSTEM_PROMPTS_FILE, cfg):
                return _json_response_data({"ok": True, "active": cfg.get("active"), "message": "已更新"})
            else:
                return _json_response_data({"ok": False, "message": "写入失败"}, 500)
        except Exception as e:
            return _json_response_data({"ok": False, "message": str(e)}, 500)

    def _api_chat_intent_metrics(self):
        """GET /api/chat/intent-metrics — 意图分类统计（误分类率监控）。"""
        try:
            from urllib.parse import parse_qs, urlparse
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            days = min(int(qs.get("days", [7])[0]), 90)
            from king_console.services.intent_classifier import get_intent_metrics
            data = get_intent_metrics(days)
            return _json_response_data(data)
        except Exception as e:
            return _json_response_data({"ok": False, "message": str(e)}, 500)

    def _api_chat_quality_metrics(self):
        """GET /api/chat/quality-metrics — 对话质量指标。"""
        try:
            from urllib.parse import parse_qs, urlparse
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            days = min(int(qs.get("days", [7])[0]), 90)
            from king_console.chat_store import get_quality_metrics
            data = get_quality_metrics(days)
            return _json_response_data(data)
        except Exception as e:
            return _json_response_data({"ok": False, "message": str(e)}, 500)

    def _api_config_get(self):
        cfg = _read_json(CONFIG_FILE) or {}
        key = cfg.get("llm_api_key", "")
        if len(key) > 8:
            key = key[:4] + "****" + key[-4:]
        llm_params = cfg.get("llm_params", {})
        try:
            from config.sub_brain import SUB_BRAIN_MODEL
            default_llm_model = SUB_BRAIN_MODEL
        except ImportError:
            default_llm_model = "frob/qwen3-coder-next:80b-a3b-q4_K_M"
        safe_cfg = {
            "llm_api_key_masked": key,
            "has_api_key": bool(cfg.get("llm_api_key")) or bool(cfg.get("api_config_id")),
            "llm_model": cfg.get("llm_model") or default_llm_model,
            "llm_endpoint": cfg.get("llm_endpoint", ""),
            "llm_params": {
                "temperature": llm_params.get("temperature", 0.7),
                "max_tokens": llm_params.get("max_tokens", 2048),
                "top_p": llm_params.get("top_p", 0.9),
                "reasoning_effort": llm_params.get("reasoning_effort", ""),
                "stream": llm_params.get("stream", False),
                "enable_tool_calling": llm_params.get("enable_tool_calling", False),
            },
            "evolution_interval_minutes": cfg.get("evolution_interval_minutes", 30),
            "auto_apply_level": cfg.get("auto_apply_level", "L1"),
            "console_port": cfg.get("console_port", 8099),
        }
        policy = _read_json(POLICY_FILE) or {}
        rules_summary = {}
        for k, v in policy.get("rules", {}).items():
            rules_summary[k] = v.get("description", k)
        safe_cfg["policy_rules_summary"] = rules_summary
        return _json_response_data(safe_cfg)

    def _api_config_save(self, body: dict):
        cfg = _read_json(CONFIG_FILE) or {}
        if "llm_api_key" in body and body["llm_api_key"]:
            cfg["llm_api_key"] = body["llm_api_key"]
        if "llm_model" in body:
            cfg["llm_model"] = body["llm_model"]
        if "llm_endpoint" in body:
            cfg["llm_endpoint"] = body["llm_endpoint"]
        if "llm_params" in body and isinstance(body["llm_params"], dict):
            params = cfg.get("llm_params", {})
            bp = body["llm_params"]
            if "temperature" in bp:
                try:
                    params["temperature"] = float(bp["temperature"])
                except (ValueError, TypeError):
                    pass
            if "max_tokens" in bp:
                try:
                    params["max_tokens"] = int(bp["max_tokens"]) if bp["max_tokens"] else 0
                except (ValueError, TypeError):
                    pass
            if "top_p" in bp:
                try:
                    params["top_p"] = float(bp["top_p"])
                except (ValueError, TypeError):
                    pass
            if "reasoning_effort" in bp:
                params["reasoning_effort"] = bp["reasoning_effort"]
            if "stream" in bp:
                params["stream"] = bp["stream"] in (True, "true", "True", 1)
            if "enable_tool_calling" in bp:
                params["enable_tool_calling"] = bp["enable_tool_calling"] in (True, "true", "True", 1)
            cfg["llm_params"] = params
        if "evolution_interval_minutes" in body:
            try:
                cfg["evolution_interval_minutes"] = int(body["evolution_interval_minutes"])
            except (ValueError, TypeError):
                pass
        if "auto_apply_level" in body:
            cfg["auto_apply_level"] = body["auto_apply_level"]
        if _write_json(CONFIG_FILE, cfg):
            return _json_response_data({"ok": True, "message": "配置已保存"})
        else:
            return _json_response_data({"ok": False, "message": "保存失败"}, 500)

    def _api_tasks_get(self):
        TASK_QUEUE_DIR.mkdir(parents=True, exist_ok=True)
        tasks = []
        for f in sorted(TASK_QUEUE_DIR.glob("*.json"), reverse=True)[:20]:
            t = _read_json(f)
            if t:
                t["_filename"] = f.name
                tasks.append(t)
        return _json_response_data({"tasks": tasks})

    def _api_tasks_submit(self, body: dict):
        task_type = body.get("task_type", "read_status")
        TASK_QUEUE_DIR.mkdir(parents=True, exist_ok=True)
        task = {
            "task_id": str(uuid.uuid4()),
            "task_type": task_type,
            "payload": body.get("payload", {}),
            "submitted_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "source": "console",
        }
        fname = f"{datetime.now().strftime('%Y%m%d%H%M%S')}_{task['task_id'][:8]}.json"
        if _write_json(TASK_QUEUE_DIR / fname, task):
            return _json_response_data({"ok": True, "task_id": task["task_id"]})
        else:
            return _json_response_data({"ok": False, "message": "任务提交失败"}, 500)

    def _api_action(self, body: dict):
        action = body.get("action", "")
        hb = _read_json(HEARTBEAT_FILE) or {}
        if action == "pause":
            hb["status"] = "paused"
            _write_json(HEARTBEAT_FILE, hb)
            return _json_response_data({"ok": True, "message": "已暂停"})
        elif action == "resume":
            hb["status"] = "running"
            _write_json(HEARTBEAT_FILE, hb)
            return _json_response_data({"ok": True, "message": "已恢复"})
        elif action == "trigger_governance":
            import subprocess, sys
            try:
                remediate_summary = ""
                try:
                    rp = subprocess.run(
                        [sys.executable, "scripts/governance/governance_auto_remediate.py"],
                        capture_output=True,
                        text=True,
                        timeout=15,
                        cwd=str(BASE_DIR),
                        encoding="utf-8",
                        errors="replace",
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                    if rp.returncode == 0 and rp.stdout.strip():
                        import json as _json
                        rd = _json.loads(rp.stdout)
                        acts = rd.get("actions", [])
                        if acts:
                            remediate_summary = "🔧 自动修复: " + "; ".join(acts) + "\n"
                except Exception:
                    pass

                import os as _os
                _gov_env = {**_os.environ, "SIQQIS_WRITER_ID": "king_console_server_chat"}
                proc = subprocess.run(
                    [sys.executable, "scripts/governance/governance_health_check.py", "--full"],
                    capture_output=True,
                    text=True,
                    timeout=30,
                    cwd=str(BASE_DIR),
                    env=_gov_env,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                ok = proc.returncode in (0, 1)
                out_tail = proc.stdout[-500:] if proc.stdout else ""
                gov_detail = {}
                if ok:
                    try:
                        lc = _read_json(DATA_DIR / "governance" / "latest_check.json")
                        if lc:
                            gov_detail["score"] = lc.get("governance_score")
                            gov_detail["passed"] = lc.get("passed")
                            gov_detail["total"] = lc.get("total_checks")
                            fails = [c["check"] for c in lc.get("checks", [])
                                     if c.get("status") == "fail"]
                            warns = [c["check"] for c in lc.get("checks", [])
                                     if c.get("status") == "warn"]
                            if fails:
                                gov_detail["fails"] = fails
                            if warns:
                                gov_detail["warns"] = warns
                    except Exception:
                        pass

                score = gov_detail.get('score', '?')
                passed = gov_detail.get('passed', '?')
                total = gov_detail.get('total', '?')
                msg = f"{remediate_summary}治理评分 {score}/100, 通过 {passed}/{total}"
                if gov_detail.get("fails"):
                    msg += f"\n❌ 未通过: {', '.join(gov_detail['fails'])}"
                if gov_detail.get("warns"):
                    msg += f"\n⚠️ 警告: {', '.join(gov_detail['warns'])}"
                return _json_response_data({
                    "ok": ok,
                    "message": msg if ok else f"执行失败(exit {proc.returncode})",
                    "output": out_tail,
                    **gov_detail,
                })
            except subprocess.TimeoutExpired:
                return _json_response_data({"ok": False, "message": "治理检查超时（45s）"})
            except Exception as e:
                return _json_response_data({"ok": False, "message": f"执行异常: {str(e)[:200]}"})
        else:
            return _json_response_data({"ok": False, "message": f"未知操作: {action}"}, 400)
