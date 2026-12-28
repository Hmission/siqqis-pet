"""轻量 ReAct 工作台 · 会话 API / 持久审批 / ReAct / 上下文 / 收口测试。"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "engine"
for _p in (str(ENGINE), str(ENGINE / "siqqis_core" / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from fastapi.testclient import TestClient  # noqa: E402

from siqqis_core.api import llm_router  # noqa: E402
from siqqis_core.api.serve import create_standalone_app  # noqa: E402
from siqqis_core.services.siqqis import chat_context, chat_session_store as store, chat_tools  # noqa: E402


def _model_env(tmp: Path) -> dict:
    mf = tmp / "model_config.json"
    mf.write_text(json.dumps({
        "schema": "siqqis.model_config.v1", "provider": "openai_compatible",
        "endpoint": "http://127.0.0.1:9/v1", "model": "mock-model", "api_key": "sk-mock",
    }), encoding="utf-8")
    return {
        "SIQQIS_MODEL_CONFIG_FILE": str(mf),
        "SIQQIS_MODEL_CONFIGS_PATH": str(tmp / "no_center.json"),
        "SIQQIS_MEMORY_DB": str(tmp / "mem.db"),
        "SIQQIS_CHAT_DB": str(tmp / "chat.db"),
        "SIQQIS_CHAT_NATIVE_TOOLS": "0",
    }


def _fake_snapshot() -> dict:
    return {
        "schema": "siqqis.chat.system_snapshot.v1",
        "generated_at": "2026-12-28T00:00:00Z",
        "local_time": "2026-12-28T08:00:00+08:00",
        "host": {"available": True, "os": "Windows", "cpu": {"percent": 1.0, "logical_cores": 4},
                 "memory": {"percent": 20.0, "used_gb": 2.0, "total_gb": 8.0}, "disks": []},
        "governance": {"available": True, "governance_score": 90, "passed": 9, "failed": 0,
                       "total_checks": 9, "mode": "quick", "timestamp": "2026-12-28T00:00:00Z"},
        "scheduler": {"available": True, "cycles": 3, "invariants": {"status": "pass", "passed": 8, "failed": 0}},
        "firewall": {"available": True, "verdict": "quiet", "boundary": {"mode": "shadow"},
                     "offensive_configured_on": 0, "offensive_configured_total": 7,
                     "stranger_attempts": {"honey_triggered_24h": 0}},
        "knowledge": {"available": True, "memory": {"stats": {"total": 1, "deleted": 0}},
                      "knowledge_graph": {"counts": {"nodes": 1, "edges": 2}},
                      "nine_d": {"available": False, "reason": "not_integrated"}},
        "projects": {"available": True, "counts": {"total": 0}},
        "outbox": {"available": True, "counts": {"raw_unread": 1}},
    }


class ChatReactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_standalone_app(profile="siqqis-core")
        cls.client = TestClient(cls.app)

    def _stream(self, question: str, session_id: str = "", **extra) -> str:
        payload = {"question": question, "history": [], **extra}
        if session_id:
            payload["session_id"] = session_id
        r = self.client.post("/api/llm/think-stream", json=payload)
        self.assertEqual(r.status_code, 200, r.text[:300])
        return r.text

    def test_session_lifecycle_history_persist_and_pagination(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _model_env(Path(tmp))

            async def fake_chat_once(cfg, messages):
                return "这是回答"

            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(llm_router, "_chat_once", fake_chat_once):
                r = self.client.post("/api/llm/think-stream", json={"question": "你好会话", "session_id": "sess-a"})
                self.assertIn('"session_id": "sess-a"', r.text)
                self.assertIn("这是回答", r.text)
                # 列表/搜索/历史/分页
                lst = self.client.get("/api/siqqis/chat/sessions").json()
                self.assertTrue(lst["ok"])
                self.assertEqual(lst["total"], 1)
                self.assertEqual(lst["sessions"][0]["id"], "sess-a")
                self.assertEqual(lst["sessions"][0]["title"], "你好会话")
                hist = self.client.get("/api/siqqis/chat/history", params={"session_id": "sess-a"}).json()
                self.assertEqual([m["role"] for m in hist["messages"]], ["user", "assistant"])
                msgs = self.client.get("/api/siqqis/chat/sessions/sess-a/messages", params={"limit": 1}).json()
                self.assertEqual(msgs["count"], 1)
                self.assertTrue(msgs["has_more"])
                self.assertEqual(msgs["total"], 2)
                # 改名 / 置顶 / 归档 / 恢复
                patched = self.client.patch("/api/siqqis/chat/sessions/sess-a", json={"title": "系统巡检", "pinned": True}).json()
                self.assertEqual(patched["session"]["title"], "系统巡检")
                self.assertTrue(patched["session"]["pinned"])
                self.client.patch("/api/siqqis/chat/sessions/sess-a", json={"mode": "governance", "permission": "readonly"})
                self.client.patch("/api/siqqis/chat/sessions/sess-a", json={"status": "archived"})
                self.assertEqual(self.client.get("/api/siqqis/chat/sessions", params={"status": "archived"}).json()["total"], 1)
                self.assertEqual(self.client.get("/api/siqqis/chat/sessions", params={"status": "active"}).json()["total"], 0)
                self.client.patch("/api/siqqis/chat/sessions/sess-a", json={"status": "active"})
                detail = self.client.get("/api/siqqis/chat/sessions/sess-a").json()
                event_names = [e["event"] for e in detail["events"]]
                for ev in ("created", "title_updated", "mode_changed", "permission_changed"):
                    self.assertIn(ev, event_names)
                self.assertIn("cache_tokens", detail["usage"])
                self.assertIn("usage", lst)
                self.assertEqual(self.client.patch("/api/siqqis/chat/sessions/sess-a", json={"permission": "autonomous"}).status_code, 400)
                # 软删 → 不可见 → 彻底删
                d1 = self.client.delete("/api/siqqis/chat/sessions/sess-a").json()
                self.assertTrue(d1["ok"])
                self.assertEqual(self.client.get("/api/siqqis/chat/sessions/sess-a").status_code, 404)
                d2 = self.client.delete("/api/siqqis/chat/sessions/sess-a", params={"purge": "true"}).json()
                self.assertTrue(d2["purged"])
                self.assertEqual(store.count_messages("sess-a"), 0)

    def test_persistent_approval_confirm_without_memory_and_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _model_env(Path(tmp))
            with mock.patch.dict(os.environ, env, clear=True):
                # 1) 部署防壁 → 持久审批；清掉内存台账模拟进程重启 → 仍可确认
                t1 = self._stream("部署防壁", "sess-b")
                self.assertIn('"needs_confirmation": true', t1)
                approval = store.get_pending_approval("sess-b")
                self.assertIsNotNone(approval)
                self.assertEqual(approval["tool"], "firewall_action")
                with mock.patch.object(chat_tools, "execute_confirmed_action",
                                       return_value={"ok": True, "message": "deploy ok", "action": "deploy"}) as exec_mock, \
                        mock.patch.object(chat_tools, "_firewall_summary", return_value={"available": False}):
                    t2 = self._stream("确认", "sess-b")
                    self.assertIn("已执行", t2)
                    self.assertEqual(exec_mock.call_count, 1)
                    self.assertIsNone(store.get_pending_approval("sess-b"))
                    self.assertEqual(store.get_approval(approval["id"])["status"], "executed")
                # 2) 取消
                t3 = self._stream("重建知识图谱", "sess-c")
                self.assertIn('"needs_confirmation": true', t3)
                with mock.patch.object(chat_tools, "execute_confirmed_action") as exec_mock2:
                    t4 = self._stream("取消", "sess-c")
                    self.assertIn("已取消", t4)
                    self.assertEqual(exec_mock2.call_count, 0)
                    self.assertEqual(store.get_pending_approval("sess-c"), None)
                # 3) 审批接口决定
                t5 = self._stream("记住：偏好中文回答", "sess-d")
                self.assertIn('"needs_confirmation": true', t5)
                ap = store.get_pending_approval("sess-d")
                with mock.patch.object(chat_tools, "execute_confirmed_action",
                                       return_value={"ok": True, "entry": {"id": "mem-1", "title": "偏好中文回答", "content": "偏好中文回答"}}):
                    r = self.client.post(f"/api/siqqis/chat/approvals/{ap['id']}/decide", json={"decision": "approve"})
                self.assertEqual(r.status_code, 200, r.text)
                body = r.json()
                self.assertTrue(body["executed"])
                self.assertEqual(body["approval"]["status"], "executed")
                self.assertIsNone(store.get_pending_approval("sess-d"))

    def test_reasoning_tool_loop_and_runs_activity(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _model_env(Path(tmp))
            env.pop("SIQQIS_CHAT_NATIVE_TOOLS", None)
            calls = []

            async def fake_tools(cfg, messages, tool_specs):
                calls.append(len(messages))
                if len(calls) == 1:
                    return {
                        "content": "",
                        "tool_calls": [{"id": "c1", "name": "system_status", "arguments": {}}],
                        "reasoning": "先看实时系统状态",
                        "reasoning_ms": 1234,
                        "usage": {"input_tokens": 10, "output_tokens": 2, "total_tokens": 12, "estimated": False},
                    }
                return {"content": "系统整体正常", "tool_calls": [], "reasoning": "",
                        "usage": {"input_tokens": 20, "output_tokens": 5, "total_tokens": 25, "estimated": False}}

            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(chat_tools, "build_system_snapshot", return_value=_fake_snapshot()), \
                    mock.patch.object(chat_tools, "execute_tool", return_value={"ok": True, "sample": 1}), \
                    mock.patch.object(llm_router, "_chat_once_with_tools", fake_tools):
                text = self._stream("现在整体如何", "sess-r")
                self.assertIn('"kind": "reasoning"', text)
                self.assertIn("先看实时系统状态", text)
                self.assertIn('"tool": "system_status"', text)
                self.assertIn("系统整体正常", text)
                self.assertIn('"iterations": 2', text)
                runs = self.client.get("/api/siqqis/chat/sessions/sess-r/runs").json()
                self.assertTrue(runs["ok"])
                self.assertEqual(len(runs["runs"]), 1)
                steps = runs["runs"][0]["steps"]
                kinds = [s["kind"] for s in steps]
                self.assertIn("reasoning", kinds)
                self.assertIn("tool_call", kinds)
                self.assertIn("tool_result", kinds)
                self.assertEqual(runs["usage"]["total_tokens"], 37)
                self.assertEqual(runs["usage"]["estimated"], False)

    def test_readonly_permission_blocks_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _model_env(Path(tmp))
            with mock.patch.dict(os.environ, env, clear=True):
                created = self.client.post("/api/siqqis/chat/sessions", json={"permission": "readonly"}).json()
                sid = created["session"]["id"]
                text = self._stream("部署防壁", sid)
                self.assertIn("只读模式", text)
                self.assertNotIn('"needs_confirmation": true', text)
                self.assertIsNone(store.get_pending_approval(sid))
                self.assertEqual(self.client.get(f"/api/siqqis/chat/sessions/{sid}").json()["session"]["permission"], "readonly")

    def test_manual_compact_todos_closeout_and_memory_candidates(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _model_env(Path(tmp))
            with mock.patch.dict(os.environ, env, clear=True):
                sid = store.create_session()["id"]
                storage = store.list_messages(sid, limit=10)
                self.assertEqual(storage, [])
                for i in range(10):
                    store.add_message(sid, "user" if i % 2 == 0 else "assistant",
                                      f"第{i}轮：查看系统状态并汇总结果 " + "x" * 60)
                store.add_message(sid, "user", "记住：我偏好中文回答，以后都这样")
                store.add_message(sid, "assistant", "好的，已记下偏好。")
                # 手动压缩
                comp = self.client.post(f"/api/siqqis/chat/sessions/{sid}/compact", json={"keep_recent": 4}).json()
                self.assertTrue(comp["ok"])
                self.assertTrue(comp["compacted"])
                self.assertIn("较早对话摘要", comp["summary"])
                self.assertTrue(comp["checkpoint_id"].startswith("ckpt_"))
                sess = store.get_session(sid)
                self.assertTrue(sess["summary"])
                self.assertGreater(sess["summary_until_message_id"], 0)
                # 待办 API
                patched = self.client.patch(f"/api/siqqis/chat/sessions/{sid}/todos", json={
                    "items": [{"text": "核对治理告警"}, {"text": "检查防壁"}],
                }).json()
                self.assertEqual(len(patched["todos"]), 2)
                first_id = patched["todos"][0]["id"]
                upd = self.client.patch(f"/api/siqqis/chat/sessions/{sid}/todos", json={"id": first_id, "status": "done"}).json()
                self.assertEqual([t for t in upd["todos"] if t["id"] == first_id][0]["status"], "done")
                # 收口 + 交接摘要 + 记忆候选（不自动写 memories.db）
                closed = self.client.post(f"/api/siqqis/chat/sessions/{sid}/close", json={"handoff": True}).json()
                self.assertTrue(closed["ok"])
                self.assertTrue(closed["handoff"])
                self.assertIn("偏好中文", closed["summary"])
                self.assertTrue(any("偏好中文" in c["text"] for c in closed["memory_candidates"]))
                self.assertTrue(closed["checkpoint_id"].startswith("ckpt_"))
                self.assertIsNotNone(store.get_session(sid)["closed_at"])
                from database.bridges import memory_bridge

                self.assertEqual(memory_bridge.stats()["total"], 0)

    def test_auto_compact_threshold(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _model_env(Path(tmp))
            env["SIQQIS_CHAT_CONTEXT_BUDGET_TOKENS"] = "1200"
            with mock.patch.dict(os.environ, env, clear=True):
                sid = store.create_session()["id"]
                for i in range(20):
                    store.add_message(sid, "user" if i % 2 == 0 else "assistant", "内容" * 80)
                res = chat_context.maybe_auto_compact(sid)
                self.assertTrue(res["compacted"])
                self.assertEqual(res["kind"], "auto_compact")
                self.assertTrue(store.get_session(sid)["summary"])
                self.assertTrue(store.list_checkpoints(sid))

    def test_session_busy_and_recover(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _model_env(Path(tmp))
            with mock.patch.dict(os.environ, env, clear=True):
                sid = store.create_session()["id"]

                async def fake_chat_once(cfg, messages):
                    return "ok"

                # 首次进入让引擎完成恢复标记
                with mock.patch.object(llm_router, "_chat_once", fake_chat_once):
                    self.assertIn("ok", self._stream("第一句", sid))
                run = store.create_run(sid)
                text = self._stream("第二句", sid)
                self.assertIn("session_busy", text)
                # 模拟进程重启：把 running 留给恢复，下一轮应能继续
                store.update_run(run["id"], status="running")
                chat_react_mod = __import__("siqqis_core.services.siqqis.chat_react", fromlist=["*"])
                chat_react_mod._RECOVERED_PATHS.clear()
                with mock.patch.object(llm_router, "_chat_once", fake_chat_once):
                    text2 = self._stream("第三句", sid)
                self.assertIn("ok", text2)
                self.assertEqual(store.get_run(run["id"])["status"], "interrupted")

    def test_timeout_marks_waiting_continue(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _model_env(Path(tmp))
            env["SIQQIS_CHAT_TURN_TIMEOUT_S"] = "0.05"

            async def fake_slow(cfg, messages):
                await asyncio.sleep(0.25)
                return "太晚了"

            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(chat_tools, "build_system_snapshot", return_value=_fake_snapshot()), \
                    mock.patch.object(llm_router, "_chat_once", fake_slow):
                text = self._stream("慢问题", "sess-timeout")
                self.assertIn('"needs_continue": true', text)
                self.assertIn("已完成的工作已保留", text)
                run = store.get_latest_run("sess-timeout")
                self.assertEqual(run["status"], "waiting_continue")
                self.assertEqual(run["checkpoint"]["reason"], "total_timeout")

    def test_client_cancel_marks_run_interrupted(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _model_env(Path(tmp))
            from siqqis_core.services.siqqis import chat_react as react_mod

            async def fake_slow(cfg, messages):
                await asyncio.sleep(5)
                return "太晚了"

            async def scenario():
                async def consume():
                    async for _ev in react_mod.conversation_events(
                        {"model": "mock-model", "source": "test"}, "正常问题", [], "sess-cancel"
                    ):
                        pass

                task = asyncio.create_task(consume())
                await asyncio.sleep(0.1)
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task

            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(chat_tools, "build_system_snapshot", return_value=_fake_snapshot()), \
                    mock.patch.object(llm_router, "_chat_once", fake_slow):
                asyncio.run(scenario())
                run = store.get_latest_run("sess-cancel")
                self.assertEqual(run["status"], "interrupted")
                msgs = store.list_messages("sess-cancel", limit=10)
                self.assertTrue(any("已停止" in m["content"] for m in msgs))

    def test_stop_endpoint_interrupts_active_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _model_env(Path(tmp))
            with mock.patch.dict(os.environ, env, clear=True):
                sid = store.create_session()["id"]
                run = store.create_run(sid, status="running")
                res = self.client.post(f"/api/siqqis/chat/sessions/{sid}/stop").json()
                self.assertTrue(res["ok"])
                self.assertEqual(res["stopped"], 1)
                self.assertEqual(store.get_run(run["id"])["status"], "interrupted")
                self.assertEqual(store.get_run(run["id"])["checkpoint"]["reason"], "user_stop")
                detail = self.client.get(f"/api/siqqis/chat/sessions/{sid}").json()
                self.assertIn("stopped", [e["event"] for e in detail["events"]])
                # 中断终态不可被迟到完成覆盖
                store.update_run(run["id"], status="completed", iterations=3)
                self.assertEqual(store.get_run(run["id"])["status"], "interrupted")
                self.assertEqual(store.get_run(run["id"])["iterations"], 3)

    def test_cache_usage_and_global_usage(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _model_env(Path(tmp))
            env.pop("SIQQIS_CHAT_NATIVE_TOOLS", None)

            async def fake_tools(cfg, messages, tool_specs):
                return {"content": "完成", "tool_calls": [], "reasoning": "",
                        "usage": {"input_tokens": 20, "output_tokens": 5, "cache_tokens": 7,
                                  "total_tokens": 25, "estimated": False}}

            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(chat_tools, "build_system_snapshot", return_value=_fake_snapshot()), \
                    mock.patch.object(llm_router, "_chat_once_with_tools", fake_tools):
                self._stream("统计用量", "sess-usage")
                lst = self.client.get("/api/siqqis/chat/sessions").json()
                self.assertEqual(lst["usage"]["cache_tokens"], 7)
                self.assertEqual(lst["usage"]["total_tokens"], 25)
                self.assertEqual(lst["usage"]["sessions"], 1)
                detail = self.client.get("/api/siqqis/chat/sessions/sess-usage").json()
                self.assertEqual(detail["usage"]["cache_tokens"], 7)

    def test_ask_creates_session_and_returns_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = _model_env(Path(tmp))

            async def fake_chat_once(cfg, messages):
                return "你好"

            with mock.patch.dict(os.environ, env, clear=True), \
                    mock.patch.object(llm_router, "_chat_once", fake_chat_once):
                r = self.client.post("/api/llm/ask", json={"question": "hi"})
            self.assertEqual(r.status_code, 200, r.text)
            body = r.json()
            self.assertTrue(body["ok"])
            self.assertTrue(str(body.get("session_id") or "").startswith("chat_"))


if __name__ == "__main__":
    unittest.main()
